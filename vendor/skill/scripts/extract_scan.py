"""Extract single-stroke glyphs from a filled specimen scan (data driven).

Use this when the *printed* specimen does not match the generator that is on
disk (real case: the sheet was printed from an older ``make_specimen.py`` - the
grid started at 28 mm instead of 48, the Latin pages were 10-11 instead of
12-13, the footer said "стр. N / 11").  Nothing about rows is hard-coded here:
only the page list (which character sits on which page) and the column lattice.

With a sidecar map from ``make_specimen.py`` pass ``--map`` and the page list is
read from it instead of ``PAGES``.

1. Each page is calibrated on the three registration crosses and warped into an
   axis-aligned 210 x 297 mm "template space" (``calib.py``).
2. Pen ink (dark) is labelled into connected components.
3. Components are grouped into text rows by their centre; the baseline of a row
   is the median of the component bottoms (the writer let the letters sit on
   the dashed line).
4. Each component is assigned to a cell of the known column lattice, so letters
   are never mixed up with their neighbours.
5. Per cell: dots become small circles, everything else is thinned, split at
   junctions and re-joined by straight continuation (``strokes.py``).
6. The fullest of the practice copies wins.
7. Coordinates go out in millimetres, baseline y = 0, y up.

    python extract_scan.py scan.pdf out/glyphs.json --qa out/qa
    python extract_scan.py scan.pdf out/glyphs.json --map out/Прописи.map.json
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
sys.path.insert(0, HERE)

from scan_warp import (MARGIN, TEXT_W, ink_mask, label, warp_to_template)  # noqa: E402
from scan_strokes import strokes_from_mask  # noqa: E402

MM = 25.4

UPPER = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
LOWER = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
LATIN_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LATIN_LOWER = "abcdefghijklmnopqrstuvwxyz"
DIGITS = "0123456789"
PUNCT = [".", ",", ";", ":", "!", "?", "-", "–", "—", "(", ")", "«", "»",
         '"', "'", "№", "%", "…", "*", "/", "+", "="]

# page, chars, per_row, practice
PAGES = [
    (2, UPPER[:17], 2, 3),
    (3, UPPER[17:], 2, 3),
    (4, LOWER[:17], 2, 3),
    (5, LOWER[17:], 2, 3),
    (6, list(DIGITS) + PUNCT[:6], 2, 3),
    (7, PUNCT[6:], 2, 3),
    (10, LATIN_UPPER, 3, 3),
    (11, LATIN_LOWER, 3, 3),
]

CELL_H = 22.0          # printed cell height, mm (from the scan)
TOP_MM = 28.0          # grid top on this print (measured)
BASE_FRAC = 0.72


def load_map(path):
    """Read the sidecar map written by make_specimen.py."""
    with open(path, encoding="utf-8") as fh:
        m = json.load(fh)
    pages = [(int(p["page"]), list(p["chars"]), int(p.get("per_row", 2)),
              int(p.get("practice", 3)))
             for p in m.get("pages", []) if p.get("kind", "glyphs") == "glyphs"]
    geom = {k: float(m[k]) for k in ("page_w", "margin", "cell_h", "gap", "top")
            if k in m}
    return pages, geom


def page_blobs(img, min_area=40):
    """Labelled ink components of the page: list of dicts."""
    m = ink_mask(img)
    lab, n = label(m)
    out = []
    for i in range(1, n + 1):
        sel = lab == i
        area = int(sel.sum())
        if area < min_area:
            continue
        ys, xs = np.nonzero(sel)
        out.append({
            "id": i,
            "area": area,
            "cx": float(xs.mean()),
            "cy": float(ys.mean()),
            "x0": int(xs.min()), "x1": int(xs.max()),
            "y0": int(ys.min()), "y1": int(ys.max()),
        })
    return out, lab


def group_rows(blobs, px_mm, tol_mm=9.0, y_lo=24.0, y_hi=252.0, x_lo=24.0):
    """Group blobs into text rows; returns list of (row_blobs, baseline_px)."""
    sel = [b for b in blobs
           if y_lo * px_mm < b["cy"] < y_hi * px_mm and b["cx"] > x_lo * px_mm]
    sel.sort(key=lambda b: b["cy"])
    rows = []
    for b in sel:
        for r in rows:
            if abs(r["cy"] - b["cy"]) < tol_mm * px_mm:
                r["items"].append(b)
                r["cy"] = sum(i["cy"] for i in r["items"]) / len(r["items"])
                break
        else:
            rows.append({"cy": b["cy"], "items": [b]})
    rows.sort(key=lambda r: r["cy"])
    for r in rows:
        bottoms = sorted(b["y1"] for b in r["items"])
        tops = sorted(b["y0"] for b in r["items"])
        r["baseline"] = bottoms[len(bottoms) // 2]
        r["top"] = tops[len(tops) // 2]
    # fit a regular lattice: rows that hold only dots or dashes give a poor
    # baseline on their own, but the pitch is the same for the whole page
    if len(rows) >= 2:
        diffs = sorted(rows[i + 1]["baseline"] - rows[i]["baseline"]
                       for i in range(len(rows) - 1))
        pitch = diffs[len(diffs) // 2]
        offs = sorted(rows[i]["baseline"] - i * pitch for i in range(len(rows)))
        b0 = offs[len(offs) // 2]
        for i, r in enumerate(rows):
            r["baseline"] = b0 + i * pitch
            r["pitch"] = pitch
    return rows


def dots_and_strokes(lab, ids, x0, y0, x1, y1, px_mm, baseline_px, eps_mm=0.06,
                     cell_w_mm=None):
    """Strokes of the given components, in mm relative to (x0, baseline)."""
    h, w = lab.shape
    x0 = max(0, x0); y0 = max(0, y0)
    x1 = min(w, x1); y1 = min(h, y1)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return []
    sub = lab[y0:y1, x0:x1]
    keep = np.isin(sub, list(ids))
    if keep.sum() < 12:
        return []
    # split dots from the rest
    dots, big = [], np.zeros_like(keep)
    for i in ids:
        sel = keep & (sub == i)
        area = int(sel.sum())
        if area == 0:
            continue
        ys, xs = np.nonzero(sel)
        bw = (xs.max() - xs.min() + 1) / px_mm
        bh = (ys.max() - ys.min() + 1) / px_mm
        fill = area / max(1.0, (xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1))
        roundish = 0.25 <= bw <= 1.2 and 0.25 <= bh <= 1.2 and abs(bw - bh) < 0.5
        if area < 400 and roundish and fill > 0.5:
            dots.append(((xs.mean() + x0) / px_mm, (ys.mean() + y0) / px_mm, bw, bh))
        else:
            big |= sel
    strokes = []
    base_mm = baseline_px / px_mm
    if big.any():
        for pl in strokes_from_mask(big, px_mm, eps_mm=eps_mm, min_len_mm=0.4,
                                    smooth=1, dilate_px=1):
            strokes.append([(px, base_mm - (py + y0 / px_mm)) for px, py in pl])
    for cx_mm, cy_mm, bw, bh in dots:
        r = max(0.22, min(0.45, 0.25 * (bw + bh)))
        n = 9
        cx_rel = cx_mm - x0 / px_mm
        circ = [(cx_rel + r * math.cos(2 * math.pi * i / n),
                 cy_mm + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]
        strokes.append([(px, base_mm - py) for px, py in circ])
    if cell_w_mm:
        clipped = []
        for pl in strokes:
            pl = [(min(max(px, 0.0), cell_w_mm), py) for px, py in pl]
            clipped.append(pl)
        strokes = clipped
    return strokes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("out")
    ap.add_argument("--dpi", type=int, default=400)
    ap.add_argument("--qa", default="", help="directory for QA crops")
    ap.add_argument("--pages", default="", help="comma separated page numbers")
    ap.add_argument("--map", default="", help="sidecar *.map.json from make_specimen")
    args = ap.parse_args()

    global MARGIN, TEXT_W, PAGES
    if args.map:
        PAGES, geom = load_map(args.map)
        MARGIN = geom.get("margin", MARGIN)
        TEXT_W = geom.get("page_w", 210.0) - 2 * MARGIN
        print(f"map: {len(PAGES)} pages, margin {MARGIN}, "
              f"cell {geom.get('cell_w', '?')}x{geom.get('cell_h', '?')}")

    dpi = args.dpi
    px_mm = dpi / MM
    want = {int(p) for p in args.pages.split(",")} if args.pages else None

    glyphs = {}
    report = []
    if args.qa:
        os.makedirs(args.qa, exist_ok=True)

    with pymupdf.open(args.pdf) as doc:
        for page_no, chars, per_row, practice in PAGES:
            if want and page_no not in want:
                continue
            if page_no < 1 or page_no - 1 >= len(doc):
                print(f"page {page_no}: missing in scan ({len(doc)} pages), skipping")
                for ch in chars:
                    if len(ch) == 1:
                        glyphs[ch] = []
                    report.append((ch, 0, 0, 0, 0, 0))
                continue
            page = doc[page_no - 1]
            img = warp_to_template(page, dpi)
            blobs, lab = page_blobs(img)
            rows = group_rows(blobs, px_mm)
            need = (len(chars) + per_row - 1) // per_row
            print(f"page {page_no}: {len(chars)} chars, {len(rows)} rows (need {need})")
            if len(rows) != need:
                print("  !! row count mismatch, check the page")
            block_w = TEXT_W / per_row
            cell_w = block_w / (practice + 1)

            for idx, ch in enumerate(chars):
                row_i, col = divmod(idx, per_row)
                if row_i >= len(rows):
                    glyphs[ch] = []
                    report.append((ch, 0, 0, 0, 0, 0))
                    continue
                row = rows[row_i]
                baseline = row["baseline"]
                best, best_score = [], 0.0
                copies = []
                for j in range(practice):
                    cell_x0 = (MARGIN + col * block_w + (j + 1) * cell_w) * px_mm
                    cell_x1 = cell_x0 + cell_w * px_mm
                    pad = 0.4 * px_mm
                    ids = [b["id"] for b in row["items"]
                           if cell_x0 - pad <= b["cx"] <= cell_x1 + pad]
                    if not ids:
                        continue
                    y0 = int(baseline - 16 * px_mm)
                    y1 = int(baseline + 8 * px_mm)
                    strokes = dots_and_strokes(lab, ids, int(cell_x0), y0, int(cell_x1),
                                               y1, px_mm, baseline, cell_w_mm=cell_w)
                    score = sum(sum(math.dist(p[i], p[i + 1]) for i in range(len(p) - 1))
                                for p in strokes)
                    copies.append((score, strokes))
                if copies:
                    top = max(c[0] for c in copies)
                    # prefer a complete copy that is not shredded into fragments
                    good = [c for c in copies if c[0] >= 0.85 * top]
                    best = min(good, key=lambda c: (len(c[1]), -c[0]))[1]
                if len(ch) == 1:
                    glyphs[ch] = best
                xs = [p[0] for pl in best for p in pl]
                ys = [p[1] for pl in best for p in pl]
                if xs:
                    w_mm = max(xs) - min(xs)
                    h_mm = max(ys) - min(ys)
                    report.append((ch, len(best), w_mm, h_mm, min(ys), max(ys)))
                else:
                    report.append((ch, 0, 0, 0, 0, 0))

            if args.qa:
                img.resize((img.width // 3, img.height // 3)).save(
                    os.path.join(args.qa, f"page{page_no:02d}.png"))

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(glyphs, fh, ensure_ascii=False)
    print("\nch  strokes   w      h     ymin    ymax")
    bad = 0
    for ch, n, w, h, y0, y1 in report:
        flag = "" if n else "   <-- EMPTY"
        if not n:
            bad += 1
        print(f"{ch!r:6} {n:3d} {w:6.2f} {h:6.2f} {y0:7.2f} {y1:7.2f}{flag}")
    print(f"\nwritten {args.out}: {len([g for g in glyphs.values() if g])} glyphs "
          f"of {len(glyphs)}, empty: {bad}")


if __name__ == "__main__":
    main()
