"""Pen paths for a page: order strokes inside a letter and chain them up.

``doc2pen.page_paths`` emits, for every letter, its strokes in extraction order
and then drops the connecting link in as a *separate* path.  The plotter
therefore lifts the pen roughly six times per letter and writes the sheet like a
sewing machine.

Here the same geometry is emitted in drawing order:

1. the link into the letter comes first (it is the pen's entrance),
2. the letter's own strokes are picked greedily - the nearest free end first,
   either direction - so they are traversed with the least travelling,
3. neighbouring paths whose ends are closer than ``bridge_mm`` are merged into
   one continuous stroke, adding a straight bridge no longer than that.

Nothing about the shapes changes: the same segments are drawn, only the pen
stops travelling between them.
"""

import math


def dist(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def order_strokes(strokes, start_pt):
    """Greedy nearest-end ordering of one glyph's strokes (may reverse them)."""
    remaining = [s for s in strokes if len(s) > 1]
    ordered = []
    cur = start_pt
    while remaining:
        best = None
        for i, p in enumerate(remaining):
            d0 = dist(cur, p[0])
            d1 = dist(cur, p[-1])
            cand = (min(d0, d1), i, d0 <= d1)
            if best is None or cand[0] < best[0]:
                best = cand
        d, i, forward = best
        p = remaining.pop(i)
        pl = list(p) if forward else list(reversed(p))
        ordered.append(pl)
        cur = pl[-1]
    return ordered


def joinable(prev, ch, connect_capitals=False):
    """Letters are linked with a pen stroke only where a hand would link them.

    A capital is written with its joining stroke and flows into the next
    lowercase letter (``Радиационная``), but two capitals standing side by side
    (``МЧС``, ``РРЗ``, ``ПРУ``) are never dragged together, so that link is
    suppressed unless ``connect_capitals`` is set.
    """
    if not (prev and ch and prev.isalpha() and ch.isalpha()):
        return False
    if not connect_capitals and prev.isupper() and ch.isupper():
        return False
    return True


def page_paths_ordered(font, page, s, xh_mm, join=True, conn_steps=6,
                       connect_capitals=False):
    """Like doc2pen.page_paths, but in pen order and without duplicate travel."""
    occ = {}
    paths = []
    for line in page:
        for run in line["runs"]:
            ch, x, y, size = run["ch"], run["x"], run["y"], run["size"]
            gs = s * size
            vidx = None
            if font.variants and ch in font.variants:
                n = occ.get(ch, 0)
                occ[ch] = n + 1
                vidx = (n + (ord(ch) % 5)) % len(font.variants[ch])

            link = None
            prev = run["prev"]
            if join and joinable(prev, ch, connect_capitals):
                a = font.anchor_mm(prev, x - font.advance(prev, gs), y, gs, left=False)
                b = font.anchor_mm(ch, x, y, gs, left=True)
                c = _connector(a, b, xh_mm, conn_steps)
                if c:
                    link = c

            gp = font.place(ch, x, y, gs, vidx)
            if run["bold"]:
                gp = [[(px + 0.16, py) for px, py in p] for p in gp]

            if link:
                paths.append(link)
                start = link[-1]
            else:
                start = (x, y)
            paths.extend(order_strokes(gp, start))
    return paths


def _connector(a, b, xh_mm, steps):
    """Cubic link between two letters, same shape as doc2pen.connector."""
    if a is None or b is None:
        return []
    ax, ay = a
    bx, by = b
    dx = bx - ax
    if dx > max(4.0, 1.5 * xh_mm) or dx < -1.5 * xh_mm:
        return []
    if abs(dx) < 1e-9:
        return []
    base = min(0.65 * xh_mm, max(0.28 * xh_mm, 0.22 * abs(dx)))
    seed = int(round(ax * 17)) * 7 + int(round(ay * 31)) * 3 + int(round(bx * 13))
    side = 1 if (seed & 1) else -1
    k = 0.80 + 0.40 * ((seed >> 3) % 5) / 4.0
    lift = base * k * side
    p1 = (ax + dx * 0.40, ay - lift)
    p2 = (bx - dx * 0.32, by - lift * 0.72)
    pts = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        pts.append((mt ** 3 * ax + 3 * mt ** 2 * t * p1[0] + 3 * mt * t ** 2 * p2[0] + t ** 3 * bx,
                    mt ** 3 * ay + 3 * mt ** 2 * t * p1[1] + 3 * mt * t ** 2 * p2[1] + t ** 3 * by))
    return pts


def chain(paths, bridge_mm=0.45):
    """Merge consecutive paths whose end and start are closer than bridge_mm."""
    out = []
    cur = None
    for p in paths:
        if len(p) < 2:
            continue
        if cur is None:
            cur = list(p)
            continue
        gap = dist(cur[-1], p[0])
        if gap <= bridge_mm:
            if gap < 1e-6:
                cur.extend(p[1:])
            else:
                cur.extend(p)
        else:
            out.append(cur)
            cur = list(p)
    if cur:
        out.append(cur)
    return out


def stats(paths):
    strokes = len(paths)
    points = sum(len(p) for p in paths)
    ink = sum(sum(dist(p[i], p[i + 1]) for i in range(len(p) - 1)) for p in paths)
    return strokes, points, ink
