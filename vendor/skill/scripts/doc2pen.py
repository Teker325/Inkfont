"""doc2pen: convert DOCX/PDF text into handwritten single-line SVG + G-code.

Layout targets (user spec):
  * A4, frame 200 x 277 mm (top/bottom margins 10, left/right 5)
  * notebook lines: pitch 8 mm, 23 per page, first baseline 10 mm from top
  * lowercase height 4 mm (0.5 * pitch), no first-line indent
  * one empty line between paragraphs; headings and lists kept

Output per page: page_NN.svg (preview) and page_NN.gcode (plotter).
G-code: XY feed 5000, Z feed 8000, pen down Z=+5, pen up Z=0.
"""

import argparse
import json
import os
import re

from lxml import etree

NS = {"s": "http://www.w3.org/2000/svg"}

PAGE_W, PAGE_H = 203.0, 282.0   # plotter work area (mm)
LEFT, RIGHT = 1.62, 1.62
TOP, BOTTOM = 0.0, 0.0
LINE_PITCH = 7.92
LINES_PER_PAGE = 35
FIRST_LINE_Y = 8.5
X_HEIGHT_MM = 4.0
PARA_GAP_LINES = 1

LOWER = set("абвгдежзийклмнопрстуфхцчшщъыьэюяё")
XHEIGHT_CHARS = "аоеинустшщьыъэюягклмпхчцз"


# ---------------------------------------------------------------- font


class Glyph:
    __slots__ = ("ch", "lines", "adv", "bbox", "entry", "exit")

    def __init__(self, ch, lines, adv):
        self.ch = ch
        self.lines = lines
        self.adv = adv
        if lines:
            xs = [p[0] for l in lines for p in l]
            ys = [p[1] for l in lines for p in l]
            self.bbox = (min(xs), min(ys), max(xs), max(ys))
        else:
            self.bbox = None
        self.entry = self._anchor(left=True)
        self.exit = self._anchor(left=False)

    def _anchor(self, left):
        if not self.lines:
            return None
        pts = [p for l in self.lines for p in l]
        low = [p for p in pts if p[1] < 260] or pts
        return min(low, key=lambda p: p[0]) if left else max(low, key=lambda p: p[0])


class Font:
    def __init__(self, path):
        root = etree.parse(path).getroot()
        font = root.find(".//s:font", NS)
        self.upem = float(font.find("s:font-face", NS).get("units-per-em"))
        self.glyphs = {}
        self.default_adv = float(font.get("horiz-adv-x") or 500)
        for el in font:
            if etree.QName(el).localname != "glyph":
                continue
            u = el.get("unicode")
            if not u or len(u) != 1:
                continue
            adv = float(el.get("horiz-adv-x") or self.default_adv)
            self.glyphs[u] = Glyph(u, parse_path(el.get("d") or ""), adv)
        self._tighten()
        # optional writing variants: <font>.variants.json
        self.variants = {}
        vp = os.path.splitext(path)[0] + ".variants.json"
        if os.path.exists(vp):
            try:
                vd = json.load(open(vp, encoding="utf-8"))
                for _ch, info in (vd.get("chars") or {}).items():
                    self.variants[_ch] = [parse_path(d) for d in info.get("paths", [])]
            except Exception:
                self.variants = {}
        # anchors: ignore deep descender tails and tall ascender tops so the
        # link leaves/enters at the writing line
        xh = self.x_height_units()
        for g in self.glyphs.values():
            if not g.lines:
                continue
            pts = [p for l in g.lines for p in l]
            xs = [p[0] for p in pts]
            x0, x1 = min(xs), max(xs)
            w = max(x1 - x0, 1e-6)

            def pick(left):
                a = None
                for frac in (0.55, 0.90):
                    band = [p for p in pts if -0.12 * xh <= p[1] <= frac * xh]
                    if not band:
                        continue
                    a = min(band, key=lambda p: p[0]) if left else max(band, key=lambda p: p[0])
                    cov = (x1 - a[0]) / w if left else (a[0] - x0) / w
                    if cov >= 0.55:
                        break
                return a

            g.entry = pick(True)
            g.exit = pick(False)

    def _tighten(self):
        for c, g in self.glyphs.items():
            if c in LOWER and g.bbox:
                g.adv = min(g.adv, (g.bbox[2] - g.bbox[0]) + 30.0)
            elif c == " ":
                g.adv = 250.0

    def x_height_units(self):
        tops = []
        for c in XHEIGHT_CHARS:
            g = self.glyphs.get(c)
            if g and g.bbox:
                tops.append(g.bbox[3])
        tops.sort()
        return tops[len(tops) // 2] if tops else 300.0

    def scale_for_x_height(self, mm):
        return mm / self.x_height_units()

    def place(self, ch, x, baseline, s, variant=None):
        g = self.glyphs.get(ch)
        if g is None:
            return []
        lines = g.lines
        vs = self.variants.get(ch)
        if vs and variant is not None:
            lines = vs[variant % len(vs)]
        if not lines:
            return []
        return [[(x + px * s, baseline - py * s) for px, py in line] for line in lines]

    def advance(self, ch, s):
        g = self.glyphs.get(ch)
        return (g.adv if g else self.default_adv) * s

    def anchor_mm(self, ch, x, baseline, s, left):
        g = self.glyphs.get(ch)
        if g is None:
            return None
        a = g.entry if left else g.exit
        return None if a is None else (x + a[0] * s, baseline - a[1] * s)


def parse_path(d):
    lines = []
    for chunk in d.split("M "):
        chunk = chunk.strip()
        if not chunk:
            continue
        pts = []
        for seg in chunk.split("L "):
            seg = seg.strip()
            if not seg:
                continue
            parts = seg.replace(",", " ").split()
            if len(parts) >= 2:
                try:
                    pts.append((float(parts[0]), float(parts[1])))
                except ValueError:
                    pass
        if len(pts) > 1:
            lines.append(pts)
    return lines


# ---------------------------------------------------------------- sources


class Block:
    def __init__(self, kind, text, bold=False, size=1.0, bullet=""):
        self.kind = kind
        self.text = text
        self.bold = bold
        self.size = size
        self.bullet = bullet


def read_docx(path):
    import docx

    doc = docx.Document(path)
    blocks = []
    for p in doc.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        style = (p.style.name or "").lower()
        bold = any(r.bold for r in p.runs if r.text.strip() and r.bold)
        if style.startswith("heading"):
            num = style.split()[-1]
            lvl = int(num) if num.isdigit() else 1
            blocks.append(Block("h", text, bold=True, size=1.18 if lvl == 1 else 1.10))
        elif "list" in style:
            blocks.append(Block("li", text, bold=bold, bullet="—"))
        else:
            blocks.append(Block("p", text, bold=bold))
    return blocks


def read_pdf(path):
    import pymupdf

    doc = pymupdf.open(path)
    blocks = []
    for page in doc:
        data = page.get_text("dict")
        for b in data.get("blocks", []):
            if b.get("type") != 0:
                continue
            lines, sizes, bold = [], [], False
            for line in b.get("lines", []):
                txt = "".join(span.get("text", "") for span in line.get("spans", []))
                if not txt.strip():
                    continue
                lines.append(txt.strip())
                for span in line.get("spans", []):
                    sizes.append(span.get("size", 0))
                    if span.get("flags", 0) & 16:
                        bold = True
            if not lines:
                continue
            text = " ".join(lines)
            text = text.replace("\xa0", " ").replace("\u2009", " ").replace("\u202f", " ")
            text = re.sub(r"-\s+(?=[а-яёa-z])", "", text)
            text = re.sub(r"\s+", " ", text).strip()
            if not text:
                continue
            med = sorted(sizes)[len(sizes) // 2] if sizes else 10
            blocks.append(Block("h" if med >= 13 else "p", text, bold=bold))
    return blocks


# ---------------------------------------------------------------- hyphenation


class Hyphenator:
    def __init__(self, lang="ru_RU"):
        try:
            import pyphen

            self.dic = pyphen.Pyphen(lang=lang)
        except Exception:
            self.dic = None

    def split(self, word):
        if self.dic is None or len(word) < 6 or not re.fullmatch(r"[а-яёА-ЯЁ]+", word):
            return None
        parts = self.dic.inserted(word).split("-")
        best = None
        for i in range(len(parts) - 1, 0, -1):
            head, tail = "".join(parts[:i]), "".join(parts[i:])
            if len(head) >= 3 and len(tail) >= 3:
                score = abs(len(head) - len(tail))
                if best is None or score < best[0]:
                    best = (score, head, tail)
        return (best[1], best[2]) if best else None


# ---------------------------------------------------------------- layout


class Layout:
    def __init__(self, font, x_height_mm=X_HEIGHT_MM, jitter=0.0):
        self.font = font
        self.s = font.scale_for_x_height(x_height_mm)
        self.hyphen = Hyphenator()
        self.pages = []
        self.lines = []
        self.y = FIRST_LINE_Y - LINE_PITCH
        self.gap_pending = 0
        self.jitter = jitter
        self.ci = 0

    @staticmethod
    def _noise(i, salt):
        x = (i * 1103515245 + 12345 + salt * 7919) & 0x7FFFFFFF
        return (x / 0x7FFFFFFF) * 2.0 - 1.0

    def _next_line(self):
        if len(self.lines) >= LINES_PER_PAGE:
            self.pages.append(self.lines)
            self.lines = []
            self.y = FIRST_LINE_Y - LINE_PITCH
        self.y += LINE_PITCH
        self.lines.append({"y": self.y, "runs": []})
        return self.lines[-1]

    def _measure(self, text, size=1.0):
        return sum(self.font.advance(c, self.s * size) for c in text)

    def _emit(self, text, x, line, size=1.0, bold=False, prev_ch=None):
        runs = line["runs"]
        for ch in text:
            if ch == " ":
                x += self.font.advance(" ", self.s * size)
                prev_ch = " "
                continue
            jx = jy = 0.0
            if self.jitter:
                self.ci += 1
                jx = self.jitter * self._noise(self.ci, 3)
                jy = self.jitter * 0.65 * self._noise(self.ci, 11)
            runs.append({"ch": ch, "x": x + jx, "y": line["y"] + jy, "prev": prev_ch,
                         "size": size, "bold": bold})
            grow = 1.0 + (0.05 * self._noise(self.ci, 23) if self.jitter else 0.0)
            x += self.font.advance(ch, self.s * size) * grow
            prev_ch = ch
        return x

    def add_block(self, block):
        if self.gap_pending and self.lines:
            for _ in range(self.gap_pending):
                self._next_line()
        self.gap_pending = 0
        size = block.size
        text = (block.bullet + " " + block.text) if block.bullet else block.text
        tokens = [t for t in re.split(r"(\s+)", text) if t]
        line = self._next_line()
        x = LEFT
        prev_ch = None
        for token in tokens:
            if token.isspace():
                x += len(token) * self.font.advance(" ", self.s * size)
                prev_ch = " "
                continue
            w = self._measure(token, size)
            if x + w > PAGE_W - RIGHT + 0.01:
                hy = self.hyphen.split(token)
                if hy and x + self._measure(hy[0] + "-", size) <= PAGE_W - RIGHT:
                    x = self._emit(hy[0] + "-", x, line, size, block.bold, prev_ch)
                    line = self._next_line()
                    x = self._emit(hy[1], LEFT, line, size, block.bold, None)
                else:
                    line = self._next_line()
                    x = self._emit(token, LEFT, line, size, block.bold, None)
            else:
                x = self._emit(token, x, line, size, block.bold, prev_ch)
            prev_ch = token[-1]

    def finish(self):
        if self.lines:
            self.pages.append(self.lines)
            self.lines = []
        return self.pages


# ---------------------------------------------------------------- drawing


def connector(a, b, xh_mm, steps=12):
    """Smooth cubic link between two letters: rises from the first glyph and
    settles into the next one, instead of a near-straight chord."""
    if a is None or b is None:
        return []
    ax, ay = a
    bx, by = b
    dx = bx - ax
    if dx > max(4.0, 1.5 * xh_mm) or dx < -1.5 * xh_mm:
        return []
    if abs(dx) < 1e-9:
        return []
    base = min(0.65 * xh_mm, max(0.28 * xh_mm, 0.22 * abs(dx)))
    # alternate the bulge: sometimes the link arcs above the line, sometimes below
    seed = int(round(ax * 17)) * 7 + int(round(ay * 31)) * 3 + int(round(bx * 13))
    side = 1 if (seed & 1) else -1
    k = 0.80 + 0.40 * ((seed >> 3) % 5) / 4.0
    lift = base * k * side
    p1 = (ax + dx * 0.40, ay - lift)
    p2 = (bx - dx * 0.32, by - lift * 0.72)
    pts = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        pts.append((
            mt ** 3 * ax + 3 * mt ** 2 * t * p1[0] + 3 * mt * t ** 2 * p2[0] + t ** 3 * bx,
            mt ** 3 * ay + 3 * mt ** 2 * t * p1[1] + 3 * mt * t ** 2 * p2[1] + t ** 3 * by,
        ))
    return pts


def page_paths(font, page, s, xh_mm, join=True):
    occ = {}
    paths = []
    for line in page:
        for run in line["runs"]:
            ch, x, y, size = run["ch"], run["x"], run["y"], run["size"]
            gs = s * size
            vidx = None
            if font.variants and ch in font.variants:
                n = occ.get(ch, 0)
                occ[ch] = n + 1
                vidx = (n + (ord(ch) % 5)) % len(font.variants[ch])
            gp = font.place(ch, x, y, gs, vidx)
            if run["bold"]:
                paths.extend([[(px + 0.16, py) for px, py in p] for p in gp])
            paths.extend(gp)
            prev = run["prev"]
            if join and prev and prev.isalpha() and ch.isalpha():
                a = font.anchor_mm(prev, x - font.advance(prev, gs), y, gs, left=False)
                b = font.anchor_mm(ch, x, y, gs, left=True)
                c = connector(a, b, xh_mm)
                if c:
                    paths.append(c)
    return paths


def svg_page(paths, width=PAGE_W, height=PAGE_H, stroke=0.35):
    d = []
    for p in paths:
        if len(p) < 2:
            continue
        seg = [f"M {p[0][0]:.3f} {p[0][1]:.3f}"]
        seg += [f"L {x:.3f} {y:.3f}" for x, y in p[1:]]
        d.append(" ".join(seg))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}mm" height="{height}mm" '
        f'viewBox="0 0 {width} {height}">'
        f'<rect width="{width}" height="{height}" fill="white"/>'
        f'<path d="{" ".join(d)}" fill="none" stroke="#111" stroke-width="{stroke}" '
        f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )


def gcode_page(paths, feed_xy=5000, feed_z=8000, pen_down=5.0, pen_up=0.0,
               height=PAGE_H, y_flip=False):
    def ty(y):
        return height - y if y_flip else y

    out = [
        "; doc2pen handwritten page",
        "G21 ; mm",
        "G90 ; absolute",
        "G0 Z%.2f F%d ; pen up" % (pen_up, feed_z),
    ]
    for p in paths:
        if len(p) < 2:
            continue
        out.append("G0 X%.3f Y%.3f F%d" % (p[0][0], ty(p[0][1]), feed_xy))
        out.append("G1 Z%.2f F%d ; pen down" % (pen_down, feed_z))
        for x, y in p[1:]:
            out.append("G1 X%.3f Y%.3f F%d" % (x, ty(y), feed_xy))
        out.append("G0 Z%.2f F%d ; pen up" % (pen_up, feed_z))
    out.append("G0 Z%.2f F%d" % (pen_up, feed_z))
    out.append("M2")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- cli


def build(src, outdir, font_path, join=True, x_height=X_HEIGHT_MM, y_flip=False, jitter=0.1):
    os.makedirs(outdir, exist_ok=True)
    font = Font(font_path)
    blocks = read_docx(src) if src.lower().endswith(".docx") else read_pdf(src)

    lay = Layout(font, x_height, jitter=jitter)
    prev_kind = None
    for b in blocks:
        lay.add_block(b)
        # lists stay contiguous; other blocks are separated by one blank line
        lay.gap_pending = 0 if (b.kind == "li" and prev_kind == "li") else PARA_GAP_LINES
        prev_kind = b.kind
    pages = lay.finish()

    xh_mm = font.x_height_units() * lay.s
    written = []
    for i, page in enumerate(pages, start=1):
        paths = page_paths(font, page, lay.s, xh_mm, join=join)
        sp = os.path.join(outdir, f"page_{i:02d}.svg")
        open(sp, "w", encoding="utf-8").write(svg_page(paths))
        gp = os.path.join(outdir, f"page_{i:02d}.gcode")
        open(gp, "w", encoding="utf-8").write(gcode_page(paths, y_flip=y_flip))
        written.append((sp, gp))
    return written, lay.s, pages


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--out", default="out")
    ap.add_argument(
        "--font",
        default="font.svg",
    )
    ap.add_argument("--no-join", action="store_true")
    ap.add_argument("--y-flip", action="store_true", help="flip Y (bottom-left origin)")
    ap.add_argument("--x-height", type=float, default=X_HEIGHT_MM)
    ap.add_argument("--jitter", type=float, default=0.1)
    a = ap.parse_args()
    files, s, pages = build(a.src, a.out, a.font, join=not a.no_join,
                            x_height=a.x_height, y_flip=a.y_flip, jitter=a.jitter)
    print(f"scale {s:.5f} mm/unit; pages {len(pages)}")
    for sp, gp in files:
        print(" ", os.path.basename(sp), os.path.basename(gp))
