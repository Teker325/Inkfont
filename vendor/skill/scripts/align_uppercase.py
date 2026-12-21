"""Put every uppercase glyph on the baseline (shift y so the lowest ink = 0)."""

import os
import re
import sys

from lxml import etree

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(WS, "out", "Zahar.svg")
UPPER = set("АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ")


def fmt(v):
    t = f"{v:.1f}"
    return t[:-2] if t.endswith(".0") else t


def main():
    tree = etree.parse(FONT)
    root = tree.getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    font = root.find(".//s:font", ns)
    moved = 0
    for el in font:
        if etree.QName(el).localname != "glyph":
            continue
        u = el.get("unicode")
        if not u or len(u) != 1 or u not in UPPER:
            continue
        d = el.get("d") or ""
        if not d:
            continue
        n = [float(t) for t in re.findall(r"[-+]?\d*\.?\d+", d)]
        ys = n[1::2]
        shift = -min(ys)
        if abs(shift) < 1.0:
            continue
        parts = []
        for chunk in d.split("M "):
            chunk = chunk.strip()
            if not chunk:
                continue
            pts = []
            for seg in chunk.split("L "):
                seg = seg.strip()
                if not seg:
                    continue
                a, b = seg.replace(",", " ").split()[:2]
                pts.append((float(a), float(b) + shift))
            s = [f"M {fmt(pts[0][0])} {fmt(pts[0][1])}"]
            s += [f"L {fmt(p[0])} {fmt(p[1])}" for p in pts[1:]]
            parts.append(" ".join(s))
        el.set("d", " ".join(parts))
        moved += 1
    tree.write(FONT, encoding="utf-8", xml_declaration=True)
    print(f"aligned {moved} uppercase glyphs to the baseline")


if __name__ == "__main__":
    main()
