"""Make an editable SVG sheet with every glyph, for hand editing in Inkscape.

Structure (three layers):
  guides  – cell frames and baseline lines (decorative, ignored on import)
  glyphs  – one <g id="glyph-XXXX" data-baseline="..."> per character, each
            holding one <path> with absolute page coordinates
  labels  – printed character names (ignored on import)

Import: scripts/import_editable.py reads layer "glyphs", rebuilds the font
from the edited paths (advance recomputed from the bbox).
"""

import os
import re
import sys

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(WS, "out", "Zahar.svg")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(WS, "out", "Zahar_editable.svg")

K = 0.012           # mm per font unit
PAGE_W, PAGE_H = 210.0, 297.0
MARGIN = 8.0
COLS = 8
CELL_W, CELL_H = 22.0, 19.0
BASE_IN_CELL = 13.5
LABEL_H = 3.0

NS = "http://www.w3.org/2000/svg"
INK = "http://www.inkscape.org/namespaces/inkscape"


def parse_d(d):
    """Return list of polylines [(x,y),...] from an M/L path."""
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
                    pts.append((float(parts[0]), float(parts[1])))
                except ValueError:
                    pass
        if len(pts) > 1:
            lines.append(pts)
    return lines


def load_font(path):
    from lxml import etree

    root = etree.parse(path).getroot()
    ns = {"s": NS}
    font = root.find(".//s:font", ns)
    glyphs = {}
    for el in font:
        if etree.QName(el).localname != "glyph":
            continue
        u = el.get("unicode")
        d = el.get("d") or ""
        if not u or len(u) != 1:
            continue
        glyphs[u] = (parse_d(d), float(el.get("horiz-adv-x") or 500))
    return glyphs


def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def esc_attr(s):
    return esc(s).replace('"', "&quot;")


def main():
    glyphs = load_font(FONT)
    order = sorted(glyphs, key=ord)
    rows = (len(order) + COLS - 1) // COLS
    grid_w = COLS * CELL_W
    grid_h = rows * CELL_H
    x0 = (PAGE_W - grid_w) / 2
    y0 = 26.0

    guides = []
    glyph_layer = []
    labels = []

    for idx, ch in enumerate(order):
        lines, adv = glyphs[ch]
        r, c = divmod(idx, COLS)
        cx = x0 + c * CELL_W
        cy = y0 + r * CELL_H
        baseline = cy + BASE_IN_CELL
        guides.append(f'<rect x="{cx:.2f}" y="{cy:.2f}" width="{CELL_W:.2f}" height="{CELL_H:.2f}" '
                      f'fill="none" stroke="#e2e2e2" stroke-width="0.2"/>')
        guides.append(f'<line x1="{cx + 1:.2f}" y1="{baseline:.2f}" x2="{cx + CELL_W - 1:.2f}" '
                      f'y2="{baseline:.2f}" stroke="#9fb6d9" stroke-width="0.2" stroke-dasharray="1.2 1.2"/>')
        labels.append(f'<text x="{cx + CELL_W / 2:.2f}" y="{cy + CELL_H - 1.2:.2f}" font-family="Arial, sans-serif" '
                      f'font-size="{LABEL_H}" fill="#7a7a7a" text-anchor="middle">{esc(ch)} '
                      f'<tspan fill="#b0b0b0">U+{ord(ch):04X}</tspan></text>')

        if not lines:
            continue
        xs = [p[0] for l in lines for p in l]
        ys = [p[1] for l in lines for p in l]
        gw = (max(xs) - min(xs)) * K
        gx = cx + (CELL_W - gw) / 2 - min(xs) * K
        parts = []
        for l in lines:
            seg = [f"M {gx + l[0][0] * K:.2f} {baseline - l[0][1] * K:.2f}"]
            seg += [f"L {gx + p[0] * K:.2f} {baseline - p[1] * K:.2f}" for p in l[1:]]
            parts.append(" ".join(seg))
        glyph_layer.append(
            f'<g id="glyph-{ord(ch):04X}" inkscape:label="{esc_attr(ch)}" data-baseline="{baseline:.2f}" '
            f'data-advance="{adv:.0f}"><path d="{" ".join(parts)}" fill="none" stroke="#111111" '
            f'stroke-width="0.35" stroke-linecap="round" stroke-linejoin="round"/></g>')

    head = [
        f'<text x="{x0:.2f}" y="14" font-family="Arial, sans-serif" font-size="5" fill="#222">'
        f'Шрифт Zahar — редактируемый лист ({len(order)} символов)</text>',
        f'<text x="{x0:.2f}" y="19.5" font-family="Arial, sans-serif" font-size="3.2" fill="#555">'
        f'Правьте только слой «glyphs»: одна клетка — один символ, синяя пунктирная линия — базовая линия. '
        f'Слой «labels» и «guides» не трогайте. Сохраните как Inkscape SVG и пришлите обратно.</text>',
    ]

    svg = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="{NS}" xmlns:inkscape="{INK}" version="1.1" '
        f'width="{PAGE_W}mm" height="{PAGE_H}mm" viewBox="0 0 {PAGE_W} {PAGE_H}">',
        '<rect width="100%" height="100%" fill="white"/>',
    ]
    svg += head
    svg.append(f'<g inkscape:groupmode="layer" inkscape:label="guides" id="layer-guides">')
    svg += guides
    svg.append("</g>")
    svg.append(f'<g inkscape:groupmode="layer" inkscape:label="glyphs" id="layer-glyphs">')
    svg += glyph_layer
    svg.append("</g>")
    svg.append(f'<g inkscape:groupmode="layer" inkscape:label="labels" id="layer-labels">')
    svg += labels
    svg.append("</g>")
    svg.append("</svg>")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w", encoding="utf-8").write("\n".join(svg))
    print("written", OUT, os.path.getsize(OUT), "glyph groups", len(glyph_layer))


if __name__ == "__main__":
    main()
