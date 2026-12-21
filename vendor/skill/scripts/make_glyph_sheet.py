"""Editable glyph sheet for the Nikita 4 font (A4, one layer to edit).

Same idea as the skill's ``make_editable.py``, but the geometry is sized so that
*all* 158 glyphs fit on a single A4 page and the sheet matches
``import_sheet.py --cell 14.5x15 --origin 10.75,26 --base 10 --k 0.0095``.

Layers:
  guides – cell frames + blue dashed baseline (not editable on import)
  glyphs – one <g id="glyph-XXXX" data-baseline="..."> per character   <- edit this
  labels – character name and U+ code (used to map cells back on import)

    python make_glyph_sheet.py out/Nikita4.svg out/Nikita4_editable.svg
"""

import os
import sys

from lxml import etree

NS = "http://www.w3.org/2000/svg"
INK = "http://www.inkscape.org/namespaces/inkscape"

K = 0.0095              # mm per font unit on the sheet
PAGE_W, PAGE_H = 210.0, 297.0
COLS = 13
CELL_W, CELL_H = 14.5, 15.0
BASE_IN_CELL = 10.0
LABEL_OFF = 0.8
Y0 = 26.0


def geometry():
    """Sheet geometry; ``apply_edits.py`` reuses it, so both stay in sync."""
    return {"cols": COLS, "cell_w": CELL_W, "cell_h": CELL_H,
            "x0": (PAGE_W - COLS * CELL_W) / 2, "y0": Y0,
            "base": BASE_IN_CELL, "k": K}


def parse_d(d):
    lines = []
    for chunk in (d or "").split("M "):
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
    root = etree.parse(path).getroot()
    font = root.find(".//s:font", {"s": NS})
    family = font.get("id") or "Hand"
    face = font.find("s:font-face", {"s": NS})
    xh = face.get("x-height") if face is not None else "?"
    glyphs = {}
    for el in font:
        if etree.QName(el).localname != "glyph":
            continue
        u = el.get("unicode")
        if not u or len(u) != 1:
            continue
        glyphs[u] = (parse_d(el.get("d") or ""), float(el.get("horiz-adv-x") or 500))
    return family, xh, glyphs


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def esc_attr(s):
    return esc(s).replace('"', "&quot;")


def wrap_text(text, size_mm, max_w_mm):
    """Wrap a caption so it never runs off the page (Arial metrics via PyMuPDF)."""
    try:
        import pymupdf
        f = pymupdf.Font(fontfile=r"C:\Windows\Fonts\arial.ttf")
        width = lambda s: f.text_length(s, size_mm * 2.834645) / 2.834645
    except Exception:
        width = lambda s: len(s) * size_mm * 0.5
    words, lines, cur = text.split(" "), [], ""
    for w in words:
        probe = (cur + " " + w).strip()
        if width(probe) <= max_w_mm or not cur:
            cur = probe
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "out/Nikita4.svg"
    out = sys.argv[2] if len(sys.argv) > 2 else "out/Nikita4_editable.svg"
    family, xh, glyphs = load_font(src)
    order = sorted(glyphs, key=ord)
    rows = (len(order) + COLS - 1) // COLS
    g = geometry()
    grid_w = COLS * CELL_W
    x0 = g["x0"]
    text_w = grid_w

    guides, glyph_layer, labels = [], [], []
    drawn = 0
    for idx, ch in enumerate(order):
        lines, adv = glyphs[ch]
        r, c = divmod(idx, COLS)
        cx = x0 + c * CELL_W
        cy = Y0 + r * CELL_H
        baseline = cy + BASE_IN_CELL
        guides.append(
            f'<rect x="{cx:.2f}" y="{cy:.2f}" width="{CELL_W:.2f}" height="{CELL_H:.2f}" '
            f'fill="none" stroke="#e6e6e6" stroke-width="0.15"/>')
        guides.append(
            f'<line x1="{cx + 1:.2f}" y1="{baseline:.2f}" x2="{cx + CELL_W - 1:.2f}" '
            f'y2="{baseline:.2f}" stroke="#8fb0d8" stroke-width="0.18" '
            f'stroke-dasharray="1.0 1.0"/>')
        guides.append(
            f'<line x1="{cx + 1:.2f}" y1="{baseline - 468 * K:.2f}" '
            f'x2="{cx + CELL_W - 1:.2f}" y2="{baseline - 468 * K:.2f}" '
            f'stroke="#e8edf6" stroke-width="0.15" stroke-dasharray="0.6 1.4"/>')
        labels.append(
            f'<text x="{cx + CELL_W / 2:.2f}" y="{cy + CELL_H - LABEL_OFF:.2f}" '
            f'font-family="Arial, sans-serif" font-size="2.6" fill="#6f6f6f" '
            f'text-anchor="middle">{esc(ch)} '
            f'<tspan fill="#b4b4b4">U+{ord(ch):04X}</tspan></text>')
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
            f'<g id="glyph-{ord(ch):04X}" inkscape:label="{esc_attr(ch)}" '
            f'data-baseline="{baseline:.2f}" data-advance="{adv:.0f}">'
            f'<path d="{" ".join(parts)}" fill="none" stroke="#101010" '
            f'stroke-width="0.32" stroke-linecap="round" stroke-linejoin="round"/></g>')
        drawn += 1

    head = [
        f'<text x="{x0:.2f}" y="12.5" font-family="Arial, sans-serif" font-size="4.2" '
        f'fill="#222">Шрифт «{esc(family)}» — лист правки глифов '
        f'({drawn} символов, cap 662, x-height {float(xh):.0f})</text>',
    ]
    notes = [
        "Правьте только слой «glyphs» (снять замок). Одна клетка — один символ, "
        "синяя пунктирная линия — базовая линия.",
        "Не расцепляйте группы glyph-XXXX, не трогайте слои «guides» и «labels». "
        "Сохраните как Inkscape SVG и пришлите файл обратно.",
        f"Масштаб {K} мм/юнит: заглавная ≈ {662 * K:.1f} мм. "
        "Подпись внизу клетки — сам символ и его код U+XXXX.",
    ]
    y = 16.8
    for note in notes:
        for line in wrap_text(note, 2.6, text_w):
            head.append(f'<text x="{x0:.2f}" y="{y:.2f}" font-family="Arial, sans-serif" '
                        f'font-size="2.6" fill="#555">{esc(line)}</text>')
            y += 3.1

    svg = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="{NS}" xmlns:inkscape="{INK}" version="1.1" '
           f'width="{PAGE_W}mm" height="{PAGE_H}mm" viewBox="0 0 {PAGE_W} {PAGE_H}">',
           '<rect width="100%" height="100%" fill="white"/>']
    svg += head
    svg.append('<g inkscape:groupmode="layer" inkscape:label="guides" id="layer-guides">')
    svg += guides
    svg.append("</g>")
    svg.append('<g inkscape:groupmode="layer" inkscape:label="glyphs" id="layer-glyphs" '
               'inkscape:insensitive="false">')
    svg += glyph_layer
    svg.append("</g>")
    svg.append('<g inkscape:groupmode="layer" inkscape:label="labels" id="layer-labels" '
               'style="pointer-events:none">')
    svg += labels
    svg.append("</g>")
    svg.append("</svg>")

    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    open(out, "w", encoding="utf-8").write("\n".join(svg))
    print(f"written {out}: {drawn} glyph groups, {rows} rows, "
          f"geometry {CELL_W}x{CELL_H} mm, origin {x0:.2f},{Y0}, base {BASE_IN_CELL}, K {K}")


if __name__ == "__main__":
    main()
