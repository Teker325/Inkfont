"""Unit tests for the Inkfont font model (works with or without personal samples)."""

import math
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import fontcore  # noqa: E402

SAMPLE = os.path.join(ROOT, "samples", "personal", "Zahar.svg")
PUBLIC = os.path.join(ROOT, "assets", "fonts", "HersheySans.svg")


def _synthetic_cyrillic_font() -> fontcore.Font:
    """Build a self-contained Cyrillic+Latin test font when personal samples are absent."""
    f = fontcore.Font(family="SyntheticHand", cap_height=662.0, x_height=460.0)
    f.glyphs[" "] = fontcore.Glyph(" ", "space", 360.0, [])
    for idx, ch in enumerate(fontcore.UPPER):
        pts = [(40.0, 0.0), (180.0, 660.0), (320.0, 0.0), (90.0, 260.0 + (idx % 3)), (270.0, 260.0)]
        f.glyphs[ch] = fontcore.Glyph(ch, f"uni{ord(ch):04X}", 420.0, [fontcore.SubPath(pts, False)])
    for idx, ch in enumerate(fontcore.LOWER):
        if ch in fontcore.DESCENDERS:
            pts = [(40.0, -240.0), (40.0, 0.0), (40.0, 450.0), (220.0, 450.0), (220.0, 20.0), (40.0, 0.0)]
        elif ch in fontcore.TALL:
            pts = [(40.0, 0.0), (40.0, 650.0), (200.0, 440.0), (210.0, 0.0), (40.0, 0.0)]
        else:
            pts = [(40.0, 0.0), (40.0, 450.0), (130.0, 455.0 + (idx % 5)), (220.0, 450.0), (220.0, 0.0), (40.0, 0.0)]
        # Add intermediate collinear points so RDP simplify has nodes to remove
        dense = []
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            for k in range(4):
                t = k / 4.0
                dense.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        dense.append(pts[-1])
        f.glyphs[ch] = fontcore.Glyph(ch, f"uni{ord(ch):04X}", 340.0, [fontcore.SubPath(dense, False)])
    for ch in "0123456789.,!?-":
        f.glyphs[ch] = fontcore.Glyph(ch, f"uni{ord(ch):04X}", 300.0, [fontcore.SubPath([(30.0, 0.0), (150.0, 450.0)])])
    return f


def load_test_font() -> fontcore.Font:
    if os.path.isfile(SAMPLE):
        return fontcore.load_font(SAMPLE)
    return _synthetic_cyrillic_font()


class FontCoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.font = load_test_font()

    def test_parse_metrics(self):
        self.assertGreater(len(self.font.glyphs), 75)
        self.assertEqual(round(self.font.cap_height), 662)
        self.assertIn("А", self.font.glyphs)
        self.assertIn("ё", self.font.glyphs)
        m = fontcore.measure(self.font)
        self.assertGreater(m["cap_measured"], 500)
        self.assertGreater(m["x_measured"], 300)

    def test_roundtrip_is_lossless(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "font.svg")
            fontcore.save_font(self.font, path)
            again = fontcore.load_font(path)
        self.assertEqual(set(self.font.glyphs), set(again.glyphs))
        for ch, glyph in self.font.glyphs.items():
            self.assertAlmostEqual(glyph.advance, again.glyphs[ch].advance, places=2)
            self.assertEqual(fontcore.glyph_path_d(glyph),
                             fontcore.glyph_path_d(again.glyphs[ch]))

    def test_compact_arc_flags_parsing(self):
        sps, had_curves = fontcore.parse_path("M10,20 a25,25-30 0150-25 l10,0 z")
        self.assertTrue(had_curves)
        self.assertEqual(len(sps), 1)
        self.assertTrue(sps[0].closed)
        self.assertGreater(sps[0].length(), 50.0)

    def test_validation_shape_and_missing_glyph_after_touch(self):
        report = fontcore.validate(self.font)
        for key in ("ok", "score", "items", "counts", "stats", "metrics", "missing"):
            self.assertIn(key, report)
        self.assertGreaterEqual(report["score"], 0)
        self.assertLessEqual(report["score"], 100)

        f = fontcore.Font(family="BoxTest")
        sps, _ = fontcore.parse_path("M 40 0 L 460 0 L 460 660 L 40 660 L 40 0")
        f.glyphs["А"] = fontcore.Glyph("А", "uni0410", 500, sps, raw_d="M 40 0 L 460 0 L 460 660 L 40 660 L 40 0")
        f.glyphs["А"].touch()
        rep2 = fontcore.validate(f)
        self.assertIn("missing-glyph", [it["code"] for it in rep2["items"]])

    def test_proof_svg_and_edge_cases(self):
        result = fontcore.proof_svg(self.font, "Привет, это проба пера! 123", page=1)
        self.assertIn("pages", result)
        self.assertEqual(result["pages"], 1)
        self.assertNotIn("nan", result["svg"].lower())
        ET.fromstring(result["svg"])

        # Exact 23 lines on a 23-line sheet must not spawn a blank page 2
        exact = "\n".join(["Привет"] * 23)
        res23 = fontcore.proof_svg(self.font, exact, lines=23)
        self.assertEqual(res23["pages"], 1)

        # pitch_mm=0 must not raise ZeroDivisionError
        res_zero = fontcore.proof_svg(self.font, "Тест", pitch_mm=0)
        ET.fromstring(res_zero["svg"])

        # XML entities crossing the 90-char missing summary truncation boundary
        tiny = fontcore.Font(family="Tiny")
        tiny.glyphs["А"] = fontcore.Glyph("А", "uni0410", 500, [fontcore.SubPath([(0, 0), (100, 100)])])
        missing_str = "".join(chr(c) for c in range(33, 60)) + '<>&"' + "BCDEFGHIJKLMNOPQRSTUVWXYZ"
        res_xml = fontcore.proof_svg(tiny, missing_str)
        ET.fromstring(res_xml["svg"])

    def test_proof_space_breaks_join(self):
        joined = fontcore.proof_svg(self.font, "оооооо", connections=True)
        spaced = fontcore.proof_svg(self.font, "ооо ооо", connections=True)
        self.assertEqual(joined["svg"].count('class="join"') - 1,
                         spaced["svg"].count('class="join"'))
        doubly = fontcore.proof_svg(self.font, "оо оо оо", connections=True)
        self.assertEqual(doubly["svg"].count('class="join"'), 3)

    def test_alphabet_svg_loses_zero_glyphs(self):
        public_font = fontcore.load_font(PUBLIC)
        single = [g for g in public_font.sorted_glyphs() if len(g.char) == 1]
        pages = fontcore.alphabet_svgs(public_font)
        self.assertGreaterEqual(len(pages), 2)
        for pg in pages:
            ET.fromstring(pg)
        rendered_cells = sum(pg.count('stroke="#e3e7ee"') for pg in pages)
        self.assertEqual(rendered_cells, len(single))

    def test_preview_svg(self):
        svg = fontcore.preview_svg(self.font)
        ET.fromstring(svg)
        self.assertIn("<path", svg)

    def test_simplify_reduces_nodes(self):
        font = load_test_font()
        before = font.stats()["nodes"]
        result = fontcore.simplify_font(font, 12.0)
        self.assertLess(result["nodes_after"], before)
        self.assertGreaterEqual(result["saved"], 10)
        fontcore.validate(font)

    def test_align_and_normalize_without_descender_break(self):
        font = load_test_font()
        # Add an explicit descender stroke crossing y=0 smoothly (-2, 0, +2)
        font.glyphs["р"] = fontcore.Glyph(
            "р", "uni0440", 360.0,
            [fontcore.SubPath([(40.0, -250.0), (40.0, -2.0), (40.0, 0.0), (40.0, 2.0), (40.0, 440.0), (200.0, 220.0), (40.0, 0.0)], False)],
        )
        self.assertGreaterEqual(fontcore.align_uppercase(font)["changed"], 0)
        changed = fontcore.normalize_lowercase(font)["changed"]
        self.assertGreater(changed, 20)
        # Check continuity at y=0: the segment (-2 -> 0 -> +2) must stay right near 0
        p_pts = font.glyphs["р"].subpaths[0].points
        self.assertAlmostEqual(p_pts[2][1], 0.0, places=3)
        self.assertLess(abs(p_pts[3][1] - p_pts[1][1]), 15.0)
        report = fontcore.validate(font)
        self.assertEqual(report["counts"]["errors"], 0)

    def test_anchor_exit_on_right_side(self):
        font = load_test_font()
        if "р" in font.glyphs:
            g = font.glyphs["р"]
            b = g.bbox()
            ex = fontcore.exit_point(g, x_height=font.x_height)
            self.assertIsNotNone(ex)
            cov = (ex[0] - b[0]) / max(1.0, b[2] - b[0])
            self.assertGreaterEqual(cov, 0.55)

    def test_fix_strokes(self):
        font = load_test_font()
        result = fontcore.fix_glyphs_op(font, 22.0)
        self.assertLessEqual(result["strokes_after"], result["strokes_before"])
        fontcore.validate(font)

    def test_fill_dots(self):
        font = fontcore.Font(family="Dots", cap_height=662, x_height=460)
        circle = fontcore.SubPath(
            [(20 + 15 * math.cos(a / 10), 20 + 15 * math.sin(a / 10)) for a in range(0, 63)],
            True,
        )
        font.glyphs["."] = fontcore.Glyph(".", "period", 80, [circle])
        result = fontcore.fill_dots(font)
        self.assertEqual(result["count"], 1)
        self.assertGreater(len(font.glyphs["."].subpaths[0].points), 50)

    def test_public_font_with_curves(self):
        font = fontcore.load_font(PUBLIC)
        self.assertGreater(len(font.glyphs), 100)
        curved = [g for g in font.glyphs.values() if g.had_curves]
        self.assertTrue(curved)
        self.assertTrue(curved[0].raw_d)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "public.svg")
            fontcore.save_font(font, path)
            again = fontcore.load_font(path)
        self.assertEqual(len(font.glyphs), len(again.glyphs))

    def test_zero_length_dot_strokes_and_bad_path_preserved(self):
        svg = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<svg xmlns="http://www.w3.org/2000/svg"><defs>'
            '<font id="DotTest" horiz-adv-x="400">'
            '<font-face font-family="DotTest" units-per-em="1000" cap-height="662" x-height="460"/>'
            '<glyph unicode="." glyph-name="period" d="M 120 0 L 120 0" horiz-adv-x="180"/>'
            '<glyph unicode="!" glyph-name="exclam" d="M 120 140 L 120 640 M 120 0 L 120 0" horiz-adv-x="200"/>'
            '<glyph unicode="?" glyph-name="broken" d="M 10 20 L bogus" horiz-adv-x="300"/>'
            '</font></defs></svg>'
        ).encode("utf-8")
        font = fontcore.parse_font_bytes(svg)
        self.assertFalse(font.glyphs["."].is_empty())
        self.assertEqual(len(font.glyphs["!"].subpaths), 2)
        font.glyphs["."].touch()
        self.assertEqual(fontcore.glyph_path_d(font.glyphs["."]), "M 120 0 L 120 0")
        # fix_glyphs_op must not drop zero-length point-dots as debris
        fontcore.fix_glyphs_op(font, 22.0)
        self.assertEqual(len(font.glyphs["!"].subpaths), 2)
        # Broken path is preserved in raw_d and reported as bad-path in validate()
        self.assertEqual(fontcore.glyph_path_d(font.glyphs["?"]), "M 10 20 L bogus")
        rep = fontcore.validate(font)
        self.assertIn("bad-path", [it["code"] for it in rep["items"]])

    def test_non_finite_parameters_rejected(self):
        font = _synthetic_cyrillic_font()
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                fontcore.recalc_advances(font, bad)
            with self.assertRaises(ValueError):
                fontcore.simplify_font(font, bad)
            with self.assertRaises(ValueError):
                fontcore.fix_glyphs_op(font, bad)
            with self.assertRaises(ValueError):
                fontcore.proof_svg(font, "Тест", x_height_mm=bad)

    def test_er_and_capital_er_anchors(self):
        svg = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<svg xmlns="http://www.w3.org/2000/svg"><defs>'
            '<font id="ErAnchors" horiz-adv-x="500">'
            '<font-face font-family="ErAnchors" units-per-em="1000" cap-height="662" x-height="300"/>'
            '<glyph unicode="Р" glyph-name="Er" d="M 10 100 L 50 0 L 300 500 M 300 200 L 500 400 L 400 600" horiz-adv-x="600"/>'
            '<glyph unicode="р" glyph-name="er" d="M 40 300 L 10 -200 M 40 300 L 220 260 L 210 40 L 270 60" horiz-adv-x="300"/>'
            '</font></defs></svg>'
        ).encode("utf-8")
        font = fontcore.parse_font_bytes(svg)
        self.assertEqual(fontcore.exit_point(font.glyphs["Р"], x_height=300.0), (50.0, 0.0))
        er_in = fontcore.entry_point(font.glyphs["р"], x_height=300.0)
        er_out = fontcore.exit_point(font.glyphs["р"], x_height=300.0)
        self.assertGreaterEqual(er_in[1], 216.0)
        self.assertAlmostEqual(er_out[0], 270.0, places=1)
        self.assertTrue(fontcore._connect_path((0.0, 0.0), (10.0, 1.0), 4.0, 7, prev_ch="Р", cur_ch="а"))

    def test_slant_glyph_and_font(self):
        f = fontcore.Font(family="SlantTest", x_height=400.0)
        f.glyphs["I"] = fontcore.Glyph("I", "I", 300.0, [fontcore.SubPath([(100.0, 0.0), (100.0, 400.0)])])
        f.glyphs["H"] = fontcore.Glyph("H", "H", 400.0, [fontcore.SubPath([(50.0, 0.0), (50.0, 400.0)])])
        # Slant only "I" by +15 deg around pivot_y = 200
        res1 = fontcore.slant_font(f, 15.0, chars=["I"])
        self.assertEqual(res1["changed"], 1)
        pts_i = f.glyphs["I"].subpaths[0].points
        self.assertLess(pts_i[0][0], 100.0)
        self.assertGreater(pts_i[1][0], 100.0)
        # H untouched
        self.assertEqual(f.glyphs["H"].subpaths[0].points[1][0], 50.0)
        # Slanting back by -15 deg restores original coordinates
        fontcore.slant_font(f, -15.0, chars=["I"])
        pts_back = f.glyphs["I"].subpaths[0].points
        self.assertAlmostEqual(pts_back[0][0], 100.0, places=4)
        self.assertAlmostEqual(pts_back[1][0], 100.0, places=4)
        # Slant entire font
        res_all = fontcore.slant_font(f, 12.0)
        self.assertEqual(res_all["changed"], 2)
        with self.assertRaises(ValueError):
            fontcore.slant_font(f, 60.0)


if __name__ == "__main__":
    unittest.main()
