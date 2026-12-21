"""Import an edited glyph sheet (Inkscape SVG) back into a Hershey SVG font.

What it survives, learned the hard way:
  * letters detached from their ``glyph-XXXX`` group -> recovered by cell position
    (the ``labels`` layer maps every cell to its code point);
  * paths written with relative commands or curves (m/l/h/v/c/s/q/t/a) -> parsed;
  * group / layer transforms (translate, scale, matrix, rotate) -> composed;
  * missing glyphs -> taken from a fallback font.

Usage:
  python import_sheet.py sheet.svg [--old prev_font.svg] [--out Zahar.svg]
                                   [--cell 22x19] [--origin 17,26] [--base 13.5]
"""

import argparse
import math
import os
import re
import sys

from lxml import etree

NS = {"s": "http://www.w3.org/2000/svg"}
TOKEN = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)")
LOWER = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюя")
UPPER = set("АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ")
PUNCT_OFFSET = set(".,;:")
TARGET_CAP = 662.0
LB = 45.0


# ---------------------------------------------------------------- path parsing
def path_polylines(d, curve_steps=8):
    """Flatten any SVG path into polylines of page coordinates."""
    toks = [(m.group(1), m.group(2)) for m in TOKEN.finditer(d or "")]
    out, cur = [], []
    x = y = 0.0
    start = (0.0, 0.0)
    i = 0
    cmd = None

    def num():
        nonlocal i
        while i < len(toks) and toks[i][0] is not None:
            i += 1
        if i >= len(toks):
            return None
        v = float(toks[i][1])
        i += 1
        return v

    def flush():
        nonlocal cur
        if len(cur) > 1:
            out.append(cur)
        cur = []

    while i < len(toks):
        t, _v = toks[i]
        if t:
            cmd = t
            i += 1
            if cmd in "Zz":
                flush()
                x, y = start
                continue
        if cmd in "Mm":
            nx, ny = num(), num()
            if nx is None:
                break
            if cmd == "m":
                nx, ny = x + nx, y + ny
            flush()
            x, y = nx, ny
            start = (x, y)
            cur = [(x, y)]
            cmd = "L" if cmd == "M" else "l"
        elif cmd in "Ll":
            nx, ny = num(), num()
            if nx is None:
                break
            if cmd == "l":
                nx, ny = x + nx, y + ny
            x, y = nx, ny
            cur.append((x, y))
        elif cmd in "Hh":
            nx = num()
            if nx is None:
                break
            x = x + nx if cmd == "h" else nx
            cur.append((x, y))
        elif cmd in "Vv":
            ny = num()
            if ny is None:
                break
            y = y + ny if cmd == "v" else ny
            cur.append((x, y))
        elif cmd in "Cc":
            a = [num() for _ in range(6)]
            if None in a:
                break
            if cmd == "c":
                a = [a[0] + x, a[1] + y, a[2] + x, a[3] + y, a[4] + x, a[5] + y]
            x0, y0 = x, y
            for s in range(1, curve_steps + 1):
                t2 = s / curve_steps
                mt = 1 - t2
                cur.append((mt ** 3 * x0 + 3 * mt ** 2 * t2 * a[0] + 3 * mt * t2 ** 2 * a[2] + t2 ** 3 * a[4],
                            mt ** 3 * y0 + 3 * mt ** 2 * t2 * a[1] + 3 * mt * t2 ** 2 * a[3] + t2 ** 3 * a[5]))
            x, y = a[4], a[5]
        elif cmd in "Qq":
            a = [num() for _ in range(4)]
            if None in a:
                break
            if cmd == "q":
                a = [a[0] + x, a[1] + y, a[2] + x, a[3] + y]
            x0, y0 = x, y
            for s in range(1, curve_steps + 1):
                t2 = s / curve_steps
                mt = 1 - t2
                cur.append((mt ** 2 * x0 + 2 * mt * t2 * a[0] + t2 ** 2 * a[2],
                            mt ** 2 * y0 + 2 * mt * t2 * a[1] + t2 ** 2 * a[3]))
            x, y = a[2], a[3]
        elif cmd in "Ss":
            a = [num() for _ in range(4)]
            if None in a:
                break
            if cmd == "s":
                a = [a[0] + x, a[1] + y, a[2] + x, a[3] + y]
            cur.append((a[0], a[1]))
            cur.append((a[2], a[3]))
            x, y = a[2], a[3]
        elif cmd in "Tt":
            a = [num() for _ in range(2)]
            if None in a:
                break
            if cmd == "t":
                a = [a[0] + x, a[1] + y]
            cur.append((a[0], a[1]))
            x, y = a[0], a[1]
        elif cmd in "Aa":
            a = [num() for _ in range(7)]
            if None in a:
                break
            nx, ny = a[5], a[6]
            if cmd == "a":
                nx, ny = x + nx, y + ny
            cur.append((nx, ny))
            x, y = nx, ny
        else:
            i += 1
    flush()
    return out


# ------------------------------------------------------------------- transforms
def mat_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
            a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def parse_transform(s):
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", s or ""):
        v = [float(x) for x in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", args)]
        if name == "translate" and v:
            t = (1.0, 0.0, 0.0, 1.0, v[0], v[1] if len(v) > 1 else 0.0)
        elif name == "scale" and v:
            sx = v[0]
            sy = v[1] if len(v) > 1 else v[0]
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif name == "matrix" and len(v) >= 6:
            t = tuple(v[:6])
        elif name == "rotate" and v:
            ang = math.radians(v[0])
            cx, cy = (v[1], v[2]) if len(v) >= 3 else (0.0, 0.0)
            rot = (math.cos(ang), math.sin(ang), -math.sin(ang), math.cos(ang), 0.0, 0.0)
            t = mat_mul(mat_mul((1.0, 0.0, 0.0, 1.0, cx, cy), rot),
                        (1.0, 0.0, 0.0, 1.0, -cx, -cy))
        else:
            continue
        m = mat_mul(m, t)
    return m


def apply_mat(m, p):
    a, b, c, d, e, f = m
    return (a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f)


def collect_paths(el, mat):
    m = mat_mul(mat, parse_transform(el.get("transform")))
    for child in el:
        if not isinstance(child.tag, str):
            continue
        tag = etree.QName(child).localname
        if tag == "path":
            yield child, m
        elif tag in ("g", "svg", "a"):
            yield from collect_paths(child, m)


# ------------------------------------------------------------------------ misc
def fmt(v):
    t = f"{v:.1f}"
    return t[:-2] if t.endswith(".0") else t


def emit(polys):
    return " ".join(
        " ".join([f"M {fmt(pl[0][0])} {fmt(pl[0][1])}"] +
                 [f"L {fmt(p[0])} {fmt(p[1])}" for p in pl[1:]])
        for pl in polys if len(pl) > 1)


def read_font(path):
    root = etree.parse(path).getroot()
    font = root.find(".//s:font", NS)
    out = {}
    for el in font:
        if etree.QName(el).localname != "glyph":
            continue
        u = el.get("unicode")
        d = el.get("d") or ""
        if not u or len(u) != 1 or not d:
            continue
        out[u] = path_polylines(d)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sheet")
    ap.add_argument("--old", default="", help="fallback font for missing glyphs")
    ap.add_argument("--out", default="Zahar.svg")
    ap.add_argument("--cell", default="22x19", help="cell size in mm, WxH")
    ap.add_argument("--origin", default="17,26", help="first cell origin in mm")
    ap.add_argument("--base", type=float, default=13.5,
                    help="baseline offset inside the cell, mm")
    ap.add_argument("--k", type=float, default=0.012,
                    help="mm per font unit used when the sheet was drawn")
    args = ap.parse_args()

    cw, chh = (float(v) for v in args.cell.lower().split("x"))
    x0, y0 = (float(v) for v in args.origin.split(","))
    K = args.k

    root = etree.parse(args.sheet).getroot()

    # cell -> character, from the labels layer
    cell_char = {}
    for lay in root:
        if not isinstance(lay.tag, str) or lay.get("id") != "layer-labels":
            continue
        for t in lay.iter():
            if not isinstance(t.tag, str) or etree.QName(t).localname != "text":
                continue
            m = re.search(r"U\+([0-9A-Fa-f]{4})", "".join(t.itertext()))
            if not m:
                continue
            col = round((float(t.get("x")) - (x0 + cw / 2)) / cw)
            row = round((float(t.get("y")) - (y0 + chh - 1.2)) / chh)
            cell_char[(row, col)] = chr(int(m.group(1), 16))

    glyphs, taken = {}, set()
    for g in root.iter():
        if not isinstance(g.tag, str) or not (g.get("id") or "").startswith("glyph-"):
            continue
        ch = chr(int(g.get("id").split("-")[1], 16))
        base = float(g.get("data-baseline") or 0)
        polys = []
        for p, m in collect_paths(g, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)):
            taken.add(p.get("id"))
            for pl in path_polylines(p.get("d")):
                polys.append([((q[0] / K), (base - q[1]) / K) for q in (apply_mat(m, r) for r in pl)])
        if polys:
            glyphs[ch] = polys

    # paths that lost their group -> recover by cell
    recovered = {}
    for p in root.iter():
        if not isinstance(p.tag, str) or etree.QName(p).localname != "path":
            continue
        if p.get("id") in taken:
            continue
        polys = path_polylines(p.get("d"))
        if not polys:
            continue
        xs = [q[0] for pl in polys for q in pl]
        ys = [q[1] for pl in polys for q in pl]
        row = int(((min(ys) + max(ys)) / 2 - y0) // chh)
        col = int(((min(xs) + max(xs)) / 2 - x0) // cw)
        ch = cell_char.get((row, col))
        if not ch or ch == " ":
            continue
        base = y0 + row * chh + args.base
        recovered.setdefault(ch, []).extend(
            [[((q[0] / K), (base - q[1]) / K) for q in pl] for pl in polys])
    for ch, polys in recovered.items():
        glyphs.setdefault(ch, polys)
    print("recovered from ungrouped paths:", "".join(sorted(recovered)))

    if args.old and os.path.exists(args.old):
        old = read_font(args.old)
        missing = [ch for ch in old if ch not in glyphs]
        for ch in missing:
            glyphs[ch] = old[ch]
        print("from the fallback font:", "".join(sorted(missing)))

    caps = sorted(max(p[1] for pl in v for p in pl) for c, v in glyphs.items() if c in UPPER and v)
    cap = caps[len(caps) // 2] if caps else TARGET_CAP
    s = TARGET_CAP / cap
    print(f"cap {cap:.0f} -> scale {s:.4f}")

    data = {}
    for ch, polys in glyphs.items():
        xs = [p[0] for pl in polys for p in pl]
        x = min(xs)
        data[ch] = ([[((p[0] - x) * s + LB, p[1] * s) for p in pl] for pl in polys],
                    (max(xs) - x) * s)
    lo = sorted(w for c, (p, w) in data.items() if c in LOWER) or [400.0]
    up = sorted(w for c, (p, w) in data.items() if c in UPPER) or [600.0]
    lo_med, up_med = lo[len(lo) // 2], up[len(up) // 2]

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="100%" height="100%">',
           "<defs>", '<font id="Hand" horiz-adv-x="500">',
           f'<font-face font-family="Hand" units-per-em="1000" ascent="800" descent="-200" '
           f'cap-height="{fmt(TARGET_CAP)}" x-height="468"/>',
           '<missing-glyph horiz-adv-x="500" d="M 40 0 L 460 0 L 460 660 L 40 660 L 40 0"/>']
    for ch in sorted(data, key=ord):
        polys, w = data[ch]
        med = lo_med if ch in LOWER else (up_med if ch in UPPER else None)
        if med and w > 1.55 * med:
            w = 1.55 * med
        adv = max(w, 60.0) + 2 * LB if ch in PUNCT_OFFSET else w + 2 * LB
        uni = ch.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
        out.append(f'<glyph unicode="{uni}" glyph-name="uni{ord(ch):04X}" '
                   f'd="{emit(polys)}" horiz-adv-x="{fmt(adv)}"/>')
    out.append('<glyph unicode=" " glyph-name="space" horiz-adv-x="380"/>')
    out += ["</font>", "</defs>", "</svg>"]
    open(args.out, "w", encoding="utf-8").write("\n".join(out))
    print("written", args.out, "glyphs", len(data) + 1)


if __name__ == "__main__":
    main()
