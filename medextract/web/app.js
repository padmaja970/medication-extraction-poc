/* MedExtract UI — vanilla JS single-page app (no build step, no external deps). */
"use strict";

/* ======================================================================
   Helpers
   ====================================================================== */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function clone(obj) { return JSON.parse(JSON.stringify(obj)); }
function fmtUsd(v) { const n = Number(v || 0); return "$" + n.toFixed(4); }
function fmtPct(rate) { return rate === null || rate === undefined ? "n/a" : (rate * 100).toFixed(1) + "%"; }
function fmtDateTime(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
function fmtInt(n) { return Number(n || 0).toLocaleString(); }

const ICONS = {
  sparkles: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z"/>',
  cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="10" y="10" width="4" height="4"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/>',
  play: '<polygon points="6 4 20 12 6 20 6 4"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-2.6-6.4"/><polyline points="21 3 21 9 15 9"/>',
  rotate: '<path d="M3 12a9 9 0 1 0 2.6-6.4"/><polyline points="3 3 3 9 9 9"/>',
  upload: '<path d="M12 16V4"/><polyline points="7 9 12 4 17 9"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>',
  download: '<path d="M12 4v12"/><polyline points="7 11 12 16 17 11"/><path d="M4 17v2a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-2"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  flag: '<path d="M5 21V4"/><path d="M5 4h12l-2.5 4L17 12H5"/>',
  pencil: '<path d="M4 20h4L19 9l-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/>',
  trash: '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v6M14 11v6"/>',
  file: '<path d="M14 3H7a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V7l-4-4z"/><polyline points="14 3 14 7 18 7"/><path d="M9 13h6M9 17h6"/>',
  x: '<line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/>',
  left: '<line x1="19" y1="12" x2="5" y2="12"/><polyline points="11 18 5 12 11 6"/>',
  chev: '<polyline points="9 6 15 12 9 18"/>',
  plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
  alert: '<path d="M12 3l10 18H2L12 3z"/><line x1="12" y1="10" x2="12" y2="14"/><circle cx="12" cy="17.2" r=".6" fill="currentColor"/>',
  info: '<circle cx="12" cy="12" r="9"/><line x1="12" y1="11" x2="12" y2="16"/><circle cx="12" cy="7.6" r=".6" fill="currentColor"/>',
  external: '<path d="M14 4h6v6"/><path d="M10 14L20 4"/><path d="M18 13v5a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  search: '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.5" y2="16.5"/>',
};
function icon(name, size = 16) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;
}

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  let resp;
  try { resp = await fetch(path, init); }
  catch (e) { throw new Error("Cannot reach the local server. Is it still running?"); }
  let data = null;
  const text = await resp.text();
  if (text) { try { data = JSON.parse(text); } catch (e) { data = null; } }
  if (!resp.ok) {
    const msg = (data && (data.error || data.message)) || `Request failed (${resp.status})`;
    throw new Error(msg);
  }
  return data;
}

function toast(message, type = "info", ms = 4200) {
  const root = $("#toasts");
  const el = document.createElement("div");
  el.className = "toast " + (type === "ok" ? "ok" : type === "err" ? "err" : "");
  el.innerHTML = `${icon(type === "err" ? "alert" : type === "ok" ? "check" : "info", 16)}<div>${esc(message)}</div>`;
  root.appendChild(el);
  setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 260); }, ms);
}

/* ======================================================================
   State
   ====================================================================== */
const CFG_KEY = "medextract.config.v1";
const state = {
  meta: null,
  cfg: { provider: "heuristic", model: "claude-opus-5-5", effort: "high" },
  cases: [],
  route: { name: "cases" },
  detail: null,
  review: null,
  editing: null,
  running: {},
  runningAll: false,
  uploadLog: [],
};

function loadCfg(meta) {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(CFG_KEY) || "{}"); } catch (e) { saved = {}; }
  const provider = saved.provider === "anthropic" || saved.provider === "heuristic"
    ? saved.provider : (meta.has_anthropic_credentials ? "anthropic" : "heuristic");
  const model = (meta.models || []).some((m) => m.id === saved.model) ? saved.model : meta.default_model;
  const effort = (meta.efforts || []).includes(saved.effort) ? saved.effort : meta.default_effort;
  return { provider, model, effort };
}
function saveCfg() {
  try { localStorage.setItem(CFG_KEY, JSON.stringify(state.cfg)); } catch (e) { /* storage unavailable */ }
}

function parseRoute() {
  const raw = location.hash.replace(/^#\/?/, "");
  const parts = raw.split("/").filter(Boolean);
  if (parts[0] === "case" && parts[1]) return { name: "case", id: decodeURIComponent(parts.slice(1).join("/")) };
  if (parts[0] === "evaluation") return { name: "evaluation" };
  if (parts[0] === "settings") return { name: "settings" };
  return { name: "cases" };
}

function setActiveNav(name) {
  $$("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.nav === name));
}

function renderCredPill() {
  const ok = state.meta.has_anthropic_credentials;
  $("#cred-pill").innerHTML = `<a class="cred-pill ${ok ? "" : "warn"}" href="#/settings" title="Model provider status">
    <span class="dot"></span><span class="txt">${ok ? "Claude API key detected" : "No API key · offline baseline"}</span></a>`;
}

/* ======================================================================
   Router
   ====================================================================== */
async function onRoute() {
  state.route = parseRoute();
  setActiveNav(state.route.name === "case" ? "cases" : state.route.name);
  window.scrollTo(0, 0);
  closeModal();
  try {
    if (state.route.name === "case") await renderCasePage(state.route.id);
    else if (state.route.name === "evaluation") await renderEvaluation();
    else if (state.route.name === "settings") await renderSettings();
    else await renderCases();
  } catch (err) {
    $("#app").innerHTML = `<div class="card"><div class="empty"><h3>Something went wrong</h3><p>${esc(err.message || err)}</p><a class="btn btn-primary" href="#/cases">Back to cases</a></div></div>`;
  }
}

/* ======================================================================
   Shared fragments
   ====================================================================== */
function statusBadge(status) {
  const s = status || "unknown";
  const cls = s === "active" ? "b-ok" : s === "discontinued" ? "b-warn" : s === "requested" ? "b-info" : "b-gray";
  return `<span class="badge ${cls}">${esc(s)}</span>`;
}
function citationBadge(status) {
  const map = {
    verified: ["b-ok", "verified on page text"],
    quote_not_found: ["b-danger", "quote not found — review"],
    unverifiable_scanned: ["b-info", "scanned · verify visually"],
    page_out_of_range: ["b-danger", "page out of range — review"],
    manual: ["b-gray", "reviewer entry"],
  };
  const [cls, label] = map[status] || ["b-gray", status || "unknown"];
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}
function providerChip(provider, model) {
  if (provider === "anthropic") return `<span class="badge b-brand">Claude</span> <span class="mono">${esc(model)}</span>`;
  if (provider === "heuristic") return `<span class="badge b-gray">Offline baseline</span>`;
  return `<span class="badge b-gray">${esc(provider || "unknown")}</span>`;
}
function qualityClass(rate) { return rate >= 0.9 ? "good" : rate >= 0.5 ? "okay" : "bad"; }
function errorCard(title, message) {
  return `<div class="card"><div class="empty"><h3>${esc(title)}</h3><p>${esc(message)}</p><a class="btn btn-primary" href="#/cases">Back to cases</a></div></div>`;
}

/* ======================================================================
   VIEW: Cases
   ====================================================================== */
async function renderCases() {
  const app = $("#app");
  app.innerHTML = `<div class="loading-page"><span class="spinner"></span> Loading cases…</div>`;
  let data;
  try { data = await api("/api/cases"); } catch (err) { app.innerHTML = errorCard("Could not load cases", err.message); return; }
  state.cases = data.cases;
  drawCasesPage();
}

function drawCasesPage() {
  const app = $("#app");
  const m = state.meta, cfg = state.cfg;
  const totalPages = state.cases.reduce((a, c) => a + (c.pages_total || 0), 0);
  const done = state.cases.filter((c) => c.result).length;
  const totalCost = state.cases.reduce((a, c) => a + (c.result ? c.result.cost_usd : 0), 0);
  const noCred = cfg.provider === "anthropic" && !m.has_anthropic_credentials;

  const modelOpts = m.models.map((x) => `<option value="${esc(x.id)}" ${cfg.model === x.id ? "selected" : ""}>${esc(x.label)}</option>`).join("");
  const effortOpts = m.efforts.map((e) => `<option value="${e}" ${cfg.effort === e ? "selected" : ""}>${e}${e === "high" ? " (default)" : ""}</option>`).join("");
  const off = cfg.provider === "heuristic" ? "disabled" : "";

  app.innerHTML = `
    <div class="page-head">
      <div>
        <h1>Cases</h1>
        <div class="sub">Prior-authorization packets to extract medications from. Upload your own PDFs or use the bundled synthetic cases, then review every field with its page citation.</div>
      </div>
      <div class="actions">
        <span class="small muted">${state.cases.length} cases · ${totalPages} pages · ${done} extracted · ${fmtUsd(totalCost)} spent</span>
      </div>
    </div>

    <div class="card">
      <div class="runbar">
        <div class="field">
          <label>Extraction provider</label>
          <div class="seg" id="seg-provider" role="group" aria-label="Provider">
            <button type="button" data-provider="anthropic" class="${cfg.provider === "anthropic" ? "active" : ""}">${icon("sparkles", 14)} Claude API</button>
            <button type="button" data-provider="heuristic" class="${cfg.provider === "heuristic" ? "active" : ""}">${icon("cpu", 14)} Offline baseline ($0)</button>
          </div>
        </div>
        <div class="field">
          <label for="sel-model">Model</label>
          <select id="sel-model" ${off}>${modelOpts}</select>
        </div>
        <div class="field">
          <label for="sel-effort">Reasoning effort</label>
          <select id="sel-effort" ${off}>${effortOpts}</select>
        </div>
        <div class="spacer"></div>
        <div class="field">
          <label>&nbsp;</label>
          <button class="btn btn-primary" id="btn-run-all" ${state.runningAll || !state.cases.length ? "disabled" : ""}>
            ${state.runningAll ? '<span class="spinner"></span> Running…' : icon("play", 14) + " Run all cases"}
          </button>
        </div>
      </div>
      ${noCred ? `<div class="card-body" style="padding-top:0"><div class="alert alert-warn mb-0">${icon("alert", 16)}<div>
          <strong>No Anthropic API key detected in this environment.</strong> Add <code>ANTHROPIC_API_KEY</code> to a <code>.env</code> file in the workspace folder and restart the server (see Settings), or authenticate once with <code>ant auth login</code>.
          ${m.anthropic_base_url_set ? " Note: <code>ANTHROPIC_BASE_URL</code> is set in this environment — Claude requests will go to that endpoint instead of api.anthropic.com." : ""}
          You can still run the offline baseline, or try Claude anyway.</div></div></div>` : ""}
    </div>

    <div class="card">
      <div class="card-head"><h2>Add case PDFs</h2><span class="hint">Typed, scanned or mixed packets · stored in uploads/</span></div>
      <div class="card-body">
        <div class="dropzone" id="dropzone" tabindex="0" role="button" aria-label="Upload PDF case files">
          <div class="dz-icon">${icon("upload", 20)}</div>
          <div>
            <div class="dz-title">Drop case PDF files here, or click to browse</div>
            <div class="dz-sub">Up to ${esc(m.max_upload_mb)} MB per file. Each PDF becomes one case, named after its file.</div>
          </div>
        </div>
        <input type="file" id="file-input" accept="application/pdf,.pdf" multiple hidden>
        <div class="upload-log" id="upload-log"></div>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>Case list <span class="hint">${state.cases.length} case${state.cases.length === 1 ? "" : "s"}</span></h2>
        <button class="btn btn-sm btn-ghost" id="btn-gen" title="Rebuild the synthetic case PDFs and gold labels (*.gold.json) in cases/">${icon("refresh", 14)} Regenerate synthetic cases</button>
      </div>
      <div class="card-body flush"><div class="table-wrap" id="cases-wrap"></div></div>
    </div>
    <div class="app-footer">MedExtract POC · prompt ${esc(m.prompt_version)} · pricing ${esc(m.pricing_version)} · synthetic data only unless you upload your own</div>
  `;

  drawUploadLog();
  drawCasesList();

  /* ---- config bar handlers ---- */
  $$("#seg-provider button").forEach((b) => b.addEventListener("click", () => {
    state.cfg.provider = b.dataset.provider;
    saveCfg();
    drawCasesPage();
  }));
  const selModel = $("#sel-model"), selEffort = $("#sel-effort");
  if (selModel) selModel.addEventListener("change", () => { state.cfg.model = selModel.value; saveCfg(); });
  if (selEffort) selEffort.addEventListener("change", () => { state.cfg.effort = selEffort.value; saveCfg(); });
  $("#btn-run-all").addEventListener("click", runAllCases);

  /* ---- upload handlers ---- */
  const dz = $("#dropzone"), fi = $("#file-input");
  dz.addEventListener("click", () => fi.click());
  dz.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fi.click(); } });
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("drag"); }));
  dz.addEventListener("drop", (e) => { if (e.dataTransfer && e.dataTransfer.files) handleFiles(e.dataTransfer.files); });
  fi.addEventListener("change", () => { handleFiles(fi.files); fi.value = ""; });

  /* ---- list / regenerate handlers ---- */
  $("#btn-gen").addEventListener("click", async () => {
    if (!confirm("Regenerate the 3 bundled synthetic PDFs and gold labels? Existing extraction results for them stay until you re-run.")) return;
    const btn = $("#btn-gen");
    btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Regenerating…';
    try {
      const res = await api("/api/synthetic/generate", { method: "POST" });
      state.cases = res.cases;
      toast("Synthetic cases regenerated.", "ok");
      drawCasesPage();
    } catch (err) { toast(err.message, "err", 6500); btn.disabled = false; btn.innerHTML = icon("refresh", 14) + " Regenerate synthetic cases"; }
  });

  $("#cases-wrap").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action, id = btn.dataset.id;
    if (action === "open") location.hash = "#/case/" + encodeURIComponent(id);
    else if (action === "run") runCase(id);
    else if (action === "delete") deleteCase(id);
  });
}

function drawUploadLog() {
  const log = $("#upload-log");
  if (!log) return;
  log.innerHTML = state.uploadLog.map((it) =>
    `<div class="item ${it.status === "ok" ? "ok" : it.status === "err" ? "err" : ""}">
      ${it.status === "pending" ? '<span class="spinner" style="width:13px;height:13px;border-width:2px"></span>' : icon(it.status === "ok" ? "check" : "alert", 14)}
      <span>${esc(it.name)}</span><span class="muted">${esc(it.message || "")}</span>
    </div>`).join("");
}

function drawCasesList() {
  const wrap = $("#cases-wrap");
  if (!state.cases.length) {
    wrap.innerHTML = `<div class="empty"><h3>No cases yet</h3><p>Upload a case PDF above, or regenerate the bundled synthetic cases.</p></div>`;
    return;
  }
  const rows = state.cases.map((c) => {
    const r = c.result, ev = c.evaluation, rv = c.review;
    const scannedTag = c.scanned_pages.length ? `<span class="badge b-info">${c.scanned_pages.length} scanned</span>` : "";
    const tags = [
      c.source === "synthetic" ? '<span class="badge b-brand">Synthetic</span>' : '<span class="badge b-info">Uploaded</span>',
      c.has_gold ? '<span class="badge b-ok">Gold-labelled</span>' : '<span class="badge b-gray">No gold labels</span>',
    ].join("");
    let extCell;
    if (r) {
      extCell = `<div class="cell-stack">
        <span>${providerChip(r.provider, r.model)}</span>
        <span>${r.medications_count} medication${r.medications_count === 1 ? "" : "s"} · cost ${fmtUsd(r.cost_usd)}</span>
        ${rv ? `<span class="muted">Review: ${rv.decided}/${rv.medications_count} decided${rv.flagged ? ` · ${rv.flagged} flagged` : ""}</span>` : ""}
      </div>`;
    } else {
      extCell = `<div class="cell-stack"><span class="muted">Not run yet</span></div>`;
    }
    let qCell;
    if (ev) {
      qCell = `<div class="quality"><span class="pct ${qualityClass(ev.end_to_end_exact_rate)}">${fmtPct(ev.end_to_end_exact_rate)}</span>
        <span class="sub">end-to-end exact · P ${ev.precision.toFixed(2)} · R ${ev.recall.toFixed(2)}</span></div>`;
    } else if (c.has_gold) {
      qCell = `<div class="quality"><span class="muted">—</span><span class="sub">${r ? "no gold" : "run to score"}</span></div>`;
    } else {
      qCell = `<div class="quality"><span class="muted">—</span><span class="sub">no gold labels</span></div>`;
    }
    const running = !!state.running[c.case_id];
    const runBtn = `<button class="btn btn-sm ${r ? "btn-ghost" : "btn-accent"}" data-action="run" data-id="${esc(c.case_id)}" ${running ? "disabled" : ""}>
        ${running ? '<span class="spinner"></span> Running…' : icon("play", 13) + (r ? " Re-run" : " Run")}
      </button>`;
    const reviewBtn = r ? `<button class="btn btn-sm btn-primary" data-action="open" data-id="${esc(c.case_id)}">Review ${icon("chev", 13)}</button>` : "";
    const delTitle = c.source === "uploaded" ? "Delete uploaded case and its results" : "Clear extraction result and review";
    const delBtn = (r || rv || c.source === "uploaded")
      ? `<button class="icon-btn danger" data-action="delete" data-id="${esc(c.case_id)}" title="${delTitle}">${icon("trash", 15)}</button>` : "";
    const nameHtml = r
      ? `<a class="name" href="#/case/${encodeURIComponent(c.case_id)}">${esc(c.case_id)}</a>`
      : `<span class="name">${esc(c.case_id)}</span>`;
    return `<tr>
      <td><div class="case-cell"><div>${nameHtml}</div><div class="tags">${tags}</div></div></td>
      <td><div class="cell-stack"><span>${c.pages_total} page${c.pages_total === 1 ? "" : "s"}</span>${scannedTag}</div></td>
      <td>${extCell}</td>
      <td>${qCell}</td>
      <td><div class="row-actions">${reviewBtn}${runBtn}${delBtn}</div></td>
    </tr>`;
  }).join("");

  wrap.innerHTML = `<table class="tbl">
    <thead><tr><th>Case</th><th>Pages</th><th>Extraction</th><th>Quality vs gold</th><th style="text-align:right">Actions</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function refreshCases() {
  return api("/api/cases").then((data) => {
    state.cases = data.cases;
    if (state.route.name === "cases") drawCasesPage();
    return data.cases;
  }).catch((err) => { toast(err.message, "err"); });
}

async function runCase(id, opts = {}) {
  if (state.running[id]) return null;
  state.running[id] = true;
  if (state.route.name === "cases") drawCasesList();
  try {
    const res = await api(`/api/cases/${encodeURIComponent(id)}/run`, {
      method: "POST",
      body: { provider: state.cfg.provider, model: state.cfg.model, effort: state.cfg.effort },
    });
    const r = res.extraction;
    if (!opts.silent) {
      const label = r.provider === "anthropic" ? `Claude (${r.model})` : "offline baseline";
      toast(`${id}: ${res.summary.result.medications_count} medications extracted with ${label} · ${fmtUsd(r.cost.total_usd)}${res.elapsed_seconds ? ` · ${res.elapsed_seconds}s` : ""}`, "ok", 5200);
    }
    return res;
  } catch (err) {
    toast(`${id}: ${err.message}`, "err", 8000);
    if (!opts.silent) throw err;
    return null;
  } finally {
    delete state.running[id];
    if (state.route.name === "cases") { try { await refreshCases(); } catch (e) { /* ignore */ } }
  }
}

async function runAllCases() {
  if (state.runningAll) return;
  const cfg = state.cfg;
  if (cfg.provider === "anthropic" && !state.meta.has_anthropic_credentials) {
    if (!confirm("No Anthropic API key was detected in this environment. Try Claude calls anyway?")) return;
  }
  state.runningAll = true;
  drawCasesPage();
  const ids = state.cases.map((c) => c.case_id);
  let ok = 0, failed = 0, spent = 0;
  for (const id of ids) {
    const res = await runCase(id, { silent: true });
    if (res) { ok += 1; spent += res.extraction.cost.total_usd; } else failed += 1;
    state.runningAll = true;
    if (state.route.name === "cases") drawCasesPage();
  }
  state.runningAll = false;
  toast(`Run finished: ${ok} succeeded${failed ? `, ${failed} failed` : ""} · AI cost ${fmtUsd(spent)}`, failed ? "err" : "ok", 6500);
  if (state.route.name === "cases") await refreshCases();
}

async function deleteCase(id) {
  const c = state.cases.find((x) => x.case_id === id);
  const uploaded = c && c.source === "uploaded";
  const msg = uploaded ? `Delete uploaded case "${id}" and its results? This removes the PDF from uploads/.`
    : `Clear the extraction result and review for "${id}"? The synthetic case itself stays.`;
  if (!confirm(msg)) return;
  try {
    await api(`/api/cases/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast(uploaded ? `Deleted ${id}.` : `Cleared results for ${id}.`, "ok");
    await refreshCases();
  } catch (err) { toast(err.message, "err", 6500); }
}

/* ---- uploads ---- */
function fileToBase64(file) {
  return file.arrayBuffer().then((buf) => {
    const bytes = new Uint8Array(buf);
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  });
}

async function handleFiles(fileList) {
  const files = Array.from(fileList || []);
  for (const file of files) {
    const entry = { name: file.name, status: "pending", message: "uploading…" };
    state.uploadLog.push(entry);
    drawUploadLog();
    try {
      if (!/\.pdf$/i.test(file.name)) throw new Error("not a .pdf file");
      if (file.size > state.meta.max_upload_mb * 1024 * 1024) throw new Error(`larger than ${state.meta.max_upload_mb} MB`);
      const b64 = await fileToBase64(file);
      const res = await api("/api/cases/upload", { method: "POST", body: { filename: file.name, data_base64: b64 } });
      entry.status = "ok"; entry.message = `added as ${res.case.case_id} (${res.case.pages_total} pages)`;
      toast(`Uploaded ${file.name} as case ${res.case.case_id}.`, "ok");
    } catch (err) {
      entry.status = "err"; entry.message = err.message;
      toast(`${file.name}: ${err.message}`, "err", 7000);
    }
    drawUploadLog();
  }
  await refreshCases();
}

/* ======================================================================
   VIEW: Case review
   ====================================================================== */
function normalizeReview(rev) {
  return {
    updated_at: rev.updated_at || null,
    notes: rev.notes || "",
    medications: clone(rev.medications || []),
    decisions: (rev.decisions || []).slice(),
  };
}

async function renderCasePage(id) {
  const app = $("#app");
  app.innerHTML = `<div class="loading-page"><span class="spinner"></span> Loading case…</div>`;
  let detail;
  try { detail = await api(`/api/cases/${encodeURIComponent(id)}`); }
  catch (err) { app.innerHTML = errorCard("Case not available", err.message); return; }
  state.detail = detail;
  state.review = detail.review ? normalizeReview(detail.review) : null;
  state.editing = null;
  drawCasePage();
}

function currentMeds() {
  const ex = state.detail.extraction;
  const rev = state.review;
  const meds = rev ? rev.medications : ex.medications;
  const decisions = rev ? (rev.decisions || []) : meds.map(() => null);
  while (decisions.length < meds.length) decisions.push(null);
  return { meds, decisions };
}

function ensureReview() {
  if (!state.review) {
    const ex = state.detail.extraction;
    state.review = {
      updated_at: null,
      notes: "",
      medications: clone(ex.medications),
      decisions: ex.medications.map(() => null),
    };
  }
  return state.review;
}

function setSaveIndicator(kind, text) {
  const el = $("#save-ind");
  if (!el) return;
  el.className = "save-indicator " + (kind || "");
  el.innerHTML = (kind === "saving" ? '<span class="spinner" style="width:12px;height:12px;border-width:2px"></span>' : kind === "saved" ? icon("check", 13) : kind === "error" ? icon("alert", 13) : "") + esc(text || "");
}

async function saveReview(opts = {}) {
  const rev = state.review;
  if (!rev) return;
  const id = state.detail.summary.case_id;
  const y = window.scrollY;
  setSaveIndicator("saving", "Saving…");
  try {
    const detail = await api(`/api/cases/${encodeURIComponent(id)}/review`, {
      method: "POST",
      body: { medications: rev.medications, decisions: rev.decisions, notes: rev.notes || "" },
    });
    state.detail = detail;
    state.review = normalizeReview(detail.review);
    if (opts.redraw) { drawCasePage(); window.scrollTo(0, y); }
    setSaveIndicator("saved", "Review saved");
  } catch (err) {
    setSaveIndicator("error", "Save failed");
    toast("Could not save review: " + err.message, "err", 7000);
  }
}

function drawCasePage() {
  const app = $("#app");
  const detail = state.detail;
  const s = detail.summary;
  const ex = detail.extraction;
  const scanned = s.scanned_pages || [];
  const hasReview = !!state.review;
  const cfg = state.cfg;

  const back = `<a class="crumb" href="#/cases">${icon("left", 14)} All cases</a>`;
  const tags = [
    s.source === "synthetic" ? '<span class="badge b-brand">Synthetic case</span>' : '<span class="badge b-info">Uploaded PDF</span>',
    s.has_gold ? '<span class="badge b-ok">Gold-labelled</span>' : '<span class="badge b-gray">No gold labels</span>',
    `<span class="badge b-gray">${s.pages_total} page${s.pages_total === 1 ? "" : "s"}${scanned.length ? ` · scanned: ${scanned.join(", ")}` : " · all text layer"}</span>`,
  ].join("");

  if (!ex) {
    app.innerHTML = `${back}
      <div class="case-header"><div><h1>${esc(s.case_id)}</h1><div class="case-tags">${tags}</div></div></div>
      <div class="card"><div class="empty">
        <h3>No extraction yet</h3>
        <p>Run extraction for this case with the current provider configuration: <strong>${cfg.provider === "anthropic" ? "Claude API · " + esc(cfg.model) + " · effort " + esc(cfg.effort) : "Offline rules baseline ($0)"}</strong>.</p>
        <button class="btn btn-primary" id="btn-run-here">${state.running[s.case_id] ? '<span class="spinner"></span> Running…' : icon("play", 14) + " Run extraction"}</button>
        <div class="small muted mt-8">Change provider or model on the <a href="#/cases">Cases</a> page.</div>
      </div></div>`;
    const b = $("#btn-run-here");
    if (b) b.addEventListener("click", async () => {
      b.disabled = true; b.innerHTML = '<span class="spinner"></span> Running…';
      try {
        const res = await runCase(s.case_id, { silent: true });
        if (res) {
          state.detail = res; state.review = res.review ? normalizeReview(res.review) : null; state.editing = null;
          toast(`${s.case_id}: ${res.summary.result.medications_count} medications extracted · ${fmtUsd(res.extraction.cost.total_usd)}`, "ok", 5000);
          drawCasePage();
        } else {
          b.disabled = false; b.innerHTML = icon("play", 14) + " Run extraction";
        }
      } catch (err) { toast(err.message, "err"); b.disabled = false; b.innerHTML = icon("play", 14) + " Run extraction"; }
    });
    return;
  }

  const { meds, decisions } = currentMeds();
  const total = meds.length;
  const verified = meds.filter((m) => m.citation_status === "verified").length;
  const scannedVerify = meds.filter((m) => m.citation_status === "unverifiable_scanned").length;
  const needsReview = meds.filter((m) => m.citation_status === "quote_not_found" || m.citation_status === "page_out_of_range").length;
  const decided = decisions.filter((d) => d === "accepted" || d === "flagged").length;
  const flagged = decisions.filter((d) => d === "flagged").length;

  const u = ex.usage || {};
  const dlJson = `/api/cases/${encodeURIComponent(s.case_id)}/download/extraction.json${hasReview ? "?final=1" : ""}`;
  const dlCsv = `/api/cases/${encodeURIComponent(s.case_id)}/download/medications.csv${hasReview ? "?final=1" : ""}`;

  const rowHtml = meds.map((m, i) => {
    if (state.editing === i) return editRowHtml(m, i);
    const dec = decisions[i];
    const asWritten = m.name_as_written && String(m.name_as_written).trim().toLowerCase() !== String(m.medication || "").trim().toLowerCase()
      ? `<div class="med-sub">as written: ${esc(m.name_as_written)}</div>` : "";
    const normNote = (m.normalisation_notes && m.normalisation_notes.length)
      ? `<div class="med-sub" title="${esc(m.normalisation_notes.join("; "))}">normalised in code</div>` : "";
    const dateCell = m.start_date
      ? `${esc(m.start_date)}${m.start_date_precision && m.start_date_precision !== "day" ? `<span class="date-precision">${esc(m.start_date_precision)} precision</span>` : ""}`
      : '<span class="null">—</span>';
    const quoteHtml = m.evidence_quote ? `<span class="quote">&ldquo;${esc(m.evidence_quote)}&rdquo;</span>` : '<span class="null">No evidence quote</span>';
    const rowCls = dec === "accepted" ? "row-reviewed" : dec === "flagged" ? "row-flagged" : "";
    return `<tr class="${rowCls}">
      <td class="num">${i + 1}</td>
      <td><div class="med-name">${esc(m.medication)}</div>${asWritten}${normNote}</td>
      <td>${m.dose ? esc(m.dose) : '<span class="null">—</span>'}</td>
      <td>${m.frequency ? esc(m.frequency) : '<span class="null">—</span>'}</td>
      <td>${dateCell}</td>
      <td>${m.prescriber ? esc(m.prescriber) : '<span class="null">—</span>'}</td>
      <td class="num">${esc(m.page)}</td>
      <td>${statusBadge(m.status)}</td>
      <td>${citationBadge(m.citation_status)}${quoteHtml}
        <div class="quote-actions"><button class="link-btn" data-action="page" data-index="${i}">${icon("file", 13)} View on page</button></div>
      </td>
      <td>
        <div class="decide-group">
          <button class="decide-btn accept ${dec === "accepted" ? "on" : ""}" data-action="decide" data-index="${i}" data-decision="accepted" title="Accept this record">${icon("check", 13)} Accept</button>
          <button class="decide-btn flag ${dec === "flagged" ? "on" : ""}" data-action="decide" data-index="${i}" data-decision="flagged" title="Flag for follow-up">${icon("flag", 13)} Flag</button>
        </div>
        <div class="quote-actions" style="margin-top:6px">
          <button class="icon-btn" data-action="edit" data-index="${i}" title="Edit this record">${icon("pencil", 15)}</button>
          <button class="icon-btn danger" data-action="delete-row" data-index="${i}" title="Remove this record">${icon("trash", 15)}</button>
        </div>
      </td>
    </tr>`;
  }).join("");

  app.innerHTML = `${back}
    <div class="case-header">
      <div>
        <h1>${esc(s.case_id)}</h1>
        <div class="case-tags">${tags}${hasReview ? ' <span class="badge b-info">Reviewer overlay active</span>' : ""}</div>
      </div>
      <div class="actions">
        <button class="btn btn-sm" id="btn-rerun">${icon("play", 13)} Run again (${state.cfg.provider === "anthropic" ? esc(state.cfg.model) : "baseline"})</button>
        <a class="btn btn-sm" href="/api/cases/${encodeURIComponent(s.case_id)}/pdf" target="_blank" rel="noopener">${icon("external", 13)} Open PDF</a>
        <a class="btn btn-sm btn-soft" href="${dlJson}" download title="${hasReview ? "Includes reviewer corrections" : "Model output"}">${icon("download", 13)} JSON</a>
        <a class="btn btn-sm btn-soft" href="${dlCsv}" download title="${hasReview ? "Includes reviewer corrections" : "Model output"}">${icon("download", 13)} CSV</a>
        ${hasReview ? `<a class="btn btn-sm btn-ghost" href="/api/cases/${encodeURIComponent(s.case_id)}/download/extraction.json" download title="Original model output, without review edits">Model JSON</a>` : ""}
        <a class="btn btn-sm btn-ghost" href="/api/cases/${encodeURIComponent(s.case_id)}/report.html" target="_blank" rel="noopener" title="Printable static report">Report</a>
      </div>
    </div>

    <div class="run-meta">
      <div class="mi"><span class="k">Provider</span><span class="v">${providerChip(ex.provider, ex.model)}</span></div>
      <div class="mi"><span class="k">Prompt</span><span class="v">${esc(ex.prompt_version)}</span></div>
      <div class="mi"><span class="k">Generated</span><span class="v">${esc(fmtDateTime(ex.generated_at))}</span></div>
      <div class="mi"><span class="k">Tokens in / out</span><span class="v">${fmtInt(u.input_tokens)} / ${fmtInt(u.output_tokens)}</span></div>
      <div class="mi"><span class="k">Cache write / read</span><span class="v">${fmtInt(u.cache_creation_input_tokens)} / ${fmtInt(u.cache_read_input_tokens)}</span></div>
      <div class="mi"><span class="k">AI cost (USD)</span><span class="v">${fmtUsd(ex.cost ? ex.cost.total_usd : 0)}</span></div>
    </div>

    ${ex.warnings && ex.warnings.length ? `<div class="alert alert-warn">${icon("alert", 16)}<div><strong>${ex.warnings.length} warning${ex.warnings.length === 1 ? "" : "s"}</strong><ul>${ex.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div></div>` : ""}

    <div class="kpis">
      <div class="kpi"><div class="k">Medications</div><div class="v">${total}</div><div class="s">${hasReview ? "in reviewer overlay" : "from model output"}</div></div>
      <div class="kpi ok"><div class="k">Verified citations</div><div class="v">${verified}</div><div class="s">quote found on page text</div></div>
      <div class="kpi"><div class="k">Scanned · visual check</div><div class="v">${scannedVerify}</div><div class="s">read from page image</div></div>
      <div class="kpi ${needsReview ? "warn" : ""}"><div class="k">Needs review</div><div class="v">${needsReview}</div><div class="s">citation not verified</div></div>
      <div class="kpi"><div class="k">Decided</div><div class="v">${decided} <span class="muted" style="font-size:15px;font-weight:500">/ ${total}</span></div><div class="s">${flagged} flagged</div></div>
      <div class="kpi"><div class="k">AI cost (USD)</div><div class="v">${fmtUsd(ex.cost ? ex.cost.total_usd : 0)}</div><div class="s">measured from API usage</div></div>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>Medications <span class="hint">${total} record${total === 1 ? "" : "s"}${hasReview ? ` · reviewer overlay · updated ${esc(fmtDateTime(state.review.updated_at))}` : ""}</span></h2>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          ${hasReview ? '<span class="save-indicator saved" id="save-ind"></span>' : '<span class="save-indicator" id="save-ind"></span>'}
          ${hasReview ? `<button class="btn btn-sm btn-ghost" data-action="reset-review">${icon("rotate", 13)} Reset to model output</button>` : ""}
          <button class="btn btn-sm" data-action="add-med">${icon("plus", 13)} Add medication</button>
        </div>
      </div>
      <div class="card-body flush">
        <div class="table-wrap" id="med-wrap">
          <table class="tbl med-table" style="min-width:1120px">
            <thead><tr>
              <th class="num">#</th><th>Medication</th><th>Dose</th><th>Frequency</th><th>Start date</th><th>Prescriber</th>
              <th class="num">Page</th><th>Status</th><th>Evidence &amp; citation</th><th>Review</th>
            </tr></thead>
            <tbody>${rowHtml || '<tr><td colspan="10"><div class="empty"><p>No medication records. Use <strong>Add medication</strong> to add one manually.</p></div></td></tr>'}</tbody>
          </table>
        </div>
      </div>
      ${hasReview ? `<div class="review-notes"><label for="review-notes">Reviewer notes</label>
        <textarea id="review-notes" placeholder="Optional notes for the adjuster / reviewer…">${esc(state.review.notes || "")}</textarea></div>` : ""}
    </div>
    <div class="app-footer">Edits are saved to outputs/${esc(s.case_id)}/review.json · downloads include the reviewer overlay once it exists</div>
  `;

  /* ---- bindings ---- */
  $("#btn-rerun").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    if (hasReview && !confirm("Re-running replaces the model output and clears the current reviewer overlay. Continue?")) return;
    btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Running…';
    const res = await runCase(s.case_id, { silent: true });
    if (res) {
      state.detail = res; state.review = res.review ? normalizeReview(res.review) : null; state.editing = null;
      toast(`${s.case_id}: ${res.summary.result.medications_count} medications extracted · ${fmtUsd(res.extraction.cost.total_usd)}${res.elapsed_seconds ? ` · ${res.elapsed_seconds}s` : ""}`, "ok", 5200);
      drawCasePage();
    } else {
      btn.disabled = false; btn.innerHTML = icon("play", 13) + " Run again";
    }
  });

  const wrap = $("#med-wrap");
  wrap.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    const idx = btn.dataset.index !== undefined ? Number(btn.dataset.index) : null;
    if (action === "decide") toggleDecision(idx, btn.dataset.decision);
    else if (action === "edit") { state.editing = idx; drawCasePage(); }
    else if (action === "cancel-edit") cancelEdit();
    else if (action === "save-edit") saveEditRow(idx);
    else if (action === "delete-row") deleteRow(idx);
    else if (action === "page") {
      const m = currentMeds().meds[idx];
      openPageViewer(s.case_id, Number(m.page) || 1, m.evidence_quote || "");
    }
  });

  $$("[data-action='reset-review']").forEach((b) => b.addEventListener("click", resetReview));
  $$("[data-action='add-med']").forEach((b) => b.addEventListener("click", addMedication));

  const notes = $("#review-notes");
  if (notes) {
    let timer = null;
    notes.addEventListener("input", () => {
      ensureReview();
      state.review.notes = notes.value;
      clearTimeout(timer);
      timer = setTimeout(() => saveReview(), 800);
    });
  }
}

function editRowHtml(m, i) {
  const statusOpts = ["active", "discontinued", "requested", "unknown"]
    .map((st) => `<option value="${st}" ${m.status === st ? "selected" : ""}>${st}</option>`).join("");
  return `<tr class="editing">
    <td class="num">${i + 1}</td>
    <td colspan="8">
      <div class="edit-grid">
        <div class="field"><label>Medication</label><input type="text" data-f="medication" value="${esc(m.medication || "")}" placeholder="Generic name"></div>
        <div class="field"><label>Dose</label><input type="text" data-f="dose" value="${esc(m.dose || "")}" placeholder="e.g. 500 mg"></div>
        <div class="field"><label>Frequency</label><input type="text" data-f="frequency" value="${esc(m.frequency || "")}" placeholder="e.g. twice daily"></div>
        <div class="field"><label>Start date</label><input type="text" data-f="start_date" value="${esc(m.start_date || "")}" placeholder="YYYY-MM-DD or YYYY-MM"></div>
        <div class="field"><label>Prescriber</label><input type="text" data-f="prescriber" value="${esc(m.prescriber || "")}" placeholder="Full name"></div>
        <div class="field"><label>Page (1-based)</label><input type="number" min="1" data-f="page" value="${esc(m.page ?? 1)}"></div>
        <div class="field"><label>Status</label><select data-f="status">${statusOpts}</select></div>
        <div class="field full"><label>Evidence quote</label><textarea data-f="evidence_quote" placeholder="Verbatim quote from the cited page">${esc(m.evidence_quote || "")}</textarea></div>
      </div>
    </td>
    <td>
      <div class="edit-actions">
        <button class="btn btn-sm btn-primary" data-action="save-edit" data-index="${i}">${icon("check", 13)} Save row</button>
        <button class="btn btn-sm btn-ghost" data-action="cancel-edit">Cancel</button>
      </div>
      <div class="small muted mt-8">Saving marks the record as a reviewer entry.</div>
    </td>
  </tr>`;
}

function toggleDecision(idx, decision) {
  ensureReview();
  const rev = state.review;
  rev.decisions[idx] = rev.decisions[idx] === decision ? null : decision;
  saveReview({ redraw: true });
}

function saveEditRow(idx) {
  const tr = $("tr.editing", $("#med-wrap"));
  if (!tr) return;
  const get = (f) => { const el = $(`[data-f="${f}"]`, tr); return el ? el.value : ""; };
  const medication = get("medication").trim();
  if (!medication) { toast("Medication name is required.", "err"); return; }
  const pageRaw = get("page").trim();
  const pageNum = Number(pageRaw);
  if (!pageRaw || !Number.isInteger(pageNum) || pageNum < 1) { toast("Page must be a positive whole number.", "err"); return; }
  const rev = ensureReview();
  const old = rev.medications[idx] || {};
  const startDate = get("start_date").trim() || null;
  let precision = old.start_date_precision ?? null;
  if (startDate !== (old.start_date ?? null)) {
    precision = /^\d{4}-\d{2}-\d{2}$/.test(startDate) ? "day" : /^\d{4}-\d{2}$/.test(startDate) ? "month" : /^\d{4}$/.test(startDate) ? "year" : null;
  }
  const updated = Object.assign({}, old, {
    medication,
    name_as_written: (!old.name_as_written || old.name_as_written === old.medication) ? medication : old.name_as_written,
    dose: get("dose").trim() || null,
    frequency: get("frequency").trim() || null,
    start_date: startDate,
    start_date_precision: precision,
    prescriber: get("prescriber").trim() || null,
    page: pageNum,
    status: get("status") || "unknown",
    evidence_quote: get("evidence_quote").trim(),
    normalisation_notes: [],
    citation_status: "manual",
  });
  rev.medications[idx] = updated;
  state.editing = null;
  saveReview({ redraw: true });
}

function cancelEdit() {
  const idx = state.editing;
  state.editing = null;
  if (idx !== null && state.review) {
    const m = state.review.medications[idx];
    // Drop a blank row created by "Add medication" that was never saved.
    if (m && !m.medication && !m.evidence_quote) {
      state.review.medications.splice(idx, 1);
      state.review.decisions.splice(idx, 1);
    }
  }
  drawCasePage();
}

function deleteRow(idx) {
  const rev = ensureReview();
  const m = rev.medications[idx];
  if (!m) return;
  rev.medications.splice(idx, 1);
  rev.decisions.splice(idx, 1);
  if (state.editing === idx) state.editing = null;
  else if (state.editing !== null && state.editing > idx) state.editing -= 1;
  saveReview({ redraw: true });
}

function addMedication() {
  const rev = ensureReview();
  rollbackBlankEdits(rev);
  rev.medications.push({
    medication: "", name_as_written: "", dose: null, frequency: null, start_date: null, start_date_precision: null,
    prescriber: null, page: 1, evidence_quote: "", status: "unknown", normalisation_notes: [], citation_status: "manual",
  });
  rev.decisions.push(null);
  state.editing = rev.medications.length - 1;
  drawCasePage();
  const first = $("tr.editing input[data-f='medication']");
  if (first) first.focus();
}

function rollbackBlankEdits(rev) {
  // If an unsaved blank row was left in edit mode, remove it before adding another.
  if (state.editing !== null && rev.medications[state.editing] && !rev.medications[state.editing].medication && !rev.medications[state.editing].evidence_quote) {
    rev.medications.splice(state.editing, 1);
    rev.decisions.splice(state.editing, 1);
    state.editing = null;
  }
}

async function resetReview() {
  if (!confirm("Discard the reviewer overlay and return to the model output?")) return;
  const id = state.detail.summary.case_id;
  try {
    const detail = await api(`/api/cases/${encodeURIComponent(id)}/review`, { method: "DELETE" });
    state.detail = detail; state.review = null; state.editing = null;
    drawCasePage();
    toast("Reviewer overlay discarded.", "ok");
  } catch (err) { toast(err.message, "err"); }
}

/* ---- page image viewer modal ---- */
let modalCleanup = null;

function closeModal() {
  const root = $("#modal-root");
  if (root) root.innerHTML = "";
  document.body.style.overflow = "";
  if (modalCleanup) { const fn = modalCleanup; modalCleanup = null; fn(); }
}

function openPageViewer(caseId, page, quote) {
  closeModal();
  const root = $("#modal-root");
  root.innerHTML = `<div class="modal-backdrop" id="modal-backdrop">
    <div class="modal" role="dialog" aria-modal="true" aria-label="Source page ${page}">
      <div class="modal-head">
        <h3>${esc(caseId)} · page ${page}</h3>
        <button class="modal-close" id="modal-close" aria-label="Close">${icon("x", 18)}</button>
      </div>
      <div class="modal-body" id="modal-body"><div class="loading-page"><span class="spinner"></span> Rendering page…</div></div>
      <div class="modal-foot">
        <div>
          <div class="q">${quote ? "&ldquo;" + esc(quote) + "&rdquo;" : '<span class="muted">No evidence quote recorded for this row.</span>'}</div>
          <div class="small muted" id="modal-note"></div>
        </div>
        <a class="btn btn-sm" href="/api/cases/${encodeURIComponent(caseId)}/pdf#page=${page}" target="_blank" rel="noopener">${icon("external", 13)} Open full PDF</a>
      </div>
    </div>
  </div>`;
  document.body.style.overflow = "hidden";

  const onKey = (e) => { if (e.key === "Escape") closeModal(); };
  document.addEventListener("keydown", onKey);
  const backdrop = $("#modal-backdrop");
  backdrop.addEventListener("click", (e) => { if (e.target === backdrop) closeModal(); });
  $("#modal-close").addEventListener("click", closeModal);

  let objectUrl = null;
  modalCleanup = () => { if (objectUrl) URL.revokeObjectURL(objectUrl); document.removeEventListener("keydown", onKey); };

  const url = `/api/cases/${encodeURIComponent(caseId)}/page/${page}.png${quote ? "?quote=" + encodeURIComponent(quote) : ""}`;
  fetch(url).then(async (resp) => {
    if (!resp.ok) throw new Error(`Page render failed (${resp.status})`);
    const highlighted = resp.headers.get("X-Quote-Highlighted") === "1";
    const blob = await resp.blob();
    objectUrl = URL.createObjectURL(blob);
    const body = $("#modal-body"), note = $("#modal-note");
    if (!body) return;
    body.innerHTML = `<img src="${objectUrl}" alt="Page ${page} of ${esc(caseId)}">`;
    if (note) note.textContent = highlighted ? "Evidence quote highlighted on the page."
      : (quote ? "Scanned page or quote not auto-locatable — verify visually on the page image." : "");
  }).catch((err) => {
    const body = $("#modal-body");
    if (body) body.innerHTML = `<div class="empty"><p>${esc(err.message)}</p></div>`;
  });
}

/* ======================================================================
   VIEW: Evaluation
   ====================================================================== */
async function renderEvaluation() {
  const app = $("#app");
  app.innerHTML = `<div class="loading-page"><span class="spinner"></span> Loading evaluation…</div>`;
  let rep;
  try { rep = await api("/api/evaluation"); } catch (err) { app.innerHTML = errorCard("Could not load evaluation", err.message); return; }
  drawEvaluationPage(rep);
}

function drawEvaluationPage(rep) {
  const app = $("#app");
  const head = `<div class="page-head">
    <div><h1>Evaluation</h1>
      <div class="sub">Extraction output scored against the gold labels (<code>*.gold.json</code> stored beside each case PDF in <code>cases/</code>). Synthetic cases only — uploads have no gold labels.</div>
    </div>
    <div class="actions">
      <button class="btn btn-sm" id="btn-refresh-eval">${icon("refresh", 13)} Refresh</button>
    </div>
  </div>`;

  if (!rep.available) {
    const nr = (rep.not_run || []).length;
    app.innerHTML = `${head}
      <div class="card"><div class="empty">
        <h3>No evaluated results yet</h3>
        <p>Run extraction on the bundled synthetic cases (${esc((rep.gold_cases || []).join(", ") || "none found")}) and their accuracy against gold labels appears here automatically.</p>
        ${nr ? `<p class="small">Not run yet: ${esc(rep.not_run.join(", "))}</p>` : ""}
        <a class="btn btn-primary" href="#/cases">${icon("play", 14)} Go to cases</a>
      </div></div>`;
    bindEvalRefresh();
    return;
  }

  const o = rep.overall;
  const fields = Object.entries(o.field_accuracy || {});
  const fieldOrder = ["dose", "frequency", "start_date", "prescriber", "page", "status"];
  fields.sort((a, b) => fieldOrder.indexOf(a[0]) - fieldOrder.indexOf(b[0]));

  const caseRows = Object.entries(rep.cases).map(([cid, c]) => {
    if (c.not_run) {
      return `<tr><td><a href="#/case/${encodeURIComponent(cid)}">${esc(cid)}</a></td><td colspan="10" class="muted">Not run yet</td></tr>`;
    }
    return `<tr>
      <td><a href="#/case/${encodeURIComponent(cid)}"><strong>${esc(cid)}</strong></a>
        <div class="small muted">${esc(c.provider === "anthropic" ? "Claude · " + c.model : "Offline baseline")}</div></td>
      <td class="num">${c.gold_count}</td><td class="num">${c.pred_count}</td>
      <td class="num">${c.tp}</td><td class="num">${c.fp}</td><td class="num">${c.fn}</td>
      <td class="num">${c.precision.toFixed(2)}</td><td class="num">${c.recall.toFixed(2)}</td>
      <td class="num">${fmtPct(c.record_exact_rate)}</td>
      <td class="num"><strong>${fmtPct(c.end_to_end_exact_rate)}</strong></td>
      <td class="num">${fmtUsd(c.cost_usd)}</td>
    </tr>`;
  }).join("");

  const fieldRows = fields.map(([name, v]) => {
    const rate = v.rate === null || v.rate === undefined ? 0 : v.rate;
    const cls = rate >= 0.95 ? "" : rate >= 0.7 ? "warn" : "bad";
    return `<div class="bar-row">
      <span class="lbl">${esc(name)}</span>
      <span class="bar ${cls}"><span style="width:${Math.round(rate * 100)}%"></span></span>
      <span class="val">${v.correct}/${v.total} · ${fmtPct(v.rate)}</span>
    </div>`;
  }).join("");

  const g = o.grounding || {};
  const errCases = Object.entries(rep.cases).filter(([, c]) => !c.not_run).map(([cid, c]) => {
    const nErr = c.field_errors.length;
    const parts = [];
    if (c.missing.length) parts.push(`<div class="err-list"><strong>Missing (false negatives):</strong> ${c.missing.map(esc).join(", ")}</div>`);
    if (c.spurious.length) parts.push(`<div class="err-list"><strong>Spurious (false positives):</strong> ${c.spurious.map(esc).join(", ")}</div>`);
    if (c.distractor_hits.length) parts.push(`<div class="err-list"><strong>Distractor hits:</strong> ${c.distractor_hits.map((d) => `${esc(d.name)} (${esc(d.reason)})`).join("; ")}</div>`);
    if (nErr) {
      parts.push(`<div class="table-wrap"><table class="tbl compact"><thead><tr><th>Medication</th><th>Field</th><th>Predicted</th><th>Expected</th></tr></thead><tbody>
        ${c.field_errors.map((e) => `<tr><td>${esc(e.medication)}</td><td><code>${esc(e.field)}</code></td>
          <td>${e.predicted === null || e.predicted === undefined ? '<span class="null">null</span>' : esc(String(e.predicted))}</td>
          <td>${e.expected === null || e.expected === undefined ? '<span class="null">null</span>' : esc(String(e.expected))}</td></tr>`).join("")}
      </tbody></table></div>`);
    } else if (!c.missing.length && !c.spurious.length) {
      parts.push('<div class="err-list muted">No record or field errors — every gold medication matched with all six fields exact.</div>');
    }
    return `<details class="err-case">
      <summary><span class="chev">${icon("chev", 14)}</span><strong>${esc(cid)}</strong>
        <span class="badge ${c.fp || c.fn ? "b-warn" : "b-ok"}">${c.tp}/${c.gold_count} matched</span>
        ${c.fp ? `<span class="badge b-warn">${c.fp} FP</span>` : ""}
        ${c.fn ? `<span class="badge b-danger">${c.fn} FN</span>` : ""}
        <span class="badge b-gray">${nErr} field error${nErr === 1 ? "" : "s"}</span>
        ${c.distractor_hits.length ? `<span class="badge b-danger">${c.distractor_hits.length} distractor hit${c.distractor_hits.length === 1 ? "" : "s"}</span>` : ""}
      </summary>
      <div class="err-body">${parts.join("")}
        <div class="small muted">Grounding: ${esc(Object.entries(c.grounding).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(" · ") || "none")} · cost ${fmtUsd(c.cost_usd)}</div>
      </div>
    </details>`;
  }).join("");

  app.innerHTML = `${head}
    ${rep.not_run && rep.not_run.length ? `<div class="alert alert-info">${icon("info", 16)}<div><strong>${rep.not_run.length} gold case${rep.not_run.length === 1 ? "" : "s"} not run yet:</strong> ${rep.not_run.map(esc).join(", ")}. Aggregate numbers below cover the ${Object.keys(rep.cases).length - rep.not_run.length} evaluated case(s).</div></div>` : ""}

    <div class="kpis">
      <div class="kpi"><div class="k">End-to-end exact</div><div class="v">${fmtPct(o.end_to_end_exact_rate)}</div><div class="s">${o.exact_records} of ${o.gold_count} gold records fully correct</div></div>
      <div class="kpi"><div class="k">Precision</div><div class="v">${o.precision.toFixed(2)}</div><div class="s">TP ${o.tp} · FP ${o.fp}</div></div>
      <div class="kpi"><div class="k">Recall</div><div class="v">${o.recall.toFixed(2)}</div><div class="s">TP ${o.tp} · FN ${o.fn}</div></div>
      <div class="kpi"><div class="k">Record exact</div><div class="v">${fmtPct(o.record_exact_rate)}</div><div class="s">matched records, all 6 fields right</div></div>
      <div class="kpi"><div class="k">Total AI cost</div><div class="v">${fmtUsd(o.total_cost_usd)}</div><div class="s">avg ${fmtUsd(o.avg_cost_per_case_usd)} / case</div></div>
      <div class="kpi ${o.distractor_hits ? "warn" : ""}"><div class="k">Distractor hits</div><div class="v">${o.distractor_hits}</div><div class="s">allergy / family / denied / supplement</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h2>Per-case results</h2><span class="hint">click a case to open its review</span></div>
        <div class="card-body flush"><div class="table-wrap">
          <table class="tbl compact">
            <thead><tr><th>Case</th><th class="num">Gold</th><th class="num">Pred</th><th class="num">TP</th><th class="num">FP</th><th class="num">FN</th>
              <th class="num">Prec.</th><th class="num">Rec.</th><th class="num">Record exact</th><th class="num">End-to-end</th><th class="num">Cost</th></tr></thead>
            <tbody>${caseRows}</tbody>
          </table>
        </div></div>
      </div>
      <div class="card">
        <div class="card-head"><h2>Field accuracy</h2><span class="hint">on matched records</span></div>
        <div class="card-body">${fieldRows || '<span class="muted">No matched records.</span>'}</div>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>Citation grounding</h2><span class="hint">evidence_quote verified against the cited page</span></div>
      <div class="card-body">
        <div class="chips">
          <span class="badge b-ok">verified ${g.verified || 0}</span>
          <span class="badge ${g.quote_not_found ? "b-danger" : "b-gray"}">quote not found ${g.quote_not_found || 0}</span>
          <span class="badge b-info">unverifiable scanned ${g.unverifiable_scanned || 0}</span>
          <span class="badge ${g.page_out_of_range ? "b-danger" : "b-gray"}">page out of range ${g.page_out_of_range || 0}</span>
          ${g.manual ? `<span class="badge b-gray">manual ${g.manual}</span>` : ""}
        </div>
        <div class="small muted mt-8">Verification rate on text-layer citations: ${fmtPct(o.citation_verification_rate_text_pages)}. Scanned pages have no text layer; their quotes are reviewed visually.</div>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>Error explorer</h2><span class="hint">what the extractor got wrong, case by case</span></div>
      <div class="card-body">${errCases || '<span class="muted">Nothing to show.</span>'}</div>
    </div>

    <div class="app-footer">Generated ${esc(fmtDateTime(rep.generated_at))} · scores use the model extraction (extraction.json), not the reviewer overlay</div>
  `;
  bindEvalRefresh();
}

function bindEvalRefresh() {
  const b = $("#btn-refresh-eval");
  if (b) b.addEventListener("click", () => renderEvaluation());
}

/* ======================================================================
   VIEW: Settings
   ====================================================================== */
async function renderSettings() {
  const app = $("#app");
  app.innerHTML = `<div class="loading-page"><span class="spinner"></span> Loading settings…</div>`;
  let meta, pricing;
  try {
    [meta, pricing] = await Promise.all([api("/api/meta"), api("/api/pricing")]);
    state.meta = meta;
  } catch (err) { app.innerHTML = errorCard("Could not load settings", err.message); return; }
  renderCredPill();

  const credBadge = meta.has_anthropic_credentials
    ? '<span class="badge b-ok">API key detected</span>'
    : '<span class="badge b-warn">No API key detected — offline baseline only unless an <code>ant auth login</code> profile exists</span>';
  const priceRows = pricing.models.map((p) => `<tr>
      <td><code>${esc(p.model)}</code>${p.offline ? ' <span class="badge b-gray">offline</span>' : ""}</td>
      <td class="num">${p.offline ? "$0" : "$" + p.input.toFixed(2)}</td>
      <td class="num">${p.offline ? "$0" : "$" + p.output.toFixed(2)}</td>
      <td class="num">${p.offline ? "$0" : "$" + p.cache_write_5m.toFixed(3)}</td>
      <td class="num">${p.offline ? "$0" : "$" + p.cache_read.toFixed(2)}</td>
    </tr>`).join("");

  app.innerHTML = `
    <div class="page-head"><div><h1>Settings</h1><div class="sub">Environment, model pricing and how the extraction pipeline works.</div></div></div>

    <div class="card">
      <div class="card-head"><h2>Environment</h2></div>
      <div class="card-body">
        <dl class="kv">
          <dt>Workspace folder</dt><dd><code>${esc(meta.workspace)}</code></dd>
          <dt>App version</dt><dd>${esc(meta.version)}</dd>
          <dt>Extraction prompt</dt><dd><code>${esc(meta.prompt_version)}</code></dd>
          <dt>Pricing table</dt><dd><code>${esc(meta.pricing_version)}</code></dd>
          <dt>Anthropic credentials</dt><dd>${credBadge}</dd>
        </dl>
        ${meta.anthropic_base_url_set ? `<div class="alert alert-warn mt-8 mb-0">${icon("alert", 16)}<div><strong><code>ANTHROPIC_BASE_URL</code> is set in this environment.</strong> Claude requests will be sent to that endpoint instead of <code>api.anthropic.com</code>. If you did not set it for this app, remove it and restart.</div></div>` : ""}
        ${!meta.has_anthropic_credentials ? `<div class="alert alert-info mt-8 mb-0">${icon("info", 16)}<div><strong>To enable the Claude provider:</strong> copy <code>.env.example</code> to <code>.env</code> in the workspace folder, set <code>ANTHROPIC_API_KEY=…</code>, and restart the server — or authenticate once with <code>ant auth login</code>. Without a key you can still run the offline rules baseline at $0.</div></div>` : ""}
      </div>
    </div>

    <div class="card">
      <div class="card-head"><h2>Model pricing</h2><span class="hint">USD per 1M tokens · list prices · version ${esc(pricing.version)}</span></div>
      <div class="card-body flush"><div class="table-wrap">
        <table class="tbl compact">
          <thead><tr><th>Model</th><th class="num">Input</th><th class="num">Output</th><th class="num">Cache write (5 min)</th><th class="num">Cache read</th></tr></thead>
          <tbody>${priceRows}</tbody>
        </table>
      </div></div>
      <div class="card-body"><span class="small muted">Cost per case = (input tokens × input rate + output tokens × output rate + cache write tokens × write rate + cache read tokens × read rate) ÷ 1,000,000, using the token counts reported by the API for each response.</span></div>
    </div>

    <div class="card">
      <div class="card-head"><h2>How the pipeline works</h2></div>
      <div class="card-body">
        <ol class="steps">
          <li><strong>Per-page load</strong> — each PDF page is classified independently: pages with an embedded text layer are passed as numbered text; image-only (scanned) pages are rendered to PNG at 150 dpi and sent to the model's vision.</li>
          <li><strong>One structured-output request per case</strong> — Claude Opus 5.5 reads all pages against a fixed extraction rubric; the API enforces the JSON schema (medication, dose, frequency, start date, prescriber, page, evidence quote, status).</li>
          <li><strong>Deterministic post-processing</strong> — every field is re-normalised in code (dose units, frequency abbreviations, ISO dates with day/month precision, prescriber names), and the evidence quote is verified against the cited page's text.</li>
          <li><strong>Measured cost</strong> — token usage from the API response is priced from the table above; nothing in the outputs is estimated.</li>
          <li><strong>Human review</strong> — open any case to accept, flag, edit or add records and view the cited page with the evidence highlighted; exports include the reviewer overlay.</li>
          <li><strong>Evaluation</strong> — the Evaluation tab scores model output against the gold labels of the synthetic cases (precision, recall, per-field accuracy, citation grounding, distractor hits).</li>
        </ol>
        <div class="small muted mt-8">Privacy: this server binds to 127.0.0.1 only. Uploaded PDFs stay in <code>uploads/</code>, results in <code>outputs/</code>; nothing is sent anywhere except the model API when you run the Claude provider on a case.</div>
      </div>
    </div>
  `;
}

/* ======================================================================
   Boot
   ====================================================================== */
async function init() {
  try { state.meta = await api("/api/meta"); }
  catch (err) {
    $("#app").innerHTML = `<div class="card"><div class="empty"><h3>Cannot reach the MedExtract server</h3><p>${esc(err.message)}</p></div></div>`;
    return;
  }
  state.cfg = loadCfg(state.meta);
  saveCfg();
  renderCredPill();
  window.addEventListener("hashchange", onRoute);
  await onRoute();
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
else init();
