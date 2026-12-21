"""Polish the font: remove hand jitter, smooth and simplify every stroke.

Pipeline per polyline:
  1. arc-length resample (uniform step)
  2. moving-average smoothing (ends pinned)
  3. snap nearly-horizontal / nearly-vertical segments and stroke ends that
     almost touch the baseline / x-height lines
  4. RDP simplification

The result keeps the letter shapes but loses the shaky hand.
"""

import math
import os
import sys

from lxml import etree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from centerline import rdp  # noqa: E402

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(WS, "out", "Zahar.svg")
BACKUP = FONT + ".bak"

STEP = 6.0          # resampling step, font units (0.05 mm at layout scale)
SMOOTH_PASSES = 4
RDP_EPS = 3.0
ANGLE_TOL = 7.0     # degrees, snap to horizontal/vertical
SNAP_LINES = (0.0, 468.0, 662.0, -290.0)
SNAP_TOL = 14.0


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
            a, b = seg.replace(",", " ").split()[:2]
            pts.append([float(a), float(b)])
        if len(pts) > 1:
            lines.append(pts)
    return lines


def resample(pts, step=STEP):
    total = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    if total <= step * 2:
        return [pts[0][:], pts[-1][:]]
    out = [pts[0][:]]
    acc = 0.0
    target = step
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        seg = math.dist(a, b)
        while seg > 1e-9 and acc + seg >= target:
            t = (target - acc) / seg
            out.append([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t])
            target += step
        acc += seg
    if math.dist(out[-1], pts[-1]) > 1e-6:
        out.append(pts[-1][:])
    return out


def smooth(pts, passes=SMOOTH_PASSES):
    n = len(pts)
    if n < 4:
        return pts
    cur = [p[:] for p in pts]
    for _ in range(passes):
        nxt = [cur[0][:]]
        for i in range(1, n - 1):
            x = (cur[i - 1][0] + 2 * cur[i][0] + cur[i + 1][0]) / 4.0
            y = (cur[i - 1][1] + 2 * cur[i][1] + cur[i + 1][1]) / 4.0
            nxt.append([x, y])
        nxt.append(cur[-1][:])
        cur = nxt
    return cur


def snap(pts, ang_tol=ANGLE_TOL):
    """Snap near-axis segments and stroke ends that almost touch guide lines."""
    if len(pts) < 2:
        return pts
    out = [p[:] for p in pts]
    for i in range(len(out) - 1):
        ax, ay = out[i]
        bx, by = out[i + 1]
        dx, dy = bx - ax, by - ay
        if abs(dx) < 1e-9 and abs(dy) < 1e-9:
            continue
        ang = math.degrees(math.atan2(dy, dx))
        near_h = min(abs(ang), abs(abs(ang) - 180))
        near_v = abs(abs(ang) - 90)
        if near_h <= ang_tol:
            out[i + 1][1] = ay
        elif near_v <= ang_tol:
            out[i + 1][0] = ax
    # stroke ends close to a guide line
    for idx in (0, len(out) - 1):
        for line_y in SNAP_LINES:
            if abs(out[idx][1] - line_y) <= SNAP_TOL:
                out[idx][1] = line_y
                break
    return out


def main():
    if not os.path.exists(BACKUP):  # keep one untouched copy next to the font
        open(BACKUP, "wb").write(open(FONT, "rb").read())
    tree = etree.parse(FONT)
    root = tree.getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    font = root.find(".//s:font", ns)

    before_pts = after_pts = 0
    changed = 0
    for el in font:
        if etree.QName(el).localname != "glyph":
            continue
        lines = parse_d(el.get("d") or "")
        if not lines:
            continue
        new_lines = []
        for pl in lines:
            before_pts += len(pl)
            pts = resample(pl)
            pts = smooth(pts)
            pts = snap(pts)
            pts = rdp([(p[0], p[1]) for p in pts], RDP_EPS)
            new_lines.append([[p[0], p[1]] for p in pts])
            after_pts += len(pts)
        d = " ".join(
            " ".join([f"M {fmt(l[0][0])} {fmt(l[0][1])}"] +
                     [f"L {fmt(p[0])} {fmt(p[1])}" for p in l[1:]])
            for l in new_lines if len(l) > 1
        )
        if d:
            el.set("d", d)
            changed += 1
    tree.write(FONT, encoding="utf-8", xml_declaration=True)
    print(f"polished {changed} glyphs: points {before_pts} -> {after_pts}")


if __name__ == "__main__":
    main()
