"""Extract glyphs with a calibrated grid.

The specimen was printed slightly scaled (≈0.96) and offset, so the cell grid
is fitted from the printed reference characters before cropping.
"""

import json
import math
import os
import sys

import numpy as np
import pymupdf
from PIL import Image

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
sys.path.insert(0, TOOLS)

from centerline import rdp, skeleton_to_polylines, thin  # noqa: E402

DPI = 300
PX = DPI / 25.4
MARGIN = 12.0
TOP = MARGIN + 36 * (25.4 / 72.0)
CELL_H = 22.0
GAP = 3.0
PITCH = 26.0 if False else CELL_H + GAP
TEXT_W = 210.0 - 2 * MARGIN
BLOCK_W = TEXT_W / 2
CELL_W = BLOCK_W / 4
BASE_FRAC = 0.72
REF_CAP = 9.0  # printed reference cap height in mm (36pt font)

UPPER = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
LOWER = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
DIGITS = "0123456789"
PUNCT = [".", ",", ";", ":", "!", "?", "-", "–", "—", "(", ")", "«", "»",
         '"', "'", "№", "%", "…", "*", "/", "+", "="]

def load_map(path):
    """Read the sidecar map written by make_specimen.py."""
    import json
    m = json.load(open(path, encoding="utf-8"))
    pages = [(p["page"] - 1, list(p["chars"]), int(p.get("per_row", 2)),
              int(p.get("practice", 3))) for p in m.get("pages", [])]
    geom = {k: m[k] for k in ("page_w", "page_h", "margin", "cell_h", "gap", "top")
            if k in m}
    return pages, geom


PAGES = [
    (1, UPPER[:17]), (2, UPPER[17:]), (3, LOWER[:17]), (4, LOWER[17:]),
    (5, list(DIGITS) + PUNCT[:6]), (6, PUNCT[6:]),
]


def gray_mask(a):
    r, g, b = a[:, :, 0].astype(np.int16), a[:, :, 1].astype(np.int16), a[:, :, 2].astype(np.int16)
    gray = (r + g + b) / 3.0
    return (gray > 140) & (gray < 215) & (np.abs(r - g) < 10) & (np.abs(g - b) < 12)


def ink_mask(a):
    r, g, b = a[:, :, 0].astype(np.int16), a[:, :, 1].astype(np.int16), a[:, :, 2].astype(np.int16)
    gray = (r + g + b) / 3.0
    return gray < 160


def groups(idx, gap):
    out = []
    if len(idx) == 0:
        return out
    start = prev = idx[0]
    for v in idx[1:]:
        if v - prev > gap:
            out.append((start, prev))
            start = v
        prev = v
    out.append((start, prev))
    return out


def calibrate(a, n_rows):
    """Return (scale, off_x, off_y) mapping template mm -> scan mm."""
    m = gray_mask(a)
    m[:80, :] = False
    m[-250:, :] = False
    m[:, :70] = False
    m[:, -70:] = False
    prof = m.sum(axis=1)
    ys = np.nonzero(prof > prof.max() * 0.08)[0]
    rowg = [g for g in groups(ys, 12) if 4 * PX < (g[1] - g[0]) < 16 * PX]
    rowg = [g for g in rowg if 25 < (g[0] + g[1]) / 2 / PX < 265]
    centers = [(g[0] + g[1]) / 2 / PX for g in rowg]
    if len(centers) < 3:
        return 1.0, 0.0, 0.0
    # two-point fit on the first and last reliable row group
    n = len(centers)
    model_first = TOP + 0 * PITCH + CELL_H * BASE_FRAC - REF_CAP / 2
    model_last = TOP + (n - 1) * PITCH + CELL_H * BASE_FRAC - REF_CAP / 2
    s = (centers[-1] - centers[0]) / (model_last - model_first)
    b = centers[0] - s * model_first
    # x offset from the leftmost ref cluster of the first row with clusters
    off_x = 0.0
    for g in rowg:
        strip = m[g[0]:g[1] + 1]
        cp = strip.sum(axis=0)
        xs = np.nonzero(cp > cp.max() * 0.1)[0]
        cg = [q for q in groups(xs, 25) if q[1] - q[0] > 8]
        if cg:
            left = (cg[0][0] + cg[0][1]) / 2 / PX
            off_x = left - s * (MARGIN + CELL_W / 2)
            break
    return s, off_x, b


def strokes_from_mask(mask, eps=1.2, min_len=6):
    mask = _dilate(mask, 2)
    skel = thin(mask)
    out = []
    for line in skeleton_to_polylines(skel):
        pts = [(float(x), float(y)) for y, x in line]
        if len(pts) < 2:
            continue
        length = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
        if length < min_len:
            continue
        out.append(rdp(pts, eps))
    return out


def _dilate(m, n=1):
    out = m
    for _ in range(n):
        p = np.pad(out, 1)
        out = out | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return out


def main():
    src, out = sys.argv[1], sys.argv[2]
    global MARGIN, TOP, CELL_H, GAP, PITCH, TEXT_W, BLOCK_W, CELL_W
    map_path = None
    argv = sys.argv[3:]
    if "--map" in argv:
        map_path = argv[argv.index("--map") + 1]
    pages = [(i, c, 2, 3) for i, c in PAGES]
    if map_path:
        pages, geom = load_map(map_path)
        MARGIN = geom.get("margin", MARGIN)
        TOP = geom.get("top", TOP)
        CELL_H = geom.get("cell_h", CELL_H)
        GAP = geom.get("gap", GAP)
        PITCH = CELL_H + GAP
        TEXT_W = geom.get("page_w", 210.0) - 2 * MARGIN
        BLOCK_W = TEXT_W / 2.0
        CELL_W = BLOCK_W / 4.0
        print(f"map: {len(pages)} pages, cell {CELL_W:.2f}x{CELL_H:.2f} mm, top {TOP:.2f}")
    doc = pymupdf.open(src)
    glyphs = {}
    report = []
    good_cal = []
    for page_idx, chars, per_row, practice in pages:
        pix = doc[page_idx].get_pixmap(dpi=DPI)
        a = np.asarray(Image.frombytes("RGB", (pix.width, pix.height), pix.samples)).astype(np.int16)
        s, ox, oy = calibrate(a, 9)
        # keep only plausible calibrations (punctuation pages are sparse and noisy)
        if 0.9 < s < 1.1 and abs(oy) < 12.0 and abs(ox) < 25.0:
            good_cal.append((s, ox, oy))
        elif good_cal:
            s = float(np.median([c[0] for c in good_cal]))
            ox = float(np.median([c[1] for c in good_cal]))
            oy = float(np.median([c[2] for c in good_cal]))
        print(f"page {page_idx+1}: scale {s:.4f} off_x {ox:.2f} off_y {oy:.2f}")
        for i, ch in enumerate(chars):
            row, col = divmod(i, per_row)
            best = None
            best_len = 0
            for j in range(3):
                # template cell in mm
                blk = TEXT_W / per_row
                cw = blk / (practice + 1)
                bx = MARGIN + col * blk
                by = TOP + row * PITCH
                x0 = bx + (j + 1) * cw
                y0 = by
                x1, y1 = x0 + cw, by + CELL_H
                # to scan mm -> px
                px0, px1 = int((x0 * s + ox) * PX), int((x1 * s + ox) * PX)
                py0, py1 = int((y0 * s + oy) * PX), int((y1 * s + oy) * PX)
                px0, px1 = max(0, px0), min(a.shape[1], px1)
                py0, py1 = max(0, py0), min(a.shape[0], py1)
                crop = a[py0:py1, px0:px1]
                if crop.size == 0:
                    continue
                m = ink_mask(crop)
                if m.sum() < 8:
                    continue
                lines = strokes_from_mask(m)
                if not lines:
                    continue
                total = sum(sum(math.dist(p[k], p[k + 1]) for k in range(len(p) - 1)) for p in lines)
                if total > best_len:
                    best_len = total
                    baseline_mm = (by + CELL_H * BASE_FRAC) * s + oy
                    out_lines = []
                    for line in lines:
                        pts = []
                        for p in line:
                            ax_mm = p[0] / PX + px0 / PX
                            ay_mm = p[1] / PX + py0 / PX
                            pts.append((ax_mm - (bx * s + ox), baseline_mm - ay_mm))
                        out_lines.append(pts)
                    best = out_lines
            glyphs[ch] = best or []
            if best:
                xs = [p[0] for l in best for p in l]
                ys = [p[1] for l in best for p in l]
                report.append((ch, len(best), min(xs), max(xs), min(ys), max(ys)))
            else:
                report.append((ch, 0, 0, 0, 0, 0))
    json.dump(glyphs, open(out, "w", encoding="utf-8"), ensure_ascii=False)
    print("\nch  strokes  w      h")
    for ch, n, x0, x1, y0, y1 in report:
        print("%-2s %5d %6.1f %6.1f" % (ch, n, x1 - x0, y1 - y0))


if __name__ == "__main__":
    main()
