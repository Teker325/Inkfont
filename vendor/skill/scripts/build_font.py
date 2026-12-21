"""Build a Hershey SVG font from extracted strokes (glyphs.json).

Input format (as produced by extract_font2.py):
    {"а": [[[x, y], ...], ...], ...}   # mm, baseline y = 0, y is up

Every glyph is normalised before writing:
  body of lowercase  -> XH (default 4 mm = 0.5 of an 8 mm line)
  ascenders          -> CAP (1.414 x XH)
  descenders         -> -0.62 x XH below the baseline
  uppercase          -> scaled to CAP and put on the baseline

Missing Latin A B C E a b c e can be filled with printed forms (--latin-print),
which is what a Cyrillic-only specimen usually needs.
"""

import argparse
import json
import math
import os

CAP_UNITS = 662.0
XH_UNITS = 468.0
LB = 45.0
UPPER = set("АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ")
LOWER = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюя")
PUNCT_OFFSET = set(".,;:")

LATIN = {
    "A": [[(60, 0), (330, 662), (600, 0)], [(150, 210), (510, 210)]],
    "B": [[(70, 0), (70, 662)],
          [(70, 662), (330, 662), (400, 590), (400, 470), (330, 400), (70, 400)],
          [(70, 400), (350, 400), (430, 320), (430, 140), (350, 60), (70, 60)]],
    "C": [[(560, 540), (430, 650), (240, 650), (90, 500), (90, 160),
           (240, 10), (430, 10), (560, 120)]],
    "E": [[(70, 0), (70, 662)], [(70, 662), (520, 662)],
          [(70, 340), (420, 340)], [(70, 0), (520, 0)]],
    "a": [[(380, 468), (380, 0)],
          [(380, 330), (290, 468), (160, 468), (70, 380), (70, 120), (160, 0),
           (290, 0), (380, 90)]],
    "b": [[(70, 0), (70, 662)],
          [(70, 340), (170, 468), (290, 468), (370, 380), (370, 110), (290, 0),
           (170, 0), (70, 90)]],
    "c": [[(340, 370), (260, 468), (150, 468), (70, 380), (70, 110), (150, 0),
           (260, 0), (340, 90)]],
    "e": [[(70, 250), (350, 250), (350, 340), (270, 468), (150, 468), (70, 380),
           (70, 110), (150, 0), (290, 0), (350, 60)]],
}


def fmt(v):
    t = f"{v:.1f}"
    return t[:-2] if t.endswith(".0") else t


def bbox(polys):
    xs = [p[0] for pl in polys for p in pl]
    ys = [p[1] for pl in polys for p in pl]
    return min(xs), min(ys), max(xs), max(ys)


def emit(polys):
    return " ".join(
        " ".join([f"M {fmt(pl[0][0])} {fmt(pl[0][1])}"] +
                 [f"L {fmt(p[0])} {fmt(p[1])}" for p in pl[1:]])
        for pl in polys if len(pl) > 1)


def normalise(polys, ch, xh, cap, desc, tall):
    """Scale one glyph into the target metrics (mm), keeping the baseline."""
    _, y0, _, y1 = bbox(polys)
    out = []
    for pl in polys:
        nl = []
        for x, y in pl:
            if y < 0:                                   # descender tail
                yy = y * (desc / max(-y0, 1e-6))
            elif ch in tall and y1 > xh * 1.05:         # ascender letter
                base0 = max(y0, 0.0)
                if y <= xh:
                    yy = (y - base0) * xh / max(xh - base0, 1e-6)
                else:
                    yy = xh + (y - xh) * (cap - xh) / max(y1 - xh, 1e-6)
            elif ch in tall:
                base0 = max(y0, 0.0)
                yy = (y - base0) * xh / max(y1 - base0, 1e-6)
            elif y1 > 1e-6:
                base0 = max(y0, 0.0)                    # letters that float are pulled down
                yy = (y - base0) * xh / max(y1 - base0, 1e-6)
            else:
                yy = y
            nl.append((x, yy))
        out.append(nl)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("glyphs", help="JSON from extract_font2.py")
    ap.add_argument("--out", default="font.svg")
    ap.add_argument("--family", default="Hand")
    ap.add_argument("--x-height-mm", type=float, default=4.0)
    ap.add_argument("--descender", type=float, default=0.62,
                    help="tail depth as a fraction of the x-height")
    ap.add_argument("--tall", default="", help="letters whose top reaches CAP")
    ap.add_argument("--latin-print", action="store_true",
                    help="add printed A B C E a b c e if they are missing")
    ap.add_argument("--old", default="", help="font whose glyphs fill the gaps")
    args = ap.parse_args()

    xh = args.x_height_mm
    cap = xh * CAP_UNITS / XH_UNITS
    desc = args.descender * xh
    tall = set(args.tall)

    raw = json.load(open(args.glyphs, encoding="utf-8"))
    glyphs = {ch: v for ch, v in raw.items() if v}
    print(f"glyphs in: {len(glyphs)}")

    tones = sorted(bbox(v)[3] for c, v in glyphs.items() if c in LOWER)
    med_low = tones[len(tones) // 2] if tones else xh
    if not tall:                                   # auto-detect ascenders
        tall = {c for c, v in glyphs.items() if c in LOWER and bbox(v)[3] > 1.35 * med_low}
    print("tall letters:", "".join(sorted(tall)) or "-")

    out_font = {}
    for ch, polys in glyphs.items():
        out_font[ch] = normalise(polys, ch, xh, cap, desc, tall)

    # uppercase: uniform scale to CAP, sit on the baseline
    for ch, polys in list(out_font.items()):
        if ch not in UPPER:
            continue
        x0, y0, x1, y1 = bbox(polys)
        h = max(y1 - y0, 1e-6)
        k = cap / h
        out_font[ch] = [[((p[0] - x0) * k, (p[1] - y0) * k) for p in pl] for pl in polys]

    if args.old and os.path.exists(args.old):
        from lxml import etree
        ns = {"s": "http://www.w3.org/2000/svg"}
        root = etree.parse(args.old).getroot()
        font = root.find(".//s:font", ns)
        for el in font:
            if etree.QName(el).localname != "glyph":
                continue
            u = el.get("unicode")
            if not u or len(u) != 1 or u in out_font or not (el.get("d") or ""):
                continue
            polys = []
            for chunk in el.get("d").split("M "):
                chunk = chunk.strip()
                if not chunk:
                    continue
                pl = []
                for seg in chunk.split("L "):
                    seg = seg.strip()
                    if not seg:
                        continue
                    a, b = seg.replace(",", " ").split()[:2]
                    pl.append((float(a) / XH_UNITS * xh, float(b) / XH_UNITS * xh))
                if len(pl) > 1:
                    polys.append(pl)
            out_font[u] = polys
        print("filled from", args.old)

    if args.latin_print:
        for ch, polys in LATIN.items():
            if ch not in out_font:
                out_font[ch] = [[(x / XH_UNITS * xh + LB * 0, y / XH_UNITS * xh) for x, y in pl]
                                for pl in polys]

    scale = XH_UNITS / xh          # mm -> font units
    widths = {c: (bbox(v)[2] - bbox(v)[0]) * scale for c, v in out_font.items()
              if len(v) and len(v[0]) > 1}
    lo = sorted(w for c, w in widths.items() if c in LOWER)
    up = sorted(w for c, w in widths.items() if c in UPPER)
    lo_med = lo[len(lo) // 2] if lo else 400.0
    up_med = up[len(up) // 2] if up else 600.0

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="100%" height="100%">',
           "<defs>", f'<font id="{args.family}" horiz-adv-x="500">',
           f'<font-face font-family="{args.family}" units-per-em="1000" ascent="800" '
           f'descent="-200" cap-height="{fmt(CAP_UNITS)}" x-height="{fmt(XH_UNITS)}"/>',
           '<missing-glyph horiz-adv-x="500" d="M 40 0 L 460 0 L 460 660 L 40 660 L 40 0"/>']
    n = 0
    for ch in sorted(out_font, key=ord):
        polys = out_font[ch]
        if not polys:
            continue
        x0 = bbox(polys)[0]
        polys = [[((p[0] - x0) * scale + LB, p[1] * scale) for p in pl] for pl in polys]
        w = (bbox(polys)[2] - LB)
        med = lo_med if ch in LOWER else (up_med if ch in UPPER else None)
        if med and w > 1.55 * med:
            w = 1.55 * med
        adv = max(w, 60.0) + 2 * LB if ch in PUNCT_OFFSET else w + 2 * LB
        uni = ch.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
        out.append(f'<glyph unicode="{uni}" glyph-name="uni{ord(ch):04X}" '
                   f'd="{emit(polys)}" horiz-adv-x="{fmt(adv)}"/>')
        n += 1
    out.append('<glyph unicode=" " glyph-name="space" horiz-adv-x="380"/>')
    out += ["</font>", "</defs>", "</svg>"]
    open(args.out, "w", encoding="utf-8").write("\n".join(out))
    print(f"written {args.out}: {n + 1} glyphs, x-height {xh} mm, cap {cap:.2f} mm, "
          f"tail {desc:.2f} mm")


if __name__ == "__main__":
    main()
