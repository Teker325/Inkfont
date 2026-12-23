/* Inkfont — lightweight RU/EN localization engine & dictionary. */
(function () {
  "use strict";
  const Ink = (window.Ink = window.Ink || {});
  const STORAGE_KEY = "inkfont.lang";

  let currentLang = "ru";
  try {
    const qLang = new URLSearchParams(window.location.search).get("lang");
    if (qLang === "en" || qLang === "ru") {
      currentLang = qLang;
    } else {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === "en" || saved === "ru") currentLang = saved;
    }
  } catch (_e) { /* ignore */ }

  Ink.lang = () => currentLang;
  Ink.isEn = () => currentLang === "en";
  Ink.t = (ru, en) => (currentLang === "en" ? en : ru);

  /* Exact RU -> EN dictionary (covers UI chrome, screens, server validation & specimen groups). */
  const DICT = {
    // Topbar & sidebar
    "студия однолинейных шрифтов": "single-line font studio",
    "Библиотека": "Library",
    "Обзор": "Overview",
    "Обзор шрифта": "Font overview",
    "Редактор глифов": "Glyph editor",
    "Создание": "Create",
    "Из прописей": "From specimen",
    "Из TTF": "From TTF",
    "Ремонт шрифта": "Repair font",
    "Шрифт": "Font",
    "Варианты букв": "Letter variants",
    "Экспорт": "Export",
    "Открыть шрифт": "Open font",
    "локально": "local",
    "Открыть папку с данными": "Open data folder",
    "Как это работает": "How it works",
    "Помощь": "Help",
    "Закрыть Inkfont": "Quit Inkfont",
    "Закрыть приложение": "Quit application",
    "Переключить язык (RU / EN)": "Switch language (RU / EN)",
    "Приложение работает локально, данные в папке data": "Runs locally; data is stored in the data folder",

    // Library
    "БИБЛИОТЕКА": "LIBRARY",
    "Шрифт-студия": "Font Studio",
    "Создавайте однолинейные шрифты из прописей, чините поломанные SVG и правьте каждую букву по узлам — без Inkscape.":
      "Build single-line fonts from specimens, repair broken SVGs, and edit every glyph node by node — without Inkscape.",
    "Открыть SVG-шрифт": "Open SVG font",
    "Создать из прописей": "From specimen",
    "Починить": "Repair",
    "шрифтов в библиотеке": "fonts in library",
    "глифов всего": "total glyphs",
    "средняя проверка": "average score",
    "данных приложения": "app data",
    "Перетащите SVG-файл в окно, чтобы открыть шрифт": "Drop an SVG file here to open a font",
    "Библиотека пуста": "Library is empty",
    "Откройте SVG-шрифт, создайте его из прописей или почините поломанный файл.":
      "Open an SVG font, build one from specimens, or repair a broken file.",
    "5 вариантов": "5 variants",
    "образец": "sample",
    "импорт": "imported",
    "ремонт": "repaired",
    "из скана": "from scan",
    "копия": "copy",

    // Overview & metrics
    "Метрики шрифта": "Font metrics",
    "Измерено по чернилам, а не по атрибутам файла": "Measured from ink bounds, not file attributes",
    "низ": "descender",
    "узлов": "nodes",
    "штрихов": "strokes",
    "глифов": "glyphs",
    "базовая": "baseline",
    "хвосты": "descenders",
    "Проверка": "Validation",
    "То, что важно для пера и листа": "What matters for the pen and sheet",
    "из 100": "of 100",
    "Структурно всё в порядке": "Structurally sound",
    "Есть критичные ошибки": "Critical errors found",
    "Сначала исправьте ошибки — на листе они видны сразу.": "Fix errors first — they show up immediately on paper.",
    "Можно писать на листе; замечания ниже косметические.": "Ready to plot; the notices below are cosmetic.",
    "ширины": "advances",
    "заглавные": "capitals",
    "строчные на линию": "lowercase baseline",
    "нормировать строчные": "normalize lowercase",
    "узлы": "nodes",
    "штрихи": "strokes",
    "точки": "dots",
    "наклон": "slant",
    "Дублировать": "Duplicate",
    "Название": "Rename",
    "Замечания и быстрые исправления": "Issues & quick fixes",
    "Каждое действие обратимо: перед правкой сохраняется версия": "Every action is reversible: a revision is saved beforehand",
    "Перепроверить": "Recheck",
    "исправить": "fix",
    "Проверка не нашла проблем: шрифт готов к листу.": "No issues found: the font is ready for plotting.",
    "Покрытие символов": "Character coverage",
    "Клик по букве открывает её в редакторе": "Click a character to open it in the editor",
    "полный набор": "complete set",
    "Заглавные": "Uppercase",
    "Строчные": "Lowercase",
    "Цифры": "Digits",
    "Знаки": "Punctuation",
    "Латиница": "Latin",
    "Проба на тетрадном листе": "Notebook sheet proof",
    "Так текст ляжет под перо: базовые линии, рост строчных, связки": "How text lays out under the pen: baselines, x-height, joins",
    "варианты букв": "letter variants",
    "связки": "joins",
    "Текст пробы": "Proof text",
    "x-height, мм": "x-height, mm",
    "шаг, мм": "pitch, mm",
    "строк": "lines",
    "Показать": "Render",
    "Высота строчных 4 мм и шаг 8 мм — параметры стандартного тетрадного листа A4. Линии сетки включены для визуальной проверки посадки.":
      "4 mm x-height and 8 mm line spacing match a standard ruled A4 sheet. Grid lines are shown for alignment checks.",
    "О шрифте": "About font",
    "Паспорт файла и происхождение": "File info and origin",
    "Семейство": "Family",
    "Источник": "Source",
    "Глифов": "Glyphs",
    "Штрихов": "Strokes",
    "Узлов": "Nodes",
    "Среднее на глиф": "Avg per glyph",
    "собран": "built",
    "нет": "none",
    "устарел (нужна пересборка)": "stale (rebuild needed)",
    "Сверка с исходным TTF": "Source TTF comparison",
    "Серые контуры исходника и красные осевые линии Inkfont — для визуальной проверки качества":
      "Gray source outlines vs. red Inkfont centerlines for visual quality review",

    // Validation messages from fontcore.py
    "Отрицательная или нулевая ширина": "Negative or zero advance",
    "При отрицательном horiz-adv-x буквы наползают друг на друга.": "Negative horiz-adv-x causes overlapping letters.",
    "Контур missing-glyph внутри глифа": "missing-glyph outline inside glyph",
    "На листе вместо буквы появится прямоугольная рамка.": "A rectangular box will be plotted instead of the letter.",
    "Пустые глифы": "Empty glyphs",
    "Символы есть в файле, но не содержат штрихов.": "Characters exist in the file but contain no strokes.",
    "Недостающие символы": "Missing characters",
    "Этих символов нет в шрифте — на листе останутся пропуски.": "These characters are missing — gaps will appear on the page.",
    "Заглавные выше общего роста": "Capitals taller than cap-height",
    "Такие буквы срезаются сверху на листе. Выровняйте по базовой линии и росту.": "Tall capitals may clip at the top. Align them to baseline and cap-height.",
    "Заглавные заметно ниже остальных": "Capitals noticeably shorter",
    "Проверьте масштаб этих букв.": "Check the scale of these letters.",
    "Строчные висят над строкой": "Lowercase floating above baseline",
    "Низ буквы выше базовой линии: на листе будет казаться, что буква подпрыгнула.": "Glyph bottom sits above the baseline.",
    "Высокие строчные выше заглавных": "Tall lowercase above capitals",
    "Хвостик б/в/ё/й может задевать строку выше.": "Ascenders may touch the line above.",
    "Слишком широкие пробелы после букв": "Oversized spaces after letters",
    "В тексте появятся дыры. Уменьшите advance у этих глифов.": "Gaps will appear in text. Reduce advance on these glyphs.",
    "Много узлов": "Too many nodes",
    "Плоттер будет часто останавливаться. Проредите узлы без потери формы.": "The plotter will stutter. Simplify nodes without losing shape.",
    "Много отдельных штрихов": "Too many separate strokes",
    "Каждый штрих — подъём пера. Склейте обрывки.": "Each stroke lifts the pen. Join fragments.",
    "Точки нарисованы колечком": "Dots drawn as rings",
    "Перо обведёт точку по кругу. Заливка спиралью делает точку плотной.": "The pen will trace a hollow circle. Spiral fill makes dots solid.",

    // Specimen creation
    "Шрифт из прописей": "Font from specimen",
    "Сгенерируйте бланк с нужными группами символов, заполните его от руки, отсканируйте и соберите шрифт. Прописи и карта страниц создаются вместе — OCR не нужен.":
      "Generate a sheet with the character groups you need, fill it by hand, scan it, and build a font. Sheet and cell map are created together — no OCR needed.",
    "Прописи": "Specimen",
    "Скан": "Scan",
    "Сборка": "Build",
    "Готово": "Done",
    "1. Прописи и карта страниц": "1. Specimen & cell map",
    "PDF на A4 с крестиками для калибровки и выбранными группами символов": "A4 PDF with registration crosses and selected character groups",
    "Имя владельца почерка": "Handwriting owner name",
    "Создать PDF": "Create PDF",
    "Стандартные": "Default",
    "+ Химия / математика": "+ Chem / Math",
    "Только спецсимволы": "Extra symbols only",
    "Все группы": "All groups",
    "2. Скан заполненных прописей": "2. Scan of filled specimen",
    "PDF со сканера или фотографии страниц. Скан должен быть сделан по этим прописям": "Scanned PDF or page photos. Must match this specimen",
    "Перетащите PDF или фотографии": "Drop PDF or photos",
    "PDF · JPG · PNG · несколько страниц подряд": "PDF · JPG · PNG · multiple pages in order",
    "убрать": "clear",
    "3. Сборка шрифта": "3. Build font",
    "Разбор клеток, метрики, TTF и пять вариантов на букву": "Cell extraction, metrics, TTF, and five variants per letter",
    "Название шрифта": "Font name",
    "Разрешение скана": "Scan resolution",
    "Собрать": "Build",
    "Что понадобится": "What you need",
    "Открыть шрифт": "Open font",
    "Проверить глифы": "Inspect glyphs",

    // Specimen groups
    "Кириллица": "Cyrillic",
    "Латиница (English)": "Latin (English)",
    "Цифры и базовая пунктуация": "Digits & basic punctuation",
    "Скобки и знаки ASCII": "Brackets & ASCII symbols",
    "Греческий алфавит": "Greek alphabet",
    "Стрелки (химия и схемы)": "Arrows (chemistry & diagrams)",
    "Верхние индексы": "Superscripts",
    "Нижние индексы": "Subscripts",
    "Математика и физика": "Math & physics",
    "Типографика и маркеры": "Typography & bullets",
    "Соединения, слова и текст": "Joins, words & free text",
    "4 листа практики (рус. связки)": "4 practice sheets (Russian joins)",

    // Repair & From TTF
    "Ремонт": "Repair",
    "Починить SVG-шрифт": "Repair SVG font",
    "Поломанный «ленточный» шрифт из SVG: контуры-ленты превращаются в осевые линии, отрицательные ширины исправляются, точки и кавычки восстанавливаются.":
      "Broken ribbon-outline SVG font: closed ribbons become single centerlines, negative advances are fixed, dots and quotes are restored.",
    "Файл поломанного шрифта": "Broken font file",
    "SVG из старого генератора, Inkscape или чужой программы": "SVG from an older generator, Inkscape, or third-party tool",
    "Перетащите поломанный SVG": "Drop a broken SVG",
    "или нажмите, чтобы выбрать файл": "or click to browse",
    "Демо": "Demo",
    "Что лечится": "What gets fixed",
    "Сделать однолинейный шрифт из TTF/OTF": "Convert TTF/OTF to single-line font",
    "Загрузите обычный шрифт: контуры растрируются, из них вытягивается осевая линия пера. Подходит для рукописных и тонких шрифтов.":
      "Upload a regular font: outlines are rasterized and skeletonized into single pen strokes. Best for handwriting and thin fonts.",
    "Исходный TTF": "Source TTF",
    "Лучше всего работают рукописные и тонкие однолинейные шрифты": "Works best with handwriting and thin monoline fonts",
    "Перетащите TTF/OTF": "Drop TTF / OTF",
    "Название шрифта в библиотеке": "Font name in library",
    "Набор символов": "Character set",
    "Кириллица + латиница + цифры и знаки": "Cyrillic + Latin + digits & punctuation",
    "Только кириллица + цифры и знаки": "Cyrillic + digits & punctuation only",
    "Только латиница + цифры и знаки": "Latin + digits & punctuation only",
    "Все символы из cmap (может быть долго)": "All cmap characters (may take longer)",
    "Сразу сделать 5 вариантов букв": "Generate 5 letter variants right away",
    "Собрать контурный TTF для Word": "Build outlined TTF for Word",
    "Преобразовать в однолинейный": "Convert to single-line",
    "Что произойдёт": "How it works",
    "Редактор": "Editor",

    // Variants & Export
    "Пять начертаний одной буквы с одинаковым advance: строка не плывёт, а текст перестаёт выглядеть штампованным.":
      "Five variations per letter with identical advance: lines never drift and text looks naturally handwritten.",
    "Новые (различнее)": "Vivid (more variation)",
    "Старые (похожее)": "Classic (subtle)",
    "Пересоздать": "Regenerate",
    "Удалить": "Delete",
    "начертаний на букву": "variants per letter",
    "букв с вариантами": "letters with variants",
    "стиль вариантов": "variant style",
    "Вариантов пока нет": "No variants yet",
    "Создать 5 вариантов": "Create 5 variants",
    "базовое · 1 · 2 · 3 · 4": "base · 1 · 2 · 3 · 4",
    "SVG — для «Текста Хёрши» и плоттера, TTF — для Word. При каждом экспорте приложение спросит, куда сохранить файл.":
      "SVG — for Inkscape Hershey Text and pen plotters, TTF — for Word. Each export asks where to save.",
    "Скачать комплект": "Download ZIP bundle",
    "Файлы шрифта": "Font files",
    "Скачиваются сразу, без сборки": "Ready to download immediately",
    "SVG-шрифт": "SVG font",
    "однолинейный · для Inkscape и G-code": "single-line · for Inkscape & G-code",
    "собран · контур пера 0,45 мм": "built · 0.45 mm pen outline",
    "ещё не собран": "not built yet",
    "устарел · пересоберите справа перед скачиванием": "stale · rebuild on the right before downloading",
    "не созданы": "not created",
    "Создать": "Create",
    "Лист глифов": "Glyph sheet",
    "TTF для Word": "TTF for Word",
    "Контур строится вокруг линии пера; пробел и NBSP добавляются всегда": "Outline is built around the pen path; space and NBSP are always included",
    "Имя семейства": "Family name",
    "Перо, мм": "Pen, mm",
    "Собрать TTF": "Build TTF",
    "Пересобрать TTF": "Rebuild TTF",
    "Толще перо — жирнее контур в Word. Для плоттера используйте SVG: в TTF контур состоит из двух линий.":
      "Thicker pen means bolder strokes in Word. For plotters use SVG — TTF outlines consist of double lines.",
    "Проверка перед экспортом": "Pre-export check",
    "Критичных ошибок нет": "No critical errors",
    "Есть ошибки — проверьте лист": "Errors found — check the proof",
    "Символов": "Characters",
    "Нет в наборе": "Missing",
    "Узлов на глиф": "Nodes / glyph",
    "Всё чисто": "All clean",
    "Куда положить": "Where to install",
    "Открыть папку": "Open folder",

    // Editor
    "Глифы": "Glyphs",
    "Глиф": "Glyph",
    "Найти букву": "Find glyph",
    "Все": "All",
    "Русские заглавные": "Cyrillic upper",
    "Русские строчные": "Cyrillic lower",
    "Латинские": "Latin",
    "Замечания": "Issues",
    "Пустые": "Empty",
    "Клавиши": "Shortcuts",
    "сохранено": "saved",
    "есть правки": "unsaved",
    "сохранение…": "saving…",
    "не сохранено": "not saved",
    "Сохранить": "Save",
    "как новый…": "save as…",
    "версии": "history",
    "Соединение штрихов": "Join strokes",
    "линией": "by line",
    "сварить": "weld",
    "замкнуть": "close loop",
    "авто ≤32": "auto ≤32",
    "выделить все": "select all",
    "снять": "clear",
    "Метрики": "Metrics",
    "ширина": "advance",
    "юнитов": "units",
    "по ширине": "fit width",
    "узлы · штрихи": "nodes · strokes",
    "высота / x-height": "height / x-height",
    "Сдвиг, масштаб и наклон": "Shift, scale & slant",
    "Сдвинуть": "Shift",
    "Масштабировать": "Scale",
    "Наклонить": "Slant",
    "на линию": "to baseline",
    "рост строчных": "to x-height",
    "рост заглавных": "to cap-height",
    "Геометрия": "Geometry",
    "проредить": "simplify",
    "сгладить": "smooth",
    "разъединить": "split",
    "удалить глиф": "delete glyph",
    "Отмена": "Cancel",
    "Продолжить": "Continue",
    "Понятно": "Got it",
    "Позже": "Later",
    "Применить": "Apply",
    "Версия устарела": "Version outdated",
    "Обновиться": "Update",
    "Открыть GitHub": "Open GitHub",
    "готово": "done",
    "работаю": "working",
    "остановлено": "stopped",
  };

  /* Regex patterns for dynamic RU strings rendered into English UI. */
  const PATTERNS = [
    [/^(\d+)\s+глифов$/i, "$1 glyphs"],
    [/^(\d+)\s+штрихов$/i, "$1 strokes"],
    [/^(\d+)\s+узлов$/i, "$1 nodes"],
    [/^(\d+)\s+ошибок$/i, "$1 errors"],
    [/^(\d+)\s+замечаний$/i, "$1 warnings"],
    [/^(\d+)\s+советов$/i, "$1 tips"],
    [/^нет\s+(\d+)$/i, "$1 missing"],
    [/^лист\s+(\d+)$/i, "page $1"],
    [/^Лист\s+(\d+)$/i, "Page $1"],
    [/^История\s+\((\d+)\)$/i, "History ($1)"],
    [/^(\d+)\s+начертаний$/i, "$1 variants"],
    [/^Есть\s+v(.+)$/i, "v$1 available"],
    [/^Доступна версия\s+v(.+)$/i, "Version v$1 available"],
    [/^Шрифт-студия$/i, "Font Studio"],
  ];

  Ink.tr = (text) => {
    if (currentLang !== "en" || text == null) return text;
    const raw = String(text);
    const trimmed = raw.trim();
    if (!trimmed) return raw;
    if (Object.prototype.hasOwnProperty.call(DICT, trimmed)) {
      return raw.replace(trimmed, DICT[trimmed]);
    }
    for (let i = 0; i < PATTERNS.length; i++) {
      const [re, rep] = PATTERNS[i];
      if (re.test(trimmed)) return raw.replace(trimmed, trimmed.replace(re, rep));
    }
    return raw;
  };

  Ink.translateDom = (root) => {
    if (currentLang !== "en" || !root) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = [];
    let n;
    while ((n = walker.nextNode())) nodes.push(n);
    for (let i = 0; i < nodes.length; i++) {
      const node = nodes[i];
      const parent = node.parentElement;
      if (!parent || parent.tagName === "SCRIPT" || parent.tagName === "STYLE" || parent.tagName === "CODE") continue;
      const orig = node.nodeValue;
      const next = Ink.tr(orig);
      if (next !== orig) node.nodeValue = next;
    }
    const attrs = ["title", "placeholder", "aria-label"];
    root.querySelectorAll("[title],[placeholder],[aria-label]").forEach((el) => {
      attrs.forEach((a) => {
        const v = el.getAttribute(a);
        if (v) {
          const next = Ink.tr(v);
          if (next !== v) el.setAttribute(a, next);
        }
      });
    });
  };

  Ink.applyStaticI18n = () => {
    document.documentElement.lang = currentLang;
    document.title = Ink.t("Inkfont — студия однолинейных шрифтов", "Inkfont — Single-Line Font Studio");
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const ru = el.getAttribute("data-i18n-ru") || el.textContent;
      if (!el.getAttribute("data-i18n-ru")) el.setAttribute("data-i18n-ru", ru);
      const en = el.getAttribute("data-i18n");
      el.textContent = currentLang === "en" ? en : ru;
    });
    document.querySelectorAll("[data-i18n-title]").forEach((el) => {
      const ru = el.getAttribute("data-i18n-title-ru") || el.getAttribute("title") || "";
      if (!el.getAttribute("data-i18n-title-ru")) el.setAttribute("data-i18n-title-ru", ru);
      const en = el.getAttribute("data-i18n-title");
      el.setAttribute("title", currentLang === "en" ? en : ru);
    });
    const langBtn = document.getElementById("btnLang");
    if (langBtn) {
      langBtn.textContent = currentLang === "en" ? "EN" : "RU";
      langBtn.classList.toggle("is-en", currentLang === "en");
    }
  };

  Ink.setLang = (lang) => {
    const next = lang === "en" ? "en" : "ru";
    if (next === currentLang) return;
    currentLang = next;
    try { localStorage.setItem(STORAGE_KEY, next); } catch (_e) { /* ignore */ }
    Ink.applyStaticI18n();
    if (Ink.app && Ink.app.onLangChanged) Ink.app.onLangChanged(next);
  };
})();
