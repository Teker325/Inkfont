"""Build 5 writing variants for every letter (base + 4 perturbed copies).

Variants differ by a very small rotation, scale, shear and point noise, so the
same letter never looks exactly the same twice, but the advance stays unchanged
(no reflow of the line).
"""

import hashlib
import json
import math
import os
import random
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
APP_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
if APP_ROOT not in sys.path and os.path.isfile(os.path.join(APP_ROOT, "fontcore.py")):
    sys.path.insert(0, APP_ROOT)

try:
    import fontcore as _fc  # type: ignore
except Exception:
    _fc = None

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(WS, "out", "Zahar.svg")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(WS, "out", "Zahar.variants.json")
STYLE = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] in ("classic", "vivid") else "vivid"
N_VARIANTS = 5
LETTERS = (
    "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
)


def fmt(v):
    t = f"{v:.1f}"
    if t.endswith(".0"):
        t = t[:-2]
    return "0" if t in ("-0", "-0.0") else t


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse(d):
    """Return list of (points_list, closed_bool)."""
    if not d:
        return []
    if _fc is not None:
        try:
            sps, _ = _fc.parse_path(d)
        except Exception:
            sps = []
        return [(list(sp.points), bool(sp.closed)) for sp in sps if len(sp.points) > 1]
    out = []
    for chunk in (d or "").split("M "):
        chunk = chunk.strip()
        if not chunk:
            continue
        closed = chunk.endswith("Z") or chunk.endswith("z")
        pts = []
        for seg in chunk.rstrip("Zz ").split("L "):
            seg = seg.strip()
            if not seg:
                continue
            a, b = seg.replace(",", " ").split()[:2]
            pts.append((float(a), float(b)))
        if len(pts) > 1:
            out.append((pts, closed))
    return out


def seed_of(ch, i):
    h = hashlib.md5(f"{ch}-{i}".encode("utf-8")).hexdigest()
    return int(h[:8], 16)


def variant(polys, ch, idx, xh=320.0, style="vivid"):
    all_pts = [p for pl, _cl in polys for p in pl]
    orig_x0 = min(p[0] for p in all_pts)
    rnd = random.Random(seed_of(ch, idx))
    if style == "classic":
        ang = math.radians(rnd.uniform(-1.3, 1.3))
        sx = rnd.uniform(0.965, 1.035)
        sy = rnd.uniform(0.97, 1.03)
        sh = rnd.uniform(-0.03, 0.03)
        ca, sa = math.cos(ang), math.sin(ang)
        out = []
        for pl, cl in polys:
            nl = []
            for x, y in pl:
                xx = sx * (x + sh * y)
                yy = sy * y
                rx = xx * ca - yy * sa
                ry = xx * sa + yy * ca
                rx += rnd.uniform(-0.7, 0.7)
                ry += rnd.uniform(-0.7, 0.7)
                nl.append((rx, ry))
            out.append((nl, cl))
        x0 = min(p[0] for pl, _cl in out for p in pl)
        dx = orig_x0 - x0
        return [([(p[0] + dx, p[1]) for p in pl], cl) for pl, cl in out]

    orig_x1 = max(p[0] for p in all_pts)
    orig_y0 = min(p[1] for p in all_pts)
    orig_y1 = max(p[1] for p in all_pts)
    w = max(orig_x1 - orig_x0, 1e-6)
    h = max(orig_y1 - orig_y0, 1e-6)
    cx = (orig_x0 + orig_x1) * 0.5
    cy = (orig_y0 + orig_y1) * 0.5
    xh = max(float(xh or 320.0), 1e-6)

    ang = math.radians(rnd.uniform(-1.6, 1.6))
    sx = rnd.uniform(0.955, 1.045)
    sy = rnd.uniform(0.94, 1.06)
    sh = rnd.uniform(-0.025, 0.025)
    asc_extra = rnd.uniform(-0.09, 0.12)
    desc_extra = rnd.uniform(-0.10, 0.09)
    amp_x = rnd.uniform(0.02, 0.045) * xh * (-1.0 if rnd.random() < 0.5 else 1.0)
    amp_y = rnd.uniform(0.04, 0.08) * xh * (-1.0 if rnd.random() < 0.5 else 1.0)
    phase_x = rnd.uniform(0.0, math.tau)
    phase_y = rnd.uniform(0.0, math.tau)
    ca, sa = math.cos(ang), math.sin(ang)
    out = []
    for pl, cl in polys:
        nl = []
        for x, y in pl:
            u = (x - cx) / max(w * 0.5, 1e-6)
            t = (y - orig_y0) / h
            qx = x + amp_x * math.sin(math.pi * t + phase_x)
            qy = y + amp_y * math.sin(math.pi * u + phase_y)
            if qy > xh:
                qy += (qy - xh) * asc_extra
            elif qy < 0.0:
                qy *= 1.0 + desc_extra
            xx = (qx - cx) * sx + (qy - cy) * sy * sh
            yy = (qy - cy) * sy
            rx = cx + xx * ca - yy * sa + rnd.uniform(-0.5, 0.5)
            ry = cy + xx * sa + yy * ca + rnd.uniform(-0.5, 0.5)
            nl.append((rx, ry))
        out.append((nl, cl))
    # keep the original left bearing of the base glyph
    x0 = min(p[0] for pl, _cl in out for p in pl)
    dx = orig_x0 - x0
    return [([(p[0] + dx, p[1]) for p in pl], cl) for pl, cl in out]


def emit(polys):
    parts = []
    for pl, cl in polys:
        if len(pl) < 2:
            continue
        s = " ".join([f"M {fmt(pl[0][0])} {fmt(pl[0][1])}"] +
                     [f"L {fmt(p[0])} {fmt(p[1])}" for p in pl[1:]])
        if cl:
            s += " Z"
        parts.append(s)
    return " ".join(parts)


def main():
    root = ET.parse(FONT).getroot()
    font = None
    for el in root.iter():
        if _local(el.tag) == "font":
            font = el
            break
    if font is None:
        raise SystemExit("no <font> element in SVG")
    default_adv = float(font.get("horiz-adv-x") or 500.0)
    family = font.get("id") or "Hand"
    data = {}
    for el in font:
        tag = _local(el.tag)
        if tag == "font-face" and el.get("font-family"):
            family = el.get("font-family")
            continue
        if tag != "glyph":
            continue
        ch = el.get("unicode")
        if not ch or len(ch) != 1 or ch not in LETTERS or ch in data:
            continue
        d = el.get("d") or ""
        if not d:
            continue
        polys = parse(d)
        if not polys:
            continue
        adv = float(el.get("horiz-adv-x") or default_adv)
        variants = [emit(polys)]                      # 0 = the original (normalised)
        for i in range(1, N_VARIANTS):
            variants.append(emit(variant(polys, ch, i, style=STYLE)))
        data[ch] = {"adv": adv, "paths": variants}
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"family": family, "count": N_VARIANTS, "style": STYLE, "chars": data},
                  fh, ensure_ascii=False, indent=0)
    print(f"written {OUT}: {len(data)} letters x {N_VARIANTS} variants ({STYLE})")


if __name__ == "__main__":
    main()
