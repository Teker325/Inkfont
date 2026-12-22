"""Inkfont local HTTP server.

A single-file, dependency-free server around ``fontcore`` and the vendored
handwriting-plotter scripts.  It binds to 127.0.0.1, stores everything in
``data/`` next to the app and never exposes the filesystem to the browser
except through explicit, validated routes.
"""

from __future__ import annotations

import json
import math
import mimetypes
import os
import re
import shutil
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _ensure_utf8_stdio() -> None:
    """Prevent UnicodeEncodeError on legacy Windows console code pages."""
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


_ensure_utf8_stdio()

import fontcore
import pipeline
import store as store_mod

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    BUNDLE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))
    APP_DIR = BUNDLE_DIR

WEB_DIR = os.path.join(BUNDLE_DIR, "web")
MAX_JSON = 32 * 1024 * 1024
MAX_UPLOAD = 512 * 1024 * 1024

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
    ".woff2": "font/woff2",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".pdf": "application/pdf",
    ".zip": "application/zip",
}


class ForbiddenError(PermissionError):
    """Raised when an HTTP request violates local origin/host/path policy."""


_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _now() -> str:
    return time.strftime("%H:%M:%S")


def _short(text: str, limit: int = 240) -> str:
    text = str(text).replace("\r", " ").replace("\n", " ").strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _content_disposition(filename: str) -> str:
    ascii_name = filename.encode("ascii", "ignore").decode("ascii").strip() or "download"
    ascii_name = re.sub(r'[\\/:*?"<>|]+', "_", ascii_name)
    return (f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{urllib.parse.quote(filename)}")


def _public_upload(meta: dict) -> dict:
    return {k: meta.get(k) for k in ("id", "name", "kind", "size", "pages", "created")}


def _reject_json_const(token: str):
    raise ValueError(f"недопустимая константа JSON: {token}")


def _parse_finite_float(token: str) -> float:
    v = float(token)
    if not math.isfinite(v):
        raise ValueError("число в JSON вне допустимого диапазона")
    return v


def _finite_float(value, name: str, default: float | None = None,
                  lo: float | None = None, hi: float | None = None) -> float:
    if value is None and default is not None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"некорректное числовое значение ({name})")
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"некорректное числовое значение ({name})") from exc
    if not math.isfinite(v):
        raise ValueError(f"значение {name} должно быть конечным числом")
    if lo is not None and v < lo:
        raise ValueError(f"значение {name} вне допустимого диапазона")
    if hi is not None and v > hi:
        raise ValueError(f"значение {name} вне допустимого диапазона")
    return v


def _finite_int(value, name: str, default: int | None = None,
                lo: int | None = None, hi: int | None = None) -> int:
    if value is None and default is not None:
        return default
    v = _finite_float(value, name)
    iv = int(v)
    if lo is not None and iv < lo:
        raise ValueError(f"значение {name} вне допустимого диапазона")
    if hi is not None and iv > hi:
        raise ValueError(f"значение {name} вне допустимого диапазона")
    return iv


# --------------------------------------------------------------------------- jobs


class Job:
    def __init__(self, jid: str, kind: str, jdir: str):
        self.id = jid
        self.kind = kind
        self.dir = jdir
        self.status = "queued"
        self.progress = 0
        self.message = "в очереди"
        self.result: dict | None = None
        self.error = ""
        self.created = time.time()
        self.updated = self.created
        self.logs: list[str] = []
        self.lock = threading.Lock()
        self._cancel = threading.Event()
        self._procs: list = []

    # ---- cancellation hook used by pipeline.run_script
    def attach(self, proc):
        self._procs.append(proc)

    def detach(self, proc):
        try:
            self._procs.remove(proc)
        except ValueError:
            pass

    def is_set(self) -> bool:
        return self._cancel.is_set()

    def cancel(self):
        self._cancel.set()
        for proc in list(self._procs):
            try:
                proc.terminate()
            except Exception:
                pass

    # ---- log / state
    def log(self, message):
        line = f"{_now()}  {_short(message, 600)}"
        with self.lock:
            self.logs.append(line)
            if len(self.logs) > 6000:
                self.logs = self.logs[-5000:]
            self.updated = time.time()

    def stage(self, progress: int, message: str):
        self.progress = max(0, min(100, int(progress)))
        self.message = message
        self.log(message)

    def snapshot(self, offset: int = 0) -> dict:
        with self.lock:
            logs = self.logs[offset:]
            total = len(self.logs)
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "error": self.error,
            "result": self.result,
            "log": logs,
            "log_from": offset,
            "log_total": total,
            "created": self.created,
            "updated": self.updated,
        }

    def save(self):
        try:
            payload = self.snapshot(0)
            payload["log"] = self.logs[-300:]
            store_mod.write_json(os.path.join(self.dir, "job.json"), payload)
        except Exception:
            pass


class Jobs:
    def __init__(self):
        self.items: dict[str, Job] = {}
        self.lock = threading.Lock()

    def start(self, store: store_mod.Store, kind: str, fn) -> Job:
        jid, jdir = store.new_job_dir()
        job = Job(jid, kind, jdir)
        with self.lock:
            self.items[jid] = job
        threading.Thread(target=self._run, args=(job, fn), daemon=True).start()
        return job

    def _run(self, job: Job, fn):
        job.status = "running"
        job.stage(1, "запуск")
        try:
            job.result = fn(job) or {}
            job.status = "done"
            job.progress = 100
            job.message = "готово"
            job.log("готово")
        except pipeline.Cancelled:
            job.status = "cancelled"
            job.message = "остановлено"
            job.log("остановлено пользователем")
        except Exception as exc:
            job.status = "error"
            job.error = _short(str(exc), 500) or exc.__class__.__name__
            job.message = "ошибка"
            job.log("ОШИБКА: " + job.error)
            job.log(traceback.format_exc()[-1200:])
        finally:
            job.updated = time.time()
            job.save()

    def get(self, jid: str) -> Job | None:
        return self.items.get(jid)


# --------------------------------------------------------------------------- update check


def parse_version(raw: str) -> tuple[int, ...]:
    s = str(raw or "").strip().lstrip("vV")
    nums = [int(p) for p in re.findall(r"\d+", s.split("-", 1)[0])]
    return tuple(nums) if nums else (0,)


def check_github_update(current_version: str, repo: str = store_mod.GITHUB_REPO,
                        timeout: float = 5.0) -> dict:
    """Check the latest GitHub release tag without ever raising."""
    base = {
        "checked": True,
        "available": False,
        "current": current_version,
        "latest": "",
        "url": f"https://github.com/{repo}/releases/latest",
    }
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/releases/latest",
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"Inkfont/{current_version}",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        tag = str(data.get("tag_name") or "").strip()
        if not tag:
            return base
        latest = tag.lstrip("vV")
        html_url = str(data.get("html_url") or "").strip() or f"https://github.com/{repo}/releases/tag/{tag}"
        if not html_url.startswith("https://github.com/"):
            html_url = f"https://github.com/{repo}/releases/latest"
        base["latest"] = latest
        base["url"] = html_url
        base["available"] = parse_version(latest) > parse_version(current_version)
    except Exception:
        pass
    return base


# --------------------------------------------------------------------------- app


class App:
    def __init__(self, data_dir: str | None = None):
        self.store = store_mod.Store(data_dir)
        self.jobs = Jobs()
        self.started = time.time()
        self.caps = pipeline.capabilities_fast()
        self._export_lock = threading.Lock()
        self._allowed_exports: dict[str, float] = {}
        self._update_lock = threading.Lock()
        self._update_info = {
            "checked": False,
            "available": False,
            "current": store_mod.VERSION,
            "latest": "",
            "url": f"https://github.com/{store_mod.GITHUB_REPO}/releases/latest",
        }
        seeded = self.store.seed_samples()
        if seeded:
            print(f"[inkfont] образцы: {', '.join(m['name'] for m in seeded)}")
        if pipeline.FROZEN:
            threading.Thread(target=self._refresh_caps_bg, daemon=True).start()
        if not os.environ.get("INKFONT_NO_UPDATE_CHECK"):
            threading.Thread(target=self._check_update_bg, daemon=True).start()

    def _refresh_caps_bg(self) -> None:
        try:
            self.caps = pipeline.capabilities()
        except Exception:
            pass

    def _check_update_bg(self) -> None:
        time.sleep(1.5)
        info = check_github_update(store_mod.VERSION)
        with self._update_lock:
            self._update_info = info

    def update_info(self) -> dict:
        with self._update_lock:
            return dict(self._update_info)

    def allow_export_path(self, path: str, ttl: float = 900.0) -> None:
        if not path:
            return
        norm = os.path.normcase(os.path.abspath(path))
        with self._export_lock:
            now = time.time()
            self._allowed_exports = {
                p: exp for p, exp in self._allowed_exports.items() if exp > now
            }
            self._allowed_exports[norm] = now + ttl

    def consume_export_path(self, path: str) -> bool:
        norm = os.path.normcase(os.path.abspath(path))
        data_norm = os.path.normcase(os.path.abspath(self.store.data_dir))
        if norm.startswith(data_norm + os.sep):
            return True
        with self._export_lock:
            exp = self._allowed_exports.pop(norm, 0.0)
            return exp > time.time()

    def resolve_internal_url(self, url: str) -> bytes:
        """Resolve an internal /api/... download URL in-process without opening a socket."""
        parsed = urllib.parse.urlparse(url)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        m = re.match(r"^/api/fonts/([a-z]+-[0-9a-f]{8})/file$", path)
        if m:
            fid = m.group(1)
            kind = (query.get("kind") or ["svg"])[0]
            if kind == "svg":
                fpath = self.store.font_svg_path(fid)
            elif kind == "ttf":
                fpath = os.path.join(self.store.font_dir(fid), "font.ttf")
            elif kind == "variants":
                fpath = os.path.join(self.store.font_dir(fid), "variants.json")
            elif kind == "ttf-qa":
                fpath = os.path.join(self.store.font_dir(fid), "ttf-qa.png")
            elif kind == "ttf-report":
                fpath = os.path.join(self.store.font_dir(fid), "ttf-report.json")
            elif kind == "zip":
                fpath = self.store.font_zip(fid)
            else:
                raise ValueError("неизвестный формат")
            if not os.path.isfile(fpath):
                raise FileNotFoundError("Файл не найден")
            with open(fpath, "rb") as fh:
                return fh.read()
        m = re.match(r"^/api/fonts/([a-z]+-[0-9a-f]{8})/alphabet$", path)
        if m:
            font = self.store.load_font(m.group(1))
            pages = fontcore.alphabet_svgs(font)
            try:
                n = max(1, int((query.get("page") or ["1"])[0]))
            except ValueError:
                n = 1
            if n > len(pages):
                raise KeyError("страница не найдена")
            return pages[n - 1].encode("utf-8")
        m = re.match(r"^/api/specimens/([a-z]+-[0-9a-f]{8})/pdf$", path)
        if m:
            sid = m.group(1)
            if not self.store.specimen_meta(sid):
                raise KeyError("прописи не найдены")
            fpath = os.path.join(self.store.specimen_dir(sid), "specimen.pdf")
            if not os.path.isfile(fpath):
                raise FileNotFoundError("Файл не найден")
            with open(fpath, "rb") as fh:
                return fh.read()
        raise ValueError("неподдерживаемый внутренний адрес файла")

    # ------------------------------------------------------------------ helpers
    def font_meta(self, fid: str) -> dict:
        meta = self.store.font_meta(fid)
        if meta is None:
            raise KeyError("Шрифт не найден")
        return meta

    def refresh_meta(self, fid: str, font: fontcore.Font | None = None) -> dict:
        font = font or self.store.load_font(fid)
        meta = self.font_meta(fid)
        self.store._refresh_meta(fid, font, meta)
        self.store.write_preview(fid, font)
        store_mod.write_json(os.path.join(self.store.font_dir(fid), "meta.json"), meta)
        return meta

    def state(self) -> dict:
        fonts = self.store.list_fonts()
        specimens = self.store.list_specimens()
        demo = self.store.demo_broken_font()
        return {
            "app": "Inkfont",
            "version": store_mod.VERSION,
            "edition": self.store.edition(),
            "update": self.update_info(),
            "data_dir": self.store.data_dir,
            "capabilities": self.caps,
            "fonts": fonts,
            "specimens": specimens,
            "specimen_groups": pipeline.SPECIMEN_GROUPS,
            "demo_broken": os.path.basename(demo) if demo else "",
            "defaults": {"x_height_mm": 4.0, "pitch_mm": 8.0, "lines": 23},
            "data_size": self.store.data_size(),
            "uptime": round(time.time() - self.started),
        }

    def font_detail(self, fid: str) -> dict:
        meta = self.font_meta(fid)
        font = self.store.load_font(fid)
        report = fontcore.validate(font)
        glyphs = [dict(g.to_json(with_points=False), d=fontcore.glyph_path_d(g))
                  for g in font.sorted_glyphs()]
        variants = None
        vpath = os.path.join(self.store.font_dir(fid), "variants.json")
        if os.path.isfile(vpath):
            vdata = store_mod.read_json(vpath, {})
            if isinstance(vdata, dict):
                variants = {"count": vdata.get("count", 0),
                            "letters": len(vdata.get("chars", {}) or {}),
                            "stale": bool(meta.get("variants_stale", False))}
        single_count = sum(1 for g in glyphs if len(g["char"]) == 1)
        alphabet_pages = max(1, (single_count + 119) // 120)
        return {
            "font": meta,
            "summary": font.stats(),
            "metrics": report["metrics"],
            "report": report,
            "glyphs": glyphs,
            "variants": variants,
            "revisions": self.store.list_revisions(fid),
            "alphabet_pages": alphabet_pages,
        }

    # ------------------------------------------------------------------ font ops
    def import_font(self, data: bytes, filename: str) -> dict:
        font = fontcore.parse_font_bytes(data, source=filename)
        name = font.family or os.path.splitext(os.path.basename(filename))[0]
        meta = self.store.create_font(font, name=name, source="импорт",
                                      origin={"file": os.path.basename(filename)})
        return meta

    def save_glyph(self, fid: str, body: dict) -> dict:
        font = self.store.load_font(fid)
        ch = str(body.get("char") or "")
        if not (1 <= len(ch) <= 16):
            raise ValueError("символ глифа должен содержать от 1 до 16 знаков")
        advance = _finite_float(body.get("advance", 0), "advance")
        if not (0 < advance <= 8000):
            raise ValueError("advance должен быть больше 0 и меньше 8000")
        raw_sub = body.get("subpaths") or []
        if not isinstance(raw_sub, list) or len(raw_sub) > 300:
            raise ValueError("слишком много контуров")
        subpaths = []
        for sp in raw_sub:
            pts = sp.get("points") if isinstance(sp, dict) else None
            if not isinstance(pts, list) or len(pts) > 5000:
                raise ValueError("некорректные точки контура")
            clean = []
            for p in pts:
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    raise ValueError("некорректная точка")
                x = _finite_float(p[0], "x")
                y = _finite_float(p[1], "y")
                if not (abs(x) <= 20000 and abs(y) <= 20000):
                    raise ValueError("координата вне допустимого диапазона")
                clean.append((x, y))
            if len(clean) == 1:
                clean = [clean[0], clean[0]]
            if clean:
                subpaths.append(fontcore.SubPath(clean, bool(sp.get("closed"))))
        default_name = f"uni{ord(ch):04X}" if len(ch) == 1 else "_".join(f"u{ord(c):04X}" for c in ch)
        glyph = font.glyphs.get(ch) or fontcore.Glyph(ch, default_name, advance)
        glyph.advance = advance
        glyph.subpaths = subpaths
        glyph.touch()
        font.glyphs[ch] = glyph
        meta = self.store.save_font(fid, font, f"правка глифа «{ch}»")
        report = fontcore.validate(font)
        return {"glyph": glyph.to_json(), "meta": meta, "report": report}

    def font_op(self, fid: str, body: dict) -> dict:
        font = self.store.load_font(fid)
        op = body.get("op")
        result: dict
        if op == "recalc_advances":
            result = fontcore.recalc_advances(
                font, _finite_float(body.get("side"), "side", 45.0, -500.0, 4000.0))
        elif op == "align_uppercase":
            result = fontcore.align_uppercase(font)
        elif op == "align_lowercase":
            result = fontcore.align_lowercase(font)
        elif op == "normalize_lowercase":
            xh_opt = _finite_float(body["x_height"], "x_height", lo=50.0, hi=4000.0) if body.get("x_height") is not None else None
            cap_opt = _finite_float(body["cap_height"], "cap_height", lo=50.0, hi=4000.0) if body.get("cap_height") is not None else None
            result = fontcore.normalize_lowercase(font, xh_opt, cap_opt)
        elif op == "simplify":
            result = fontcore.simplify_font(
                font, _finite_float(body.get("eps"), "eps", 12.0, 0.0, 1000.0))
        elif op == "fix":
            result = fontcore.fix_glyphs_op(
                font, _finite_float(body.get("bridge"), "bridge", 22.0, 0.0, 1000.0))
        elif op == "fill_dots":
            result = fontcore.fill_dots(font)
        elif op == "slant":
            angle = _finite_float(body.get("angle"), "angle", 10.0, -45.0, 45.0)
            raw_chars = body.get("chars")
            chars = [str(c) for c in raw_chars] if isinstance(raw_chars, list) and raw_chars else None
            result = fontcore.slant_font(font, angle, chars)
        elif op == "set_metrics":
            xh = _finite_float(body.get("x_height"), "x_height", font.x_height)
            cap = _finite_float(body.get("cap_height"), "cap_height", font.cap_height)
            if not (50 <= xh <= 2000 and 50 <= cap <= 2000):
                raise ValueError("метрики вне допустимого диапазона")
            font.x_height, font.cap_height = xh, cap
            result = {"x_height": xh, "cap_height": cap}
        elif op == "delete_glyph":
            ch = str(body.get("char") or "")
            if ch not in font.glyphs:
                raise KeyError("глиф не найден")
            if len(font.glyphs) <= 1:
                raise ValueError("нельзя удалить единственный глиф шрифта")
            del font.glyphs[ch]
            result = {"deleted": ch}
        else:
            raise ValueError(f"неизвестная операция: {op}")
        meta = self.store.save_font(fid, font, op)
        report = fontcore.validate(font)
        return {"op": op, "result": result, "meta": meta, "report": report}

    def build_ttf(self, fid: str, body: dict) -> dict:
        meta = self.font_meta(fid)
        pen = _finite_float(body.get("pen_mm"), "pen_mm", 0.45)
        if not (0.05 <= pen <= 2.0):
            raise ValueError("толщина пера должна быть от 0.05 до 2 мм")
        name = (body.get("name") or meta["family"] or meta["name"]).strip()
        out = os.path.join(self.store.font_dir(fid), "font.ttf")
        pipeline.make_ttf(self.store.font_svg_path(fid), out, name, pen,
                          log=lambda _m: None)
        return self.store.mark_ttf_built(fid, name, os.path.getsize(out))

    def build_variants(self, fid: str, style: str = "vivid") -> dict:
        meta = self.font_meta(fid)
        style = style if style in ("classic", "vivid") else "vivid"
        out = os.path.join(self.store.font_dir(fid), "variants.json")
        pipeline.make_variants(self.store.font_svg_path(fid), out, meta["family"],
                               log=lambda _m: None, style=style)
        data = store_mod.read_json(out, {}) or {}
        meta = self.store.mark_variants_built(fid)
        return {"meta": meta, "count": data.get("count", 0),
                "style": data.get("style", style),
                "letters": len(data.get("chars", {}) or {})}

    # ------------------------------------------------------------------ specimens
    def job_specimen(self, job: Job, params: dict):
        name = (params.get("name") or "Прописи").strip()
        raw_groups = params.get("groups")
        if raw_groups is not None and not isinstance(raw_groups, list):
            raise ValueError("groups должен быть списком")
        groups = pipeline.normalize_specimen_groups(raw_groups)
        est_pages = 1 + sum(g["pages"] for g in pipeline.SPECIMEN_GROUPS if g["id"] in groups)
        jdir = job.dir
        pdf = os.path.join(jdir, "specimen.pdf")
        job.stage(5, f"генерирую прописи ({est_pages} стр.)")
        pipeline.make_specimen(pdf, groups=groups, log=job.log, cancel=job)
        map_path = os.path.splitext(pdf)[0] + ".map.json"
        if not os.path.isfile(map_path):
            raise RuntimeError("прописи создались без карты страниц")
        job.stage(55, "рисую превью страниц")
        previews_dir = os.path.join(jdir, "previews")
        previews = pipeline.render_pdf_pages(pdf, previews_dir, dpi=80, max_pages=40, log=job.log)
        job.stage(85, "сохраняю комплект")
        meta = self.store.create_specimen(name, pdf, map_path, previews, groups=groups)
        job.stage(100, "прописи готовы")
        return {"specimen": meta}

    # ------------------------------------------------------------------ repair
    def job_repair(self, job: Job, params: dict):
        demo = bool(params.get("demo"))
        family = (params.get("family") or "Repaired").strip() or "Repaired"
        if demo:
            src = self.store.demo_broken_font()
            if not src:
                raise RuntimeError("демонстрационный поломанный шрифт не найден")
            origin_name = os.path.basename(src)
        else:
            uid = params.get("upload_id")
            up = self.store.upload_meta(uid) if uid else None
            if not up:
                raise RuntimeError("файл не загружен")
            src = up["path"]
            origin_name = up["name"]
        job.stage(6, f"читаю {origin_name}")
        before_preview = ""
        try:
            before_font = fontcore.load_font(src)
            before = {"glyphs": len(before_font.glyphs), "stats": before_font.stats()}
            before_preview = fontcore.preview_svg(before_font)
            with open(os.path.join(job.dir, "before_preview.svg"), "w",
                      encoding="utf-8") as fh:
                fh.write(before_preview)
        except Exception as exc:
            before = {"error": str(exc), "glyphs": 0, "stats": {}}
        out_svg = os.path.join(job.dir, "repaired.svg")
        job.stage(20, "тяну осевые линии из лент")
        pipeline.repair_font(src, out_svg, family, log=job.log, cancel=job)
        job.stage(75, "проверяю результат")
        font = fontcore.load_font(out_svg)
        report = fontcore.validate(font)
        with open(os.path.join(job.dir, "after_preview.svg"), "w",
                  encoding="utf-8") as fh:
            fh.write(fontcore.preview_svg(font))
        job.stage(88, "сохраняю шрифт")
        meta = self.store.create_font(
            font, name=family, source="ремонт",
            origin={"file": origin_name, "demo": demo})
        job.stage(100, "готово")
        return {
            "font": meta,
            "before": before,
            "after": {"glyphs": len(font.glyphs), "stats": font.stats()},
            "report": report,
            "previews": {"before": "before_preview.svg" if before_preview else "",
                         "after": "after_preview.svg"},
        }

    # ------------------------------------------------------------------ TTF -> pen
    def job_from_ttf(self, job: Job, params: dict):
        uid = params.get("upload_id")
        up = self.store.upload_meta(uid) if uid else None
        if not up:
            raise RuntimeError("TTF-файл не загружен")
        name = str(up.get("name") or "")
        if not name.lower().endswith((".ttf", ".otf")):
            raise ValueError("нужен файл TTF или OTF")
        if not self.caps.get("from_ttf"):
            raise RuntimeError("В runtime нет fontTools/numpy/Pillow — импорт TTF недоступен")
        family = (params.get("family") or os.path.splitext(name)[0]).strip() or "TTF Pen"
        charset = params.get("charset") or "cyrlat"
        if charset not in ("cyrlat", "cyr", "lat", "all"):
            raise ValueError("неизвестный набор символов")
        job.stage(4, f"читаю {name} и строю осевые линии")
        out_svg = os.path.join(job.dir, "font.svg")
        report_path = os.path.join(job.dir, "report.json")
        qa_dir = os.path.join(job.dir, "qa")

        def ttf_log(line: str):
            job.log(line)
            found = re.search(r"(\d+)/(\d+)\s+glyphs", line)
            if found:
                done_n = int(found.group(1))
                total_n = max(1, int(found.group(2)))
                job.progress = min(72, 5 + int(67 * done_n / total_n))
                job.message = f"преобразую глифы ({done_n}/{total_n})"

        pipeline.convert_ttf(up["path"], out_svg, family, charset,
                             report_path, qa_dir, log=ttf_log, cancel=job)
        job.stage(74, "проверяю результат и прореживаю узлы")
        font = fontcore.load_font(out_svg)
        report = store_mod.read_json(report_path, {}) or {}
        summary = report.get("summary") or {}
        if len(font.glyphs) < 5 or font.stats().get("inked", 0) < 3:
            raise RuntimeError("из TTF не удалось получить пригодный однолинейный шрифт")
        simp = fontcore.simplify_font(font, 4.0)
        fontcore.save_font(font, out_svg)
        validation = fontcore.validate(font)
        report["postprocess"] = {"simplify_eps": 4.0, "simplify": simp}
        report["validation"] = {
            "ok": validation.get("ok"), "score": validation.get("score"),
            "counts": validation.get("counts"),
            "items": validation.get("items", []),
        }
        store_mod.write_json(report_path, report)

        job.stage(84, "сохраняю шрифт в библиотеку")
        source_meta = report.get("source_meta") or {}
        meta = self.store.create_font(
            font, name=family, source="ttf",
            origin={"kind": "ttf", "file": name, "upload": uid,
                    "charset": charset, "source": source_meta,
                    "job": job.id})
        fdir = self.store.font_dir(meta["id"])
        for src_name, dst_name in (("qa/qa.png", "ttf-qa.png"),
                                   ("qa/qa.svg", "ttf-qa.svg")):
            src_path = os.path.join(qa_dir, os.path.basename(src_name))
            if os.path.isfile(src_path):
                shutil.copy2(src_path, os.path.join(fdir, dst_name))
        if os.path.isfile(report_path):
            shutil.copy2(report_path, os.path.join(fdir, "ttf-report.json"))

        warnings = []
        if params.get("build_ttf", True):
            job.stage(90, "собираю контурный TTF")
            try:
                ttf_out = os.path.join(fdir, "font.ttf")
                pipeline.make_ttf(self.store.font_svg_path(meta["id"]),
                                  ttf_out, family, 0.45, log=job.log, cancel=job)
                meta = self.store.mark_ttf_built(meta["id"], family, os.path.getsize(ttf_out))
            except Exception as exc:
                warnings.append(f"TTF не собрался: {exc}")
                job.log(warnings[-1])
        if params.get("make_variants", True):
            job.stage(95, "делаю варианты букв")
            try:
                vpath = os.path.join(fdir, "variants.json")
                pipeline.make_variants(self.store.font_svg_path(meta["id"]),
                                       vpath, family, log=job.log, cancel=job)
                meta = self.store.mark_variants_built(meta["id"])
            except Exception as exc:
                warnings.append(f"варианты не сделаны: {exc}")
                job.log(warnings[-1])
        job.stage(100, f"шрифт «{family}» готов: {len(font.glyphs)} глифов")
        return {
            "font": meta,
            "summary": summary,
            "validation": {"score": validation.get("score"),
                           "counts": validation.get("counts"),
                           "ok": validation.get("ok")},
            "skipped": (report.get("skipped") or [])[:24],
            "warnings": warnings,
            "source": source_meta,
            "qa": {"png": "qa/qa.png", "svg": "qa/qa.svg", "report": "report.json"},
        }

    # ------------------------------------------------------------------ scan -> font
    def job_create(self, job: Job, params: dict):
        sid = params.get("specimen_id")
        scan_id = params.get("scan_id")
        family = (params.get("family") or "Hand").strip() or "Hand"
        dpi = int(params.get("dpi") or 400)
        if dpi < 200 or dpi > 700:
            raise ValueError("dpi должен быть 200–700")
        specimen = self.store.specimen_meta(sid)
        if not specimen:
            raise RuntimeError("не выбраны прописи: сначала создайте PDF и карту")
        scan = self.store.upload_meta(scan_id)
        if not scan:
            raise RuntimeError("скан не загружен")
        map_path = os.path.join(self.store.specimen_dir(sid), "map.json")
        glyphs_json = os.path.join(job.dir, "glyphs.json")
        qa_dir = os.path.join(job.dir, "qa")
        warnings: list[str] = []
        map_data = store_mod.read_json(map_path, {}) or {}
        pages_in_map = [int(p.get("page", 0)) for p in map_data.get("pages", [])]
        if scan.get("pages") and pages_in_map and scan["pages"] < max(pages_in_map):
            warnings.append(
                f"в скане {scan['pages']} стр., а прописи размечены до стр. {max(pages_in_map)} — "
                "часть глифов останется пустой")
            job.log(warnings[-1])
        mismatched: list[str] = []

        def extract_log(line: str):
            job.log(line)
            found = re.search(r"page (\d+):", line)
            if found:
                total_pages = max(1, len(pages_in_map) or 8)
                done = pages_in_map.index(int(found.group(1))) + 1 if int(found.group(1)) in pages_in_map else 1
                job.progress = 5 + int(50 * done / total_pages)
                job.message = f"разбираю страницу {found.group(1)}"
            if "row count mismatch" in line:
                mismatched.append(line.strip())

        job.stage(5, f"разбираю скан {scan['name']} ({dpi} dpi)")
        pipeline.extract_scan(scan["path"], glyphs_json, map_path, dpi=dpi,
                              qa_dir=qa_dir, log=extract_log, cancel=job)
        empty, total = pipeline.empty_glyph_report(glyphs_json)
        job.stage(56, f"собрано {total - len(empty)} из {total} глифов")
        if total - len(empty) < 8:
            raise RuntimeError("почти ничего не распознано: проверьте, что скан "
                               "соответствует этим прописям")
        if mismatched:
            warnings.append(
                "строки на страницах не совпали с картой прописей: " +
                "; ".join(mismatched[:4]))
            job.log(warnings[-1])
        out_svg = os.path.join(job.dir, "font.svg")
        pipeline.build_scan_font(glyphs_json, out_svg, family, log=job.log,
                                 cancel=job)
        job.stage(64, "нормализую метрики и узлы")
        font = fontcore.load_font(out_svg)
        fontcore.simplify_font(font, 12.0)
        fontcore.fix_glyphs_op(font, 22.0)
        fontcore.save_font(font, out_svg)
        job.stage(74, "сохраняю шрифт в библиотеку")
        meta = self.store.create_font(
            font, name=family, source="скан",
            origin={"scan": scan["name"], "specimen": specimen["name"],
                    "dpi": dpi, "job": job.id})
        if empty:
            warnings.append(f"пустых клеток: {len(empty)} — их не было на скане")
        if self.caps.get("ttf"):
            job.stage(82, "собираю TTF")
            try:
                ttf_out = os.path.join(self.store.font_dir(meta["id"]), "font.ttf")
                pipeline.make_ttf(self.store.font_svg_path(meta["id"]),
                                  ttf_out,
                                  family, 0.45, log=job.log, cancel=job)
                meta = self.store.mark_ttf_built(meta["id"], family, os.path.getsize(ttf_out))
            except Exception as exc:
                warnings.append(f"TTF не собрался: {exc}")
                job.log(warnings[-1])
        else:
            warnings.append("fontTools не найден — TTF не собран")
        job.stage(93, "делаю варианты букв")
        try:
            vpath = os.path.join(self.store.font_dir(meta["id"]), "variants.json")
            pipeline.make_variants(self.store.font_svg_path(meta["id"]), vpath,
                                   family, log=job.log, cancel=job)
            meta = self.store.mark_variants_built(meta["id"])
        except Exception as exc:
            warnings.append(f"варианты не сделаны: {exc}")
            job.log(warnings[-1])
        job.stage(100, f"шрифт «{family}» готов")
        return {"font": meta, "empty": empty, "total": total,
                "warnings": warnings}

    def job_dispatch(self, kind: str, params: dict):
        if kind == "specimen":
            return lambda job: self.job_specimen(job, params)
        if kind == "repair":
            return lambda job: self.job_repair(job, params)
        if kind == "ttf":
            return lambda job: self.job_from_ttf(job, params)
        if kind == "create":
            return lambda job: self.job_create(job, params)
        raise ValueError("неизвестный тип задачи")


# --------------------------------------------------------------------------- HTTP


class Handler(BaseHTTPRequestHandler):
    server_version = "Inkfont/1.0"
    protocol_version = "HTTP/1.1"

    # app/store are injected by make_server
    app: App = None  # type: ignore

    def log_message(self, fmt, *args):  # noqa: A003
        pass

    # ------------------------------------------------------------------ plumbing
    def _send(self, body: bytes, ctype: str, status: int = 200,
              headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def json(self, data, status: int = 200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status)

    def error(self, message: str, status: int = 400):
        self.json({"error": _short(message, 800)}, status)

    def body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return b""
        if length > MAX_UPLOAD:
            raise ValueError("файл больше 512 МБ")
        chunks = []
        left = length
        while left > 0:
            chunk = self.rfile.read(min(left, 1024 * 1024))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        return b"".join(chunks)

    def _check_request_security(self, method: str, path: str) -> None:
        raw_host = (self.headers.get("Host") or "").strip()
        if raw_host:
            host_only = raw_host
            if host_only.startswith("["):
                host_only = host_only.split("]", 1)[0] + "]"
            elif ":" in host_only:
                host_only = host_only.rsplit(":", 1)[0]
            if host_only.lower() not in _LOCAL_HOSTS:
                raise ForbiddenError("недопустимый заголовок Host")
        if path.startswith("/api/") and method in ("POST", "PUT", "DELETE"):
            ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
                raise ForbiddenError("недопустимый Content-Type запроса")
            origin = (self.headers.get("Origin") or "").strip()
            referer = (self.headers.get("Referer") or "").strip()
            for hdr_val in (origin, referer):
                if not hdr_val:
                    continue
                if hdr_val.lower() == "null":
                    raise ForbiddenError("запрос с внешнего источника запрещён")
                p = urllib.parse.urlparse(hdr_val)
                if p.scheme not in ("http", "https") or (p.hostname or "").lower() not in ("127.0.0.1", "localhost", "::1"):
                    raise ForbiddenError("запрос с внешнего источника запрещён")

    def _require_non_form_upload(self) -> None:
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype in ("application/x-www-form-urlencoded", "multipart/form-data", "text/plain"):
            raise ForbiddenError("недопустимый Content-Type для загрузки файла")

    def json_body(self) -> dict:
        raw = self.body()
        if not raw:
            return {}
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            raise ForbiddenError("ожидался Content-Type: application/json")
        if len(raw) > MAX_JSON:
            raise ValueError("слишком большой JSON")
        try:
            data = json.loads(
                raw.decode("utf-8"),
                parse_constant=_reject_json_const,
                parse_float=_parse_finite_float,
            )
        except (UnicodeDecodeError, ValueError, OverflowError) as exc:
            raise ValueError("некорректный JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("ожидался JSON-объект")
        return data

    def send_file(self, path: str, download: str | None = None):
        if not os.path.isfile(path):
            self.error("Файл не найден", 404)
            return
        with open(path, "rb") as fh:
            body = fh.read()
        ctype = MIME.get(os.path.splitext(path)[1].lower()) or "application/octet-stream"
        headers = {}
        if download:
            headers["Content-Disposition"] = _content_disposition(download)
        self._send(body, ctype, 200, headers)

    # ------------------------------------------------------------------ routing
    def do_GET(self):  # noqa: N802
        self._route("GET")

    def do_HEAD(self):  # noqa: N802
        self._route("GET")

    def do_POST(self):  # noqa: N802
        self._route("POST")

    def do_PUT(self):  # noqa: N802
        self._route("PUT")

    def do_DELETE(self):  # noqa: N802
        self._route("DELETE")

    def _route(self, method: str):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        try:
            self._check_request_security(method, path)
            if path.startswith("/static/"):
                self.static(path[len("/static/"):])
                return
            if path == "/" or path == "/index.html":
                self.static("index.html")
                return
            if path == "/favicon.ico":
                self.static("favicon.svg")
                return
            if path.startswith("/api/"):
                self.api(method, path, query)
                return
            self.error("Страница не найдена", 404)
        except BrokenPipeError:
            raise
        except ForbiddenError as exc:
            try:
                self.error(str(exc) or "Доступ запрещён", 403)
            except Exception:
                pass
        except (KeyError, FileNotFoundError) as exc:
            message = exc.args[0] if exc.args else "Не найдено"
            try:
                self.error(str(message), 404)
            except Exception:
                pass
        except (ValueError, fontcore.FontError) as exc:
            try:
                self.error(str(exc) or "Некорректный запрос", 400)
            except Exception:
                pass
        except Exception as exc:
            traceback.print_exc()
            try:
                self.error(str(exc) or exc.__class__.__name__, 500)
            except Exception:
                pass

    def static(self, rel: str):
        rel = rel.replace("\\", "/").lstrip("/")
        target = os.path.abspath(os.path.join(WEB_DIR, rel))
        if not (target == WEB_DIR or target.startswith(WEB_DIR + os.sep)):
            self.error("Недопустимый путь", 403)
            return
        if os.path.isdir(target):
            target = os.path.join(target, "index.html")
        self.send_file(target)

    def api(self, method: str, path: str, query: dict):
        app = self.app
        store = app.store

        # ---- state
        if path == "/api/state" and method == "GET":
            self.json(app.state())
            return
        if path == "/api/update" and method == "GET":
            self.json({"edition": store.edition(), "update": app.update_info()})
            return
        if path == "/api/health" and method == "GET":
            self.json({"ok": True})
            return

        # ---- fonts collection
        if path == "/api/fonts" and method == "GET":
            self.json({"fonts": store.list_fonts()})
            return
        if path == "/api/fonts/import" and method == "POST":
            self._require_non_form_upload()
            name = (query.get("name") or ["font.svg"])[0]
            data = self.body()
            if not data:
                raise ValueError("пустой файл")
            meta = app.import_font(data, name)
            self.json({"font": meta, "detail": app.font_detail(meta["id"])}, 201)
            return

        m = re.match(r"^/api/fonts/([a-z]+-[0-9a-f]{8})(?:/(.*))?$", path)
        if m:
            fid, tail = m.group(1), m.group(2) or ""
            if tail == "" and method == "GET":
                self.json(app.font_detail(fid))
                return
            if tail == "glyph" and method == "GET":
                ch = (query.get("ch") or [""])[0]
                font = store.load_font(fid)
                glyph = font.glyphs.get(ch)
                if glyph is None:
                    raise KeyError("глиф не найден")
                self.json({"glyph": glyph.to_json(), "metrics": fontcore.measure(font)})
                return
            if tail == "glyph" and method == "PUT":
                self.json(app.save_glyph(fid, self.json_body()))
                return
            if tail == "op" and method == "POST":
                self.json(app.font_op(fid, self.json_body()))
                return
            if tail == "rename" and method == "POST":
                body = self.json_body()
                self.json({"font": store.rename_font(fid, body.get("name"),
                                                    body.get("family"))})
                return
            if tail == "duplicate" and method == "POST":
                body = self.json_body()
                self.json({"font": store.duplicate_font(fid, body.get("name"),
                                                        body.get("family"))}, 201)
                return
            if tail == "delete" and method == "POST":
                store.delete_font(fid)
                self.json({"ok": True})
                return
            if tail == "ttf" and method == "POST":
                if not app.caps.get("ttf"):
                    raise RuntimeError("fontTools не найден — соберите зависимости")
                self.json({"font": app.build_ttf(fid, self.json_body())})
                return
            if tail == "variants" and method == "GET":
                vpath = os.path.join(store.font_dir(fid), "variants.json")
                self.send_file(vpath)
                return
            if tail == "variants" and method == "POST":
                body = self.json_body()
                style = str(body.get("style") or "vivid")
                self.json(app.build_variants(fid, style=style))
                return
            if tail == "revisions" and method == "GET":
                if not store.font_meta(fid):
                    raise KeyError("шрифт не найден")
                self.json({"revisions": store.list_revisions(fid)})
                return
            if tail == "revisions/restore" and method == "POST":
                body = self.json_body()
                rev_id = str(body.get("id") or "")
                meta = store.restore_revision(fid, rev_id)
                self.json({
                    "font": meta,
                    "detail": app.font_detail(fid),
                    "revisions": store.list_revisions(fid),
                })
                return
            if tail == "variants" and method == "DELETE":
                self.json({"font": store.clear_variants(fid)})
                return
            if tail == "proof" and method == "POST":
                body = self.json_body()
                font = store.load_font(fid)
                variants = None
                if body.get("variants"):
                    variants = store_mod.read_json(
                        os.path.join(store.font_dir(fid), "variants.json"), None)
                result = fontcore.proof_svg(
                    font,
                    text=str(body.get("text") or "")[:20000],
                    x_height_mm=_finite_float(body.get("x_height_mm"), "x_height_mm", 4.0),
                    pitch_mm=_finite_float(body.get("pitch_mm"), "pitch_mm", 8.0),
                    lines=_finite_int(body.get("lines"), "lines", 23),
                    connections=bool(body.get("connections", True)),
                    variants=variants,
                    page=_finite_int(body.get("page"), "page", 1),
                )
                self.json(result)
                return
            if tail == "preview.svg" and method == "GET":
                self.send_file(os.path.join(store.font_dir(fid), "preview.svg"))
                return
            if tail == "alphabet" and method == "GET":
                font = store.load_font(fid)
                pages = fontcore.alphabet_svgs(font)
                try:
                    n = max(1, int((query.get("page") or ["1"])[0]))
                except ValueError:
                    n = 1
                if n > len(pages):
                    raise KeyError("страница не найдена")
                body = pages[n - 1].encode("utf-8")
                self._send(body, "image/svg+xml; charset=utf-8")
                return
            if tail == "file" and method == "GET":
                kind = (query.get("kind") or ["svg"])[0]
                meta = store.font_meta(fid)
                if not meta:
                    raise KeyError("шрифт не найден")
                if kind == "svg":
                    self.send_file(store.font_svg_path(fid), f"{meta['name']}.svg")
                elif kind == "ttf":
                    self.send_file(os.path.join(store.font_dir(fid), "font.ttf"),
                                   f"{meta['name']}.ttf")
                elif kind == "variants":
                    self.send_file(os.path.join(store.font_dir(fid), "variants.json"),
                                   f"{meta['name']}.variants.json")
                elif kind == "ttf-qa":
                    self.send_file(os.path.join(store.font_dir(fid), "ttf-qa.png"),
                                   f"{meta['name']}-qa.png")
                elif kind == "ttf-report":
                    self.send_file(os.path.join(store.font_dir(fid), "ttf-report.json"),
                                   f"{meta['name']}-ttf-report.json")
                elif kind == "zip":
                    self.send_file(store.font_zip(fid), f"{meta['name']}-inkfont.zip")
                else:
                    raise ValueError("неизвестный формат")
                return

        # ---- specimens
        if path == "/api/specimens" and method == "GET":
            self.json({"specimens": store.list_specimens()})
            return
        if path == "/api/specimens" and method == "POST":
            if not app.caps.get("specimen"):
                raise RuntimeError("PyMuPDF не найден — генерация прописей недоступна")
            body = self.json_body()
            job = app.jobs.start(store, "specimen",
                                 app.job_dispatch("specimen", body))
            self.json({"job": job.snapshot(0)}, 202)
            return
        m = re.match(r"^/api/specimens/([a-z]+-[0-9a-f]{8})(?:/(.*))?$", path)
        if m:
            sid, tail = m.group(1), m.group(2) or ""
            sdir = store.specimen_dir(sid)
            if tail == "pdf":
                smeta = store.specimen_meta(sid)
                if not smeta:
                    raise KeyError("прописи не найдены")
                self.send_file(os.path.join(sdir, "specimen.pdf"),
                               f"{smeta['name']}.pdf")
                return
            if tail.startswith("preview"):
                n = (query.get("n") or ["1"])[0]
                try:
                    n = max(1, int(n))
                except ValueError:
                    n = 1
                self.send_file(os.path.join(sdir, "previews", f"page_{n:02d}.png"))
                return
            if tail == "map":
                self.send_file(os.path.join(sdir, "map.json"))
                return

        # ---- uploads
        if path == "/api/uploads" and method == "POST":
            self._require_non_form_upload()
            name = (query.get("name") or ["file.bin"])[0]
            kind = (query.get("kind") or ["font"])[0]
            data = self.body()
            if not data:
                raise ValueError("пустой файл")
            if len(data) > MAX_UPLOAD:
                raise ValueError("файл больше 512 МБ")
            meta = store.save_upload(name, data, kind)
            udir = store.upload_dir(meta["id"])
            previews = []
            if meta.get("pages") and app.caps.get("pdf"):
                try:
                    previews = pipeline.render_pdf_pages(
                        meta["path"], os.path.join(udir, "previews"),
                        dpi=70, max_pages=3)
                except Exception:
                    previews = []
            if previews:
                meta["previews"] = len(previews)
                store_mod.write_json(os.path.join(udir, "meta.json"), meta)
            self.json({"upload": _public_upload(meta)}, 201)
            return
        if path == "/api/scans" and method == "POST":
            body = self.json_body()
            ids = body.get("ids") or []
            if not isinstance(ids, list) or not ids:
                raise ValueError("не выбраны страницы")
            meta = store.combine_images([str(i) for i in ids],
                                        str(body.get("name") or "Скан"))
            udir = store.upload_dir(meta["id"])
            if app.caps.get("pdf"):
                try:
                    pipeline.render_pdf_pages(meta["path"],
                                              os.path.join(udir, "previews"),
                                              dpi=70, max_pages=3)
                except Exception:
                    pass
            self.json({"upload": _public_upload(meta)}, 201)
            return
        m = re.match(r"^/api/uploads/([a-z]+-[0-9a-f]{8})/preview$", path)
        if m:
            self.send_file(os.path.join(store.upload_dir(m.group(1)),
                                        "previews", "page_01.png"))
            return

        # ---- jobs
        if path == "/api/repair" and method == "POST":
            body = self.json_body()
            job = app.jobs.start(store, "repair",
                                 app.job_dispatch("repair", body))
            self.json({"job": job.snapshot(0)}, 202)
            return
        if path == "/api/from-ttf" and method == "POST":
            if not app.caps.get("from_ttf"):
                raise RuntimeError("fontTools/numpy/Pillow не найдены — импорт TTF недоступен")
            body = self.json_body()
            job = app.jobs.start(store, "ttf",
                                 app.job_dispatch("ttf", body))
            self.json({"job": job.snapshot(0)}, 202)
            return
        if path == "/api/create" and method == "POST":
            if not app.caps.get("scan"):
                raise RuntimeError("PyMuPDF/numpy/Pillow не найдены — разбор скана недоступен")
            body = self.json_body()
            job = app.jobs.start(store, "create",
                                 app.job_dispatch("create", body))
            self.json({"job": job.snapshot(0)}, 202)
            return
        m = re.match(r"^/api/jobs/([a-z]+-[0-9a-f]{8})(?:/(.*))?$", path)
        if m:
            jid, tail = m.group(1), m.group(2) or ""
            job = app.jobs.get(jid)
            if not job:
                raise KeyError("задача не найдена")
            if tail == "" and method == "GET":
                raw_from = (query.get("from") or ["0"])[0] or "0"
                try:
                    offset = int(raw_from)
                except ValueError as exc:
                    raise ValueError("некорректный параметр from") from exc
                self.json({"job": job.snapshot(max(0, offset))})
                return
            if tail == "cancel" and method == "POST":
                job.cancel()
                self.json({"job": job.snapshot(0)})
                return
            if tail == "artifact" and method == "GET":
                name = (query.get("name") or [""])[0]
                target = os.path.abspath(os.path.join(job.dir, name))
                if not target.startswith(os.path.abspath(job.dir) + os.sep):
                    raise ValueError("недопустимый путь")
                self.send_file(target)
                return

        # ---- misc
        if path == "/api/export-file" and method == "POST":
            body = self.json_body()
            raw_path = str(body.get("path") or "")
            if not raw_path or not os.path.isabs(raw_path):
                raise ValueError("нужен абсолютный путь сохранения")
            target = os.path.abspath(raw_path)
            if not app.consume_export_path(target):
                raise ForbiddenError("путь сохранения не подтверждён системным диалогом")
            parent = os.path.dirname(target)
            if not os.path.isdir(parent):
                raise ValueError("папка для сохранения не существует")
            if os.path.isdir(target):
                raise ValueError("нельзя перезаписать папку")
            if "content" in body:
                data = str(body.get("content") or "").encode("utf-8")
            elif body.get("url"):
                url = str(body.get("url") or "")
                if not url.startswith("/api/"):
                    raise ValueError("можно сохранять только файлы приложения")
                data = app.resolve_internal_url(url)
            else:
                raise ValueError("не переданы данные для сохранения")
            try:
                with open(target, "wb") as fh:
                    fh.write(data)
            except PermissionError as exc:
                raise ForbiddenError(f"нет прав на запись в выбранную папку ({parent})") from exc
            self.json({"ok": True, "path": target, "size": len(data)})
            return
        if path == "/api/reveal" and method == "POST":
            if os.name == "nt":
                os.startfile(store.data_dir)  # noqa: S606
            elif sys.platform == "darwin":
                import subprocess
                try:
                    subprocess.Popen(
                        ["open", store.data_dir],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                except OSError:
                    pass
            else:
                import subprocess
                try:
                    subprocess.Popen(
                        ["xdg-open", store.data_dir],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                except OSError:
                    pass
            self.json({"ok": True, "path": store.data_dir})
            return
        if path == "/api/shutdown" and method == "POST":
            self.json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        self.error("Неизвестный запрос", 404)


def make_server(app: App, host: str = "127.0.0.1", port: int = 8770):
    Handler.app = app

    class InkServer(ThreadingHTTPServer):
        allow_reuse_address = False
        daemon_threads = True

    httpd = InkServer((host, port), Handler)
    return httpd


def main():
    import argparse

    ap = argparse.ArgumentParser(description="Inkfont server")
    ap.add_argument("--port", type=int, default=int(os.environ.get("INKFONT_PORT", 8770)))
    ap.add_argument("--data", default="")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()
    app = App(args.data or None)
    httpd = make_server(app, "127.0.0.1", args.port)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"[inkfont] {url}  data={app.store.data_dir}")
    if not args.no_open:
        import webbrowser
        threading.Timer(0.7, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
