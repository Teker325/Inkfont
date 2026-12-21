"""Assemble a Hershey SVG font from extracted strokes (glyphs.json).

Why not the skill's ``build_font.py``: that one squashes the body of every glyph
to the x-height and then rescales the capitals, which stretches every uppercase
letter 1.41x horizontally and makes digits x-height tall.

Here:

* one global millimetres -> units factor, taken from the median capital height,
  so every glyph keeps the size it was written in;
* vertical placement per glyph: body letters and digits sit on the baseline,
  letters with a tail keep their natural tail (the extracted coordinates are
  already anchored to the measured row baseline), punctuation stays where the
  writer put it;
* dots survive (extracted as small circles).

Non-ASCII characters are written as escape sequences on purpose: this file went
through a Windows text round trip once and the Cyrillic literals came back
double-encoded, silently disabling every letter class.

    python build2.py glyphs.json --out Nikita4.svg --family "Nikita 4"
"""

import argparse
import json
import os

CAP_UNITS = 662.0
XH_UNITS = 468.0
LB = 68.0                     # side bearing added to every advance

CYR_UPPER = range(0x0410, 0x0430)      # А..Я
CYR_LOWER = range(0x0430, 0x0450)      # а..я
LAT_UPPER = range(0x41, 0x5B)          # A..Z
LAT_LOWER = range(0x61, 0x7B)          # a..z
DIGITS_R = range(0x30, 0x3A)           # 0..9

UPPER = {chr(c) for c in CYR_UPPER} | {chr(c) for c in LAT_UPPER} | {chr(0x0401)}
LOWER = {chr(c) for c in CYR_LOWER} | {chr(c) for c in LAT_LOWER} | {chr(0x0451)}
DIGITS = {chr(c) for c in DIGITS_R}

# letters whose tail goes under the baseline (lowercase Cyrillic: р у ф ц щ д з,
# uppercase: Д Ц Щ У Ф; Latin: g p q y; plus the comma)
DESC = ({chr(c) for c in (0x0440, 0x0443, 0x0444, 0x0446, 0x0449, 0x0434, 0x0437)}
        | {chr(c) for c in (0x0414, 0x0426, 0x0429, 0x0423, 0x0424)}
        | set("gpqy") | {chr(0x2C)})

# letters whose body reaches the capital height (Cyrillic б в, Latin b d f h k l t)
TALL = {chr(c) for c in (0x0431, 0x0432, 0x0451, 0x0439)} | set("bdfhklt")

# typographic aliases so real texts never fall back to the missing-glyph box
ALIASES = {chr(0x00A0): " ", chr(0x2018): "'", chr(0x2019): "'",
           chr(0x201C): '"', chr(0x201D): '"', chr(0x201E): '"',
           chr(0x2212): "-", chr(0x2010): "-", chr(0x00AD): "-"}

# the writer's long dashes came out 18 mm wide (two dashes merged inside the
# cell) - rebuild them from the hyphen, keeping its height
DASH_TARGET = {chr(0x2013): 6.5, chr(0x2014): 10.5}

# Typographic spacing tuned by hand on a rendered sheet: ch (U+0447) and the
# soft sign (U+044C) almost touch their neighbour because of the long hooks,
# so their advance gets 1.2x; g (U+0433) needed a further third on top
# (1.2 * 4/3 = 1.6). The comma stands too far from the word, so its ink is
# tucked left while the advance is kept.
SPACING = {chr(0x0447): 1.2, chr(0x044C): 1.2, chr(0x0433): 1.6}
TUCK = {chr(0x002C): 80.0}


def bbox(polys):
    xs = [p[0] for pl in polys for p in pl]
    ys = [p[1] for pl in polys for p in pl]
    return min(xs), min(ys), max(xs), max(ys)


def fmt(v):
    t = f"{v:.1f}"
    return t[:-2] if t.endswith(".0") else t


def emit(polys):
    parts = []
    for pl in polys:
        if len(pl) < 2:
            continue
        parts.append("M " + fmt(pl[0][0]) + " " + fmt(pl[0][1]) + " " +
                     " ".join(f"L {fmt(p[0])} {fmt(p[1])}" for p in pl[1:]))
    return " ".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("glyphs")
    ap.add_argument("--out", default="font.svg")
    ap.add_argument("--family", default="Hand")
    ap.add_argument("--cap-mm", type=float, default=0.0,
                    help="capital height in the specimen, mm (auto if 0)")
    args = ap.parse_args()

    with open(args.glyphs, encoding="utf-8") as fh:
        raw = json.load(fh)
    glyphs = {ch: v for ch, v in raw.items() if len(ch) == 1 and v}
    print(f"glyphs in: {len(glyphs)}")
    assert chr(0x0430) in LOWER and chr(0x0410) in UPPER, "character sets are broken"

    caps = [bbox(v)[3] - bbox(v)[1] for c, v in glyphs.items()
            if c in UPPER and bbox(v)[3] - bbox(v)[1] > 4]
    caps.sort()
    cap_mm = args.cap_mm if args.cap_mm > 0 else (caps[len(caps) // 2] if caps else 9.5)
    cap_mm = max(0.1, float(cap_mm))
    s = CAP_UNITS / cap_mm                       # units per millimetre
    print(f"capital height in specimen {cap_mm:.2f} mm -> {s:.1f} units/mm "
          f"(from {len(caps)} capitals)")

    bodies = []
    for c, v in glyphs.items():
        if c in LOWER and c not in TALL and c not in DESC:
            x0, y0, x1, y1 = bbox(v)
            if y1 - y0 > 1.0:
                bodies.append(y1 - y0)
    bodies.sort()
    xh_mm = bodies[len(bodies) // 2] if bodies else cap_mm / 1.414
    print(f"x-height in specimen {xh_mm:.2f} mm -> {xh_mm * s:.0f} units")

    # long dashes: rebuild from the hyphen
    if chr(0x2D) in glyphs:
        hx0, hy0, hx1, hy1 = bbox(glyphs[chr(0x2D)])
        hmid = (hy0 + hy1) / 2.0
        for ch, target in DASH_TARGET.items():
            if ch not in glyphs:
                continue
            gx0, gy0, gx1, gy1 = bbox(glyphs[ch])
            k = target / max(gx1 - gx0, 1e-6)
            gmid = (gy0 + gy1) / 2.0
            cxs = (gx0 + gx1) / 2.0
            glyphs[ch] = [[((p[0] - cxs) * k + cxs, p[1] - gmid + hmid) for p in pl]
                          for pl in glyphs[ch]]

    out = {}
    for ch, polys in glyphs.items():
        x0, y0, x1, y1 = bbox(polys)
        if ch in DESC:
            # y0 is the tail tip, so it cannot anchor the body: the extraction is
            # already measured against the writing line.  Only pull the glyph down
            # when the whole letter (tail included) floats above the line.
            dy = -max(0.0, y0)
        elif ch in UPPER or ch in DIGITS or ch in LOWER:
            dy = -y0
        else:
            dy = 0.0                              # punctuation: leave as written
        out[ch] = [[((p[0] - x0) * s, (p[1] + dy) * s) for p in pl] for pl in polys]

    for alias, base in ALIASES.items():
        if base in out and alias not in out:
            out[alias] = [[(p[0], p[1]) for p in pl] for pl in out[base]]

    widths = {c: bbox(v)[2] for c, v in out.items() if v}
    lo = sorted(w for c, w in widths.items() if c in LOWER)
    up = sorted(w for c, w in widths.items() if c in UPPER)
    lo_med = lo[len(lo) // 2] if lo else 400.0
    up_med = up[len(up) // 2] if up else 600.0

    fam_esc = (str(args.family).replace("&", "&amp;").replace("<", "&lt;")
               .replace(">", "&gt;").replace('"', "&quot;"))
    svg = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="100%" height="100%">',
           "<defs>", f'<font id="{fam_esc}" horiz-adv-x="500">',
           f'<font-face font-family="{fam_esc}" units-per-em="1000" ascent="800" '
           f'descent="-200" cap-height="{fmt(CAP_UNITS)}" x-height="{fmt(xh_mm * s)}"/>',
           '<missing-glyph horiz-adv-x="500" d="M 40 0 L 460 0 L 460 660 L 40 660 L 40 0"/>']
    n = 0
    report = []
    for ch in sorted(out, key=ord):
        polys = out[ch]
        if not polys:
            continue
        x0, y0, x1, y1 = bbox(polys)
        w = x1
        med = lo_med if ch in LOWER else (up_med if ch in UPPER else None)
        if med and w > 1.55 * med:
            w = 1.55 * med
        adv = max(w, 60.0) + 2 * LB
        adv *= SPACING.get(ch, 1.0)
        tuck = TUCK.get(ch)
        if tuck:
            # shift the ink towards the previous letter, keep the advance
            polys = [[(p[0] - tuck, p[1]) for p in pl] for pl in polys]
        uni = (ch.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
               .replace('"', "&quot;"))
        svg.append(f'<glyph unicode="{uni}" glyph-name="uni{ord(ch):04X}" '
                   f'd="{emit(polys)}" horiz-adv-x="{fmt(adv)}"/>')
        report.append((ch, y0, y1, x1, adv))
        n += 1
    svg.append('<glyph unicode=" " glyph-name="space" horiz-adv-x="380"/>')
    svg.append('<glyph unicode="&#160;" glyph-name="uni00A0" horiz-adv-x="380"/>')
    svg += ["</font>", "</defs>", "</svg>"]
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(svg))
    print(f"written {args.out}: {n + 2} glyphs, cap {CAP_UNITS:.0f}, "
          f"x-height {xh_mm * s:.0f}")

    print("\nch      y0      y1   width   advance")
    for ch, y0, y1, w, adv in report:
        flag = ""
        if ch in LOWER and ch not in DESC and abs(y0) > 6:
            flag = "  <-- not on baseline"
        print(f"{ch!r:6} {y0:7.1f} {y1:7.1f} {w:7.1f} {adv:8.1f}{flag}")


if __name__ == "__main__":
    main()
