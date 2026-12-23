/* Inkfont — shared API, DOM helpers and small UI primitives. */
(function () {
  "use strict";
  const Ink = (window.Ink = window.Ink || {});

  /* ------------------------------------------------------------------ DOM */
  Ink.qs = (sel, root) => (root || document).querySelector(sel);
  Ink.qsa = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  Ink.el = (html) => {
    const t = document.createElement("template");
    t.innerHTML = html.trim();
    return t.content.firstElementChild;
  };
  Ink.esc = (value) => String(value == null ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  Ink.attr = (value) => Ink.esc(value);
  Ink.icon = (name, cls) =>
    `<svg class="icon ${cls || ""}"><use href="#i-${name}"></use></svg>`;

  Ink.fmt = (n, digits) => {
    if (n == null || isNaN(n)) return "—";
    const d = digits == null ? (Math.abs(n) >= 100 ? 0 : 1) : digits;
    return Number(n).toLocaleString(Ink.isEn && Ink.isEn() ? "en-US" : "ru-RU", { maximumFractionDigits: d });
  };
  Ink.date = (iso) => {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d)) return "—";
    return d.toLocaleString(Ink.isEn && Ink.isEn() ? "en-US" : "ru-RU", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  };
  Ink.size = (bytes) => {
    const en = Ink.isEn && Ink.isEn();
    if (!bytes) return en ? "0 KB" : "0 КБ";
    if (bytes > 1024 * 1024 * 1024) return (bytes / 1024 / 1024 / 1024).toFixed(1) + (en ? " GB" : " ГБ");
    if (bytes > 1024 * 1024) return (bytes / 1024 / 1024).toFixed(1) + (en ? " MB" : " МБ");
    return Math.max(1, Math.round(bytes / 1024)) + (en ? " KB" : " КБ");
  };
  Ink.scoreClass = (score) => (score >= 85 ? "" : score >= 65 ? "mid" : "low");
  Ink.scoreColor = (score) => (score >= 85 ? "var(--green)" : score >= 65 ? "var(--amber)" : "var(--red)");

  /* ------------------------------------------------------------------ API */
  const api = {};
  async function request(method, path, body, timeoutMs) {
    const init = { method, headers: {} };
    if (body !== undefined && body !== null) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    let ctrl = null;
    let timer = null;
    if (timeoutMs && typeof AbortController !== "undefined") {
      ctrl = new AbortController();
      init.signal = ctrl.signal;
      timer = setTimeout(() => ctrl.abort(), timeoutMs);
    }
    let res;
    try {
      res = await fetch(path, init);
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw new Error("Сервер отвечает слишком долго. Попробуйте повторить.");
      }
      throw new Error("Сервер не отвечает. Приложение закрыто или перезапускается.");
    } finally {
      if (timer) clearTimeout(timer);
    }
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : {}; } catch (_e) { data = { error: text }; }
    if (!res.ok) {
      const msg = (data && (data.error || data.message)) || res.statusText || "Ошибка запроса";
      const error = new Error(msg);
      error.status = res.status;
      throw error;
    }
    return data;
  }
  api.req = request;
  api.state = () => request("GET", "/api/state", null, 12000);
  api.update = () => request("GET", "/api/update", null, 8000);
  api.font = (id) => request("GET", `/api/fonts/${id}`);
  api.glyph = (id, ch) => request("GET", `/api/fonts/${id}/glyph?ch=${encodeURIComponent(ch)}`);
  api.saveGlyph = (id, payload) => request("PUT", `/api/fonts/${id}/glyph`, payload);
  api.op = (id, op) => request("POST", `/api/fonts/${id}/op`, op);
  api.rename = (id, payload) => request("POST", `/api/fonts/${id}/rename`, payload);
  api.duplicate = (id, payload) => request("POST", `/api/fonts/${id}/duplicate`, payload);
  api.deleteFont = (id) => request("POST", `/api/fonts/${id}/delete`);
  api.ttf = (id, payload) => request("POST", `/api/fonts/${id}/ttf`, payload);
  api.variants = (id, payload) => request("POST", `/api/fonts/${id}/variants`, payload || {});
  api.deleteVariants = (id) => request("DELETE", `/api/fonts/${id}/variants`);
  api.revisions = (id) => request("GET", `/api/fonts/${id}/revisions`);
  api.restoreRevision = (id, revId) => request("POST", `/api/fonts/${id}/revisions/restore`, { id: revId });
  api.proof = (id, payload) => request("POST", `/api/fonts/${id}/proof`, payload);
  api.createSpecimen = (payload) => request("POST", "/api/specimens", payload);
  api.upload = async (file, kind) => {
    const res = await fetch(`/api/uploads?name=${encodeURIComponent(file.name)}&kind=${kind}`,
      {
        method: "POST",
        headers: { "Content-Type": file.type && file.type !== "text/plain" ? file.type : "application/octet-stream", "X-Inkfont-Client": "1" },
        body: file,
      });
    const text = await res.text();
    let data;
    try { data = JSON.parse(text); } catch (_e) { data = { error: text }; }
    if (!res.ok) throw new Error(data.error || "Не удалось загрузить файл");
    return data;
  };
  api.combineScans = (ids, name) => request("POST", "/api/scans", { ids, name });
  api.createFont = (payload) => request("POST", "/api/create", payload);
  api.repair = (payload) => request("POST", "/api/repair", payload);
  api.fromTtf = (payload) => request("POST", "/api/from-ttf", payload);
  api.job = (id, from) => request("GET", `/api/jobs/${id}?from=${from || 0}`);
  api.cancelJob = (id) => request("POST", `/api/jobs/${id}/cancel`);
  api.reveal = () => request("POST", "/api/reveal");
  api.shutdown = () => request("POST", "/api/shutdown");
  api.importFont = async (file) => {
    const res = await fetch(`/api/fonts/import?name=${encodeURIComponent(file.name)}`,
      {
        method: "POST",
        headers: { "Content-Type": "image/svg+xml", "X-Inkfont-Client": "1" },
        body: file,
      });
    const text = await res.text();
    let data;
    try { data = JSON.parse(text); } catch (_e) { data = { error: text }; }
    if (!res.ok) throw new Error(data.error || "Не удалось прочитать шрифт");
    return data;
  };
  Ink.api = api;

  /* ------------------------------------------------------------------ toasts */
  Ink.toast = (message, type, ms) => {
    const root = Ink.qs("#toasts");
    if (!root) return () => {};
    const kind = type || "info";
    const icons = { ok: "check", err: "alert", info: "info" };
    const text = Ink.tr ? Ink.tr(message) : message;
    const node = Ink.el(`<div class="toast ${kind}">${Ink.icon(icons[kind] || "info")}<div class="grow">${Ink.esc(text)}</div></div>`);
    root.appendChild(node);
    let closed = false;
    const kill = () => {
      if (closed) return;
      closed = true;
      node.style.opacity = "0";
      node.style.transform = "translateY(6px)";
      setTimeout(() => node.remove(), 180);
    };
    node.addEventListener("click", kill);
    setTimeout(kill, ms || (kind === "err" ? 7000 : 3800));
    return kill;
  };

  /* ------------------------------------------------------------------ modal */
  const modal = { root: null, onClose: null };
  Ink.closeModal = (notify) => {
    const root = Ink.qs("#modalRoot");
    if (!root) return;
    root.classList.remove("open");
    root.innerHTML = "";
    const fn = modal.onClose;
    modal.onClose = null;
    if (notify !== false && fn) fn();
  };
  Ink.openModal = (html, opts) => {
    const root = Ink.qs("#modalRoot");
    if (!root) return null;
    if (modal.onClose) {
      const prev = modal.onClose;
      modal.onClose = null;
      try { prev(); } catch (_e) { /* ignore */ }
    }
    const wide = opts && opts.wide ? " wide" : "";
    root.innerHTML = `<div class="modal-backdrop"></div><div class="modal${wide}" role="dialog" aria-modal="true">${html}</div>`;
    root.classList.add("open");
    if (Ink.translateDom) Ink.translateDom(root);
    const close = root.querySelector(".modal-close");
    if (close) close.addEventListener("click", () => Ink.closeModal(true));
    root.querySelector(".modal-backdrop").addEventListener("click", () => Ink.closeModal(true));
    modal.onClose = (opts && opts.onClose) || null;
    const focus = root.querySelector("[autofocus]");
    if (focus) setTimeout(() => focus.focus(), 30);
    return root.querySelector(".modal");
  };
  Ink.confirm = (title, text, opts) => new Promise((resolve) => {
    const o = opts || {};
    Ink.openModal(`
      <button class="icon-btn modal-close" type="button" aria-label="Закрыть">${Ink.icon("x")}</button>
      <h2>${Ink.esc(title)}</h2>
      <p>${Ink.esc(text)}</p>
      <div class="modal-actions">
        <button class="btn ghost" data-act="no" type="button">${Ink.esc(o.cancelLabel || "Отмена")}</button>
        <button class="btn ${o.danger ? "danger" : "primary"}" data-act="yes" type="button">${Ink.esc(o.label || "Продолжить")}</button>
      </div>`, { onClose: () => resolve(false) });
    const root = Ink.qs("#modalRoot");
    root.querySelector('[data-act="no"]').onclick = () => { Ink.closeModal(false); resolve(false); };
    root.querySelector('[data-act="yes"]').onclick = () => { Ink.closeModal(false); resolve(true); };
  });
  Ink.prompt = (title, value, opts) => new Promise((resolve) => {
    const o = opts || {};
    Ink.openModal(`
      <button class="icon-btn modal-close" type="button" aria-label="Закрыть">${Ink.icon("x")}</button>
      <h2>${Ink.esc(title)}</h2>
      ${o.text ? `<p>${Ink.esc(o.text)}</p>` : ""}
      <div class="modal-field"><label class="field-label">${Ink.esc(o.label || "Название")}</label>
        <input class="input" id="modalInput" value="${Ink.attr(value || "")}" autofocus></div>
      <div class="modal-actions">
        <button class="btn ghost" data-act="no" type="button">Отмена</button>
        <button class="btn primary" data-act="yes" type="button">${Ink.esc(o.action || "Сохранить")}</button>
      </div>`, { onClose: () => resolve(null) });
    const root = Ink.qs("#modalRoot");
    const input = root.querySelector("#modalInput");
    const submit = () => {
      const v = input.value.trim();
      if (!v) { input.focus(); return; }
      Ink.closeModal(false);
      resolve(v);
    };
    root.querySelector('[data-act="no"]').onclick = () => { Ink.closeModal(false); resolve(null); };
    root.querySelector('[data-act="yes"]').onclick = submit;
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") submit(); });
  });

  /* ------------------------------------------------------------------ jobs */
  Ink.pollJob = async (jobId, opts) => {
    const o = opts || {};
    let offset = 0;
    let job = null;
    for (;;) {
      job = (await api.job(jobId, offset)).job;
      if (job.log && job.log.length) {
        offset = job.log_from + job.log.length;
        if (o.onLog) o.onLog(job.log.join("\n"), job);
      }
      if (o.onUpdate) o.onUpdate(job);
      if (job.status === "done" || job.status === "error" || job.status === "cancelled") return job;
      await new Promise((r) => setTimeout(r, o.interval || 650));
    }
  };
  Ink.jobBox = (host, job) => {
    host.innerHTML = `
      <div class="progress"><i style="width:${job.progress || 2}%"></i></div>
      <div class="job-status"><span class="spinner"></span><span class="job-message">${Ink.esc(job.message || "работаю")}</span>
      <span class="grow" style="flex:1"></span>
      <button class="btn tiny ghost" data-cancel type="button">Остановить</button></div>
      <div class="job-console" data-log></div>`;
    return host;
  };

  /* ------------------------------------------------------------------ svg paths */
  Ink.glyphD = (subpaths) => (subpaths || []).map((sp) => {
    const pts = (sp.points || []).filter((p) => p && p.length >= 2);
    if (!pts.length) return "";
    if (pts.length === 1) return `M ${pts[0][0]} ${pts[0][1]} L ${pts[0][0]} ${pts[0][1]}`;
    let d = `M ${pts[0][0]} ${pts[0][1]}`;
    for (let i = 1; i < pts.length; i++) d += ` L ${pts[i][0]} ${pts[i][1]}`;
    if (sp.closed) d += " Z";
    return d;
  }).filter(Boolean).join(" ");

  Ink.miniGlyph = (glyph, opts) => {
    const o = opts || {};
    const b = glyph.bbox;
    if (!b || !glyph.d) {
      return `<svg viewBox="0 0 100 100"><text x="50" y="58" text-anchor="middle" font-size="38" fill="#55657a" font-family="monospace">·</text></svg>`;
    }
    const pad = Math.max(14, (b[2] - b[0]) * 0.06);
    const x = b[0] - pad, y = b[1] - pad, w = Math.max(1, b[2] - b[0] + pad * 2), h = Math.max(1, b[3] - b[1] + pad * 2);
    return `<svg viewBox="${x} ${-b[3] - pad} ${w} ${h}" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
      <g transform="matrix(1 0 0 -1 0 0)"><path d="${Ink.attr(glyph.d)}" fill="none" stroke="currentColor" stroke-width="${o.stroke || Math.max(8, (b[2] - b[0]) * 0.035)}" stroke-linecap="round" stroke-linejoin="round"/></g></svg>`;
  };

  Ink.variantSvg = (d, adv, cap) => {
    const top = (cap || 662) + 120;
    const height = top + 320;
    return `<svg viewBox="-70 ${-top} ${Math.max(180, (adv || 400) + 140)} ${height}" preserveAspectRatio="xMidYMid meet">
      <g transform="matrix(1 0 0 -1 0 0)"><path d="${Ink.attr(d)}" fill="none" stroke="currentColor" stroke-width="17" stroke-linecap="round" stroke-linejoin="round"/></g></svg>`;
  };

  Ink.download = (url, filename) => {
    const a = document.createElement("a");
    a.href = url;
    if (filename) a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  /* ------------------------------------------------------------- save as */
  async function nativeSave(payload, filename) {
    const api = window.pywebview && window.pywebview.api;
    if (!api || typeof api.choose_save_path !== "function") return null;
    const path = await api.choose_save_path(filename);
    if (!path) return false;
    const res = await fetch("/api/export-file", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({ path }, payload)),
    });
    const text = await res.text();
    let data;
    try { data = JSON.parse(text); } catch (_e) { data = { error: text }; }
    if (!res.ok) throw new Error(data.error || "Не удалось сохранить файл");
    Ink.toast("Сохранено: " + data.path, "ok");
    return true;
  }

  async function pickHandle(filename) {
    if (typeof window.showSaveFilePicker !== "function") return null;
    try {
      return await window.showSaveFilePicker({ suggestedName: filename });
    } catch (err) {
      if (err && err.name === "AbortError") return false;
      return null;
    }
  }

  async function writeHandle(handle, blob) {
    const writable = await handle.createWritable();
    await writable.write(blob);
    await writable.close();
    Ink.toast("Сохранено", "ok");
  }

  function hasNativeDialog() {
    const bridge = window.pywebview && window.pywebview.api;
    return !!(bridge && typeof bridge.choose_save_path === "function");
  }

  Ink.saveUrl = async (url, filename) => {
    if (hasNativeDialog()) {
      try {
        const native = await nativeSave({ url }, filename);
        return !!native;
      } catch (err) {
        Ink.toast("Не удалось сохранить: " + err.message, "err");
        return false;
      }
    }
    const handle = await pickHandle(filename);
    if (handle === false) return false;
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error("Не удалось получить файл");
      const blob = await response.blob();
      if (handle) {
        await writeHandle(handle, blob);
        return true;
      }
      const objectUrl = URL.createObjectURL(blob);
      Ink.download(objectUrl, filename);
      setTimeout(() => URL.revokeObjectURL(objectUrl), 5000);
      return true;
    } catch (err) {
      Ink.toast("Не удалось сохранить: " + err.message, "err");
      return false;
    }
  };

  Ink.saveText = async (text, filename, mime) => {
    if (hasNativeDialog()) {
      try {
        const native = await nativeSave({ content: text }, filename);
        return !!native;
      } catch (err) {
        Ink.toast("Не удалось сохранить: " + err.message, "err");
        return false;
      }
    }
    const handle = await pickHandle(filename);
    if (handle === false) return false;
    try {
      const blob = new Blob([text], { type: mime || "text/plain;charset=utf-8" });
      if (handle) {
        await writeHandle(handle, blob);
        return true;
      }
      const objectUrl = URL.createObjectURL(blob);
      Ink.download(objectUrl, filename);
      setTimeout(() => URL.revokeObjectURL(objectUrl), 5000);
      return true;
    } catch (err) {
      Ink.toast("Не удалось сохранить: " + err.message, "err");
      return false;
    }
  };

  Ink.debounce = (fn, ms) => {
    let t = null;
    return function () {
      const args = arguments;
      clearTimeout(t);
      t = setTimeout(() => fn.apply(null, args), ms);
    };
  };

  Ink.busy = (button, on, label) => {
    if (!button) return;
    if (on) {
      button.dataset.original = button.innerHTML;
      button.disabled = true;
      button.innerHTML = `<span class="spinner"></span>${Ink.esc(label || "подождите")}`;
    } else {
      button.disabled = false;
      if (button.dataset.original) button.innerHTML = button.dataset.original;
    }
  };
})();
