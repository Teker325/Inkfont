# Ремонт однолинейного SVG-шрифта

## Диагностика (1 минута)

```powershell
& $py -c "from lxml import etree; r=etree.parse(SRC).getroot()"  # или скрипт ниже
```

Проверить по исходнику:

1. `horiz-adv-x` у глифов: любые `<= 0` — сломанная метрика. Типичный шаблон:
   `adv = правильное − 1000*k`, у цифр `0`–`9` и `) , - . :` сразу.
2. Набор символов: нет `"` (U+0022) и U+00A0 — обычная проблема таких файлов.
3. Команды в `d`: если только `M/L/Z` и тысячи точек на глиф — это polyline-обводка.
4. Толщина «ленты»: `t = 2*area/perimeter` по контуру. `t ≈ 15…20` юнитов при
   upem 1000 — тонкая лента, её скелет = осевая линия пера.
5. `font-face`: `units-per-em`, `ascent`, `descent`, `cap-height`.
6. Масштаб: медиана высоты заглавных. В наборе Хёрши `cap-height = 662`,
   поэтому `scale = 662 / cap_units`.

## Конвейер

`scripts/font_repair.py`:

- `parse_contours` — разбор `M/L/Z` в список контуров;
- `contour_centerline(contour, n=400, trim=0.07, smooth=2, eps=0.8)` —
  ресемплинг замкнутого контура, усреднение двух половин ленты, Chaikin,
  Ramer–Douglas–Peucker. Работает, потому что лента постоянной ширины;
- `advance = ширина осевой + side_bearing` (по умолчанию 32 юнита);
- `cap-height` → 662 (флаг `--cap`);
- точка `.` — маленькая окружность (из пятна скелет даёт крючок);
- `"` собирается из двух апострофов; тире — растянутый дефис.

Флаги: `--side-bearing`, `--cap`, `--family`, `--out`.

## Проверка

```powershell
& $py scripts\validate_svgfont.py out\Name.svg
```

Ожидаемо: `family=… glyphs=99`, `OK: font is structurally valid for Hershey Text`,
все advance > 0, нет пустых `d` кроме пробела и NBSP.

Затем прогон через реальный `hershey.py` (см. SKILL.md) и рендер:

```powershell
& "C:\Program Files\Inkscape\bin\inkscape.exe" probe.svg `
    --export-type=png --export-filename=probe.png --export-width=2000
```

Inkscape иногда «моргает» на первом экспорте — повторять до 5 раз.

## Установка в Inkscape

1. Скопировать `out\Name.svg` в
   `C:\Program Files\Inkscape\share\inkscape\extensions\svg_fonts\`.
2. В `hershey.inx` перед `<option value="other">` добавить
   `<option value="Name" translatable="no">Name</option>`;
   заранее сделать `hershey.inx.bak`.
3. Перезапустить Inkscape: `Расширения → Текст → Текст Хёрши → Font face`.

Без правки `.inx` работает вариант «Other name/path» с полным путём к файлу.

## Что остаётся «как в источнике»

- `«`/`»` на разных высотах (частая ошибка исходников) — двигать только по
  согласованию.
- Пропорции: если `x-height / cap-height` сильно отличается от 0.5–0.6, буквы
  выглядят вытянутыми; лечится не масштабом, а перерисовкой.
- Отсутствующие `№`, `%`, `…`, латиница — только дорисовывать.
