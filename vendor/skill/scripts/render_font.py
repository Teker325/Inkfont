"""Quick proof renderer for a one-line SVG font (no Inkscape needed).

    python render_font.py font.svg out.png --text "Example text" --px 130
    python render_font.py font.svg sheet.png --sheet
"""

import argparse
import math
import os
import sys
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
APP_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
if APP_ROOT not in sys.path and os.path.isfile(os.path.join(APP_ROOT, "fontcore.py")):
    sys.path.insert(0, APP_ROOT)

try:
    import fontcore as _fc  # type: ignore
except Exception:
    _fc = None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_d_polys(d: str) -> list[list[tuple[float, float]]]:
    if not d:
        return []
    if _fc is not None:
        try:
            subpaths, _ = _fc.parse_path(d)
        except Exception:
            subpaths = []
        polys = []
        for sp in subpaths:
            pts = list(sp.points)
            if len(pts) < 2:
                continue
            if sp.closed and math.dist(pts[0], pts[-1]) > 1e-6:
                pts.append(pts[0])
            polys.append(pts)
        return polys
    # Minimal standalone fallback if fontcore is absent
    polys = []
    for chunk in d.split("M "):
        chunk = chunk.strip()
        if not chunk:
            continue
        pts = []
        closed = chunk.endswith("Z") or chunk.endswith("z")
        for seg in chunk.rstrip("Zz ").split("L "):
            seg = seg.strip()
            if not seg:
                continue
            parts = seg.replace(",", " ").split()
            if len(parts) >= 2:
                pts.append((float(parts[0]), float(parts[1])))
        if len(pts) > 1:
            if closed and math.dist(pts[0], pts[-1]) > 1e-6:
                pts.append(pts[0])
            polys.append(pts)
    return polys


def parse(path):
    root = ET.parse(path).getroot()
    font_el = None
    for el in root.iter():
        if _local(el.tag) == "font":
            font_el = el
            break
    if font_el is None:
        return {}, 662.0, 468.0
    default_adv = float(font_el.get("horiz-adv-x") or 500.0)
    cap, xh = 662.0, 468.0
    glyphs = {}
    for el in font_el:
        tag = _local(el.tag)
        if tag == "font-face":
            if el.get("cap-height"):
                cap = float(el.get("cap-height"))
            if el.get("x-height"):
                xh = float(el.get("x-height"))
        elif tag == "glyph":
            ch = el.get("unicode")
            if not ch or len(ch) != 1 or ch in glyphs:
                continue
            d = el.get("d") or ""
            adv = float(el.get("horiz-adv-x") or default_adv)
            polys = _parse_d_polys(d)
            if polys:
                glyphs[ch] = (polys, adv)
    return glyphs, cap, xh


def draw_text(glyphs, text, px=90, pad=40, guides=True, cap=662, xh=468):
    # layout
    x = pad
    placed = []
    sc = px / 1000.0
    for ch in text:
        if ch == " ":
            x += 380 * sc
            continue
        if ch not in glyphs:
            x += 500 * sc
            placed.append((x, None, ch))
            continue
        polys, adv = glyphs[ch]
        placed.append((x, polys, ch))
        x += adv * sc
    w = int(x + pad)
    h = int(cap * 1.9 * sc + 2 * pad)
    img = Image.new("RGB", (max(w, 200), max(h, 200)), "white")
    dr = ImageDraw.Draw(img)
    base = pad + cap * sc * 1.25
    if guides:
        dr.line((0, base, img.width, base), fill=(150, 180, 220))
        dr.line((0, base - xh * sc, img.width, base - xh * sc), fill=(210, 220, 240))
        dr.line((0, base - cap * sc, img.width, base - cap * sc), fill=(230, 200, 200))
    for gx, polys, ch in placed:
        if not polys:
            continue
        for pl in polys:
            pts = [(gx + p[0] * sc, base - p[1] * sc) for p in pl]
            dr.line(pts, fill=(20, 20, 20), width=max(1, int(px / 300)))
    return img


def sheet(glyphs, px=90, cols=16, cell=900, cap=662, xh=468):
    sc = px / 1000.0
    chars = sorted(glyphs, key=ord)
    rows = (len(chars) + cols - 1) // cols
    cw = int(2100 * sc)
    ch_ = int(1150 * sc)
    img = Image.new("RGB", (cols * cw, rows * ch_), "white")
    dr = ImageDraw.Draw(img)
    for i, ch in enumerate(chars):
        r, c = divmod(i, cols)
        x0, y0 = c * cw, r * ch_
        base = y0 + ch_ * 0.80
        dr.rectangle((x0, y0, x0 + cw - 1, y0 + ch_ - 1), outline=(225, 225, 232))
        dr.line((x0, base, x0 + cw, base), fill=(170, 190, 220))
        dr.line((x0, base - xh * sc, x0 + cw, base - xh * sc), fill=(220, 228, 245))
        dr.line((x0, base - cap * sc, x0 + cw, base - cap * sc), fill=(235, 205, 205))
        polys, adv = glyphs[ch]
        for pl in polys:
            pts = [(x0 + 4 + p[0] * sc, base - p[1] * sc) for p in pl]
            if len(pts) > 1:
                dr.line(pts, fill=(15, 15, 25), width=max(1, int(sc * 12)))
        dr.text((x0 + 5, y0 + 4), ch, fill=(190, 30, 30))
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("font")
    ap.add_argument("out")
    ap.add_argument("--text", default="")
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--px", type=int, default=90)
    ap.add_argument("--cols", type=int, default=16)
    args = ap.parse_args()
    glyphs, cap, xh = parse(args.font)
    if args.sheet:
        img = sheet(glyphs, px=args.px, cols=args.cols, cap=cap, xh=xh)
    else:
        img = draw_text(glyphs, args.text, px=args.px, cap=cap, xh=xh)
    img.save(args.out)
    print("written", args.out, img.size, "glyphs", len(glyphs))


if __name__ == "__main__":
    main()

