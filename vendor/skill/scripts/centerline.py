"""Centerline extraction for thin-outline (ribbon) glyphs.

The source OTF outlines are narrow ribbons traced around a pen path, so the
filled glyph looks like a hollow wire.  To get a real single-stroke font we
rasterise the filled outline, thin it to a 1px skeleton (Zhang-Suen) and turn
the skeleton back into polylines.
"""

import math

import numpy as np
from PIL import Image, ImageDraw


def rasterize(contours, bbox, scale=6.0, pad=8):
    """Rasterise closed contours (even-odd) into a boolean array.

    Returns (mask, origin_x, origin_y) where origin is the raster's (0,0) in
    glyph units.
    """
    x0, y0, x1, y1 = bbox
    w = int(math.ceil((x1 - x0) * scale)) + 2 * pad
    h = int(math.ceil((y1 - y0) * scale)) + 2 * pad
    mask = np.zeros((h, w), dtype=bool)
    for poly in contours:
        pts = [((x - x0) * scale + pad, (y1 - y) * scale + pad) for x, y in poly]
        if len(pts) < 3:
            continue
        layer = Image.new("1", (w, h), 0)
        ImageDraw.Draw(layer).polygon(pts, fill=1, outline=1)
        mask ^= np.array(layer, dtype=bool)
    return mask, x0 - pad / scale, y1 + pad / scale


def thin(mask, max_iter=200):
    """Zhang-Suen thinning.  Returns boolean skeleton array."""
    img = mask.astype(np.uint8)
    changed = True
    it = 0
    while changed and it < max_iter:
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            p2 = p[0:-2, 1:-1]
            p3 = p[0:-2, 2:]
            p4 = p[1:-1, 2:]
            p5 = p[2:, 2:]
            p6 = p[2:, 1:-1]
            p7 = p[2:, 0:-2]
            p8 = p[1:-1, 0:-2]
            p9 = p[0:-2, 0:-2]
            b = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            a = (
                ((p2 == 0) & (p3 == 1)).astype(np.uint8)
                + ((p3 == 0) & (p4 == 1))
                + ((p4 == 0) & (p5 == 1))
                + ((p5 == 0) & (p6 == 1))
                + ((p6 == 0) & (p7 == 1))
                + ((p7 == 0) & (p8 == 1))
                + ((p8 == 0) & (p9 == 1))
                + ((p9 == 0) & (p2 == 1))
            )
            if step == 0:
                cond = (p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0)
            else:
                cond = (p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0)
            remove = (img == 1) & (b >= 2) & (b <= 6) & (a == 1) & cond
            if remove.any():
                img[remove] = 0
                changed = True
        it += 1
    return img.astype(bool)


NB8 = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]


def skeleton_to_polylines(skel):
    """Trace a 1px skeleton into pixel polylines.

    Greedy, direction-preserving walk: from every unvisited pixel that has at
    most two neighbours (i.e. an endpoint or an isolated run) follow the yet
    unvisited neighbour that best continues the current direction.
    """
    pts = {(int(y), int(x)) for y, x in zip(*np.nonzero(skel))}
    adj = {p: [(p[0] + dy, p[1] + dx) for dy, dx in NB8 if (p[0] + dy, p[1] + dx) in pts] for p in pts}
    visited = set()
    lines = []

    def angle_cost(prev, cur, nxt):
        if prev is None:
            return 0.0
        v0 = (cur[0] - prev[0], cur[1] - prev[1])
        v1 = (nxt[0] - cur[0], nxt[1] - cur[1])
        # prefer straight continuation; penalise reversing
        dot = v0[0] * v1[0] + v0[1] * v1[1]
        n0 = math.hypot(*v0) or 1.0
        n1 = math.hypot(*v1) or 1.0
        return -dot / (n0 * n1)

    starts = [p for p in pts if len(adj[p]) != 2]
    starts.sort(key=lambda p: len(adj[p]))
    candidates = starts + list(pts)
    for start in candidates:
        if start in visited:
            continue
        line = [start]
        visited.add(start)
        prev, cur = None, start
        while True:
            nxts = [n for n in adj[cur] if n not in visited]
            if not nxts:
                break
            nxt = min(nxts, key=lambda n: angle_cost(prev, cur, n))
            visited.add(nxt)
            line.append(nxt)
            prev, cur = cur, nxt
        if len(line) > 1:
            lines.append(line)
    return lines



def rdp(points, eps):
    """Ramer-Douglas-Peucker simplification."""
    if len(points) < 3:
        return points
    p0, p1 = np.array(points[0], float), np.array(points[-1], float)
    d = p1 - p0
    n = np.hypot(*d)
    if n == 0:
        dists = [math.hypot(p[0] - p0[0], p[1] - p0[1]) for p in points]
    else:
        dists = [
            abs(d[0] * (p0[1] - p[1]) - (p0[0] - p[0]) * d[1]) / n for p in points
        ]
    idx = int(np.argmax(dists))
    if dists[idx] > eps:
        left = rdp(points[: idx + 1], eps)
        right = rdp(points[idx:], eps)
        return left[:-1] + right
    return [points[0], points[-1]]


def polylines_from_mask(mask, origin, scale, eps=0.8, min_len=6.0):
    skel = thin(mask)
    raw = skeleton_to_polylines(skel)
    out = []
    ox, oy = origin
    for line in raw:
        # pixel -> glyph units (raster y grows downwards)
        pts = [((x + 0.5) / scale + ox, oy - (y + 0.5) / scale) for y, x in line]
        if len(pts) < 2:
            continue
        length = sum(
            math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
            for i in range(len(pts) - 1)
        )
        if length < min_len:
            continue
        out.append(rdp(pts, eps))
    return out
