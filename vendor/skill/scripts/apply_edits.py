"""Apply an edited glyph sheet back to the font, then rebuild TTF and variants.

    python apply_edits.py out/Nikita4_editable.svg
    python apply_edits.py out/Nikita4_editable_edited.svg --out out/Nikita4.svg

Steps:
  1. ``import_sheet.py`` with the exact geometry the sheet was drawn with;
  2. header fix-up, because the importer hardcodes family "Hand", x-height 468
     and a 45-unit side bearing - here the family name and a 68-unit bearing are
     restored and the x-height is measured from the imported glyphs;
  3. TTF and the 5-variant file are regenerated from the result.
"""

import argparse
import os
import re
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = HERE
IMPORT_SHEET = os.path.join(SKILL, "import_sheet.py")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from render_font import parse  # noqa: E402

from make_glyph_sheet import geometry as sheet_geometry  # noqa: E402

_G = sheet_geometry()
CELL = f"{_G['cell_w']:g}x{_G['cell_h']:g}"
ORIGIN = f"{_G['x0']:.2f},{_G['y0']:g}"
BASE = f"{_G['base']:g}"
K = f"{_G['k']:g}"
DEFAULT_FAMILY = "Hand"
LB_TARGET = 68.0      # side bearing used by build_scan_font / doc2plot
LB_IMPORT = 45.0      # side bearing hardcoded in import_sheet.py

CYR_LOWER = {chr(c) for c in range(0x0430, 0x0450)} | {chr(0x0451)}
DESC = {chr(c) for c in (0x0440, 0x0443, 0x0444, 0x0446, 0x0449, 0x0434, 0x0437)}
TALL = {chr(c) for c in (0x0431, 0x0432, 0x0451, 0x0439)}

# quote marks are easy to drag below the baseline by accident; they are allowed
# to sit low (that is the writer's „ " style) but never under the line
QUOTES = {chr(c) for c in (0x0022, 0x0027, 0x2018, 0x2019, 0x201C, 0x201D, 0x201E,
                           0x201A, 0x00AB, 0x00BB)}
MIN_QUOTE_Y = -20.0


def clamp_quotes(path):
    """Lift quote glyphs that ended up below the baseline.  Returns fixed chars."""
    import re as _re

    from lxml import etree
    root = etree.parse(path).getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    font = root.find(".//s:font", ns)
    num = _re.compile(r"[-+]?\d*\.?\d+")
    fixed = []
    for el in font:
        if etree.QName(el).localname != "glyph":
            continue
        ch = el.get("unicode")
        d = el.get("d") or ""
        if not ch or len(ch) != 1 or ch not in QUOTES or not d:
            continue
        vals = [float(v) for v in num.findall(d)]
        if len(vals) < 4:
            continue
        ymin = min(vals[1::2])
        if ymin >= MIN_QUOTE_Y:
            continue
        dy = -ymin
        idx = {"i": 0}

        def repl(m):
            v = float(m.group(0))
            i = idx["i"]
            idx["i"] += 1
            return f"{v + dy:.1f}" if i % 2 else f"{v:.1f}"

        el.set("d", num.sub(repl, d))
        fixed.append(ch)
    if fixed:
        etree.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return fixed


def ensure_nbsp(path):
    """The importer drops glyphs with an empty path, which removes NBSP."""
    text = open(path, encoding="utf-8").read()
    if 'unicode="&#160;"' in text or "uni00A0" in text:
        return False
    m = re.search(r'<glyph unicode=" " glyph-name="space" horiz-adv-x="([\d.]+)"/>', text)
    if not m:
        return False
    adv = m.group(1)
    text = text.replace(
        m.group(0),
        m.group(0) + f'\n<glyph unicode="&#160;" glyph-name="uni00A0" horiz-adv-x="{adv}"/>')
    open(path, "w", encoding="utf-8").write(text)
    return True


def tune_spacing(path):
    """Hand-tuned advances from build_scan_font: ch/soft-sign 1.2x, g 1.6x, comma tucked."""
    import re as _re

    from lxml import etree
    try:
        from build_scan_font import SPACING, TUCK
    except Exception:
        return {}
    root = etree.parse(path).getroot()
    font = root.find(".//s:font", {"s": "http://www.w3.org/2000/svg"})
    num = _re.compile(r"[-+]?\d*\.?\d+")
    changed = {}
    for el in font:
        if etree.QName(el).localname != "glyph":
            continue
        ch = el.get("unicode")
        if not ch or len(ch) != 1:
            continue
        if ch in SPACING:
            adv = float(el.get("horiz-adv-x") or 500) * SPACING[ch]
            el.set("horiz-adv-x", f"{adv:.1f}")
            changed[ch] = f"adv {adv:.0f}"
        if ch in TUCK:
            d = el.get("d") or ""
            idx = {"i": 0}

            def repl(m):
                v = float(m.group(0))
                i = idx["i"]
                idx["i"] += 1
                return f"{v - TUCK[ch]:.1f}" if i % 2 == 0 else f"{v:.1f}"

            el.set("d", num.sub(repl, d))
            changed[ch] = changed.get(ch, "") + f" tuck {-TUCK[ch]:.0f}"
    if changed:
        etree.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sheet")
    ap.add_argument("--old", default=os.path.join(HERE, "out", "Nikita4.svg"),
                    help="fallback font for glyphs missing on the sheet")
    ap.add_argument("--out", default=os.path.join(HERE, "out", "Nikita4.svg"))
    ap.add_argument("--family", default=DEFAULT_FAMILY, help="font family name")
    ap.add_argument("--simplify", type=float, default=12.0,
                    help="node-thinning tolerance in font units (0 = off); the "
                         "sheet import brings dense geometry back")
    args = ap.parse_args()
    family = args.family

    raw = args.out + ".imported.svg"
    cmd = [sys.executable, IMPORT_SHEET, args.sheet, "--old", args.old,
           "--out", raw, "--cell", CELL, "--origin", ORIGIN, "--base", BASE,
           "--k", K]
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)

    text = open(raw, encoding="utf-8").read()
    glyphs, cap, _ = parse(raw)
    bodies = []
    for ch, (polys, adv) in glyphs.items():
        if ch in CYR_LOWER and ch not in TALL and ch not in DESC and polys:
            ys = [p[1] for pl in polys for p in pl]
            if max(ys) - min(ys) > 50:
                bodies.append(max(ys) - min(ys))
    xh = statistics.median(bodies) if bodies else 468.0

    text = text.replace('<font id="Hand"', f'<font id="{family}"')
    text = text.replace('font-family="Hand"', f'font-family="{family}"')
    text = re.sub(r'x-height="[\d.]+"', f'x-height="{xh:.0f}"', text, count=1)

    # the importer recomputes advances as width + 2*45; restore the real bearing
    def bump(m):
        adv = float(m.group(1)) + 2 * (LB_TARGET - LB_IMPORT)
        return f'horiz-adv-x="{adv:.1f}"'

    text = re.sub(r'horiz-adv-x="([\d.]+)"/>', lambda m: bump(m) + "/>", text)
    open(args.out, "w", encoding="utf-8").write(text)
    fixed = clamp_quotes(args.out)
    nbsp = ensure_nbsp(args.out)
    spaced = tune_spacing(args.out)
    print(f"patched {args.out}: family «{family}», x-height {xh:.0f}, "
          f"side bearing {LB_TARGET:.0f}"
          + (f"; quotes lifted to the line: {''.join(fixed)}" if fixed else "")
          + ("; NBSP restored" if nbsp else "")
          + (f"; spacing: {spaced}" if spaced else ""))

    out_dir = os.path.dirname(os.path.abspath(args.out))
    stem = os.path.splitext(os.path.basename(args.out))[0]
    if args.simplify > 0:
        subprocess.run([sys.executable, os.path.join(HERE, "simplify_font.py"),
                        args.out, "--out", args.out, "--eps", str(args.simplify)],
                       check=True)
    # dots back on the baseline + fragments merged (fewer pen lifts)
    subprocess.run([sys.executable, os.path.join(HERE, "fix_glyphs.py"),
                    args.out, "--out", args.out], check=True)
    ttf = os.path.join(out_dir, stem + ".ttf")
    var = os.path.join(out_dir, stem + ".variants.json")
    subprocess.run([sys.executable, os.path.join(HERE, "make_ttf.py"), args.out,
                    "--out", ttf, "--pen-mm", "0.45", "--name", family], check=True)
    subprocess.run([sys.executable, os.path.join(SKILL, "make_variants.py"),
                    args.out, var], check=True)
    print("rebuilt:", os.path.basename(ttf), os.path.basename(var))


if __name__ == "__main__":
    main()
