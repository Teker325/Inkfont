/* Inkfont — glyph editor: node dragging, metrics, undo and autosave. */
(function () {
  "use strict";
  const Ink = window.Ink;
  const E = (Ink.editor = { active: false });

  let S = null;               // editor session
  let raf = 0;

  const FILTERS = [
    ["all", "Все"],
    ["upper", "Заглавные"],
    ["lower", "Строчные"],
    ["digit", "Цифры"],
    ["punct", "Знаки"],
    ["latin", "Латиница"],
  ];

  const isUpper = (ch) => /^[А-ЯЁA-Z]$/.test(ch);
  const isLower = (ch) => /^[а-яёa-z]$/.test(ch);
  const isDigit = (ch) => /^[0-9]$/.test(ch);
  const isLatin = (ch) => /^[A-Za-z]$/.test(ch);
  const isPunct = (ch) => !isUpper(ch) && !isLower(ch) && !isDigit(ch) && !/\s/.test(ch);

  const clone = (v) => JSON.parse(JSON.stringify(v));
  const getChar = (g) => (g && g.char) || "";

  function category(ch) {
    if (isUpper(ch)) return "upper";
    if (isLower(ch)) return "lower";
    if (isDigit(ch)) return "digit";
    if (isPunct(ch)) return "punct";
    return "other";
  }

  /* ------------------------------------------------------------------ rdp */
  function segDist(p, a, b) {
    let dx = b[0] - a[0], dy = b[1] - a[1];
    if (dx === 0 && dy === 0) return Math.hypot(p[0] - a[0], p[1] - a[1]);
    let t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy);
    t = Math.max(0, Math.min(1, t));
    return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
  }
  function rdp(points, eps) {
    if (points.length < 3) return points.slice();
    const keep = new Uint8Array(points.length);
    keep[0] = keep[points.length - 1] = 1;
    const stack = [[0, points.length - 1]];
    while (stack.length) {
      const [i, j] = stack.pop();
      if (j <= i + 1) continue;
      let best = -1, idx = -1;
      for (let k = i + 1; k < j; k++) {
        const d = segDist(points[k], points[i], points[j]);
        if (d > best) { best = d; idx = k; }
      }
      if (idx >= 0 && best > eps) { keep[idx] = 1; stack.push([i, idx], [idx, j]); }
    }
    return points.filter((_, i) => keep[i]);
  }

  function isDot(sp) {
    if (!sp.closed) return false;
    const pts = sp.points || [];
    if (pts.length < 5) return false;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    pts.forEach((p) => { x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]); });
    const w = x1 - x0, h = y1 - y0;
    return w > 8 && h > 8 && w < 125 && h < 125 && Math.abs(w - h) <= 0.55 * Math.max(w, h);
  }

  function bboxOf(sp) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    (sp || []).forEach((s) => (s.points || []).forEach((p) => {
      x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]);
      x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]);
    }));
    return Number.isFinite(x0) ? [x0, y0, x1, y1] : null;
  }

  /* ------------------------------------------------------------------ mount */
  E.mount = async function (host, fid, char) {
    await E.unmount(true);
    const detail = await Ink.api.font(fid);
    const font = detail.font;
    const glyphs = detail.glyphs.slice().sort((a, b) => {
      const ac = a.char.codePointAt(0) || 0, bc = b.char.codePointAt(0) || 0;
      return ac - bc;
    });
    const byChar = new Map(glyphs.map((g) => [g.char, g]));
    S = {
      fid, detail, font, metrics: detail.metrics, glyphs, byChar,
      char: null, glyph: null, subpaths: [], advance: 0,
      view: { s: 1, tx: 0, ty: 0 },
      selected: null, selectedB: null, selection: [], marquee: null,
      tool: "select", filter: "all", query: "", drawSi: null,
      undo: [], redo: [], dirty: false, editSeq: 0, saving: false, saveTimer: null,
      fitDone: false, moved: false, space: false,
      W: 800, H: 600, ready: false,
    };

    host.innerHTML = `
      <div class="editor" id="editorRoot">
        <section class="editor-pane glyphs-pane">
          <div class="pane-head"><h3>Глифы</h3><span class="faint" id="glyphCount"></span>
            <button class="icon-btn" id="btnAddGlyph" type="button" title="Добавить новый символ в шрифт" style="width:26px;height:26px">${Ink.icon("plus")}</button></div>
          <div class="glyph-tools">
            <input class="input" id="glyphSearch" placeholder="Найти букву" autocomplete="off" spellcheck="false">
            <select class="select" id="glyphFilter">${FILTERS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
          </div>
          <div class="glyph-grid" id="glyphGrid"></div>
        </section>

        <section class="editor-pane canvas-pane">
          <div class="canvas-toolbar">
            <div class="tool-group">
              <button class="tool-btn active" data-tool="select" type="button" title="Выбор и перетаскивание узлов (V)">${Ink.icon("cursor")}</button>
              <button class="tool-btn" data-tool="draw" type="button" title="Нарисовать новый штрих по точкам (P); Enter/Esc — завершить штрих">${Ink.icon("pen")}</button>
              <button class="tool-btn" data-tool="add" type="button" title="Добавить узел на штрих (A)">${Ink.icon("node")}</button>
              <button class="tool-btn" data-tool="join" type="button" title="Соединить два конца (L): кликните по одному, затем по другому">${Ink.icon("link")}</button>
              <button class="tool-btn" data-tool="split" type="button" title="Разъединить штрих в узле (K)">${Ink.icon("scissors")}</button>
            </div>
            <div class="tool-sep"></div>
            <div class="tool-group">
              <button class="tool-btn" id="btnUndo" type="button" title="Отменить (Ctrl+Z)">${Ink.icon("undo")}</button>
              <button class="tool-btn" id="btnRedo" type="button" title="Вернуть (Ctrl+Y)">${Ink.icon("redo")}</button>
            </div>
            <div class="tool-sep"></div>
            <button class="tool-btn" id="btnFit" type="button" title="Вписать глиф (F)">${Ink.icon("fit")}</button>
            <button class="tool-btn" id="btnGrid" type="button" title="Сетка">${Ink.icon("grid")}</button>
            <div class="tool-sep"></div>
            <button class="tool-btn hotkeys-btn" id="btnHotkeys" type="button" title="Все комбинации клавиш (?)">${Ink.icon("help")}<span>Клавиши</span></button>
            <div class="canvas-zoom">
              <button class="tool-btn" id="btnZoomOut" type="button" title="Уменьшить">${Ink.icon("zoom-out")}</button>
              <span class="zoom-label" id="zoomLabel">100%</span>
              <button class="tool-btn" id="btnZoomIn" type="button" title="Увеличить">${Ink.icon("zoom-in")}</button>
            </div>
          </div>
          <div class="canvas-host" id="canvasHost">
            <svg id="glyphCanvas" xmlns="http://www.w3.org/2000/svg">
              <g id="scene">
                <g id="gridG"></g>
                <g id="guidesG"></g>
                <g id="inkG"></g>
                <g id="nodesG"></g>
              </g>
            </svg>
            <div class="canvas-badge" id="canvasBadge">—</div>
            <div class="canvas-hint" id="canvasHint">${Ink.t("Shift+клик — добавить узел · Shift+протяжка — рамка · перетаскивание — группа · J — соединить · K — разъединить", "Shift+click — toggle node · Shift+drag — marquee · drag — move group · J — join · K — split")}</div>
          </div>
          <div class="canvas-foot">
            <span id="cursorPos">x 0 · y 0</span>
            <span id="nodeCount">узлов 0</span>
            <span class="grow"></span>
            <span class="save-state" id="saveState"><span class="dot"></span><span>сохранено</span></span>
          </div>
        </section>

        <aside class="editor-pane inspector">
          <div class="pane-head"><h3>Глиф</h3><button class="icon-btn" id="btnCloseEditor" type="button" title="К обзору шрифта">${Ink.icon("x")}</button></div>
          <div class="inspector-body" id="inspector"></div>
        </aside>
      </div>`;

    S.host = host;
    S.svg = Ink.qs("#glyphCanvas", host);
    S.scene = Ink.qs("#scene", host);
    S.gridG = Ink.qs("#gridG", host);
    S.guidesG = Ink.qs("#guidesG", host);
    S.inkG = Ink.qs("#inkG", host);
    S.nodesG = Ink.qs("#nodesG", host);
    S.gridEl = Ink.qs("#glyphGrid", host);

    bindUi();
    renderGrid();
    const rect0 = Ink.qs("#canvasHost", host).getBoundingClientRect();
    S.W = Math.max(100, rect0.width);
    S.H = Math.max(100, rect0.height);
    const initial = char
      ? char
      : (glyphs.find((g) => !g.empty && g.char !== " ") || glyphs[0] || {}).char;
    await selectChar(initial, true);
    resize();
    E.active = true;
  };

  E.unmount = async function (silent) {
    const sess = S;
    if (sess && sess.saveTimer) clearTimeout(sess.saveTimer);
    if (sess && sess.ro) { try { sess.ro.disconnect(); } catch (_e) { /* ignore */ } }
    E.active = false;
    if (!silent && S === sess) S = null;
    if (sess && (sess.dirty || sess.saving)) {
      await flushSave(sess);
    }
  };

  /* ------------------------------------------------------------------ bind */
  function bindUi() {
    const host = S.host;
    Ink.qs("#glyphSearch", host).addEventListener("input", (e) => {
      S.query = e.target.value.trim().toLowerCase();
      applyFilter();
    });
    Ink.qs("#glyphFilter", host).addEventListener("change", (e) => {
      S.filter = e.target.value;
      applyFilter();
    });
    Ink.qs("#btnAddGlyph", host).addEventListener("click", async () => {
      const val = await Ink.prompt("Добавить символ", "", {
        text: "Введите отсутствующий символ (например Ё, №, % или латинскую букву), чтобы нарисовать его на холсте.",
        label: "Символ",
        action: "Открыть",
      });
      if (!val) return;
      const ch = Array.from(val.trim())[0] || val.trim();
      if (!ch) return;
      await selectChar(ch, true);
      if (!S.subpaths.length) setTool("draw");
    });
    Ink.qs("#glyphGrid", host).addEventListener("click", (e) => {
      const cell = e.target.closest(".glyph-cell");
      if (cell) selectChar(cell.dataset.char);
    });
    host.querySelectorAll("[data-tool]").forEach((btn) => {
      btn.addEventListener("click", () => setTool(btn.dataset.tool));
    });
    Ink.qs("#btnUndo", host).addEventListener("click", undo);
    Ink.qs("#btnRedo", host).addEventListener("click", redo);
    Ink.qs("#btnFit", host).addEventListener("click", fit);
    Ink.qs("#btnGrid", host).addEventListener("click", () => {
      S.showGrid = !S.showGrid;
      Ink.qs("#btnGrid", host).classList.toggle("active", S.showGrid);
      draw();
    });
    Ink.qs("#btnHotkeys", host).addEventListener("click", showHotkeysModal);
    Ink.qs("#btnZoomIn", host).addEventListener("click", () => zoomAt(1.25, S.W / 2, S.H / 2));
    Ink.qs("#btnZoomOut", host).addEventListener("click", () => zoomAt(0.8, S.W / 2, S.H / 2));
    Ink.qs("#btnCloseEditor", host).addEventListener("click", async () => {
      if (!S) return;
      const fid = S.fid;
      await E.unmount();
      Ink.app.go(`#/font/${fid}/overview`);
    });
    S.showGrid = true;
    Ink.qs("#btnGrid", host).classList.add("active");

    const svg = S.svg;
    svg.addEventListener("pointerdown", onDown);
    svg.addEventListener("pointermove", onMove);
    svg.addEventListener("pointerup", onUp);
    svg.addEventListener("pointercancel", onUp);
    svg.addEventListener("pointerleave", () => {
      if (!S.drag && !S.pan) Ink.qs("#cursorPos").textContent = "x — · y —";
    });
    svg.addEventListener("wheel", onWheel, { passive: false });
    svg.addEventListener("dblclick", onDblClick);
    const ro = new ResizeObserver(() => {
      if (E.active && S && S.host && document.body.contains(S.host)) resize();
    });
    ro.observe(Ink.qs("#canvasHost", host));
    S.ro = ro;
    if (!E._keys) {
      E._keys = true;
      window.addEventListener("keydown", onKeyDown);
      window.addEventListener("keyup", (e) => { if (S && e.code === "Space") S.space = false; });
    }
  }

  function setTool(tool) {
    S.tool = tool;
    S.drawSi = null;
    S.host.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("active", b.dataset.tool === tool));
    const badge = Ink.qs("#canvasBadge");
    if (badge) {
      if (tool === "draw") badge.textContent = "Рисование: кликайте точки нового штриха (Enter/Esc — завершить)";
      else if (tool === "join") badge.textContent = "Соединение: кликните два конца штрихов";
      else if (tool === "split") badge.textContent = "Разъединение: кликните узел штриха";
      else if (tool === "add") badge.textContent = "Добавление: клик по штриху";
      else if (S.char) badge.textContent = `${S.char === " " ? "пробел" : S.char} · U+${(S.char.codePointAt(0) || 0).toString(16).toUpperCase().padStart(4, "0")}`;
    }
  }

  /* ------------------------------------------------------------------ selection */
  function nodeKey(n) {
    return n.si + ":" + n.pi;
  }

  function setSelection(nodes) {
    const seen = new Set();
    const out = [];
    (nodes || []).forEach((n) => {
      if (!n || typeof n.si !== "number" || typeof n.pi !== "number") return;
      const key = nodeKey(n);
      if (seen.has(key)) return;
      seen.add(key);
      out.push({ si: n.si, pi: n.pi });
    });
    S.selection = out;
    S.selected = out[0] || null;
    S.selectedB = out.length === 2 ? out[1] : null;
  }

  function isNodeSelected(node) {
    return (S.selection || []).some((n) => n.si === node.si && n.pi === node.pi);
  }

  function toggleSelection(node) {
    const current = S.selection || [];
    const exists = current.some((n) => n.si === node.si && n.pi === node.pi);
    const next = exists
      ? current.filter((n) => !(n.si === node.si && n.pi === node.pi))
      : current.concat([{ si: node.si, pi: node.pi }]);
    setSelection(next);
  }

  function selectAllNodes() {
    const all = [];
    S.subpaths.forEach((sp, si) => {
      (sp.points || []).forEach((_p, pi) => all.push({ si, pi }));
    });
    setSelection(all);
    draw();
    renderInspector();
  }

  function startDrag(pt) {
    const nodes = (S.selection || []).map((n) => {
      const sp = S.subpaths[n.si];
      const p = sp && sp.points[n.pi];
      return p ? { si: n.si, pi: n.pi, x0: p[0], y0: p[1] } : null;
    }).filter(Boolean);
    S.drag = {
      origin: [pt.x, pt.y],
      nodes,
      moved: false,
      snapshot: snapshot(),
    };
  }

  /* ------------------------------------------------------------------ grid */
  function renderGrid() {
    const html = S.glyphs.map((g) => {
      const bad = !g.empty && (g.nodes > 260 || g.strokes > 5);
      return `<div class="glyph-cell" data-char="${Ink.attr(g.char)}" title="${Ink.attr(g.char)} · U+${(g.char.codePointAt(0) || 0).toString(16).toUpperCase()}">
        <span class="gchar">${Ink.esc(g.char === " " ? "␠" : g.char)}</span>
        ${bad ? '<span class="gdot"></span>' : ""}
        ${Ink.miniGlyph(g)}
      </div>`;
    }).join("");
    S.gridEl.innerHTML = html || `<div class="glyph-empty">В шрифте нет глифов</div>`;
    Ink.qs("#glyphCount", S.host).textContent = `${S.glyphs.length}`;
    applyFilter();
  }

  function applyFilter() {
    if (!S) return;
    let shown = 0;
    S.gridEl.querySelectorAll(".glyph-cell").forEach((cell) => {
      const ch = cell.dataset.char;
      const cat = category(ch);
      let ok = S.filter === "all" || (S.filter === "latin" ? isLatin(ch) : cat === S.filter);
      if (ok && S.filter === "latin") ok = isLatin(ch);
      if (ok && S.query) {
        const code = (ch.codePointAt(0) || 0).toString(16);
        ok = ch.toLowerCase().includes(S.query) || code.includes(S.query);
      }
      cell.hidden = !ok;
      if (ok) shown++;
    });
    Ink.qs("#glyphCount", S.host).textContent = `${shown} / ${S.glyphs.length}`;
  }

  function updateCell(g) {
    const cell = S.gridEl.querySelector(`.glyph-cell[data-char="${cssEscape(g.char)}"]`);
    if (!cell) return;
    const bad = !g.empty && (g.nodes > 260 || g.strokes > 5);
    cell.innerHTML = `<span class="gchar">${Ink.esc(g.char === " " ? "␠" : g.char)}</span>
      ${bad ? '<span class="gdot"></span>' : ""}${Ink.miniGlyph(g)}`;
  }

  function cssEscape(value) {
    return String(value).replace(/["\\]/g, "\\$&");
  }

  /* ------------------------------------------------------------------ select */
  async function selectChar(ch, fitting) {
    if (!ch || !S) return;
    if (S.dirty || S.saving) await flushSave();
    try {
      let glyphObj;
      if (S.byChar.has(ch)) {
        const res = await Ink.api.glyph(S.fid, ch);
        glyphObj = res.glyph;
      } else {
        const u = (ch.codePointAt(0) || 0).toString(16).toUpperCase().padStart(4, "0");
        glyphObj = {
          char: ch, code: `U+${u}`, name: `uni${u}`,
          advance: 460, bbox: null, strokes: 0, nodes: 0, empty: true, d: "", subpaths: [],
        };
        S.glyphs.push(clone(glyphObj));
        S.glyphs.sort((a, b) => (a.char.codePointAt(0) || 0) - (b.char.codePointAt(0) || 0));
        S.byChar.set(ch, S.glyphs.find((x) => x.char === ch));
        renderGrid();
      }
      S.char = ch;
      S.glyph = glyphObj;
      S.subpaths = clone(glyphObj.subpaths || []);
      S.advance = glyphObj.advance || 500;
      S.undo = []; S.redo = [];
      S.drawSi = null;
      setSelection([]);
      S.marquee = null;
      S.dirty = false;
      S.editSeq = 0;
      S.fitDone = false;
      S.gridEl.querySelectorAll(".glyph-cell").forEach((c) => c.classList.toggle("active", c.dataset.char === ch));
      const cell = S.gridEl.querySelector(`.glyph-cell[data-char="${cssEscape(ch)}"]`);
      if (cell) cell.scrollIntoView({ block: "nearest" });
      renderInspector();
      draw();
      updateSaveState();
      if (!S.fitDone && (fitting || true)) fit();
      Ink.qs("#canvasBadge").textContent = `${ch === " " ? "пробел" : ch} · U+${(ch.codePointAt(0) || 0).toString(16).toUpperCase().padStart(4, "0")}`;
    } catch (err) {
      Ink.toast(err.message, "err");
    }
  }

  /* ------------------------------------------------------------------ draw */
  function scheduleDraw() {
    if (raf) return;
    raf = requestAnimationFrame(() => { raf = 0; draw(); });
  }

  function draw() {
    if (!S || !S.svg) return;
    const { s, tx, ty } = S.view;
    S.scene.setAttribute("transform", `translate(${tx} ${ty}) scale(${s} ${-s})`);
    Ink.qs("#zoomLabel").textContent = Math.round(s / baseScale() * 100) + "%";
    drawGrid();
    drawGuides();
    drawInk();
    drawNodes();
    Ink.qs("#nodeCount").textContent = `узлов ${S.subpaths.reduce((n, sp) => n + (sp.points || []).length, 0)} · штрихов ${S.subpaths.filter((sp) => (sp.points || []).length > 1).length}`;
    Ink.qs("#btnUndo").disabled = !S.undo.length;
    Ink.qs("#btnRedo").disabled = !S.redo.length;
  }

  function baseScale() {
    const b = bboxOf(S.subpaths) || [-100, -200, Math.max(300, S.advance), 700];
    const pad = 70;
    const w = Math.max(80, b[2] - b[0] + pad * 2);
    const h = Math.max(80, b[3] - b[1] + pad * 2);
    return Math.min(S.W / w, S.H / h) * 0.92;
  }

  function drawGrid() {
    const g = S.gridG;
    if (!S.showGrid) { g.innerHTML = ""; return; }
    const x0 = -S.view.tx / S.view.s, x1 = (S.W - S.view.tx) / S.view.s;
    const y1 = S.view.ty / S.view.s, y0 = (S.view.ty - S.H) / S.view.s;
    let step = 50;
    const px = step * S.view.s;
    if (px < 9) step = 200; else if (px < 22) step = 100;
    const parts = [];
    const sx = Math.floor(x0 / step) * step;
    for (let x = sx; x <= x1; x += step) parts.push(`M ${x} ${y0} L ${x} ${y1}`);
    const sy = Math.floor(y0 / step) * step;
    for (let y = sy; y <= y1; y += step) parts.push(`M ${x0} ${y} L ${x1} ${y}`);
    g.innerHTML = `<path d="${parts.join(" ")}" fill="none" stroke="#16222e" stroke-width="1" vector-effect="non-scaling-stroke"/>`;
  }

  function drawGuides() {
    const g = S.guidesG;
    const xh = S.metrics.x_measured || S.metrics.x_face || 460;
    const cap = S.metrics.cap_measured || S.metrics.cap_face || 662;
    const asc = S.metrics.ascent || 800;
    const desc = S.metrics.descent || -200;
    const x0 = -S.view.tx / S.view.s, x1 = (S.W - S.view.tx) / S.view.s;
    const line = (y, color, dash, w) => `<path d="M ${x0} ${y} L ${x1} ${y}" stroke="${color}" stroke-width="${w || 1}" ${dash ? `stroke-dasharray="${dash}"` : ""} vector-effect="non-scaling-stroke"/>`;
    const advX = S.advance;
    g.innerHTML = [
      line(0, "rgba(239,128,128,.65)", "", 1.2),
      line(xh, "rgba(95,208,165,.42)", "5 4"),
      line(cap, "rgba(168,197,255,.4)", "5 4"),
      line(asc, "rgba(122,166,255,.2)", "2 5"),
      line(desc, "rgba(240,180,94,.28)", "2 5"),
      `<path d="M 0 ${desc} L 0 ${asc}" stroke="rgba(122,166,255,.45)" stroke-width="1" vector-effect="non-scaling-stroke"/>`,
      `<path d="M ${advX} ${desc} L ${advX} ${asc}" stroke="rgba(122,166,255,.35)" stroke-width="1" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>`,
    ].join("");
  }

  function drawInk() {
    const g = S.inkG;
    const parts = S.subpaths.map((sp, i) => {
      const d = Ink.glyphD([sp]);
      if (!d) return "";
      const active = S.selected && S.selected.si === i;
      return `<path d="${Ink.attr(d)}" fill="none" stroke="${active ? "#a8c5ff" : "#dfe7f2"}" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>`;
    });
    g.innerHTML = parts.join("");
  }

  function drawNodes() {
    const g = S.nodesG;
    const r = 4.2 / S.view.s;
    const sel = S.selected;
    const selB = S.selectedB;
    const selection = S.selection || [];
    const html = [];
    if (sel && selB) {
      const a = S.subpaths[sel.si] && S.subpaths[sel.si].points[sel.pi];
      const b = S.subpaths[selB.si] && S.subpaths[selB.si].points[selB.pi];
      if (a && b) {
        html.push(`<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="#f0b45e" stroke-width="1.6" stroke-dasharray="6 4" vector-effect="non-scaling-stroke" opacity=".9"/>`);
      }
    }
    S.subpaths.forEach((sp, si) => {
      (sp.points || []).forEach((p, pi) => {
        const isA = sel && sel.si === si && sel.pi === pi;
        const isB = selB && selB.si === si && selB.pi === pi;
        const isSel = selection.some((n) => n.si === si && n.pi === pi);
        const active = isSel;
        const isEnd = pi === sp.points.length - 1 && sp.points.length > 1;
        const fill = isA ? "#a8c5ff" : isB ? "#f0b45e" : isSel ? "#7fa9ff" : pi === 0 ? "#5fd0a5" : "#0b131b";
        const stroke = isA ? "#dce9ff" : isB ? "#ffe3b0" : isSel ? "#cfe0ff" : isEnd ? "#5fd0a5" : "#7aa6ff";
        html.push(`<circle data-si="${si}" data-pi="${pi}" cx="${p[0]}" cy="${p[1]}" r="${active ? r * 1.45 : r}" fill="${fill}" stroke="${stroke}" stroke-width="${1.2 / S.view.s}" vector-effect="non-scaling-stroke"/>`);
      });
    });
    if (S.marquee) {
      const x = Math.min(S.marquee.x0, S.marquee.x1);
      const y = Math.min(S.marquee.y0, S.marquee.y1);
      const w = Math.abs(S.marquee.x1 - S.marquee.x0);
      const h = Math.abs(S.marquee.y1 - S.marquee.y0);
      html.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="rgba(122,166,255,.08)" stroke="#7aa6ff" stroke-width="1.2" stroke-dasharray="5 4" vector-effect="non-scaling-stroke"/>`);
    }
    g.innerHTML = html.join("");
  }

  /* ------------------------------------------------------------------ view math */
  function resize() {
    if (!S || !S.svg || !S.host || !document.body.contains(S.host)) return;
    const host = Ink.qs("#canvasHost", S.host);
    if (!host) return;
    const rect = host.getBoundingClientRect();
    const changed = Math.abs(rect.width - S.W) > 2 || Math.abs(rect.height - S.H) > 2;
    S.W = Math.max(100, rect.width);
    S.H = Math.max(100, rect.height);
    if (changed && !S.fitDone) fit();
    else draw();
  }

  function fit() {
    if (!S) return;
    const b = bboxOf(S.subpaths);
    let x0, y0, x1, y1;
    if (b && b[2] - b[0] > 0.1) {
      x0 = Math.min(b[0], -30); y0 = Math.min(b[1], S.metrics.descent || -200);
      x1 = Math.max(b[2], S.advance); y1 = Math.max(b[3], S.metrics.cap_measured || 662);
    } else {
      x0 = -60; x1 = Math.max(240, S.advance + 60); y0 = -220; y1 = 760;
    }
    const pad = 46;
    const w = Math.max(60, x1 - x0) + pad * 2;
    const h = Math.max(60, y1 - y0) + pad * 2;
    const s = Math.max(0.02, Math.min(S.W / w, S.H / h));
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    S.view = { s, tx: S.W / 2 - cx * s, ty: S.H / 2 + cy * s };
    S.fitDone = true;
    draw();
  }

  function zoomAt(factor, px, py) {
    if (!S) return;
    const s0 = S.view.s;
    const s = Math.max(0.02, Math.min(40, s0 * factor));
    const fx = (px - S.view.tx) / s0;
    const fy = -(py - S.view.ty) / s0;
    S.view.s = s;
    S.view.tx = px - fx * s;
    S.view.ty = py + fy * s;
    draw();
  }

  function toFont(clientX, clientY) {
    const rect = S.svg.getBoundingClientRect();
    const px = clientX - rect.left, py = clientY - rect.top;
    return { x: (px - S.view.tx) / S.view.s, y: -(py - S.view.ty) / S.view.s, px, py };
  }

  function hitNode(fx, fy) {
    const tol = 9 / S.view.s;
    let best = null;
    S.subpaths.forEach((sp, si) => (sp.points || []).forEach((p, pi) => {
      const d = Math.hypot(p[0] - fx, p[1] - fy);
      if (d <= tol && (!best || d < best.d)) best = { si, pi, d };
    }));
    return best;
  }

  function hitSegment(fx, fy) {
    const tol = 8 / S.view.s;
    let best = null;
    S.subpaths.forEach((sp, si) => {
      const pts = sp.points || [];
      for (let i = 0; i < pts.length - 1; i++) {
        const d = segDist([fx, fy], pts[i], pts[i + 1]);
        if (d <= tol && (!best || d < best.d)) {
          const a = pts[i], b = pts[i + 1];
          const dx = b[0] - a[0], dy = b[1] - a[1];
          const L = dx * dx + dy * dy || 1;
          let t = ((fx - a[0]) * dx + (fy - a[1]) * dy) / L;
          t = Math.max(0.02, Math.min(0.98, t));
          best = { si, i, d, x: a[0] + t * dx, y: a[1] + t * dy };
        }
      }
      if (sp.closed && pts.length > 2) {
        const d = segDist([fx, fy], pts[pts.length - 1], pts[0]);
        if (d <= tol && (!best || d < best.d)) {
          const a = pts[pts.length - 1], b = pts[0];
          const dx = b[0] - a[0], dy = b[1] - a[1];
          const L = dx * dx + dy * dy || 1;
          let t = ((fx - a[0]) * dx + (fy - a[1]) * dy) / L;
          t = Math.max(0.02, Math.min(0.98, t));
          best = { si, i: pts.length - 1, d, x: a[0] + t * dx, y: a[1] + t * dy };
        }
      }
    });
    return best;
  }

  /* ------------------------------------------------------------------ pointer */
  function onDown(e) {
    if (!S || e.button === 2) return;
    const pt = toFont(e.clientX, e.clientY);
    const panMode = e.button === 1 || S.space || S.tool === "pan";
    if (panMode) {
      S.pan = { px: e.clientX, py: e.clientY, tx: S.view.tx, ty: S.view.ty };
      S.svg.setPointerCapture(e.pointerId);
      Ink.qs("#canvasHost").classList.add("panning");
      e.preventDefault();
      return;
    }
    if (e.button !== 0) return;
    if (S.tool === "split") {
      const hit = hitNode(pt.x, pt.y);
      if (hit) splitNode(hit.si, hit.pi);
      e.preventDefault();
      return;
    }
    if (S.tool === "join") {
      const hit = hitNode(pt.x, pt.y);
      if (!hit) return;
      const node = { si: hit.si, pi: hit.pi };
      if (!S.selection.length) {
        setSelection([node]);
        draw(); renderInspector();
      } else if (S.selection.length === 1 && S.selected.si === hit.si && S.selected.pi === hit.pi) {
        setSelection([]);
        draw(); renderInspector();
      } else {
        setSelection([S.selection[0], node]);
        draw();
        joinSelected("line");
        renderInspector();
      }
      e.preventDefault();
      return;
    }
    if (S.tool === "draw" || (S.tool === "add" && !S.subpaths.length)) {
      if (S.tool !== "draw") setTool("draw");
      pushUndo();
      const px = Math.round(pt.x * 10) / 10;
      const py = Math.round(pt.y * 10) / 10;
      if (S.drawSi == null || !S.subpaths[S.drawSi]) {
        S.subpaths.push({ points: [[px, py]], closed: false });
        S.drawSi = S.subpaths.length - 1;
        setSelection([{ si: S.drawSi, pi: 0 }]);
        draw(); renderInspector();
      } else {
        const sp = S.subpaths[S.drawSi];
        sp.points.push([px, py]);
        setSelection([{ si: S.drawSi, pi: sp.points.length - 1 }]);
        markDirty(); draw(); renderInspector(); scheduleSave(450);
      }
      e.preventDefault();
      return;
    }
    if (S.tool === "add") {
      const seg = hitSegment(pt.x, pt.y);
      if (seg) {
        pushUndo();
        S.subpaths[seg.si].points.splice(seg.i + 1, 0, [seg.x, seg.y]);
        setSelection([{ si: seg.si, pi: seg.i + 1 }]);
        markDirty(); draw(); renderInspector(); scheduleSave(450);
      }
      return;
    }
    const hit = hitNode(pt.x, pt.y);
    if (hit) {
      const node = { si: hit.si, pi: hit.pi };
      if (e.shiftKey) {
        toggleSelection(node);
        draw(); renderInspector();
        e.preventDefault();
        return;
      }
      if (!isNodeSelected(node)) {
        setSelection([node]);
        draw();
      }
      startDrag(pt);
      S.svg.setPointerCapture(e.pointerId);
      draw();
      renderInspector();
      e.preventDefault();
      return;
    }
    if (e.shiftKey) {
      S.marquee = { x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y };
      S.svg.setPointerCapture(e.pointerId);
      draw();
      e.preventDefault();
      return;
    }
    if ((S.selection || []).length) {
      setSelection([]);
      draw();
      renderInspector();
    }
    const rect = S.svg.getBoundingClientRect();
    S.pan = { px: e.clientX, py: e.clientY, tx: S.view.tx, ty: S.view.ty };
    S.svg.setPointerCapture(e.pointerId);
    Ink.qs("#canvasHost").classList.add("panning");
    e.preventDefault();
  }

  function onMove(e) {
    if (!S) return;
    const pt = toFont(e.clientX, e.clientY);
    Ink.qs("#cursorPos").textContent = `x ${pt.x.toFixed(0)} · y ${pt.y.toFixed(0)}`;
    if (S.marquee) {
      S.marquee.x1 = pt.x;
      S.marquee.y1 = pt.y;
      scheduleDraw();
      return;
    }
    if (S.pan) {
      S.view.tx = S.pan.tx + (e.clientX - S.pan.px);
      S.view.ty = S.pan.ty + (e.clientY - S.pan.py);
      draw();
      return;
    }
    if (S.drag) {
      const dx = pt.x - S.drag.origin[0];
      const dy = pt.y - S.drag.origin[1];
      if (!S.drag.moved) {
        S.drag.moved = true;
        pushUndoSnapshot(S.drag.snapshot);
        markDirty();
      }
      S.drag.nodes.forEach((n) => {
        const sp = S.subpaths[n.si];
        if (sp && sp.points[n.pi]) sp.points[n.pi] = [n.x0 + dx, n.y0 + dy];
      });
      scheduleDraw();
    }
  }

  function onUp(e) {
    if (!S) return;
    if (S.marquee) {
      const m = S.marquee;
      S.marquee = null;
      const x0 = Math.min(m.x0, m.x1);
      const x1 = Math.max(m.x0, m.x1);
      const y0 = Math.min(m.y0, m.y1);
      const y1 = Math.max(m.y0, m.y1);
      const inside = [];
      S.subpaths.forEach((sp, si) => {
        (sp.points || []).forEach((p, pi) => {
          if (p[0] >= x0 && p[0] <= x1 && p[1] >= y0 && p[1] <= y1) {
            inside.push({ si, pi });
          }
        });
      });
      setSelection((S.selection || []).concat(inside));
      try { S.svg.releasePointerCapture(e.pointerId); } catch (_e) { /* ignore */ }
      draw();
      renderInspector();
    }
    if (S.pan) {
      S.pan = null;
      Ink.qs("#canvasHost").classList.remove("panning");
      try { S.svg.releasePointerCapture(e.pointerId); } catch (_e) { /* ignore */ }
    }
    if (S.drag) {
      const moved = S.drag.moved;
      S.drag = null;
      try { S.svg.releasePointerCapture(e.pointerId); } catch (_e) { /* ignore */ }
      if (moved) scheduleSave(350);
    }
  }

  function onDblClick(e) {
    if (!S) return;
    if (S.tool === "draw") {
      S.drawSi = null;
      return;
    }
    const pt = toFont(e.clientX, e.clientY);
    const hit = hitNode(pt.x, pt.y);
    if (hit) return;
    const seg = hitSegment(pt.x, pt.y);
    if (seg) {
      pushUndo();
      S.subpaths[seg.si].points.splice(seg.i + 1, 0, [seg.x, seg.y]);
      setSelection([{ si: seg.si, pi: seg.i + 1 }]);
      markDirty(); draw(); scheduleSave(300);
    }
  }

  function onWheel(e) {
    if (!S) return;
    e.preventDefault();
    const rect = S.svg.getBoundingClientRect();
    zoomAt(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - rect.left, e.clientY - rect.top);
  }

  function onKeyDown(e) {
    if (!S || !E.active) return;
    const modal = document.getElementById("modalRoot");
    if (modal && modal.classList.contains("open")) return;
    const tag = (document.activeElement && document.activeElement.tagName) || "";
    if (/INPUT|TEXTAREA|SELECT/.test(tag)) return;
    const code = e.code || "";
    const keyLo = (e.key || "").toLowerCase();
    if (code === "Space") { S.space = true; }
    if ((e.ctrlKey || e.metaKey) && !e.altKey) {
      if (code === "KeyZ" || keyLo === "z") {
        e.preventDefault(); e.shiftKey ? redo() : undo(); return;
      }
      if (code === "KeyY" || keyLo === "y") {
        e.preventDefault(); redo(); return;
      }
      if (code === "KeyA" || keyLo === "a") {
        e.preventDefault(); selectAllNodes(); return;
      }
      return;
    }
    if (e.altKey) return;
    if (e.key === "?" || (e.shiftKey && code === "Slash") || e.key === "F1") {
      e.preventDefault(); showHotkeysModal(); return;
    }
    if (e.key === "Delete" || e.key === "Backspace") {
      if ((S.selection || []).length) { e.preventDefault(); deleteSelected(); }
      return;
    }
    if (e.key === "Enter" && S.tool === "draw" && S.drawSi != null) {
      e.preventDefault();
      S.drawSi = null;
      Ink.toast("Штрих завершён — следующий клик начнёт новый", "info", 1800);
      return;
    }
    if (e.key === "Escape") {
      if (S.drawSi != null) {
        const sp = S.subpaths[S.drawSi];
        if (sp && sp.points.length < 2) S.subpaths.splice(S.drawSi, 1);
        S.drawSi = null;
      }
      setSelection([]); S.marquee = null; draw(); renderInspector(); return;
    }
    if (code === "KeyF" || keyLo === "f" || e.key === "0") { fit(); return; }
    if (e.key === "+" || e.key === "=" || code === "Equal" || code === "NumpadAdd") { zoomAt(1.2, S.W / 2, S.H / 2); return; }
    if (e.key === "-" || code === "Minus" || code === "NumpadSubtract") { zoomAt(0.83, S.W / 2, S.H / 2); return; }
    if (code === "KeyV" || keyLo === "v") { setTool("select"); return; }
    if (code === "KeyP" || keyLo === "p") { setTool("draw"); return; }
    if (code === "KeyA" || keyLo === "a") { setTool("add"); return; }
    if (code === "KeyL" || keyLo === "l") { setTool("join"); return; }
    if (code === "KeyK" || keyLo === "k") { e.preventDefault(); splitSelected(); return; }
    if (code === "KeyJ" || keyLo === "j") {
      e.preventDefault();
      joinSelected(e.shiftKey ? "weld" : "line");
      return;
    }
    if (e.key === "Tab") {
      e.preventDefault();
      const visibleChars = Array.from(S.gridEl.querySelectorAll(".glyph-cell:not([hidden])")).map((c) => c.dataset.char);
      const list = visibleChars.length ? visibleChars : S.glyphs.map((g) => g.char);
      if (!list.length) return;
      const idx = Math.max(0, list.indexOf(S.char));
      const nextChar = list[(idx + (e.shiftKey ? -1 : 1) + list.length) % list.length];
      if (nextChar) selectChar(nextChar);
      return;
    }
    const nodes = S.selection || [];
    if (nodes.length && /^Arrow/.test(e.key)) {
      e.preventDefault();
      const step = e.shiftKey ? 10 : 1;
      let dx = 0, dy = 0;
      if (e.key === "ArrowLeft") dx = -step;
      if (e.key === "ArrowRight") dx = step;
      if (e.key === "ArrowUp") dy = step;
      if (e.key === "ArrowDown") dy = -step;
      if (!dx && !dy) return;
      pushUndo();
      nodes.forEach((n) => {
        const p = S.subpaths[n.si] && S.subpaths[n.si].points[n.pi];
        if (p) { p[0] += dx; p[1] += dy; }
      });
      markDirty(); draw(); scheduleSave(500);
    }
  }

  function showHotkeysModal() {
    const t = Ink.t;
    const groups = [
      [t("Инструменты", "Tools"), [
        ["V", t("Выбор и перетаскивание узлов", "Select and drag nodes")],
        ["P", t("Нарисовать новый штрих по точкам", "Draw a new stroke point by point")],
        ["Enter", t("Завершить текущий штрих (в режиме рисования)", "Finish current stroke (in draw mode)")],
        ["A", t("Добавить узел на существующий штрих", "Insert a node on an existing stroke")],
        ["L", t("Инструмент «Соединить» (два клика по концам)", "Join tool (click two endpoints)")],
        ["K", t("Разъединить штрих в выбранном узле", "Split stroke at selected node")],
      ]],
      [t("Выделение и правка узлов", "Selection & node editing"), [
        [t("Shift + клик", "Shift + click"), t("Добавить или убрать узел в выделении", "Add or remove a node from selection")],
        [t("Shift + протяжка", "Shift + drag"), t("Рамка выделения нескольких узлов", "Marquee-select multiple nodes")],
        ["Ctrl + A", t("Выделить все узлы глифа", "Select all nodes in glyph")],
        [t("Стрелки", "Arrow keys"), t("Сдвинуть выбранные узлы на 1 юнит", "Nudge selected nodes by 1 unit")],
        [t("Shift + Стрелки", "Shift + Arrows"), t("Сдвинуть выбранные узлы на 10 юнитов", "Nudge selected nodes by 10 units")],
        ["Del / Backspace", t("Удалить выбранные узлы", "Delete selected nodes")],
        ["Esc", t("Снять выделение или завершить рисование", "Clear selection or finish drawing")],
      ]],
      [t("Штрихи и история", "Strokes & history"), [
        ["J", t("Соединить два выбранных конца линией", "Join two selected endpoints with a line")],
        ["Shift + J", t("Сварить два конца без лишнего отрезка", "Weld two endpoints without extra segment")],
        [t("Двойной клик", "Double-click"), t("Добавить узел на штрих в точке клика", "Insert a node on a stroke")],
        ["Ctrl + Z", t("Отменить последнее действие", "Undo last action")],
        ["Ctrl + Y / Ctrl + Shift + Z", t("Вернуть отменённое действие", "Redo undone action")],
      ]],
      [t("Холст и навигация", "Canvas & navigation"), [
        ["F / 0", t("Вписать глиф в окно холста", "Fit glyph to canvas")],
        [t("+ / − / Колесо", "+ / − / Wheel"), t("Приблизить или отдалить холст", "Zoom in or out")],
        [t("Пробел + протяжка", "Space + drag"), t("Передвинуть холст (панорамирование)", "Pan canvas")],
        [t("Средняя кнопка мыши", "Middle mouse button"), t("Передвинуть холст", "Pan canvas")],
        ["Tab / Shift + Tab", t("Перейти к следующему / предыдущему глифу", "Next / previous glyph")],
        ["? / F1", t("Открыть эту шпаргалку", "Open this cheatsheet")],
      ]],
    ];
    const blocks = groups.map(([title, rows]) => `
      <div class="hotkey-group">
        <h3>${Ink.esc(title)}</h3>
        <div class="hotkey-list">
          ${rows.map(([k, desc]) => `
            <div class="hotkey-row">
              <span class="kbd">${Ink.esc(k)}</span>
              <span>${Ink.esc(desc)}</span>
            </div>`).join("")}
        </div>
      </div>`).join("");
    Ink.openModal(`
      <button class="icon-btn modal-close" type="button" aria-label="${Ink.attr(t("Закрыть", "Close"))}">${Ink.icon("x")}</button>
      <h2>${t("Комбинации клавиш редактора", "Editor keyboard shortcuts")}</h2>
      <p>${t("Буквенные горячие клавиши работают одинаково в английской и русской раскладках.", "Letter shortcuts work identically on English and Russian keyboard layouts.")}</p>
      <div class="help-grid hotkey-grid">${blocks}</div>
      <div class="modal-actions">
        <button class="btn primary" type="button" id="btnCloseHotkeys">${t("Понятно", "Got it")}</button>
      </div>`, { wide: true });
    const closeBtn = Ink.qs("#btnCloseHotkeys");
    if (closeBtn) closeBtn.onclick = () => Ink.closeModal(false);
  }

  E.onLangChanged = async function () {
    if (!S || !S.host) return;
    const host = S.host, fid = S.fid, ch = S.char;
    await flushSave();
    await E.mount(host, fid, ch);
  };

  function deleteSelected() {
    const nodes = (S.selection || []).slice();
    if (!nodes.length && S.selected) nodes.push(S.selected);
    if (!nodes.length) return;
    pushUndo();
    const bySi = new Map();
    nodes.forEach((n) => {
      if (!bySi.has(n.si)) bySi.set(n.si, new Set());
      bySi.get(n.si).add(n.pi);
    });
    bySi.forEach((indices, si) => {
      const sp = S.subpaths[si];
      if (!sp) return;
      sp.points = sp.points.filter((_p, pi) => !indices.has(pi));
      if (sp.closed && sp.points.length < 3) sp.closed = false;
    });
    S.subpaths = S.subpaths.filter((sp) => (sp.points || []).length);
    setSelection([]);
    markDirty(); draw(); renderInspector(); scheduleSave(300);
  }

  /* ------------------------------------------------------------------ join */
  function ptDist(a, b) {
    return Math.hypot(a[0] - b[0], a[1] - b[1]);
  }

  function isEndpoint(sp, pi) {
    return pi === 0 || pi === sp.points.length - 1;
  }

  function cleanPoints(points) {
    const out = [];
    points.forEach((p) => {
      if (!out.length || ptDist(out[out.length - 1], p) > 0.01) out.push([p[0], p[1]]);
    });
    return out;
  }

  function mergeSubpaths(siA, piA, siB, piB, weld) {
    const A = S.subpaths[siA];
    const B = S.subpaths[siB];
    if (!A || !B || A.closed || B.closed) return null;
    if (!isEndpoint(A, piA) || !isEndpoint(B, piB)) return null;
    const pa = A.points[piA];
    const pb = B.points[piB];
    if (!pa || !pb) return null;

    let left = A.points.map((p) => [p[0], p[1]]);
    if (piA === 0) left.reverse();
    let right = B.points.map((p) => [p[0], p[1]]);
    if (piB === B.points.length - 1) right.reverse();

    if (weld) {
      const dx = pa[0] - pb[0];
      const dy = pa[1] - pb[1];
      right = right.map((p) => [p[0] + dx, p[1] + dy]);
    }
    let merged;
    if (weld || ptDist(left[left.length - 1], right[0]) < 0.5) {
      merged = left.concat(right.slice(1));
    } else {
      merged = left.concat(right);
    }
    merged = cleanPoints(merged);
    if (merged.length < 2) return null;

    const joinIndex = Math.min(left.length - 1, merged.length - 1);
    let newIndex;
    if (siA < siB) {
      S.subpaths[siA] = { points: merged, closed: false };
      S.subpaths.splice(siB, 1);
      newIndex = siA;
    } else {
      S.subpaths.splice(siB, 1);
      S.subpaths[siA - 1] = { points: merged, closed: false };
      newIndex = siA - 1;
    }
    return { si: newIndex, pi: joinIndex };
  }

  function splitNode(si, pi) {
    const sp = S.subpaths[si];
    if (!sp || !sp.points || sp.points.length < 2) {
      Ink.toast("В этом штрихе нечего разъединять", "info");
      return;
    }
    if (pi < 0 || pi >= sp.points.length) return;

    if (sp.closed) {
      pushUndo();
      const rotated = sp.points.slice(pi).concat(sp.points.slice(0, pi));
      sp.points = rotated.map((q) => [q[0], q[1]]);
      sp.closed = false;
      setSelection([{ si, pi: 0 }]);
      markDirty(); draw(); renderInspector(); scheduleSave(300);
      Ink.toast("Контур открыт в узле — штрих разъединён", "ok");
      return;
    }

    if (pi === 0 || pi === sp.points.length - 1) {
      Ink.toast("Это уже конец штриха: разъединять нечего", "info");
      return;
    }

    pushUndo();
    const left = sp.points.slice(0, pi + 1).map((q) => [q[0], q[1]]);
    const right = sp.points.slice(pi).map((q) => [q[0], q[1]]);
    S.subpaths[si] = { points: left, closed: false };
    S.subpaths.splice(si + 1, 0, { points: right, closed: false });
    setSelection([{ si: si + 1, pi: 0 }]);
    markDirty(); draw(); renderInspector(); scheduleSave(300);
    Ink.toast("Штрих разъединён на две линии", "ok");
  }

  function splitSelected() {
    if (!S.selected) {
      Ink.toast("Выберите узел, где нужно разъединить штрих", "info");
      return;
    }
    splitNode(S.selected.si, S.selected.pi);
  }

  function joinSelected(mode) {
    if (!S.selected || !S.selectedB || (S.selection || []).length !== 2) {
      Ink.toast((S.selection || []).length > 2
        ? "Для соединения оставьте ровно два узла"
        : "Выберите второй узел: Shift+клик по концу другого штриха", "info");
      return;
    }
    const a = S.selected;
    const b = S.selectedB;
    if (a.si === b.si && a.pi === b.pi) {
      Ink.toast("Это один и тот же узел", "info");
      return;
    }
    const A = S.subpaths[a.si];
    const B = S.subpaths[b.si];
    if (!A || !B) return;

    if (a.si === b.si) {
      const n = A.points.length;
      const closes = (a.pi === 0 && b.pi === n - 1) || (a.pi === n - 1 && b.pi === 0);
      if (!closes) {
        Ink.toast("В одном штрихе можно замкнуть только его начало и конец", "err");
        return;
      }
      pushUndo();
      A.closed = true;
      if (A.points.length > 2 && ptDist(A.points[0], A.points[A.points.length - 1]) < 0.5) {
        A.points.pop();
      }
      S.selected = null;
      S.selectedB = null;
      setSelection([]);
      markDirty(); draw(); renderInspector(); scheduleSave(300);
      Ink.toast("Контур замкнут", "ok");
      return;
    }

    if (A.closed || B.closed) {
      Ink.toast("Замкнутый контур нельзя соединить с другим штрихом", "err");
      return;
    }
    if (!isEndpoint(A, a.pi) || !isEndpoint(B, b.pi)) {
      Ink.toast("Соединять можно только крайние узлы (начало или конец штриха)", "err");
      return;
    }

    pushUndo();
    const result = mergeSubpaths(a.si, a.pi, b.si, b.pi, mode === "weld");
    if (!result) {
      S.undo.pop();
      Ink.toast("Не удалось соединить эти узлы", "err");
      return;
    }
    S.selected = result;
    S.selectedB = null;
    setSelection([result]);
    markDirty(); draw(); renderInspector(); scheduleSave(300);
    Ink.toast(mode === "weld" ? "Штрихи сварены" : "Штрихи соединены", "ok");
  }

  function autoJoin(threshold) {
    const limit = threshold || 32;
    const snap = snapshot();
    let count = 0;
    for (let guard = 0; guard < 100; guard++) {
      let best = null;
      for (let i = 0; i < S.subpaths.length; i++) {
        const A = S.subpaths[i];
        if (A.closed || A.points.length < 1) continue;
        for (let j = i + 1; j < S.subpaths.length; j++) {
          const B = S.subpaths[j];
          if (B.closed || B.points.length < 1) continue;
          for (const piA of [0, A.points.length - 1]) {
            for (const piB of [0, B.points.length - 1]) {
              const d = ptDist(A.points[piA], B.points[piB]);
              if (d <= limit && (!best || d < best.d)) best = { i, j, piA, piB, d };
            }
          }
        }
      }
      if (!best) break;
      if (count === 0) pushUndoSnapshot(snap);
      const res = mergeSubpaths(best.i, best.piA, best.j, best.piB, false);
      if (!res) break;
      count++;
    }
    if (!count) {
      Ink.toast(`Близких концов (≤ ${limit}) не найдено`, "info");
      return;
    }
    setSelection([]);
    markDirty(); draw(); renderInspector(); scheduleSave(300);
    Ink.toast(`Соединено пар: ${count}`, "ok");
  }

  /* ------------------------------------------------------------------ undo */
  function snapshot() {
    return { subpaths: clone(S.subpaths), advance: S.advance };
  }
  function pushUndoSnapshot(snap) {
    S.undo.push(snap || snapshot());
    if (S.undo.length > 60) S.undo.shift();
    S.redo = [];
  }
  function pushUndo() { pushUndoSnapshot(snapshot()); }
  function restore(snap) {
    S.subpaths = clone(snap.subpaths);
    S.advance = snap.advance;
    setSelection([]);
    S.marquee = null;
    markDirty(); draw(); renderInspector(); scheduleSave(400);
  }
  function undo() {
    if (!S.undo.length) return;
    S.redo.push(snapshot());
    restore(S.undo.pop());
  }
  function redo() {
    if (!S.redo.length) return;
    S.undo.push(snapshot());
    restore(S.redo.pop());
  }

  /* ------------------------------------------------------------------ save */
  function markDirty() {
    S.dirty = true;
    S.editSeq = (S.editSeq || 0) + 1;
    updateSaveState();
  }
  function updateSaveState() {
    if (!S || !S.host) return;
    const el = Ink.qs("#saveState", S.host);
    if (!el) return;
    el.classList.toggle("dirty", S.dirty && !S.saving);
    el.classList.toggle("error", !!S.saveError);
    el.querySelector("span:last-child").textContent = S.saving ? "сохранение…" : S.saveError ? "не сохранено" : S.dirty ? "есть правки" : "сохранено";
  }
  function scheduleSave(delay) {
    if (!S) return;
    markDirty();
    clearTimeout(S.saveTimer);
    S.saveTimer = setTimeout(saveNow, delay || 600);
  }
  async function saveNow(targetSess) {
    const sess = targetSess || S;
    if (!sess || !sess.dirty || sess.saving) return;
    const targetChar = sess.char;
    const targetSeq = sess.editSeq;
    const cleanSubpaths = clone(sess.subpaths).filter((sp) => (sp.points || []).length >= 2);
    const payload = {
      char: targetChar,
      advance: sess.advance,
      subpaths: cleanSubpaths,
    };
    sess.saving = true;
    sess.saveError = false;
    if (S === sess) updateSaveState();
    clearTimeout(sess.saveTimer);
    try {
      const res = await Ink.api.saveGlyph(sess.fid, payload);
      if (sess.char === targetChar && sess.editSeq === targetSeq) {
        sess.dirty = false;
      }
      if (sess.char === targetChar) {
        sess.glyph = res.glyph;
      }
      if (res.meta) sess.font = res.meta;
      const listItem = sess.byChar.get(targetChar);
      if (listItem) {
        Object.assign(listItem, res.glyph);
        listItem.d = Ink.glyphD(cleanSubpaths);
        if (S === sess) {
          updateCell(listItem);
        }
      }
      if (Ink.app && Ink.app.onFontChanged && res.meta) Ink.app.onFontChanged(res.meta);
    } catch (err) {
      sess.saveError = true;
      Ink.toast("Не удалось сохранить глиф: " + err.message, "err");
    } finally {
      sess.saving = false;
      if (S === sess) {
        updateSaveState();
        if (sess.dirty && !sess.saveError) {
          clearTimeout(sess.saveTimer);
          sess.saveTimer = setTimeout(() => saveNow(sess), 250);
        }
      }
    }
  }

  async function flushSave(targetSess) {
    const sess = targetSess || S;
    if (!sess) return;
    clearTimeout(sess.saveTimer);
    for (let guard = 0; guard < 10; guard++) {
      while (sess.saving) await new Promise((r) => setTimeout(r, 35));
      if (!sess.dirty || sess.saveError) break;
      await saveNow(sess);
    }
  }

  /* ------------------------------------------------------------------ inspector */
  function renderInspector() {
    const host = Ink.qs("#inspector");
    if (!host) return;
    const g = S.glyph || {};
    const b = bboxOf(S.subpaths) || g.bbox;
    const nodes = S.subpaths.reduce((n, sp) => n + (sp.points || []).length, 0);
    const strokes = S.subpaths.filter((sp) => (sp.points || []).length > 1).length;
    const xh = S.metrics.x_measured || S.metrics.x_face || 460;
    const cap = S.metrics.cap_measured || S.metrics.cap_face || 662;
    const nsel = (S.selection || []).length;
    const closeReady = (() => {
      if (nsel !== 2 || !S.selected || !S.selectedB) return false;
      const a = S.selected;
      const b = S.selectedB;
      if (a.si !== b.si) return false;
      const sp = S.subpaths[a.si];
      if (!sp || (!sp.closed && sp.points.length < 2)) return false;
      const n = sp.points.length;
      return (a.pi === 0 && b.pi === n - 1) || (a.pi === n - 1 && b.pi === 0);
    })();
    const joinReady = (() => {
      if (!closeReady && nsel !== 2) return false;
      if (!S.selected || !S.selectedB) return false;
      const a = S.selected;
      const b = S.selectedB;
      if (a.si === b.si) return closeReady;
      const A = S.subpaths[a.si];
      const B = S.subpaths[b.si];
      return !!(A && B && !A.closed && !B.closed && isEndpoint(A, a.pi) && isEndpoint(B, b.pi));
    })();
    const warnings = [];
    if (!S.subpaths.length) warnings.push("глиф пустой — на листе ничего не появится");
    if (nodes > 260) warnings.push("много узлов: плоттер будет писать медленно");
    if (strokes > 5) warnings.push("много отдельных штрихов: лишние подъёмы пера");
    if (S.subpaths.some((sp) => isDot(sp))) warnings.push("точка нарисована колечком — включите заливку в обзоре");
    const charLabel = S.char === " " ? "пробел" : S.char;
    const ucode = (S.char.codePointAt(0) || 0).toString(16).toUpperCase().padStart(4, "0");
    host.innerHTML = `
      <div class="glyph-head">
        <div class="glyph-big">${Ink.miniGlyph({ d: Ink.glyphD(S.subpaths), bbox: b })}</div>
        <div class="glyph-info">
          <b>${Ink.esc(charLabel)}</b>
          <span>U+${ucode} · ${Ink.esc(g.name || "")}</span>
        </div>
      </div>
      ${warnings.length ? `<div class="warn-note">${warnings.map(Ink.esc).join("<br>")}</div>` : ""}

      <div class="btn-row editor-save-row">
        <button class="btn tiny primary" id="btnEditorSave" type="button" title="Сохранить изменения в этом шрифте">${Ink.icon("save")} Сохранить</button>
        <button class="btn tiny" id="btnEditorSaveAs" type="button" title="Сохранить текущий шрифт как новый в библиотеке">как новый…</button>
        <button class="btn tiny ghost" id="btnEditorHistory" type="button" title="История версий и откат">${Ink.icon("undo")} версии</button>
      </div>

      <div class="inspector-section join-section">
        <h4>Соединение штрихов</h4>
        <div class="join-state ${nsel === 2 ? "ready" : ""}">
          ${nsel === 2
            ? "Выбраны два узла: " + (S.selected.si === S.selectedB.si ? "один штрих" : "разные штрихи")
            : nsel > 2
              ? `Выбрано узлов: ${nsel}. Их можно перетаскивать вместе; для соединения оставьте два.`
              : nsel === 1
                ? "Выбран один узел. Shift+клик добавляет узлы к выделению."
                : "Shift+клик по второму узлу или инструмент «звено»"}
        </div>
        <div class="btn-row">
          <button class="btn tiny soft" id="btnJoinLine" type="button" ${joinReady ? "" : "disabled"} title="Соединить выбранные узлы отрезком (J)">${Ink.icon("link")} линией</button>
          <button class="btn tiny" id="btnJoinWeld" type="button" ${joinReady ? "" : "disabled"} title="Сдвинуть второй штрих к первому и сварить без лишнего отрезка (Shift+J)">сварить</button>
        </div>
        <div class="btn-row">
          <button class="btn tiny ghost" id="btnCloseLoop" type="button" ${closeReady ? "" : "disabled"} title="Замкнуть контур, если выбраны начало и конец одного штриха">замкнуть</button>
          <button class="btn tiny ghost" id="btnAutoJoin" type="button" ${strokes > 1 ? "" : "disabled"} title="Соединить концы штрихов ближе 32 юнитов">авто ≤32</button>
        </div>
        <div class="btn-row">
          <button class="btn tiny ghost" id="btnSelectAll" type="button" title="Выделить все узлы глифа (Ctrl+A)">выделить все</button>
          <button class="btn tiny ghost" id="btnClearSel" type="button" ${nsel ? "" : "disabled"} title="Снять выделение (Esc)">снять</button>
        </div>
        <p class="faint" style="font-size:10.3px;margin:0;line-height:1.45">Соединять можно крайние узлы открытых штрихов. «Сварить» не добавляет отрезок, а сдвигает второй штрих к первому. <b>J</b> — линией, <b>Shift+J</b> — сварить. Выделенные узлы перетаскиваются группой; Shift+протяжка по пустому месту — рамка выделения.</p>
      </div>

      <div class="inspector-section">
        <h4>Метрики</h4>
        <div class="field-row">
          <span class="faint" style="font-size:10.5px;width:42px">ширина</span>
          <input class="input mono" id="edAdvance" type="number" step="1" value="${Math.round(S.advance)}">
          <span class="unit">юнитов</span>
          <button class="btn tiny soft" id="btnWidth" type="button" title="ширина + 2 отступа">по ширине</button>
        </div>
        <div class="kv"><span>bbox x</span><b>${b ? b[0].toFixed(0) + " … " + b[2].toFixed(0) : "—"}</b></div>
        <div class="kv"><span>bbox y</span><b>${b ? b[1].toFixed(0) + " … " + b[3].toFixed(0) : "—"}</b></div>
        <div class="kv"><span>узлы · штрихи</span><b>${nodes} · ${strokes}${nsel ? " · выбрано " + nsel : ""}</b></div>
        <div class="kv"><span>высота / x-height</span><b>${b ? (b[3] - b[1]).toFixed(0) : "—"} / ${Math.round(xh)}</b></div>
      </div>

      <div class="inspector-section">
        <h4>Сдвиг, масштаб и наклон</h4>
        <div class="field-grid">
          <input class="input mono" id="edDx" type="number" step="1" value="0" title="сдвиг по X">
          <input class="input mono" id="edDy" type="number" step="1" value="0" title="сдвиг по Y">
          <input class="input mono" id="edScale" type="number" step="1" value="100" title="масштаб, %">
        </div>
        <div class="mini-grid">
          <button class="btn tiny" id="btnShift" type="button">Сдвинуть</button>
          <button class="btn tiny" id="btnScale" type="button">Масштабировать</button>
        </div>
        <div class="field-row" style="margin-top:2px">
          <input class="input mono" id="edSlant" type="number" step="1" min="-45" max="45" value="10" title="угол наклона, ° (+ вправо, − влево)" style="width:62px;flex:none">
          <span class="unit">°</span>
          <button class="btn tiny" id="btnSlant" type="button" style="flex:1" title="Наклонить этот символ на заданный угол">Наклонить</button>
          <button class="btn tiny ghost" id="btnSlantLeft" type="button" title="Наклонить влево на 5°">−5°</button>
          <button class="btn tiny ghost" id="btnSlantRight" type="button" title="Наклонить вправо на 5°">+5°</button>
        </div>
        <div class="btn-row">
          <button class="btn tiny ghost" id="btnBaseline" type="button" title="Опустить низ на базовую линию">на линию</button>
          <button class="btn tiny ghost" id="btnToX" type="button" title="Равномерно под x-height">рост строчных</button>
          <button class="btn tiny ghost" id="btnToCap" type="button" title="Равномерно под cap-height">рост заглавных</button>
        </div>
      </div>

      <div class="inspector-section">
        <h4>Геометрия</h4>
        <div class="btn-row">
          <button class="btn tiny" id="btnSimplify" type="button">проредить</button>
          <button class="btn tiny" id="btnSmooth" type="button">сгладить</button>
          <button class="btn tiny" id="btnSplit" type="button" ${nsel ? "" : "disabled"} title="Разъединить штрих в выбранном узле (K)">разъединить</button>
        </div>
        <div class="btn-row">
          <button class="btn tiny danger" id="btnDeleteGlyph" type="button">удалить глиф</button>
        </div>
        <p class="faint" style="font-size:10.5px;margin:0">Совет: точки под линией поднимает операция «склеить штрихи» в обзоре, точки-колечки — «залить точки».</p>
      </div>`;

    Ink.qs("#btnEditorSave").onclick = async () => {
      await flushSave();
      if (S && !S.saveError) Ink.toast("Шрифт сохранён в библиотеке", "ok");
    };
    Ink.qs("#btnEditorHistory").onclick = async () => {
      await flushSave();
      if (!S || !Ink.app || !Ink.app.openRevisions) return;
      const hostEl = S.host, fid = S.fid, curChar = S.char;
      Ink.app.openRevisions(fid, async () => {
        await E.mount(hostEl, fid, curChar);
      });
    };
    Ink.qs("#btnEditorSaveAs").onclick = async () => {
      const btn = Ink.qs("#btnEditorSaveAs");
      await flushSave();
      if (S && S.saveError) { Ink.toast("Сначала исправьте ошибку сохранения", "err"); return; }
      const current = (S.font && S.font.name) || S.char;
      const name = await Ink.prompt("Сохранить как новый шрифт",
        `${current} — копия`,
        { text: "Текущий шрифт останется без изменений. Новый появится в библиотеке отдельной записью.", action: "Сохранить копию" });
      if (!name) return;
      btn.disabled = true;
      try {
        const res = await Ink.api.duplicate(S.fid, { name });
        if (Ink.app.refresh) await Ink.app.refresh();
        Ink.toast(`Создан новый шрифт «${res.font.name}»`, "ok");
        Ink.app.go(`#/font/${res.font.id}/glyphs/${encodeURIComponent(S.char)}`);
      } catch (err) {
        Ink.toast(err.message, "err");
        btn.disabled = false;
      }
    };

    Ink.qs("#btnSelectAll").onclick = () => selectAllNodes();
    Ink.qs("#btnClearSel").onclick = () => {
      setSelection([]); draw(); renderInspector();
    };

    Ink.qs("#btnJoinLine").onclick = () => joinSelected("line");
    Ink.qs("#btnJoinWeld").onclick = () => joinSelected("weld");
    Ink.qs("#btnCloseLoop").onclick = () => joinSelected("line");
    Ink.qs("#btnAutoJoin").onclick = () => autoJoin(32);

    Ink.qs("#edAdvance").addEventListener("change", (e) => {
      const v = Math.max(10, Math.min(8000, parseFloat(e.target.value) || 0));
      pushUndo(); S.advance = v; markDirty(); draw(); scheduleSave(400);
    });
    Ink.qs("#btnWidth").onclick = () => {
      const bb = bboxOf(S.subpaths);
      if (!bb) return;
      pushUndo();
      S.advance = Math.round(bb[2] - bb[0] + 90);
      renderInspector(); markDirty(); draw(); scheduleSave(300);
    };
    Ink.qs("#btnShift").onclick = () => {
      const dx = parseFloat(Ink.qs("#edDx").value) || 0;
      const dy = parseFloat(Ink.qs("#edDy").value) || 0;
      if (!dx && !dy) return;
      pushUndo();
      S.subpaths.forEach((sp) => sp.points.forEach((p) => { p[0] += dx; p[1] += dy; }));
      markDirty(); draw(); renderInspector(); scheduleSave(400);
    };
    Ink.qs("#btnScale").onclick = () => {
      const pct = Math.max(10, Math.min(400, parseFloat(Ink.qs("#edScale").value) || 100)) / 100;
      const bb = bboxOf(S.subpaths);
      if (!bb || Math.abs(pct - 1) < 0.001) return;
      pushUndo();
      const cx = (bb[0] + bb[2]) / 2;
      S.subpaths.forEach((sp) => sp.points.forEach((p) => { p[0] = cx + (p[0] - cx) * pct; p[1] *= pct; }));
      markDirty(); draw(); renderInspector(); scheduleSave(400);
    };
    const applySlant = (angleDeg) => {
      if (!Number.isFinite(angleDeg) || angleDeg < -45 || angleDeg > 45 || Math.abs(angleDeg) < 0.05) {
        Ink.toast("Укажите угол от −45 до +45°", "err");
        return;
      }
      if (!S.subpaths.length) return;
      const k = Math.tan(angleDeg * Math.PI / 180);
      const pivotY = xh / 2;
      pushUndo();
      S.subpaths.forEach((sp) => sp.points.forEach((p) => { p[0] = p[0] + (p[1] - pivotY) * k; }));
      markDirty(); draw(); renderInspector(); scheduleSave(350);
    };
    Ink.qs("#btnSlant").onclick = () => {
      const deg = parseFloat(String(Ink.qs("#edSlant").value || "").replace(",", "."));
      applySlant(deg);
    };
    Ink.qs("#btnSlantLeft").onclick = () => applySlant(-5);
    Ink.qs("#btnSlantRight").onclick = () => applySlant(5);
    Ink.qs("#btnBaseline").onclick = () => {
      const bb = bboxOf(S.subpaths);
      if (!bb || Math.abs(bb[1]) < 0.5) return;
      pushUndo();
      const dy = -bb[1];
      S.subpaths.forEach((sp) => sp.points.forEach((p) => { p[1] += dy; }));
      markDirty(); draw(); renderInspector(); scheduleSave(300);
    };
    Ink.qs("#btnToX").onclick = () => scaleTo(xh);
    Ink.qs("#btnToCap").onclick = () => scaleTo(cap);
    Ink.qs("#btnSimplify").onclick = () => {
      pushUndo();
      let before = 0, after = 0;
      S.subpaths.forEach((sp) => {
        before += sp.points.length;
        if (sp.points.length > 3 && !isDot(sp)) sp.points = rdp(sp.points, 8);
        after += sp.points.length;
      });
      markDirty(); draw(); renderInspector(); scheduleSave(300);
      Ink.toast(`Узлов ${before} → ${after}`, "ok");
    };
    Ink.qs("#btnSmooth").onclick = () => {
      pushUndo();
      S.subpaths.forEach((sp) => {
        if (sp.points.length < 4 || isDot(sp)) return;
        sp.points = chaikin(sp.points, sp.closed);
      });
      markDirty(); draw(); renderInspector(); scheduleSave(300);
    };
    Ink.qs("#btnSplit").onclick = () => splitSelected();
    Ink.qs("#btnDeleteGlyph").onclick = async () => {
      if (S.glyphs.length <= 1) {
        Ink.toast("Нельзя удалить единственный глиф шрифта", "err");
        return;
      }
      const ok = await Ink.confirm("Удалить глиф?", `Символ «${charLabel}» исчезнет из шрифта. Вернуть его можно через кнопку «версии».`, { label: "Удалить", danger: true });
      if (!ok) return;
      clearTimeout(S.saveTimer);
      S.dirty = false;
      try {
        const res = await Ink.api.op(S.fid, { op: "delete_glyph", char: S.char });
        if (res && res.meta) {
          S.font = res.meta;
          if (Ink.app && Ink.app.onFontChanged) Ink.app.onFontChanged(res.meta);
        }
        const idx = S.glyphs.findIndex((x) => x.char === S.char);
        if (idx >= 0) S.glyphs.splice(idx, 1);
        S.byChar.delete(S.char);
        renderGrid();
        const next = S.glyphs[Math.max(0, idx - 1)];
        if (next) await selectChar(next.char, true);
        Ink.toast("Глиф удалён", "ok");
      } catch (err) { Ink.toast(err.message, "err"); }
    };
  }

  function scaleTo(target) {
    const bb = bboxOf(S.subpaths);
    if (!bb) return;
    const h = bb[3] - bb[1];
    if (h < 1) return;
    const k = target / h;
    pushUndo();
    const cx = (bb[0] + bb[2]) / 2;
    S.subpaths.forEach((sp) => sp.points.forEach((p) => {
      p[0] = cx + (p[0] - cx) * k;
      p[1] = (p[1] - bb[1]) * k;
    }));
    markDirty(); draw(); renderInspector(); scheduleSave(300);
  }

  function chaikin(points, closed) {
    const pts = points.slice();
    if (pts.length < 3) return pts;
    const out = [];
    const n = pts.length;
    const pairs = closed ? n : n - 1;
    if (!closed) out.push(pts[0]);
    for (let i = 0; i < pairs; i++) {
      const a = pts[i], b = pts[(i + 1) % n];
      out.push([a[0] * 0.75 + b[0] * 0.25, a[1] * 0.75 + b[1] * 0.25]);
      out.push([a[0] * 0.25 + b[0] * 0.75, a[1] * 0.25 + b[1] * 0.75]);
    }
    if (!closed) out.push(pts[n - 1]);
    return out;
  }

  E.setChar = (ch) => { if (S) selectChar(ch); };
  E.fit = () => fit();
  E.save = () => saveNow();
})();
