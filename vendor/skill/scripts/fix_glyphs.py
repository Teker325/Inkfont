"""Two cosmetic repairs on a one-line font: dots on the line, strokes merged.

Both problems come from the extraction, not from the handwriting:

* **dots hang under the baseline.**  The author wrote the dot of ``?`` / ``!``
  and the lower dot of ``:`` slightly below the dashed line, and punctuation is
  never shifted vertically (``build_scan_font`` leaves it where it was written),
  so the dot ends up ~1,5 mm below the line and looks torn off.  Here the dot is
  put back on the line: for ``?`` and ``!`` only the dot circle moves, for
  ``.`` ``:`` ``…`` the whole glyph moves (its body is only dots).
* **one stroke is split into fragments.**  The skeleton of a light pencil stroke
  breaks into 2-6 px pieces; the visible picture is fine but the plotter lifts
  the pen at every piece.  ``--bridge`` merges stroke ends that are closer than
  that many font units (default 22 units = 0.32 mm, less than the 0.45 mm pen),
  reversing a stroke when its tail is nearer.

Dot-only glyphs: ``. : …``.  Dot inside a glyph: ``? !``.  ``;`` and ``,`` keep
their tails below the line - that is a comma, not a stray dot.

    python fix_glyphs.py out/Hand.svg --out out/Hand.svg
    python fix_glyphs.py out/Hand.svg --out out/Hand.svg --bridge 0   # only dots
"""

import argparse
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from render_font import parse  # noqa: E402

DOT_ONLY = {".", ":", "\u2026"}          # whole glyph is dots
DOT_INSIDE = {"?", "!"}                  # the dot is a separate small circle
MIN_LIFT = 5.0                           # units; smaller offsets are noise
SPEC_LEN = 60.0                          # shorter than this (0.9 mm) and isolated = speck
SPEC_GAP = 12.0                          # ... and farther than this from the rest


def stroke_len(pl):
    return sum(math.dist(pl[i], pl[i + 1]) for i in range(len(pl) - 1))


def pair_dist(a, b):
    return min(math.dist(pa, pb) for pa in a for pb in b)


def drop_specks(polys, max_len=SPEC_LEN):
    """Remove tiny fragments left by a faint pencil stroke.

    A fragment shorter than ``max_len`` (0,9 mm) is debris: it costs the plotter
    two pen lifts and is narrower than the pen itself.  Closed round dots are
    never dropped - that is the dot of ``ё``, ``й``, ``?``, ``!`` and the marks
    of ``:`` - so those glyphs keep their meaning.
    """
    if len(polys) < 2:
        return polys
    keep = [pl for pl in polys if stroke_len(pl) >= max_len or is_round_dot(pl)]
    return keep or polys


def is_round_dot(poly, max_size=115.0, close_gap=10.0):
    if len(poly) < 5:
        return False
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    if not (10 < w < max_size and 10 < h < max_size):
        return False
    if abs(w - h) > 0.45 * max(w, h):
        return False
    return math.dist(poly[0], poly[-1]) <= close_gap


def ymin(polys):
    return min(p[1] for pl in polys for p in pl)


def shift(polys, dy):
    return [[(p[0], p[1] + dy) for p in pl] for pl in polys]


def lift_dots(ch, polys):
    """Put a stray dot back on the baseline.  Returns the shift applied."""
    if ch in DOT_ONLY:
        low = ymin(polys)
        if low < -MIN_LIFT:
            return -low, shift(polys, -low)
        return 0.0, polys
    if ch in DOT_INSIDE:
        out = []
        moved = 0.0
        for pl in polys:
            if is_round_dot(pl):
                low = min(p[1] for p in pl)
                if low < -MIN_LIFT:
                    moved = -low
                    out.append([(p[0], p[1] + moved) for p in pl])
                    continue
            out.append(pl)
        return moved, out
    return 0.0, polys


def merge_strokes(polys, bridge):
    """Greedy nearest-end chaining with a maximum bridge length."""
    if len(polys) < 2 or bridge <= 0:
        return polys
    remaining = [list(pl) for pl in polys if len(pl) > 1]
    if not remaining:
        return polys
    out = []
    cur = remaining.pop(0)
    while remaining:
        best = None
        for i, pl in enumerate(remaining):
            d0 = math.dist(cur[-1], pl[0])
            d1 = math.dist(cur[-1], pl[-1])
            cand = (min(d0, d1), i, d0 <= d1)
            if best is None or cand[0] < best[0]:
                best = cand
        d, i, forward = best
        pl = remaining.pop(i)
        if d > bridge:
            out.append(cur)
            cur = pl
            continue
        cur = cur + (pl if forward else list(reversed(pl)))
    out.append(cur)
    return out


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
    ap.add_argument("--bridge", type=float, default=22.0,
                    help="merge stroke ends closer than this, font units "
                         "(69 units = 1 mm; 0 = no merging)")
    args = ap.parse_args()

    out = args.out or args.font
    glyphs, cap, xh = parse(args.font)
    text = open(args.font, encoding="utf-8").read()

    strokes_before = sum(len(p) for p, a in glyphs.values())
    strokes_after = 0
    lifted = []
    merged = []
    patches = {}
    for ch, (polys, adv) in glyphs.items():
        before_n = len(polys)
        dy, polys = lift_dots(ch, polys)
        if dy:
            lifted.append(f"{ch} +{dy:.0f}")
        if ch not in DOT_ONLY:
            polys = drop_specks(polys)
        polys = merge_strokes(polys, args.bridge)
        if len(polys) < before_n:
            merged.append(f"{ch} {before_n}->{len(polys)}")
        strokes_after += len(polys)
        uni = (ch.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
               .replace('"', "&quot;"))
        key = f'<glyph unicode="{uni}"'
        i = text.find(key)
        if i < 0:
            continue
        j = text.find('d="', i)
        k = text.find('"', j + 3)
        patches[(j + 3, k)] = emit(polys)

    parts, pos = [], 0
    for (s, e), d in sorted(patches.items()):
        parts.append(text[pos:s])
        parts.append(d)
        pos = e
    parts.append(text[pos:])
    open(out, "w", encoding="utf-8").write("".join(parts))

    print(f"strokes {strokes_before} -> {strokes_after} "
          f"(-{100 * (1 - strokes_after / max(strokes_before, 1)):.0f}%)")
    print("dots put back on the line:", ", ".join(lifted) or "-")
    print("glyphs with merged strokes:", len(merged),
          f"({', '.join(merged[:12])}{' ...' if len(merged) > 12 else ''})")
    print("written", out)


if __name__ == "__main__":
    main()
