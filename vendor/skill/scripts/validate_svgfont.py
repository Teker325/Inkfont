"""Validate an SVG font the way Inkscape's Hershey Text 3 extension reads it."""

import argparse
import re
import sys

from lxml import etree

NS = {"s": "http://www.w3.org/2000/svg"}
NUM = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")
CMD = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]")


def parse_font(path):
    root = etree.parse(path).getroot()
    font = root.find(".//s:font", NS)
    if font is None:
        raise SystemExit("no <font> element")
    face = font.find("s:font-face", NS)
    digest = {
        "font_id": font.get("id"),
        "font_family": face.get("font-family") if face is not None else None,
        "units_per_em": float(face.get("units-per-em") or 1000) if face is not None else 1000.0,
        "ascent": float(face.get("ascent")) if face is not None and face.get("ascent") else None,
        "descent": float(face.get("descent")) if face is not None and face.get("descent") else None,
        "glyphs": {},
    }
    for el in font:
        tag = etree.QName(el).localname
        if tag == "glyph":
            u = el.get("unicode")
            if not u:
                continue
            if u in digest["glyphs"]:
                continue
            adv = el.get("horiz-adv-x")
            digest["glyphs"][u] = {
                "d": el.get("d"),
                "adv": float(adv) if adv is not None else float(font.get("horiz-adv-x") or 500),
                "name": el.get("glyph-name"),
            }
        elif tag == "missing-glyph":
            digest["missing"] = {"d": el.get("d"), "adv": float(el.get("horiz-adv-x") or 500)}
    return digest


def check(path, expect_chars=None):
    d = parse_font(path)
    problems = []
    if not d["font_family"]:
        problems.append("font-face has no font-family")
    if not d["glyphs"]:
        problems.append("no glyphs")
    for u, g in d["glyphs"].items():
        if len(u) != 1:
            problems.append(f"multi-char unicode {u!r}")
        if g["adv"] <= 0:
            problems.append(f"non-positive advance for U+{ord(u):04X} ({g['adv']})")
        if g["d"]:
            if not g["d"].lstrip().startswith(("M", "m")):
                problems.append(f"path does not start with M: U+{ord(u):04X}")
            leftover = CMD.sub("", g["d"])
            leftover = NUM.sub("", leftover).strip()
            if leftover:
                problems.append(f"junk in path U+{ord(u):04X}: {leftover[:20]!r}")
            if "nan" in g["d"].lower() or "inf" in g["d"].lower():
                problems.append(f"nan/inf in path U+{ord(u):04X}")
        elif u not in (" ", "\xa0"):
            problems.append(f"empty path for U+{ord(u):04X} {u!r}")
    if expect_chars:
        missing = [c for c in expect_chars if c not in d["glyphs"]]
        if missing:
            problems.append("missing chars: " + "".join(missing))
    return d, problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("font")
    ap.add_argument("--expect", default="")
    args = ap.parse_args()
    d, problems = check(args.font, args.expect)
    print(f"family={d['font_family']!r} id={d['font_id']!r} upem={d['units_per_em']} "
          f"ascent={d['ascent']} descent={d['descent']} glyphs={len(d['glyphs'])}")
    chars = "".join(sorted(d["glyphs"]))
    print("chars:", chars)
    if problems:
        print(f"PROBLEMS ({len(problems)}):")
        for p in problems[:40]:
            print(" -", p)
        sys.exit(1)
    print("OK: font is structurally valid for Hershey Text")


if __name__ == "__main__":
    main()
