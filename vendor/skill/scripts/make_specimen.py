"""Generate a print-ready handwriting specimen PDF (A4) with selectable character groups.

Every page carries corner registration crosses and a 50 mm scale bar so a scan
or photo can be rectified and measured.  A sidecar ``<stem>.map.json`` records
exact page numbers and character grids for data-driven extraction (no OCR).
"""

import argparse
import json
import math
import os
import sys

import pymupdf

MM = 72.0 / 25.4
PAGE_W, PAGE_H = 210 * MM, 297 * MM
MARGIN = 12 * MM
TEXT_W = PAGE_W - 2 * MARGIN

INK = (0.10, 0.10, 0.10)
GRAY = (0.70, 0.70, 0.70)
GUIDE = (0.80, 0.85, 0.92)
MUTED = (0.40, 0.40, 0.40)
ACCENT = (0.55, 0.25, 0.25)

UPPER = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
LOWER = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
LATIN_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LATIN_LOWER = "abcdefghijklmnopqrstuvwxyz"
DIGITS = "0123456789"
PUNCT = [".", ",", ";", ":", "!", "?", "-", "–", "—", "(", ")", "«", "»",
         '"', "'", "№", "%", "…", "*", "/", "+", "="]
ASCII_EXT = list("<>[]{}|_~\\@#$&^`")
GREEK_UPPER = list("ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ")
GREEK_LOWER = list("αβγδεζηθικλμνξοπρστυφχψω")
ARROWS = list("→←↑↓↔↕⇄⇆⇒⇐⇔↗↘")
SUPERSCRIPTS = list("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿᵐˣ")
SUBSCRIPTS = list("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑᵢₙₓ")
MATH_OPS = list("·×÷±≠≈≤≥∞√∠°‰½¼¾‖∂∫")
TYPOGRAPHY = list("•◦▪§©®™€₽")

BIGRAMS = [
    "ба", "ва", "га", "да", "за", "ка", "ла", "ма", "на", "па", "ра", "са", "та", "ха", "ца", "ша",
    "бо", "во", "го", "до", "зо", "ко", "ло", "мо", "но", "по", "ро", "со", "то", "хо", "цо", "шо",
    "бе", "ве", "ге", "де", "зе", "ке", "ле", "ме", "не", "пе", "ре", "се", "те", "хе", "це", "ше",
    "би", "ви", "ги", "ди", "зи", "ки", "ли", "ми", "ни", "пи", "ри", "си", "ти", "хи", "ци", "ши",
    "бу", "ву", "гу", "ду", "зу", "ку", "лу", "му", "ну", "пу", "ру", "су", "ту", "ху", "цу", "шу",
    "ст", "ен", "ов", "ос", "ер", "ал", "ли", "ре", "от", "ат", "ел", "ет", "ор", "ль", "ск", "пр",
]

WORDS = [
    "привет", "тетрадь", "задание", "конспект", "опасность", "безопасность",
    "электрификация", "губерния", "французский", "булка", "чай", "мягкий",
    "жизнедеятельность", "защищённость", "окружающая", "среда",
]

DEFAULT_GROUPS = ["cyrillic", "latin", "digits_punct", "practice"]

# Ordered catalog of selectable specimen groups.
GROUP_DEFS = [
    {
        "id": "cyrillic",
        "title": "Кириллица",
        "sample": "А–Я, а–я, Ёё",
        "default": True,
        "chars": len(UPPER) + len(LOWER),
        "pages": 4,
    },
    {
        "id": "latin",
        "title": "Латиница (English)",
        "sample": "A–Z, a–z",
        "default": True,
        "chars": len(LATIN_UPPER) + len(LATIN_LOWER),
        "pages": 2,
    },
    {
        "id": "digits_punct",
        "title": "Цифры и базовая пунктуация",
        "sample": "0–9 . , ; : ! ? — «» % № + =",
        "default": True,
        "chars": len(DIGITS) + len(PUNCT),
        "pages": 2,
    },
    {
        "id": "ascii_ext",
        "title": "Скобки и знаки ASCII",
        "sample": "< > [ ] { } | _ ~ \\ @ # $ & ^ `",
        "default": False,
        "chars": len(ASCII_EXT),
        "pages": 1,
    },
    {
        "id": "greek",
        "title": "Греческий алфавит",
        "sample": "Α–Ω, α–ω (Δ Σ ρ φ π λ μ…)",
        "default": False,
        "chars": len(GREEK_UPPER) + len(GREEK_LOWER),
        "pages": 2,
    },
    {
        "id": "arrows",
        "title": "Стрелки (химия и схемы)",
        "sample": "→ ← ↑ ↓ ↔ ↕ ⇄ ⇆ ⇒ ⇐ ⇔ ↗ ↘",
        "default": False,
        "chars": len(ARROWS),
        "pages": 1,
    },
    {
        "id": "superscripts",
        "title": "Верхние индексы",
        "sample": "⁰ ¹ ² ³ ⁴ ⁵ ⁶ ⁷ ⁸ ⁹ ⁺ ⁻ ⁿ ᵐ ˣ",
        "default": False,
        "chars": len(SUPERSCRIPTS),
        "pages": 1,
    },
    {
        "id": "subscripts",
        "title": "Нижние индексы",
        "sample": "₀ ₁ ₂ ₃ ₄ ₅ ₆ ₇ ₈ ₉ ₊ ₋ ₐ ₑ ᵢ ₙ ₓ",
        "default": False,
        "chars": len(SUBSCRIPTS),
        "pages": 1,
    },
    {
        "id": "math",
        "title": "Математика и физика",
        "sample": "· × ÷ ± ≠ ≈ ≤ ≥ ∞ √ ∠ ° ½ ‖ ∂ ∫",
        "default": False,
        "chars": len(MATH_OPS),
        "pages": 1,
    },
    {
        "id": "typography",
        "title": "Типографика и маркеры",
        "sample": "• ◦ ▪ § © ® ™ € ₽",
        "default": False,
        "chars": len(TYPOGRAPHY),
        "pages": 1,
    },
    {
        "id": "practice",
        "title": "Соединения, слова и текст",
        "sample": "4 листа практики (рус. связки)",
        "default": True,
        "chars": 0,
        "pages": 4,
    },
]

GROUP_IDS = [g["id"] for g in GROUP_DEFS]


def _resolve_system_fonts() -> list[str]:
    """Return ordered list of TrueType/TTC fonts for primary text + math/symbol fallback."""
    cands: list[str] = []
    if os.name == "nt":
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
        for name in ("segoeui.ttf", "arial.ttf", "cambria.ttc", "seguisym.ttf",
                     "calibri.ttf", "tahoma.ttf", "DejaVuSans.ttf"):
            p = os.path.join(windir, "Fonts", name)
            if os.path.isfile(p):
                cands.append(p)
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansMath-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/gnu-free/FreeSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial.ttf",
    ):
        if os.path.isfile(p) and p not in cands:
            cands.append(p)
    return cands


FONT_PATHS = _resolve_system_fonts()
_FONTS: list[tuple[str, str, pymupdf.Font]] | None = None


def fonts_pool() -> list[tuple[str, str, pymupdf.Font]]:
    """List of (pdf_fontname, path_or_empty, pymupdf.Font) in fallback order."""
    global _FONTS
    if _FONTS is None:
        pool: list[tuple[str, str, pymupdf.Font]] = []
        for idx, p in enumerate(FONT_PATHS):
            try:
                pool.append((f"F{idx}", p, pymupdf.Font(fontfile=p)))
            except Exception:
                continue
        if not pool:
            pool.append(("F0", "", pymupdf.Font("helv")))
        _FONTS = pool
    return _FONTS


def font() -> pymupdf.Font:
    return fonts_pool()[0][2]


def pick_font_for(text: str) -> tuple[str, pymupdf.Font]:
    """Choose the first font in the pool that contains every character of text."""
    pool = fonts_pool()
    for fname, _path, fobj in pool:
        if all(fobj.has_glyph(ord(ch)) for ch in text):
            return fname, fobj
    return pool[0][0], pool[0][2]


def wrap(text, size, width):
    f = font()
    words = text.split(" ")
    lines, cur = [], ""
    for w in words:
        probe = (cur + " " + w).strip()
        if f.text_length(probe, size) <= width or not cur:
            cur = probe
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def write(page, x, y, text, size=9, color=INK, leading=None, width=TEXT_W):
    leading = leading or size * 1.35
    for line in wrap(text, size, width):
        page.insert_text((x, y), line, fontname="F0", fontsize=size, color=color)
        y += leading
    return y


def _register_page_fonts(page):
    for fname, fpath, fobj in fonts_pool():
        if fpath:
            page.insert_font(fontname=fname, fontfile=fpath)
        else:
            page.insert_font(fontname=fname, fontbuffer=fobj.buffer)


def page_frame(doc, page_no, total, title, subtitle=""):
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    _register_page_fonts(page)
    for cx, cy in (
        (MARGIN, MARGIN),
        (PAGE_W - MARGIN, MARGIN),
        (MARGIN, PAGE_H - MARGIN),
        (PAGE_W - MARGIN, PAGE_H - MARGIN),
    ):
        page.draw_line((cx - 4, cy), (cx + 4, cy), color=INK, width=0.5)
        page.draw_line((cx, cy - 4), (cx, cy + 4), color=INK, width=0.5)
    page.insert_text((MARGIN + 6, MARGIN + 16), title, fontname="F0", fontsize=13, color=INK)
    if subtitle:
        page.insert_text((MARGIN + 6, MARGIN + 26), subtitle, fontname="F0", fontsize=8, color=MUTED)
    x0 = PAGE_W - MARGIN - 50 * MM
    y0 = PAGE_H - MARGIN + 2
    page.draw_line((x0, y0), (x0 + 50 * MM, y0), color=INK, width=0.8)
    for i in range(6):
        x = x0 + i * 10 * MM
        page.draw_line((x, y0 - 2), (x, y0 + 2), color=INK, width=0.8)
    page.insert_text((x0, y0 - 4), "50 мм", fontname="F0", fontsize=7, color=MUTED)
    page.insert_text((MARGIN + 6, PAGE_H - MARGIN + 3), f"стр. {page_no} / {total}",
                     fontname="F0", fontsize=7.5, color=MUTED)
    return page


def cell(page, rect, ref, size_factor=0.58):
    page.draw_rect(rect, color=(0.85, 0.85, 0.85), width=0.4)
    base = rect.y1 - rect.height * 0.28
    page.draw_line((rect.x0 + 1, base), (rect.x1 - 1, base), color=GUIDE, width=0.4, dashes="[2 2] 0")
    if ref:
        fname, fobj = pick_font_for(ref)
        fs = rect.height * size_factor
        tw = fobj.text_length(ref, fs)
        # Keep wide glyphs inside the cell with a small margin
        if tw > rect.width * 0.86 and tw > 0:
            fs *= (rect.width * 0.86) / tw
            tw = fobj.text_length(ref, fs)
        page.insert_text((rect.x0 + (rect.width - tw) / 2, base), ref,
                         fontname=fname, fontsize=fs, color=GRAY)


def glyph_grid(doc, page_map, page_no, total, title, subtitle, chars,
               per_row=2, practice=3, top=MARGIN + 36):
    page_map.append({"page": page_no, "kind": "glyphs", "chars": list(chars),
                     "per_row": per_row, "practice": practice})
    page = page_frame(doc, page_no, total, title, subtitle)
    cell_h = 22 * MM
    gap = 3 * MM
    block_w = TEXT_W / per_row
    cell_w = block_w / (practice + 1)
    for i, ch in enumerate(chars):
        row, col = divmod(i, per_row)
        y = top + row * (cell_h + gap)
        if y + cell_h > PAGE_H - MARGIN - 10:
            break
        x = MARGIN + col * block_w
        for k in range(practice + 1):
            r = pymupdf.Rect(x + k * cell_w, y, x + (k + 1) * cell_w, y + cell_h)
            cell(page, r, ch if k == 0 else None)


def _chunk(seq, size):
    return [list(seq[i:i + size]) for i in range(0, len(seq), size)]


def _build_plan(selected_groups: list[str]) -> list[dict]:
    """Build ordered list of page descriptors after page 1 (instructions)."""
    sel = set(selected_groups)
    pages: list[dict] = []

    def add_glyph_pages(title, subtitle, chars, per_row=2, max_rows=10, split_override=None):
        chunks = split_override if split_override is not None else _chunk(chars, per_row * max_rows)
        n = len(chunks)
        for idx, chs in enumerate(chunks, 1):
            t = f"{title} ({idx}/{n})" if n > 1 else title
            sub = subtitle if idx == 1 else f"Продолжение: {title.lower()}."
            pages.append({
                "kind": "glyphs",
                "title": t,
                "subtitle": sub,
                "chars": list(chs),
                "per_row": per_row,
                "practice": 3,
            })

    if "cyrillic" in sel:
        add_glyph_pages(
            "Русские заглавные",
            "Напишите каждую букву 3 раза, стоя на пунктирной линии.",
            UPPER, per_row=2, split_override=[list(UPPER[:17]), list(UPPER[17:])],
        )
        add_glyph_pages(
            "Русские строчные",
            "Строчные пишите в натуральную величину.",
            LOWER, per_row=2, split_override=[list(LOWER[:17]), list(LOWER[17:])],
        )

    if "latin" in sel:
        add_glyph_pages(
            "English (Latin) — capital letters",
            "Отдельный блок. Пишите раздельно, соединения с русскими буквами не нужны.",
            LATIN_UPPER, per_row=3, split_override=[list(LATIN_UPPER)],
        )
        add_glyph_pages(
            "English (Latin) — small letters",
            "Отдельный блок. Буквы раздельно, без соединений.",
            LATIN_LOWER, per_row=3, split_override=[list(LATIN_LOWER)],
        )

    if "digits_punct" in sel:
        add_glyph_pages(
            "Цифры и знаки",
            "Цифры — как в дате, знаки — как в обычном тексте.",
            list(DIGITS) + PUNCT, per_row=2,
            split_override=[list(DIGITS) + PUNCT[:6], PUNCT[6:]],
        )

    if "ascii_ext" in sel:
        add_glyph_pages(
            "Скобки, операторы и знаки ASCII",
            "Сравнения, скобки, вертикальная черта, подчёркивание, тильда и спецзнаки.",
            ASCII_EXT, per_row=2,
        )

    if "greek" in sel:
        add_glyph_pages(
            "Греческий алфавит — заглавные",
            "Для формул по химии, физике и математике (Δ, Σ, Ω и др.).",
            GREEK_UPPER, per_row=3, split_override=[list(GREEK_UPPER)],
        )
        add_glyph_pages(
            "Греческий алфавит — строчные",
            "Для формул по химии, физике и математике (ρ, φ, π, λ, μ и др.).",
            GREEK_LOWER, per_row=3, split_override=[list(GREEK_LOWER)],
        )

    if "arrows" in sel:
        add_glyph_pages(
            "Стрелки (химия и схемы)",
            "Направления реакций, газ (↑), осадок (↓), обратимость (⇄).",
            ARROWS, per_row=2,
        )

    if "superscripts" in sel:
        add_glyph_pages(
            "Верхние индексы (степени и заряды)",
            "Пишите чуть выше середины клетки и мельче обычных цифр (E⁰, mc², SO₄²⁻).",
            SUPERSCRIPTS, per_row=2,
        )

    if "subscripts" in sel:
        add_glyph_pages(
            "Нижние индексы (формулы)",
            "Пишите у нижней части базовой линии и мельче обычных цифр (H₂SO₄, Nₐ).",
            SUBSCRIPTS, per_row=3,
        )

    if "math" in sel:
        add_glyph_pages(
            "Математика, физика и химия",
            "Умножение (·, ×), неравенства, градус (°), угол (∠), дроби, солевой мостик (‖).",
            MATH_OPS, per_row=3,
        )

    if "typography" in sel:
        add_glyph_pages(
            "Типографика и маркеры списков",
            "Маркеры списков (•), параграф (§), валюты и издательские знаки.",
            TYPOGRAPHY, per_row=2,
        )

    if "practice" in sel:
        pages.append({"kind": "connections", "pairs": BIGRAMS[:32],
                      "title": "Соединения русских букв (1/2)",
                      "subtitle": "Только для русского письма: пишите пару слитно, как обычно."})
        pages.append({"kind": "connections", "pairs": BIGRAMS[32:64],
                      "title": "Соединения русских букв (2/2)",
                      "subtitle": "Слева напечатана пара, правее — место, чтобы написать её ещё раз."})
        pages.append({"kind": "words", "title": "Слова",
                      "subtitle": "Пишите слово целиком, слитно, как в конспекте."})
        pages.append({"kind": "freetext", "title": "Свободный текст",
                      "subtitle": "Напишите 10–12 строк любого текста: это даёт естественные соединения и ритм."})

    return pages


def parse_groups(raw: str | None) -> list[str]:
    if not raw:
        return list(DEFAULT_GROUPS)
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if "all" in parts:
        return list(GROUP_IDS)
    unknown = [p for p in parts if p not in GROUP_IDS]
    if unknown:
        raise ValueError(f"неизвестные группы символов: {', '.join(unknown)}")
    # Preserve canonical order and deduplicate
    seen = set(parts)
    ordered = [g for g in GROUP_IDS if g in seen]
    if not ordered:
        raise ValueError("не выбрана ни одна группа символов")
    return ordered


def _render_connections(doc, page_no, total, pairs, title, subtitle):
    page = page_frame(doc, page_no, total, title, subtitle)
    cell_h = 13 * MM
    gap = 2 * MM
    practice = 2
    block_w = TEXT_W / 2
    cell_w = block_w / (practice + 1)
    top = MARGIN + 38
    for i, pair in enumerate(pairs):
        row, col = divmod(i, 2)
        y = top + row * (cell_h + gap)
        x = MARGIN + col * block_w
        for k in range(practice + 1):
            r = pymupdf.Rect(x + k * cell_w, y, x + (k + 1) * cell_w, y + cell_h)
            cell(page, r, pair if k == 0 else None, 0.55)


def _render_words(doc, page_no, total, title, subtitle):
    page = page_frame(doc, page_no, total, title, subtitle)
    top = MARGIN + 38
    cell_h = 15 * MM
    gap = 2 * MM
    for i, w in enumerate(WORDS):
        y = top + i * (cell_h + gap)
        if y + cell_h > PAGE_H - MARGIN - 10:
            break
        r = pymupdf.Rect(MARGIN + 6, y, PAGE_W - MARGIN - 6, y + cell_h)
        page.draw_rect(r, color=(0.85, 0.85, 0.85), width=0.4)
        base = r.y1 - r.height * 0.28
        page.draw_line((r.x0 + 1, base), (r.x1 - 1, base), color=GUIDE, width=0.4, dashes="[2 2] 0")
        page.insert_text((r.x0 + 4, base), w, fontname="F0", fontsize=9, color=GRAY)


def _render_freetext(doc, page_no, total, title, subtitle):
    page = page_frame(doc, page_no, total, title, subtitle)
    top = MARGIN + 40
    for i in range(17):
        y = top + i * 8 * MM
        if y > PAGE_H - MARGIN - 8:
            break
        page.draw_line((MARGIN + 6, y), (PAGE_W - MARGIN - 6, y), color=(0.75, 0.80, 0.90), width=0.4)


def generate_specimen(out: str, groups: list[str] | None = None) -> dict:
    selected = groups if groups is not None else list(DEFAULT_GROUPS)
    plan = _build_plan(selected)
    total = 1 + len(plan)
    page_map: list[dict] = []
    doc = pymupdf.open()

    # ---------- 1. instructions + calibration
    group_titles = [g["title"] for g in GROUP_DEFS if g["id"] in selected]
    page = page_frame(doc, 1, total, "Прописи для оцифровки почерка",
                      "Заполняйте от руки, той же ручкой, что и конспекты. Не обводите серые образцы.")
    y = MARGIN + 38
    y = write(page, MARGIN + 6, y, "Как заполнять", 10.5, INK, 14)
    steps = [
        "Пишите обычным почерком: не старайтесь «красиво», нужен именно ваш стиль.",
        "В строке слева напечатан образец серым, правее — пустые клетки: напишите символ 3 раза.",
        "Буква должна стоять на пунктирной линии — это базовая линия.",
        "Ошибку не зачёркивайте, просто напишите символ ещё раз в следующей клетке.",
        f"В этот комплект включены разделы ({total} стр.): " + ", ".join(group_titles) + ".",
        "Лист не сгибайте и не поворачивайте, печатайте в масштабе 100 %.",
    ]
    for i, s in enumerate(steps, 1):
        y = write(page, MARGIN + 6, y, f"{i}. {s}", 9, (0.15, 0.15, 0.15), 12)
    y += 4
    y = write(page, MARGIN + 6, y, "Зачем это нужно", 10.5, INK, 14)
    y = write(page, MARGIN + 6, y,
              "Напечатанный образец в клетке — метка: программа заранее знает, какой символ должен быть в клетке, "
              "поэтому OCR не нужен. Крестики по углам и линейка 50 мм служат для выравнивания скана и пересчёта в миллиметры.",
              9, (0.15, 0.15, 0.15), 12)
    y += 4
    y = write(page, MARGIN + 6, y, "Как сканировать или фотографировать", 10.5, INK, 14)
    y = write(page, MARGIN + 6, y,
              "Скан: 300–600 dpi, цветной или оттенки серого, с полями. Фото: лист на ровной поверхности, "
              "камера строго сверху, свет ровный, без тени руки, 12 Мп и больше. Одна страница — один файл, "
              "имена 01.jpg, 02.jpg и т. д.", 9, (0.15, 0.15, 0.15), 12)

    y += 8
    y = write(page, MARGIN + 6, y, "Калибровка: напишите строку «Ии Шш Бб Дд Лл» три раза", 10.5, INK, 14)
    for k in range(3):
        yb = y + 22 + k * 18 * MM
        page.draw_line((MARGIN + 6, yb), (PAGE_W - MARGIN - 6, yb), color=INK, width=0.6)
        page.draw_line((MARGIN + 6, yb - 4 * MM), (PAGE_W - MARGIN - 6, yb - 4 * MM),
                       color=GUIDE, width=0.4, dashes="[2 2] 0")
        page.draw_line((MARGIN + 6, yb - 7.5 * MM), (PAGE_W - MARGIN - 6, yb - 7.5 * MM),
                       color=GUIDE, width=0.4, dashes="[2 2] 0")
    page.insert_text((MARGIN + 6, y + 16),
                     "сплошная — базовая линия; пунктир — высота строчных и заглавных",
                     fontname="F0", fontsize=7.5, color=MUTED)

    # ---------- 2..N. planned pages
    for page_no, spec in enumerate(plan, 2):
        kind = spec["kind"]
        if kind == "glyphs":
            glyph_grid(doc, page_map, page_no, total, spec["title"], spec["subtitle"],
                       spec["chars"], per_row=spec.get("per_row", 2),
                       practice=spec.get("practice", 3))
        elif kind == "connections":
            _render_connections(doc, page_no, total, spec["pairs"], spec["title"], spec["subtitle"])
        elif kind == "words":
            _render_words(doc, page_no, total, spec["title"], spec["subtitle"])
        elif kind == "freetext":
            _render_freetext(doc, page_no, total, spec["title"], spec["subtitle"])

    try:
        doc.subset_fonts()
    except Exception:
        pass
    doc.save(out)
    doc.close()

    mapping = {
        "page_w": 210.0, "page_h": 297.0, "margin": 12.0,
        "cell_h": 22.0, "gap": 3.0, "practice": 3,
        "top": round((MARGIN + 36) / MM, 3),
        "groups": selected,
        "total_pages": total,
        "pages": page_map,
    }
    map_path = os.path.splitext(out)[0] + ".map.json"
    with open(map_path, "w", encoding="utf-8") as fh:
        json.dump(mapping, fh, ensure_ascii=False, indent=2)
    print(f"wrote {out} ({total} pages, groups={','.join(selected)}) and {map_path}")
    return mapping


def main():
    ap = argparse.ArgumentParser(description="Generate printable handwriting specimen PDF + map.json")
    ap.add_argument("out", nargs="?", default="handwriting_specimen.pdf", help="output PDF path")
    ap.add_argument("--groups", default="", help="comma-separated group IDs or 'all'")
    ap.add_argument("--list-groups", action="store_true", help="print JSON list of groups and exit")
    args = ap.parse_args()
    if args.list_groups:
        print(json.dumps(GROUP_DEFS, ensure_ascii=False, indent=2))
        return
    groups = parse_groups(args.groups)
    generate_specimen(args.out, groups)


if __name__ == "__main__":
    main()
