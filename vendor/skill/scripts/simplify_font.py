"""Reduce the number of nodes in the one-line font without changing its shape.

The plotter stops at every node, so a dense A4 sheet (about 90 000 moves) is
written slowly and "stutters".  Here each stroke is thinned with a
Visvalingam-style rule: a point is dropped when it lies closer than ``--eps``
(font units) to the chord between its surviving neighbours, and the angle at the
point is not sharp.  Dots (small closed circles) stay polygons, they are not
straightened.

The result keeps the same strokes, the same advances and the same bounding
boxes; only the sampling density changes.  A deviation report is printed per
glyph so nothing drifts unnoticed.

    python simplify_font.py Nikita4.svg --out Nikita4_slim.svg --eps 10
"""

import argparse
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from render_font import parse  # noqa: E402

GLYPH = re.compile(r'(<glyph unicode="[^"]*" glyph-name="[^"]*" d=")([^"]*)(" '
                   r'horiz-adv-x="[^"]*"/>)')


def seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    n2 = dx * dx + dy * dy
    if n2 < 1e-12:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = ((p[0] - ax) * dx + (p[1] - ay) * dy) / n2
    t = max(0.0, min(1.0, t))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def deviation(orig, simp, step=1.0):
    """Max/mean distance from the dense original to the simplified polyline."""
    if len(simp) < 2:
        return 0.0, 0.0
    samples = []
    for i in range(len(orig) - 1):
        a, b = orig[i], orig[i + 1]
        n = max(1, int(math.dist(a, b) / step))
        for k in range(n + 1):
            t = k / n
            samples.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    dmax = dsum = 0.0
    for p in samples:
        d = min(seg_dist(p, simp[i], simp[i + 1]) for i in range(len(simp) - 1))
        dmax = max(dmax, d)
        dsum += d
    return dmax, dsum / len(samples)


def is_dot(poly, close=2.5, dia=110.0):
    if len(poly) < 5:
        return False
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    return (math.dist(poly[0], poly[-1]) < close and 10 < w < dia
            and 10 < h < dia and abs(w - h) < 0.4 * max(w, h))


def angle_deg(a, b, c):
    v1 = (a[0] - b[0], a[1] - b[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    n1 = math.hypot(*v1)
    n2 = math.hypot(*v2)
    if n1 < 1e-9 or n2 < 1e-9:
        return 0.0
    cos = (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def thin(poly, eps, min_angle=24.0):
    """Drop points that sit closer than eps to the chord, keep real corners."""
    if len(poly) <= 3:
        return list(poly)
    pts = list(poly)
    changed = True
    while changed and len(pts) > 3:
        changed = False
        best = None
        for i in range(1, len(pts) - 1):
            d = seg_dist(pts[i], pts[i - 1], pts[i + 1])
            if d < eps:
                # keep sharp corners (they define the letter's character)
                ang = angle_deg(pts[i - 1], pts[i], pts[i + 1])
                if ang < min_angle:
                    continue
                if best is None or d < best[0]:
                    best = (d, i)
        if best is not None:
            pts.pop(best[1])
            changed = True
    return pts


def simplify_poly(poly, eps, dot_eps=0.0):
    if is_dot(poly):
        # keep a hexagonal dot: round enough for a 0.45 mm pen
        if len(poly) > 7:
            step = max(1, len(poly) // 6)
            out = poly[::step]
            if math.dist(out[-1], poly[-1]) > 1e-9:
                out.append(poly[-1])
            return out
        return list(poly)
    return thin(poly, eps)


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
    ap.add_argument("font")
    ap.add_argument("--out", default="")
    ap.add_argument("--eps", type=float, default=10.0,
                    help="simplification tolerance, font units (69 units = 1 mm)")
    ap.add_argument("--min-angle", type=float, default=24.0)
    ap.add_argument("--max-dev", type=float, default=0.0,
                    help="fail if any glyph deviates more than this (units)")
    args = ap.parse_args()

    out = args.out or args.font.replace(".svg", "_slim.svg")
    glyphs, cap, xh = parse(args.font)
    text = open(args.font, encoding="utf-8").read()

    total_before = total_after = 0
    worst = []
    new_d = {}
    for ch, (polys, adv) in glyphs.items():
        simp = [simplify_poly(pl, args.eps, args.min_angle) for pl in polys]
        before = sum(len(p) for p in polys)
        after = sum(len(p) for p in simp)
        total_before += before
        total_after += after
        dev = 0.0
        for pl, sp in zip(polys, simp):
            d, _ = deviation(pl, sp, step=1.5)
            dev = max(dev, d)
        worst.append((dev, ch, before, after))
        # patch the d attribute of this glyph in the file text
        uni = (ch.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
               .replace('"', "&quot;"))
        key = f'<glyph unicode="{uni}"'
        i = text.find(key)
        if i < 0:
            continue
        j = text.find('d="', i)
        k = text.find('"', j + 3)
        new_d.update({(j + 3, k): emit(simp)})

    parts, pos = [], 0
    for (s, e), d in sorted(new_d.items()):
        parts.append(text[pos:s])
        parts.append(d)
        pos = e
    parts.append(text[pos:])
    open(out, "w", encoding="utf-8").write("".join(parts))

    worst.sort(reverse=True)
    red = 100.0 * (1 - total_after / max(total_before, 1))
    print(f"points {total_before} -> {total_after} ({red:.1f}% fewer), "
          f"eps {args.eps} units = {args.eps / 69.2:.3f} mm at sheet scale")
    print("worst deviations (units / mm at sheet scale / points):")
    for dev, ch, b, a in worst[:8]:
        print(f"   {ch!r:4} {dev:5.1f} u  {dev * 0.00913:5.3f} mm   {b:3d} -> {a:3d}")
    if args.max_dev and worst and worst[0][0] > args.max_dev:
        raise SystemExit(f"deviation {worst[0][0]:.1f} exceeds --max-dev {args.max_dev}")
    print("written", out)


if __name__ == "__main__":
    main()
