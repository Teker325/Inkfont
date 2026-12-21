"""Skeleton -> continuous pen strokes.

The plain "follow unvisited neighbours" tracer breaks a self-crossing letter
(such as a cursive ``А`` or ``з``) into a dozen loose pieces.  Here the skeleton
is first pruned of hair spurs, cut into segments between junction pixels, and
then the segment ends are re-paired greedily: junction ends are joined by the
*straightest continuation* rule (what a pen actually does), and free ends that
were broken by scan noise are joined across the small gap.
"""

import math
from collections import deque

import numpy as np

NB8 = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]


def _unit(v):
    n = math.hypot(v[0], v[1])
    return (v[0] / n, v[1] / n) if n else (0.0, 0.0)


def _end_dir(path, at_start, k=6):
    """Unit vector pointing from the endpoint into the stroke."""
    if len(path) < 2:
        return (0.0, 0.0)
    if at_start:
        a, b = path[0], path[min(k, len(path) - 1)]
    else:
        a, b = path[-1], path[max(0, len(path) - 1 - k)]
    return _unit((b[0] - a[0], b[1] - a[1]))


def dilate(m, n=1):
    out = m
    for _ in range(n):
        p = np.pad(out, 1)
        out = (out | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:])
    return out


def prune_spurs(skel, rounds=3, max_len=7):
    """Delete short dead-end branches left by thinning noise."""
    pts = {(int(y), int(x)) for y, x in zip(*np.nonzero(skel))}
    for _ in range(rounds):
        adj = {p: [(p[0] + dy, p[1] + dx) for dy, dx in NB8
                   if (p[0] + dy, p[1] + dx) in pts] for p in pts}
        deg = {p: len(adj[p]) for p in pts}
        remove = set()
        for p in list(pts):
            if deg.get(p) != 1:
                continue
            path = [p]
            cur, prev = p, None
            while True:
                nxt = [n for n in adj[cur] if n != prev]
                if len(nxt) != 1:
                    break
                n = nxt[0]
                path.append(n)
                if deg.get(n, 0) != 2:
                    break
                prev, cur = cur, n
                if len(path) > max_len + 2:
                    break
            if len(path) <= max_len and deg.get(path[-1], 0) > 2:
                remove.update(path[:-1])
        if not remove:
            break
        pts -= remove
    out = np.zeros_like(skel, dtype=bool)
    for y, x in pts:
        out[y, x] = True
    return out


RING = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]


def crossing_numbers(pts):
    """Rutovitz crossing number: 1 = endpoint, 2 = line pixel, >=3 = junction.

    Counting 8-neighbours is not enough: a diagonal staircase leaves every
    corner with three neighbours although the line is perfectly simple.
    """
    out = {}
    for p in pts:
        ring = [1 if (p[0] + dy, p[1] + dx) in pts else 0 for dy, dx in RING]
        cn = 0
        for i in range(8):
            cn += abs(ring[(i + 1) % 8] - ring[i])
        out[p] = cn // 2
    return out


def segments_from_skeleton(skel):
    """Split a 1 px skeleton into polylines meeting only at real junctions."""
    ys, xs = np.nonzero(skel)
    pts = {(int(y), int(x)) for y, x in zip(ys, xs)}
    adj = {p: [(p[0] + dy, p[1] + dx) for dy, dx in NB8
               if (p[0] + dy, p[1] + dx) in pts] for p in pts}
    cn = crossing_numbers(pts)
    deg = cn
    visited = set()
    segments = []

    def walk(start, first):
        path = [start, first]
        visited.add((start, first))
        visited.add((first, start))
        prev, cur = start, first
        while cn.get(cur, 0) == 2:
            nxt = [n for n in adj[cur] if n != prev]
            if not nxt:
                break
            n = nxt[0]
            if (cur, n) in visited:
                break
            visited.add((cur, n))
            visited.add((n, cur))
            path.append(n)
            prev, cur = cur, n
        return path

    for node in [p for p in pts if cn[p] != 2]:
        for nb in adj[node]:
            if (node, nb) not in visited:
                segments.append(walk(node, nb))
    for p in sorted(pts):
        if cn[p] == 2:
            for nb in adj[p]:
                if (p, nb) not in visited:
                    seg = walk(p, nb)
                    if len(seg) > 2:
                        segments.append(seg)
    return segments, pts, adj, deg


def join_segments(segments, deg, junction_px=3.0, gap_px=5.0, max_dot=0.35):
    """Greedily join segment ends; junction ends by straightness, free ones by gap."""
    segs = [list(s) for s in segments if len(s) >= 2]
    ends = []          # [seg_index, at_start, pos, dir_into, is_junction_end]
    for i, seg in enumerate(segs):
        for at_start in (True, False):
            p = seg[0] if at_start else seg[-1]
            ends.append([i, at_start, p, _end_dir(seg, at_start),
                         deg.get(p, 0) > 2])

    partner = {}
    free = list(range(len(ends)))
    while free:
        best = None
        for ii, a in enumerate(free):
            for b in free[ii + 1:]:
                ea, eb = ends[a], ends[b]
                if ea[0] == eb[0]:
                    continue
                d = math.hypot(ea[2][0] - eb[2][0], ea[2][1] - eb[2][1])
                both_junction = ea[4] and eb[4]
                limit = junction_px if both_junction else gap_px
                if d > limit:
                    continue
                dot = ea[3][0] * eb[3][0] + ea[3][1] * eb[3][1]
                if dot > max_dot:
                    continue
                cost = d / max(limit, 1e-6) + 0.5 * (1.0 + dot)
                if best is None or cost < best[0]:
                    best = (cost, a, b)
        if best is None:
            break
        _, a, b = best
        ea, eb = ends[a], ends[b]
        partner[(ea[0], ea[1])] = (eb[0], eb[1])
        partner[(eb[0], eb[1])] = (ea[0], ea[1])
        free = [x for x in free if x != a and x != b]

    used_seg = set()
    chains = []
    for i in range(len(segs)):
        if i in used_seg:
            continue
        used_seg.add(i)
        chain = deque([(i, True)])
        while True:
            idx, fwd = chain[-1]
            nxt = partner.get((idx, not fwd))
            if nxt is None or nxt[0] in used_seg:
                break
            j, j_at_start = nxt
            used_seg.add(j)
            chain.append((j, j_at_start))
        while True:
            idx, fwd = chain[0]
            nxt = partner.get((idx, fwd))
            if nxt is None or nxt[0] in used_seg:
                break
            j, j_at_start = nxt
            used_seg.add(j)
            chain.appendleft((j, j_at_start))
        chains.append(list(chain))

    polylines = []
    for chain in chains:
        pts_out = []
        for idx, fwd in chain:
            seg = segs[idx] if fwd else list(reversed(segs[idx]))
            if pts_out and seg:
                pts_out.extend(seg[1:])
            else:
                pts_out.extend(seg)
        polylines.append(pts_out)
    return polylines


def chaikin(points, iterations=1):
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
        return [tuple(map(float, p)) for p in pts]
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
        seg = pts[i + 1:j]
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
    return [tuple(map(float, p)) for p in pts[keep]]


def strokes_from_mask(mask, px_per_mm, eps_mm=0.06, min_len_mm=0.4, smooth=1,
                      dilate_px=1):
    """Skeleton -> continuous polylines in millimetres (origin = mask corner)."""
    from centerline import thin

    skel = thin(dilate(mask, dilate_px) if dilate_px else mask)
    skel = prune_spurs(skel, rounds=3, max_len=7)
    segs, pts, adj, deg = segments_from_skeleton(skel)
    chains = join_segments(segs, deg)
    out = []
    for ch in chains:
        if len(ch) < 2:
            continue
        arr = chaikin(ch, iterations=smooth)
        # skeleton paths are (y, x) pixel tuples -> (x, y) millimetres
        pl = [(p[1] / px_per_mm, p[0] / px_per_mm) for p in arr]
        pl = rdp(pl, eps_mm)
        length = sum(math.dist(pl[i], pl[i + 1]) for i in range(len(pl) - 1))
        if length < min_len_mm:
            continue
        out.append(pl)
    return out
