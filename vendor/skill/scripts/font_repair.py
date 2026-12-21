"""Repair a broken single-line SVG font: outline ribbons -> centre lines.

Typical use: a hand-made ``<name>-SVG.svg`` whose glyphs are closed thin
outlines, with broken advances (negative values) and missing characters.

  * every ribbon contour is reduced to its centre line,
  * advances are recomputed from the centre-line width,
  * missing characters (quote, nbsp) and typographic dashes/quotes are added,
  * cap height is normalised so the font matches the Hershey set.
"""

import argparse
import math
import os
import re
import sys

from lxml import etree

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)

from centerline_vec import contour_centerline  # noqa: E402

NS = {"s": "http://www.w3.org/2000/svg"}

TARGET_CAP = 662.0
SIDE_BEARING = 32.0

ALIASES = {
    0x2013: ("-", 1.45),
    0x2014: ("-", 2.3),
    0x2212: ("-", 1.2),
    0x2018: ("'", 1.0),
    0x2019: ("'", 1.0),
    0x201C: ('"', 1.0),
    0x201D: ('"', 1.0),
    0x201E: ('"', 1.0),
    0x00A0: (" ", 1.0),
}


def parse_contours(d):
    contours, cur = [], []
    for m in re.finditer(r"([MLZ])|([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)", d):
        if m.group(1):
            if m.group(1) in "MZ":
                if len(cur) > 3:
                    contours.append(cur)
                cur = []
        else:
            cur.append(float(m.group(2)))
    if len(cur) > 3:
        contours.append(cur)
    out = []
    for c in contours:
        pts = [(c[i], c[i + 1]) for i in range(0, len(c) - 1, 2)]
        if len(pts) > 3:
            out.append(pts)
    return out


def fmt(v):
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


def path_data(lines):
    parts = []
    for line in lines:
        if len(line) < 2:
            continue
        seg = [f"M {fmt(line[0][0])} {fmt(line[0][1])}"]
        seg += [f"L {fmt(p[0])} {fmt(p[1])}" for p in line[1:]]
        parts.append(" ".join(seg))
    return " ".join(parts)


def stretch_x(lines, advance, sx):
    xs = [p[0] for l in lines for p in l]
    if not xs:
        return lines, advance
    x0, x1 = min(xs), max(xs)
    width = x1 - x0
    new_adv = advance * sx
    shift = (new_adv - width * sx) / 2.0 - x0 * sx
    return [[[p[0] * sx + shift, p[1]] for p in l] for l in lines], new_adv


def _esc_xml(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def main():
    global SIDE_BEARING
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="broken SVG font (outline ribbons)")
    ap.add_argument("--out", default="repaired.svg")
    ap.add_argument("--cap", type=float, default=TARGET_CAP)
    ap.add_argument("--side-bearing", type=float, default=SIDE_BEARING)
    ap.add_argument("--family", default="Repaired")
    args = ap.parse_args()

    SIDE_BEARING = args.side_bearing

    root = etree.parse(args.src).getroot()
    font = root.find(".//s:font", NS)
    if font is None:
        font = root.find(".//font")
    if font is None:
        raise SystemExit("в файле нет элемента <font> — это не SVG-шрифт")
    glyphs = {}
    advs = {}
    glyph_els = font.findall("s:glyph", NS) or font.findall("glyph")
    for g in glyph_els:
        u = g.get("unicode")
        d = g.get("d") or ""
        if not u or len(u) != 1:
            continue
        adv = float(g.get("horiz-adv-x") or 500)
        glyphs[u] = parse_contours(d) if d.strip() else []
        advs[u] = adv

    # cap height from uppercase letters (Cyrillic, then Latin, then any glyph)
    caps = []
    for charset in ("АБВГДЕЖЗИКЛМНОПРСТУФХЦЧШЩЭЮЯ", "ABCDEFGHIKLMNOPRSTUVWXYZ"):
        for c in charset:
            if c in glyphs and glyphs[c]:
                ys = [p[1] for cont in glyphs[c] for p in cont]
                if max(ys) - min(ys) > 1e-3:
                    caps.append(max(ys) - min(ys))
        if caps:
            break
    if not caps:
        for contours in glyphs.values():
            if contours:
                ys = [p[1] for cont in contours for p in cont]
                if max(ys) - min(ys) > 1e-3:
                    caps.append(max(ys) - min(ys))
    caps.sort()
    cap_units = caps[len(caps) // 2] if caps else args.cap
    scale = args.cap / cap_units
    print(f"cap {cap_units:.1f} units -> scale {scale:.4f}")

    entries = {}
    fixed_adv = []
    for ch, contours in glyphs.items():
        lines = []
        for cont in contours:
            line = contour_centerline(cont, n=400, trim=0.07, smooth=2, eps=0.8, min_len=10.0)
            if line:
                lines.append(line)
        if not lines:
            if advs[ch] <= 0:
                fixed_adv.append(ch)
                empty_adv = 380.0
            else:
                empty_adv = advs[ch] * scale
            entries[ch] = ("space" if ch == " " else f"uni{ord(ch):04X}", "", empty_adv)
            continue
        if ch == "." and contours:
            # a dot has no centre line: draw a tiny circle instead of a hook
            xs = [p[0] for c in contours for p in c]
            ys = [p[1] for c in contours for p in c]
            cx = (min(xs) + max(xs)) / 2.0
            cy = (min(ys) + max(ys)) / 2.0
            r = max(max(xs) - min(xs), max(ys) - min(ys)) * 0.45
            circ = []
            for k in range(13):
                a = 2 * math.pi * k / 12
                circ.append((cx + r * math.cos(a), cy + r * math.sin(a)))
            lines = [circ]
        xs = [p[0] for l in lines for p in l]
        width = max(xs) - min(xs)
        adv = advs[ch]
        if adv <= 0:
            fixed_adv.append(ch)
        # always recompute spacing from the centre line so it stays tight
        adv = width + SIDE_BEARING
        scaled = [[(x * scale, y * scale) for x, y in l] for l in lines]
        entries[ch] = (f"uni{ord(ch):04X}", path_data(scaled), adv * scale)

    # synthesise the missing double quote from two apostrophes
    if '"' not in entries and "'" in entries and entries["'"][1]:
        gname, d, adv = entries["'"]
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
                    pts.append([float(parts[0]), float(parts[1])])
            if len(pts) > 1:
                lines.append(pts)
        if lines:
            shift = (max(p[0] for l in lines for p in l) - min(p[0] for l in lines for p in l)) * 0.55
            second = [[[p[0] + shift, p[1]] for p in l] for l in lines]
            entries['"'] = ("quotedbl", path_data(lines + second), adv + shift)

    for cp, (src_ch, sx) in ALIASES.items():
        if chr(cp) in entries or src_ch not in entries:
            continue
        gname, d, adv = entries[src_ch]
        if not d:
            entries[chr(cp)] = (f"uni{cp:04X}", "", adv)
            continue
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
                    pts.append([float(parts[0]), float(parts[1])])
            if len(pts) > 1:
                lines.append(pts)
        new_lines, new_adv = stretch_x(lines, adv, sx)
        entries[chr(cp)] = (f"uni{cp:04X}", path_data(new_lines), new_adv)

    # x-height from pure lowercase (Cyrillic or Latin)
    xh = []
    for c in "аоеинустшщьыъэюягклмпхчцзaceinorstuvwxz":
        if c in entries and entries[c][1]:
            ys = []
            for chunk in entries[c][1].split("M "):
                for seg in chunk.split("L "):
                    parts = seg.strip().replace(",", " ").split()
                    if len(parts) >= 2:
                        ys.append(float(parts[1]))
            if ys:
                xh.append(max(ys))
    xh.sort()
    x_height = xh[len(xh) // 2] if xh else round(args.cap * 0.68, 1)

    fam_esc = _esc_xml(args.family)
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="100%" height="100%">',
        "<defs>",
        f'<font id="{fam_esc}" horiz-adv-x="500">',
        f'<font-face font-family="{fam_esc}" units-per-em="1000" ascent="800" descent="-200" '
        f'cap-height="{fmt(args.cap)}" x-height="{fmt(round(x_height,1))}"/>',
        '<missing-glyph horiz-adv-x="500" d="M 40 0 L 460 0 L 460 660 L 40 660 L 40 0"/>',
    ]
    for ch in sorted(entries, key=lambda c: ord(c)):
        gname, d, adv = entries[ch]
        uni = (ch.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                 .replace('"', "&quot;"))
        attrs = [f'unicode="{uni}"', f'glyph-name="{gname}"']
        if d:
            attrs.append(f'd="{d}"')
        attrs.append(f'horiz-adv-x="{fmt(adv)}"')
        out.append("<glyph " + " ".join(attrs) + "/>")
    out += ["</font>", "</defs>", "</svg>"]

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    open(args.out, "w", encoding="utf-8").write("\n".join(out))
    print("glyphs", len(entries), "fixed advances", len(fixed_adv), "".join(fixed_adv))
    print("x-height", round(x_height, 1), "written", args.out, os.path.getsize(args.out))


if __name__ == "__main__":
    main()
