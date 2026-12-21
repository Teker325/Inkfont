"""Small PDF helpers executed by the app's bundled Python runtime.

The packaged Inkfont.exe does not import PyMuPDF into the UI process; previews,
image packing and page counts go through this helper with ``runtime\\python.exe``.
"""

from __future__ import annotations

import argparse
import os
import sys


def _pymupdf():
    try:
        import pymupdf  # type: ignore
    except Exception as exc:  # pragma: no cover - packaging diagnostic
        print(f"PyMuPDF недоступен: {exc}", file=sys.stderr)
        raise SystemExit(2)
    return pymupdf


def cmd_count(args) -> int:
    pymupdf = _pymupdf()
    doc = pymupdf.open(args.pdf)
    try:
        print(len(doc))
    finally:
        doc.close()
    return 0


def cmd_preview(args) -> int:
    pymupdf = _pymupdf()
    os.makedirs(args.out, exist_ok=True)
    doc = pymupdf.open(args.pdf)
    try:
        limit = min(len(doc), max(1, args.max))
        for i in range(limit):
            pix = doc[i].get_pixmap(dpi=max(30, min(300, args.dpi)), alpha=False)
            pix.save(os.path.join(args.out, f"page_{i + 1:02d}.png"))
        print(f"preview: {limit} of {len(doc)} pages")
    finally:
        doc.close()
    return 0


def cmd_images(args) -> int:
    pymupdf = _pymupdf()
    doc = pymupdf.open()
    try:
        for path in args.images:
            if not os.path.isfile(path):
                print(f"нет файла: {path}", file=sys.stderr)
                return 2
            page = doc.new_page(width=595.28, height=841.89)  # A4, points
            page.insert_image(page.rect, filename=path, keep_proportion=True)
        doc.save(args.pdf, deflate=True, garbage=3)
        print(f"images: {len(args.images)} -> {args.pdf}")
    finally:
        doc.close()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Inkfont PDF helper")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("count")
    p.add_argument("pdf")
    p.set_defaults(func=cmd_count)

    p = sub.add_parser("preview")
    p.add_argument("pdf")
    p.add_argument("out")
    p.add_argument("--dpi", type=int, default=90)
    p.add_argument("--max", type=int, default=20)
    p.set_defaults(func=cmd_preview)

    p = sub.add_parser("images")
    p.add_argument("pdf")
    p.add_argument("images", nargs="+")
    p.set_defaults(func=cmd_images)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
