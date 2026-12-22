"""Thin, cancellable wrappers around the vendored handwriting-plotter scripts.

The app owns the font model, but the heavy raster/scan/fontTools work stays in
the skill scripts that were proven on real specimens.  Every call is a
subprocess with UTF-8 output, a per-job log and an optional cancel hook.
"""

from __future__ import annotations

import glob
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    BUNDLE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    EXE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))
    EXE_DIR = BUNDLE_DIR

SKILL_SCRIPTS = os.path.join(BUNDLE_DIR, "vendor", "skill", "scripts")
TOOLS_DIR = os.path.join(BUNDLE_DIR, "vendor", "app")
RUNTIME_DIR = os.path.join(EXE_DIR, "runtime")


def runtime_python() -> str | None:
    candidates = (
        [os.path.join(RUNTIME_DIR, "python.exe")]
        if os.name == "nt"
        else [
            os.path.join(RUNTIME_DIR, "bin", "python3"),
            os.path.join(RUNTIME_DIR, "bin", "python"),
        ]
    )
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def python_exe() -> str:
    """Child scripts need a real python interpreter even in a frozen build."""
    bundled = runtime_python()
    if bundled:
        return bundled
    if FROZEN:
        if os.name != "nt":
            found = shutil.which("python3") or shutil.which("python")
            if found:
                return found
            raise ScriptError("Python 3 не найден (ни runtime/bin/python3, ни системный python3)")
        raise ScriptError("встроенный Python не найден (runtime\\python.exe)")
    exe = sys.executable
    if os.name == "nt" and exe.lower().endswith("pythonw.exe"):
        alt = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.isfile(alt):
            return alt
    return exe


class ScriptError(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


def _candidate_libs():
    here = BUNDLE_DIR
    parent = os.path.dirname(here)
    cands = [
        os.environ.get("INKFONT_LIBS", ""),
        os.path.join(RUNTIME_DIR, "Lib", "site-packages"),
        *sorted(glob.glob(os.path.join(RUNTIME_DIR, "lib", "python*", "site-packages"))),
        os.path.join(here, "vendor", "pylibs"),
        os.path.join(here, ".venv", "Lib", "site-packages"),
        *sorted(glob.glob(os.path.join(here, ".venv", "lib", "python*", "site-packages"))),
        os.path.join(parent, ".pylibs"),
        os.path.join(parent, ".venv", "Lib", "site-packages"),
        os.path.join(parent, ".venv", "lib", "site-packages"),
        *sorted(glob.glob(os.path.join(parent, ".venv", "lib", "python*", "site-packages"))),
    ]
    return cands


def lib_dirs() -> list[str]:
    out = []
    for path in _candidate_libs():
        if path and os.path.isdir(path) and path not in out:
            out.append(os.path.abspath(path))
    return out


def bootstrap_libs() -> list[str]:
    """Expose third-party libraries in a source run; packaged runs use runtime/."""
    dirs = lib_dirs()
    if not FROZEN:
        for path in dirs:
            if path not in sys.path:
                sys.path.append(path)
    return dirs


_CAPS_CACHE: dict | None = None
_CAPS_LOCK = threading.Lock()

_PROBE = (
    "import json\n"
    "mods=['fontTools','pymupdf','numpy','PIL','lxml','pyphen']\n"
    "out={}\n"
    "for m in mods:\n"
    "    try:\n"
    "        __import__(m); out[m]=True\n"
    "    except Exception:\n"
    "        out[m]=False\n"
    "print(json.dumps(out))\n"
)


def _pack_caps(caps: dict[str, bool]) -> dict:
    return {
        "ttf": caps["fontTools"],
        "from_ttf": all(caps[k] for k in ("fontTools", "numpy", "PIL")),
        "scan": all(caps[k] for k in ("pymupdf", "numpy", "PIL")),
        "specimen": caps["pymupdf"],
        "pdf": caps["pymupdf"],
        "modules": caps,
    }


def capabilities_fast() -> dict:
    """Instant non-blocking check based on installed package directories (used during startup)."""
    if _CAPS_CACHE is not None:
        return _CAPS_CACHE
    modules = ("fontTools", "pymupdf", "numpy", "PIL", "lxml", "pyphen")
    if FROZEN and runtime_python():
        search = lib_dirs()
        caps = {}
        for m in modules:
            alt = "fitz" if m == "pymupdf" else m
            caps[m] = any(
                os.path.exists(os.path.join(d, m))
                or os.path.exists(os.path.join(d, alt))
                or os.path.exists(os.path.join(d, m + ".py"))
                for d in search
            )
        return _pack_caps(caps)
    return capabilities()


def capabilities() -> dict:
    """Check the runtime that will actually execute skill scripts."""
    global _CAPS_CACHE
    if _CAPS_CACHE is not None:
        return _CAPS_CACHE
    with _CAPS_LOCK:
        if _CAPS_CACHE is not None:
            return _CAPS_CACHE
        caps = {}
        if FROZEN and runtime_python():
            try:
                proc = subprocess.run(
                    [python_exe(), "-c", _PROBE],
                    cwd=EXE_DIR,
                    env=_env(),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=20,
                    creationflags=_creation_flags(),
                )
                lines = (proc.stdout or "").strip().splitlines()
                caps = json.loads(lines[-1]) if lines else {}
            except Exception:
                caps = {}
            modules = ("fontTools", "pymupdf", "numpy", "PIL", "lxml", "pyphen")
            caps = {m: bool(caps.get(m, False)) for m in modules} if caps else {m: False for m in modules}
        else:
            bootstrap_libs()
            for module in ("fontTools", "pymupdf", "numpy", "PIL", "lxml", "pyphen"):
                try:
                    __import__(module)
                    caps[module] = True
                except Exception:
                    caps[module] = False
        _CAPS_CACHE = _pack_caps(caps)
        return _CAPS_CACHE


def _env() -> dict:
    env = dict(os.environ)
    paths = lib_dirs() + [SKILL_SCRIPTS, TOOLS_DIR, BUNDLE_DIR]
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env.pop("PYTHONHOME", None)
    return env


def _creation_flags() -> int:
    if os.name == "nt":
        return 0x08000000  # CREATE_NO_WINDOW
    return 0


def run_python_file(path: str, args: list[str], log=None, cancel=None,
                    timeout: float | None = None) -> str:
    """Run a Python helper with the app's runtime, streaming its output."""
    if not os.path.isfile(path):
        raise ScriptError(f"нет скрипта: {os.path.basename(path)}")
    log = log or (lambda _m: None)
    cmd = [python_exe(), "-u", "-X", "utf8", path] + [str(a) for a in args]
    log("$ " + " ".join([os.path.basename(cmd[0])] + cmd[1:]))
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=os.path.dirname(path) or BUNDLE_DIR,
            env=_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=_creation_flags(),
        )
    except OSError as exc:
        raise ScriptError(f"не удалось запустить Python: {exc}") from exc
    if cancel is not None:
        cancel.attach(proc)
    start = time.time()
    tail: list[str] = []
    out_q: queue.Queue[str | None] = queue.Queue()

    def _reader():
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                out_q.put(raw_line)
        except Exception:
            pass
        finally:
            out_q.put(None)

    threading.Thread(target=_reader, daemon=True).start()
    eof = False
    try:
        while not eof:
            try:
                item = out_q.get(timeout=0.2)
                if item is None:
                    eof = True
                else:
                    line = item.rstrip("\r\n")
                    if line:
                        log(line)
                        tail.append(line)
                        if len(tail) > 40:
                            tail.pop(0)
            except queue.Empty:
                pass
            if cancel is not None and cancel.is_set():
                proc.terminate()
                raise Cancelled("остановлено пользователем")
            if timeout and time.time() - start > timeout:
                proc.terminate()
                raise ScriptError(f"скрипт не уложился в {timeout:.0f} с")
        rc = proc.wait(timeout=5)
    finally:
        if proc.poll() is None:
            proc.kill()
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:
                pass
        if cancel is not None:
            cancel.detach(proc)
    if rc != 0:
        detail = " / ".join(tail[-4:]) if tail else f"код {rc}"
        raise ScriptError(f"{os.path.basename(path)}: {detail}")
    return "\n".join(tail)


def run_script(script: str, args: list[str], log=None, cancel=None,
               timeout: float | None = None) -> str:
    """Run one vendored skill script."""
    return run_python_file(os.path.join(SKILL_SCRIPTS, script), args,
                           log=log, cancel=cancel, timeout=timeout)


def run_tool(tool: str, args: list[str], log=None, cancel=None,
             timeout: float | None = None) -> str:
    """Run one of the app's small helper scripts (PDF previews, image packing)."""
    return run_python_file(os.path.join(TOOLS_DIR, tool), args,
                           log=log, cancel=cancel, timeout=timeout)


# --------------------------------------------------------------------------- specimen


SPECIMEN_GROUPS = [
    {"id": "cyrillic", "title": "Кириллица", "sample": "А–Я, а–я, Ёё", "default": True, "chars": 66, "pages": 4},
    {"id": "latin", "title": "Латиница (English)", "sample": "A–Z, a–z", "default": True, "chars": 52, "pages": 2},
    {"id": "digits_punct", "title": "Цифры и базовая пунктуация", "sample": "0–9 . , ; : ! ? — «» % № + =", "default": True, "chars": 32, "pages": 2},
    {"id": "ascii_ext", "title": "Скобки и знаки ASCII", "sample": "< > [ ] { } | _ ~ \\ @ # $ & ^ `", "default": False, "chars": 16, "pages": 1},
    {"id": "greek", "title": "Греческий алфавит", "sample": "Α–Ω, α–ω (Δ Σ ρ φ π λ μ…)", "default": False, "chars": 48, "pages": 2},
    {"id": "arrows", "title": "Стрелки (химия и схемы)", "sample": "→ ← ↑ ↓ ↔ ↕ ⇄ ⇆ ⇒ ⇐ ⇔ ↗ ↘", "default": False, "chars": 13, "pages": 1},
    {"id": "superscripts", "title": "Верхние индексы", "sample": "⁰ ¹ ² ³ ⁴ ⁵ ⁶ ⁷ ⁸ ⁹ ⁺ ⁻ ⁿ ᵐ ˣ", "default": False, "chars": 18, "pages": 1},
    {"id": "subscripts", "title": "Нижние индексы", "sample": "₀ ₁ ₂ ₃ ₄ ₅ ₆ ₇ ₈ ₉ ₊ ₋ ₐ ₑ ᵢ ₙ ₓ", "default": False, "chars": 20, "pages": 1},
    {"id": "math", "title": "Математика и физика", "sample": "· × ÷ ± ≠ ≈ ≤ ≥ ∞ √ ∠ ° ½ ‖ ∂ ∫", "default": False, "chars": 19, "pages": 1},
    {"id": "typography", "title": "Типографика и маркеры", "sample": "• ◦ ▪ § © ® ™ € ₽", "default": False, "chars": 9, "pages": 1},
    {"id": "practice", "title": "Соединения, слова и текст", "sample": "4 листа практики (рус. связки)", "default": True, "chars": 0, "pages": 4},
]
SPECIMEN_GROUP_IDS = [g["id"] for g in SPECIMEN_GROUPS]
DEFAULT_SPECIMEN_GROUPS = [g["id"] for g in SPECIMEN_GROUPS if g["default"]]


def normalize_specimen_groups(groups: list[str] | None) -> list[str]:
    if not groups:
        return list(DEFAULT_SPECIMEN_GROUPS)
    clean = [str(g).strip() for g in groups if str(g).strip()]
    if "all" in clean:
        return list(SPECIMEN_GROUP_IDS)
    unknown = [g for g in clean if g not in SPECIMEN_GROUP_IDS]
    if unknown:
        raise ValueError(f"неизвестные группы символов: {', '.join(unknown)}")
    chosen = [g for g in SPECIMEN_GROUP_IDS if g in set(clean)]
    if not chosen:
        raise ValueError("выберите хотя бы одну группу символов")
    glyph_groups = [g for g in chosen if g != "practice"]
    if not glyph_groups:
        raise ValueError("выберите хотя бы одну группу символов (кроме листов практики)")
    return chosen


def make_specimen(pdf_path: str, groups: list[str] | None = None,
                  log=None, cancel=None) -> None:
    os.makedirs(os.path.dirname(pdf_path) or ".", exist_ok=True)
    args = [pdf_path]
    if groups:
        args += ["--groups", ",".join(groups)]
    run_script("make_specimen.py", args, log=log, cancel=cancel, timeout=180)


def render_pdf_pages(pdf_path: str, out_dir: str, dpi: int = 90,
                     max_pages: int = 40, log=None) -> list[str]:
    """Rasterise PDF pages with the bundled runtime (PyMuPDF)."""
    os.makedirs(out_dir, exist_ok=True)
    run_tool("pdf_tools.py", ["preview", pdf_path, out_dir,
                              "--dpi", str(dpi), "--max", str(max_pages)],
             log=log, timeout=300)
    files = sorted(
        os.path.join(out_dir, name) for name in os.listdir(out_dir)
        if name.startswith("page_") and name.endswith(".png"))
    if log:
        log(f"превью: {len(files)} стр.")
    return files


def image_to_pdf(images: list[str], pdf_path: str, log=None) -> None:
    """Place photos/scans on A4 pages with a small margin, one page each."""
    run_tool("pdf_tools.py", ["images", pdf_path] + list(images),
             log=log, timeout=600)


def pdf_page_count(path: str) -> int:
    out = run_tool("pdf_tools.py", ["count", path], timeout=120)
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.isdigit():
            return int(line)
    raise ScriptError("не удалось определить число страниц PDF")


# --------------------------------------------------------------------------- repair


def repair_font(src: str, out_svg: str, family: str, log=None, cancel=None) -> None:
    run_script("font_repair.py", [src, "--out", out_svg, "--family", family],
               log=log, cancel=cancel, timeout=240)


def convert_ttf(src: str, out_svg: str, family: str, charset: str,
                report: str, qa_dir: str = "", log=None, cancel=None) -> None:
    """Convert an outlined TTF/OTF into one-line pen strokes (raster skeleton)."""
    args = [src, "--out", out_svg, "--family", family,
            "--charset", charset, "--report", report]
    if qa_dir:
        args += ["--qa-dir", qa_dir]
    run_tool("ttf2line.py", args, log=log, cancel=cancel, timeout=1800)


# --------------------------------------------------------------------------- scan pipeline


def extract_scan(pdf: str, out_json: str, map_json: str, dpi: int = 400,
                 qa_dir: str = "", pages: str = "", log=None, cancel=None) -> None:
    args = [pdf, out_json, "--dpi", str(dpi), "--map", map_json]
    if qa_dir:
        args += ["--qa", qa_dir]
    if pages:
        args += ["--pages", pages]
    run_script("extract_scan.py", args, log=log, cancel=cancel, timeout=3600)


def build_scan_font(glyphs_json: str, out_svg: str, family: str, log=None,
                    cancel=None) -> None:
    run_script("build_scan_font.py", [glyphs_json, "--out", out_svg,
                                      "--family", family],
               log=log, cancel=cancel, timeout=240)


def make_ttf(svg: str, out_ttf: str, name: str, pen_mm: float = 0.45,
             log=None, cancel=None) -> None:
    run_script("make_ttf.py", [svg, "--out", out_ttf, "--name", name,
                               "--pen-mm", str(pen_mm)],
               log=log, cancel=cancel, timeout=300)


def make_variants(svg: str, out_json: str, family: str, log=None,
                  cancel=None, style: str = "vivid") -> None:
    style = style if style in ("classic", "vivid") else "vivid"
    run_script("make_variants.py", [svg, out_json, style], log=log, cancel=cancel,
               timeout=300)
    try:
        with open(out_json, encoding="utf-8") as fh:
            data = json.load(fh)
        data["family"] = family
        with open(out_json, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except Exception:
        pass


def fix_glyphs_script(svg: str, out_svg: str, bridge: float = 22.0,
                      log=None, cancel=None) -> None:
    run_script("fix_glyphs.py", [svg, "--out", out_svg, "--bridge", str(bridge)],
               log=log, cancel=cancel, timeout=180)


def simplify_script(svg: str, out_svg: str, eps: float = 12.0,
                    log=None, cancel=None) -> None:
    run_script("simplify_font.py", [svg, "--out", out_svg, "--eps", str(eps)],
               log=log, cancel=cancel, timeout=180)


# --------------------------------------------------------------------------- misc


def empty_glyph_report(glyphs_json: str) -> tuple[list[str], int]:
    with open(glyphs_json, encoding="utf-8") as fh:
        data = json.load(fh)
    empty = [ch for ch, v in data.items() if len(ch) == 1 and not v]
    return empty, len(data)


def copy_file(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    shutil.copyfile(src, dst)
