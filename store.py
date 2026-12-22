"""Filesystem storage for fonts, specimens, uploads and job artifacts.

Everything lives in one data directory next to the app (or INKFONT_DATA), so a
portable copy keeps its library.  Writes are atomic; each font keeps a small
revision history so a bad edit can be rolled back without a version control
system.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
import zipfile

import fontcore

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    BUNDLE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))
    APP_DIR = BUNDLE_DIR

SAMPLE_DIR = os.path.join(BUNDLE_DIR, "samples")
ASSETS_DIR = os.path.join(BUNDLE_DIR, "assets")
VERSION = "1.0.1"
GITHUB_REPO = "Teker325/Inkfont"
MAX_REVISIONS = 14


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


_ID_RE = re.compile(r"^[a-z]+-[0-9a-f]{8}$")


def valid_id(value: str) -> bool:
    return bool(value and _ID_RE.match(value))


_WIN_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def slug(text: str, limit: int = 40) -> str:
    text = re.sub(r"[^0-9A-Za-zА-Яа-яЁё]+", "-", text or "").strip("-").lower()
    return text[:limit] or "font"


def safe_filename(text: str, default: str = "font", limit: int = 80) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", (text or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned or cleaned.upper() in _WIN_RESERVED:
        cleaned = default
    return cleaned[:limit].strip(" .") or default


def atomic_write(path: str, data: str | bytes) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", suffix=".tmp")
    try:
        if isinstance(data, bytes):
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
        else:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def read_json(path: str, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(path: str, data) -> None:
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=1))


class Store:
    def __init__(self, data_dir: str | None = None):
        self._lock = threading.RLock()
        self.data_dir = os.path.abspath(data_dir or os.environ.get("INKFONT_DATA")
                                        or os.path.join(APP_DIR, "data"))
        self.fonts_dir = os.path.join(self.data_dir, "fonts")
        self.specimens_dir = os.path.join(self.data_dir, "specimens")
        self.uploads_dir = os.path.join(self.data_dir, "uploads")
        self.jobs_dir = os.path.join(self.data_dir, "jobs")
        self.tmp_dir = os.path.join(self.data_dir, "tmp")
        self.samples_dir = SAMPLE_DIR
        for path in (self.fonts_dir, self.specimens_dir, self.uploads_dir,
                     self.jobs_dir, self.tmp_dir):
            os.makedirs(path, exist_ok=True)
        self.clean_tmp(max_age=600)
        self.state = read_json(os.path.join(self.data_dir, "state.json"), {}) or {}

    def clean_tmp(self, max_age: float = 600.0) -> None:
        if not os.path.isdir(self.tmp_dir):
            return
        cutoff = time.time() - max(0.0, max_age)
        for name in os.listdir(self.tmp_dir):
            p = os.path.join(self.tmp_dir, name)
            try:
                if os.path.isfile(p) and os.path.getmtime(p) < cutoff:
                    os.unlink(p)
            except OSError:
                pass

    # ------------------------------------------------------------------ fonts
    def font_dir(self, fid: str) -> str:
        if not valid_id(fid):
            raise ValueError("некорректный id шрифта")
        return os.path.join(self.fonts_dir, fid)

    def font_svg_path(self, fid: str) -> str:
        return os.path.join(self.font_dir(fid), "font.svg")

    def _normalize_rebuild_flags(self, fid: str, meta: dict) -> dict:
        fdir = self.font_dir(fid)
        svg_path = os.path.join(fdir, "font.svg")
        ttf_path = os.path.join(fdir, "font.ttf")
        var_path = os.path.join(fdir, "variants.json")
        has_ttf = os.path.isfile(ttf_path)
        has_var = os.path.isfile(var_path)
        meta["has_ttf"] = has_ttf
        meta["has_variants"] = has_var
        svg_mt = os.path.getmtime(svg_path) if os.path.isfile(svg_path) else 0.0
        if not has_ttf:
            meta["ttf_stale"] = False
        elif "ttf_stale" not in meta:
            try:
                meta["ttf_stale"] = svg_mt > os.path.getmtime(ttf_path) + 2.0
            except OSError:
                meta["ttf_stale"] = False
        else:
            meta["ttf_stale"] = bool(meta["ttf_stale"])

        if not has_var:
            meta["variants_stale"] = False
        elif "variants_stale" not in meta:
            try:
                meta["variants_stale"] = svg_mt > os.path.getmtime(var_path) + 2.0
            except OSError:
                meta["variants_stale"] = False
        else:
            meta["variants_stale"] = bool(meta["variants_stale"])

        meta["needs_rebuild"] = bool(meta["ttf_stale"] or meta["variants_stale"])
        return meta

    def font_meta(self, fid: str) -> dict | None:
        if not valid_id(fid):
            return None
        meta = read_json(os.path.join(self.font_dir(fid), "meta.json"))
        if not meta:
            return None
        return self._normalize_rebuild_flags(fid, meta)

    def load_font(self, fid: str) -> fontcore.Font:
        path = self.font_svg_path(fid)
        if not os.path.isfile(path):
            raise FileNotFoundError("шрифт не найден")
        return fontcore.load_font(path, allow_empty=True)

    def list_fonts(self) -> list[dict]:
        items = []
        if not os.path.isdir(self.fonts_dir):
            return items
        for name in os.listdir(self.fonts_dir):
            if not valid_id(name):
                continue
            meta = self.font_meta(name)
            if meta:
                items.append(meta)
        items.sort(key=lambda m: m.get("updated", ""), reverse=True)
        return items

    def create_font(self, font: fontcore.Font, name: str | None = None,
                    source: str = "import", origin: dict | None = None,
                    font_id: str | None = None) -> dict:
        with self._lock:
            fid = font_id or new_id("font")
            if font_id and os.path.exists(self.font_dir(fid)):
                raise FileExistsError("шрифт с таким id уже есть")
            fdir = self.font_dir(fid)
            os.makedirs(os.path.join(fdir, "revisions"), exist_ok=True)
            fontcore.save_font(font, os.path.join(fdir, "font.svg"))
            meta = {
                "id": fid,
                "name": (name or font.family or "Без названия").strip(),
                "family": font.family,
                "created": now_iso(),
                "updated": now_iso(),
                "source": source,
                "origin": origin or {},
                "revisions": 0,
                "has_ttf": False,
                "has_variants": False,
                "ttf_stale": False,
                "variants_stale": False,
                "needs_rebuild": False,
            }
            self._refresh_meta(fid, font, meta)
            write_json(os.path.join(fdir, "meta.json"), meta)
            self.write_preview(fid, font)
            return meta

    def save_font(self, fid: str, font: fontcore.Font, reason: str = "правка") -> dict:
        with self._lock:
            fdir = self.font_dir(fid)
            meta = self.font_meta(fid)
            if meta is None:
                raise FileNotFoundError("шрифт не найден")
            old = os.path.join(fdir, "font.svg")
            if os.path.isfile(old):
                self._snapshot(fid, old, reason)
            fontcore.save_font(font, old)
            if os.path.isfile(os.path.join(fdir, "font.ttf")):
                meta["ttf_stale"] = True
            if os.path.isfile(os.path.join(fdir, "variants.json")):
                meta["variants_stale"] = True
            meta["family"] = font.family
            meta["updated"] = now_iso()
            self._refresh_meta(fid, font, meta)
            write_json(os.path.join(fdir, "meta.json"), meta)
            self.write_preview(fid, font)
            return meta

    def mark_ttf_built(self, fid: str, name: str, size: int) -> dict:
        with self._lock:
            font = self.load_font(fid)
            meta = self.font_meta(fid)
            if meta is None:
                raise FileNotFoundError("шрифт не найден")
            meta["ttf_stale"] = False
            meta["ttf_built_at"] = now_iso()
            meta["ttf_size"] = size
            meta["ttf_name"] = name
            self._refresh_meta(fid, font, meta)
            write_json(os.path.join(self.font_dir(fid), "meta.json"), meta)
            return meta

    def mark_variants_built(self, fid: str) -> dict:
        with self._lock:
            font = self.load_font(fid)
            meta = self.font_meta(fid)
            if meta is None:
                raise FileNotFoundError("шрифт не найден")
            meta["variants_stale"] = False
            meta["variants_built_at"] = now_iso()
            self._refresh_meta(fid, font, meta)
            write_json(os.path.join(self.font_dir(fid), "meta.json"), meta)
            return meta

    def clear_variants(self, fid: str) -> dict:
        with self._lock:
            vpath = os.path.join(self.font_dir(fid), "variants.json")
            if os.path.isfile(vpath):
                os.unlink(vpath)
            font = self.load_font(fid)
            meta = self.font_meta(fid)
            if meta is None:
                raise FileNotFoundError("шрифт не найден")
            meta["variants_stale"] = False
            meta.pop("variants_built_at", None)
            self._refresh_meta(fid, font, meta)
            write_json(os.path.join(self.font_dir(fid), "meta.json"), meta)
            return meta

    def _refresh_meta(self, fid: str, font: fontcore.Font, meta: dict) -> None:
        stats = font.stats()
        report = fontcore.validate(font)
        meta["stats"] = stats
        meta["metrics"] = report["metrics"]
        meta["score"] = report["score"]
        meta["missing"] = len(report["missing"])
        meta["updated"] = now_iso()
        self._normalize_rebuild_flags(fid, meta)
        meta["revisions"] = self._revision_count(fid)

    def write_preview(self, fid: str, font: fontcore.Font) -> None:
        try:
            svg = fontcore.preview_svg(font)
            atomic_write(os.path.join(self.font_dir(fid), "preview.svg"), svg)
        except Exception:
            pass

    def _snapshot(self, fid: str, path: str, reason: str) -> None:
        rev_dir = os.path.join(self.font_dir(fid), "revisions")
        os.makedirs(rev_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        rev_id = f"rev-{stamp}-{uuid.uuid4().hex[:6]}"
        target = os.path.join(rev_dir, f"{rev_id}.svg")
        try:
            shutil.copyfile(path, target)
            index_path = os.path.join(rev_dir, "index.json")
            index = read_json(index_path, []) or []
            index.append({
                "id": rev_id,
                "file": os.path.basename(target),
                "time": now_iso(),
                "reason": reason,
                "size": os.path.getsize(target),
            })
            index = index[-MAX_REVISIONS:]
            write_json(index_path, index)
            keep = {item.get("file") for item in index if isinstance(item, dict) and item.get("file")}
            for fname in os.listdir(rev_dir):
                if fname.endswith(".svg") and fname not in keep:
                    try:
                        os.unlink(os.path.join(rev_dir, fname))
                    except OSError:
                        pass
        except OSError:
            pass

    def list_revisions(self, fid: str) -> list[dict]:
        rev_dir = os.path.join(self.font_dir(fid), "revisions")
        index_path = os.path.join(rev_dir, "index.json")
        raw = read_json(index_path, []) or []
        out = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            fname = os.path.basename(str(entry.get("file") or ""))
            if not fname.endswith(".svg"):
                continue
            fpath = os.path.join(rev_dir, fname)
            if not os.path.isfile(fpath):
                continue
            rid = str(entry.get("id") or os.path.splitext(fname)[0])
            try:
                sz = int(entry.get("size") or os.path.getsize(fpath))
            except OSError:
                sz = 0
            out.append({
                "id": rid,
                "file": fname,
                "time": str(entry.get("time") or ""),
                "reason": str(entry.get("reason") or "правка"),
                "size": sz,
            })
        out.reverse()
        return out

    def restore_revision(self, fid: str, rev_id: str) -> dict:
        with self._lock:
            meta = self.font_meta(fid)
            if meta is None:
                raise FileNotFoundError("шрифт не найден")
            rev_id = (rev_id or "").strip()
            if not rev_id:
                raise ValueError("не указана версия для отката")
            revs = self.list_revisions(fid)
            chosen = next((r for r in revs if r["id"] == rev_id or r["file"] == rev_id), None)
            if not chosen:
                raise KeyError("версия не найдена")
            rev_path = os.path.join(self.font_dir(fid), "revisions", chosen["file"])
            if not os.path.isfile(rev_path):
                raise FileNotFoundError("файл версии не найден")
            restored = fontcore.load_font(rev_path, allow_empty=True)
            label = chosen.get("time") or chosen["id"]
            return self.save_font(fid, restored, reason=f"откат к {label}")

    def _revision_count(self, fid: str) -> int:
        return len(self.list_revisions(fid))

    def delete_font(self, fid: str) -> None:
        with self._lock:
            path = self.font_dir(fid)
            if os.path.isdir(path):
                shutil.rmtree(path)

    def rename_font(self, fid: str, name: str | None = None,
                    family: str | None = None) -> dict:
        with self._lock:
            meta = self.font_meta(fid)
            if meta is None:
                raise FileNotFoundError("шрифт не найден")
            font = self.load_font(fid)
            fdir = self.font_dir(fid)
            if family and family.strip() and family.strip() != font.family:
                old_svg = self.font_svg_path(fid)
                if os.path.isfile(old_svg):
                    self._snapshot(fid, old_svg, "смена семейства")
                font.family = family.strip()
                meta["family"] = font.family
                fontcore.save_font(font, old_svg)
                if os.path.isfile(os.path.join(fdir, "font.ttf")):
                    meta["ttf_stale"] = True
                vpath = os.path.join(fdir, "variants.json")
                if os.path.isfile(vpath):
                    vdata = read_json(vpath, {})
                    if isinstance(vdata, dict):
                        vdata["family"] = font.family
                        write_json(vpath, vdata)
            if name and name.strip():
                meta["name"] = name.strip()
            meta["updated"] = now_iso()
            self._refresh_meta(fid, font, meta)
            write_json(os.path.join(fdir, "meta.json"), meta)
            return meta

    def duplicate_font(self, fid: str, name: str | None = None,
                       family: str | None = None) -> dict:
        """Save the current font as an independent new library item."""
        with self._lock:
            meta = self.font_meta(fid)
            if meta is None:
                raise FileNotFoundError("шрифт не найден")
            font = self.load_font(fid)
            old_family = font.family
            if family and family.strip():
                font.family = family.strip()
            family_changed = font.family != old_family
            new_name = (name or "").strip() or f"{meta['name']} — копия"
            new_meta = self.create_font(
                font, name=new_name, source="копия",
                origin={"duplicated_from": fid, "from_name": meta["name"]})
            new_dir = self.font_dir(new_meta["id"])
            src_ttf = os.path.join(self.font_dir(fid), "font.ttf")
            if os.path.isfile(src_ttf):
                shutil.copyfile(src_ttf, os.path.join(new_dir, "font.ttf"))
                new_meta["ttf_stale"] = True if family_changed else bool(meta.get("ttf_stale", False))
            src_variants = os.path.join(self.font_dir(fid), "variants.json")
            if os.path.isfile(src_variants):
                variants = read_json(src_variants, {})
                if isinstance(variants, dict):
                    variants["family"] = font.family
                    write_json(os.path.join(new_dir, "variants.json"), variants)
                    new_meta["variants_stale"] = bool(meta.get("variants_stale", False))
            self._refresh_meta(new_meta["id"], font, new_meta)
            write_json(os.path.join(new_dir, "meta.json"), new_meta)
            return self.font_meta(new_meta["id"])

    def font_zip(self, fid: str) -> str:
        meta = self.font_meta(fid)
        if meta is None:
            raise FileNotFoundError("шрифт не найден")
        font = self.load_font(fid)
        fdir = self.font_dir(fid)
        self.clean_tmp(max_age=600)
        os.makedirs(self.tmp_dir, exist_ok=True)
        out = os.path.join(self.tmp_dir, f"{fid}-{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:6]}.zip")
        stem = safe_filename(meta.get("name") or font.family or "font")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"{stem}.svg", fontcore.font_to_svg(font))
            ttf = os.path.join(fdir, "font.ttf")
            if os.path.isfile(ttf):
                zf.write(ttf, f"{stem}.ttf")
            variants = os.path.join(fdir, "variants.json")
            if os.path.isfile(variants):
                zf.write(variants, f"{stem}.variants.json")
            for i, svg in enumerate(fontcore.alphabet_svgs(font), 1):
                zf.writestr(f"alphabet-{i}.svg", svg)
            zf.writestr("README.txt", self._font_readme(meta, font, stem))
        return out

    def _font_readme(self, meta: dict, font: fontcore.Font, stem: str = "font") -> str:
        notes = ""
        if meta.get("ttf_stale") or meta.get("variants_stale"):
            stale_parts = []
            if meta.get("ttf_stale"):
                stale_parts.append("TTF")
            if meta.get("variants_stale"):
                stale_parts.append("variants.json")
            notes = f"\nВНИМАНИЕ: шрифт изменялся после сборки {', '.join(stale_parts)} — рекомендуется пересобрать их в Inkfont.\n"
        return (
            f"{meta['name']}\n"
            f"Семейство: {font.family}\n"
            f"Глифов: {len(font.glyphs)}\n"
            f"x-height: {font.x_height} · cap-height: {font.cap_height}\n"
            f"Создано в Inkfont {VERSION}\n"
            f"{notes}\n"
            f"{stem}.svg — однолинейный SVG-шрифт для Inkscape (Текст Хёрши) и Handwrite-plot:\n"
            "  положите файл в share\\inkscape\\extensions\\svg_fonts\n"
            "  или укажите путь в настройках расширения.\n\n"
            f"{stem}.ttf — обычный контурный шрифт (перо 0.45 мм) для Word/просмотра.\n"
            f"{stem}.variants.json — 5 начертаний на букву (подхватывается автоматически рядом с {stem}.svg).\n"
        )

    # ------------------------------------------------------------------ specimens
    def specimen_dir(self, sid: str) -> str:
        if not valid_id(sid):
            raise ValueError("некорректный id прописей")
        return os.path.join(self.specimens_dir, sid)

    def create_specimen(self, name: str, pdf: str, map_json: str,
                        previews: list[str], groups: list[str] | None = None) -> dict:
        sid = new_id("spec")
        sdir = self.specimen_dir(sid)
        os.makedirs(os.path.join(sdir, "previews"), exist_ok=True)
        shutil.copyfile(pdf, os.path.join(sdir, "specimen.pdf"))
        shutil.copyfile(map_json, os.path.join(sdir, "map.json"))
        page_count = 0
        for idx, src in enumerate(previews, 1):
            dst = os.path.join(sdir, "previews", f"page_{idx:02d}.png")
            shutil.copyfile(src, dst)
            page_count += 1
        map_data = read_json(map_json, {}) or {}
        spec_groups = list(groups) if groups else list(map_data.get("groups") or [])
        meta = {
            "id": sid,
            "name": (name or "Прописи").strip(),
            "created": now_iso(),
            "pages": page_count,
            "chars": self._map_char_count(map_json),
            "groups": spec_groups,
            "previews": [f"previews/page_{i:02d}.png" for i in range(1, page_count + 1)],
        }
        write_json(os.path.join(sdir, "meta.json"), meta)
        return meta

    def _map_char_count(self, map_json: str) -> int:
        data = read_json(map_json, {}) or {}
        n = 0
        for page in data.get("pages", []):
            if page.get("kind") == "glyphs":
                n += len(page.get("chars", []))
        return n

    def list_specimens(self) -> list[dict]:
        items = []
        if not os.path.isdir(self.specimens_dir):
            return items
        for name in os.listdir(self.specimens_dir):
            if not valid_id(name):
                continue
            meta = read_json(os.path.join(self.specimen_dir(name), "meta.json"))
            if meta:
                items.append(meta)
        items.sort(key=lambda m: m.get("created", ""), reverse=True)
        return items

    def specimen_meta(self, sid: str) -> dict | None:
        if not valid_id(sid):
            return None
        return read_json(os.path.join(self.specimen_dir(sid), "meta.json"))

    # ------------------------------------------------------------------ uploads
    def upload_dir(self, uid: str) -> str:
        if not valid_id(uid):
            raise ValueError("некорректный id загрузки")
        return os.path.join(self.uploads_dir, uid)

    def save_upload(self, filename: str, data: bytes, kind: str = "font") -> dict:
        uid = new_id("up")
        udir = self.upload_dir(uid)
        os.makedirs(udir, exist_ok=True)
        filename = os.path.basename(filename or "file.bin")
        safe = re.sub(r"[^0-9A-Za-zА-Яа-яЁё._ -]+", "_", filename)[:120] or "file.bin"
        path = os.path.join(udir, safe)
        with open(path, "wb") as fh:
            fh.write(data)
        meta = {
            "id": uid,
            "name": safe,
            "kind": kind,
            "size": len(data),
            "created": now_iso(),
            "path": path,
            "pages": 0,
        }
        if safe.lower().endswith(".pdf") or kind == "pdf":
            try:
                meta["pages"] = __import__("pipeline").pdf_page_count(path)
            except Exception:
                meta["pages"] = 0
        write_json(os.path.join(udir, "meta.json"), meta)
        return meta

    def upload_meta(self, uid: str) -> dict | None:
        if not valid_id(uid):
            return None
        meta = read_json(os.path.join(self.upload_dir(uid), "meta.json"))
        if meta and not os.path.isfile(meta.get("path", "")):
            return None
        return meta

    def combine_images(self, upload_ids: list[str], name: str) -> dict:
        import pipeline

        paths = []
        for uid in upload_ids:
            meta = self.upload_meta(uid)
            if not meta:
                raise FileNotFoundError("загрузка не найдена")
            paths.append(meta["path"])
        if not paths:
            raise ValueError("не выбрано ни одной страницы")
        uid = new_id("up")
        udir = self.upload_dir(uid)
        os.makedirs(udir, exist_ok=True)
        pdf_path = os.path.join(udir, "scan.pdf")
        pipeline.image_to_pdf(paths, pdf_path)
        meta = {
            "id": uid,
            "name": (name or "Скан").strip(),
            "kind": "scan",
            "size": os.path.getsize(pdf_path),
            "created": now_iso(),
            "path": pdf_path,
            "pages": pipeline.pdf_page_count(pdf_path),
            "sources": upload_ids,
        }
        write_json(os.path.join(udir, "meta.json"), meta)
        return meta

    # ------------------------------------------------------------------ seeding
    def seed_samples(self) -> list[dict]:
        marker = os.path.join(self.data_dir, ".seeded")
        if os.path.exists(marker):
            return []
        added = []
        folders = [
            (os.path.join(ASSETS_DIR, "fonts"), "public"),
            (os.path.join(self.samples_dir, "personal"), "personal"),
        ]
        for folder, kind in folders:
            if not os.path.isdir(folder):
                continue
            for name in sorted(os.listdir(folder)):
                if not name.lower().endswith(".svg"):
                    continue
                path = os.path.join(folder, name)
                try:
                    font = fontcore.load_font(path)
                    meta = self.create_font(font, name=font.family,
                                            source="образец",
                                            origin={"sample": name, "kind": kind})
                    var_src = os.path.splitext(path)[0] + ".variants.json"
                    if os.path.isfile(var_src):
                        shutil.copyfile(var_src, os.path.join(self.font_dir(meta["id"]), "variants.json"))
                        meta = self.mark_variants_built(meta["id"])
                    added.append(meta)
                except Exception:
                    continue
        try:
            atomic_write(marker, now_iso())
        except OSError:
            pass
        return added

    def demo_broken_font(self) -> str | None:
        for folder in (os.path.join(self.samples_dir, "broken"),
                       os.path.join(ASSETS_DIR, "broken")):
            if not os.path.isdir(folder):
                continue
            files = sorted(f for f in os.listdir(folder) if f.lower().endswith(".svg"))
            if files:
                return os.path.join(folder, files[0])
        return None

    # ------------------------------------------------------------------ jobs
    def job_dir(self, jid: str) -> str:
        if not valid_id(jid):
            raise ValueError("некорректный id задачи")
        return os.path.join(self.jobs_dir, jid)

    def new_job_dir(self) -> tuple[str, str]:
        jid = new_id("job")
        path = self.job_dir(jid)
        os.makedirs(path, exist_ok=True)
        return jid, path

    def edition(self) -> str:
        """Return 'personal' or 'public' edition."""
        for base in (APP_DIR, BUNDLE_DIR):
            marker = os.path.join(base, ".edition")
            if os.path.isfile(marker):
                try:
                    val = open(marker, encoding="utf-8").read().strip().lower()
                    if val in ("personal", "public"):
                        return val
                except OSError:
                    pass
        pdir = os.path.join(self.samples_dir, "personal")
        if os.path.isdir(pdir):
            try:
                if any(f.lower().endswith(".svg") for f in os.listdir(pdir)):
                    return "personal"
            except OSError:
                pass
        return "public"

    def data_size(self) -> int:
        now = time.time()
        cached = getattr(self, "_size_cache", None)
        if cached and now - cached[0] < 15.0:
            return cached[1]
        total = 0
        for base, dirs, files in os.walk(self.data_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".webview")]
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(base, name))
                except OSError:
                    pass
        self._size_cache = (now, total)
        return total
