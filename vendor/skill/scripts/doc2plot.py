"""DOCX/PDF -> plotted sheets: pen-ordered strokes, chained, SVG + G-code + PDF/PNG.

Why not just ``doc2pen.py``: that one lifts the pen ~5.5 times per letter (every
stroke of a glyph is a separate path, and the letter-to-letter link is emitted as
its own path *after* the letter).  On a real sheet that is ~10 000 lifts and the
plotter writes "like a sewing machine".  This wrapper keeps doc2pen's layout but

* orders the strokes inside a letter greedily (nearest free end, either direction),
* emits the link *before* the letter it enters, so it is the pen's entrance,
* merges paths whose ends are closer than ``--bridge`` into one continuous stroke,
* never links two capitals (``МЧС``, ``ПРУ``) - a capital is written separately,
  while a capital still flows into the following lowercase letter,
* re-applies the per-letter spacing from the font (``build_scan_font.SPACING``),
  because ``doc2pen.Font._tighten`` forces every lowercase advance to "ink + 30".

Everything else is doc2pen's: sheet 203 x 282 mm, 35 lines with 7.92 mm pitch,
x-height 4 mm, hyphenation, per-line jitter (deterministic, hash based).

    python doc2plot.py "документ.docx" --font out/Hand.svg --out out/pages
    python doc2plot.py doc.docx --font out/Hand.svg --out out/pages --skip-title
    python doc2plot.py doc.docx --font out/Hand.svg --out out/pages --pages 2
    python doc2plot.py doc.docx --out out/pages --feed 8000 --no-pdf --png-dpi 0
"""

import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import doc2pen as D          # noqa: E402  (same folder)
import pen_paths as P        # noqa: E402

NUMBERED = re.compile(r"^\d+[.)]\s")


def strip_title(blocks, marker):
    """Drop everything before the first paragraph matching ``marker``."""
    if not marker:
        return blocks
    for i, b in enumerate(blocks):
        if re.search(marker, b.text):
            print(f"title dropped: {i} paragraph(s), body starts with "
                  f"{b.text[:60]!r}")
            return blocks[i:]
    print("!! title marker not found, whole document kept")
    return blocks


def indent_numbered(blocks):
    out = []
    for b in blocks:
        if NUMBERED.match(b.text):
            out.append(D.Block(b.kind, "  " + b.text, bold=b.bold, size=1.0,
                               bullet=b.bullet))
        else:
            out.append(b)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="DOCX or PDF")
    ap.add_argument("--font", required=True, help="single-line SVG font")
    ap.add_argument("--out", required=True, help="output folder")
    ap.add_argument("--pages", default="", help="comma separated sheet numbers")
    ap.add_argument("--x-height", type=float, default=4.0, help="mm")
    ap.add_argument("--para-gap", type=int, default=0,
                    help="empty lines between paragraphs (0 = fill sheets)")
    ap.add_argument("--indent-numbered", action="store_true",
                    help="indent lines like '1)' or '2.' by two characters")
    ap.add_argument("--skip-title", action="store_true",
                    help="drop the title block: text before the first '1. ...'")
    ap.add_argument("--title-marker", default=r"^\s*1\.\s",
                    help="what counts as the first body paragraph")
    ap.add_argument("--conn-steps", type=int, default=6,
                    help="points in a letter-to-letter link (doc2pen: 12)")
    ap.add_argument("--bridge", type=float, default=0.45,
                    help="merge strokes whose ends are closer than this, mm")
    ap.add_argument("--connect-capitals", action="store_true",
                    help="also link capital to capital (МЧС) - normally off")
    ap.add_argument("--feed", type=int, default=5000, help="XY feed, mm/min")
    ap.add_argument("--pdf", action="store_true", default=True)
    ap.add_argument("--no-pdf", dest="pdf", action="store_false")
    ap.add_argument("--png-dpi", type=int, default=120, help="0 = no preview")
    args = ap.parse_args()

    D.PARA_GAP_LINES = args.para_gap
    font = D.Font(args.font)
    try:
        from build_scan_font import SPACING
        for ch, k in SPACING.items():
            g = font.glyphs.get(ch)
            if g is not None:
                g.adv *= k
    except Exception as exc:                       # noqa: BLE001
        print("spacing table not applied:", exc)

    blocks = (D.read_docx(args.src) if args.src.lower().endswith(".docx")
              else D.read_pdf(args.src))
    if args.skip_title:
        blocks = strip_title(blocks, args.title_marker)
    if args.indent_numbered:
        blocks = indent_numbered(blocks)

    lay = D.Layout(font, args.x_height, jitter=0.1)
    for b in blocks:
        lay.add_block(b)
        lay.gap_pending = 0
    pages = lay.finish()
    xh = font.x_height_units() * lay.s

    os.makedirs(args.out, exist_ok=True)
    want = {int(p) for p in args.pages.split(",")} if args.pages else None
    for i, page in enumerate(pages, start=1):
        if want and i not in want:
            continue
        raw = P.page_paths_ordered(font, page, lay.s, xh, join=True,
                                   conn_steps=args.conn_steps,
                                   connect_capitals=args.connect_capitals)
        paths = P.chain(raw, args.bridge)
        s0, p0, ink0 = P.stats(raw)
        s1, p1, ink1 = P.stats(paths)
        svg_path = os.path.join(args.out, f"page_{i:02d}.svg")
        open(svg_path, "w", encoding="utf-8").write(D.svg_page(paths))
        open(os.path.join(args.out, f"page_{i:02d}.gcode"), "w",
             encoding="utf-8").write(D.gcode_page(paths, feed_xy=args.feed))
        if args.pdf or args.png_dpi:
            try:
                import pymupdf
                doc = pymupdf.open(svg_path)
                if args.pdf:
                    doc.save(os.path.join(args.out, f"page_{i:02d}.pdf"))
                if args.png_dpi:
                    doc[0].get_pixmap(dpi=args.png_dpi).save(
                        os.path.join(args.out, f"page_{i:02d}.png"))
                doc.close()
            except Exception as exc:              # noqa: BLE001
                print(f"  (pdf/png for sheet {i} skipped: {exc})")
        print(f"sheet {i}: strokes {s0} -> {s1}, nodes {p0} -> {p1}, "
              f"ink {ink0:.0f} -> {ink1:.0f} mm, "
              f"{len([l for l in page if l['runs']])} text lines")
    print(f"pages total: {len(pages)}, scale {lay.s:.5f}, "
          f"x-height {xh:.3f} mm")


if __name__ == "__main__":
    main()
