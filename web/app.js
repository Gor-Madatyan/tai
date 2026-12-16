// tai web interface: a thin client of the HTTP API (docs/api.md). No build step, no dependencies.
"use strict";

const PHASES = ["bootstrap", "intake", "screen", "debate", "verdict", "plan"];
const DOING = {
  bootstrap: "building the team", intake: "reading the idea", screen: "checking the hard constraints",
  debate: "the experts are debating", verdict: "writing the verdict", plan: "drafting the production plan",
};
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
    box.replaceChildren(h("span", { class: "ok" }, "● "), `${nFiles(env.paths.length)} loaded`);
  } catch (e) {
    box.replaceChildren(h("span", { class: "none" }, "● "), e.status === 404 ? "None loaded: runs need them" : e.message);
  }
  envState = env;
  $("#env-card").classList.toggle("missing", !env);
  return env;
}

async function loadRuns() {
  try { runsCache = await api("GET", "/runs"); } catch { runsCache = []; }
  const current = location.hash.match(/^#\/runs\/(.+)$/)?.[1];
  const ul = $("#runs");
  ul.replaceChildren(...runsCache.map((r) => h("li", {}, h("a", { href: `#/runs/${r.run_id}`, class: r.run_id === current ? "active" : null },
    h("div", { class: "rline" }, h("b", {}, r.input_id || "—"), r.status === "running" ? badge("running", `running · ${r.phase}`)
      : r.status === "done" && r.verdict ? verdictBadge(r.verdict) : badge(r.status, r.status)),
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
  $("#env-card").classList.toggle("active", hash === "#/environment");
  $("#new-card").classList.toggle("active", hash === "#/new");
  let m;
  if (hash === "#/environment") viewEnvironment();
  else if (hash === "#/new") viewNew();
  else if ((m = hash.match(/^#\/runs\/([\w-]+)$/))) viewRun(m[1]);
  else viewHome();
  loadRuns();
}

// Home: what each section does

async function viewHome() {
  mount("tpl-empty");
  const env = await loadEnvSummary();
  if (!$("#home-env-status")) return;
  $("#home-env-status").replaceChildren(...(env
    ? [h("span", { class: "ok" }, "● Loaded: "), nFiles(env.paths.length)]
    : [h("span", { class: "none" }, "● None loaded. "), "Load them before starting a run."]));
}

// Environment

async function viewEnvironment(justPushed) {
  mount("tpl-environment");
  const env = await loadEnvSummary();
  const form = $("#env-form");
  if (!form) return;
  const loaded = new Map(env ? env.paths.map((p) => [p, env.sizes?.[p]]) : []); // path -> size on the server
  const removed = new Set(); // loaded paths marked for removal
  const added = new Map(); // path -> File, not yet saved
  $("#env-status").replaceChildren(env
    ? h("span", {}, h("span", { class: "ok" }, "● "), h("b", {}, `${nFiles(loaded.size)} loaded`))
    : h("span", {}, h("span", { class: "none" }, "● "), "Nothing loaded yet. Add the company's documents and save."));
  $("#env-unload").hidden = !env;
  $("#env-next").hidden = !env;
  if (justPushed) $("#env-next").classList.add("flash");

  const dirty = () => added.size > 0 || removed.size > 0;
  const draw = () => {
    const paths = [...new Set([...loaded.keys(), ...added.keys()])].sort((a, b) => a.localeCompare(b));
    const rows = paths.map((path) => {
      const isNew = added.has(path), isLoaded = loaded.has(path), gone = removed.has(path) && !isNew;
      const size = isNew ? added.get(path).size : loaded.get(path);
      const status = isNew ? (isLoaded ? badge("changes", "Replaces loaded") : badge("new", "New, not saved"))
        : gone ? badge("gone", "Will be removed") : h("span", { class: "muted small" }, "Loaded");
      const action = gone
        ? h("button", { type: "button", class: "link small", onclick: () => { removed.delete(path); draw(); } }, "Undo")
        : h("button", { type: "button", class: "link small danger", title: isNew ? "Take it off the list" : "Remove it from the reference documents",
            onclick: () => { if (isNew) added.delete(path); else removed.add(path); draw(); } }, "Remove");
      return h("tr", { class: gone ? "off" : isNew ? "added" : null }, h("td", {}, path),
        h("td", { class: "num" }, size == null ? "" : fmtSize(size)), h("td", {}, status), h("td", { class: "act" }, action));
    });
    $("#env-files").replaceChildren(...(rows.length ? rows
      : [h("tr", {}, h("td", { colspan: 4, class: "empty muted" }, "No documents. Add files or a folder above."))]));
    const keep = [...loaded.keys()].filter((p) => !removed.has(p) && !added.has(p)).length + added.size;
    const parts = [];
    if (added.size) parts.push(`${added.size} to add`);
    if (removed.size) parts.push(`${removed.size} to remove`);
    $("#env-count").replaceChildren(...(dirty()
      ? [h("b", {}, "Unsaved: "), parts.join(", "), ` · ${nFiles(keep)} after saving`]
      : [env ? "No unsaved changes." : "Add documents, then save."]));
    form.querySelector("button[type=submit]").disabled = !dirty();
    $("#env-discard").disabled = !dirty();
    $("#env-remove-all").disabled = ![...loaded.keys()].some((p) => !removed.has(p)) && !added.size;
  };
  const add = (list, folder) => {
    for (const file of list) {
      const path = folder ? file.webkitRelativePath : file.name;
      if (!TEXT.test(path) || path.split("/").some((p) => p.startsWith("."))) continue;
      added.set(path, file);
      removed.delete(path);
    }
    $("#env-result").replaceChildren();
    draw();
  };
  form.folder.addEventListener("change", (e) => { add(e.target.files, true); e.target.value = ""; });
  form.files.addEventListener("change", (e) => { add(e.target.files, false); e.target.value = ""; });
  $("#env-remove-all").addEventListener("click", () => { added.clear(); loaded.forEach((_, p) => removed.add(p)); draw(); });
  $("#env-discard").addEventListener("click", () => { added.clear(); removed.clear(); draw(); });
  $("#env-unload").addEventListener("click", async () => {
    if (!confirm(`Unload all ${nFiles(loaded.size)}? New runs cannot start until documents are loaded again. Runs already started keep theirs.`)) return;
    try { await api("DELETE", "/environment"); await viewEnvironment(); }
    catch (err) { $("#env-result").replaceChildren(h("span", { class: "error" }, err.message)); }
  });
  draw();

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const result = $("#env-result"), btn = form.querySelector("button[type=submit]");
    const files = {};
    btn.disabled = true;
    try {
      for (const [path, file] of added) files[path] = await file.text();
      const keepsLoaded = [...loaded.keys()].some((p) => !removed.has(p) && !added.has(p));
      let r;
      if (!keepsLoaded && !added.size) {
        if (!confirm("This removes every document. Unload the reference documents?")) return;
        await api("DELETE", "/environment");
        return void (await viewEnvironment());
      } else if (!env || !keepsLoaded) r = await api("PUT", "/environment", { files });
      else r = await api("PATCH", "/environment", { files, remove: [...removed].filter((p) => !added.has(p)) });
      await viewEnvironment(true);
      $("#env-result").replaceChildren(h("b", {}, "Saved. "), `${nFiles(r.files)} loaded.`);
    } catch (err) {
      result.replaceChildren(h("span", { class: "error" }, err.message));
    } finally { if (btn.isConnected) draw(); }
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
    ? [h("div", {}, "This run reads the ", h("b", {}, `${nFiles(env.paths.length)}`), " of reference documents, as every run does."),
        h("a", { href: "#/environment", class: "button small" }, "Manage")]
    : [h("div", {}, h("b", {}, "No reference documents are loaded. "),
        "Every run is judged against them, so load them before starting. They are managed on their own page, not added here as context."),
        h("a", { href: "#/environment", class: "button primary small" }, "Load reference documents")]));
  const startBtn = form.querySelector("button[type=submit]");
  startBtn.disabled = !env;
  $("#start-hint").textContent = env ? "" : "Load the reference documents to start a run.";
  const attachments = new Map();
  const bytes = (text) => new Blob([text]).size;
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
      h("span", { class: "muted small" }, `attachments/${name} · ${fmtSize(bytes(attachments.get(name)))}`),
      h("button", { type: "button", class: "link", onclick: () => remove([name]) }, "Remove"));
    $("#attachments").replaceChildren(...[...groups].sort(([a], [b]) => (a === "") - (b === "") || a.localeCompare(b)).map(([top, names]) => top
      ? h("li", { class: "ctx-folder" }, h("details", {},
          h("summary", {}, h("span", { class: "ctx-name" }, `📁 ${top}/`), h("span", { class: "muted small" }, ` ${names.length} file${names.length > 1 ? "s" : ""} · ${fmtSize(names.reduce((n, k) => n + bytes(attachments.get(k)), 0))}`),
            h("button", { type: "button", class: "link", onclick: (e) => { e.preventDefault(); remove(names); } }, "Remove folder")),
          h("ul", { class: "ctx-files" }, names.map(row))))
      : names.map(row)).flat());
    const total = [...attachments.values()].reduce((n, t) => n + bytes(t), 0);
    $("#ctx-head").hidden = !attachments.size;
    $("#ctx-count").textContent = `${nFiles(attachments.size)} for this run · ${fmtSize(total)}`;
  };
  $("#ctx-clear").addEventListener("click", () => { attachments.clear(); $("#ctx-notice").hidden = true; drawAtt(); });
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
    let skipped = 0, added = 0;
    const replaced = [];
    for (const [path, f] of entries) {
      if (!usable(path)) { skipped++; continue; }
      if (attachments.has(path)) replaced.push(path); else added++;
      attachments.set(path, await f.text());
    }
    drawAtt();
    const parts = [];
    if (added) parts.push(`Added ${nFiles(added)}.`);
    if (replaced.length) parts.push(`Replaced ${replaced.length > 3 ? nFiles(replaced.length) : replaced.join(", ")} with the new copy.`);
    if (skipped) parts.push(`Skipped ${nFiles(skipped)} (hidden, or not .md, .csv or .txt).`);
    $("#ctx-notice").hidden = !parts.length;
    $("#ctx-notice").textContent = parts.join(" ");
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
  const running = d.status === "running";
  const verdictNow = d.verdict && (running ? badge(`${d.verdict} provisional`, `Verdict so far: ${LABEL[d.verdict]}`) : verdictBadge(d.verdict, d.status === "done"));
  $("#run-badges").replaceChildren(...[
    badge(d.status, running ? `Running · ${d.phase}` : d.status === "done" ? "Done" : d.status, true),
    verdictNow, d.status === "failed" && resubmitButton(d.run_id),
  ].filter(Boolean));

  const noPlan = d.verdict === "not_valid" && d.status === "done";
  const steps = [...PHASES, "done"];
  const at = d.status === "done" ? steps.length : steps.indexOf(d.phase);
  $("#run-progress").replaceChildren(...steps.map((p, i) => h("div", {
    class: `step ${p === "plan" && noPlan ? "skipped" : i < at ? "past" : i === at ? `now ${d.status}` : ""}`,
    title: p === "plan" && noPlan ? "Skipped: an idea that is not valid gets no plan" : p === "done" ? "Every file is written" : null,
  }, p)));
  $("#run-banner").replaceChildren(banner(d));

  const outs = d.outputs || {};
  const planSkipped = d.verdict === "not_valid" && OUT.verdict in outs;
  // A tab is "pending" while the run is still going and its file is not written yet.
  const tabs = [
    ["overview", "Overview", true], ["prompt", "Prompt", true],
    ["verdict", running && OUT.verdict in outs ? "Verdict (draft)" : "Verdict", OUT.verdict in outs],
    ["plan", "Plan", OUT.plan in outs, planSkipped ? "No plan: an idea that is not valid gets none" : "Written when the plan phase ends"],
    ["brief", "Brief", OUT.brief in outs, "Written last, when the run ends"],
    ["log", `Log${outs[OUT.log] ? ` (${outs[OUT.log].length})` : ""}`, OUT.log in outs, "Written last, when the run ends"],
    ["team", "Team", d.team != null],
  ];
  if (!tabs.find(([k, , on]) => k === runView.tab && on)) runView.tab = "overview";
  $("#tabs").replaceChildren(...tabs.map(([k, label, on, why]) => h("button", {
    class: [k === runView.tab && "active", !on && running && k !== "team" && !(k === "plan" && planSkipped) && "pending"].filter(Boolean).join(" ") || null,
    disabled: !on, title: !on ? why : null, onclick: () => { runView.tab = k; drawRun(); },
  }, label)));
  const body = $("#tab-body");
  body.replaceChildren(TABS[runView.tab](d));
}

// What is written and what is still to come, so a verdict that appears early is not mistaken for the end.
function banner(d) {
  const outs = d.outputs || {};
  const planSkipped = d.verdict === "not_valid" && OUT.verdict in outs;
  const files = [
    ["Verdict", OUT.verdict, "verdict"],
    ["Plan", OUT.plan, "plan"],
    ["Brief", OUT.brief, "brief"],
    ["Log", OUT.log, "log"],
  ].map(([label, file, key]) => {
    let state = file in outs ? "ready" : planSkipped && key === "plan" ? "skipped" : d.status === "running" ? "waiting" : "missing";
    if (state === "waiting" && key === "plan" && d.phase === "plan") state = "working";
    const text = { ready: "written", skipped: "not needed", working: "being drafted", waiting: "to come", missing: "not written" }[state];
    return h("li", { class: state }, h("b", {}, label), h("span", {}, text));
  });
  const list = h("ul", { class: "files" }, files);
  if (d.status === "running") {
    const early = OUT.verdict in outs;
    return h("div", { class: "banner running" },
      h("div", { class: "msg" }, h("span", { class: "dot running" }),
        h("b", {}, "The run is not finished. "),
        `Now: ${DOING[d.phase] || d.phase}. `,
        early ? (planSkipped ? "The verdict is written; the brief and the log follow in a moment."
          : "The verdict is already written, but the plan, the brief and the log are still to come, so treat it as a draft.") : "",
        " This page updates itself."),
      list);
  }
  if (d.status === "done") return h("div", { class: "banner done" }, h("div", { class: "msg" }, h("b", {}, "Run finished. "), "Every file is written."), list);
  return h("div", { class: "banner failed" },
    h("div", { class: "msg" }, h("b", {}, d.status === "failed" ? "The run failed. " : "The run was cut short. "),
      "Files marked written come from before it stopped; they are not a finished result."), list);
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
        stat(d.status === "running" ? "Verdict so far" : "Verdict", d.verdict ? LABEL[d.verdict] : null), stat("Method", d.verdict_method)),
      last && h("p", { class: "muted" }, `Last turn: ${last.agent} · ${last.phase} / ${last.step} · ${last.status}`),
    );
    const verdict = d.outputs?.[OUT.verdict];
    if (verdict?.reasons?.length) {
      wrap.append(h("h2", {}, d.status === "running" ? "Why (draft)" : "Why"), ...verdict.reasons.map(reasonCard));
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
      d.status === "running" && h("div", { class: "warn" }, h("b", {}, "Draft. "), "The run is still working on the plan. This file is written again when it ends, adding any blocking issues the plan raised."),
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
