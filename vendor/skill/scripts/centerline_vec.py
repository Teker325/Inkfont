"""Vector centerline extraction for thin ribbon contours.

A hairline stroke in these glyphs is stored as one closed contour that runs
down one side of the pen path and back along the other.  Resampling the
contour uniformly and averaging opposite points recovers the pen path
directly (and much faster than raster thinning).
"""

import math

import numpy as np


def resample_closed(points, n):
    pts = np.asarray(points, dtype=float)
    if len(pts) < 3:
        return pts
    closed = np.vstack([pts, pts[:1]])
    seg = np.diff(closed, axis=0)
    seglen = np.hypot(seg[:, 0], seg[:, 1])
    total = seglen.sum()
    if total <= 0:
        return pts
    cum = np.concatenate([[0.0], np.cumsum(seglen)])
    targets = np.linspace(0.0, total, n, endpoint=False)
    idx = np.searchsorted(cum, targets, side="right") - 1
    idx = np.clip(idx, 0, len(seg) - 1)
    frac = (targets - cum[idx]) / np.where(seglen[idx] == 0, 1.0, seglen[idx])
    return closed[idx] + seg[idx] * frac[:, None]


def pair_centerline(contour, n=400, trim=0.06):
    """Return a centreline polyline for a there-and-back ribbon contour."""
    pts = resample_closed(contour, n)
    half = n // 2
    a = pts[:half]
    b = pts[half:][::-1]
    mid = (a + b) / 2.0
    k = int(len(mid) * trim)
    if len(mid) - 2 * k >= 4:
        mid = mid[k : len(mid) - k]
    return [tuple(map(float, p)) for p in mid]


def chaikin(points, iterations=2, closed=False):
    pts = np.asarray(points, dtype=float)
    for _ in range(iterations):
        if len(pts) < 3:
            break
        out = [pts[0]]
        for i in range(len(pts) - 1):
            p, q = pts[i], pts[i + 1]
            out.append(0.75 * p + 0.25 * q)
            out.append(0.25 * p + 0.75 * q)
        out.append(pts[-1])
        pts = np.array(out)
    return pts


def rdp(points, eps):
    pts = np.asarray(points, dtype=float)
    if len(pts) < 3:
        return [tuple(p) for p in pts]
    keep = np.zeros(len(pts), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        p0, p1 = pts[i], pts[j]
        d = p1 - p0
        n = math.hypot(d[0], d[1])
        seg = pts[i + 1 : j]
        if n == 0:
            dist = np.hypot(seg[:, 0] - p0[0], seg[:, 1] - p0[1])
        else:
            dist = np.abs(d[0] * (p0[1] - seg[:, 1]) - (p0[0] - seg[:, 0]) * d[1]) / n
        k = int(np.argmax(dist))
        if dist[k] > eps:
            m = i + 1 + k
            keep[m] = True
            stack.append((i, m))
            stack.append((m, j))
    return [tuple(p) for p in pts[keep]]


def contour_centerline(contour, n=400, trim=0.06, smooth=1, eps=0.6, min_len=8.0):
    mid = pair_centerline(contour, n=n, trim=trim)
    if len(mid) < 3:
        return None
    mid = chaikin(mid, iterations=smooth)
    refined = rdp(mid, eps)
    length = sum(
        math.hypot(refined[i + 1][0] - refined[i][0], refined[i + 1][1] - refined[i][1])
        for i in range(len(refined) - 1)
    )
    if length < min_len:
        return None
    return refined
