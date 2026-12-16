// tai web interface: a thin client of the HTTP API (docs/api.md). No build step, no dependencies.
"use strict";

const PHASES = ["bootstrap", "intake", "screen", "debate", "verdict", "plan"];
const TEXT = /\.(md|csv|txt)$/i;
const LABEL = { valid: "Valid", valid_with_changes: "Valid with changes", not_valid: "Not valid" };
const EFFECT = {
  rules_out: "Rules it out", must_be_settled: "Must be settled first", should_be_improved: "Should be improved",
  supports: "Supports the idea", also_unknown: "Also unknown",
};
const OUT = { verdict: "verdict.json", plan: "plan.json", brief: "brief.md", log: "agent_log.jsonl" };

const $ = (sel, root = document) => root.querySelector(sel);
const main = $("#main");

// --- small helpers ----------------------------------------------------------------------------

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}

async function api(method, path, body) {
  const resp = await fetch(path, {
    method, headers: body ? { "content-type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined,
  });
  const data = await resp.json().catch(() => null);
  if (!resp.ok) {
    let detail = data?.detail ?? resp.statusText;
    if (Array.isArray(detail)) detail = detail.map((d) => `${(d.loc || []).join(".")}: ${d.msg}`).join("; ");
    const err = new Error(`${resp.status}: ${detail}`);
    err.status = resp.status;
    throw err;
  }
  return data;
}

const nFiles = (n) => `${n} file${n === 1 ? "" : "s"}`;
const fmtSize = (n) => (n < 1024 ? `${n} B` : `${(n / 1024).toFixed(1)} KB`);
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleString() : "");
const badge = (cls, text, big) => h("span", { class: `badge ${cls}${big ? " big" : ""}` }, text);
const verdictBadge = (v, big) => (v ? badge(v, LABEL[v] || v, big) : null);
const isNumber = (o) => o && typeof o === "object" && !Array.isArray(o) && "value" in o && "kind" in o && "unit" in o && "source" in o;

// --- number objects ---------------------------------------------------------------------------

function fmtValue(n) {
  if (n.value == null) return "missing";
  const v = typeof n.value === "number" ? n.value.toLocaleString(undefined, { maximumFractionDigits: 4 }) : String(n.value);
  return n.unit ? `${v} ${n.unit}` : v;
}

function numChip(n) {
  const chip = h("span", { class: `n ${n.kind}` }, h("span", { class: "nv" }, fmtValue(n)), n.label ? h("span", { class: "nl" }, n.label) : null);
  chip._num = n;
  return chip;
}

const numbers = (list) => (list && list.length ? h("div", { class: "numbers" }, list.map(numChip)) : null);

const pop = h("div", { id: "numpop", hidden: true });
document.body.append(pop);
document.addEventListener("mouseover", (e) => {
  const chip = e.target.closest?.(".n");
  if (!chip?._num) return void (pop.hidden = true);
  const n = chip._num;
  const extra = n.how ? ["How", n.how] : n.why ? ["Why", n.why] : n.what_would_resolve_it ? ["What would resolve it", n.what_would_resolve_it] : null;
  pop.replaceChildren(h("dl", {},
    h("dt", {}, n.id ? `${n.id} · ${n.kind}` : n.kind), h("dd", {}, h("b", {}, n.label || ""), " = ", fmtValue(n)),
    h("dt", {}, "Source"), h("dd", {}, n.source),
    extra && [h("dt", {}, extra[0]), h("dd", {}, extra[1])],
  ));
  const r = chip.getBoundingClientRect();
  pop.hidden = false;
  pop.style.left = `${Math.min(r.left, innerWidth - 440)}px`;
  pop.style.top = `${r.bottom + 6 + 200 > innerHeight ? r.top - pop.offsetHeight - 6 : r.bottom + 6}px`;
});

// --- generic JSON rendering (plan.json, the rest of verdict.json) -----------------------------

function renderValue(v) {
  if (v == null) return h("span", { class: "null" }, "none");
  if (isNumber(v)) return numChip(v);
  if (Array.isArray(v)) {
    if (!v.length) return h("span", { class: "null" }, "none");
    if (v.every(isNumber)) return numbers(v);
    if (v.every((x) => typeof x !== "object" || x === null)) return h("span", {}, v.join(", "));
    return h("div", { class: "list" }, v.map((x) => h("div", { class: "item" }, renderValue(x))));
  }
  if (typeof v === "object") {
    const grid = h("div", { class: "tree" });
    for (const [k, x] of Object.entries(v)) grid.append(h("div", { class: "k" }, k), h("div", {}, renderValue(x)));
    return grid;
  }
  return h("span", { class: "prose" }, String(v));
}

// --- minimal, safe markdown (brief.md) --------------------------------------------------------

function inline(text) {
  const esc = text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return esc.replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>").replace(/(^|[^\w])_(\S(?:.*?\S)?)_(?!\w)/g, "$1<em>$2</em>");
}

function markdown(src) {
  const out = [];
  let list = null, para = [], table = null;
  const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  const flush = () => {
    if (table) {
      const [head, ...rows] = table.filter((r) => !r.every((c) => /^:?-+:?$/.test(c)));
      out.push(`<table><thead><tr>${head.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>${
        rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      table = null;
    }
    if (para.length) out.push(`<p>${inline(para.join(" "))}</p>`), (para = []);
    if (list) out.push(`<${list.tag}>${list.items.map((i) => `<li>${inline(i)}</li>`).join("")}</${list.tag}>`), (list = null);
  };
  for (const line of src.split("\n")) {
    let m;
    if (/^\s*\|/.test(line)) { if (!table) flush(); (table ??= []).push(cells(line)); continue; }
    if (table) flush();
    if ((m = line.match(/^(#{1,4})\s+(.*)/))) { flush(); out.push(`<h${m[1].length}>${inline(m[2])}</h${m[1].length}>`); }
    else if ((m = line.match(/^\s*([-*]|\d+\.)\s+(.*)/))) {
      if (para.length) { const l = list; list = null; flush(); list = l; }
      const tag = /\d/.test(m[1]) ? "ol" : "ul";
      if (list && list.tag !== tag) flush();
      list ??= { tag, items: [] };
      list.items.push(m[2]);
    } else if (!line.trim()) flush();
    else if (list && /^\s+/.test(line)) list.items[list.items.length - 1] += " " + line.trim();
    else { if (list) flush(); para.push(line.trim()); }
  }
  flush();
  return out.join("\n");
}

// --- sidebar ----------------------------------------------------------------------------------

let runsCache = [];

let envState; // undefined until known, null when none is loaded

async function loadEnvSummary() {
  const box = $("#env-summary");
  let env = null;
  try {
    env = await api("GET", "/environment");
    box.replaceChildren(h("span", { class: "ok" }, "● "), h("b", {}, env.name), ` · ${nFiles(env.paths.length)} loaded`);
  } catch (e) {
    box.replaceChildren(h("span", { class: "none" }, "● "), e.status === 404 ? "Not loaded yet: start here" : e.message);
  }
  envState = env;
  $("#env-card").classList.toggle("done", !!env);
  $("#env-card").classList.toggle("todo", !env);
  $("#new-card").classList.toggle("locked", !env);
  $("#new-summary").textContent = env ? "" : "Load the reference documents first";
  return env;
}

async function loadRuns() {
  try { runsCache = await api("GET", "/runs"); } catch { runsCache = []; }
  const current = location.hash.match(/^#\/runs\/(.+)$/)?.[1];
  const ul = $("#runs");
  ul.replaceChildren(...runsCache.map((r) => h("li", {}, h("a", { href: `#/runs/${r.run_id}`, class: r.run_id === current ? "active" : null },
    h("div", { class: "rline" }, h("b", {}, r.input_id || "—"), r.verdict ? verdictBadge(r.verdict) : badge(r.status, r.status === "running" ? r.phase : r.status)),
    h("div", { class: "rline" }, h("span", { class: "rid" }, r.run_id), h("span", { class: `dot ${r.status}` })),
  ))));
  if (!runsCache.length) ul.append(h("li", { class: "muted small" }, "No runs yet."));
}

$("#refresh-runs").addEventListener("click", () => { loadRuns(); loadEnvSummary(); });

// --- views ------------------------------------------------------------------------------------

let timer = null;

function mount(id) {
  main.replaceChildren(document.getElementById(id).content.cloneNode(true));
  return main;
}

async function route() {
  clearTimeout(timer);
  const hash = location.hash;
  let m;
  if (hash === "#/environment") viewEnvironment();
  else if (hash === "#/new") viewNew();
  else if ((m = hash.match(/^#\/runs\/([\w-]+)$/))) viewRun(m[1]);
  else viewHome();
  loadRuns();
}

// Home: the workflow, with where the user stands

async function viewHome() {
  mount("tpl-empty");
  const env = await loadEnvSummary();
  if (!$("#home-env")) return;
  $("#home-env").classList.add(env ? "done" : "current");
  $("#home-new").classList.add(env ? "current" : "locked");
  $("#home-env-status").replaceChildren(...(env
    ? [h("span", { class: "ok" }, "✓ Loaded: "), h("b", {}, env.name), ` · ${nFiles(env.paths.length)}`]
    : [h("span", { class: "none" }, "● Not loaded yet. "), "Runs cannot start until it is."]));
  $("#home-env-btn").textContent = env ? "Replace the reference documents" : "Load reference documents";
  $("#home-env-btn").classList.toggle("primary", !env);
  $("#home-new-btn").classList.toggle("primary", !!env);
}

// Environment

async function viewEnvironment(justPushed) {
  mount("tpl-environment");
  const current = $("#env-current");
  const env = await loadEnvSummary();
  current.replaceChildren(env
    ? h("div", {}, h("div", {}, h("b", {}, env.name), " ", h("code", { class: "muted" }, env.environment_id.slice(0, 19) + "…")),
        h("details", {}, h("summary", {}, `${env.paths.length} documents`), h("pre", {}, env.paths.join("\n"))))
    : h("div", { class: "muted" }, "No environment is loaded. Runs need one."));
  if (env) $("#env-form [name=name]").value = env.name;
  $("#env-next").hidden = !env;
  if (justPushed) $("#env-next").classList.add("flash");

  const files = new Map(); // path -> {file, on}
  const form = $("#env-form"), tbody = $("#env-files");
  const draw = () => {
    const prefix = form.prefix.value.trim();
    tbody.replaceChildren(...[...files].sort(([a], [b]) => a.localeCompare(b)).map(([path, f]) => {
      const cb = h("input", { type: "checkbox", checked: f.on, onchange: () => { f.on = cb.checked; draw(); } });
      return h("tr", { class: f.on ? null : "off" }, h("td", {}, cb), h("td", {}, prefix + path), h("td", { class: "num" }, fmtSize(f.file.size)));
    }));
    const on = [...files.values()].filter((f) => f.on);
    $("#env-count").textContent = files.size ? `${on.length} of ${files.size} files selected` : "No files added.";
  };
  const add = (list, folder) => {
    for (const file of list) {
      const path = folder ? file.webkitRelativePath : file.name;
      if (!TEXT.test(path) || path.split("/").some((p) => p.startsWith("."))) continue;
      files.set(path, { file, on: true });
    }
    draw();
  };
  form.folder.addEventListener("change", (e) => { add(e.target.files, true); e.target.value = ""; });
  form.files.addEventListener("change", (e) => { add(e.target.files, false); e.target.value = ""; });
  form.prefix.addEventListener("input", draw);
  $("#env-clear").addEventListener("click", () => { files.clear(); draw(); });
  draw();

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const result = $("#env-result"), btn = form.querySelector("button[type=submit]");
    const prefix = form.prefix.value.trim();
    const chosen = [...files].filter(([, f]) => f.on);
    if (!chosen.length) return void (result.replaceChildren(h("span", { class: "error" }, "Add at least one document.")));
    btn.disabled = true;
    try {
      const body = { name: form.name.value.trim(), files: {} };
      for (const [path, f] of chosen) body.files[prefix + path] = await f.file.text();
      const r = await api("PUT", "/environment", body);
      files.clear();
      await viewEnvironment(true);
      $("#env-result").replaceChildren(`Loaded `, h("b", {}, r.name), `: ${r.files} files, `, h("code", {}, r.environment_id));
    } catch (err) {
      result.replaceChildren(h("span", { class: "error" }, err.message));
    } finally { btn.disabled = false; }
  });
}

// New run

async function viewNew() {
  mount("tpl-new");
  const form = $("#run-form");
  const env = await loadEnvSummary();
  if (!$("#env-line")) return;
  $("#env-line").className = `env-line ${env ? "ok" : "missing"}`;
  $("#env-line").replaceChildren(...(env
    ? [h("span", { class: "flow-no small done" }, "✓"), h("div", {}, h("b", {}, "Step 1 done. "), "This run reads the reference documents ",
        h("b", {}, env.name), ` (${nFiles(env.paths.length)}), like every run.`), h("a", { href: "#/environment", class: "button small" }, "Change")]
    : [h("span", { class: "flow-no small" }, "!"), h("div", {}, h("b", {}, "Load the reference documents first. "),
        "Every run is judged against them, and a run cannot start without them. Load them once; do not add them here as context."),
        h("a", { href: "#/environment", class: "button primary small" }, "Go to step 1")]));
  const startBtn = form.querySelector("button[type=submit]");
  startBtn.disabled = !env;
  $("#start-hint").textContent = env ? "" : "Load the reference documents (step 1) to start a run.";
  const attachments = new Map();
  // name -> text. A file from a folder keeps its path under the folder (quotes/2026/q1.csv).
  const drawAtt = () => {
    const groups = new Map(); // top folder ("" for loose files) -> names
    for (const name of [...attachments.keys()].sort()) {
      const top = name.includes("/") ? name.split("/")[0] : "";
      if (!groups.has(top)) groups.set(top, []);
      groups.get(top).push(name);
    }
    const remove = (names) => { names.forEach((n) => attachments.delete(n)); drawAtt(); };
    const row = (name) => h("li", {}, h("span", { class: "ctx-name" }, name),
      h("span", { class: "muted small" }, `attachments/${name} · ${fmtSize(attachments.get(name).length)}`),
      h("button", { type: "button", class: "link", onclick: () => remove([name]) }, "Remove"));
    $("#attachments").replaceChildren(...[...groups].sort(([a], [b]) => (a === "") - (b === "") || a.localeCompare(b)).map(([top, names]) => top
      ? h("li", { class: "ctx-folder" }, h("details", {},
          h("summary", {}, h("span", { class: "ctx-name" }, `📁 ${top}/`), h("span", { class: "muted small" }, ` ${names.length} file${names.length > 1 ? "s" : ""} · ${fmtSize(names.reduce((n, k) => n + attachments.get(k).length, 0))}`),
            h("button", { type: "button", class: "link", onclick: (e) => { e.preventDefault(); remove(names); } }, "Remove folder")),
          h("ul", { class: "ctx-files" }, names.map(row))))
      : names.map(row)).flat());
  };
  // "Load from a file" fills the prompt or the team notes with the file's text.
  for (const input of form.querySelectorAll("input[data-into]")) {
    input.addEventListener("change", async () => {
      const f = input.files[0];
      if (!f) return;
      const field = form[input.dataset.into];
      field.value = await f.text();
      field.dispatchEvent(new Event("input"));
      if (input.dataset.into === "prompt" && !form.source.value) form.source.value = f.name;
      input.value = "";
    });
  }
  const usable = (path) => TEXT.test(path) && !path.split("/").some((p) => p.startsWith("."));
  const addContext = async (entries) => { // [path, File]
    let skipped = 0;
    for (const [path, f] of entries) usable(path) ? attachments.set(path, await f.text()) : skipped++;
    drawAtt();
    $("#run-result").replaceChildren(...(skipped ? [h("span", { class: "muted" }, `${skipped} file${skipped > 1 ? "s" : ""} skipped (hidden, or not .md, .csv or .txt).`)] : []));
  };
  form.attachments.addEventListener("change", async (e) => { await addContext([...e.target.files].map((f) => [f.name, f])); e.target.value = ""; });
  // Folder picker: the File System Access API reads the folder in place, so the browser shows only its
  // folder dialog. The <input webkitdirectory> fallback makes Chromium ask "Upload N files to this site?".
  const readDir = async (dir, prefix) => {
    const out = [];
    for await (const [name, handle] of dir.entries()) {
      if (name.startsWith(".")) continue;
      if (handle.kind === "file") out.push([prefix + name, await handle.getFile()]);
      else out.push(...await readDir(handle, `${prefix}${name}/`));
    }
    return out;
  };
  $("#dz-note").hidden = !!window.showDirectoryPicker;
  $("#pick-folder").addEventListener("click", async () => {
    if (!window.showDirectoryPicker) return form.ctx_folder.click();
    try {
      const dir = await window.showDirectoryPicker({ id: "tai-context", mode: "read" });
      await addContext(await readDir(dir, `${dir.name}/`));
    } catch (err) {
      if (err.name !== "AbortError") $("#run-result").replaceChildren(h("span", { class: "error" }, `Could not read the folder: ${err.message}`));
    }
  });
  form.ctx_folder.addEventListener("change", async (e) => { await addContext([...e.target.files].map((f) => [f.webkitRelativePath || f.name, f])); e.target.value = ""; });
  // Dropped items may be folders: walk them with the entry API.
  const walk = (entry, prefix = "") => new Promise((resolve) => {
    if (entry.isFile) return entry.file((f) => resolve([[prefix + entry.name, f]]), () => resolve([]));
    const reader = entry.createReader(), all = [];
    const next = () => reader.readEntries(async (batch) => {
      if (!batch.length) return resolve((await Promise.all(all.map((e) => walk(e, `${prefix}${entry.name}/`)))).flat());
      all.push(...batch); next();
    }, () => resolve([]));
    next();
  });
  const dz = $("#dropzone");
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("over"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("over"));
  dz.addEventListener("drop", async (e) => {
    e.preventDefault(); dz.classList.remove("over");
    const entries = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
    if (entries.length) await addContext((await Promise.all(entries.map((en) => walk(en)))).flat());
    else await addContext([...e.dataTransfer.files].map((f) => [f.name, f]));
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const result = $("#run-result"), btn = form.querySelector("button[type=submit]");
    const body = { prompt: form.prompt.value, team_notes: form.team_notes.value, attachments: Object.fromEntries(attachments) };
    if (form.source.value.trim()) body.source = form.source.value.trim();
    if (form.input_id.value.trim()) body.input_id = form.input_id.value.trim();
    btn.disabled = true;
    try {
      const r = await api("POST", "/runs", body);
      location.hash = `#/runs/${r.run_id}`;
    } catch (err) {
      result.replaceChildren(h("span", { class: "error" }, err.message));
      btn.disabled = false;
    }
  });
}

// One run

const runView = { id: null, tab: "overview", data: null, json: "", log: { phase: "", agent: "", q: "" } };

async function viewRun(id) {
  if (runView.id !== id) Object.assign(runView, { id, tab: "overview", data: null, json: "", log: { phase: "", agent: "", q: "" } });
  else runView.json = "";
  mount("tpl-run");
  $("#run-title").textContent = id;
  await refreshRun();
}

async function refreshRun() {
  const id = runView.id;
  let data;
  try {
    data = await api("GET", `/runs/${id}`);
  } catch (err) {
    const interrupted = err.status === 404 && runsCache.find((r) => r.run_id === id)?.status === "interrupted";
    $("#tab-body").replaceChildren(interrupted
      ? h("div", { class: "warn" }, "This run was cut short (for example by a server restart) and left no state. ", resubmitButton(id))
      : h("div", { class: "error" }, err.message));
    return;
  }
  if (location.hash !== `#/runs/${id}`) return;
  const json = JSON.stringify(data);
  if (json !== runView.json) {
    runView.json = json;
    runView.data = data;
    drawRun();
  }
  if (data.status === "running") timer = setTimeout(() => { refreshRun(); loadRuns(); }, 3000);
}

function drawRun() {
  const d = runView.data;
  $("#run-title").textContent = `${d.input_id || "Run"} · ${(d.prompt || "").split("\n").find((l) => l.trim())?.replace(/^#+\s*/, "").slice(0, 80) || ""}`;
  $("#run-meta").replaceChildren(h("code", {}, d.run_id), ` · started ${fmtTime(d.created)} · source ${d.source}`);
  $("#run-badges").replaceChildren(...[badge(d.status, d.status), verdictBadge(d.verdict, true), d.status === "failed" && resubmitButton(d.run_id)].filter(Boolean));

  const at = PHASES.indexOf(d.status === "done" ? "end" : d.phase);
  $("#run-progress").replaceChildren(...PHASES.map((p, i) => h("div", {
    class: `step ${d.status === "done" || i < at ? "past" : i === at ? `now ${d.status}` : ""}`,
  }, p)));

  const outs = d.outputs || {};
  const tabs = [
    ["overview", "Overview", true], ["prompt", "Prompt", true],
    ["verdict", "Verdict", OUT.verdict in outs], ["plan", "Plan", OUT.plan in outs],
    ["brief", "Brief", OUT.brief in outs], ["log", `Log${outs[OUT.log] ? ` (${outs[OUT.log].length})` : ""}`, OUT.log in outs],
    ["team", "Team", d.team != null],
  ];
  if (!tabs.find(([k, , on]) => k === runView.tab && on)) runView.tab = "overview";
  $("#tabs").replaceChildren(...tabs.map(([k, label, on]) => h("button", {
    class: k === runView.tab ? "active" : null, disabled: !on, onclick: () => { runView.tab = k; drawRun(); },
  }, label)));
  const body = $("#tab-body");
  body.replaceChildren(TABS[runView.tab](d));
}

// Resubmit: start a new run on a failed or interrupted run's inputs (POST /runs/{id}/rerun), no form.
function resubmitButton(id) {
  const msg = h("span", { class: "error small" });
  const btn = h("button", { type: "button", class: "primary", title: "Start a new run with the same prompt, team notes, context files and labels, against the reference documents loaded now",
    onclick: async () => {
      btn.disabled = true; msg.textContent = "";
      try {
        const r = await api("POST", `/runs/${id}/rerun`);
        location.hash = `#/runs/${r.run_id}`;
      } catch (err) { msg.textContent = err.message; btn.disabled = false; }
    } }, "Resubmit");
  return h("span", { class: "resubmit" }, btn, msg);
}

const TABS = {
  overview(d) {
    const stat = (k, v) => h("div", { class: "stat" }, h("div", { class: "label" }, k), h("div", { class: "v" }, v ?? "—"));
    const last = d.last_turn;
    const wrap = h("div", {},
      d.error && h("div", { class: "warn" }, h("b", {}, "Error: "), d.error),
      h("div", { class: "stats" },
        stat("Status", d.status), stat("Phase", d.phase), stat("Turns", d.turns), stat("Questions", d.questions),
        stat("Verdict", d.verdict ? LABEL[d.verdict] : null), stat("Method", d.verdict_method)),
      last && h("p", { class: "muted" }, `Last turn: ${last.agent} · ${last.phase} / ${last.step} · ${last.status}`),
    );
    const verdict = d.outputs?.[OUT.verdict];
    if (verdict?.reasons?.length) {
      wrap.append(h("h2", {}, "Why"), ...verdict.reasons.map(reasonCard));
    }
    if (d.status === "running" && d.phase === "bootstrap") wrap.append(h("p", { class: "muted" }, "Bootstrapping the team (usually 30–90 s)…"));
    wrap.append(h("h2", {}, `Events (${d.events.length})`),
      d.events.length ? h("ul", {}, d.events.map((e) => h("li", {}, e))) : h("p", { class: "muted" }, "None."));
    return wrap;
  },

  prompt(d) {
    return h("div", {},
      h("h2", {}, "Prompt"), h("div", { class: "panel" }, h("pre", {}, d.prompt)),
      h("h2", {}, "Team notes"), d.team_notes ? h("div", { class: "panel" }, h("pre", {}, d.team_notes)) : h("p", { class: "muted" }, "None."),
      h("h2", {}, "Context files"), d.attachments?.length ? h("ul", { class: "chips" }, d.attachments.map((a) => h("li", {}, `attachments/${a}`))) : h("p", { class: "muted" }, "None."),
    );
  },

  verdict(d) {
    const v = d.outputs[OUT.verdict];
    const used = new Set(["input_id", "verdict", "method", "reasons", "changes_needed", "blocking_issues", "plan_blocking_issues",
      "minor_issues", "positions", "agents", "numbers", "run_id", "idea_source", "pack_id"]);
    const section = (title, list, card) => list?.length ? [h("h2", {}, `${title} (${list.length})`), ...list.map(card)] : [];
    const rest = Object.fromEntries(Object.entries(v).filter(([k]) => !used.has(k)));
    return h("div", {},
      legend(),
      h("div", { class: "row" }, verdictBadge(v.verdict, true), h("span", { class: "muted" }, `decided by ${v.method}`), v.rounds && numChip(v.rounds)),
      section("Reasons", v.reasons, reasonCard),
      section("Changes needed", v.changes_needed, (c) => h("div", { class: "card" },
        h("div", { class: "head" }, h("span", { class: "title" }, c.action), h("span", { class: "tag" }, c.type?.replace(/_/g, " "))),
        ids(c.issue_ids), numbers(c.numbers))),
      section("Blocking issues", v.blocking_issues, issueCard),
      section("Blocking issues raised in the plan", v.plan_blocking_issues, issueCard),
      section("Minor issues", v.minor_issues, issueCard),
      section("Positions", v.positions, (p) => h("div", { class: "card" },
        h("div", { class: "head" }, h("span", { class: "title" }, p.agent), h("span", { class: "tag" }, p.stance)),
        h("div", { class: "prose" }, p.statement), numbers(p.numbers))),
      h("h2", {}, "More"), renderValue(rest),
      v.agents?.length ? [h("h2", {}, "Agents"), table(v.agents, ["id", "name", "role", "model"])] : [],
      v.numbers?.length ? [h("h2", {}, `Numbers cited (${v.numbers.length})`), numberTable(v.numbers)] : [],
    );
  },

  plan(d) {
    const p = { ...d.outputs[OUT.plan] };
    for (const k of ["run_id", "idea_source", "pack_id"]) delete p[k];
    return h("div", {}, legend(), renderValue(p));
  },

  brief(d) {
    const el = h("div", { class: "md" });
    el.innerHTML = markdown(d.outputs[OUT.brief]); // markdown() escapes the text first
    return el;
  },

  log(d) {
    const lines = d.outputs[OUT.log];
    const f = runView.log;
    const opts = (vals) => ["", ...new Set(vals)].map((x) => h("option", { value: x }, x || "all"));
    const phase = h("select", {}, opts(lines.map((l) => l.phase)));
    const agent = h("select", {}, opts(lines.map((l) => l.agent)));
    const q = h("input", { type: "search", placeholder: "Search messages", value: f.q });
    phase.value = f.phase; agent.value = f.agent;
    const list = h("div", {});
    const draw = () => {
      Object.assign(f, { phase: phase.value, agent: agent.value, q: q.value });
      const needle = f.q.toLowerCase();
      const shown = lines.filter((l) => (!f.phase || l.phase === f.phase) && (!f.agent || l.agent === f.agent || l.to === f.agent)
        && (!needle || JSON.stringify(l).toLowerCase().includes(needle)));
      list.replaceChildren(...shown.map((l) => h("div", { class: "log-line" },
        h("div", { class: "t" }, `#${l.turn}`),
        h("div", { class: "who" }, h("b", {}, l.agent), `→ ${Array.isArray(l.to) ? l.to.join(", ") : l.to}`, h("div", { class: "muted" }, `${l.phase} / ${l.step}`)),
        h("div", {}, h("div", { class: "msg" }, typeof l.message === "string" ? l.message : JSON.stringify(l.message, null, 2)),
          l.cites?.length ? h("details", { class: "cites" }, h("summary", {}, `${l.cites.length} cited`), h("pre", {}, l.cites.join("\n"))) : null),
      )));
      if (!shown.length) list.append(h("p", { class: "muted" }, "No messages match."));
    };
    for (const el of [phase, agent]) el.addEventListener("change", draw);
    q.addEventListener("input", draw);
    draw();
    return h("div", {}, h("div", { class: "log-filters" }, "Phase", phase, "Agent", agent, q), list);
  },

  team(d) {
    const t = d.team;
    const roster = h("div", {}, h("p", { class: "muted" }, "Loading system prompts…"));
    api("GET", `/runs/${d.run_id}/roster`).then((r) => {
      roster.replaceChildren(h("h2", {}, "System prompts"), ...r.agents.map((a) => h("details", { class: "card" },
        h("summary", {}, h("b", {}, a.name), ` (${a.id}) · ${a.model}`), h("p", {}, a.role), h("pre", {}, a.system_prompt ?? JSON.stringify(a, null, 2)))));
    }).catch((e) => roster.replaceChildren(h("p", { class: "error" }, e.message)));
    return h("div", {},
      table(t.agents.map((a) => ({ ...a, phases: a.phases.join(", ") })), ["id", "name", "model", "phases"]),
      h("h2", {}, "Coverage of the team guidance"),
      table(Object.entries(t.coverage || {}).map(([area, expert]) => ({ area, expert: Array.isArray(expert) ? expert.join(", ") : expert })), ["area", "expert"]),
      h("h2", {}, "Team notes not followed"),
      t.team_notes_not_followed?.length ? h("ul", {}, t.team_notes_not_followed.map((n) => h("li", {}, n))) : h("p", { class: "muted" }, "None."),
      roster,
    );
  },
};

function reasonCard(r) {
  return h("div", { class: "card" },
    h("div", { class: "head" }, h("span", { class: "title" }, r.finding), h("span", { class: `tag ${r.effect}` }, EFFECT[r.effect] || r.effect)),
    ids(r.issue_ids), numbers(r.numbers));
}

function issueCard(i) {
  return h("div", { class: "card" },
    h("div", { class: "head" }, h("span", { class: "title" }, i.title || i.id), h("span", { class: "tag" }, [i.status, i.severity].filter(Boolean).join(" · "))),
    i.detail && h("div", { class: "prose" }, i.detail),
    h("div", { class: "muted small" }, [i.id, i.against_agent && `against ${i.against_agent}`, i.merged_from?.length && `merged ${i.merged_from.map((m) => m.id).join(", ")}`].filter(Boolean).join(" · ")),
    numbers(i.numbers));
}

const ids = (list) => (list?.length ? h("div", { class: "muted small" }, `Issues: ${list.join(", ")}`) : null);

function table(rows, cols) {
  if (!rows.length) return h("p", { class: "muted" }, "None.");
  return h("table", {}, h("thead", {}, h("tr", {}, cols.map((c) => h("th", {}, c)))),
    h("tbody", {}, rows.map((r) => h("tr", {}, cols.map((c) => h("td", {}, r[c] ?? ""))))));
}

function numberTable(list) {
  return h("table", {}, h("thead", {}, h("tr", {}, ["id", "label", "value", "kind", "source"].map((c) => h("th", {}, c)))),
    h("tbody", {}, list.map((n) => h("tr", {}, h("td", {}, h("code", {}, n.id)), h("td", {}, n.label), h("td", {}, numChip({ ...n, label: "" })),
      h("td", {}, n.kind), h("td", { class: "small" }, n.source)))));
}

const legend = () => h("div", { class: "legend" }, ["fact", "inference", "assumption", "missing"].map((k) => h("span", { class: k }, k)), h("span", {}, "· hover a number for its source"));

// --- start ------------------------------------------------------------------------------------

addEventListener("hashchange", route);
loadEnvSummary();
route();
setInterval(() => { loadRuns(); }, 10000);
