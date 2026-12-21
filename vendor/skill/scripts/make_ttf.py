"""Turn the one-line SVG font into an installable TTF (pen strokes -> outlines).

Every polyline of the Hershey font is stroked with a round pen: each segment
becomes a rectangle and every vertex a small disc.  All contours are wound the
same way, so the non-zero fill rule merges them into one silhouette - exactly
what a pen of that width would leave on paper.

    python make_ttf.py Nikita4.svg --out Nikita4.ttf --pen-mm 0.45 --name "Nikita 4"
"""

import argparse
import math
import os
import re
import sys

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from render_font import parse  # noqa: E402


def circle(cx, cy, r, n=10):
    return [(cx + r * math.cos(-2 * math.pi * i / n),
             cy + r * math.sin(-2 * math.pi * i / n)) for i in range(n)]


def seg_quad(p, q, r):
    """Rectangle around segment p-q with half width r (clockwise in y-up)."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    n = math.hypot(dx, dy)
    if n < 1e-6:
        return None
    nx, ny = -dy / n * r, dx / n * r
    return [(p[0] + nx, p[1] + ny), (q[0] + nx, q[1] + ny),
            (q[0] - nx, q[1] - ny), (p[0] - nx, p[1] - ny)]


_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def _ascii_ps(text: str, fallback: str = "Inkfont") -> str:
    out = []
    for ch in (text or ""):
        lo = ch.lower()
        if lo in _TRANSLIT:
            t = _TRANSLIT[lo]
            out.append(t.capitalize() if ch.isupper() and t else t)
        elif "A" <= ch <= "Z" or "a" <= ch <= "z" or "0" <= ch <= "9" or ch in "_-":
            out.append(ch)
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "", "".join(out))[:48]
    return cleaned or fallback


SIDE = 24.0        # extra side bearing, units


def glyph_contours(polys, half):
    contours = []
    for pl in polys:
        if len(pl) < 2:
            if len(pl) == 1:
                contours.append(circle(pl[0][0], pl[0][1], half))
            continue
        for i in range(len(pl) - 1):
            q = seg_quad((pl[i][0] + SIDE, pl[i][1]), (pl[i + 1][0] + SIDE, pl[i + 1][1]),
                         half)
            if q:
                contours.append(q)
        for x, y in pl:
            contours.append(circle(x + SIDE, y, half, 8))
    return contours


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("--out", default="font.ttf")
    ap.add_argument("--pen-mm", type=float, default=0.45)
    ap.add_argument("--name", default="Nikita 4")
    ap.add_argument("--style", default="Regular")
    args = ap.parse_args()

    glyphs, cap, xh = parse(args.svg)
    units_per_mm = cap / 9.4 if False else None      # not needed: units are units
    # pen width: the font maps a 9.4 mm capital to 662 units, so 1 mm ~ 70.4 units
    mm_units = 662.0 / 9.4
    half = args.pen_mm * mm_units / 2.0
    print(f"pen {args.pen_mm} mm -> {2 * half:.1f} units, cap {cap:.0f}, xh {xh:.0f}")

    names = []
    cmap = {}
    metrics = {}
    tt_glyphs = {}

    order = [".notdef"] + [f"uni{ord(c):04X}" for c in sorted(glyphs, key=ord)]
    name_of = {c: f"uni{ord(c):04X}" for c in glyphs}

    pen = TTGlyphPen(None)
    tt_glyphs[".notdef"] = pen.glyph()
    metrics[".notdef"] = (500, 0)

    for ch in sorted(glyphs, key=ord):
        polys, adv = glyphs[ch]
        contours = glyph_contours(polys, half)
        pen = TTGlyphPen(None)
        for c in contours:
            pen.moveTo((round(c[0][0]), round(c[0][1])))
            for p in c[1:]:
                pen.lineTo((round(p[0]), round(p[1])))
            pen.closePath()
        tt_glyphs[name_of[ch]] = pen.glyph()
        xs = [p[0] for pl in polys for p in pl]
        lsb = round(min(xs) + SIDE - half) if xs else 0
        metrics[name_of[ch]] = (round(adv + 2 * SIDE), lsb)
        cmap[ord(ch)] = name_of[ch]

    # the SVG font stores space and NBSP as glyphs without an outline, so the
    # parser above skips them - a TTF without U+0020 renders boxes in Word
    for code, gname, adv in ((0x20, "space", 380), (0xA0, "uni00A0", 380)):
        if code in cmap:
            continue
        pen = TTGlyphPen(None)
        tt_glyphs[gname] = pen.glyph()
        metrics[gname] = (adv, 0)
        cmap[code] = gname
        order.append(gname)

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(tt_glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=800, descent=-200, lineGap=200)
    ps_family = _ascii_ps(args.name, "Inkfont")
    ps_style = _ascii_ps(args.style, "Regular")
    fb.setupNameTable({
        "familyName": args.name,
        "styleName": args.style,
        "psName": f"{ps_family}-{ps_style}"[:63],
        "fullName": f"{args.name} {args.style}",
        "version": "Version 1.000",
        "uniqueFontIdentifier": f"{ps_family}-{ps_style}-1.000",
    })
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, sTypoLineGap=200,
                usWinAscent=800, usWinDescent=200, sxHeight=round(xh),
                sCapHeight=round(cap), achVendID="NKT4", fsType=0)
    fb.setupPost(italicAngle=0.0, isFixedPitch=0)
    fb.save(args.out)
    print("written", args.out, "glyphs", len(tt_glyphs),
          "size", os.path.getsize(args.out))


if __name__ == "__main__":
    main()
