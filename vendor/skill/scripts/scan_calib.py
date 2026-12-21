"""Page calibration for scanned handwriting specimens.

Each printed page carries four registration crosses at (12,12), (198,12),
(12,285), (198,285) mm.  The printed sheet is usually scaled a little by the
printer and comes out of the scanner rotated by a couple of degrees, so a
similarity / affine fit on those crosses gives the mapping
    template mm  ->  scan pixels
for every page independently.

Usage:
    python calib.py scan.pdf            # print per-page transforms
"""

import math
import sys

import numpy as np
import pymupdf
from PIL import Image

TEMPLATE_CORNERS = [(12.0, 12.0), (198.0, 12.0), (12.0, 285.0), (198.0, 285.0)]
# The bottom-right cross sits exactly on the last tick of the 50 mm scale bar and
# merges with it, so only three crosses are reliable.
USE_CORNERS = [(12.0, 12.0), (198.0, 12.0), (12.0, 285.0)]
MM = 25.4


def blob_components(mask, min_px=8):
    """Connected components (8-neighbour) of a boolean mask.

    Returns list of (ys, xs) numpy arrays.  Small helper: no scipy in the
    runtime, the masks here are tiny (page margin only).
    """
    comps = []
    ys, xs = np.nonzero(mask)
    points = set(zip(ys.tolist(), xs.tolist()))
    # flood fill iteratively
    visited = set()
    for start in points:
        if start in visited:
            continue
        stack = [start]
        visited.add(start)
        cy, cx = [], []
        while stack:
            y, x = stack.pop()
            cy.append(y)
            cx.append(x)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    q = (y + dy, x + dx)
                    if q in points and q not in visited:
                        visited.add(q)
                        stack.append(q)
        if len(cy) >= min_px:
            comps.append((np.array(cy), np.array(cx)))
    return comps


def find_crosses(gray, px_per_mm, verbose=False):
    """Locate the four registration crosses.  Returns 4 (x, y) in mm or None."""
    h, w = gray.shape
    dark = gray < 160
    # margin ring only: keep away from the letter grid
    ring = np.zeros_like(dark)
    y_top = int(26 * px_per_mm)
    y_bot = int(252 * px_per_mm)
    x_l = int(8 * px_per_mm)
    x_r = int(202 * px_per_mm)
    ring[:y_top, :] = True
    ring[y_bot:, :] = True
    ring[:, :x_l] = True
    ring[:, x_r:] = True
    mask = dark & ring
    comps = blob_components(mask, min_px=12)
    cands = []
    for ys, xs in comps:
        bw = (xs.max() - xs.min() + 1) / px_per_mm
        bh = (ys.max() - ys.min() + 1) / px_per_mm
        fill = len(xs) / max(1, (xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1))
        if 1.8 <= bw <= 5.0 and 1.8 <= bh <= 5.0 and fill < 0.45:
            cands.append(((xs.min() + xs.max()) / 2 / px_per_mm,
                          (ys.min() + ys.max()) / 2 / px_per_mm, bw, bh, fill))
    if verbose:
        print("  candidates:", [tuple(round(v, 1) for v in c) for c in cands])
    if len(cands) < 3:
        return None, cands

    # brute force: pick 3 candidates and their assignment to the 3 template corners
    pts = np.array([(c[0], c[1]) for c in cands])
    tpl = np.array(USE_CORNERS)
    import itertools
    best = None
    for combo in itertools.combinations(range(len(pts)), 3):
        chunk = pts[list(combo)]
        for perm in itertools.permutations(range(3)):
            dst = chunk[list(perm)]
            s, theta, tx, ty = fit_similarity(tpl, dst)
            if not (0.80 < s < 1.20) or abs(math.degrees(theta)) > 8.0:
                continue
            pred = apply_similarity(tpl, s, theta, tx, ty)
            res = float(np.abs(pred - dst).max())
            if best is None or res < best[0]:
                best = (res, s, theta, tx, ty, dst, combo)
    if best is None:
        return None, cands
    res, s, theta, tx, ty, dst, combo = best
    if verbose:
        print(f"  best combo {combo} res={res:.2f}")
    mean_res = float(np.abs(apply_similarity(tpl, s, theta, tx, ty) - dst).mean())
    if verbose:
        print(f"  mean res {mean_res:.2f} mm")
    return dst, cands


def fit_similarity(src, dst):
    """Least-squares similarity: dst = s*R*src + t.  Returns (s, theta, tx, ty)."""
    src = np.asarray(src, float)
    dst = np.asarray(dst, float)
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    num = float((a[:, 0] * b[:, 0] + a[:, 1] * b[:, 1]).sum())
    den = float((a[:, 0] ** 2 + a[:, 1] ** 2).sum())
    if den < 1e-12:
        return 1.0, 0.0, float(md[0] - ms[0]), float(md[1] - ms[1])
    cross = float((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum())
    s = math.hypot(num, cross) / den
    theta = math.atan2(cross, num)
    c, sn = math.cos(theta), math.sin(theta)
    t = md - s * np.array([[c, -sn], [sn, c]]) @ ms
    return s, theta, float(t[0]), float(t[1])


def apply_similarity(xy, s, theta, tx, ty):
    c, sn = math.cos(theta), math.sin(theta)
    xy = np.asarray(xy, float)
    return np.stack([s * (c * xy[:, 0] - sn * xy[:, 1]) + tx,
                     s * (sn * xy[:, 0] + c * xy[:, 1]) + ty], 1)


def calibrate_pages(pdf, dpi=150, verbose=True):
    doc = pymupdf.open(pdf)
    px = dpi / MM
    out = []
    for i, page in enumerate(doc):
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
        a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        gray = a.astype(np.int16).mean(axis=2)
        pts, cands = find_crosses(gray, px, verbose=False)
        if pts is None:
            if verbose:
                print(f"page {i+1}: crosses not found ({len(cands)} candidates)")
            out.append(None)
            continue
        s, theta, tx, ty = fit_similarity(USE_CORNERS, pts)
        pred = apply_similarity(USE_CORNERS, s, theta, tx, ty)
        res = float(np.abs(pred - pts).max())
        if verbose:
            print(f"page {i+1}: s={s:.4f} rot={math.degrees(theta):+.2f}deg "
                  f"tx={tx:.2f} ty={ty:.2f} maxres={res:.2f}mm")
        out.append((s, theta, tx, ty, res))
    return out


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else ""
    calibrate_pages(path)
