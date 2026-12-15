// End-to-end UI smoke test: drives the running web UI in headless Chrome over the DevTools protocol.
//
// Usage:  node scripts/ui_smoke.mjs            (with the server already running on http://127.0.0.1:8765)
// Env:    MEDEXTRACT_URL  base URL (default http://127.0.0.1:8765)
//         CHROME_PATH     path to Chrome/Edge (default: standard Chrome path on Windows)
//
// It exercises: cases list, review page, accept/flag decision, row edit, add + delete record,
// evidence page viewer modal, reset overlay, run-button flow, evaluation and settings pages.
// Fails (exit 1) on any uncaught page exception or console error.

import { spawn } from "node:child_process";

const CHROME = process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const BASE = process.env.MEDEXTRACT_URL || "http://127.0.0.1:8765";
const PORT = 9333;
const profile = `${process.env.TEMP || process.env.TMP || "/tmp"}/medextract_cdp_profile_${Date.now()}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const checks = [];
function ok(name) { checks.push(name); console.log("  ok  " + name); }

const chrome = spawn(CHROME, [
  "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, "--window-size=1440,1000", "about:blank",
], { stdio: "ignore" });

async function getTarget() {
  for (let i = 0; i < 60; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const page = list.find((t) => t.type === "page");
      if (page && page.webSocketDebuggerUrl) return page.webSocketDebuggerUrl;
    } catch (e) { /* not up yet */ }
    await sleep(150);
  }
  throw new Error("Chrome DevTools endpoint did not come up");
}

let ws;
const pending = new Map();
let nextId = 1;
const pageErrors = [];

function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}
async function evalJs(expression) {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error("page evaluation failed: " + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
  return r.result.value;
}
async function waitFor(expression, label, timeout = 10000) {
  const t0 = Date.now();
  for (;;) {
    if (await evalJs(`!!(${expression})`)) return;
    if (Date.now() - t0 > timeout) throw new Error("timed out waiting for: " + label);
    await sleep(120);
  }
}
async function go(hash) { await evalJs(`location.hash = ${JSON.stringify(hash)}`); await sleep(150); }

async function main() {
  const wsUrl = await getTarget();
  ws = new WebSocket(wsUrl);
  await new Promise((res, rej) => { ws.addEventListener("open", res); ws.addEventListener("error", rej); });
  ws.addEventListener("message", (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message)); else resolve(msg.result);
    } else if (msg.method === "Runtime.exceptionThrown") {
      const d = msg.params.exceptionDetails;
      pageErrors.push("exception: " + (d.exception?.description || d.text));
    } else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
      pageErrors.push("console.error: " + msg.params.args.map((a) => a.value || a.description || "").join(" "));
    }
  });
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Page.navigate", { url: BASE + "/#/cases" });

  // ---- Cases page -------------------------------------------------------
  await waitFor(`document.querySelector('#cases-wrap table')`, "cases table");
  const caseRows = await evalJs(`document.querySelectorAll('#cases-wrap tbody tr').length`);
  if (caseRows !== 3) throw new Error(`expected 3 synthetic case rows, got ${caseRows}`);
  ok("cases list renders 3 synthetic cases");
  const credPill = await evalJs(`document.querySelector('#cred-pill').textContent.trim()`);
  ok(`credential pill: ${credPill}`);

  // ---- Review page (case_03) --------------------------------------------
  await go("#/case/case_03_messy_typed");
  await waitFor(`document.querySelectorAll('.med-table tbody tr').length >= 8`, "case 3 review table");
  ok("review page renders medications table (8 records)");

  // accept decision on row 0 -> autosaves reviewer overlay
  await evalJs(`document.querySelector('[data-action="decide"][data-index="0"][data-decision="accepted"]').click()`);
  await waitFor(`document.querySelector('[data-action="decide"][data-index="0"][data-decision="accepted"]').classList.contains('on')`, "accept toggle on");
  await waitFor(`document.querySelector('#save-ind') && document.querySelector('#save-ind').textContent.includes('Review saved')`, "save indicator");
  await waitFor(`document.querySelector('.case-tags').textContent.includes('Reviewer overlay active')`, "overlay badge");
  ok("accept decision toggles and autosaves the reviewer overlay");

  // edit row 0: set dose to 1000 mg and save
  await evalJs(`document.querySelector('[data-action="edit"][data-index="0"]').click()`);
  await waitFor(`document.querySelector('tr.editing')`, "edit row");
  await evalJs(`(() => {
    const tr = document.querySelector('tr.editing');
    tr.querySelector('[data-f="dose"]').value = '1000 mg';
    tr.querySelector('[data-f="citation_status"]') // absent, fine
    tr.querySelector('[data-action="save-edit"]').click();
    return true;
  })()`);
  await waitFor(`!document.querySelector('tr.editing') && document.querySelectorAll('.med-table tbody tr')[0].textContent.includes('1000 mg')`, "edited dose visible");
  await waitFor(`document.querySelector('#save-ind') && document.querySelector('#save-ind').textContent.includes('Review saved')`, "edit saved");
  ok("inline row edit saves and re-renders");

  // add a medication row, save, verify, delete it
  await evalJs(`document.querySelector('[data-action="add-med"]').click()`);
  await waitFor(`document.querySelector('tr.editing')`, "new row editor");
  await evalJs(`(() => {
    const tr = document.querySelector('tr.editing');
    tr.querySelector('[data-f="medication"]').value = 'Reviewer Added Drug';
    tr.querySelector('[data-f="dose"]').value = '5 mg';
    tr.querySelector('[data-f="page"]').value = '4';
    tr.querySelector('[data-f="status"]').value = 'active';
    tr.querySelector('[data-action="save-edit"]').click();
    return true;
  })()`);
  await waitFor(`document.querySelectorAll('.med-table tbody tr').length === 9 && document.querySelector('.med-table tbody').textContent.includes('Reviewer Added Drug')`, "added row saved");
  ok("add medication row works");
  await evalJs(`document.querySelector('[data-action="delete-row"][data-index="8"]').click()`);
  await waitFor(`document.querySelectorAll('.med-table tbody tr').length === 8 && !document.querySelector('.med-table tbody').textContent.includes('Reviewer Added Drug')`, "added row deleted");
  ok("delete record works");

  // evidence page viewer modal
  await evalJs(`document.querySelector('[data-action="page"][data-index="0"]').click()`);
  await waitFor(`document.querySelector('#modal-body img') && document.querySelector('#modal-body img').complete && document.querySelector('#modal-body img').naturalWidth > 0`, "modal image", 12000);
  const modalNote = await evalJs(`document.querySelector('#modal-note').textContent`);
  ok(`page viewer modal shows page image (note: "${modalNote}")`);
  await evalJs(`document.querySelector('#modal-close').click()`);
  await waitFor(`!document.querySelector('#modal-backdrop')`, "modal closed");
  ok("page viewer modal closes");

  // reset reviewer overlay
  await evalJs(`window.confirm = () => true; document.querySelector('[data-action="reset-review"]').click();`);
  await waitFor(`!document.querySelector('[data-action="reset-review"]') && !document.querySelector('.med-table tbody').textContent.includes('1000 mg')`, "overlay reset");
  ok("reset to model output works");

  // ---- Run button on cases page -----------------------------------------
  await go("#/cases");
  await waitFor(`document.querySelector('#cases-wrap table')`, "cases table again");
  await evalJs(`document.querySelector('[data-action="run"][data-id="case_03_messy_typed"]').click()`);
  await waitFor(`document.querySelector('#toasts').textContent.includes('case_03_messy_typed:')`, "run toast", 15000);
  ok("run button re-runs extraction and shows a toast");

  // ---- Evaluation page ---------------------------------------------------
  await go("#/evaluation");
  await waitFor(`document.querySelector('.kpis')`, "evaluation kpis", 12000);
  const evalText = await evalJs(`document.querySelector('#app').textContent`);
  if (!evalText.includes("End-to-end exact") || !evalText.includes("Field accuracy")) throw new Error("evaluation page content missing");
  const detailsCount = await evalJs(`document.querySelectorAll('details.err-case').length`);
  if (detailsCount < 1) throw new Error("error explorer has no case entries");
  ok(`evaluation page renders KPIs and error explorer (${detailsCount} cases)`);

  // ---- Settings page -----------------------------------------------------
  await go("#/settings");
  await waitFor(`document.querySelector('h1') && document.querySelector('h1').textContent.trim() === 'Settings'`, "settings page");
  const priceRows = await evalJs(`document.querySelectorAll('table.tbl tbody tr').length`);
  if (priceRows !== 6) throw new Error(`expected 6 pricing rows, got ${priceRows}`);
  ok("settings page renders pricing table (6 models)");

  if (pageErrors.length) throw new Error("page errors: " + pageErrors.join(" | "));
  console.log(`\nUI smoke test passed: ${checks.length} checks, no page errors.`);
}

main().catch((err) => { console.error("\nUI smoke test FAILED: " + err.message); if (pageErrors.length) console.error("page errors:", pageErrors); process.exitCode = 1; })
  .finally(() => { try { ws && ws.close(); } catch (e) { /* ignore */ } try { chrome.kill(); } catch (e) { /* ignore */ } setTimeout(() => process.exit(process.exitCode || 0), 300); });
