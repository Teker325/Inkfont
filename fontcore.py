"""Inkfont core: single-line SVG fonts.

The module is deliberately dependency-free: parsing, geometry, validation,
font-wide operations and SVG previews all live here.  Heavy lifting that needs
fontTools / PyMuPDF is done by the vendored skill scripts in ``pipeline.py``.

Font model
----------
A font is a set of glyphs keyed by a one-character unicode string.  Every glyph
keeps its original ``d`` attribute until it is edited, so importing and saving a
font never rewrites untouched outlines (and never grows the node count).
Curves are flattened only when a glyph is opened for editing.
"""

from __future__ import annotations

import math
import re
import statistics
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Iterable

__all__ = [
    "Font", "Glyph", "SubPath", "FontError",
    "load_font", "parse_font_bytes", "save_font", "font_to_svg",
    "validate", "measure", "glyph_json", "font_summary",
    "recalc_advances", "align_uppercase", "normalize_lowercase",
    "simplify_font", "fix_glyphs_op", "fill_dots",
    "place_on_baseline", "scale_glyph", "move_glyph",
    "proof_svg", "alphabet_svgs", "preview_svg", "glyph_path_d",
    "entry_point", "exit_point", "required_chars", "missing_chars",
]

# --------------------------------------------------------------------------- constants

UPPER = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
LOWER = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
DIGITS = "0123456789"
PUNCT = ".,;:!?-–—()«»\"'№%…/*+="
LATIN_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LATIN_LOWER = "abcdefghijklmnopqrstuvwxyz"

REQUIRED_CHARS = UPPER + LOWER + DIGITS + ".,;:!?-()«»\"№%…"

TALL = set("бвёй")           # lowercase letters whose top reaches CAP
DESCENDERS = set("дзуфцщр")  # lowercase letters with a tail below the line
DOT_ONLY = {".", ":", "…"}
DOT_INSIDE = {"?", "!"}

NS = "http://www.w3.org/2000/svg"
_NUM = r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?"
_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|" + _NUM)
_CMD = set("MmLlHhVvCcSsQqTtAaZz")
_MISSING_D = "M 40 0 L 460 0 L 460 660 L 40 660 L 40 0"


class FontError(ValueError):
    """Raised when a file is not a usable single-line SVG font."""


def fmt(v: float) -> str:
    """Compact number formatting used in SVG output."""
    if not math.isfinite(v):
        return "0"
    s = f"{v:.1f}"
    if s.endswith(".0"):
        s = s[:-2]
    if s in ("-0", "-0.0"):
        s = "0"
    return s


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _f(value, default=0.0) -> float:
    if isinstance(value, bool):
        return default
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _finite(value, name: str, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(value, bool):
        raise ValueError(f"некорректное числовое значение ({name})")
    try:
        v = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"некорректное числовое значение ({name})") from exc
    if not math.isfinite(v):
        raise ValueError(f"значение {name} должно быть конечным числом")
    if lo is not None and v < lo:
        raise ValueError(f"значение {name} меньше допустимого минимума ({lo})")
    if hi is not None and v > hi:
        raise ValueError(f"значение {name} больше допустимого максимума ({hi})")
    return v


def _median(values: Iterable[float], default: float = 0.0) -> float:
    vals = [v for v in values if v is not None and math.isfinite(v)]
    return float(statistics.median(vals)) if vals else float(default)


# --------------------------------------------------------------------------- model


@dataclass
class SubPath:
    points: list[tuple[float, float]] = field(default_factory=list)
    closed: bool = False

    def bbox(self):
        if not self.points:
            return None
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        return min(xs), min(ys), max(xs), max(ys)

    def length(self) -> float:
        total = sum(math.dist(self.points[i], self.points[i + 1])
                    for i in range(len(self.points) - 1))
        if self.closed and len(self.points) >= 2:
            d_close = math.dist(self.points[-1], self.points[0])
            if d_close > 1e-6:
                total += d_close
        return total

    def to_json(self):
        return {"points": [[round(x, 2), round(y, 2)] for x, y in self.points],
                "closed": bool(self.closed)}


@dataclass
class Glyph:
    char: str
    name: str = ""
    advance: float = 500.0
    subpaths: list[SubPath] = field(default_factory=list)
    raw_d: str | None = None
    dirty: bool = False
    had_curves: bool = False
    parse_error: str = ""

    # ---------------------------------------------------------------- geometry
    def bbox(self):
        boxes = [sp.bbox() for sp in self.subpaths if sp.bbox()]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    @property
    def width(self) -> float:
        b = self.bbox()
        return (b[2] - b[0]) if b else 0.0

    @property
    def height(self) -> float:
        b = self.bbox()
        return (b[3] - b[1]) if b else 0.0

    def points(self) -> list[tuple[float, float]]:
        return [p for sp in self.subpaths for p in sp.points]

    def is_empty(self) -> bool:
        if any(len(sp.points) >= 1 for sp in self.subpaths):
            return False
        if not self.dirty and self.raw_d:
            return False
        return True

    def clone(self) -> "Glyph":
        return Glyph(self.char, self.name, self.advance,
                     [SubPath(list(sp.points), sp.closed) for sp in self.subpaths],
                     self.raw_d, self.dirty, self.had_curves, self.parse_error)

    def touch(self):
        """Mark the glyph as edited so its ``d`` is regenerated on save."""
        if self.raw_d is not None:
            self.raw_d = None
        self.parse_error = ""
        self.dirty = True

    def to_json(self, with_points=True):
        b = self.bbox()
        if len(self.char) == 1:
            code = f"U+{ord(self.char):04X}"
        elif self.char:
            code = " ".join(f"U+{ord(c):04X}" for c in self.char)
        else:
            code = ""
        data = {
            "char": self.char,
            "code": code,
            "name": self.name,
            "advance": round(self.advance, 2),
            "bbox": [round(v, 2) for v in b] if b else None,
            "strokes": len([sp for sp in self.subpaths if len(sp.points) >= 1]),
            "nodes": sum(len(sp.points) for sp in self.subpaths),
            "empty": self.is_empty(),
            "curves": bool(self.had_curves),
        }
        if self.parse_error and not self.dirty:
            data["parse_error"] = self.parse_error
        if with_points:
            data["subpaths"] = [sp.to_json() for sp in self.subpaths]
        return data


@dataclass
class Font:
    family: str = "Hand"
    upem: float = 1000.0
    ascent: float = 800.0
    descent: float = -200.0
    cap_height: float = 662.0
    x_height: float = 460.0
    default_advance: float = 500.0
    glyphs: dict[str, Glyph] = field(default_factory=dict)
    face_attrs: dict[str, str] = field(default_factory=dict)
    font_attrs: dict[str, str] = field(default_factory=dict)
    source: str = ""
    duplicates: list[str] = field(default_factory=list)

    # ---------------------------------------------------------------- helpers
    def glyph(self, ch: str) -> Glyph | None:
        return self.glyphs.get(ch)

    def get(self, ch: str) -> Glyph:
        g = self.glyphs.get(ch)
        if g is None:
            raise KeyError(ch)
        return g

    def sorted_glyphs(self) -> list[Glyph]:
        return sorted(self.glyphs.values(), key=lambda g: (len(g.char) > 1, _ord(g.char), g.char))

    def bbox(self):
        boxes = [g.bbox() for g in self.glyphs.values() if g.bbox()]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    def stats(self) -> dict:
        glyphs = [g for g in self.glyphs.values() if not g.is_empty()]
        strokes = sum(len([sp for sp in g.subpaths if len(sp.points) >= 1]) for g in glyphs)
        nodes = sum(sum(len(sp.points) for sp in g.subpaths) for g in glyphs)
        b = self.bbox()
        return {
            "glyphs": len(self.glyphs),
            "inked": len(glyphs),
            "strokes": strokes,
            "nodes": nodes,
            "avg_nodes": round(nodes / len(glyphs), 1) if glyphs else 0,
            "bbox": [round(v, 1) for v in b] if b else None,
            "cap_height": round(self.cap_height, 1),
            "x_height": round(self.x_height, 1),
            "upem": round(self.upem, 1),
        }

    def touch_all(self):
        for g in self.glyphs.values():
            g.touch()


def _ord(ch: str) -> int:
    return ord(ch[0]) if ch else 0x10FFFF


# --------------------------------------------------------------------------- path parsing


def _flatten_curve(p0, c1, c2, p1, out, steps=None):
    length = (math.dist(p0, c1) + math.dist(c1, c2) + math.dist(c2, p1))
    n = steps or max(4, min(28, int(length / 9) + 1))
    for i in range(1, n + 1):
        t = i / n
        mt = 1.0 - t
        x = mt ** 3 * p0[0] + 3 * mt * mt * t * c1[0] + 3 * mt * t * t * c2[0] + t ** 3 * p1[0]
        y = mt ** 3 * p0[1] + 3 * mt * mt * t * c1[1] + 3 * mt * t * t * c2[1] + t ** 3 * p1[1]
        out.append((x, y))


def _flatten_quad(p0, c, p1, out):
    length = math.dist(p0, c) + math.dist(c, p1)
    n = max(4, min(24, int(length / 9) + 1))
    for i in range(1, n + 1):
        t = i / n
        mt = 1.0 - t
        out.append((mt * mt * p0[0] + 2 * mt * t * c[0] + t * t * p1[0],
                    mt * mt * p0[1] + 2 * mt * t * c[1] + t * t * p1[1]))


def _arc_points(p0, rx, ry, phi_deg, large, sweep, p1, out):
    """SVG elliptical arc -> polyline (endpoint parameterisation)."""
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-9 or ry < 1e-9 or math.dist(p0, p1) < 1e-9:
        out.append(p1)
        return
    phi = math.radians(phi_deg % 360.0)
    cosp, sinp = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2.0, (p0[1] - p1[1]) / 2.0
    x1 = cosp * dx + sinp * dy
    y1 = -sinp * dx + cosp * dy
    lam = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry)
    if lam > 1.0:
        k = math.sqrt(lam)
        rx *= k
        ry *= k
    sign = -1.0 if large == sweep else 1.0
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    coef = sign * math.sqrt(max(0.0, num / den)) if den else 0.0
    cx1 = coef * rx * y1 / ry
    cy1 = -coef * ry * x1 / rx
    cx = cosp * cx1 - sinp * cy1 + (p0[0] + p1[0]) / 2.0
    cy = sinp * cx1 + cosp * cy1 + (p0[1] + p1[1]) / 2.0

    def angle(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    ux, uy = (x1 - cx1) / rx, (y1 - cy1) / ry
    vx, vy = (-x1 - cx1) / rx, (-y1 - cy1) / ry
    a0 = angle(1, 0, ux, uy)
    da = angle(ux, uy, vx, vy)
    if not sweep and da > 0:
        da -= 2 * math.pi
    elif sweep and da < 0:
        da += 2 * math.pi
    n = max(6, min(48, int(abs(da) * max(rx, ry) / 9) + 2))
    for i in range(1, n + 1):
        a = a0 + da * i / n
        x = cosp * rx * math.cos(a) - sinp * ry * math.sin(a) + cx
        y = sinp * rx * math.cos(a) + cosp * ry * math.sin(a) + cy
        out.append((x, y))


_NUM_RE = re.compile(r"\s*,?\s*([-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?)")
_FLAG_RE = re.compile(r"\s*,?\s*([01])")
_WS_COMMA_RE = re.compile(r"[\s,]+")


def parse_path(d: str) -> tuple[list[SubPath], bool]:
    """Parse an SVG path into flat subpaths.  Curves and compact arc flags are flattened."""
    s = (d or "").strip()
    if not s:
        return [], False
    pos = 0
    n_len = len(s)
    x = y = 0.0
    sx = sy = 0.0
    cmd = None
    last_cmd = ""
    last_c1 = last_c2 = None
    subpaths: list[SubPath] = []
    cur: SubPath | None = None
    had_curves = False

    def skip_ws():
        nonlocal pos
        m = _WS_COMMA_RE.match(s, pos)
        if m:
            pos = m.end()

    def read_num() -> float:
        nonlocal pos
        m = _NUM_RE.match(s, pos)
        if not m:
            snippet = s[pos:pos + 16]
            raise FontError(f"в команде пути не хватает чисел рядом с «{snippet}»")
        pos = m.end()
        return float(m.group(1))

    def nums(count: int) -> list[float]:
        return [read_num() for _ in range(count)]

    def read_flag() -> int:
        nonlocal pos
        m = _FLAG_RE.match(s, pos)
        if not m:
            snippet = s[pos:pos + 16]
            raise FontError(f"ожидался флаг дуги 0/1 рядом с «{snippet}»")
        pos = m.end()
        return int(m.group(1))

    def start(px, py):
        nonlocal cur
        if cur is not None and cur.points:
            subpaths.append(cur)
        cur = SubPath([(px, py)], False)

    while pos < n_len:
        skip_ws()
        if pos >= n_len:
            break
        ch = s[pos]
        if ch in _CMD:
            cmd = ch
            pos += 1
        elif cmd is None:
            raise FontError("путь начинается не с команды")
        c = cmd
        try:
            if c in "Mm":
                px, py = nums(2)
                if c == "m":
                    px += x
                    py += y
                start(px, py)
                x, y = px, py
                sx, sy = x, y
                cmd = "l" if c == "m" else "L"
                last_cmd = "M"
                last_c1 = last_c2 = None
            elif c in "Ll":
                px, py = nums(2)
                if c == "l":
                    px += x
                    py += y
                if cur is None:
                    start(x, y)
                cur.points.append((px, py))
                x, y = px, py
                last_cmd = "L"
                last_c1 = last_c2 = None
            elif c in "Hh":
                px, = nums(1)
                if c == "h":
                    px += x
                if cur is None:
                    start(x, y)
                cur.points.append((px, y))
                x = px
                last_cmd = "L"
                last_c1 = last_c2 = None
            elif c in "Vv":
                py, = nums(1)
                if c == "v":
                    py += y
                if cur is None:
                    start(x, y)
                cur.points.append((x, py))
                y = py
                last_cmd = "L"
                last_c1 = last_c2 = None
            elif c in "CcSs":
                had_curves = True
                if c in "Cc":
                    x1, y1, x2, y2, px, py = nums(6)
                    if c == "c":
                        x1 += x; y1 += y; x2 += x; y2 += y; px += x; py += y
                    c1 = (x1, y1)
                    c2 = (x2, y2)
                else:
                    x2, y2, px, py = nums(4)
                    if c == "s":
                        x2 += x; y2 += y; px += x; py += y
                    if last_cmd in ("C", "S") and last_c2:
                        c1 = (2 * x - last_c2[0], 2 * y - last_c2[1])
                    else:
                        c1 = (x, y)
                    c2 = (x2, y2)
                if cur is None:
                    start(x, y)
                _flatten_curve((x, y), c1, c2, (px, py), cur.points)
                x, y = px, py
                last_c1, last_c2 = c1, c2
                last_cmd = "S" if c in "Ss" else "C"
            elif c in "QqTt":
                had_curves = True
                if c in "Qq":
                    cx, cy, px, py = nums(4)
                    if c == "q":
                        cx += x; cy += y; px += x; py += y
                    ctrl = (cx, cy)
                else:
                    px, py = nums(2)
                    if c == "t":
                        px += x; py += y
                    if last_cmd in ("Q", "T") and last_c1:
                        ctrl = (2 * x - last_c1[0], 2 * y - last_c1[1])
                    else:
                        ctrl = (x, y)
                if cur is None:
                    start(x, y)
                _flatten_quad((x, y), ctrl, (px, py), cur.points)
                x, y = px, py
                last_c1 = ctrl
                last_c2 = None
                last_cmd = "T" if c in "Tt" else "Q"
            elif c in "Aa":
                had_curves = True
                rx, ry, rot = nums(3)
                large = read_flag()
                sweep = read_flag()
                px, py = nums(2)
                if c == "a":
                    px += x; py += y
                if cur is None:
                    start(x, y)
                _arc_points((x, y), rx, ry, rot, large != 0, sweep != 0,
                            (px, py), cur.points)
                x, y = px, py
                last_cmd = "A"
                last_c1 = last_c2 = None
            elif c in "Zz":
                if cur is not None:
                    cur.closed = True
                    if cur.points:
                        subpaths.append(cur)
                    cur = None
                x, y = sx, sy
                cmd = None
                last_cmd = "Z"
                last_c1 = last_c2 = None
            else:
                raise FontError(f"неизвестная команда пути: {c}")
        except (IndexError, ValueError) as exc:
            if isinstance(exc, FontError):
                raise
            raise FontError(f"не удалось разобрать путь рядом с позицией {pos}") from exc
    if cur is not None and cur.points:
        subpaths.append(cur)
    out_subpaths: list[SubPath] = []
    for sp in subpaths:
        if len(sp.points) < 2 and not sp.closed:
            continue
        deduped = _dedupe(sp.points)
        if len(deduped) >= 2:
            out_subpaths.append(sp)
        elif len(deduped) == 1:
            p0 = deduped[0]
            out_subpaths.append(SubPath([p0, p0], False))
    return out_subpaths, had_curves


# --------------------------------------------------------------------------- serialisation


def _esc(value: str) -> str:
    return (str(value).replace("&", "&amp;").replace('"', "&quot;")
            .replace("<", "&lt;").replace(">", "&gt;"))


def glyph_path_d(glyph: Glyph) -> str:
    if not glyph.dirty and glyph.raw_d:
        return glyph.raw_d
    parts = []
    for sp in glyph.subpaths:
        if not sp.points:
            continue
        pts = _dedupe(sp.points)
        if not pts:
            continue
        if len(pts) == 1:
            p0 = pts[0]
            parts.append(f"M {fmt(p0[0])} {fmt(p0[1])} L {fmt(p0[0])} {fmt(p0[1])}")
            continue
        parts.append("M " + fmt(pts[0][0]) + " " + fmt(pts[0][1]) + " " +
                     " ".join(f"L {fmt(p[0])} {fmt(p[1])}" for p in pts[1:]))
        if sp.closed:
            parts[-1] += " Z"
    return " ".join(parts)


def _dedupe(points):
    out = []
    for p in points:
        if not out or math.dist(out[-1], p) > 0.01:
            out.append((float(p[0]), float(p[1])))
    return out


def font_to_svg(font: Font) -> str:
    face = dict(font.face_attrs or {})
    face["font-family"] = font.family
    face["units-per-em"] = fmt(font.upem)
    face["ascent"] = fmt(font.ascent)
    face["descent"] = fmt(font.descent)
    face["cap-height"] = fmt(font.cap_height)
    face["x-height"] = fmt(font.x_height)
    ordered_face = ["font-family", "units-per-em", "ascent", "descent",
                    "cap-height", "x-height"]
    attrs = " ".join(f'{k}="{_esc(face[k])}"' for k in ordered_face if k in face)
    extra = " ".join(f'{k}="{_esc(v)}"' for k, v in face.items() if k not in ordered_face)
    font_attrs = []
    font_attrs.append(f'id="{_esc(font.family)}"')
    for k, v in (font.font_attrs or {}).items():
        if k in ("id", "horiz-adv-x"):
            continue
        font_attrs.append(f'{k}="{_esc(v)}"')
    font_attrs.append(f'horiz-adv-x="{fmt(font.default_advance)}"')
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="100%" height="100%">',
             "<defs>",
             f'<font {" ".join(font_attrs)}>',
             f"<font-face {attrs}{(' ' + extra) if extra else ''}/>",
             '<missing-glyph horiz-adv-x="500" d="' + _MISSING_D + '"/>']
    for g in font.sorted_glyphs():
        d = glyph_path_d(g)
        name = g.name or (f"uni{ord(g.char):04X}" if len(g.char) == 1 else "glyph")
        d_attr = f' d="{d}"' if d else ""
        lines.append(f'<glyph unicode="{_esc(g.char)}" glyph-name="{_esc(name)}"'
                     f'{d_attr} horiz-adv-x="{fmt(g.advance)}"/>')
    lines += ["</font>", "</defs>", "</svg>"]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- parsing


def _find_element(root, local_name):
    if _local(root.tag) == local_name:
        return root
    for el in root.iter():
        if _local(el.tag) == local_name:
            return el
    return None


def parse_font_bytes(data: bytes, source: str = "", allow_empty: bool = False) -> Font:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise FontError(f"не удалось прочитать SVG: {exc}") from exc
    font_el = _find_element(root, "font")
    if font_el is None:
        raise FontError("в файле нет элемента <font> — это не SVG-шрифт")
    face = _find_element(font_el, "font-face")
    face_attrs = dict(face.attrib) if face is not None else {}
    family = face_attrs.get("font-family") or font_el.get("id") or "Hand"
    font = Font(
        family=family,
        upem=_f(face_attrs.get("units-per-em"), 1000.0),
        ascent=_f(face_attrs.get("ascent"), 800.0),
        descent=_f(face_attrs.get("descent"), -200.0),
        cap_height=_f(face_attrs.get("cap-height"), 662.0),
        x_height=_f(face_attrs.get("x-height"), 460.0),
        default_advance=_f(font_el.get("horiz-adv-x"), 500.0),
        face_attrs=face_attrs,
        font_attrs=dict(font_el.attrib),
        source=source,
    )
    if not face_attrs.get("cap-height"):
        font.cap_height = 662.0
    seen = set()
    for el in font_el:
        if _local(el.tag) != "glyph":
            continue
        ch = el.get("unicode")
        if ch is None or ch == "":
            continue
        if ch in seen:
            font.duplicates.append(ch)
            continue
        seen.add(ch)
        d = (el.get("d") or "").strip()
        parse_err = ""
        try:
            subpaths, had_curves = parse_path(d)
        except FontError as exc:
            subpaths, had_curves = [], False
            parse_err = str(exc) or "ошибка разбора пути"
        g = Glyph(
            char=ch,
            name=el.get("glyph-name") or "",
            advance=_f(el.get("horiz-adv-x"), font.default_advance),
            subpaths=subpaths,
            raw_d=d if (d and (subpaths or parse_err)) else None,
            dirty=False,
            had_curves=had_curves,
            parse_error=parse_err,
        )
        font.glyphs[ch] = g
    if not font.glyphs and not allow_empty:
        raise FontError("в шрифте не найдено ни одного глифа")
    return font


def load_font(path: str, allow_empty: bool = False) -> Font:
    with open(path, "rb") as fh:
        data = fh.read()
    return parse_font_bytes(data, source=path, allow_empty=allow_empty)


def save_font(font: Font, path: str) -> None:
    svg = font_to_svg(font)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)


# --------------------------------------------------------------------------- metrics


def measure(font: Font) -> dict:
    caps, bodies = [], []
    xh_chars = "аеоисняюэ"
    for ch, g in font.glyphs.items():
        b = g.bbox()
        if not b or len(ch) != 1:
            continue
        h = b[3] - b[1]
        if ch in UPPER and h > font.upem * 0.15:
            caps.append(h)
        if ch in xh_chars and b[1] > -font.upem * 0.04:
            bodies.append(b[3] - b[1])
    cap_measured = _median(caps, font.cap_height)
    xh_measured = _median(bodies, font.x_height)
    lower_tops = [b[3] for ch, g in font.glyphs.items()
                  if ch in LOWER and (b := g.bbox()) and b[1] > -font.upem * 0.06]
    desc = [b[1] for ch, g in font.glyphs.items()
            if ch in LOWER and (b := g.bbox())]
    return {
        "cap_face": round(font.cap_height, 1),
        "cap_measured": round(cap_measured, 1),
        "x_face": round(font.x_height, 1),
        "x_measured": round(xh_measured, 1),
        "lower_top": round(_median(lower_tops, font.x_height), 1),
        "descender": round(min(desc) if desc else font.descent, 1),
        "ascent": round(font.ascent, 1),
        "descent": round(font.descent, 1),
        "upem": round(font.upem, 1),
        "capitals": len(caps),
        "lowercase": len(lower_tops),
    }


def required_chars() -> str:
    return REQUIRED_CHARS


def missing_chars(font: Font, chars: str | None = None) -> list[str]:
    return [ch for ch in (chars or REQUIRED_CHARS) if ch not in font.glyphs]


# --------------------------------------------------------------------------- validation


def _is_dot_contour(sp: SubPath) -> bool:
    b = sp.bbox()
    if not b or len(sp.points) < 4:
        return False
    w, h = b[2] - b[0], b[3] - b[1]
    if not (8 < w < 125 and 8 < h < 125):
        return False
    if abs(w - h) > 0.55 * max(w, h):
        return False
    if sp.closed:
        return True
    return math.dist(sp.points[0], sp.points[-1]) <= max(10.0, 0.35 * max(w, h))


def validate(font: Font) -> dict:
    items: list[dict] = []
    stats = font.stats()

    def add(level, code, title, detail="", chars=None, fix=None):
        items.append({"level": level, "code": code, "title": title,
                      "detail": detail, "chars": list(chars or [])[:60],
                      "fix": fix})

    if stats["inked"] == 0:
        add("error", "no-ink", "В шрифте нет ни одного штриха",
            "Все глифы пустые — проверьте, что это однолинейный SVG-шрифт.", fix=None)

    # structural checks
    bad_adv = [g.char for g in font.glyphs.values() if g.advance <= 0]
    if bad_adv:
        add("error", "advance", "Отрицательный или нулевой advance",
            "Плоттер начнёт накладывать буквы друг на друга. Пересчитайте ширины.",
            bad_adv, fix="recalc_advances")

    duplicates = sorted(set(font.duplicates))
    if duplicates:
        add("error", "duplicate", "Повторяющиеся символы",
            "В файле несколько глифов с одним unicode; использован первый.", duplicates)

    marker_hits = [g.char for g in font.glyphs.values()
                   if "M 40 0 L 460 0 L 460 660" in glyph_path_d(g)]
    if marker_hits:
        add("error", "missing-glyph", "Потерянные символы нарисованы рамкой",
            "В глифах лежит контур missing-glyph — на листе вместо буквы будет прямоугольник.",
            marker_hits)

    bad_paths = [g.char for g in font.glyphs.values()
                 if g.parse_error and not g.dirty]
    if bad_paths:
        add("error", "bad-path", "Некорректный контур d в глифах",
            "В контурах части символов синтаксическая ошибка SVG-пути. Исходный d сохранён без потерь, но для правки перерисуйте глиф.",
            bad_paths)

    empties = [g.char for g in font.glyphs.values()
               if g.is_empty() and not g.char.isspace()]
    if empties:
        add("warn", "empty", "Пустые глифы",
            f"Символы без штрихов: {len(empties)}. На листе они пропадут.", empties)

    missing = missing_chars(font)
    if missing:
        add("warn", "charset", "Не хватает символов русского набора",
            f"{len(missing)} из {len(REQUIRED_CHARS)}. Отсутствующие буквы будут пропускаться.",
            missing)

    # metrics
    m = measure(font)
    cap = m["cap_measured"] or font.cap_height
    xh = m["x_measured"] or font.x_height
    too_high = []
    too_low = []
    for ch in UPPER:
        g = font.glyphs.get(ch)
        b = g.bbox() if g else None
        if not b:
            continue
        h = b[3] - b[1]
        if h > cap * 1.2:
            too_high.append(ch)
        elif 0 < h < cap * 0.55:
            too_low.append(ch)
    if too_high:
        add("warn", "caps-high", "Заглавные выше общего роста",
            "Такие буквы срезаются сверху на листе. Выровняйте по базовой линии и росту.",
            too_high, fix="align_uppercase")
    if too_low:
        add("warn", "caps-low", "Заглавные заметно ниже остальных",
            "Проверьте масштаб этих букв.", too_low)

    floated = []
    for ch in LOWER:
        g = font.glyphs.get(ch)
        b = g.bbox() if g else None
        if not b:
            continue
        if ch in DESCENDERS:
            continue
        if b[1] > xh * 0.18:
            floated.append(ch)
    if floated:
        add("warn", "floating", "Строчные висят над строкой",
            "Низ буквы выше базовой линии: на листе будет казаться, что буква подпрыгнула.",
            floated, fix="align_lowercase")

    cut = [ch for ch in LOWER
           if ch in TALL and (b := (font.glyphs.get(ch).bbox() if font.glyphs.get(ch) else None))
           and b[3] > cap * 1.08]
    if cut:
        add("warn", "tall-cut", "Высокие строчные выше заглавных",
            "Хвостик б/в/ё/й может задевать строку выше.", cut)

    # advances
    advs = [g.advance for g in font.glyphs.values() if len(g.char) == 1 and not g.char.isspace()]
    med = _median(advs, 500.0)
    wide = [g.char for g in font.glyphs.values()
            if g.advance > max(med * 2.2, med + 450) and len(g.char) == 1]
    if wide:
        add("warn", "advance-wide", "Слишком широкие пробелы после букв",
            "В тексте появятся дыры. Уменьшите advance у этих глифов.",
            wide, fix="recalc_advances")

    # plotter cost
    heavy = [g.char for g in font.glyphs.values()
             if sum(len(sp.points) for sp in g.subpaths) > 260]
    if heavy:
        add("info", "nodes", "Много узлов",
            "Плоттер будет часто останавливаться. Проредите узлы без потери формы.",
            heavy, fix="simplify")
    multi = [g.char for g in font.glyphs.values()
             if len([sp for sp in g.subpaths if len(sp.points) > 1]) > 5]
    if multi:
        add("info", "strokes", "Много отдельных штрихов",
            "Каждый штрих — подъём пера. Склейте обрывки.", multi, fix="fix")

    dots = []
    for ch, g in font.glyphs.items():
        if any(_is_dot_contour(sp) and sp.closed for sp in g.subpaths):
            dots.append(ch)
    if dots:
        add("info", "dots", "Точки нарисованы колечком",
            "Перо обведёт точку по кругу. Заливка спиралью делает точку плотной.",
            dots, fix="fill_dots")

    errors = sum(1 for i in items if i["level"] == "error")
    warnings = sum(1 for i in items if i["level"] == "warn")
    infos = sum(1 for i in items if i["level"] == "info")
    score = max(0, min(100, 100 - errors * 18 - warnings * 5 - infos * 1))
    return {
        "ok": errors == 0,
        "score": score,
        "items": items,
        "counts": {"errors": errors, "warnings": warnings, "info": infos},
        "stats": stats,
        "metrics": m,
        "missing": missing,
    }


# --------------------------------------------------------------------------- operations


def recalc_advances(font: Font, side: float = 45.0) -> dict:
    side = _finite(side, "side", -500.0, 4000.0)
    changed = []
    for g in font.glyphs.values():
        if g.char.isspace():
            if g.advance <= 0:
                g.advance = 380.0
            continue
        b = g.bbox()
        new = max(30.0, (b[2] - b[0]) if b else 0.0) + 2 * side
        if abs(new - g.advance) > 1.0:
            g.advance = round(new, 1)
            changed.append(g.char)
    return {"changed": len(changed), "chars": changed[:40]}


def align_uppercase(font: Font) -> dict:
    moved = []
    for ch in UPPER:
        g = font.glyphs.get(ch)
        b = g.bbox() if g else None
        if not b:
            continue
        shift = -b[1]
        if abs(shift) < 1.0:
            continue
        _shift_glyph(g, 0, shift)
        moved.append(ch)
    return {"changed": len(moved), "chars": moved}


def align_lowercase(font: Font) -> dict:
    moved = []
    for ch in LOWER:
        g = font.glyphs.get(ch)
        b = g.bbox() if g else None
        if not b or ch in DESCENDERS:
            continue
        shift = -b[1]
        if abs(shift) < 1.0:
            continue
        _shift_glyph(g, 0, shift)
        moved.append(ch)
    return {"changed": len(moved), "chars": moved}


def normalize_lowercase(font: Font, xh: float | None = None,
                        cap: float | None = None) -> dict:
    """Continuous piecewise-linear vertical normalisation of lowercase glyphs.

    Body -> [0, x-height], tall ascenders (б/в/ё/й) -> [0, cap],
    descender tails (д/з/у/ф/ц/щ/р) -> [-0.62 x-height, 0] with no break at y=0.
    """
    XH = _finite(xh if xh is not None else (font.x_height or 468.0), "x_height", 50.0, 4000.0)
    CAP = _finite(cap if cap is not None else (font.cap_height or 662.0), "cap_height", 50.0, 4000.0)
    DESC = 0.62 * XH
    changed = []
    for ch, g in font.glyphs.items():
        if ch not in LOWER or g.is_empty():
            continue
        b = g.bbox()
        if not b:
            continue
        y0, y1 = b[1], b[3]
        if y1 - y0 < 1:
            continue
        for sp in g.subpaths:
            pts = []
            if ch in DESCENDERS:
                if y0 < 0 and y1 > 1.0:
                    for x, y in sp.points:
                        if y < 0:
                            ny = y * (DESC / max(-y0, 1e-6))
                        elif y <= XH * 1.15 or ch != "ф":
                            ny = y * (XH / max(y1, 1e-6))
                        else:
                            ny = XH + (y - XH) * (CAP - XH) / max(y1 - XH, 1e-6)
                        pts.append((x, ny))
                else:
                    # Descender letter floating above the line: keep span proportional
                    for x, y in sp.points:
                        ny = -DESC + (y - y0) * (XH + DESC) / max(y1 - y0, 1e-6)
                        pts.append((x, ny))
            elif ch in TALL:
                span = max(y1 - y0, 1e-6)
                for x, y in sp.points:
                    ys = y - y0
                    if span > XH * 1.05:
                        if ys <= XH:
                            ny = ys
                        else:
                            ny = XH + (ys - XH) * (CAP - XH) / max(span - XH, 1e-6)
                    else:
                        ny = ys * (CAP / span)
                    pts.append((x, ny))
            else:
                span = max(y1 - y0, 1e-6)
                for x, y in sp.points:
                    ny = (y - y0) * XH / span
                    pts.append((x, ny))
            sp.points = pts
        g.touch()
        changed.append(ch)
    return {"changed": len(changed), "chars": changed}


def _shift_glyph(g: Glyph, dx: float, dy: float):
    for sp in g.subpaths:
        sp.points = [(x + dx, y + dy) for x, y in sp.points]
    g.touch()


def move_glyph(g: Glyph, dx: float = 0.0, dy: float = 0.0):
    _shift_glyph(g, dx, dy)


def scale_glyph(g: Glyph, sx: float = 1.0, sy: float | None = None,
                anchor: tuple[float, float] | None = None):
    if sy is None:
        sy = sx
    b = g.bbox()
    if not b:
        return
    ax, ay = anchor if anchor else ((b[0] + b[2]) / 2.0, 0.0)
    for sp in g.subpaths:
        sp.points = [(ax + (x - ax) * sx, ay + (y - ay) * sy) for x, y in sp.points]
    g.touch()


def place_on_baseline(g: Glyph):
    b = g.bbox()
    if b and abs(b[1]) > 0.5:
        _shift_glyph(g, 0, -b[1])


def scale_to_height(g: Glyph, target: float):
    b = g.bbox()
    if not b or b[3] - b[1] < 1:
        return
    k = target / (b[3] - b[1])
    scale_glyph(g, k, k, anchor=((b[0] + b[2]) / 2.0, b[1]))
    place_on_baseline(g)


def slant_glyph(g: Glyph, angle_deg: float, pivot_y: float = 0.0) -> bool:
    """Horizontal shear (italic slant) in degrees: positive leans right, negative leans left."""
    angle_deg = _finite(angle_deg, "angle", -45.0, 45.0)
    pivot_y = _finite(pivot_y, "pivot_y", -5000.0, 5000.0)
    k = math.tan(math.radians(angle_deg))
    if abs(k) < 1e-7 or not g.subpaths:
        return False
    changed = False
    for sp in g.subpaths:
        if sp.points:
            sp.points = [(x + (y - pivot_y) * k, y) for x, y in sp.points]
            changed = True
    if changed:
        g.touch()
    return changed


def slant_font(font: Font, angle_deg: float = 10.0,
               chars: list[str] | None = None) -> dict:
    """Slant all glyphs in the font (or a specific list of chars) around mid x-height."""
    angle_deg = _finite(angle_deg, "angle", -45.0, 45.0)
    pivot_y = (font.x_height or 468.0) / 2.0
    targets = (
        [font.glyphs[c] for c in chars if c in font.glyphs]
        if chars is not None
        else list(font.glyphs.values())
    )
    changed = []
    for g in targets:
        if slant_glyph(g, angle_deg, pivot_y=pivot_y):
            changed.append(g.char)
    return {"changed": len(changed), "angle": round(angle_deg, 2), "chars": changed[:40]}


# ---- simplify (Ramer-Douglas-Peucker)


def _point_seg_dist(p, a, b):
    if a == b:
        return math.dist(p, a)
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    t = ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.dist(p, (ax + t * dx, ay + t * dy))


def _rdp(points, eps):
    if len(points) < 3 or eps <= 0:
        return list(points)
    stack = [(0, len(points) - 1)]
    keep = {0, len(points) - 1}
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        best, idx = -1.0, None
        for k in range(i + 1, j):
            d = _point_seg_dist(points[k], points[i], points[j])
            if d > best:
                best, idx = d, k
        if idx is not None and best > eps:
            keep.add(idx)
            stack.append((i, idx))
            stack.append((idx, j))
    return [points[k] for k in sorted(keep)]


def simplify_font(font: Font, eps: float = 12.0) -> dict:
    eps = _finite(eps, "eps", 0.0, 1000.0)
    before = after = 0
    changed = []
    for g in font.glyphs.values():
        b_before = sum(len(sp.points) for sp in g.subpaths)
        if b_before < 3:
            continue
        for sp in g.subpaths:
            if len(sp.points) < 3:
                continue
            if _is_dot_contour(sp):
                continue
            pts = _rdp(sp.points, max(0.5, eps))
            if sp.closed and len(sp.points) >= 3 and len(pts) < 3:
                continue
            sp.points = pts
        after_n = sum(len(sp.points) for sp in g.subpaths)
        before += b_before
        after += after_n
        if after_n != b_before:
            g.touch()
            changed.append(g.char)
    return {"nodes_before": before, "nodes_after": after,
            "changed": len(changed),
            "saved": max(0, round(100 * (1 - after / max(before, 1))))}


# ---- fix glyphs (port of fix_glyphs.py)


def _is_round_dot(sp: SubPath):
    b = sp.bbox()
    if not b or len(sp.points) < 5:
        return False
    w, h = b[2] - b[0], b[3] - b[1]
    if not (10 < w < 115 and 10 < h < 115):
        return False
    if abs(w - h) > 0.45 * max(w, h):
        return False
    if sp.closed:
        return True
    return math.dist(sp.points[0], sp.points[-1]) <= 10.0


def _is_point_dot(sp: SubPath) -> bool:
    return bool(sp.points) and len(_dedupe(sp.points)) == 1


def _stroke_len(sp: SubPath):
    return sp.length()


def fix_glyphs_op(font: Font, bridge: float = 22.0) -> dict:
    bridge = _finite(bridge, "bridge", 0.0, 1000.0)
    strokes_before = sum(len(g.subpaths) for g in font.glyphs.values())
    lifted, merged, dropped = [], [], []
    for ch, g in font.glyphs.items():
        before_n = len(g.subpaths)
        # dots back on the line
        if ch in DOT_ONLY:
            b = g.bbox()
            if b and b[1] < -5:
                _shift_glyph(g, 0, -b[1])
                lifted.append(ch)
        elif ch in DOT_INSIDE:
            moved = 0.0
            for sp in g.subpaths:
                if _is_round_dot(sp) or _is_point_dot(sp):
                    b = sp.bbox()
                    if b and b[1] < -5:
                        moved = -b[1]
                        sp.points = [(x, y + moved) for x, y in sp.points]
            if moved:
                g.touch()
                lifted.append(ch)
        # debris from a faint pencil stroke
        if ch not in DOT_ONLY and len(g.subpaths) > 1:
            keep = [sp for sp in g.subpaths
                    if _stroke_len(sp) >= 60 or _is_round_dot(sp) or _is_point_dot(sp) or sp.closed]
            if keep and len(keep) != len(g.subpaths):
                dropped.append(ch)
                g.subpaths = keep
                g.touch()
        # merge open fragments
        if bridge > 0 and len(g.subpaths) > 1:
            merged_list = _merge_subpaths(g.subpaths, bridge)
            if len(merged_list) < len(g.subpaths):
                g.subpaths = merged_list
                g.touch()
        if len(g.subpaths) < before_n:
            merged.append(f"{ch} {before_n}->{len(g.subpaths)}")
    strokes_after = sum(len(g.subpaths) for g in font.glyphs.values())
    return {"strokes_before": strokes_before, "strokes_after": strokes_after,
            "lifted": lifted, "merged": merged, "dropped": dropped}


def _merge_subpaths(subpaths: list[SubPath], bridge: float) -> list[SubPath]:
    closed = [sp for sp in subpaths if sp.closed or len(sp.points) < 2 or _is_point_dot(sp)]
    open_ = [SubPath(list(sp.points), False) for sp in subpaths
             if not sp.closed and len(sp.points) > 1 and not _is_point_dot(sp)]
    if len(open_) < 2:
        return subpaths
    out = []
    cur = open_.pop(0)
    while open_:
        best = None
        for i, sp in enumerate(open_):
            d0 = math.dist(cur.points[-1], sp.points[0])
            d1 = math.dist(cur.points[-1], sp.points[-1])
            cand = (min(d0, d1), i, d0 <= d1)
            if best is None or cand[0] < best[0]:
                best = cand
        d, i, forward = best
        sp = open_.pop(i)
        if d > bridge:
            out.append(cur)
            cur = sp
            continue
        cur.points += (sp.points if forward else list(reversed(sp.points)))
    out.append(cur)
    return closed + out


def fill_dots(font: Font, turns: float = 2.75, points: int = 72) -> dict:
    turns = _finite(turns, "turns", 0.5, 20.0)
    points = int(_finite(points, "points", 6.0, 1000.0))
    filled = []
    for g in font.glyphs.values():
        changed = False
        out = []
        for sp in g.subpaths:
            if sp.closed and _is_round_dot(sp):
                b = sp.bbox()
                cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                r = max(b[2] - b[0], b[3] - b[1]) / 2.0
                spiral = []
                for i in range(points + 1):
                    t = i / points
                    ang = 2 * math.pi * turns * t
                    rad = r * (0.97 - 0.88 * t)
                    spiral.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
                out.append(SubPath(spiral, False))
                changed = True
            else:
                out.append(sp)
        if changed:
            g.subpaths = out
            g.touch()
            filled.append(g.char)
    return {"filled": filled, "count": len(filled)}


# --------------------------------------------------------------------------- anchors


def _resample_glyph(g: Glyph, step: float = 12.0):
    pts: list[tuple[float, float]] = []
    for sp in g.subpaths:
        if not sp.points:
            continue
        pts.append(sp.points[0])
        for a, b in zip(sp.points, sp.points[1:]):
            d = math.hypot(b[0] - a[0], b[1] - a[1])
            n = max(1, int(math.ceil(d / step)))
            for k in range(1, n + 1):
                t = k / n
                pts.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return pts


def _anchor(g: Glyph, left: bool, x_height: float | None = None):
    if g.is_empty():
        return None
    b = g.bbox()
    if not b:
        return None
    pts = g.points()
    if not pts:
        return None
    if x_height and x_height > 1.0:
        xh = float(x_height)
    else:
        xh = max(200.0, min(520.0, b[3])) if b[3] > 0 else 460.0
    if g.char == "р":
        rpts = _resample_glyph(g, 12.0) or pts
        if left:
            top_y = max(p[1] for p in rpts)
            upper = [p for p in rpts if p[1] >= 0.72 * top_y]
            return min(upper or rpts, key=lambda p: p[0] - 0.85 * p[1])
        tail_band = [p for p in rpts if -0.05 * xh <= p[1] <= 0.44 * xh]
        return max(tail_band or rpts, key=lambda p: p[0])
    if g.char == "Р" and not left:
        # Capital Cyrillic Er leaves from the bottom of its leg, not the upper bowl.
        return min(pts, key=lambda p: (p[1], p[0]))
    xs = [p[0] for p in pts]
    x0, x1 = min(xs), max(xs)
    w = max(x1 - x0, 1e-6)
    best = None
    for source in (pts, None):
        cur_pts = source if source is not None else _resample_glyph(g, 12.0)
        for frac in (0.55, 0.90):
            band = [p for p in cur_pts if -0.12 * xh <= p[1] <= frac * xh]
            if not band:
                continue
            cand = min(band, key=lambda p: p[0]) if left else max(band, key=lambda p: p[0])
            best = cand
            cov = (x1 - cand[0]) / w if left else (cand[0] - x0) / w
            if cov >= 0.55:
                return cand
        if best is not None:
            return best
    return min(pts, key=lambda p: p[0]) if left else max(pts, key=lambda p: p[0])


def entry_point(g: Glyph, x_height: float | None = None):
    return _anchor(g, True, x_height=x_height)


def exit_point(g: Glyph, x_height: float | None = None):
    return _anchor(g, False, x_height=x_height)


# --------------------------------------------------------------------------- previews


def font_summary(font: Font) -> dict:
    return {
        "family": font.family,
        "glyphs": len(font.glyphs),
        "stats": font.stats(),
        "metrics": measure(font),
    }


def glyph_json(g: Glyph) -> dict:
    return g.to_json()


# ---- proof page


def _esc_text(s: str) -> str:
    return _esc(s)


def _glyph_d_transformed(g: Glyph, x_mm: float, baseline: float, k: float) -> str:
    parts = []
    for sp in g.subpaths:
        if not sp.points:
            continue
        pts = _dedupe(sp.points)
        if not pts:
            continue
        if len(pts) == 1:
            sx, sy = x_mm + pts[0][0] * k, baseline - pts[0][1] * k
            parts.append(f"M {sx:.3f} {sy:.3f} L {sx:.3f} {sy:.3f}")
            continue
        screen = [(x_mm + p[0] * k, baseline - p[1] * k) for p in pts]
        parts.append("M " + f"{screen[0][0]:.3f} {screen[0][1]:.3f} " +
                     " ".join(f"L {p[0]:.3f} {p[1]:.3f}" for p in screen[1:]))
        if sp.closed:
            parts[-1] += " Z"
    return " ".join(parts)


def _connect_path(a, b, xh_mm, seed, prev_ch: str = "", cur_ch: str = ""):
    """Smooth cubic link between exit of one letter and entry of the next."""
    if a is None or b is None:
        return ""
    ax, ay = a
    bx, by = b
    dx = bx - ax
    if prev_ch == "Р":
        if dx <= 0.06:
            return ""
        bow = min(0.35 * xh_mm, 0.08 * dx)
        p1 = (ax + dx * 0.35, ay - bow)
        p2 = (bx - dx * 0.35, by - bow * 0.55)
    else:
        if abs(dx) < 1e-6 or dx > 1.8 * xh_mm or dx < -1.2 * xh_mm:
            return ""
        base = min(0.62 * xh_mm, max(0.25 * xh_mm, 0.24 * abs(dx)))
        side = 1 if (seed & 1) else -1
        lift = base * (0.85 + 0.35 * ((seed >> 3) % 4) / 3.0) * side
        p1 = (ax + dx * 0.40, ay - lift)
        p2 = (bx - dx * 0.32, by - lift * 0.72)
    pts = []
    for i in range(11):
        t = i / 10
        mt = 1 - t
        pts.append((mt ** 3 * ax + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t ** 3 * bx,
                    mt ** 3 * ay + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t ** 3 * by))
    return "M " + f"{pts[0][0]:.3f} {pts[0][1]:.3f} " + \
        " ".join(f"L {p[0]:.3f} {p[1]:.3f}" for p in pts[1:])


def sample_chars(font: Font) -> str:
    if "А" in font.glyphs and "а" in font.glyphs:
        return "Аа Бб Вв Гг Дд Ее Жж Зз Ии Йй Кк Лл"
    if "A" in font.glyphs:
        return "Aa Bb Cc Dd Ee Ff Gg Hh Ii Jj Kk Ll"
    keys = [k for k in font.glyphs if len(k) == 1 and not k.isspace()]
    return " ".join(keys[:24])


def _variant_map(variants: dict | None) -> dict:
    out = {}
    if not variants:
        return out
    chars = variants.get("chars") or {}
    for ch, info in chars.items():
        paths = (info or {}).get("paths") or []
        parsed = []
        for d in paths:
            try:
                sub, _ = parse_path(d)
            except FontError:
                continue
            if sub:
                parsed.append(sub)
        if parsed:
            out[ch] = parsed
    return out


def _space_advance(font: Font, default: float = 300.0) -> float:
    for ch in (" ", "\u00a0"):
        g = font.glyphs.get(ch)
        if g is not None and g.advance > 0:
            return g.advance
    return default


def proof_svg(font: Font, text: str = "Съешь же ещё этих мягких французских булок, да выпей чаю.",
              x_height_mm: float = 4.0, pitch_mm: float = 8.0, lines: int = 23,
              margins=(20.0, 15.0, 14.0, 15.0), connections: bool = True,
              variants: dict | None = None, page: int = 1) -> dict:
    """Render an A4 proof on notebook lines, one page at a time."""
    page_w, page_h = 210.0, 297.0
    left, top, right, bottom = margins
    xh_raw = 4.0 if x_height_mm is None else _finite(x_height_mm, "x_height_mm")
    pitch_raw = 8.0 if pitch_mm is None else _finite(pitch_mm, "pitch_mm")
    lines_raw = 23 if lines is None else int(_finite(lines, "lines"))
    page_raw = 1 if page is None else int(_finite(page, "page"))
    x_height_mm = max(0.5, min(30.0, xh_raw if xh_raw else 4.0))
    pitch_mm = max(1.0, min(50.0, pitch_raw if pitch_raw else 8.0))
    lines = max(1, min(100, lines_raw if lines_raw else 23))
    xh_units = max(1.0, font.x_height or 460.0)
    k = x_height_mm / xh_units
    width_mm = max(10.0, page_w - left - right)
    max_lines = max(1, min(lines, int((page_h - top - bottom) / pitch_mm)))
    space_mm = _space_advance(font, 300.0) * k

    variants_map = _variant_map(variants)
    counters: dict[str, int] = {}

    def pick(ch):
        base = font.glyphs.get(ch)
        if base is None:
            return None
        vs = variants_map.get(ch)
        if not vs:
            return base
        n = counters.get(ch, 0)
        counters[ch] = n + 1
        idx = (n + ord(ch)) % len(vs)
        return Glyph(ch, base.name, base.advance,
                     [SubPath(list(sp.points), sp.closed) for sp in vs[idx]],
                     None, True)

    placed = []      # (page, line, char, x_mm, glyph, allow_join)
    missing = []     # (page, line, char, x_mm)
    page_no, line_no, x = 1, 0, 0.0
    join_next = False
    highest_used_page = 1

    def new_line():
        nonlocal page_no, line_no, x, join_next
        line_no += 1
        if line_no >= max_lines:
            page_no += 1
            line_no = 0
        x = 0.0
        join_next = False

    def put_char(ch, allow_join=True) -> bool:
        """Place one character; return whether the next one may join it."""
        nonlocal x, join_next, highest_used_page
        g = pick(ch)
        adv_mm = (g.advance if g is not None else 300.0) * k
        if x > 0.01 and x + adv_mm > width_mm:
            new_line()
            allow_join = False
        highest_used_page = max(highest_used_page, page_no)
        if g is None:
            missing.append((page_no, line_no, ch, x))
            x += adv_mm
            join_next = False
            return False
        placed.append((page_no, line_no, ch, x, g, allow_join))
        x += adv_mm
        join_next = True
        return True

    paragraphs = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for pi, para in enumerate(paragraphs):
        if not para:
            if pi < len(paragraphs) - 1:
                highest_used_page = max(highest_used_page, page_no)
                new_line()
            continue
        tokens = re.findall(r" +|[^ ]+", para)
        for tok in tokens:
            if tok[0] == " ":
                n_spaces = len(tok)
                if x + space_mm * n_spaces <= width_mm:
                    x += space_mm * n_spaces
                else:
                    new_line()
                join_next = False
                continue
            w_adv = sum((font.glyphs[c].advance if c in font.glyphs else 300.0) * k
                        for c in tok)
            if x > 0.01 and x + w_adv > width_mm and w_adv <= width_mm:
                new_line()
            for ch in tok:
                join_next = put_char(ch, join_next)
        if pi < len(paragraphs) - 1:
            new_line()

    total_pages = max(highest_used_page, 1)
    cur = max(1, min(page_raw if page_raw else 1, total_pages))

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm" '
           f'viewBox="0 0 210 297">',
           '<rect width="210" height="297" fill="#fbf8f0"/>']
    for i in range(max_lines):
        y = top + i * pitch_mm
        if y > page_h - bottom + 0.1:
            break
        out.append(f'<line x1="{left}" y1="{y:.2f}" x2="{page_w - right}" y2="{y:.2f}" '
                   f'stroke="#ccd9e9" stroke-width="0.22"/>')
    out.append(f'<line x1="{left - 6}" y1="{top}" x2="{left - 6}" '
               f'y2="{top + (max_lines - 1) * pitch_mm:.2f}" stroke="#e8b4b4" '
               f'stroke-width="0.3"/>')

    prev = None   # {"line","char","exit"}
    seed = 7
    for pg, ln, ch, gx, g, allow_join in placed:
        if pg != cur:
            continue
        baseline = top + ln * pitch_mm
        x_mm = left + gx
        entry = entry_point(g, x_height=xh_units)
        if (connections and allow_join and prev is not None and prev["line"] == ln
                and len(ch) == 1 and ch.isalpha() and len(prev["char"]) == 1
                and prev["char"].isalpha()
                and not (prev["char"].isupper() and ch.isupper())):
            b = None
            if entry:
                b = (x_mm + entry[0] * k, baseline - entry[1] * k)
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            path = _connect_path(prev["exit"], b, x_height_mm, seed,
                                 prev_ch=prev["char"], cur_ch=ch)
            if path:
                out.append(f'<path class="join" d="{path}" fill="none" stroke="#232a36" '
                           f'stroke-width="0.30" stroke-linecap="round"/>')
        d = _glyph_d_transformed(g, x_mm, baseline, k)
        if d:
            out.append(f'<path d="{d}" fill="none" stroke="#232a36" stroke-width="0.34" '
                       f'stroke-linecap="round" stroke-linejoin="round"/>')
        exit_pt = exit_point(g, x_height=xh_units)
        prev = {"line": ln, "char": ch,
                "exit": (x_mm + exit_pt[0] * k, baseline - exit_pt[1] * k) if exit_pt else None}

    page_missing = []
    for pg, ln, ch, gx in missing:
        if pg != cur:
            continue
        page_missing.append(ch)
        baseline = top + ln * pitch_mm
        x_mm = left + gx
        out.append(f'<rect x="{x_mm:.2f}" y="{baseline - x_height_mm:.2f}" '
                   f'width="{3.0:.2f}" height="{x_height_mm:.2f}" '
                   f'fill="#f6d5d0" stroke="#c0392b" stroke-width="0.18" stroke-dasharray="0.8 0.8"/>')
        out.append(f'<text x="{x_mm + 0.6:.2f}" y="{baseline - 0.6:.2f}" '
                   f'font-family="Consolas, monospace" font-size="2" fill="#c0392b">'
                   f'{_esc_text(ch if ch.isprintable() else "?")}</text>')

    shown_missing = page_missing or [m[2] for m in missing]
    if shown_missing:
        names = " ".join(sorted({c if c.isprintable() else "?" for c in shown_missing}))
        names_short = (names[:89] + "…") if len(names) > 90 else names
        out.append(f'<text x="{left}" y="{page_h - 7}" font-family="Segoe UI, Arial" '
                   f'font-size="3" fill="#c0392b">Нет глифов: {_esc_text(names_short)}</text>')
    out.append(f'<text x="{page_w - right}" y="{page_h - 7}" text-anchor="end" '
               f'font-family="Segoe UI, Arial" font-size="2.8" fill="#8a94a6">'
               f'{_esc_text(font.family)} · лист {cur} из {total_pages}</text>')
    out.append("</svg>")
    return {"svg": "\n".join(out), "pages": total_pages,
            "missing": sorted({m[2] for m in missing}), "page": cur}


def alphabet_svgs(font: Font, per_page: int = 120, cols: int = 10) -> list[str]:
    glyphs = [g for g in font.sorted_glyphs() if len(g.char) == 1]
    cols = max(1, int(cols or 10))
    cell_w = (210 - 24) / cols
    cell_h = 21.0
    top = 26.0
    max_rows = max(1, int((288.0 - top) // cell_h))
    page_cap = max(1, min(int(per_page or 120), max_rows * cols))
    pages = []
    total = max(1, math.ceil(len(glyphs) / page_cap))
    for p in range(total):
        chunk = glyphs[p * page_cap:(p + 1) * page_cap]
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm" '
               'viewBox="0 0 210 297">',
               '<rect width="210" height="297" fill="#fbf8f0"/>']
        out.append(f'<text x="14" y="14" font-family="Segoe UI, Arial" font-size="5" '
                   f'fill="#1f2733">{_esc_text(font.family)} — лист глифов {p + 1}/{total}</text>')
        out.append(f'<text x="14" y="19.5" font-family="Segoe UI, Arial" font-size="2.8" '
                   f'fill="#7c8798">x-height {fmt(font.x_height)} · cap {fmt(font.cap_height)} · '
                   f'глифов {len(glyphs)}</text>')
        xh = 4.0
        k = xh / max(1.0, font.x_height)
        for idx, g in enumerate(chunk):
            r, c = divmod(idx, cols)
            x0 = 12 + c * cell_w
            y0 = top + r * cell_h
            base = y0 + 15.0
            out.append(f'<rect x="{x0:.2f}" y="{y0:.2f}" width="{cell_w:.2f}" height="{cell_h:.2f}" '
                       f'fill="none" stroke="#e3e7ee" stroke-width="0.2"/>')
            out.append(f'<line x1="{x0 + 1:.2f}" y1="{base:.2f}" x2="{x0 + cell_w - 1:.2f}" '
                       f'y2="{base:.2f}" stroke="#cdd9e8" stroke-width="0.2"/>')
            out.append(f'<line x1="{x0 + 1:.2f}" y1="{base - xh:.2f}" x2="{x0 + cell_w - 1:.2f}" '
                       f'y2="{base - xh:.2f}" stroke="#e4edf8" stroke-width="0.15" stroke-dasharray="1 1"/>')
            kk = k
            gw = g.width
            if gw > 0:
                kk = min(k, (cell_w - 4.0) / gw)
            d = _glyph_d_transformed(g, x0 + 1.5, base, kk)
            if d:
                out.append(f'<path d="{d}" fill="none" stroke="#232a36" stroke-width="0.36" '
                           f'stroke-linecap="round" stroke-linejoin="round"/>')
            label = g.char if g.char.isprintable() else "·"
            out.append(f'<text x="{x0 + 1.2:.2f}" y="{y0 + 3.2:.2f}" font-family="Consolas, monospace" '
                       f'font-size="2.4" fill="#8a94a6">{_esc_text(label)} '
                       f'{ord(g.char):04X}</text>')
        out.append(f'<text x="198" y="291" text-anchor="end" font-family="Segoe UI, Arial" '
                   f'font-size="2.6" fill="#8a94a6">Inkfont · {p + 1}/{total}</text>')
        out.append("</svg>")
        pages.append("\n".join(out))
    return pages


def preview_svg(font: Font, chars: str | None = None) -> str:
    """Compact single-line specimen for library cards."""
    chars = chars or sample_chars(font)
    xh = max(1.0, font.x_height or 460.0)
    scale = 460.0 / xh
    space_px = _space_advance(font, 260.0) * scale
    pad = 26.0
    x = pad
    baseline = 660.0
    parts = []
    for ch in chars:
        g = font.glyphs.get(ch)
        if ch == " ":
            x += space_px
            continue
        if g is None:
            x += 300.0
            continue
        d = _glyph_d_transformed(g, x, baseline, scale)
        if d:
            parts.append(f'<path d="{d}"/>')
        x += g.advance * scale + 10.0
    width = max(100.0, x + pad)
    return ('<svg xmlns="http://www.w3.org/2000/svg" '
            f'viewBox="0 0 {width:.0f} 760" width="{width:.0f}" height="760">'
            '<g fill="none" stroke="currentColor" stroke-width="22" '
            'stroke-linecap="round" stroke-linejoin="round">'
            + "".join(parts) + "</g></svg>")
