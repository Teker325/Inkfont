"""Extract single-stroke glyphs from the filled specimen scan.

Pipeline
--------
1. Every page is calibrated from the three registration crosses (``calib.py``),
   then warped into template space (210 x 297 mm axis-aligned), so all cell
   geometry is known exactly and no per-page offset math is needed later.
2. Each practice cell is cropped, the pen ink is thresholded, small round blobs
   become dots, everything else is thinned (Zhang-Suen), traced and simplified.
3. The fullest of the three practice copies wins.
4. Coordinates are written in millimetres, baseline y = 0, y is up.

    python extract.py scan.pdf out/glyphs.json --sheet out/crops.png
"""

import argparse
import json
import math
import os
import sys

import numpy as np
import pymupdf
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from scan_calib import (USE_CORNERS, apply_similarity, find_crosses,  # noqa: E402
                   fit_similarity)
from centerline import rdp, skeleton_to_polylines, thin  # noqa: E402

MM = 25.4
PAGE_W, PAGE_H = 210.0, 297.0
MARGIN = 12.0
TEXT_W = PAGE_W - 2 * MARGIN

UPPER = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
LOWER = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
LATIN_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LATIN_LOWER = "abcdefghijklmnopqrstuvwxyz"
DIGITS = "0123456789"
PUNCT = [".", ",", ";", ":", "!", "?", "-", "–", "—", "(", ")", "«", "»",
         '"', "'", "№", "%", "…", "*", "/", "+", "="]

BIGRAMS = [
    "ба", "ва", "га", "да", "за", "ка", "ла", "ма", "на", "па", "ра", "са", "та", "ха", "ца", "ша",
    "бо", "во", "го", "до", "зо", "ко", "ло", "мо", "но", "по", "ро", "со", "то", "хо", "цо", "шо",
    "бе", "ве", "ге", "де", "зе", "ке", "ле", "ме", "не", "пе", "ре", "се", "те", "хе", "це", "ше",
    "би", "ви", "ги", "ди", "зи", "ки", "ли", "ми", "ни", "пи", "ри", "си", "ти", "хи", "ци", "ши",
    "бу", "ву", "гу", "ду", "зу", "ку", "лу", "му", "ну", "пу", "ру", "су", "ту", "ху", "цу", "шу",
    "ст", "ен", "ов", "ос", "ер", "ал", "ли", "ре", "от", "ат", "ел", "ет", "ор", "ль", "ск", "пр",
]

# page, chars, per_row, practice, cell_h, gap, top
PAGES = [
    (2, UPPER[:17], 2, 3, 22.0, 3.0, 48.0),
    (3, UPPER[17:], 2, 3, 22.0, 3.0, 48.0),
    (4, LOWER[:17], 2, 3, 22.0, 3.0, 48.0),
    (5, LOWER[17:], 2, 3, 22.0, 3.0, 48.0),
    (6, list(DIGITS) + PUNCT[:6], 2, 3, 22.0, 3.0, 48.0),
    (7, PUNCT[6:], 2, 3, 22.0, 3.0, 48.0),
    (12, LATIN_UPPER, 3, 3, 22.0, 3.0, 48.0),
    (13, LATIN_LOWER, 3, 3, 22.0, 3.0, 48.0),
]
BASE_FRAC = 0.72


# --------------------------------------------------------------------------- #
# image helpers
# --------------------------------------------------------------------------- #
def page_transform(page, dpi):
    """Return (s, cos, sin, tx_px, ty_px) mapping template mm -> scan pixels.

    Template millimetres are scaled by ``s`` and translated by tx/ty (in px) to
    land on the scan; rotation is folded into cos/sin.
    """
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    gray = a.astype(np.int16).mean(axis=2)
    pts, cands = find_crosses(gray, dpi / MM)
    if pts is None:
        raise RuntimeError(f"registration crosses not found ({len(cands)} candidates)")
    s, theta, tx, ty = fit_similarity(USE_CORNERS, pts)
    px_mm = dpi / MM
    return s, math.cos(theta), math.sin(theta), tx * px_mm, ty * px_mm


def warp_to_template(page, dpi, cache_dir=None, page_no=None):
    """Axis-aligned 210x297 mm rendering of the page in template space."""
    s, c, sn, tx, ty = page_transform(page, dpi)
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
    src = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    w = int(round(PAGE_W * dpi / MM))
    h = int(round(PAGE_H * dpi / MM))
    # PIL AFFINE maps output pixel -> input pixel; output and input have the same
    # resolution, so the linear part is just s * R.
    data = (s * c, -s * sn, tx, s * sn, s * c, ty)
    return src.transform((w, h), Image.AFFINE, data, resample=Image.BICUBIC)


def ink_mask(img, thr=120):
    a = np.asarray(img).astype(np.int16)
    g = a.mean(axis=2)
    return g < thr


def label(mask):
    """Simple 8-connected labelling; returns (labels int array, count)."""
    h, w = mask.shape
    lab = np.zeros((h, w), dtype=np.int32)
    pts = set(zip(*np.nonzero(mask)))
    cur = 0
    for start in list(pts):
        if lab[start] != 0:
            continue
        cur += 1
        stack = [start]
        lab[start] = cur
        while stack:
            y, x = stack.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    q = (y + dy, x + dx)
                    if q in pts and lab[q] == 0:
                        lab[q] = cur
                        stack.append(q)
    return lab, cur


def dilate(m, n=2):
    out = m
    for _ in range(n):
        p = np.pad(out, 1)
        out = (out | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:])
    return out


def trace(mask, px_per_mm, eps=0.06, min_len_mm=0.4):
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return []
    y0, y1 = max(0, ys.min() - 3), ys.max() + 4
    x0, x1 = max(0, xs.min() - 3), xs.max() + 4
    sub = mask[y0:y1, x0:x1]
    from scan_strokes import strokes_from_mask
    out = []
    for pl in strokes_from_mask(sub, px_per_mm, eps_mm=eps, min_len_mm=min_len_mm,
                                smooth=1, dilate_px=1):
        out.append([(px + x0 / px_per_mm, py + y0 / px_per_mm) for px, py in pl])
    return out


def circle(cx, cy, r, n=10):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
            for i in range(n + 1)]


# --------------------------------------------------------------------------- #
# extraction
# --------------------------------------------------------------------------- #
def extract_cell(img, x0, y0, x1, y1, dpi, baseline_y, inset=0.6):
    """Strokes of one cell, in mm relative to (cell left, baseline), y up."""
    k = dpi / MM
    ax0 = int(round((x0 + inset) * k))
    ax1 = int(round((x1 - inset) * k))
    ay0 = int(round((y0 + inset) * k))
    ay1 = int(round((y1 - inset) * k))
    ax0, ay0 = max(0, ax0), max(0, ay0)
    ax1, ay1 = min(img.width, ax1), min(img.height, ay1)
    if ax1 - ax0 < 4 or ay1 - ay0 < 4:
        return []
    crop = img.crop((ax0, ay0, ax1, ay1))
    mask = ink_mask(crop)
    if mask.sum() < 20:
        return []
    ox, oy = ax0 / k, ay0 / k          # crop origin in template mm
    lab, n = label(mask)
    dots = []
    big = np.zeros_like(mask)
    for i in range(1, n + 1):
        sel = lab == i
        area = int(sel.sum())
        if area < 12:
            continue
        ys, xs = np.nonzero(sel)
        bw = (xs.max() - xs.min() + 1) / k
        bh = (ys.max() - ys.min() + 1) / k
        if area < 900 and bw < 1.1 and bh < 1.1 and abs(bw - bh) < 0.45:
            dots.append((ox + xs.mean() / k, oy + ys.mean() / k, bw, bh))
        else:
            big |= sel

    strokes = []                        # template mm lists
    if big.any():
        for line in trace(big, k):
            strokes.append([(ox + px, oy + py) for px, py in line])
    for cx, cy, bw, bh in dots:
        r = max(0.22, min(0.45, 0.25 * (bw + bh)))
        strokes.append(circle(cx, cy, r, 8))

    out = []
    for pl in strokes:
        out.append([(px - x0, baseline_y - py) for px, py in pl])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("out")
    ap.add_argument("--dpi", type=int, default=500)
    ap.add_argument("--sheet", default="", help="write a QA contact sheet png")
    ap.add_argument("--inset", type=float, default=0.6)
    args = ap.parse_args()

    doc = pymupdf.open(args.pdf)
    dpi = args.dpi
    k = dpi / MM
    glyphs = {}
    report = []
    thumbs = []
    for page_no, chars, per_row, practice, cell_h, gap, top in PAGES:
        page = doc[page_no - 1]
        img = warp_to_template(page, dpi)
        pitch = cell_h + gap
        block_w = TEXT_W / per_row
        cell_w = block_w / (practice + 1)
        for idx, ch in enumerate(chars):
            row, col = divmod(idx, per_row)
            bx = MARGIN + col * block_w
            by = top + row * pitch
            baseline = by + cell_h * BASE_FRAC
            best, best_score = [], 0.0
            for j in range(practice):
                x0 = bx + (j + 1) * cell_w
                strokes = extract_cell(img, x0, by, x0 + cell_w, by + cell_h,
                                       dpi, baseline, inset=args.inset)
                score = sum(sum(math.dist(p[i], p[i + 1]) for i in range(len(p) - 1))
                            for p in strokes)
                if score > best_score:
                    best, best_score = strokes, score
                if args.sheet:
                    crop = img.crop((int((x0 + args.inset) * k), int((by + args.inset) * k),
                                     int((x0 + cell_w - args.inset) * k),
                                     int((by + cell_h - args.inset) * k)))
                    thumbs.append((ch, j, crop, score))
            if len(ch) == 1:
                glyphs[ch] = best
            xs = [p[0] for pl in best for p in pl]
            ys = [p[1] for pl in best for p in pl]
            if xs:
                report.append((ch, len(best), max(xs) - min(xs), max(ys) - min(ys),
                               min(ys), max(ys), best_score))
            else:
                report.append((ch, 0, 0, 0, 0, 0, 0))
        print(f"page {page_no}: {len(chars)} cells done")

    json.dump(glyphs, open(args.out, "w", encoding="utf-8"), ensure_ascii=False)
    print("\nch strokes   w      h      ymin    ymax")
    for ch, n, w, h, y0, y1, sc in report:
        print(f"{ch!r:6} {n:3d} {w:6.2f} {h:6.2f} {y0:7.2f} {y1:7.2f}")

    if args.sheet and thumbs:
        cols = 8
        cw = max(t[2].width for t in thumbs)
        chh = max(t[2].height for t in thumbs)
        rows = (len(thumbs) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cw, rows * chh), "white")
        for i, (ch, j, crop, sc) in enumerate(thumbs):
            r, c = divmod(i, cols)
            sheet.paste(crop, (c * cw, r * chh))
        sheet.save(args.sheet)
        print("sheet:", args.sheet, sheet.size)


if __name__ == "__main__":
    main()
