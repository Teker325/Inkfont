"""Normalise every lowercase glyph to one size.

Targets, in font units (upem 1000):
  * x-height body        -> XH   (0.5 of the 8 mm line at layout time)
  * ascenders (б в ё й ф) -> CAP  (cap height 662)
  * descenders (д у р ф ц щ з) -> -0.75 * (CAP - XH) below the baseline

Mapping per glyph is piecewise-linear in y and keeps the baseline at 0:
  [y_min .. 0]        -> [-DESC .. 0]
  [0 .. BODY]         -> [0 .. XH]
  [BODY .. y_max]     -> [XH .. CAP]

Glyphs without ascenders are simply stretched so their body top is XH.
"""

import os
import re
import sys

from lxml import etree

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(WS, "out", "Zahar.svg")
BACKUP = FONT + ".bak"

CAP = 662.0
XH = 468.0
BODY = XH                      # assumed body/ascender boundary
DESC = 0.62 * XH              # descender depth (~2.5 mm at a 4 mm x-height)
LOWER = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюя")
ASCENDERS = set("бвё")     # the tall part reaches the cap height
DESCENDERS = set("дзуфцщр")


def fmt(v):
    t = f"{v:.1f}"
    return t[:-2] if t.endswith(".0") else t


def parse_d(d):
    lines = []
    for chunk in d.split("M "):
        chunk = chunk.strip()
        if not chunk:
            continue
        pts = []
        for seg in chunk.split("L "):
            seg = seg.strip()
            if not seg:
                continue
            parts = seg.replace(",", " ").split()
            if len(parts) >= 2:
                try:
                    pts.append([float(parts[0]), float(parts[1])])
                except ValueError:
                    pass
        if len(pts) > 1:
            lines.append(pts)
    return lines


def norm_glyph(lines, ch):
    """Body -> [0, XH], tall part -> CAP, descender -> -DESC."""
    ys = [p[1] for l in lines for p in l]
    y0, y1 = min(ys), max(ys)
    body_top = max(y1, 1e-6)
    out = []
    for l in lines:
        nl = []
        for x, y in l:
            if y < 0 and ch in DESCENDERS:
                y2 = y * (DESC / max(-y0, 1e-6))
            elif y < 0:
                y2 = 0.0
            elif ch in ASCENDERS and y > XH and y1 > XH * 1.02:
                y2 = XH + (y - XH) * (CAP - XH) / (y1 - XH)
            elif ch in ASCENDERS:
                y2 = y
            else:
                # map the body extent onto [0, XH] (works even if it floats)
                y2 = (y - y0) * XH / max(y1 - y0, 1e-6)
            nl.append([x, y2])
        out.append(nl)
    return out


def norm_y(y, y_min, y_max):
    if y < 0:
        depth = max(-y_min, 1e-6)
        return y * (DESC / depth)
    if y_max <= BODY * 1.12:          # no ascender: stretch the body to XH
        return y * (XH / max(y_max, 1e-6))
    if y <= BODY:
        return y * (XH / BODY)
    top = max(y_max, BODY + 1e-6)
    return XH + (y - BODY) * (CAP - XH) / (top - BODY)


def main():
    if not os.path.exists(BACKUP):  # keep one untouched copy next to the font
        open(BACKUP, "wb").write(open(FONT, "rb").read())
    tree = etree.parse(FONT)
    root = tree.getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    font = root.find(".//s:font", ns)

    changed = 0
    for el in font:
        if etree.QName(el).localname != "glyph":
            continue
        u = el.get("unicode")
        if not u or len(u) != 1 or u not in LOWER:
            continue
        lines = parse_d(el.get("d") or "")
        if not lines:
            continue
        lines = norm_glyph(lines, u)
        d = " ".join(
            " ".join([f"M {fmt(l[0][0])} {fmt(l[0][1])}"] +
                     [f"L {fmt(p[0])} {fmt(p[1])}" for p in l[1:]])
            for l in lines
        )
        el.set("d", d)
        changed += 1

    tree.write(FONT, encoding="utf-8", xml_declaration=True)
    print(f"normalised {changed} lowercase glyphs; XH={XH} CAP={CAP} DESC={DESC:.1f}")

    # report
    tree = etree.parse(FONT)
    root = tree.getroot()
    font = root.find(".//s:font", ns)
    rows = []
    for el in font:
        if etree.QName(el).localname != "glyph":
            continue
        u = el.get("unicode")
        if not u or len(u) != 1 or u not in LOWER:
            continue
        ys = [float(m) for m in re.findall(r"[-+]?\d*\.?\d+", el.get("d") or "")[1::2]]
        if ys:
            rows.append((u, min(ys), max(ys)))
    print("ch   bottom   top")
    for u, a, b in sorted(rows, key=lambda r: ord(r[0])):
        print(f"{u:2s} {a:7.0f} {b:6.0f}")


if __name__ == "__main__":
    main()
