/* Inkfont — application shell, library, overview and workflows. */
(function () {
  "use strict";
  const Ink = window.Ink;
  const api = Ink.api;
  const $ = Ink.qs;
  const esc = Ink.esc;
  const icon = Ink.icon;

  const app = (Ink.app = {});
  const S = {
    data: null,
    fonts: [],
    specimens: [],
    fid: null,
    detail: null,
    route: [],
    proofText: "Съешь же ещё этих мягких французских булок, да выпей чаю. 0123456789",
    proofData: null,
    proofPage: 1,
    seq: 0,
    create: {
      specimenId: null, scan: null, family: "Hand", dpi: 400, jobRunning: false,
      result: null, uploading: false,
      groups: ["cyrillic", "latin", "digits_punct", "practice"],
    },
    repair: { result: null, running: false },
    ttf: { upload: null, filename: "", running: false, result: null, family: "" },
    variants: null,
    updateDismissed: false,
    updatePollScheduled: false,
  };
  app.state = S;
  app.refresh = refreshState;

  const REQUIRED_GROUPS = [
    ["Заглавные", "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"],
    ["Строчные", "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"],
    ["Цифры", "0123456789"],
    ["Знаки", ".,;:!?-–—()«»\"'№%…/*+="],
    ["Латиница", "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"],
  ];

  const SOURCE_LABEL = { "образец": "образец", "импорт": "импорт", "ремонт": "ремонт", "скан": "из скана", "копия": "копия", "ttf": "из TTF" };

  /* ------------------------------------------------------------------ boot */
  app.boot = async function () {
    if (Ink.applyStaticI18n) Ink.applyStaticI18n();
    const viewEl = $("#view");
    if (viewEl && typeof MutationObserver !== "undefined" && Ink.translateDom) {
      let translating = false;
      const mo = new MutationObserver(() => {
        if (translating || !Ink.isEn || !Ink.isEn()) return;
        translating = true;
        try { Ink.translateDom(viewEl); } finally { translating = false; }
      });
      mo.observe(viewEl, { childList: true, subtree: true });
    }
    bindChrome();
    let lastErr = null;
    for (let attempt = 0; attempt < 5; attempt++) {
      try {
        await refreshState();
        lastErr = null;
        break;
      } catch (err) {
        lastErr = err;
        await new Promise((r) => setTimeout(r, 350));
      }
    }
    if (lastErr) {
      showFatal(lastErr);
      return;
    }
    scheduleUpdatePoll();
    window.addEventListener("hashchange", route);
    if (!location.hash) location.hash = "#/library";
    else route();
  };

  app.go = function (hash) {
    if (location.hash === hash) route();
    else location.hash = hash;
  };

  async function refreshState() {
    const data = await api.state();
    S.data = data;
    S.fonts = data.fonts || [];
    S.specimens = data.specimens || [];
    if (S.fid && !S.fonts.some((f) => f.id === S.fid)) S.fid = null;
    if (!S.fid && S.fonts.length) S.fid = S.fonts[0].id;
    updateChrome();
  }

  function scheduleUpdatePoll() {
    if (S.updatePollScheduled) return;
    const upd = S.data && S.data.update;
    if (upd && upd.checked) return;
    S.updatePollScheduled = true;
    const poll = async (left) => {
      try {
        const res = await api.update();
        if (S.data && res && res.update) {
          S.data.update = res.update;
          if (res.edition) S.data.edition = res.edition;
          renderUpdateBar();
          if (res.update.checked) return;
        }
      } catch (_e) { /* silent */ }
      if (left > 0) setTimeout(() => poll(left - 1), 4000);
    };
    setTimeout(() => poll(2), 3000);
  }

  function renderUpdateBar() {
    const bar = $("#updateBar");
    if (!bar) return;
    const upd = S.data && S.data.update;
    if (S.updateDismissed || !upd || !upd.available) {
      bar.hidden = true;
      return;
    }
    const isPersonal = (S.data && S.data.edition) === "personal";
    const latest = upd.latest || "";
    if (isPersonal) {
      bar.innerHTML = `<span class="update-bar-text" title="${Ink.attr(Ink.t(`На GitHub доступна версия v${latest}`, `v${latest} available on GitHub`))}">${Ink.t("Версия устарела", "Version outdated")}</span>
        <button class="update-bar-close" type="button" aria-label="${Ink.attr(Ink.t("Скрыть", "Dismiss"))}" title="${Ink.attr(Ink.t("Скрыть", "Dismiss"))}">×</button>`;
    } else {
      bar.innerHTML = `<span class="update-bar-text" title="${Ink.attr(Ink.t(`Вышла версия v${latest}`, `v${latest} is available`))}">${Ink.t(`Есть v${esc(latest)}`, `v${esc(latest)} ready`)}</span>
        <button class="update-bar-link" type="button">${Ink.t("Обновиться", "Update")}</button>
        <button class="update-bar-close" type="button" aria-label="${Ink.attr(Ink.t("Скрыть", "Dismiss"))}" title="${Ink.attr(Ink.t("Скрыть", "Dismiss"))}">×</button>`;
      const link = bar.querySelector(".update-bar-link");
      if (link) link.onclick = () => openUpdateModal(upd);
    }
    const close = bar.querySelector(".update-bar-close");
    if (close) close.onclick = () => { S.updateDismissed = true; bar.hidden = true; };
    bar.hidden = false;
  }

  function openUpdateModal(upd) {
    const latest = upd.latest || "";
    const current = upd.current || (S.data && S.data.version) || "";
    const url = upd.url || "https://github.com/Teker325/Inkfont/releases/latest";
    Ink.openModal(`
      <button class="icon-btn modal-close" type="button" aria-label="${Ink.attr(Ink.t("Закрыть", "Close"))}">${icon("x")}</button>
      <h2>${Ink.t(`Доступна версия v${esc(latest)}`, `Version v${esc(latest)} available`)}</h2>
      <p>${Ink.t(`У вас установлена версия <b>${esc(current)}</b>. Новую публичную сборку можно скачать на GitHub.`, `You are running <b>${esc(current)}</b>. Download the new public release on GitHub.`)}</p>
      <div class="warn-note" style="margin:12px 0">
        ${Ink.t(
          "<b>Важно:</b> профили шрифтов в новую версию нужно будет загружать заново. Перед обновлением сохраните (экспортируйте) нужные шрифты в SVG или ZIP.",
          "<b>Note:</b> font profiles will need to be imported again in the new version. Export your fonts (SVG or ZIP) before updating."
        )}
      </div>
      <div class="modal-actions">
        <button class="btn ghost" type="button" id="updLater">${Ink.t("Позже", "Later")}</button>
        <a class="btn primary" href="${Ink.attr(url)}" target="_blank" rel="noopener" id="updGo">${Ink.t("Открыть GitHub", "Open GitHub")}</a>
      </div>`);
    const later = $("#updLater");
    if (later) later.onclick = () => Ink.closeModal(false);
    const go = $("#updGo");
    if (go) go.onclick = () => setTimeout(() => Ink.closeModal(false), 150);
  }

  function showFatal(err) {
    $("#view").innerHTML = `<div class="empty-state">
      <h3>Не удалось связаться с приложением</h3>
      <p>${esc(err.message)}</p>
      <button class="btn primary" onclick="location.reload()">Повторить</button></div>`;
  }

  /* ------------------------------------------------------------------ chrome */
  function bindChrome() {
    $("#btnNewFont").addEventListener("click", () => $("#globalFontInput").click());
    $("#globalFontInput").addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      e.target.value = "";
      if (file) importFont(file);
    });
    const btnLang = $("#btnLang");
    if (btnLang) {
      btnLang.addEventListener("click", () => {
        if (Ink.setLang) Ink.setLang(Ink.isEn() ? "ru" : "en");
      });
    }
    $("#btnData").addEventListener("click", async () => {
      try { await api.reveal(); } catch (err) { Ink.toast(err.message, "err"); }
    });
    $("#btnHelp").addEventListener("click", showHelp);
    $("#btnShutdown").addEventListener("click", async () => {
      const ok = await Ink.confirm("Закрыть Inkfont?",
        "Сервер остановится, страница перестанет отвечать. Данные сохранятся в папке data.",
        { label: "Закрыть", danger: true });
      if (!ok) return;
      try { await api.shutdown(); } catch (_e) { /* server may close first */ }
      document.body.innerHTML = `<div style="height:100vh;display:grid;place-items:center;color:#94a3b8;font-family:Segoe UI,sans-serif;text-align:center">
        <div><div style="font-size:22px;color:#e9eef6;margin-bottom:8px">Inkfont закрыт</div>
        <div style="font-size:13px">Можно закрыть вкладку. Данные сохранены.</div></div></div>`;
      setTimeout(() => { try { window.close(); } catch (_e) { /* browser tab */ } }, 700);
    });
    $("#btnCrumbLibrary").addEventListener("click", () => app.go("#/library"));
    $("#selectedFont").addEventListener("click", () => {
      if (S.fid) app.go(`#/font/${S.fid}/overview`);
    });
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        const root = $("#modalRoot");
        if (root && root.classList.contains("open")) Ink.closeModal();
      }
    });

    let dragDepth = 0;
    window.addEventListener("dragenter", (e) => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      dragDepth++; document.body.classList.add("dragging");
    });
    window.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (!dragDepth) document.body.classList.remove("dragging");
    });
    window.addEventListener("dragover", (e) => { if (e.dataTransfer) e.preventDefault(); });
    window.addEventListener("drop", (e) => {
      if (!e.dataTransfer) return;
      e.preventDefault();
      dragDepth = 0;
      document.body.classList.remove("dragging");
      const files = Array.from(e.dataTransfer.files || []);
      if (!files.length) return;
      if (S.route[0] === "create") { handleScanFiles(files); return; }
      if (S.route[0] === "repair") { handleRepairFile(files[0]); return; }
      if (S.route[0] === "from-ttf") { handleTtfFile(files.find((f) => /\.(ttf|otf)$/i.test(f.name))); return; }
      const svg = files.find((f) => /\.svg$/i.test(f.name));
      if (svg) importFont(svg);
      else Ink.toast("Перетащите SVG-шрифт или откройте раздел «Из прописей»", "info");
    });
  }

  function updateChrome() {
    if (S.data) {
      $("#appVersion").textContent = S.data.version || "1.0";
      $("#dataSize").textContent = Ink.size(S.data.data_size || 0);
      renderUpdateBar();
    }
    const active = S.route;
    const isFont = active[0] === "font" && S.fid;
    const meta = S.fonts.find((f) => f.id === S.fid);
    const nav = document.getElementById("nav");
    nav.querySelectorAll(".nav-item").forEach((a) => {
      const key = a.dataset.nav;
      const needsFont = ["overview", "glyphs", "variants", "export"].includes(key);
      a.classList.toggle("disabled", needsFont && !S.fid);
      if (needsFont && S.fid) {
        const suffix = key === "overview" ? "overview" : key;
        a.setAttribute("href", `#/font/${S.fid}/${suffix}`);
      }
      let on = false;
      if (key === "library") on = active[0] === "library" || active.length === 0;
      else if (key === "create") on = active[0] === "create";
      else if (key === "fromttf") on = active[0] === "from-ttf";
      else if (key === "repair") on = active[0] === "repair";
      else on = isFont && (active[2] === key || (!active[2] && key === "overview"));
      a.classList.toggle("active", !!on);
    });

    const sel = $("#selectedFont");
    if (meta) {
      sel.hidden = false;
      $("#selectedThumb").src = `/api/fonts/${meta.id}/preview.svg?t=${encodeURIComponent(meta.updated || "")}`;
      $("#selectedName").textContent = meta.name;
      const rebuildTag = meta.needs_rebuild ? Ink.t(" · пересборка", " · rebuild") : "";
      $("#selectedSub").textContent = `${meta.stats ? meta.stats.glyphs : "—"} ${Ink.t("глифов", "glyphs")} · ${meta.score != null ? meta.score + "%" : ""}${rebuildTag}`;
      const chip = $("#selectedScore");
      chip.textContent = meta.score != null ? meta.score + "%" : "—";
      chip.style.color = Ink.scoreColor(meta.score || 0);
      chip.style.background = meta.score >= 85 ? "var(--green-soft)" : meta.score >= 65 ? "var(--amber-soft)" : "var(--red-soft)";
    } else {
      sel.hidden = true;
    }

    let crumb = Ink.t("Обзор", "Overview");
    if (active[0] === "library" || !active.length) crumb = Ink.t("Шрифт-студия", "Font Studio");
    else if (active[0] === "create") crumb = Ink.t("Из прописей", "From specimen");
    else if (active[0] === "from-ttf") crumb = Ink.t("Из TTF", "From TTF");
    else if (active[0] === "repair") crumb = Ink.t("Ремонт шрифта", "Repair font");
    else if (active[0] === "font") {
      const names = {
        overview: Ink.t("Обзор", "Overview"),
        glyphs: Ink.t("Редактор глифов", "Glyph editor"),
        variants: Ink.t("Варианты букв", "Letter variants"),
        export: Ink.t("Экспорт", "Export"),
      };
      crumb = meta ? `${meta.name} · ${names[active[2]] || Ink.t("Обзор", "Overview")}` : names[active[2]] || Ink.t("Шрифт", "Font");
    }
    $("#crumbCurrent").textContent = crumb;
  }

  app.onLangChanged = function () {
    updateChrome();
    if (S.route[0] === "font" && S.route[2] === "glyphs") {
      if (Ink.editor && Ink.editor.onLangChanged) Ink.editor.onLangChanged();
    } else {
      route();
    }
  };

  async function importFont(file) {
    if (!/\.svg$/i.test(file.name)) { Ink.toast("Нужен файл SVG-шрифта", "err"); return; }
    const dismiss = Ink.toast("Читаю шрифт…", "info", 20000);
    try {
      const res = await api.importFont(file);
      if (dismiss) dismiss();
      await refreshState();
      S.fid = res.font.id;
      updateChrome();
      Ink.toast(`«${res.font.name}» добавлен в библиотеку`, "ok");
      app.go(`#/font/${res.font.id}/overview`);
    } catch (err) {
      if (dismiss) dismiss();
      Ink.toast(err.message, "err");
    }
  }

  /* ------------------------------------------------------------------ router */
  async function route() {
    const raw = location.hash.replace(/^#/, "") || "/library";
    const parts = raw.split("/").filter(Boolean).map((p) => decodeURIComponent(p));
    const wasEditor = S.route[0] === "font" && S.route[2] === "glyphs";
    S.route = parts;
    const seq = ++S.seq;
    if (wasEditor && !(parts[0] === "font" && parts[2] === "glyphs")) {
      await Ink.editor.unmount();
      if (seq !== S.seq) return;
    }
    if (parts[0] === "font" && parts[1]) {
      S.fid = parts[1];
    } else if (!parts.length || parts[0] === "library") {
      // keep the last opened font in the sidebar, but show the library
    }
    updateChrome();
    $("#main").scrollTop = 0;
    try {
      if (parts[0] === "font" && parts[1]) {
        const sub = parts[2] || "overview";
        if (sub === "glyphs") {
          await renderEditor(parts[1], parts[3] || "");
        } else if (sub === "variants") {
          await renderVariants(parts[1]);
        } else if (sub === "export") {
          await renderExport(parts[1]);
        } else {
          await renderOverview(parts[1]);
        }
      } else if (parts[0] === "create") {
        await renderCreate();
      } else if (parts[0] === "from-ttf") {
        await renderFromTtf();
      } else if (parts[0] === "repair") {
        await renderRepair();
      } else {
        await renderLibrary();
      }
    } catch (err) {
      if (seq !== S.seq) return;
      $("#view").innerHTML = `<div class="empty-state"><h3>Ошибка</h3><p>${esc(err.message)}</p>
        <button class="btn" onclick="location.hash='#/library'">В библиотеку</button></div>`;
    }
  }

  /* ------------------------------------------------------------------ helpers */
  function pageHead(opts) {
    return `<div class="page-head">
      <div>
        ${opts.eyebrow ? `<div class="eyebrow">${esc(opts.eyebrow)}</div>` : ""}
        <h1>${esc(opts.title)}</h1>
        ${opts.sub ? `<p>${opts.sub}</p>` : ""}
      </div>
      ${opts.actions ? `<div class="head-actions">${opts.actions}</div>` : ""}
    </div>`;
  }

  function scoreBadge(score) {
    return `<span class="score-badge ${Ink.scoreClass(score)}">${score != null ? score + "%" : "—"}</span>`;
  }

  function sourceBadge(meta) {
    const label = SOURCE_LABEL[meta.source] || meta.source || "шрифт";
    return `<span class="pill info">${esc(label)}</span>`;
  }

  function fontMeta(id) { return S.fonts.find((f) => f.id === id); }

  function emptyState(title, text, action) {
    return `<div class="empty-state">${icon("pen")}<h3>${esc(title)}</h3><p>${text}</p>${action || ""}</div>`;
  }

  function rebuildBannerHtml(meta) {
    if (!meta || !meta.needs_rebuild) return "";
    const parts = [];
    if (meta.ttf_stale) parts.push("TTF");
    if (meta.variants_stale) parts.push("варианты букв");
    return `<div class="rebuild-banner">
      <div class="rb-text">${icon("alert")}<span>Шрифт был изменён после сборки: <b>${esc(parts.join(" и "))}</b> требуют пересборки.</span></div>
      <button class="btn small soft" data-rebuild-stale="${esc(meta.id)}" type="button">${icon("refresh")} Пересобрать</button>
    </div>`;
  }

  async function rebuildStaleArtifacts(fid, meta, btn, onDone) {
    Ink.busy(btn, true, "пересобираю");
    try {
      if (meta.ttf_stale) {
        await api.ttf(fid, { name: meta.ttf_name || meta.family || meta.name, pen_mm: 0.45 });
      }
      if (meta.variants_stale) {
        await api.variants(fid);
      }
      await refreshState();
      Ink.toast("Производные файлы шрифта пересобраны", "ok");
      if (onDone) await onDone();
    } catch (err) {
      Ink.toast("Не удалось пересобрать: " + err.message, "err");
      Ink.busy(btn, false);
    }
  }

  app.openRevisions = async function (fid, onRestored) {
    const meta = fontMeta(fid);
    const titleName = meta ? `«${meta.name}»` : "шрифта";
    Ink.openModal(`
      <button class="icon-btn modal-close" type="button" aria-label="Закрыть">${icon("x")}</button>
      <h2>История версий ${esc(titleName)}</h2>
      <p>Перед каждой правкой и операцией сохраняется копия (до 14 последних версий). При откате текущее состояние также сохранится в истории.</p>
      <div id="revModalBody"><div class="loading"><span class="spinner"></span>Загружаю историю…</div></div>
      <div class="modal-actions">
        <button class="btn ghost" id="revModalClose" type="button">Закрыть</button>
      </div>`, { wide: true });
    const root = $("#modalRoot");
    const closeBtn = root.querySelector("#revModalClose");
    if (closeBtn) closeBtn.onclick = () => Ink.closeModal();
    const body = root.querySelector("#revModalBody");
    try {
      const res = await api.revisions(fid);
      const list = (res && res.revisions) || [];
      if (!body || !body.isConnected) return;
      if (!list.length) {
        body.innerHTML = `<div class="empty-state" style="padding:28px 16px">${icon("info")}<h3>Сохранённых версий пока нет</h3><p>Они появятся автоматически при первой правке глифа или операции над шрифтом.</p></div>`;
        return;
      }
      body.innerHTML = `<div class="rev-list">${list.map((r, idx) => `
        <div class="rev-row">
          <div class="rev-meta">
            <b>${esc(r.reason || "правка")}${idx === 0 ? " (последняя перед текущим состоянием)" : ""}</b>
            <span>${esc(Ink.date(r.time))} · ${esc(Ink.size(r.size || 0))} · ${esc(r.id)}</span>
          </div>
          <button class="btn small soft" data-rev-id="${Ink.attr(r.id)}" data-rev-time="${Ink.attr(Ink.date(r.time))}" type="button">${icon("undo")} Откатить</button>
        </div>`).join("")}</div>`;
      body.querySelectorAll("[data-rev-id]").forEach((btn) => {
        btn.onclick = async () => {
          const revId = btn.dataset.revId;
          const revTime = btn.dataset.revTime;
          Ink.busy(btn, true, "откат…");
          try {
            const restored = await api.restoreRevision(fid, revId);
            await refreshState();
            Ink.closeModal();
            Ink.toast(`Восстановлена версия от ${revTime}`, "ok");
            if (onRestored) await onRestored(restored);
          } catch (err) {
            Ink.toast("Откат не удался: " + err.message, "err");
            Ink.busy(btn, false);
          }
        };
      });
    } catch (err) {
      if (body && body.isConnected) {
        body.innerHTML = `<p class="warn-note">${esc(err.message)}</p>`;
      }
    }
  };

  /* ------------------------------------------------------------------ library */
  async function renderLibrary() {
    await refreshState();
    const fonts = S.fonts;
    const totalGlyphs = fonts.reduce((n, f) => n + ((f.stats && f.stats.glyphs) || 0), 0);
    const avg = fonts.length ? Math.round(fonts.reduce((n, f) => n + (f.score || 0), 0) / fonts.length) : 0;
    const cards = fonts.map((f) => {
      const st = f.stats || {};
      return `<article class="font-card" data-open="${f.id}">
        <div class="font-preview"><img src="/api/fonts/${f.id}/preview.svg?t=${encodeURIComponent(f.updated || "")}" alt="${esc(f.name)}" loading="lazy"></div>
        <div class="font-card-body">
          <div class="font-card-title"><strong>${esc(f.name)}</strong>${scoreBadge(f.score)}</div>
          <div class="font-card-sub"><span>${esc(f.family)}</span><span>${st.glyphs || 0} глифов</span>
            ${f.has_ttf ? (f.ttf_stale ? '<span class="pill warn" style="padding:1px 6px" title="Шрифт изменён — требуется пересборка TTF">TTF устарел</span>' : '<span class="pill ok" style="padding:1px 6px">TTF</span>') : ""}
            ${f.has_variants ? (f.variants_stale ? '<span class="pill warn" style="padding:1px 6px" title="Шрифт изменён — требуется пересборка вариантов">варианты устарели</span>' : '<span class="pill info" style="padding:1px 6px">5 вариантов</span>') : ""}
          </div>
          <div class="font-card-foot">
            <div class="mini-stats"><span><b>${st.nodes != null ? Ink.fmt(st.nodes) : "—"}</b> узлов</span>
              <span><b>${st.strokes != null ? st.strokes : "—"}</b> штрихов</span></div>
            <div class="card-menu">
              <button class="icon-btn" data-export="${f.id}" type="button" title="Экспорт">${icon("download")}</button>
              <button class="icon-btn" data-del="${f.id}" type="button" title="Удалить из библиотеки">${icon("trash")}</button>
            </div>
          </div>
        </div>
      </article>`;
    }).join("");

    $("#view").innerHTML = `
      ${pageHead({
        eyebrow: "Библиотека",
        title: "Шрифт-студия",
        sub: "Создавайте однолинейные шрифты из прописей, чините поломанные SVG и правьте каждую букву по узлам — без Inkscape.",
        actions: `<button class="btn primary" id="libImport">${icon("upload")} Открыть SVG-шрифт</button>
          <button class="btn" id="libCreate">${icon("sparkles")} Создать из прописей</button>
          <button class="btn" id="libTtf">${icon("type")} Из TTF</button>
          <button class="btn" id="libRepair">${icon("wrench")} Починить</button>`,
      })}
      <div class="stats-strip">
        <div class="stat-tile"><b>${fonts.length}</b><span>шрифтов в библиотеке</span></div>
        <div class="stat-tile"><b>${Ink.fmt(totalGlyphs)}</b><span>глифов всего</span></div>
        <div class="stat-tile"><b>${avg}%</b><span>средняя проверка</span></div>
        <div class="stat-tile"><b>${Ink.size(S.data ? S.data.data_size : 0)}</b><span>данных приложения</span></div>
      </div>
      ${fonts.length ? `<div class="font-grid">${cards}</div>` : emptyState(
        "Пока пусто",
        "Перетащите сюда SVG-шрифт из Inkscape или создайте первый шрифт из заполненных прописей.",
        `<button class="btn primary" id="emptyCreate">Создать из прописей</button>`)}
      <div class="drop-hint">${icon("upload")}Перетащите SVG-файл в окно, чтобы открыть шрифт</div>`;

    $("#libImport").onclick = () => $("#globalFontInput").click();
    $("#libCreate").onclick = () => app.go("#/create");
    $("#libTtf").onclick = () => app.go("#/from-ttf");
    $("#libRepair").onclick = () => app.go("#/repair");
    const ec = $("#emptyCreate");
    if (ec) ec.onclick = () => app.go("#/create");

    $("#view").onclick = (e) => {
      const del = e.target.closest("[data-del]");
      const exp = e.target.closest("[data-export]");
      const open = e.target.closest("[data-open]");
      if (del) {
        e.stopPropagation();
        deleteFont(del.dataset.del);
        return;
      }
      if (exp) {
        e.stopPropagation();
        app.go(`#/font/${exp.dataset.export}/export`);
        return;
      }
      if (open) app.go(`#/font/${open.dataset.open}/overview`);
    };
  }

  async function deleteFont(fid) {
    const meta = fontMeta(fid);
    if (!meta) return;
    const ok = await Ink.confirm("Удалить шрифт?", `«${meta.name}» и его версии будут удалены из папки данных.`, { label: "Удалить", danger: true });
    if (!ok) return;
    try {
      await api.deleteFont(fid);
      if (S.fid === fid) S.fid = null;
      await refreshState();
      Ink.toast("Шрифт удалён", "ok");
      route();
    } catch (err) { Ink.toast(err.message, "err"); }
  }

  /* ------------------------------------------------------------------ overview */
  async function renderOverview(fid) {
    const seq = S.seq;
    const d = await api.font(fid);
    if (seq !== S.seq) return;
    S.detail = d;
    S.fid = fid;
    updateChrome();
    const meta = d.font, report = d.report, m = d.metrics, st = d.summary;
    const issues = report.items || [];
    const issueRows = issues.length ? issues.map((it) => {
      const chars = (it.chars || []).slice(0, 18).map((c) => `<span>${esc(c === " " ? "␠" : c)}</span>`).join("");
      const more = (it.chars || []).length > 18 ? `<span>+${it.chars.length - 18}</span>` : "";
      const fix = it.fix
        ? `<button class="btn tiny soft" data-fix="${it.fix}" type="button">исправить</button>` : "";
      return `<div class="issue ${it.level}">
        <div class="issue-icon">${icon(it.level === "error" ? "alert" : it.level === "warn" ? "alert" : "info")}</div>
        <div><div class="issue-title">${esc(it.title)}</div>
          <div class="issue-detail">${esc(it.detail || "")}</div>
          ${chars ? `<div class="issue-chars">${chars}${more}</div>` : ""}</div>
        <div class="issue-actions">${fix}</div>
      </div>`;
    }).join("") : `<div class="issue-empty">${icon("check")} Проверка не нашла проблем: шрифт готов к листу.</div>`;

    const presentChars = new Set((d.glyphs || []).map((g) => g.char));
    const groups = REQUIRED_GROUPS.map(([label, chars]) => {
      const chips = Array.from(chars).map((ch) => {
        const has = presentChars.has(ch);
        return `<span class="char-chip ${has ? "" : "missing"}" data-ch="${Ink.attr(ch)}" title="${has ? "открыть глиф в редакторе" : "символа нет в шрифте — кликните, чтобы нарисовать"}">${esc(ch)}</span>`;
      }).join("");
      return `<div class="coverage-row"><span>${label}</span><div class="char-chips">${chips}</div></div>`;
    }).join("");
    const useVariantsDefault = !!(d.variants && !meta.variants_stale);

    $("#view").innerHTML = `
      ${pageHead({
        eyebrow: `${meta.family}`,
        title: meta.name,
        sub: `Добавлен ${Ink.date(meta.created)} · обновлён ${Ink.date(meta.updated)} · ${meta.revisions || 0} версий в истории`,
        actions: `<button class="btn" id="ovHistory">${icon("undo")} История (${meta.revisions || 0})</button>
          <button class="btn" id="ovDuplicate">${icon("copy")} Дублировать</button>
          <button class="btn" id="ovRename">${icon("pen")} Название</button>
          <button class="btn" id="ovExport">${icon("download")} Экспорт</button>
          <button class="btn primary" id="ovEdit">${icon("pen")} Редактор глифов</button>`,
      })}

      ${rebuildBannerHtml(meta)}

      <div class="overview-top">
        <section class="panel">
          <div class="panel-head"><div><h2>Метрики шрифта</h2><p>Измерено по чернилам, а не по атрибутам файла</p></div>
            <span class="pill ok">${st.glyphs} глифов</span></div>
          <div class="panel-body">
            ${metricDiagram(m)}
            <div class="metric-rows">
              <div class="metric-row"><span>x-height</span><div class="metric-bar"><i class="x" style="width:${pct(m.x_measured, m.cap_measured)}%"></i></div><b>${Ink.fmt(m.x_measured)}</b></div>
              <div class="metric-row"><span>cap-height</span><div class="metric-bar"><i class="cap" style="width:100%"></i></div><b>${Ink.fmt(m.cap_measured)}</b></div>
              <div class="metric-row"><span>низ</span><div class="metric-bar"><i class="desc" style="width:${Math.min(100, Math.abs(m.descender) / Math.max(1, m.cap_measured) * 100)}%"></i></div><b>${Ink.fmt(m.descender)}</b></div>
              <div class="metric-row"><span>узлов</span><div class="metric-bar"><i style="width:${Math.min(100, (st.avg_nodes || 0) / 3)}%"></i></div><b>${Ink.fmt(st.avg_nodes)}</b></div>
            </div>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head"><div><h2>Проверка</h2><p>То, что важно для пера и листа</p></div></div>
          <div class="panel-body">
            <div class="score-wrap">
              <div class="score-ring" style="--p:${report.score};--c:${Ink.scoreColor(report.score)}"><div><span>${report.score}</span><small>из 100</small></div></div>
              <div class="score-copy">
                <b>${report.ok ? "Структурно всё в порядке" : "Есть критичные ошибки"}</b>
                <p>${report.counts.errors ? "Сначала исправьте ошибки — на листе они видны сразу." : "Можно писать на листе; замечания ниже косметические."}</p>
                <div class="score-counts">
                  <span class="pill ${report.counts.errors ? "err" : "ok"}">${report.counts.errors} ошибок</span>
                  <span class="pill ${report.counts.warnings ? "warn" : "ok"}">${report.counts.warnings} замечаний</span>
                  <span class="pill ${report.counts.info ? "info" : "ok"}">${report.counts.info} советов</span>
                </div>
              </div>
            </div>
            <div class="op-bar" style="margin-top:16px">
              <button class="op-btn" data-op="recalc_advances">${icon("fit")} ширины</button>
              <button class="op-btn" data-op="align_uppercase">${icon("check")} заглавные</button>
              <button class="op-btn" data-op="align_lowercase">${icon("check")} строчные на линию</button>
              <button class="op-btn" data-op="normalize_lowercase">${icon("character")} нормировать строчные</button>
              <button class="op-btn" data-op="simplify">${icon("node")} узлы</button>
              <button class="op-btn" data-op="fix">${icon("wrench")} штрихи</button>
              <button class="op-btn" data-op="fill_dots">${icon("sparkles")} точки</button>
              <button class="op-btn" data-op="slant">${icon("type")} наклон</button>
            </div>
          </div>
        </section>
      </div>

      <section class="panel" style="margin-top:16px">
        <div class="panel-head"><div><h2>Замечания и быстрые исправления</h2><p>Каждое действие обратимо: перед правкой сохраняется версия</p></div>
          <button class="btn small ghost" id="ovRecheck">${icon("refresh")} Перепроверить</button></div>
        <div class="panel-body"><div class="issue-list">${issueRows}</div></div>
      </section>

      <section class="panel" style="margin-top:16px">
        <div class="panel-head"><div><h2>Покрытие символов</h2><p>Клик по букве открывает её в редакторе</p></div>
          <span class="pill ${report.missing.length ? "warn" : "ok"}">${report.missing.length ? "нет " + report.missing.length : "полный набор"}</span></div>
        <div class="panel-body"><div class="coverage">${groups}</div></div>
      </section>

      <section class="panel" style="margin-top:16px">
        <div class="panel-head"><div><h2>Проба на тетрадном листе</h2><p>Так текст ляжет под перо: базовые линии, рост строчных, связки</p></div>
          <div class="head-actions">
            <label class="check-row"><input type="checkbox" id="proofVariants" ${d.variants ? "" : "disabled"} ${useVariantsDefault ? "checked" : ""}> варианты букв${meta.variants_stale ? " (устарели)" : ""}</label>
            <label class="check-row"><input type="checkbox" id="proofJoin" checked> связки</label>
          </div></div>
        <div class="panel-body">
          <div class="proof-layout">
            <div class="proof-controls">
              <div class="field"><label>Текст пробы</label>
                <textarea class="textarea" id="proofText">${esc(S.proofText)}</textarea></div>
              <div class="field-grid">
                <div class="field"><label>x-height, мм</label><input class="input mono" id="proofXh" type="number" step="0.1" min="2" max="8" value="4"></div>
                <div class="field"><label>шаг, мм</label><input class="input mono" id="proofPitch" type="number" step="0.1" min="5" max="20" value="8"></div>
                <div class="field"><label>строк</label><input class="input mono" id="proofLines" type="number" step="1" min="5" max="34" value="23"></div>
              </div>
              <div class="proof-actions">
                <button class="btn small primary" id="proofRun">Показать</button>
                <button class="btn small" id="proofDownload">${icon("download")} SVG</button>
              </div>
              <p class="faint" style="font-size:10.5px;margin:0">Высота строчных 4 мм и шаг 8 мм — параметры стандартного тетрадного листа A4. Линии сетки включены для визуальной проверки посадки.</p>
            </div>
            <div class="paper-wrap">
              <div class="paper" id="proofPaper"><div class="loading"><span class="spinner"></span></div></div>
              <div class="paper-meta"><div class="pager">
                <button class="btn tiny ghost" id="proofPrev" type="button">${icon("chevron")}</button>
                <span id="proofPageInfo">лист 1</span>
                <button class="btn tiny ghost" id="proofNext" type="button">${icon("chevron")}</button>
              </div><span id="proofMissing"></span></div>
            </div>
          </div>
        </div>
      </section>

      <section class="panel" style="margin-top:16px">
        <div class="panel-head"><div><h2>О шрифте</h2><p>Паспорт файла и происхождение</p></div></div>
        <div class="panel-body" style="display:grid;grid-template-columns:1fr 1fr;gap:16px">
          <div>
            <div class="kv"><span>Семейство</span><b>${esc(meta.family)}</b></div>
            <div class="kv"><span>Источник</span><b>${esc(SOURCE_LABEL[meta.source] || meta.source)}</b></div>
            <div class="kv"><span>Глифов</span><b>${st.glyphs}</b></div>
            <div class="kv"><span>Штрихов</span><b>${st.strokes}</b></div>
          </div>
          <div>
            <div class="kv"><span>Узлов</span><b>${Ink.fmt(st.nodes)}</b></div>
            <div class="kv"><span>Среднее на глиф</span><b>${Ink.fmt(st.avg_nodes)}</b></div>
            <div class="kv"><span>TTF</span><b>${meta.has_ttf ? (meta.ttf_stale ? "устарел (нужна пересборка)" : "собран") : "нет"}</b></div>
            <div class="kv"><span>Варианты</span><b>${d.variants ? d.variants.count + " × " + d.variants.letters + " букв" + (meta.variants_stale ? " (устарели)" : "") : "нет"}</b></div>
          </div>
        </div>
      </section>
      ${meta.origin && meta.origin.kind === "ttf" ? `
      <section class="panel" style="margin-top:16px">
        <div class="panel-head"><div><h2>Сверка с исходным TTF</h2><p>Серые контуры исходника и красные осевые линии Inkfont — для визуальной проверки качества</p></div>
          <button class="btn tiny" id="ovTtfReport" type="button">${icon("download")} report.json</button></div>
        <div class="panel-body">
          <a href="/api/fonts/${fid}/file?kind=ttf-qa&t=${encodeURIComponent(meta.updated || "")}" target="_blank" rel="noopener" title="Открыть сверку в полном размере">
            <img class="ttf-qa-img" src="/api/fonts/${fid}/file?kind=ttf-qa&t=${encodeURIComponent(meta.updated || "")}" alt="Сверка исходного TTF и однолинейных штрихов" loading="lazy">
          </a>
          <p class="faint" style="font-size:10.5px;margin:8px 0 0">Исходник: ${esc((meta.origin.source && meta.origin.source.family) || meta.origin.file || "TTF")}${meta.origin.source && meta.origin.source.license ? " · " + esc(meta.origin.source.license).slice(0, 220) : ""}</p>
        </div>
      </section>` : ""}`;

    const ovTtfRep = $("#ovTtfReport");
    if (ovTtfRep) ovTtfRep.onclick = () => Ink.saveUrl(`/api/fonts/${fid}/file?kind=ttf-report`, `${meta.name}-ttf-report.json`);

    $("#ovHistory").onclick = () => app.openRevisions(fid, () => renderOverview(fid));
    $("#ovEdit").onclick = () => app.go(`#/font/${fid}/glyphs`);
    $("#ovExport").onclick = () => app.go(`#/font/${fid}/export`);
    $("#ovDuplicate").onclick = async () => {
      const name = await Ink.prompt("Сохранить как новый шрифт", `${meta.name} — копия`, {
        text: "Копия появится в библиотеке отдельной записью; текущий шрифт не изменится.",
        action: "Создать копию",
      });
      if (!name) return;
      try {
        const res = await api.duplicate(fid, { name });
        await refreshState();
        Ink.toast(`Создан новый шрифт «${res.font.name}»`, "ok");
        app.go(`#/font/${res.font.id}/overview`);
      } catch (err) { Ink.toast(err.message, "err"); }
    };
    $("#ovRename").onclick = async () => {
      const name = await Ink.prompt("Название шрифта", meta.name, { text: "Так шрифт будет называться в библиотеке и в файлах экспорта.", label: "Название" });
      if (!name) return;
      try {
        await api.rename(fid, { name });
        await refreshState();
        renderOverview(fid);
      } catch (err) { Ink.toast(err.message, "err"); }
    };
    $("#ovRecheck").onclick = () => renderOverview(fid);

    $("#view").onclick = (e) => {
      const rb = e.target.closest("[data-rebuild-stale]");
      if (rb) { rebuildStaleArtifacts(fid, meta, rb, () => renderOverview(fid)); return; }
      const fix = e.target.closest("[data-fix]");
      if (fix) { runOp(fid, fix.dataset.fix); return; }
      const op = e.target.closest("[data-op]");
      if (op) { runOp(fid, op.dataset.op); return; }
      const chip = e.target.closest("[data-ch]");
      if (chip) {
        const ch = chip.dataset.ch;
        app.go(`#/font/${fid}/glyphs/${encodeURIComponent(ch)}`);
      }
    };

    bindProof(fid, d);
    loadProof(fid, 1);
  }

  function pct(value, max) {
    if (!max) return 0;
    return Math.max(2, Math.min(100, Math.round((value / max) * 100)));
  }

  function metricDiagram(m) {
    const W = 560, H = 190, left = 76, right = 54, top = 18, bottom = 18;
    const values = [m.ascent, m.cap_measured, m.x_measured, 0, m.descender].filter((v) => Number.isFinite(v));
    const vmax = Math.max.apply(null, values.concat([100]));
    const vmin = Math.min.apply(null, values.concat([-100]));
    const span = Math.max(1, vmax - vmin);
    const y = (v) => top + (vmax - v) / span * (H - top - bottom);
    const rows = [
      [m.ascent, "ascent", "var(--accent)", "3 6"],
      [m.cap_measured, "cap", "#9db9ff", ""],
      [m.x_measured, "x-height", "#67c9b3", ""],
      [0, "базовая", "#e9eef6", ""],
      [m.descender, "хвосты", "var(--amber)", "5 4"],
    ].filter((r) => Number.isFinite(r[0]));
    const lines = rows.map(([v, label, color, dash]) => {
      const yy = y(v);
      return `<line x1="${left}" y1="${yy.toFixed(1)}" x2="${W - right}" y2="${yy.toFixed(1)}" stroke="${color}" stroke-width="${label === "базовая" ? 1.5 : 1.1}" ${dash ? `stroke-dasharray="${dash}"` : ""}/>
        <text x="${left - 10}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" font-family="Segoe UI, Arial" font-size="10" fill="#94a3b8">${label}</text>
        <text x="${W - right + 4}" y="${(yy + 3.5).toFixed(1)}" font-family="Consolas, monospace" font-size="9" fill="#66768a">${Math.round(v)}</text>`;
    }).join("");
    const xhY = y(m.x_measured), baseY = y(0), capY = y(m.cap_measured);
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Метрики шрифта">
      <rect x="${left}" y="${Math.min(xhY, baseY)}" width="${W - left - right}" height="${Math.max(1, Math.abs(baseY - xhY))}" fill="rgba(103,201,179,.07)"/>
      <rect x="${left}" y="${Math.min(capY, xhY)}" width="${W - left - right}" height="${Math.max(1, Math.abs(xhY - capY))}" fill="rgba(157,185,255,.05)"/>
      ${lines}
      <line x1="${left}" y1="${top}" x2="${left}" y2="${H - bottom}" stroke="#22303f" stroke-width="1"/>
    </svg>`;
  }

  async function runOp(fid, op) {
    const labels = {
      recalc_advances: ["Пересчитать ширины", "Ширина = ширина чернил + два боковых отступа. Убирает дыры после букв."],
      align_uppercase: ["Поднять заглавные", "Низ заглавных встанет на базовую линию — буквы не будут «подлетать»."],
      align_lowercase: ["Опустить строчные на линию", "Буквы, висящие над строкой, встанут на базовую линию."],
      normalize_lowercase: ["Нормировать строчные", "Тело строчных приведётся к x-height, высокие части — к cap, хвосты сохранят глубину."],
      simplify: ["Проредить узлы", "RDP с допуском 12 юнитов: меньше остановок плоттера без видимой потери формы."],
      fix: ["Склеить штрихи", "Поднимет оторванные точки и склеит обрывки штриха — меньше подъёмов пера."],
      fill_dots: ["Залить точки", "Заменит точку-колечко тугой спиралью: перо закрасит её, а не обведёт."],
      slant: ["Наклонить весь шрифт", "Угол в градусах от −45 до +45. Положительный — наклон вправо (курсив), отрицательный — влево (выпрямление)."],
    };
    const [title, text] = labels[op] || [op, ""];
    const payload = { op };
    if (op === "slant") {
      const raw = await Ink.prompt("Наклонить все символы шрифта", "10", {
        text: text + " Перед правкой сохраняется версия в истории.",
        label: "Угол наклона, ° (−45 … +45)",
        action: "Наклонить",
      });
      if (raw == null) return;
      const angle = parseFloat(String(raw).replace(",", "."));
      if (!Number.isFinite(angle) || angle < -45 || angle > 45 || Math.abs(angle) < 0.1) {
        Ink.toast("Укажите угол от −45 до +45° (не 0)", "err");
        return;
      }
      payload.angle = angle;
    } else if (["normalize_lowercase", "simplify", "fill_dots"].includes(op)) {
      const ok = await Ink.confirm(title + "?", text, { label: "Применить" });
      if (!ok) return;
    }
    let dismiss = null;
    try {
      dismiss = Ink.toast("Применяю: " + title.toLowerCase() + "…", "info", 10000);
      const res = await api.op(fid, payload);
      if (dismiss) { dismiss(); dismiss = null; }
      const summary = opSummary(op, res.result);
      Ink.toast(`${title}: ${summary}`, "ok");
      await refreshState();
      await renderOverview(fid);
    } catch (err) {
      if (dismiss) dismiss();
      Ink.toast(err.message, "err");
    }
  }

  function opSummary(op, r) {
    if (!r) return "готово";
    if (op === "recalc_advances") return `${r.changed} ширин(ы)`;
    if (op === "align_uppercase" || op === "align_lowercase") return `${r.changed} букв(ы)`;
    if (op === "normalize_lowercase") return `${r.changed} строчных`;
    if (op === "simplify") return `${r.nodes_before} → ${r.nodes_after} узлов (−${r.saved}%)`;
    if (op === "fix") return `${r.strokes_before} → ${r.strokes_after} штрихов`;
    if (op === "fill_dots") return `${r.count} точек`;
    if (op === "slant") return `${r.changed} глифов (${r.angle > 0 ? "+" : ""}${r.angle}°)`;
    return "готово";
  }

  function bindProof(fid, d) {
    const update = () => {
      const ta = $("#proofText");
      if (ta) S.proofText = ta.value;
    };
    const deb = Ink.debounce(() => { update(); loadProof(fid, 1); }, 500);
    $("#proofText").addEventListener("input", deb);
    ["#proofXh", "#proofPitch", "#proofLines", "#proofJoin", "#proofVariants"].forEach((sel) => {
      const el = $(sel);
      if (el) el.addEventListener("change", () => { update(); loadProof(fid, 1); });
    });
    $("#proofRun").addEventListener("click", () => { update(); loadProof(fid, 1); });
    $("#proofDownload").addEventListener("click", () => {
      if (!S.proofData || !S.proofData.svg) return;
      Ink.saveText(S.proofData.svg, `${d.font.family}-проба-${S.proofData.page || 1}.svg`, "image/svg+xml");
    });
    $("#proofPrev").addEventListener("click", () => {
      if (!S.proofData) return;
      loadProof(fid, Math.max(1, S.proofData.page - 1));
    });
    $("#proofNext").addEventListener("click", () => {
      if (!S.proofData) return;
      loadProof(fid, Math.min(S.proofData.pages, S.proofData.page + 1));
    });
  }

  async function loadProof(fid, page) {
    const paper = $("#proofPaper");
    if (!paper) return;
    const payload = {
      text: $("#proofText") ? $("#proofText").value : S.proofText,
      x_height_mm: parseFloat($("#proofXh") ? $("#proofXh").value : 4) || 4,
      pitch_mm: parseFloat($("#proofPitch") ? $("#proofPitch").value : 8) || 8,
      lines: parseInt($("#proofLines") ? $("#proofLines").value : 23, 10) || 23,
      connections: $("#proofJoin") ? $("#proofJoin").checked : true,
      variants: $("#proofVariants") ? $("#proofVariants").checked : false,
      page: page || 1,
    };
    S.proofText = payload.text;
    try {
      const res = await api.proof(fid, payload);
      if (!paper.isConnected) return;
      S.proofData = res;
      paper.innerHTML = res.svg.replace(/^<\?xml[^>]*\?>\s*/, "");
      const info = $("#proofPageInfo");
      if (info) info.textContent = `лист ${res.page} из ${res.pages}`;
      const miss = $("#proofMissing");
      if (miss) miss.textContent = res.missing.length ? `нет глифов: ${res.missing.slice(0, 12).join(" ")}` : "";
      if ($("#proofPrev")) $("#proofPrev").disabled = res.page <= 1;
      if ($("#proofNext")) $("#proofNext").disabled = res.page >= res.pages;
    } catch (err) {
      paper.innerHTML = `<div class="empty-center">${esc(err.message)}</div>`;
    }
  }

  /* ------------------------------------------------------------------ editor */
  async function renderEditor(fid, char) {
    S.fid = fid;
    updateChrome();
    $("#view").innerHTML = `<div class="loading"><span class="spinner"></span>Открываю глифы…</div>`;
    try {
      await Ink.editor.mount($("#view"), fid, char);
    } catch (err) {
      $("#view").innerHTML = `<div class="empty-state"><h3>Не удалось открыть редактор</h3><p>${esc(err.message)}</p></div>`;
    }
  }

  /* ------------------------------------------------------------------ create */
  async function renderCreate() {
    await refreshState();
    if (!S.create.specimenId || !S.specimens.some((s) => s.id === S.create.specimenId)) {
      S.create.specimenId = S.specimens.length ? S.specimens[0].id : null;
    }
    const chosen = S.specimens.find((s) => s.id === S.create.specimenId);
    if (!S.create.scan && chosen) S.create.family = S.create.family === "Hand" ? chosen.name.replace(/^Прописи\s*/i, "") || "Hand" : S.create.family;
    const step = S.create.result ? 4 : S.create.scan ? 3 : chosen ? 2 : 1;
    const groupDefs = (S.data && S.data.specimen_groups) || [];
    const selectedSet = new Set(S.create.groups && S.create.groups.length ? S.create.groups : groupDefs.filter((g) => g.default).map((g) => g.id));
    const selDefs = groupDefs.filter((g) => selectedSet.has(g.id));
    const estPages = 1 + selDefs.reduce((a, g) => a + (g.pages || 0), 0);
    const estChars = selDefs.reduce((a, g) => a + (g.chars || 0), 0);
    const groupCards = groupDefs.map((g) => {
      const checked = selectedSet.has(g.id);
      const badge = g.chars ? `${g.chars} симв. · ${g.pages} стр.` : `${g.pages} стр.`;
      return `<label class="spec-group-card ${checked ? "active" : ""}">
        <input type="checkbox" data-spec-group="${g.id}" ${checked ? "checked" : ""}>
        <div class="spec-group-info">
          <div class="spec-group-top"><b>${esc(g.title)}</b><span class="spec-group-meta">${badge}</span></div>
          <div class="spec-group-sample">${esc(g.sample)}</div>
        </div>
      </label>`;
    }).join("");
    const specRows = S.specimens.map((s) => {
      const gCount = s.groups && s.groups.length ? ` · ${s.groups.length} гр.` : "";
      return `<div class="specimen-row ${s.id === S.create.specimenId ? "active" : ""}" data-spec="${s.id}">
        ${icon("file")}<div class="grow"><b>${esc(s.name)}</b><span>${s.pages} стр. · ${s.chars || 0} клеток${gCount} · ${Ink.date(s.created)}</span></div>
        <button class="btn tiny ghost" data-pdf="${s.id}" type="button">PDF</button></div>`;
    }).join("");
    const previews = chosen && chosen.previews ? chosen.previews.slice(0, 8).map((p, i) =>
      `<img src="/api/specimens/${chosen.id}/preview?n=${i + 1}" alt="Страница ${i + 1}" loading="lazy">`).join("") : "";
    const scan = S.create.scan;
    const result = S.create.result;

    $("#view").innerHTML = `
      ${pageHead({
        eyebrow: "Создание",
        title: "Шрифт из прописей",
        sub: "Сгенерируйте бланк с нужными группами символов, заполните его от руки, отсканируйте и соберите шрифт. Прописи и карта страниц создаются вместе — OCR не нужен.",
        actions: `<button class="btn" id="crLibrary">${icon("library")} Библиотека</button>`,
      })}
      <div class="stepper">
        <div class="step ${step === 1 ? "active" : step > 1 ? "done" : ""}"><b>1</b>Прописи</div>
        <div class="step ${step === 2 ? "active" : step > 2 ? "done" : ""}"><b>2</b>Скан</div>
        <div class="step ${step === 3 ? "active" : step > 3 ? "done" : ""}"><b>3</b>Сборка</div>
        <div class="step ${step === 4 ? "active" : ""}"><b>4</b>Готово</div>
      </div>

      <div class="create-grid">
        <div>
          <section class="panel">
            <div class="panel-head"><div><h2>1. Прописи и карта страниц</h2>
              <p>PDF на A4 с крестиками для калибровки и выбранными группами символов</p></div></div>
            <div class="panel-body">
              <div class="field-row" style="gap:8px">
                <input class="input" id="specName" placeholder="Имя владельца почерка" value="${Ink.attr(chosen ? chosen.name : "Прописи")}" style="flex:1">
                <button class="btn primary" id="btnMakeSpecimen">${icon("sparkles")} Создать PDF</button>
              </div>
              ${groupDefs.length ? `
              <div class="spec-groups-box">
                <div class="spec-groups-head">
                  <span class="spec-groups-title">Группы символов (<b id="specEstSummary">${estChars} симв. · ${estPages} стр.</b>)</span>
                  <div class="spec-presets">
                    <button class="btn tiny ghost" type="button" data-spec-preset="default">Стандартные</button>
                    <button class="btn tiny ghost" type="button" data-spec-preset="chem">+ Химия / математика</button>
                    <button class="btn tiny ghost" type="button" data-spec-preset="extra">Только спецсимволы</button>
                    <button class="btn tiny ghost" type="button" data-spec-preset="all">Все группы</button>
                  </div>
                </div>
                <div class="spec-groups-grid" id="specGroupsGrid">${groupCards}</div>
              </div>` : ""}
              <div id="specimenJob" class="job-box"></div>
              ${S.specimens.length ? `<div class="divider"></div><div class="specimen-list">${specRows}</div>` : ""}
              ${previews ? `<div class="preview-strip">${previews}</div>` : ""}
              <p class="faint" style="font-size:10.8px;margin:12px 0 0">Печатайте <b>в масштабе 100 %</b>, без «вписать в страницу». Заполняйте той же ручкой, что и конспекты; не обводите серые образцы.</p>
            </div>
          </section>

          <section class="panel" style="margin-top:16px">
            <div class="panel-head"><div><h2>2. Скан заполненных прописей</h2>
              <p>PDF со сканера или фотографии страниц. Скан должен быть сделан по этим прописям</p></div></div>
            <div class="panel-body">
              <div class="dropzone" id="scanDrop">${icon("upload")}
                <strong>Перетащите PDF или фотографии</strong>
                <span>PDF · JPG · PNG · несколько страниц подряд</span>
                <input type="file" id="scanInput" accept=".pdf,image/*" multiple hidden>
              </div>
              <div id="scanStatus">${scan ? `<div class="file-line">${icon("file")}<div class="grow">${esc(scan.name)}</div><span class="faint">${scan.pages} стр.</span><button class="btn tiny ghost" id="scanClear" type="button">убрать</button></div>` : ""}</div>
            </div>
          </section>

          <section class="panel" style="margin-top:16px">
            <div class="panel-head"><div><h2>3. Сборка шрифта</h2>
              <p>Разбор клеток, метрики, TTF и пять вариантов на букву</p></div></div>
            <div class="panel-body">
              <div class="field-grid" style="grid-template-columns:1.4fr 1fr 1fr">
                <div class="field"><label>Название шрифта</label><input class="input" id="crFamily" value="${Ink.attr(S.create.family || "Hand")}"></div>
                <div class="field"><label>Разрешение скана</label>
                  <select class="select" id="crDpi">${[300, 400, 500, 600].map((v) => `<option value="${v}" ${(S.create.dpi || 400) === v ? "selected" : ""}>${v} dpi</option>`).join("")}</select></div>
                <div class="field"><label>&nbsp;</label><button class="btn primary" id="btnBuild" ${chosen && scan ? "" : "disabled"}>${icon("play")} Собрать</button></div>
              </div>
              <div id="buildJob" class="job-box"></div>
              <div id="buildResult">${result ? buildResultHtml(result) : ""}</div>
            </div>
          </section>
        </div>

        <aside>
          <section class="panel">
            <div class="panel-head"><div><h2>Как это работает</h2></div></div>
            <div class="panel-body help-text">
              <p><b>1.</b> Приложение печатает бланк и запоминает, какой символ в какой клетке. Поэтому разбор не гадает по картинке.</p>
              <p><b>2.</b> Вы пишете буквы от руки в клетках, стоя на пунктирной линии.</p>
              <p><b>3.</b> Скан выравнивается по крестикам, чернила режутся на строки и клетки, из штрихов собирается однолинейный шрифт.</p>
              <p><b>4.</b> Метрики нормализуются, шрифт прореживается, собираются TTF и варианты. Дальше — правка в редакторе.</p>
              <div class="divider"></div>
              <p class="faint">Если скан снят не с этих прописей, строки не совпадут с картой. Пересоздайте бланк и отсканируйте заново.</p>
            </div>
          </section>
          <section class="panel" style="margin-top:16px">
            <div class="panel-head"><div><h2>Что понадобится</h2></div></div>
            <div class="panel-body help-text">
              <p>• Принтер и лист A4<br>• Ручка, которой пишете обычно<br>• Сканер 300–600 dpi или камера телефона<br>• Ровный свет и лист без сгибов</p>
            </div>
          </section>
        </aside>
      </div>`;

    $("#crLibrary").onclick = () => app.go("#/library");
    $("#btnMakeSpecimen").onclick = makeSpecimen;
    const syncGroupSummary = () => {
      const checked = Array.from($("#view").querySelectorAll("[data-spec-group]:checked")).map((i) => i.dataset.specGroup);
      S.create.groups = checked;
      $("#view").querySelectorAll("[data-spec-group]").forEach((inp) => {
        const card = inp.closest(".spec-group-card");
        if (card) card.classList.toggle("active", inp.checked);
      });
      const sel = groupDefs.filter((g) => checked.includes(g.id));
      const p = 1 + sel.reduce((a, g) => a + (g.pages || 0), 0);
      const c = sel.reduce((a, g) => a + (g.chars || 0), 0);
      const el = $("#specEstSummary");
      if (el) el.textContent = `${c} симв. · ${p} стр.`;
    };
    $("#view").querySelectorAll("[data-spec-group]").forEach((inp) => {
      inp.addEventListener("change", syncGroupSummary);
    });
    const PRESETS = {
      default: ["cyrillic", "latin", "digits_punct", "practice"],
      chem: ["cyrillic", "latin", "digits_punct", "ascii_ext", "greek", "arrows", "superscripts", "subscripts", "math", "typography"],
      extra: ["ascii_ext", "greek", "arrows", "superscripts", "subscripts", "math", "typography"],
      all: groupDefs.map((g) => g.id),
    };
    $("#view").querySelectorAll("[data-spec-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const want = new Set(PRESETS[btn.dataset.specPreset] || PRESETS.default);
        $("#view").querySelectorAll("[data-spec-group]").forEach((inp) => {
          inp.checked = want.has(inp.dataset.specGroup);
        });
        syncGroupSummary();
      });
    });
    $("#scanDrop").onclick = () => $("#scanInput").click();
    $("#scanInput").onchange = (e) => {
      const files = Array.from(e.target.files || []);
      e.target.value = "";
      if (files.length) handleScanFiles(files);
    };
    const clear = $("#scanClear");
    if (clear) clear.onclick = () => { S.create.scan = null; renderCreate(); };
    $("#view").querySelectorAll("[data-spec]").forEach((row) => {
      row.addEventListener("click", (e) => {
        if (e.target.closest("[data-pdf]")) return;
        S.create.specimenId = row.dataset.spec;
        S.create.family = S.create.family === "Hand" ? (S.specimens.find((s) => s.id === row.dataset.spec)?.name || "Hand") : S.create.family;
        renderCreate();
      });
    });
    $("#view").querySelectorAll("[data-pdf]").forEach((btn) => {
      btn.addEventListener("click", (e) => { e.stopPropagation(); Ink.saveUrl(`/api/specimens/${btn.dataset.pdf}/pdf`, "Прописи.pdf"); });
    });
    $("#crFamily").addEventListener("input", (e) => { S.create.family = e.target.value; });
    $("#crDpi").addEventListener("change", (e) => { S.create.dpi = parseInt(e.target.value, 10) || 400; });
    $("#btnBuild").onclick = startBuild;
    if (result) bindBuildResult(result);
  }

  function buildResultHtml(result) {
    const font = result.font || {};
    const empty = result.empty || [];
    return `<div class="divider"></div>
      <div class="issue-empty">${icon("check")} Шрифт «${esc(font.name || "—")}» собран: ${font.stats ? font.stats.glyphs : "?"} глифов.</div>
      ${empty.length ? `<p class="warn-note">Пустые клетки (${empty.length}): ${empty.slice(0, 40).map(esc).join(" ")}</p>` : ""}
      ${(result.warnings || []).length ? `<p class="warn-note">${result.warnings.map(esc).join("<br>")}</p>` : ""}
      <div class="btn-row" style="margin-top:10px">
        <button class="btn primary" data-open-result="${font.id}">${icon("pen")} Открыть шрифт</button>
        <button class="btn" data-open-result-editor="${font.id}">${icon("eye")} Проверить глифы</button>
      </div>`;
  }

  function bindBuildResult(result) {
    const host = $("#buildResult");
    if (!host || !result || !result.font) return;
    host.querySelectorAll("[data-open-result]").forEach((b) => b.onclick = () => app.go(`#/font/${result.font.id}/overview`));
    host.querySelectorAll("[data-open-result-editor]").forEach((b) => b.onclick = () => app.go(`#/font/${result.font.id}/glyphs`));
  }

  async function makeSpecimen() {
    const name = ($("#specName").value || "Прописи").trim();
    const groups = Array.from($("#view").querySelectorAll("[data-spec-group]:checked")).map((i) => i.dataset.specGroup);
    if (!groups.length || (groups.length === 1 && groups[0] === "practice")) {
      Ink.toast("Выберите хотя бы одну группу символов", "err");
      return;
    }
    S.create.groups = groups;
    const btn = $("#btnMakeSpecimen");
    Ink.busy(btn, true, "генерирую");
    try {
      const res = await api.createSpecimen({ name, groups });
      await runJobIn("#specimenJob", res.job, async (job) => {
        await refreshState();
        const spec = job.result && job.result.specimen;
        if (spec) S.create.specimenId = spec.id;
        Ink.toast("Прописи готовы — скачайте PDF и распечатайте", "ok");
        if (S.route[0] === "create") renderCreate();
      });
    } catch (err) {
      Ink.toast(err.message, "err");
      Ink.busy(btn, false);
    } finally {
      if (document.body.contains(btn)) Ink.busy(btn, false);
    }
  }

  async function handleScanFiles(files) {
    if (S.create.uploading) { Ink.toast("Дождитесь окончания загрузки", "info"); return; }
    S.create.uploading = true;
    const status = $("#scanStatus");
    if (status) status.innerHTML = `<div class="file-line"><span class="spinner"></span><div class="grow">Загружаю ${files.length} файл(ов)…</div></div>`;
    try {
      const pdfs = files.filter((f) => /\.pdf$/i.test(f.name));
      let upload;
      if (pdfs.length) {
        if (pdfs.length > 1) Ink.toast("Выбрано несколько PDF — беру первый", "info");
        else if (files.length > 1 && pdfs.length !== files.length) Ink.toast("Беру первый PDF, остальные файлы пропущены", "info");
        upload = (await api.upload(pdfs[0], "scan")).upload;
      } else {
        const imgs = files
          .filter((f) => /\.(png|jpe?g|webp|bmp|tiff?)$/i.test(f.name))
          .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }));
        if (!imgs.length) throw new Error("Нужен PDF или изображения страниц (PNG, JPG, WEBP, BMP, TIFF)");
        if (imgs.length < files.length) {
          Ink.toast(`Пропущено неподдерживаемых файлов: ${files.length - imgs.length}`, "info");
        }
        const ids = [];
        for (let i = 0; i < imgs.length; i++) {
          if (status) status.innerHTML = `<div class="file-line"><span class="spinner"></span><div class="grow">Загружаю ${i + 1} из ${imgs.length}: ${esc(imgs[i].name)}</div></div>`;
          const res = await api.upload(imgs[i], "scan");
          ids.push(res.upload.id);
        }
        if (status) status.innerHTML = `<div class="file-line"><span class="spinner"></span><div class="grow">Собираю страницы в PDF…</div></div>`;
        upload = (await api.combineScans(ids, "Скан прописей")).upload;
      }
      S.create.scan = upload;
      S.create.result = null;
      Ink.toast(`Скан загружен: ${upload.pages || "?"} стр.`, "ok");
      if (S.route[0] === "create") renderCreate();
    } catch (err) {
      Ink.toast(err.message, "err");
      if (status) status.innerHTML = `<div class="file-line">${icon("alert")}<div class="grow">${esc(err.message)}</div></div>`;
    } finally {
      S.create.uploading = false;
    }
  }

  async function startBuild() {
    if (!S.create.specimenId) { Ink.toast("Сначала выберите или создайте прописи", "err"); return; }
    if (!S.create.scan) { Ink.toast("Загрузите скан заполненных прописей", "err"); return; }
    const family = ($("#crFamily").value || "Hand").trim();
    const dpi = parseInt($("#crDpi").value, 10) || 400;
    S.create.family = family;
    S.create.dpi = dpi;
    const btn = $("#btnBuild");
    Ink.busy(btn, true, "собираю");
    try {
      const res = await api.createFont({
        specimen_id: S.create.specimenId,
        scan_id: S.create.scan.id,
        family, dpi,
      });
      await runJobIn("#buildJob", res.job, async (job) => {
        if (job.status === "done") {
          S.create.result = job.result;
          await refreshState();
          Ink.toast(`Шрифт «${family}» готов`, "ok");
          if (S.route[0] === "create") renderCreate();
        } else if (job.status === "error") {
          Ink.toast("Сборка не удалась: " + job.error, "err");
        }
      });
    } catch (err) {
      Ink.toast(err.message, "err");
    } finally {
      if (document.body.contains(btn)) Ink.busy(btn, false);
    }
  }

  async function runJobIn(selector, initialJob, onDone) {
    const host = typeof selector === "string" ? $(selector) : selector;
    if (!host) return;
    let job = initialJob;
    const box = Ink.jobBox(host, job);
    const logEl = box.querySelector("[data-log]");
    const bar = box.querySelector(".progress i");
    const msg = box.querySelector(".job-message");
    const cancel = box.querySelector("[data-cancel]");
    if (cancel) cancel.onclick = () => { api.cancelJob(job.id).catch(() => {}); cancel.disabled = true; };
    let offset = 0;
    let done = false;
    while (!done) {
      await new Promise((r) => setTimeout(r, 650));
      try {
        job = (await api.job(job.id, offset)).job;
      } catch (err) {
        if (logEl) logEl.innerHTML += `\n${esc(err.message)}`;
        break;
      }
      if (job.log && job.log.length) {
        offset = job.log_from + job.log.length;
        if (logEl) {
          logEl.innerHTML += (logEl.innerHTML ? "\n" : "") + job.log.map(esc).join("\n");
          logEl.scrollTop = logEl.scrollHeight;
        }
      }
      if (bar) bar.style.width = (job.progress || 2) + "%";
      if (msg) msg.textContent = job.message || "работаю";
      done = job.status === "done" || job.status === "error" || job.status === "cancelled";
    }
    if (bar) bar.style.width = "100%";
    const statusEl = box.querySelector(".job-status");
    if (statusEl) {
      statusEl.innerHTML = job.status === "done"
        ? `${icon("check")}<span>готово</span>`
        : job.status === "error"
          ? `${icon("alert")}<span>ошибка: ${esc(job.error || "")}</span>`
          : `${icon("alert")}<span>остановлено</span>`;
    }
    if (onDone) await onDone(job);
  }

  /* ------------------------------------------------------------------ repair */
  async function renderRepair() {
    await refreshState();
    const result = S.repair.result;
    $("#view").innerHTML = `
      ${pageHead({
        eyebrow: "Ремонт",
        title: "Починить SVG-шрифт",
        sub: "Поломанный «ленточный» шрифт из SVG: контуры-ленты превращаются в осевые линии, отрицательные ширины исправляются, точки и кавычки восстанавливаются.",
        actions: `<button class="btn" id="rpLibrary">${icon("library")} Библиотека</button>`,
      })}
      <div class="repair-hero">
        <section class="panel">
          <div class="panel-head"><div><h2>Файл поломанного шрифта</h2><p>SVG из старого генератора, Inkscape или чужой программы</p></div></div>
          <div class="panel-body">
            <div class="dropzone" id="repairDrop">${icon("wrench")}
              <strong>Перетащите поломанный SVG</strong>
              <span>или нажмите, чтобы выбрать файл</span>
              <input type="file" id="repairInput" accept=".svg,image/svg+xml" hidden>
            </div>
            <div class="field-row" style="margin-top:12px">
              <input class="input" id="repairFamily" placeholder="Название семейства, например Zahar" value="Repaired" style="flex:1">
              <button class="btn" id="repairDemo" type="button" ${S.data && S.data.demo_broken ? "" : "disabled"}>${icon("play")} Демо</button>
            </div>
            <div id="repairJob" class="job-box"></div>
            <div id="repairResult">${result ? repairResultHtml(result) : ""}</div>
          </div>
        </section>
        <aside>
          <section class="panel">
            <div class="panel-head"><div><h2>Что лечится</h2></div></div>
            <div class="panel-body help-text">
              <p>• Отрицательные <code>horiz-adv-x</code> и наложения букв</p>
              <p>• Замкнутые ленты вместо одиночной линии</p>
              <p>• Нет кавычек, тире, NBSP и точки</p>
              <p>• Масштаб, не совпадающий с набором Хёрши</p>
              <div class="divider"></div>
              <p class="faint">Если это не «ленточный» шрифт, а уже однолинейный — просто откройте его в библиотеке, ремонт не нужен.</p>
            </div>
          </section>
        </aside>
      </div>`;

    $("#rpLibrary").onclick = () => app.go("#/library");
    $("#repairDrop").onclick = () => $("#repairInput").click();
    $("#repairInput").onchange = (e) => {
      const file = e.target.files && e.target.files[0];
      e.target.value = "";
      if (file) handleRepairFile(file);
    };
    $("#repairDemo").onclick = () => runRepair({ demo: true });
    if (result) bindRepairResult(result);
  }

  function repairResultHtml(result) {
    const before = result.before || {}, after = result.after || {};
    const font = result.font || {};
    const prev = result.previews || {};
    const jobId = result.__jobId || "";
    const img = (name, label) => name
      ? `<div class="ba-card"><div class="ba-head"><span>${label}</span></div><div class="ba-body"><img src="/api/jobs/${jobId}/artifact?name=${encodeURIComponent(name)}" alt="${label}"></div></div>`
      : "";
    return `<div class="divider"></div>
      <div class="issue-empty">${icon("check")} Готово: «${esc(font.name || "")}» — ${font.stats ? font.stats.glyphs : "?"} глифов.</div>
      <div class="before-after">
        ${img(prev.before, "до")}
        ${img(prev.after, "после")}
      </div>
      <div class="ba-stats" style="border:0;padding:9px 0">
        <span>глифов: <b>${before.glyphs || 0} → ${after.glyphs || 0}</b></span>
        <span>узлов: <b>${before.stats ? before.stats.nodes : "—"} → ${after.stats ? after.stats.nodes : "—"}</b></span>
        <span>штрихов: <b>${before.stats ? before.stats.strokes : "—"} → ${after.stats ? after.stats.strokes : "—"}</b></span>
      </div>
      <div class="btn-row" style="margin-top:10px">
        <button class="btn primary" data-open-result="${font.id}">${icon("pen")} Открыть шрифт</button>
        <button class="btn" data-open-result-editor="${font.id}">${icon("eye")} Редактор</button>
      </div>`;
  }

  function bindRepairResult(result) {
    const host = $("#repairResult");
    if (!host || !result || !result.font) return;
    host.querySelectorAll("[data-open-result]").forEach((b) => b.onclick = () => app.go(`#/font/${result.font.id}/overview`));
    host.querySelectorAll("[data-open-result-editor]").forEach((b) => b.onclick = () => app.go(`#/font/${result.font.id}/glyphs`));
  }

  async function handleRepairFile(file) {
    if (!/\.svg$/i.test(file.name)) { Ink.toast("Нужен SVG-файл", "err"); return; }
    const host = $("#repairJob");
    if (host) host.innerHTML = `<div class="file-line"><span class="spinner"></span><div class="grow">Загружаю ${esc(file.name)}…</div></div>`;
    try {
      const up = (await api.upload(file, "font")).upload;
      await runRepair({ upload_id: up.id });
    } catch (err) { Ink.toast(err.message, "err"); }
  }

  async function runRepair(payload) {
    const family = ($("#repairFamily") && $("#repairFamily").value.trim()) || "Repaired";
    const host = $("#repairJob");
    if (host) host.innerHTML = `<div class="job-console">Готовлю ремонт…</div>`;
    try {
      const res = await api.repair(Object.assign({ family }, payload));
      await runJobIn("#repairJob", res.job, async (job) => {
        if (job.status === "done") {
          S.repair.result = Object.assign({}, job.result, { __jobId: job.id });
          await refreshState();
          Ink.toast("Шрифт отремонтирован", "ok");
          renderRepair();
        } else if (job.status === "error") {
          Ink.toast("Ремонт не удался: " + job.error, "err");
        }
      });
    } catch (err) { Ink.toast(err.message, "err"); }
  }

  /* ------------------------------------------------------------------ TTF -> pen */
  async function renderFromTtf() {
    await refreshState();
    const t = S.ttf;
    const result = t.result;
    const ready = !!t.upload;
    $("#view").innerHTML = `
      ${pageHead({
        eyebrow: "Из TTF",
        title: "Сделать однолинейный шрифт из TTF",
        sub: "Залейте TTF или OTF: контуры букв превращаются в осевые линии для пера. Шрифт попадёт в библиотеку и будет доступен в редакторе, пробе и экспорте.",
        actions: `<button class="btn" id="ttfLibrary">${icon("library")} Библиотека</button>`,
      })}
      <div class="repair-hero">
        <section class="panel">
          <div class="panel-head"><div><h2>Исходный TTF</h2><p>Лучше всего работают рукописные и тонкие однолинейные шрифты</p></div></div>
          <div class="panel-body">
            <div class="dropzone" id="ttfDrop">${icon("type")}
              <strong>Перетащите TTF/OTF</strong>
              <span>или нажмите, чтобы выбрать файл</span>
              <input type="file" id="ttfInput" accept=".ttf,.otf,font/ttf,font/otf" hidden>
            </div>
            <div class="file-line" id="ttfFileLine" style="margin-top:10px;${ready ? "" : "display:none"}">
              <span class="pill info">файл</span><span class="grow" id="ttfFileName">${esc(t.filename || "")}</span>
            </div>
            <div class="ttf-options">
              <div class="field"><label>Название шрифта в библиотеке</label>
                <input class="input" id="ttfFamily" placeholder="Например, Ink Free — перо" value="${Ink.attr(t.family || "")}">
              </div>
              <div class="field"><label>Набор символов</label>
                <select class="select" id="ttfCharset">
                  <option value="cyrlat">Кириллица + латиница + цифры и знаки</option>
                  <option value="cyr">Только кириллица + цифры и знаки</option>
                  <option value="lat">Только латиница + цифры и знаки</option>
                  <option value="all">Все символы из cmap (может быть долго)</option>
                </select>
              </div>
              <div class="field">
                <label class="check-row"><input type="checkbox" id="ttfVariants" checked> Сразу сделать 5 вариантов букв</label>
                <label class="check-row"><input type="checkbox" id="ttfBuildTtf" checked> Собрать контурный TTF для Word</label>
              </div>
              <div class="btn-row">
                <button class="btn primary" id="ttfRun" type="button" ${ready ? "" : "disabled"}>${icon("sparkles")} Преобразовать в однолинейный</button>
              </div>
            </div>
            <div id="ttfJob" class="job-box"></div>
            <div id="ttfResult">${result ? ttfResultHtml(result) : ""}</div>
          </div>
        </section>
        <aside>
          <section class="panel">
            <div class="panel-head"><div><h2>Что произойдёт</h2></div></div>
            <div class="panel-body help-text">
              <p><b>1.</b> Контуры TTF заливаются и растрируются с правилом nonzero.</p>
              <p><b>2.</b> Тонкая осевая линия (скелет) каждой буквы превращается в штрихи-полилинии, точки — в спирали.</p>
              <p><b>3.</b> Узлы прореживаются, метрики и интервалы берутся из исходного TTF.</p>
              <p><b>4.</b> Справа появится сверка: серые контуры исходника, красные — будущие движения пера. Это удобно проверять глазами.</p>
              <div class="divider"></div>
              <p class="faint">Подходят рукописные и тонкие шрифты. Толстые антиквенные, декоративные и шрифты с засечками могут дать лишние ветки — их лучше править в редакторе после импорта.</p>
              <p class="faint">Преобразование выполняется локально. Лицензию исходного TTF проверяйте перед публикацией производного шрифта.</p>
            </div>
          </section>
        </aside>
      </div>`;

    $("#ttfLibrary").onclick = () => app.go("#/library");
    $("#ttfDrop").onclick = () => $("#ttfInput").click();
    $("#ttfInput").onchange = (e) => {
      const file = e.target.files && e.target.files[0];
      e.target.value = "";
      if (file) handleTtfFile(file);
    };
    $("#ttfFamily").oninput = (e) => { t.family = e.target.value; };
    const charsetEl = $("#ttfCharset");
    if (charsetEl && t.charset) charsetEl.value = t.charset;
    if (charsetEl) charsetEl.onchange = (e) => { t.charset = e.target.value; };
    $("#ttfVariants").onchange = (e) => { t.makeVariants = e.target.checked; };
    $("#ttfBuildTtf").onchange = (e) => { t.buildTtf = e.target.checked; };
    if (t.makeVariants != null) $("#ttfVariants").checked = !!t.makeVariants;
    if (t.buildTtf != null) $("#ttfBuildTtf").checked = !!t.buildTtf;
    $("#ttfRun").onclick = () => runFromTtf();
    if (result) bindTtfResult(result);
  }

  function ttfResultHtml(result) {
    const font = result.font || {};
    const st = font.stats || {};
    const sm = result.summary || {};
    const qa = result.qa || {};
    const jobId = result.__jobId || "";
    const qaUrl = jobId
      ? `/api/jobs/${jobId}/artifact?name=${encodeURIComponent(qa.png || "qa/qa.png")}`
      : `/api/fonts/${font.id}/file?kind=ttf-qa`;
    const warnings = (result.warnings || []);
    const src = result.source || {};
    return `<div class="divider"></div>
      <div class="issue-empty">${icon("check")} Готово: «${esc(font.name || "")}» — ${st.glyphs || 0} глифов, ${st.strokes || 0} штрихов.</div>
      <div class="ba-stats" style="border:0;padding:9px 0">
        <span>конвертировано: <b>${sm.converted || 0} / ${sm.selected_ink != null ? sm.selected_ink : ((sm.selected || 0) - (sm.spaces || 0))}</b></span>
        <span>узлов: <b>${Ink.fmt(st.nodes || 0)}</b></span>
        <span>проверка: <b>${result.validation ? result.validation.score + "%" : "—"}</b></span>
      </div>
      ${warnings.length ? `<div class="warn-note">${warnings.map(esc).join("<br>")}</div>` : ""}
      ${(result.skipped || []).length ? `<p class="faint" style="font-size:10.5px">Пропущено: ${esc(result.skipped.slice(0, 8).map((x) => x.char || "?").join(" "))}</p>` : ""}
      <p class="faint" style="font-size:10.5px;margin:8px 0 4px">Сверка: серые контуры исходного TTF, красные — осевые линии Inkfont.</p>
      <a href="${qaUrl}" target="_blank" rel="noopener" title="Открыть сверку в полном размере">
        <img class="ttf-qa-img" src="${qaUrl}" alt="Сверка контуров TTF и однолинейного результата" loading="lazy">
      </a>
      <div class="btn-row" style="margin-top:10px">
        <button class="btn primary" data-ttf-open="${font.id}" type="button">${icon("pen")} Открыть шрифт</button>
        <button class="btn" data-ttf-edit="${font.id}" type="button">${icon("eye")} Редактор</button>
        <button class="btn tiny" data-ttf-report="${font.id}" type="button">${icon("download")} report.json</button>
      </div>
      ${src.family ? `<p class="faint" style="font-size:10.5px;margin-top:8px">Источник: ${esc(src.family)}${src.version ? " · " + esc(src.version) : ""}. ${src.copyright ? esc(src.copyright).slice(0, 180) : ""}</p>` : ""}`;
  }

  function bindTtfResult(result) {
    const host = $("#ttfResult");
    if (!host || !result || !result.font) return;
    const fid = result.font.id;
    const fname = `${result.font.name || "font"}-ttf-report.json`;
    host.querySelectorAll("[data-ttf-open]").forEach((b) => b.onclick = () => app.go(`#/font/${fid}/overview`));
    host.querySelectorAll("[data-ttf-edit]").forEach((b) => b.onclick = () => app.go(`#/font/${fid}/glyphs`));
    host.querySelectorAll("[data-ttf-report]").forEach((b) => b.onclick = () => Ink.saveUrl(`/api/fonts/${fid}/file?kind=ttf-report`, fname));
  }

  async function handleTtfFile(file) {
    if (!file || !/\.(ttf|otf)$/i.test(file.name)) { Ink.toast("Нужен файл TTF или OTF", "err"); return; }
    const t = S.ttf;
    t.upload = null;
    t.filename = file.name;
    t.result = null;
    const baseName = file.name.replace(/\.(ttf|otf)$/i, "");
    t.family = baseName;
    const line = $("#ttfFileLine");
    const nameEl = $("#ttfFileName");
    if (line) { line.style.display = ""; }
    if (nameEl) nameEl.textContent = file.name + " · загружаю…";
    const fam = $("#ttfFamily");
    if (fam) { fam.value = baseName; t.family = baseName; }
    const oldResult = $("#ttfResult"); if (oldResult) oldResult.innerHTML = "";
    try {
      const up = (await api.upload(file, "ttf")).upload;
      t.upload = up;
      if (nameEl) nameEl.textContent = file.name + " · загружен";
      const run = $("#ttfRun"); if (run) run.disabled = false;
      Ink.toast("TTF загружен — можно преобразовать", "ok");
    } catch (err) {
      if (nameEl) nameEl.textContent = file.name + " · ошибка загрузки";
      Ink.toast(err.message, "err");
    }
  }

  async function runFromTtf() {
    const t = S.ttf;
    if (!t.upload) { Ink.toast("Сначала выберите TTF-файл", "info"); return; }
    const family = ($("#ttfFamily").value || "").trim() || t.family || "TTF Pen";
    const charset = $("#ttfCharset").value || "cyrlat";
    const payload = {
      upload_id: t.upload.id, family, charset,
      make_variants: $("#ttfVariants").checked,
      build_ttf: $("#ttfBuildTtf").checked,
    };
    t.family = family; t.charset = charset;
    t.makeVariants = payload.make_variants; t.buildTtf = payload.build_ttf;
    const btn = $("#ttfRun");
    if (btn) btn.disabled = true;
    try {
      const res = await api.fromTtf(payload);
      await runJobIn("#ttfJob", res.job, async (job) => {
        if (job.status === "done") {
          S.ttf.result = Object.assign({}, job.result, { __jobId: job.id });
          await refreshState();
          Ink.toast(`Шрифт «${family}» готов`, "ok");
          if (S.route[0] === "from-ttf") renderFromTtf();
        } else if (job.status === "error") {
          Ink.toast("Не удалось: " + job.error, "err");
        }
      });
    } catch (err) { Ink.toast(err.message, "err"); }
    finally { if (document.body.contains(btn)) btn.disabled = false; }
  }

  /* ------------------------------------------------------------------ variants */
  async function renderVariants(fid) {
    const d = await api.font(fid);
    S.detail = d;
    S.fid = fid;
    updateChrome();
    let data = null;
    if (d.variants) {
      try { data = await fetch(`/api/fonts/${fid}/variants`).then((r) => r.json()); } catch (_e) { data = null; }
    }
    const cap = (d.metrics.cap_measured || d.metrics.cap_face || 662);
    const cards = data && data.chars ? Object.keys(data.chars).sort((a, b) => (a.codePointAt(0) || 0) - (b.codePointAt(0) || 0)).map((ch) => {
      const entry = data.chars[ch];
      const paths = (entry.paths || []).map((p) => Ink.variantSvg(p, entry.adv, cap)).join("");
      return `<div class="variant-card">
        <div class="variant-card-head"><b>${esc(ch)}</b><span>U+${(ch.codePointAt(0) || 0).toString(16).toUpperCase().padStart(4, "0")}</span><span style="margin-left:auto">${(entry.paths || []).length} начертаний</span></div>
        <div class="variant-card-body">${paths}</div>
        <div class="variant-index">базовое · 1 · 2 · 3 · 4</div>
      </div>`;
    }).join("") : "";

    const curStyle = (data && data.style === "classic") ? "classic" : "vivid";
    const styleSelect = `<select class="input" id="varStyle" aria-label="Стиль вариантов" style="width:auto;min-width:180px">
      <option value="vivid"${curStyle === "vivid" ? " selected" : ""}>Новые (различнее)</option>
      <option value="classic"${curStyle === "classic" ? " selected" : ""}>Старые (похожее)</option>
    </select>`;

    $("#view").innerHTML = `
      ${pageHead({
        eyebrow: `${d.font.family}`,
        title: "Варианты букв",
        sub: "Пять начертаний одной буквы с одинаковым advance: строка не плывёт, а текст перестаёт выглядеть штампованным.",
        actions: `<button class="btn" id="varBack">${icon("arrow-left")} Обзор</button>
          ${data ? styleSelect : ""}
          ${data ? `<button class="btn ${d.font.variants_stale ? "primary" : ""}" id="varRegen">${icon("refresh")} Пересоздать</button>` : ""}
          ${data ? `<button class="btn danger" id="varDelete">${icon("trash")} Удалить</button>` : ""}
          ${data ? `<button class="btn ${d.font.variants_stale ? "" : "primary"}" id="varDownload">${icon("download")} JSON</button>` : ""}`,
      })}
      ${d.font.variants_stale ? `<div class="rebuild-banner"><div class="rb-text">${icon("alert")}<span>Шрифт менялся после создания вариантов — нажмите <b>«Пересоздать»</b>, чтобы подтянуть правки глифов.</span></div></div>` : ""}
      ${data ? `<div class="stats-strip" style="grid-template-columns:repeat(3,1fr)">
          <div class="stat-tile"><b>${esc(data.count || 5)}</b><span>начертаний на букву</span></div>
          <div class="stat-tile"><b>${Object.keys(data.chars || {}).length}</b><span>букв с вариантами</span></div>
          <div class="stat-tile"><b>${curStyle === "classic" ? "Старые (похожее)" : "Новые (различнее)"}</b><span>стиль вариантов</span></div>
        </div>
        <div class="variant-grid">${cards}</div>`
      : `<section class="panel"><div class="panel-body">
          <div class="empty-state" style="padding:40px 20px">${icon("layers")}
            <h3>Вариантов пока нет</h3>
            <p>Приложение сделает базовое начертание и четыре копии. Выберите стиль: «Новые» сильнее меняют форму и изгибы штрихов, «Старые» — ближе к оригиналу. Advance сохраняется.</p>
            <div style="display:flex;gap:10px;justify-content:center;align-items:center;flex-wrap:wrap">
              ${styleSelect}
              <button class="btn primary" id="varCreate">${icon("sparkles")} Создать 5 вариантов</button>
            </div>
          </div></div></section>`}`;

    $("#varBack").onclick = () => app.go(`#/font/${fid}/overview`);
    const create = $("#varCreate");
    if (create) create.onclick = () => generateVariants(fid, create);
    const regen = $("#varRegen");
    if (regen) regen.onclick = async () => {
      const ok = await Ink.confirm("Пересоздать варианты?", "Текущий файл вариантов будет заменён новым набором.", { label: "Пересоздать" });
      if (ok) generateVariants(fid, regen);
    };
    const del = $("#varDelete");
    if (del) del.onclick = async () => {
      const ok = await Ink.confirm("Удалить варианты?", "Плоттер снова будет использовать только базовое начертание.", { label: "Удалить", danger: true });
      if (!ok) return;
      try { await api.deleteVariants(fid); await refreshState(); renderVariants(fid); } catch (err) { Ink.toast(err.message, "err"); }
    };
    const dl = $("#varDownload");
    if (dl) dl.onclick = () => Ink.saveUrl(`/api/fonts/${fid}/file?kind=variants`, `${d.font.name}.variants.json`);
  }

  async function generateVariants(fid, btn) {
    Ink.busy(btn, true, "генерирую");
    const style = ($("#varStyle") && $("#varStyle").value) || "vivid";
    try {
      const res = await api.variants(fid, { style });
      Ink.toast(`Готово: ${res.letters} букв × ${res.count} начертаний`, "ok");
      await refreshState();
      renderVariants(fid);
    } catch (err) {
      Ink.toast(err.message, "err");
      Ink.busy(btn, false);
    }
  }

  /* ------------------------------------------------------------------ export */
  async function renderExport(fid) {
    const d = await api.font(fid);
    S.detail = d;
    S.fid = fid;
    updateChrome();
    const meta = d.font;
    const report = d.report;
    const ttf = meta.has_ttf;
    const alphaPages = Math.max(1, d.alphabet_pages || 1);
    const alphaButtons = Array.from({ length: alphaPages }, (_, i) => i + 1).map((pg) =>
      `<button class="btn small" data-alphabet="${pg}">${icon("download")} ${alphaPages > 1 ? "Лист " + pg : "SVG"}</button>`
    ).join(" ");
    $("#view").innerHTML = `
      ${pageHead({
        eyebrow: `${meta.family}`,
        title: "Экспорт",
        sub: "SVG — для «Текста Хёрши» и плоттера, TTF — для Word. При каждом экспорте приложение спросит, куда сохранить файл.",
        actions: `<button class="btn" id="exBack">${icon("arrow-left")} Обзор</button>
          <button class="btn primary" id="exZip">${icon("download")} Скачать комплект</button>`,
      })}
      ${rebuildBannerHtml(meta)}
      <div class="export-grid">
        <section class="panel">
          <div class="panel-head"><div><h2>Файлы шрифта</h2><p>Скачиваются сразу, без сборки</p></div></div>
          <div class="panel-body"><div class="export-list">
            <div class="export-row"><div class="fileicon">${icon("pen")}</div><div class="grow"><b>SVG-шрифт</b><span>однолинейный · для Inkscape и G-code</span></div>
              <button class="btn small" data-dl="svg">${icon("download")} SVG</button></div>
            <div class="export-row"><div class="fileicon">${icon("file")}</div><div class="grow"><b>TTF</b><span>${ttf ? (meta.ttf_stale ? "устарел · пересоберите справа перед скачиванием" : "собран · контур пера 0,45 мм") : "ещё не собран"}</span></div>
              ${ttf ? `<button class="btn small ${meta.ttf_stale ? "soft" : ""}" data-dl="ttf">${icon("download")} TTF</button>` : `<span class="pill warn">нет</span>`}</div>
            <div class="export-row"><div class="fileicon">${icon("layers")}</div><div class="grow"><b>Варианты букв</b><span>${d.variants ? `${d.variants.count} начертаний × ${d.variants.letters} букв${meta.variants_stale ? " · устарели" : ""}` : "не созданы"}</span></div>
              ${d.variants ? (meta.variants_stale ? `<button class="btn small soft" id="exVariants">${icon("refresh")} Пересоздать</button> <button class="btn small" data-dl="variants">${icon("download")} JSON</button>` : `<button class="btn small" data-dl="variants">${icon("download")} JSON</button>`) : `<button class="btn small ghost" id="exVariants">${icon("sparkles")} Создать</button>`}</div>
            <div class="export-row"><div class="fileicon">${icon("file")}</div><div class="grow"><b>Лист глифов</b><span>A4 · все символы с подписями (${alphaPages} стр.)</span></div>
              <div style="display:flex;gap:6px;flex-wrap:wrap">${alphaButtons}</div></div>
          </div></div>
        </section>

        <section class="panel">
          <div class="panel-head"><div><h2>TTF для Word</h2><p>Контур строится вокруг линии пера; пробел и NBSP добавляются всегда</p></div></div>
          <div class="panel-body">
            <div class="field"><label>Имя семейства</label><input class="input" id="ttfName" value="${Ink.attr(meta.family)}"></div>
            <div class="field-grid" style="margin-top:10px">
              <div class="field"><label>Перо, мм</label><input class="input mono" id="ttfPen" type="number" step="0.05" min="0.1" max="1.5" value="0.45"></div>
              <div class="field" style="grid-column:span 2"><label>&nbsp;</label><button class="btn primary" id="ttfBuild">${icon("refresh")} ${ttf ? "Пересобрать TTF" : "Собрать TTF"}</button></div>
            </div>
            <p class="faint" style="font-size:10.6px;margin:10px 0 0">Толще перо — жирнее контур в Word. Для плоттера используйте SVG: в TTF контур состоит из двух линий.</p>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head"><div><h2>Проверка перед экспортом</h2><p>${report.ok ? "Критичных ошибок нет" : "Есть ошибки — проверьте лист"}</p></div>
            <span class="score-badge ${Ink.scoreClass(report.score)}">${report.score}%</span></div>
          <div class="panel-body">
            <div class="kv"><span>Символов</span><b>${meta.stats ? meta.stats.glyphs : "—"}</b></div>
            <div class="kv"><span>Нет в наборе</span><b>${report.missing.length}</b></div>
            <div class="kv"><span>Узлов на глиф</span><b>${Ink.fmt(meta.stats ? meta.stats.avg_nodes : 0)}</b></div>
            ${report.counts.errors + report.counts.warnings ? `<p class="warn-note" style="margin-top:10px">${report.counts.errors} ошибок, ${report.counts.warnings} замечаний. Подробности — в обзоре шрифта.</p>` : `<div class="issue-empty">${icon("check")} Всё чисто</div>`}
          </div>
        </section>

        <section class="panel">
          <div class="panel-head"><div><h2>Куда положить</h2></div></div>
          <div class="panel-body help-text">
            <p><b>Inkscape → Текст Хёрши.</b> Скопируйте SVG в папку шрифтов расширения:</p>
            <p><code>C:\\Program Files\\Inkscape\\share\\inkscape\\extensions\\svg_fonts</code></p>
            <p>Затем <code>Расширения → Текст → Текст Хёрши</code>, выберите семейство и нажмите «Применить».</p>
            <div class="divider"></div>
            <p><b>Плоттер.</b> В Handwrite-plot загрузите этот SVG в разделе «Почерк»; варианты подхватятся автоматически, если лежат рядом с шрифтом.</p>
            <div class="divider"></div>
            <p><b>Папка данных:</b> <code>${esc(S.data ? S.data.data_dir : "")}</code></p>
            <button class="btn tiny ghost" id="exReveal" style="margin-top:8px">${icon("folder")} Открыть папку</button>
          </div>
        </section>
      </div>`;

    $("#exBack").onclick = () => app.go(`#/font/${fid}/overview`);
    $("#exZip").onclick = () => Ink.saveUrl(`/api/fonts/${fid}/file?kind=zip`, `${meta.name}-inkfont.zip`);
    const exRb = $("#view").querySelector("[data-rebuild-stale]");
    if (exRb) exRb.onclick = () => rebuildStaleArtifacts(fid, meta, exRb, () => renderExport(fid));
    $("#view").querySelectorAll("[data-dl]").forEach((b) => {
      const suffix = { svg: "svg", ttf: "ttf", variants: "variants.json" }[b.dataset.dl] || b.dataset.dl;
      b.onclick = () => Ink.saveUrl(`/api/fonts/${fid}/file?kind=${b.dataset.dl}`, `${meta.name}.${suffix}`);
    });
    $("#view").querySelectorAll("[data-alphabet]").forEach((b) => {
      b.onclick = () => Ink.saveUrl(`/api/fonts/${fid}/alphabet?page=${b.dataset.alphabet}`,
        `${meta.name}-глифы-${b.dataset.alphabet}.svg`);
    });
    const exv = $("#exVariants");
    if (exv) exv.onclick = async () => {
      Ink.busy(exv, true);
      try { await api.variants(fid); await refreshState(); renderExport(fid); }
      catch (err) { Ink.toast(err.message, "err"); Ink.busy(exv, false); }
    };
    const ttfBuild = $("#ttfBuild");
    ttfBuild.onclick = async () => {
      const name = $("#ttfName").value.trim() || meta.family;
      const pen = parseFloat($("#ttfPen").value) || 0.45;
      Ink.busy(ttfBuild, true, "собираю");
      try {
        await api.ttf(fid, { name, pen_mm: pen });
        await refreshState();
        Ink.toast("TTF собран", "ok");
        renderExport(fid);
      } catch (err) {
        Ink.toast(err.message, "err");
        Ink.busy(ttfBuild, false);
      }
    };
    const reveal = $("#exReveal");
    if (reveal) reveal.onclick = () => api.reveal().catch((e) => Ink.toast(e.message, "err"));
  }

  /* ------------------------------------------------------------------ help */
  function showHelp() {
    Ink.openModal(`
      <button class="icon-btn modal-close" type="button" aria-label="Закрыть">${icon("x")}</button>
      <h2>Как работает Inkfont</h2>
      <p>Локальная студия однолинейных шрифтов: создание из прописей, ремонт SVG и правка по узлам. Ничего не отправляется в сеть.</p>
      <div class="help-grid">
        <div>
          <h3>Четыре сценария</h3>
          <ul>
            <li><b>Из прописей</b> — PDF-бланк + скан, 13 страниц, калибровка по крестикам.</li>
            <li><b>Ремонт</b> — «ленточный» SVG превращается в одиночную линию.</li>
            <li><b>Редактор</b> — узлы, метрики, ширина, undo, автосохранение.</li>
            <li><b>Экспорт</b> — SVG для Хёрши, TTF для Word, варианты для плоттера.</li>
          </ul>
        </div>
        <div>
          <h3>Горячие клавиши</h3>
          <ul>
            <li><span class="kbd">V</span> / <span class="kbd">P</span> / <span class="kbd">A</span> / <span class="kbd">L</span> — выбор / перо (новый штрих) / узел / соединить</li>
            <li><span class="kbd">Shift</span>+клик — добавить/убрать узел, <span class="kbd">Ctrl</span>+<span class="kbd">A</span> — все узлы, <span class="kbd">Shift</span>+протяжка — рамка</li>
            <li>Перетаскивание любого выбранного узла двигает всю группу; <span class="kbd">J</span> — линией, <span class="kbd">Shift</span>+<span class="kbd">J</span> — сварить</li>
            <li><span class="kbd">Ctrl</span>+<span class="kbd">Z</span>, <span class="kbd">Ctrl</span>+<span class="kbd">Y</span> — отмена и возврат</li>
            <li><span class="kbd">Del</span> — удалить выбранные узлы, <span class="kbd">K</span> — разъединить, <span class="kbd">Tab</span> — следующий глиф</li>
            <li><span class="kbd">F</span> — вписать, колесо — масштаб</li>
            <li>Стрелки — сдвиг выбранных узлов на 1 юнит (Shift — 10)</li>
          </ul>
        </div>
      </div>
      <div class="help-section">
        <h3>Что важно для плоттера</h3>
        <ul>
          <li><b>Ширины.</b> Слишком большой advance — дыры в строке. Проверка подскажет и пересчитает.</li>
          <li><b>Посадка.</b> Заглавные и строчные должны стоять на базовой линии; хвосты — уходить ниже.</li>
          <li><b>Узлы.</b> «Швейная машинка» — это сотни узлов. Прореживание уменьшает их на 30–60 % без видимой потери формы.</li>
          <li><b>Штрихи.</b> Отдельные линии — лишние подъёмы пера. Выберите <span class="kbd">Shift</span>+клик два конца и нажмите <span class="kbd">J</span>; «авто ≤32» склеивает близкие концы.</li>
          <li><b>Из TTF.</b> Раздел «Из TTF» превращает залитые контуры TTF/OTF в осевые линии; результат, сверка и отчёт появляются в обзоре шрифта.</li>
          <li><b>Точки.</b> Кольцо перо обводит. Заливка спиралью делает точку плотной.</li>
          <li><b>Связки.</b> Заглавная со строчной соединяется, две заглавные — нет. Проба учитывает это правило.</li>
        </ul>
      </div>
      <div class="help-section">
        <h3>Данные и версии</h3>
        <p class="help-text">Всё лежит рядом с программой в папке <code>data</code>. Правки глифов сохраняются автоматически; кнопка «Сохранить» фиксирует текущий шрифт, «как новый» создаёт его копию в библиотеке. При экспорте приложение открывает диалог «Сохранить как» и спрашивает папку и имя файла.</p>
      </div>`, { wide: true });
  }

  /* ------------------------------------------------------------------ misc */
  app.onFontChanged = function (meta) {
    if (!meta) return;
    const idx = S.fonts.findIndex((f) => f.id === meta.id);
    if (idx >= 0) S.fonts[idx] = Object.assign({}, S.fonts[idx], meta);
    updateChrome();
  };

  window.addEventListener("DOMContentLoaded", app.boot);
})();
