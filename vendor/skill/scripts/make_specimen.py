"""Generate a print-ready handwriting specimen PDF (A4, Russian + English).

Pages:
  1  instructions + calibration (baseline / x-height / cap)
  2-3 Russian uppercase, 4-5 Russian lowercase
  6   English (Latin) uppercase, 7 English (Latin) lowercase  (separate block)
  8-9 digits + punctuation
  10-11 letter connections (Russian only)
  12  words, 13 free text
Every page carries corner registration crosses and a 50 mm scale bar so a scan
or photo can be rectified and measured.
"""

import json
import os
import sys

import pymupdf

MM = 72.0 / 25.4
PAGE_W, PAGE_H = 210 * MM, 297 * MM
MARGIN = 12 * MM
TEXT_W = PAGE_W - 2 * MARGIN

def _resolve_system_font() -> str:
    if os.name == "nt":
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
        for name in ("arial.ttf", "segoeui.ttf", "calibri.ttf", "tahoma.ttf"):
            p = os.path.join(windir, "Fonts", name)
            if os.path.isfile(p):
                return p
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/gnu-free/FreeSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ):
        if os.path.isfile(p):
            return p
    return ""


FONT = _resolve_system_font()
_A = None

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
PAGE_MAP = []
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

WORDS = [
    "привет", "тетрадь", "задание", "конспект", "опасность", "безопасность",
    "электрификация", "губерния", "французский", "булка", "чай", "мягкий",
    "жизнедеятельность", "защищённость", "окружающая", "среда",
]


def font():
    global _A
    if _A is None:
        _A = pymupdf.Font(fontfile=FONT) if FONT else pymupdf.Font("helv")
    return _A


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


def page_frame(doc, page_no, total, title, subtitle=""):
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    if FONT:
        page.insert_font(fontname="F0", fontfile=FONT)
    else:
        page.insert_font(fontname="F0", fontbuffer=font().buffer)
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
        fs = rect.height * size_factor
        tw = font().text_length(ref, fs)
        page.insert_text((rect.x0 + (rect.width - tw) / 2, base), ref,
                         fontname="F0", fontsize=fs, color=GRAY)


def glyph_grid(doc, page_no, total, title, subtitle, chars, per_row=2, practice=3, top=MARGIN + 36):
    PAGE_MAP.append({"page": page_no, "kind": "glyphs", "chars": list(chars),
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


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "handwriting_specimen.pdf"
    total = 13
    doc = pymupdf.open()

    # ---------- 1. instructions + calibration
    page = page_frame(doc, 1, total, "Прописи для оцифровки почерка",
                      "Заполняйте от руки, той же ручкой, что и конспекты. Не обводите серые образцы.")
    y = MARGIN + 38
    y = write(page, MARGIN + 6, y, "Как заполнять", 10.5, INK, 14)
    steps = [
        "Пишите обычным почерком: не старайтесь «красиво», нужен именно ваш стиль.",
        "В строке слева напечатан образец серым, правее — пустые клетки: напишите символ 3 раза.",
        "Буква должна стоять на пунктирной линии — это базовая линия.",
        "Ошибку не зачёркивайте, просто напишите символ ещё раз в следующей клетке.",
        "Страницы 2–5 — русские буквы; 6–7 — английские (отдельный блок); 8–9 — цифры и знаки.",
        "Страницы 10–11 — соединения русских букв: пишите пару слитно, как в обычном письме.",
        "Страница 12 — слова, страница 13 — свободный текст (10–12 строк).",
        "Лист не сгибайте и не поворачивайте.",
    ]
    for i, s in enumerate(steps, 1):
        y = write(page, MARGIN + 6, y, f"{i}. {s}", 9, (0.15, 0.15, 0.15), 12)
    y += 3
    y = write(page, MARGIN + 6, y, "Про английский блок", 10.5, ACCENT, 14)
    y = write(page, MARGIN + 6, y,
              "Английские буквы идут отдельным сегментом и не смешиваются с русскими буквами и знаками. "
              "Соединения для них не нужны — пишите буквы раздельно, как в прописях по английскому.",
              9, (0.2, 0.2, 0.2), 12)
    y += 3
    y = write(page, MARGIN + 6, y, "Зачем это нужно", 10.5, INK, 14)
    y = write(page, MARGIN + 6, y,
              "Напечатанный образец в клетке — метка: программа заранее знает, какой символ должен быть в клетке, "
              "поэтому OCR не нужен. Крестики по углам и линейка 50 мм служат для выравнивания скана и пересчёта в миллиметры.",
              9, (0.15, 0.15, 0.15), 12)
    y += 3
    y = write(page, MARGIN + 6, y, "Как сканировать или фотографировать", 10.5, INK, 14)
    y = write(page, MARGIN + 6, y,
              "Скан: 300–600 dpi, цветной или оттенки серого, с полями. Фото: лист на ровной поверхности, "
              "камера строго сверху, свет ровный, без тени руки, 12 Мп и больше. Одна страница — один файл, "
              "имена 01.jpg, 02.jpg и т. д.", 9, (0.15, 0.15, 0.15), 12)

    y += 6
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

    # ---------- 2-5. Russian
    glyph_grid(doc, 2, total, "Русские заглавные (1/2)",
               "Напишите каждую букву 3 раза, стоя на пунктирной линии.", UPPER[:17])
    glyph_grid(doc, 3, total, "Русские заглавные (2/2)",
               "Продолжение заглавных букв.", UPPER[17:])
    glyph_grid(doc, 4, total, "Русские строчные (1/2)",
               "Строчные пишите в натуральную величину.", LOWER[:17])
    glyph_grid(doc, 5, total, "Русские строчные (2/2)",
               "Продолжение строчных букв.", LOWER[17:])

    # ---------- 6-7. English (separate block, no connections)
    glyph_grid(doc, 6, total, "English (Latin) — capital letters",
               "Отдельный блок. Пишите раздельно, соединения с русскими буквами не нужны.",
               LATIN_UPPER, per_row=3)
    glyph_grid(doc, 7, total, "English (Latin) — small letters",
               "Отдельный блок. Буквы раздельно, без соединений.",
               LATIN_LOWER, per_row=3)

    # ---------- 8-9. digits + punctuation
    chars8 = list(DIGITS) + PUNCT[:6]
    chars9 = PUNCT[6:]
    glyph_grid(doc, 8, total, "Цифры и знаки (1/2)",
               "Цифры — как в дате, знаки — как в обычном тексте.", chars8)
    glyph_grid(doc, 9, total, "Цифры и знаки (2/2)", "Продолжение знаков.", chars9)

    # ---------- 10-11. connections (Russian only)
    def connections(page_no, pairs, title, subtitle):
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

    connections(10, BIGRAMS[:32], "Соединения русских букв (1/2)",
                "Только для русского письма: пишите пару слитно, как обычно.")
    connections(11, BIGRAMS[32:64], "Соединения русских букв (2/2)",
                "Слева напечатана пара, правее — место, чтобы написать её ещё раз.")

    # ---------- 12. words
    page = page_frame(doc, 12, total, "Слова", "Пишите слово целиком, слитно, как в конспекте.")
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

    # ---------- 13. free text
    page = page_frame(doc, 13, total, "Свободный текст",
                      "Напишите 10–12 строк любого текста: это даёт естественные соединения и ритм.")
    top = MARGIN + 40
    for i in range(17):
        y = top + i * 8 * MM
        if y > PAGE_H - MARGIN - 8:
            break
        page.draw_line((MARGIN + 6, y), (PAGE_W - MARGIN - 6, y), color=(0.75, 0.80, 0.90), width=0.4)

    try:
        doc.subset_fonts()
    except Exception:
        pass
    doc.save(out)
    mapping = {
        "page_w": 210.0, "page_h": 297.0, "margin": 12.0,
        "cell_h": 22.0, "gap": 3.0, "practice": 3,
        "top": round((MARGIN + 36) / MM, 3),
        "pages": PAGE_MAP,
    }
    map_path = os.path.splitext(out)[0] + ".map.json"
    with open(map_path, "w", encoding="utf-8") as fh:
        json.dump(mapping, fh, ensure_ascii=False, indent=1)
    print("specimen:", out)
    print("map     :", map_path, "(", len(PAGE_MAP), "pages )")
    print("written", out, len(doc), "pages")
    doc.close()


if __name__ == "__main__":
    main()
