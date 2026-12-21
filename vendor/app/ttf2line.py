"""Convert a monoline (hairline) TTF into a one-line SVG font for Hershey Text.

The source glyphs are thin ink ribbons traced around the pen path, so a direct
"average the two sides of the contour" trick fails wherever the stroke crosses
itself (H, B, Я ...).  Instead the glyph is rasterised with the nonzero fill
rule, thinned to a 1-pixel skeleton (Zhang-Suen) and the skeleton is traced back
into pen strokes.  Advances and the horizontal placement come from the source
hmtx, so the letter spacing stays exactly as the designer drew it.

    python ttf2pen.py "Czizh Body.ttf" --out out/Czizh.svg --family "Czizh Pen"
"""

import argparse
import json
import math
import os
import sys
import time
import unicodedata

import numpy as np
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont

CAP_UNITS = 662.0           # capital height in the SVG font, as in the skill
RASTER = 0.7                # raster pixels per font unit
NB8 = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]


# ------------------------------------------------------------------ outlines

class FlattenPen(BasePen):
    """Collect glyph outlines as closed polygons, curves flattened to chords."""

    def __init__(self, glyphSet, tol=0.35):
        super().__init__(glyphSet)
        self.tol = tol
        self.polys = []
        self.cur = []

    def _moveTo(self, p):
        if len(self.cur) > 2:
            self.polys.append(self.cur)
        self.cur = [p]

    def _lineTo(self, p):
        self.cur.append(p)

    def _curveToOne(self, c1, c2, p1):
        p0 = self.cur[-1] if self.cur else c1
        n = max(4, min(48, int((math.dist(p0, c1) + math.dist(c1, c2) + math.dist(c2, p1)) / 5)))
        for i in range(1, n + 1):
            t = i / n
            u = 1 - t
            self.cur.append((u**3 * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * p1[0],
                             u**3 * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * p1[1]))

    def _qCurveToOne(self, c1, p1):
        p0 = self.cur[-1] if self.cur else c1
        n = max(3, min(36, int((math.dist(p0, c1) + math.dist(c1, p1)) / 5)))
        for i in range(1, n + 1):
            t = i / n
            u = 1 - t
            self.cur.append((u * u * p0[0] + 2 * u * t * c1[0] + t * t * p1[0],
                             u * u * p0[1] + 2 * u * t * c1[1] + t * t * p1[1]))

    def _closePath(self):
        if len(self.cur) > 2:
            self.polys.append(self.cur)
        self.cur = []

    def _endPath(self):
        self._closePath()


def signed_area(pts):
    a = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        a += x0 * y1 - x1 * y0
    return a / 2.0


# ------------------------------------------------------------------ raster

def raster_nonzero(polys, scale=RASTER, pad=8):
    """Fill the outlines with the nonzero rule; returns (mask, origin, scale)."""
    xs = [p[0] for pl in polys for p in pl]
    ys = [p[1] for pl in polys for p in pl]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    W = int(math.ceil((x1 - x0) * scale)) + 2 * pad + 2
    H = int(math.ceil((y1 - y0) * scale)) + 2 * pad + 2
    rows = [[] for _ in range(H)]

    def px(x):
        return (x - x0) * scale + pad

    def py(y):
        return (y1 - y) * scale + pad

    for pl in polys:
        if abs(signed_area(pl)) < 1e-9 or len(pl) < 3:
            continue
        n = len(pl)
        for i in range(n):
            ax, ay = pl[i]
            bx, by = pl[(i + 1) % n]
            if ay == by:
                continue
            ylo, yhi = (ay, by) if ay < by else (by, ay)
            rlo = int(math.floor(py(yhi)))
            rhi = int(math.ceil(py(ylo)))
            for r in range(max(0, rlo), min(H - 1, rhi) + 1):
                yc = y1 - (r - pad + 0.5) / scale          # row centre, font units
                if not (ylo <= yc < yhi):
                    continue
                t = (yc - ay) / (by - ay)
                xc = ax + (bx - ax) * t
                rows[r].append((px(xc), 1 if by > ay else -1))
    ink = np.zeros((H, W), bool)
    for r in range(H):
        cr = sorted(rows[r])
        acc = 0
        for i, (xc, c) in enumerate(cr):
            acc += c
            if acc != 0 and i + 1 < len(cr):
                a = max(0, int(round(xc)))
                b = min(W, int(round(cr[i + 1][0])))
                if b > a:
                    ink[r, a:b] = True
    # origin of pixel (0, 0) in font units: pixel centres are at +0.5
    return ink, (x0 - pad / scale, y1 + pad / scale), scale


def thin(mask, max_iter=500):
    """Zhang-Suen thinning."""
    img = mask.astype(np.uint8)
    changed = True
    it = 0
    while changed and it < max_iter:
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            p2 = p[0:-2, 1:-1]; p3 = p[0:-2, 2:]; p4 = p[1:-1, 2:]; p5 = p[2:, 2:]
            p6 = p[2:, 1:-1]; p7 = p[2:, 0:-2]; p8 = p[1:-1, 0:-2]; p9 = p[0:-2, 0:-2]
            b = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            a = (((p2 == 0) & (p3 == 1)).astype(np.uint8) + ((p3 == 0) & (p4 == 1))
                 + ((p4 == 0) & (p5 == 1)) + ((p5 == 0) & (p6 == 1))
                 + ((p6 == 0) & (p7 == 1)) + ((p7 == 0) & (p8 == 1))
                 + ((p8 == 0) & (p9 == 1)) + ((p9 == 0) & (p2 == 1)))
            cond = ((p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0)) if step == 0 else \
                   ((p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0))
            remove = (img == 1) & (b >= 2) & (b <= 6) & (a == 1) & cond
            if remove.any():
                img[remove] = 0
                changed = True
        it += 1
    return img.astype(bool)


# ------------------------------------------------------------------ skeleton -> strokes

def label_components(mask):
    """8-connected component labels of a boolean mask (run based union-find)."""
    H, W = mask.shape
    parent = []

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    runs_per_row = []
    prev = []
    for r in range(H):
        row = mask[r]
        runs = []
        s = None
        for c in range(W):
            if row[c] and s is None:
                s = c
            elif not row[c] and s is not None:
                runs.append((s, c))
                s = None
        if s is not None:
            runs.append((s, W))
        for (a, b) in runs:
            lab = len(parent)
            parent.append(lab)
            for (pa, pb, plab) in prev:
                if pa <= b and a <= pb:              # diagonal contact counts
                    union(lab, plab)
        runs_per_row.append(runs)
        prev = [(a, b, lab) for (a, b), lab in zip(
            runs, range(len(parent) - len(runs), len(parent)))]
    if not parent:
        return np.zeros((H, W), np.int32), 0
    roots = {}
    flat = np.zeros(len(parent), np.int32)
    for lab in range(len(parent)):
        r = find(lab)
        if r not in roots:
            roots[r] = len(roots) + 1
        flat[lab] = roots[r]
    labels = np.zeros((H, W), np.int32)
    order = 0
    for r in range(H):
        for (a, b) in runs_per_row[r]:
            labels[r, a:b] = flat[order]
            order += 1
    return labels, len(roots)


def adjacency(pts):
    return {p: [q for q in ((p[0] + dy, p[1] + dx) for dy, dx in NB8) if q in pts] for p in pts}


def prune_spurs(skel, min_len):
    """Drop dangling skeleton branches shorter than min_len (pixel units)."""
    pts = {(int(y), int(x)) for y, x in zip(*np.nonzero(skel))}
    changed = True
    while changed:
        changed = False
        adj = adjacency(pts)
        ends = [p for p in pts if len(adj[p]) == 1]
        for e in ends:
            if e not in pts:
                continue
            path = [e]
            prev, cur = None, e
            while True:
                nxt = [q for q in adj.get(cur, []) if q != prev]
                if len(nxt) != 1:
                    break
                prev, cur = cur, nxt[0]
                if len(adj[cur]) != 2:
                    break
                path.append(cur)
            if len(path) < min_len and len(adj.get(cur, [])) > 2:
                for p in path:
                    pts.discard(p)
                changed = True
    return pts


def crossing_number(pts, p):
    """Rutovitz crossing number: 1 endpoint, 2 path, >=3 junction (8-connectivity)."""
    seq = [1 if (p[0] + dy, p[1] + dx) in pts else 0 for dy, dx in NB8]
    return sum(1 for i in range(8) if seq[i] == 0 and seq[(i + 1) % 8] == 1)


def trace_strokes(pts, min_len):
    """Walk the skeleton edge by edge, preferring straight continuation."""
    adj = adjacency(pts)
    if not adj:
        return []

    def ekey(a, b):
        return (a, b) if a < b else (b, a)

    used = set()
    strokes = []
    cn = {p: crossing_number(pts, p) for p in pts}

    def cost(prev, cur, nxt):
        v0 = (cur[0] - prev[0], cur[1] - prev[1])
        v1 = (nxt[0] - cur[0], nxt[1] - cur[1])
        d = v0[0] * v1[0] + v0[1] * v1[1]
        n0 = math.hypot(*v0) or 1.0
        n1 = math.hypot(*v1) or 1.0
        return -d / (n0 * n1)

    def walk(start, first):
        line = [start, first]
        used.add(ekey(start, first))
        prev, cur = start, first
        while cn[cur] == 2:
            cand = [q for q in adj[cur] if ekey(cur, q) not in used]
            if not cand:
                break
            nxt = min(cand, key=lambda q: cost(prev, cur, q))
            used.add(ekey(cur, nxt))
            line.append(nxt)
            prev, cur = cur, nxt
        return line

    nodes = sorted((p for p in pts if cn[p] != 2), key=lambda p: cn[p])
    for n in nodes:
        for nb in adj[n]:
            if ekey(n, nb) in used:
                continue
            line = walk(n, nb)
            if len(line) >= min_len:
                strokes.append(line)
    for p in sorted(pts):
        for nb in adj[p]:
            if ekey(p, nb) in used:
                continue
            line = walk(p, nb)
            if line[-1] in adj.get(line[0], ()):
                line = line + [line[0]]          # closed cycle
            if len(line) >= min_len:
                strokes.append(line)
    return strokes


# ------------------------------------------------------------------ geometry

def chaikin(pts, iterations=1, closed=False):
    if len(pts) < 3:
        return pts
    if closed:
        pts = pts + pts[:1]
    out = [pts[0]]
    for i in range(len(pts) - 1):
        p, q = pts[i], pts[i + 1]
        out.append((0.75 * p[0] + 0.25 * q[0], 0.75 * p[1] + 0.25 * q[1]))
        out.append((0.25 * p[0] + 0.75 * q[0], 0.25 * p[1] + 0.75 * q[1]))
    out.append(pts[-1])
    for _ in range(iterations - 1):
        out = chaikin(out, 1, closed=False)
    return out


def rdp(pts, eps):
    if len(pts) < 3:
        return pts
    p0, p1 = np.asarray(pts[0], float), np.asarray(pts[-1], float)
    d = p1 - p0
    n = float(np.hypot(*d))
    seg = np.asarray(pts[1:-1], float)
    if n == 0:
        dist = np.hypot(seg[:, 0] - p0[0], seg[:, 1] - p0[1])
    else:
        dist = np.abs(d[0] * (p0[1] - seg[:, 1]) - (p0[0] - seg[:, 0]) * d[1]) / n
    k = int(np.argmax(dist)) if len(dist) else 0
    if len(dist) and dist[k] > eps:
        m = k + 1
        return rdp(pts[:m + 1], eps)[:-1] + rdp(pts[m:], eps)
    return [pts[0], pts[-1]]


def polyline_length(pts):
    return sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
               for i in range(len(pts) - 1))


def extend_ends(line, ink, band, shared, junctions):
    """Push free stroke ends towards the ink tip: the skeleton stops at tapers."""
    if len(line) < 5 or line[0] == line[-1]:
        return line
    out = list(line)
    H, W = ink.shape
    for end in (0, -1):
        p = out[end]
        if shared.get(p, 0) > 1 or p in junctions:
            continue
        back = out[min(7, len(out) - 1)] if end == 0 else out[max(0, len(out) - 8)]
        dx, dy = p[1] - back[1], p[0] - back[0]
        n = math.hypot(dx, dy)
        if n < 1e-6:
            continue
        dx, dy = dx / n, dy / n
        best = 0.0
        s = 0.5
        while s <= 1.6 * band:
            x = int(round(p[1] + dx * s))
            y = int(round(p[0] + dy * s))
            if not (0 <= x < W and 0 <= y < H) or not ink[y, x]:
                break
            best = s
            s += 0.5
        ext = best - 0.5 * band
        if ext <= 0.6:
            continue
        q = (p[0] + dy * ext, p[1] + dx * ext)
        if end == 0:
            out.insert(0, q)
        else:
            out.append(q)
    return out


def stroke_tangent(line, end, k=5):
    """Unit-ish vector pointing from the endpoint into the stroke."""
    if len(line) < 2:
        return (1.0, 0.0)
    if end == 0:
        a = line[0]
        b = line[min(k, len(line) - 1)]
    else:
        a = line[-1]
        b = line[max(0, len(line) - 1 - k)]
    dx, dy = a[0] - b[0], a[1] - b[1]
    n = math.hypot(dx, dy) or 1.0
    return (dx / n, dy / n)


def merge_at_junctions(strokes, min_cos=-0.45):
    """Join stroke branches that pass straight through a skeleton junction."""
    strokes = [list(s) for s in strokes]
    while True:
        ends = []
        for i, s in enumerate(strokes):
            if len(s) < 2 or s[0] == s[-1]:
                continue                             # closed loop: leave alone
            ends.append((i, 0, s[0]))
            ends.append((i, 1, s[-1]))
        groups = {}
        for (i, e, p) in ends:
            groups.setdefault(p, []).append((i, e))
        best = None
        for p, lst in groups.items():
            if len(lst) < 2:
                continue
            for a in range(len(lst)):
                for b in range(a + 1, len(lst)):
                    (ia, ea), (ib, eb) = lst[a], lst[b]
                    ta = stroke_tangent(strokes[ia], ea)
                    tb = stroke_tangent(strokes[ib], eb)
                    c = ta[0] * tb[0] + ta[1] * tb[1]
                    if c > min_cos:
                        continue
                    if ia == ib and ea != eb:
                        c = -1.0                     # close a loop, always worth it
                    if best is None or c < best[0]:
                        best = (c, ia, ea, ib, eb)
        if best is None:
            return strokes
        _, ia, ea, ib, eb = best
        if ia == ib:
            s = strokes[ia]
            if ea == 0:
                s = s[::-1]
            strokes[ia] = s + [s[0]]
            continue
        A = strokes[ia] if ea == 1 else strokes[ia][::-1]     # ends at the junction
        B = strokes[ib] if eb == 0 else strokes[ib][::-1]     # starts at the junction
        merged = A + B[1:]
        for i in sorted((ia, ib), reverse=True):
            strokes.pop(i)
        strokes.append(merged)


def smooth_line(points, window=7):
    """Moving average along the pixel chain, endpoints kept."""
    n = len(points)
    if n < 5 or window < 3:
        return points
    k = window // 2
    out = list(points)
    for i in range(n):
        if i < k or i >= n - k:
            continue
        sx = sy = 0.0
        cnt = 0
        for j in range(i - k, i + k + 1):
            sx += points[j][0]
            sy += points[j][1]
            cnt += 1
        out[i] = (sx / cnt, sy / cnt)
    return out


# ------------------------------------------------------------------ glyph conversion

def glyph_strokes(polys, scale=RASTER, eps=1.1, verbose=False):
    ink, (ox, oy), sc = raster_nonzero(polys, scale)
    if not ink.any():
        return [], 0.0
    labels, nlab = label_components(ink)
    skel = thin(ink)
    if not skel.any():
        return [], 0.0
    band = max(1.5, ink.sum() / max(1, skel.sum()))      # raster units

    # compact isolated blobs (dots, accents) are not strokes - draw them round
    dots = {}
    for lab in range(1, nlab + 1):
        ys, xs = np.nonzero(labels == lab)
        if len(ys) < 4:
            continue
        h = int(ys.max() - ys.min() + 1)
        w = int(xs.max() - xs.min() + 1)
        if max(h, w) > 3.2 * band or len(ys) / float(w * h) < 0.42:
            continue
        r = math.sqrt(len(ys) / math.pi)
        dots[lab] = (ox + (xs.mean() + 0.5) / sc, oy - (ys.mean() + 0.5) / sc, r / sc)

    pts = prune_spurs(skel, max(4.0, 2.2 * band))
    if dots:
        ys, xs = np.nonzero(skel)
        pts = {p for p in pts if labels[p[0], p[1]] not in dots}

    out = []
    if pts:
        strokes_px = trace_strokes(pts, max(3, int(1.2 * band)))
        strokes_px = merge_at_junctions(strokes_px)
        ends = {}
        for s in strokes_px:
            if len(s) > 2 and s[0] != s[-1]:
                ends[s[0]] = ends.get(s[0], 0) + 1
                ends[s[-1]] = ends.get(s[-1], 0) + 1
        junctions = {p for p in pts if crossing_number(pts, p) >= 3}
        for line in strokes_px:
            line = extend_ends(line, ink, band, ends, junctions)
            line = smooth_line(line, 7)
            pts_f = [(ox + (x + 0.5) / sc, oy - (y + 0.5) / sc) for y, x in line]
            ded = [pts_f[0]]
            for p in pts_f[1:]:
                if math.dist(p, ded[-1]) > 0.6:
                    ded.append(p)
            if len(ded) < 2:
                continue
            ded = chaikin(ded, 1, closed=False)
            simp = rdp(ded, eps)
            if polyline_length(simp) < 0.9 * band / sc:
                continue
            out.append(simp)

    for (cx, cy, r) in dots.values():
        # a pen leaves a ring from a circle, so fill the dot with a tight spiral
        r_out = max(0.80 * r, 20.0)
        turns = 2.6
        n = 26
        spiral = []
        for i in range(n + 1):
            t = i / n
            ang = 2 * math.pi * turns * t
            rad = r_out * (0.18 + 0.82 * t)
            spiral.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        out.append(spiral)

    if verbose:
        print(f"    band={band / sc:.1f} units, dots={len(dots)}, strokes={len(out)}")
    return out, band / sc


def fmt(v):
    t = f"{v:.1f}"
    return t[:-2] if t.endswith(".0") else t


def emit(polys):
    parts = []
    for pl in polys:
        if len(pl) < 2:
            continue
        parts.append("M " + fmt(pl[0][0]) + " " + fmt(pl[0][1]) + " "
                     + " ".join(f"L {fmt(p[0])} {fmt(p[1])}" for p in pl[1:]))
    return " ".join(parts)


def charset_codes(cmap, mode, only=""):
    """Select the source characters that are useful for a pen font."""
    if only:
        return [ch for ch in sorted(set(only), key=ord) if ord(ch) in cmap]
    if mode == "all":
        return sorted((chr(c) for c in cmap
                       if unicodedata.category(chr(c)) != "Mn"), key=ord)
    ascii_set = set(range(0x20, 0x7F))
    cyr = set(range(0x0400, 0x0530))
    common = set(ord(c) for c in
                 " .,;:!?-–—()[]{}«»\"'№%…/*+=\\|~`^_&@#$<>")
    digits = set(range(0x30, 0x3A))
    if mode == "cyr":
        allowed = cyr | digits | common | {0x00A0, 0x2116, 0x2026}
    elif mode == "lat":
        allowed = ascii_set | common | {0x00A0}
    else:  # cyrlat — the default for a Russian handwriting studio
        allowed = ascii_set | cyr | digits | common | {0x00A0, 0x2116, 0x2026}
    return sorted((chr(c) for c in cmap if c in allowed), key=ord)


def make_qa(items, svg_path, png_path, columns=8, cell_w=150, cell_h=180,
            limit=320):
    """Draw source ink outlines over the extracted one-line strokes."""
    import html
    from PIL import Image, ImageDraw, ImageFont

    use = items[:limit]
    if not use:
        return
    rows = (len(use) + columns - 1) // columns
    width, height = columns * cell_w, rows * cell_h
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" style="background:#0b1118">',
           f'<rect width="{width}" height="{height}" fill="#0b1118"/>']
    image = Image.new("RGB", (width, height), (11, 17, 24))
    draw = ImageDraw.Draw(image)
    font_candidates = []
    if os.name == "nt":
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
        for fname in ("segoeui.ttf", "arial.ttf", "tahoma.ttf"):
            font_candidates.append(os.path.join(windir, "Fonts", fname))
    font_candidates.extend([
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ])
    label_font = None
    for fp in font_candidates:
        if os.path.isfile(fp):
            try:
                label_font = ImageFont.truetype(fp, 12)
                break
            except Exception:
                pass
    if label_font is None:
        label_font = ImageFont.load_default()

    for i, item in enumerate(use):
        col, row = i % columns, i // columns
        ch = item["char"]
        src = item["source_polys"]
        glyph = item["glyph"]
        sx = [p[0] * item["scale"] for pl in src for p in pl]
        sy = [p[1] * item["scale"] for pl in src for p in pl]
        gx = [p[0] for pl in glyph for p in pl]
        gy = [p[1] for pl in glyph for p in pl]
        xs, ys = sx + gx, sy + gy
        if not xs:
            continue
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        bw, bh = max(1.0, x1 - x0), max(1.0, y1 - y0)
        k = min((cell_w - 24) / bw, (cell_h - 42) / bh)
        ox = col * cell_w + cell_w / 2 - (x0 + x1) / 2 * k
        oy = row * cell_h + (cell_h - 19) / 2 + (y0 + y1) / 2 * k

        def T(p):
            return (ox + p[0] * k, oy - p[1] * k)

        sc = item["scale"]
        for pl in src:
            pts = [T((p[0] * sc, p[1] * sc)) for p in pl]
            if len(pts) < 3:
                continue
            svg.append('<path d="M ' + ' L '.join(f'{x:.1f} {y:.1f}' for x, y in pts)
                       + ' Z" fill="#64748b" fill-opacity=".2" stroke="#64748b" '
                         'stroke-width="1.1" fill-rule="evenodd"/>')
            draw.line(pts + [pts[0]], fill=(100, 116, 139), width=1)
        for pl in glyph:
            pts = [T(p) for p in pl]
            if len(pts) < 2:
                continue
            svg.append('<path d="M ' + ' L '.join(f'{x:.1f} {y:.1f}' for x, y in pts)
                       + '" fill="none" stroke="#ff6b6b" stroke-width="1.7" '
                         'stroke-linecap="round" stroke-linejoin="round"/>')
            draw.line(pts, fill=(255, 107, 107), width=2)
        label = f'{ch}  U+{ord(ch):04X}'
        safe = html.escape(label)
        svg.append(f'<text x="{col * cell_w + 8}" y="{row * cell_h + 14}" '
                   f'fill="#94a3b8" font-family="Segoe UI, sans-serif" font-size="11">{safe}</text>')
        draw.text((col * cell_w + 8, row * cell_h + 3), label, fill=(148, 163, 184),
                  font=label_font)
    svg.append('</svg>')
    if svg_path:
        with open(svg_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(svg) + "\n")
    if png_path:
        image.save(png_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ttf")
    ap.add_argument("--out", default="out/Pen.svg")
    ap.add_argument("--family", default="Pen")
    ap.add_argument("--chars", default="", help="only these characters (debug)")
    ap.add_argument("--charset", choices=("cyrlat", "cyr", "lat", "all"),
                    default="cyrlat", help="which source characters to convert")
    ap.add_argument("--eps", type=float, default=1.1)
    ap.add_argument("--cap", type=float, default=0.0, help="source cap height (auto)")
    ap.add_argument("--raster", type=float, default=RASTER)
    ap.add_argument("--report", default="")
    ap.add_argument("--qa-dir", default="", help="write qa.svg and qa.png here")
    ap.add_argument("--qa-limit", type=int, default=320)
    args = ap.parse_args()

    t_start = time.time()
    with TTFont(args.ttf) as font:
        gs = font.getGlyphSet()
        cmap = font.getBestCmap() or {}
        if not cmap:
            sys.exit("в шрифте нет таблицы символов cmap")
        hmtx = font["hmtx"]
        upem = float(font["head"].unitsPerEm or 1000.0)
        source_meta = {"file": os.path.basename(args.ttf), "bytes": os.path.getsize(args.ttf),
                       "units_per_em": upem}
        try:
            names = font["name"]
            for key, nid in (("copyright", 0), ("family", 1), ("subfamily", 2),
                             ("full_name", 4), ("version", 5),
                             ("license", 13), ("license_url", 14)):
                value = names.getDebugName(nid)
                if value:
                    source_meta[key] = value[:800]
        except Exception:
            pass

        # cap height: median top of the capitals that actually reach the cap line
        caps, bodies = [], []
        latin_up = range(0x41, 0x5B)
        cyr_up = range(0x0410, 0x0430)
        for code in list(latin_up) + list(cyr_up) + [0x0401]:
            ch = chr(code)
            if ord(ch) not in cmap:
                continue
            pen = FlattenPen(gs)
            gs[cmap[ord(ch)]].draw(pen)
            ys = [p[1] for pl in pen.polys for p in pl]
            if ys and max(ys) > 0:
                caps.append(max(ys))
        # Pure x-height letters (no ascenders like б/в); fall back to Latin if Cyrillic absent
        for charset_xh in ([0x0430, 0x0435, 0x043E, 0x0438, 0x0441, 0x043D, 0x0445, 0x044E, 0x044D],
                           [ord(c) for c in "aceinorstuvwxz"]):
            for code in charset_xh:
                if code not in cmap:
                    continue
                pen = FlattenPen(gs)
                gs[cmap[code]].draw(pen)
                ys = [p[1] for pl in pen.polys for p in pl]
                if ys and max(ys) > 0:
                    bodies.append(max(ys))
            if bodies:
                break
        caps.sort()
        bodies.sort()
        cap_src = args.cap if args.cap > 0 else (caps[len(caps) // 2] if caps else upem * 0.72)
        cap_src = max(1.0, float(cap_src))
        xh_src = bodies[len(bodies) // 2] if bodies else cap_src * 0.68
        s = CAP_UNITS / cap_src
        print(f"source {upem:.0f} upem, cap {cap_src:.0f}, x-height {xh_src:.0f} "
              f"-> scale {s:.5f} (x-height in font {xh_src * s:.0f})")

        chars = charset_codes(cmap, args.charset, args.chars)
        if not chars:
            sys.exit("no characters selected")

        out, glyphs_report, skipped, qa_items = {}, [], [], []
        cache = {}
        for i, ch in enumerate(chars, 1):
            gname = cmap[ord(ch)]
            adv_src = hmtx.metrics.get(gname, (500, 0))[0]
            if ch in " \u00a0":
                out[ch] = ("", max(1.0, adv_src * s))
                continue
            if gname in cache:
                d, adv, rep = cache[gname]
                out[ch] = (d, adv)
                if rep is not None:
                    item = {k: v for k, v in rep.items() if not k.startswith("_")}
                    item.update({"char": ch, "code": ord(ch)})
                    glyphs_report.append(item)
                    qa_items.append({"char": ch, "code": ord(ch), "scale": s,
                                     "source_polys": rep["_src"], "glyph": rep["_glyph"]})
                continue
            try:
                pen = FlattenPen(gs)
                gs[gname].draw(pen)
                polys = pen.polys
                if not polys:
                    skipped.append({"char": ch, "code": ord(ch), "reason": "empty outline"})
                    continue
                strokes, band = glyph_strokes(polys, scale=args.raster, eps=args.eps)
                if not strokes:
                    skipped.append({"char": ch, "code": ord(ch), "reason": "no skeleton"})
                    continue
                # source units -> final SVG units; keep designer's origin and bearings
                glyph = [[(p[0] * s, p[1] * s) for p in pl] for pl in strokes]
                d = emit(glyph)
                adv = max(1.0, adv_src * s)
                out[ch] = (d, adv)
                ys = [p[1] for pl in glyph for p in pl]
                xs = [p[0] for pl in glyph for p in pl]
                nodes = sum(len(pl) for pl in glyph)
                length = sum(polyline_length(pl) for pl in glyph)
                rep = {"char": ch, "code": ord(ch), "name": gname, "adv": adv,
                       "strokes": len(glyph), "nodes": nodes, "length": length,
                       "band": band * s, "y0": min(ys), "y1": max(ys),
                       "x0": min(xs), "x1": max(xs)}
                flags = []
                if len(glyph) > 8:
                    flags.append("many-strokes")
                if nodes > 200:
                    flags.append("many-nodes")
                if min(ys) < -700.0 or max(ys) > 1300.0:
                    flags.append("outside-em")
                if flags:
                    rep["flags"] = flags
                glyphs_report.append(rep)
                qa_items.append({"char": ch, "code": ord(ch), "scale": s,
                                 "source_polys": polys, "glyph": glyph})
                cache[gname] = (d, adv, dict(rep, _src=polys, _glyph=glyph))
            except Exception as exc:  # one broken outline must not abort the font
                skipped.append({"char": ch, "code": ord(ch), "reason": repr(exc)[:160]})
            if i % 20 == 0:
                print(f"  {i}/{len(chars)} glyphs, {time.time() - t_start:.0f}s",
                      flush=True)

    fam = (args.family.replace("&", "&amp;").replace("<", "&lt;")
           .replace(">", "&gt;").replace('"', "&quot;"))
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="100%" height="100%">',
             "<defs>",
             f'<font id="{fam}" horiz-adv-x="500">',
             f'<font-face font-family="{fam}" units-per-em="1000" ascent="800" '
             f'descent="-260" cap-height="{fmt(CAP_UNITS)}" x-height="{fmt(xh_src * s)}"/>',
             '<missing-glyph horiz-adv-x="500" d="M 40 0 L 460 0 L 460 660 L 40 660 L 40 0"/>']
    body = []
    for ch in sorted(out, key=ord):
        d, adv = out[ch]
        uni = (ch.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
               .replace('"', "&quot;"))
        name = f"uni{ord(ch):04X}"
        if d:
            body.append(f'<glyph unicode="{uni}" glyph-name="{name}" d="{d}" '
                        f'horiz-adv-x="{fmt(adv)}"/>')
        else:
            body.append(f'<glyph unicode="{uni}" glyph-name="{name}" '
                        f'horiz-adv-x="{fmt(adv)}"/>')
    lines += body
    lines += ["</font>", "</defs>", "</svg>"]
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")

    if args.qa_dir:
        os.makedirs(args.qa_dir, exist_ok=True)
        make_qa(qa_items, os.path.join(args.qa_dir, "qa.svg"),
                os.path.join(args.qa_dir, "qa.png"), limit=args.qa_limit)

    bands = sorted(x["band"] for x in glyphs_report)
    space_count = sum(1 for ch in chars if ch in " \u00a0")
    report = {
        "source": os.path.basename(args.ttf),
        "source_meta": source_meta,
        "family": args.family,
        "charset": args.charset,
        "units_per_em": upem,
        "cap_source": round(cap_src, 2),
        "xheight_source": round(xh_src, 2),
        "scale": s,
        "cap_height": CAP_UNITS,
        "x_height": round(xh_src * s, 2),
        "summary": {
            "selected": len(chars),
            "spaces": space_count,
            "selected_ink": len(chars) - space_count,
            "converted": len(glyphs_report),
            "skipped": len(skipped),
            "strokes": sum(x["strokes"] for x in glyphs_report),
            "nodes": sum(x["nodes"] for x in glyphs_report),
            "band_median": bands[len(bands) // 2] if bands else None,
            "flagged": sum(1 for x in glyphs_report if x.get("flags")),
        },
        "skipped": skipped,
        "glyphs": glyphs_report,
    }
    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
    print(f"written {args.out}: {len(body)} glyphs, "
          f"{report['summary']['strokes']} strokes, "
          f"{report['summary']['nodes']} nodes, {time.time() - t_start:.0f}s total")
    print(f"report: converted {len(glyphs_report)} of {len(chars)}, skipped {len(skipped)}")


if __name__ == "__main__":
    main()
