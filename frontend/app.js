// NOVA web client — dependency-free ES module.
// All server text is inserted with textContent or escaped before use in innerHTML.

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "html") el.innerHTML = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

const ICONS = {
  overview: '<path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/>',
  ask: '<path d="M4 4h16v12H7l-3 3V4z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
  discover: '<circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="2"/><path d="M15.5 8.5l-2 5-5 2 2-5 5-2z"/>',
  memory: '<path d="M4 6h16M4 12h16M4 18h10" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/>',
  library: '<path d="M5 3h10l4 4v14H5z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M9 12h6M9 16h6" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  graph: '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="8" r="2.5"/><circle cx="10" cy="18" r="2.5"/><path d="M6 6l12 2-8 10z" fill="none" stroke="currentColor" stroke-width="1.6"/>',
  insights: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/>',
  settings: '<circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  spark: '<path d="M12 2l2.2 6.8L21 11l-6.8 2.2L12 20l-2.2-6.8L3 11l6.8-2.2z"/>',
  upload: '<path d="M12 16V4M6 10l6-6 6 6M4 20h16" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
};
const icon = (name, size = 18) => {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("width", size); s.setAttribute("height", size); s.setAttribute("fill", "currentColor");
  s.innerHTML = ICONS[name] || ""; return s;
};

const ROUTES = [
  { id: "overview", label: "Overview", sub: "What your organization remembers" },
  { id: "ask", label: "Ask NOVA", sub: "Grounded answers with verified citations" },
  { id: "discover", label: "Discover", sub: "Forgotten knowledge, surfaced before you ask" },
  { id: "memory", label: "Memory", sub: "Decisions, timeline, conflicts and every knowledge unit" },
  { id: "library", label: "Library", sub: "Sources, versions and ingestion" },
  { id: "graph", label: "Knowledge graph", sub: "People, projects and systems, connected" },
  { id: "insights", label: "Insights", sub: "Usage, gaps, AI spend and evaluation" },
  { id: "settings", label: "Settings", sub: "AI provider, budget and data" },
];

const state = { persona: localStorage.getItem("nova.persona") || "executive", settings: null, projects: [], conv: null, counts: {} };

// ------------------------------------------------------------------ api
// Anonymous per-browser id: keeps each visitor's conversations private on a shared demo.
function clientId() {
  let id = localStorage.getItem("nova.client");
  if (!id) { id = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2) + Date.now()).replace(/[^a-zA-Z0-9-]/g, ""); localStorage.setItem("nova.client", id); }
  return id;
}
// Admin token lives only in this tab's sessionStorage and is sent only as a header.
const adminToken = () => sessionStorage.getItem("nova.admin") || "";

function headers() {
  const hd = { "X-Nova-Persona": state.persona, "X-Nova-Client": clientId() };
  if (adminToken()) hd["X-Nova-Admin"] = adminToken();
  return hd;
}

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: headers() };
  if (opts.body instanceof FormData) init.body = opts.body;
  else if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, init);
  let data = null;
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok) {
    const msg = data && data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : `HTTP ${r.status}`;
    const err = new Error(r.status === 401 ? `${msg} — enter the admin token in Settings` : msg); err.status = r.status; throw err;
  }
  return data;
}

function toast(msg, kind = "") {
  const t = h("div", { class: `toast ${kind}` }, msg);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), kind === "bad" ? 6000 : 3500);
}

function modal(title, sub, body) {
  const bg = h("div", { class: "modal-bg", onclick: (e) => { if (e.target === bg) bg.remove(); } });
  const close = h("button", { class: "btn ghost sm right", onclick: () => bg.remove() }, "Close");
  bg.append(h("div", { class: "modal" }, h("header", {}, h("div", {}, h("h3", {}, title), sub ? h("div", { class: "small muted" }, sub) : null), close), h("div", { class: "body" }, body)));
  document.body.append(bg);
  const onKey = (e) => { if (e.key === "Escape") { bg.remove(); document.removeEventListener("keydown", onKey); } };
  document.addEventListener("keydown", onKey);
  return bg;
}

const fmtDate = (d) => { if (!d) return "undated"; const dt = new Date(d.length === 10 ? d + "T00:00:00" : d.replace(" ", "T") + "Z"); return isNaN(dt) ? d : dt.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }); };
const typeTag = (t) => h("span", { class: `type t-${t}` }, t);
const kindChip = (k) => h("span", { class: "chip" }, k);
const loading = () => h("div", { class: "col" }, h("div", { class: "skeleton", style: { width: "60%" } }), h("div", { class: "skeleton" }), h("div", { class: "skeleton", style: { width: "80%" } }));
const pct = (x) => `${Math.round((x || 0) * 100)}%`;
const credits = (x) => (x || 0) < 0.01 ? (x || 0).toFixed(5) : (x || 0).toFixed(3);

function renderMarkdown(text, onCite, citeState = {}) {
  const lines = esc(text).split(/\n/);
  let html = "", inList = false, para = [];
  const flush = () => { if (para.length) { html += `<p>${para.join(" ")}</p>`; para = []; } };
  for (const raw of lines) {
    const line = raw.trim();
    const li = line.match(/^([-*•]|\d+\.)\s+(.*)$/);
    if (li) { flush(); if (!inList) { html += "<ul>"; inList = true; } html += `<li>${li[2]}</li>`; continue; }
    if (inList) { html += "</ul>"; inList = false; }
    if (!line) { flush(); continue; }
    const hd = line.match(/^#{1,4}\s+(.*)$/);
    if (hd) { flush(); html += `<p><b>${hd[1]}</b></p>`; continue; }
    para.push(line);
  }
  flush(); if (inList) html += "</ul>";
  html = html.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>").replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<i>$2</i>");
  html = html.replace(/\[(S\d+)\]/g, (_, ref) => `<button class="cite ${citeState[ref] === false ? "unverified" : ""}" data-ref="${ref}" title="${citeState[ref] === false ? "Quote could not be verified" : "Verified source"}">${ref.slice(1)}</button>`);
  const div = h("div", { class: "answer", html });
  div.querySelectorAll(".cite").forEach((b) => b.addEventListener("click", () => onCite && onCite(b.dataset.ref)));
  return div;
}

function highlight(text, quote) {
  const container = h("div", { class: "text" });
  if (!quote) { container.textContent = text; return container; }
  const i = text.toLowerCase().indexOf(quote.toLowerCase().slice(0, 120));
  if (i >= 0) {
    const end = Math.min(text.length, i + quote.length);
    container.append(text.slice(0, i), h("mark", {}, text.slice(i, end)), text.slice(end));
    return container;
  }
  // fall back: highlight the sentence with the largest word overlap
  const qw = new Set(quote.toLowerCase().match(/[a-z0-9]+/g) || []);
  const sents = text.split(/(?<=[.!?])\s+/);
  let best = -1, bestScore = 0;
  sents.forEach((s, j) => { const w = s.toLowerCase().match(/[a-z0-9]+/g) || []; const sc = w.filter((x) => qw.has(x)).length / (w.length || 1); if (sc > bestScore) { bestScore = sc; best = j; } });
  sents.forEach((s, j) => { container.append(j === best && bestScore > 0.3 ? h("mark", {}, s) : s, " "); });
  return container;
}

// ------------------------------------------------------------------ shell
function renderNav() {
  const nav = $("#nav"); nav.innerHTML = "";
  for (const r of ROUTES) {
    const a = h("a", { href: `#/${r.id}`, "data-id": r.id }, icon(r.id), h("span", {}, r.label));
    if (r.id === "discover" && state.counts.discoveries) a.append(h("span", { class: "badge" }, state.counts.discoveries));
    if (r.id === "memory" && state.counts.conflicts) a.append(h("span", { class: "badge warn" }, state.counts.conflicts));
    nav.append(a);
  }
  highlightNav();
}
function highlightNav() {
  const id = currentRoute().id;
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.id === id));
}
function currentRoute() { const id = (location.hash.replace(/^#\//, "").split("?")[0]) || "overview"; return ROUTES.find((r) => r.id === id) || ROUTES[0]; }

async function refreshStatus() {
  try {
    const s = await api("/api/settings");
    state.settings = s;
    const used = s.credit_budget ? Math.min(1, s.spent / s.credit_budget) : 0;
    $("#credit-box .meter i").style.width = `${Math.max(used * 100, used > 0 ? 2 : 0)}%`;
    $("#credit-text").textContent = !s.llm_enabled
      ? "AI off — local extractive mode"
      : s.llm_provider === "ollama" ? `Local AI · ${s.llm_model} · free`
      : `${credits(s.spent)} of ${s.credit_budget} used · ${s.llm_model}`;
  } catch { $("#credit-text").textContent = "server unreachable"; }
}
async function refreshCounts() {
  try {
    const [d, c] = await Promise.all([api("/api/discoveries?status=new"), api("/api/conflicts?status=open")]);
    state.counts = { discoveries: d.length, conflicts: c.length };
  } catch { state.counts = {}; }
  renderNav();
}
async function loadProjects() { try { state.projects = await api("/api/projects"); } catch { state.projects = []; } }

async function route() {
  const r = currentRoute();
  $("#view-title").textContent = r.label;
  $("#view-sub").textContent = r.sub;
  highlightNav();
  const content = $("#content");
  content.className = "content" + (["ask", "graph"].includes(r.id) ? " flush" : "");
  content.innerHTML = "";
  content.append(loading());
  try {
    const view = await VIEWS[r.id]();
    content.innerHTML = "";
    content.append(view);
  } catch (e) {
    content.innerHTML = "";
    content.append(h("div", { class: "empty" }, h("h3", {}, "Something went wrong"), h("div", {}, e.message)));
  }
}

// ------------------------------------------------------------------ overview
async function viewOverview() {
  const [ins, disc, conf, sources] = await Promise.all([api("/api/insights"), api("/api/discoveries"), api("/api/conflicts"), api("/api/sources")]);
  const root = h("div", { class: "col", style: { gap: "18px" } });
  if (!sources.length) { root.append(emptyLibrary()); return root; }
  const input = h("input", { placeholder: "Ask anything your organization has written down…  e.g. Why did we choose Postgres for Atlas?" });
  const go = () => { if (input.value.trim()) { sessionStorage.setItem("nova.pending", input.value.trim()); location.hash = "#/ask"; } };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  root.append(h("div", { class: "hero" },
    h("h2", {}, "Your organization's living memory"),
    h("div", { class: "muted" }, `${ins.totals.sources} sources · ${ins.totals.memories} knowledge units · ${ins.totals.entities} entities. NOVA links new work to what was learned before.`),
    h("div", { class: "askbar" }, input, h("button", { class: "btn primary", onclick: go }, "Ask"))));

  const t = ins.totals;
  root.append(h("div", { class: "grid g4" },
    statCard(t.sources, "Sources", `${t.versions_superseded} superseded versions kept`),
    statCard(t.memories, "Knowledge units", "decisions · issues · solutions · lessons"),
    statCard(disc.filter((d) => d.status === "new").length, "New discoveries", "forgotten knowledge surfaced", "#/discover"),
    statCard(conf.filter((c) => c.status === "open").length, "Open conflicts", "contradictions to review", "#/memory?tab=conflicts")));

  const discCard = h("div", { class: "card" }, h("h3", {}, icon("spark", 16), "Forgotten knowledge", h("a", { class: "hint", href: "#/discover" }, "See all →")));
  if (!disc.length) discCard.append(h("div", { class: "muted small" }, "Nothing surfaced yet. Discoveries appear automatically when new documents echo old ones."));
  disc.slice(0, 3).forEach((d) => discCard.append(h("div", { class: "item click", onclick: () => (location.hash = "#/discover") },
    h("div", { class: "row small" }, typeTag(d.t_type), h("span", { class: "muted" }, `from ${d.t_source_title}`), h("span", { class: "right badge" }, Math.round(d.score * 100))),
    h("div", { class: "title" }, d.t_statement),
    h("div", { class: "small muted" }, d.g_statement ? `Triggered by: ${d.g_statement}` : `Radar: ${d.trigger_text}`))));

  const confCard = h("div", { class: "card" }, h("h3", {}, "Contradictions & outdated facts", h("a", { class: "hint", href: "#/memory?tab=conflicts" }, "Review →")));
  if (!conf.length) confCard.append(h("div", { class: "muted small" }, "No conflicting statements detected."));
  conf.slice(0, 3).forEach((c) => confCard.append(h("div", { class: "item" },
    h("div", { class: "small", style: { color: "var(--warn)" } }, c.detail.reason),
    h("div", {}, h("span", { class: "muted small" }, `${c.a_source_title}: `), c.a_statement),
    h("div", {}, h("span", { class: "muted small" }, `${c.b_source_title}: `), c.b_statement))));
  root.append(h("div", { class: "grid g2" }, discCard, confCard));

  const recent = h("div", { class: "card" }, h("h3", {}, "Recently added", h("a", { class: "hint", href: "#/library" }, "Library →")));
  sources.slice(0, 6).forEach((s) => recent.append(h("div", { class: "item click", onclick: () => openSource(s.id) },
    h("div", { class: "row" }, h("span", { class: "title" }, s.title), s.superseded_by ? h("span", { class: "badge dim" }, "superseded") : null, h("span", { class: "right small muted" }, fmtDate(s.doc_date))),
    h("div", { class: "row small muted" }, kindChip(s.kind), s.project ? h("span", { class: "chip" }, s.project) : null, `${s.memories} units`))));
  const rec = h("div", { class: "card" }, h("h3", {}, "Recurring problems"));
  if (!ins.recurring_issues.length) rec.append(h("div", { class: "muted small" }, "No recurring issues detected across documents."));
  ins.recurring_issues.slice(0, 4).forEach((g) => rec.append(h("div", { class: "item" },
    h("div", { class: "row small" }, h("span", { class: "badge bad" }, `${g.occurrences}× seen`), h("span", { class: "muted" }, `${fmtDate(g.first_seen)} → ${fmtDate(g.last_seen)}`)),
    h("div", { class: "title" }, g.items[g.items.length - 1].statement),
    h("div", { class: "row wrap small" }, g.projects.map((p) => h("span", { class: "chip" }, p))))));
  root.append(h("div", { class: "grid g2" }, recent, rec));
  return root;
}

function statCard(value, label, hint, href) {
  const c = h("div", { class: "card stat" + (href ? " click" : ""), style: href ? { cursor: "pointer" } : {} }, h("b", {}, value ?? 0), h("span", {}, label), h("span", { class: "faint small" }, hint));
  if (href) c.addEventListener("click", () => (location.hash = href));
  return c;
}

function emptyLibrary() {
  const seedBtn = h("button", { class: "btn primary" }, "Load sample organization");
  seedBtn.addEventListener("click", async () => {
    seedBtn.disabled = true; seedBtn.textContent = "Ingesting 14 documents…";
    try { const r = await api("/api/demo/seed", { method: "POST" }); toast(`Loaded ${r.ingested} documents`, "ok"); await loadProjects(); await refreshCounts(); route(); }
    catch (e) { toast(e.message, "bad"); seedBtn.disabled = false; seedBtn.textContent = "Load sample organization"; }
  });
  return h("div", { class: "card empty" },
    h("div", { style: { fontSize: "34px" } }, "✦"),
    h("h3", {}, "NOVA's memory is empty"),
    h("p", { class: "muted" }, "Upload documents, reports, meeting transcripts or emails — or load Altair Logistics, a fictional company with 18 months of history, to see discovery, conflicts and memory evolution in action."),
    h("div", { class: "row", style: { justifyContent: "center" } }, seedBtn, h("a", { class: "btn", href: "#/library" }, "Upload documents")));
}

// ------------------------------------------------------------------ ask
async function viewAsk() {
  const convs = await api("/api/conversations");
  const wrap = h("div", { class: "ask" });
  const convList = h("div", { class: "convs" });
  const thread = h("div", { class: "thread" });
  const evidence = h("div", { class: "evidence-panel" }, h("div", { class: "muted small" }, "Sources and their verified quotes appear here."));
  const ta = h("textarea", { placeholder: "Ask a question… (Enter to send, Shift+Enter for a new line)", rows: 2 });
  const projectSel = h("select", {}, h("option", { value: "" }, "All projects"), state.projects.map((p) => h("option", { value: p.project }, p.project)));
  const asOf = h("input", { type: "date", title: "Answer as the organization knew it on this date" });
  const hist = h("input", { type: "checkbox" });
  const modeSel = h("select", {}, h("option", { value: "auto" }, "AI answer"), h("option", { value: "extractive" }, "Extractive (no AI credits)"));
  if (!state.settings?.llm_enabled) modeSel.value = "extractive";
  const sendBtn = h("button", { class: "btn primary" }, "Ask");

  const renderConvs = (items) => {
    convList.innerHTML = "";
    convList.append(h("button", { class: "btn sm", style: { width: "100%", marginBottom: "10px" }, onclick: () => { state.conv = null; thread.innerHTML = ""; thread.append(askIntro()); renderConvs(items); } }, "+ New conversation"));
    items.forEach((c) => convList.append(h("div", { class: "item click" + (c.id === state.conv ? " active" : ""), style: c.id === state.conv ? { background: "var(--panel-2)" } : {}, onclick: () => openConv(c.id) },
      h("div", { class: "ellipsis small" }, c.title), h("div", { class: "faint small" }, `${c.messages / 2 | 0} turns`))));
  };

  const askIntro = () => {
    const ex = ["Why did we choose Postgres over MongoDB for Atlas?", "What is the current API rate limit?", "How did we fix the telemetry gateway timeouts?", "Do contractors need MFA?"];
    return h("div", { class: "empty" }, h("h3", {}, "Ask your organization's memory"),
      h("p", {}, "Answers cite the exact passages they rely on; every quote is verified against the source before it is shown."),
      h("div", { class: "suggest", style: { justifyContent: "center" } }, ex.map((q) => h("button", { onclick: () => send(q) }, q))));
  };

  const showEvidence = (res, focusRef) => {
    evidence.innerHTML = "";
    const cmap = {}; (res.citations || []).forEach((c) => { cmap[c.ref] = c; });
    evidence.append(h("div", { class: "row", style: { marginBottom: "10px" } }, h("b", {}, "Evidence"), h("span", { class: "right small muted" }, `${(res.sources || []).length} passages`)));
    (res.sources || []).forEach((s) => {
      const c = cmap[s.ref];
      const card = h("div", { class: "src-card" + (s.ref === focusRef ? " focus" : ""), id: `src-${s.ref}` },
        h("div", { class: "row small" }, h("span", { class: "cite", style: { cursor: "default" } }, s.ref.slice(1)), h("b", { class: "ellipsis" }, s.title)),
        h("div", { class: "row wrap small muted", style: { marginTop: "4px" } }, kindChip(s.kind), s.project ? h("span", { class: "chip" }, s.project) : null, fmtDate(s.date),
          s.superseded ? h("span", { class: "badge warn" }, "superseded") : null, s.cited ? h("span", { class: "badge ok" }, "cited") : h("span", { class: "badge dim" }, "context")),
        highlight(s.text, c?.quote),
        c ? h("div", { class: "small", style: { marginTop: "6px", color: c.verified ? "var(--ok)" : "var(--warn)" } }, c.verified ? `✓ quote verified (${pct(c.support)} match)` : `⚠ quote not found in source (${pct(c.support)})`) : null,
        h("a", { class: "small", href: "#", onclick: (e) => { e.preventDefault(); openSource(s.source_id); } }, "Open source →"));
      evidence.append(card);
    });
    if (res.memories?.length) {
      evidence.append(h("div", { class: "hr" }), h("b", {}, "Related knowledge units"));
      res.memories.slice(0, 4).forEach((m) => evidence.append(h("div", { class: "item" }, h("div", { class: "row small" }, typeTag(m.type), m.status === "superseded" ? h("span", { class: "badge warn" }, "superseded") : null), h("div", { class: "small" }, m.statement), h("div", { class: "faint small" }, m.source_title))));
    }
    if (focusRef) $(`#src-${focusRef}`, evidence)?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  const renderAnswer = (res) => {
    const citeState = {}; (res.citations || []).forEach((c) => { citeState[c.ref] = c.verified; });
    const bubble = h("div", { class: "bubble" }, renderMarkdown(res.answer, (ref) => showEvidence(res, ref), citeState));
    const method = { llm: h("span", { class: "badge" }, "AI · grounded"), extractive: h("span", { class: "badge dim" }, "extractive · no AI"), abstain: h("span", { class: "badge warn" }, "not in memory") }[res.method] || null;
    const meta = h("div", { class: "meta small muted" }, method,
      res.method !== "abstain" ? h("span", { class: "gmeter", title: "Share of verified quotes and cited claims" }, "grounding", h("i", {}, h("b", { style: { width: pct(res.grounding), background: res.grounding >= 0.7 ? "var(--ok)" : res.grounding >= 0.4 ? "var(--warn)" : "var(--bad)" } })), pct(res.grounding)) : null,
      res.confidence && res.method === "llm" ? h("span", {}, `confidence: ${res.confidence}`) : null,
      res.insufficient && res.method === "llm" ? h("span", { class: "badge warn" }, "partial answer") : null,
      res.llm ? h("span", {}, res.llm.cached ? "cached · 0 credits" : `${res.llm.tokens} tokens · ${credits(res.llm.cost)} credits`) : null,
      h("span", {}, `${res.latency_ms} ms`),
      res.retrieval?.expanded_with ? h("span", { title: "Follow-up resolved using the previous question" }, "↳ follow-up context applied") : null);
    const box = h("div", { class: "msg bot" }, bubble, meta);
    if (res.notice) box.append(h("div", { class: "small", style: { color: "var(--warn)", marginTop: "6px" } }, res.notice));
    if (res.forgotten?.length) {
      const f = h("div", { class: "forgot" }, h("div", { class: "label" }, "✦ You may have forgotten"));
      res.forgotten.forEach((d) => f.append(h("div", { style: { marginTop: "8px" } }, h("div", { class: "row small" }, typeTag(d.target.type), h("span", { class: "muted" }, `${d.target.source_title} · ${fmtDate(d.target.date)}`)), h("div", {}, d.target.statement), h("div", { class: "small muted" }, d.explanation))));
      box.append(f);
    }
    if (res.follow_ups?.length) box.append(h("div", { class: "suggest", style: { marginTop: "10px" } }, res.follow_ups.map((q) => h("button", { onclick: () => send(q) }, q))));
    return box;
  };

  async function send(q) {
    q = (q ?? ta.value).trim(); if (!q) return;
    ta.value = ""; sendBtn.disabled = true;
    if (thread.querySelector(".empty")) thread.innerHTML = "";
    thread.append(h("div", { class: "msg user" }, q));
    const pending = h("div", { class: "msg bot" }, h("div", { class: "bubble row muted" }, h("span", { class: "spinner" }), "Searching memory and verifying sources…"));
    thread.append(pending); thread.scrollTop = thread.scrollHeight;
    try {
      const res = await api("/api/ask", { method: "POST", body: { question: q, conversation_id: state.conv, mode: modeSel.value, project: projectSel.value, as_of: asOf.value, include_history: hist.checked } });
      state.conv = res.conversation_id;
      pending.replaceWith(renderAnswer(res));
      showEvidence(res);
      renderConvs(await api("/api/conversations"));
      refreshStatus();
    } catch (e) {
      pending.replaceWith(h("div", { class: "msg bot" }, h("div", { class: "bubble", style: { color: "var(--bad)" } }, e.message)));
    }
    sendBtn.disabled = false; thread.scrollTop = thread.scrollHeight; ta.focus();
  }

  async function openConv(id) {
    state.conv = id;
    const c = await api(`/api/conversations/${id}`);
    thread.innerHTML = "";
    let last = null;
    c.messages.forEach((m) => { if (m.role === "user") thread.append(h("div", { class: "msg user" }, m.content)); else { thread.append(renderAnswer(m.payload)); last = m.payload; } });
    if (last) showEvidence(last);
    renderConvs(convs);
  }

  sendBtn.addEventListener("click", () => send());
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  renderConvs(convs);
  thread.append(askIntro());
  const composer = h("div", { class: "composer" },
    h("div", { class: "scope" }, "Scope:", projectSel, h("span", {}, "as of"), asOf, h("label", { class: "row" }, hist, "include superseded versions"), h("span", { class: "right" }), modeSel),
    h("div", { class: "row" }, ta, sendBtn));
  wrap.append(convList, h("div", { class: "chat" }, thread, composer), evidence);
  const pendingQ = sessionStorage.getItem("nova.pending") || new URLSearchParams(location.hash.split("?")[1] || "").get("q");
  if (pendingQ) { sessionStorage.removeItem("nova.pending"); setTimeout(() => send(pendingQ), 50); }
  return wrap;
}

// ------------------------------------------------------------------ discover
async function viewDiscover() {
  const [items, ins] = await Promise.all([api("/api/discoveries"), api("/api/insights")]);
  const root = h("div", { class: "grid", style: { gridTemplateColumns: "minmax(0, 1fr) 340px", alignItems: "start" } });
  const main = h("div", { class: "col", style: { gap: "16px" } });
  const radarText = h("textarea", { style: { width: "100%" }, placeholder: "Describe what you're working on or a problem you're facing. NOVA searches every past project for solutions, decisions and lessons you may have forgotten.\n\ne.g. Our tablet app loses edits made offline when workers reconnect." });
  const radarProject = h("select", {}, h("option", { value: "" }, "Current project (optional)"), state.projects.map((p) => h("option", { value: p.project }, p.project)));
  const radarOut = h("div", {});
  const radarBtn = h("button", { class: "btn primary" }, icon("discover", 15), "Scan memory");
  radarBtn.addEventListener("click", async () => {
    if (radarText.value.trim().length < 10) return toast("Describe the situation in a sentence or two", "bad");
    radarBtn.disabled = true; radarOut.innerHTML = ""; radarOut.append(loading());
    try {
      const res = await api("/api/radar", { method: "POST", body: { text: radarText.value, project: radarProject.value } });
      radarOut.innerHTML = "";
      if (!res.length) radarOut.append(h("div", { class: "muted small", style: { padding: "10px 0" } }, "No sufficiently similar historical knowledge found. NOVA stays silent rather than guess."));
      res.forEach((r) => radarOut.append(discoveryCard({ id: r.id, kind: r.kind, score: r.score, signals: { ...r.signals, via_issue: r.via_issue }, explanation: r.explanation, status: "new",
        trigger_text: radarText.value, t_type: r.target.type, t_statement: r.target.statement, t_evidence: r.target.evidence, t_rationale: r.target.rationale, t_source_title: r.target.source_title, t_source_id: r.target.source_id, t_project: r.target.project, t_doc_date: r.target.date })));
      refreshCounts();
    } catch (e) { radarOut.innerHTML = ""; toast(e.message, "bad"); }
    radarBtn.disabled = false;
  });
  main.append(h("div", { class: "card" }, h("h3", {}, icon("discover", 16), "Knowledge radar", h("span", { class: "hint" }, "local · no AI credits")), radarText, h("div", { class: "row", style: { marginTop: "10px" } }, radarProject, h("span", { class: "right" }), radarBtn), radarOut));

  const filter = h("div", { class: "tabs" });
  const feed = h("div", {});
  const renderFeed = (status) => {
    feed.innerHTML = "";
    const list = items.filter((d) => (status === "all" ? true : d.status === status));
    if (!list.length) feed.append(h("div", { class: "empty" }, h("h3", {}, "Nothing here"), h("div", {}, "New discoveries are generated whenever ingested documents echo older knowledge.")));
    list.forEach((d) => feed.append(discoveryCard(d)));
  };
  ["new", "useful", "all"].forEach((s, i) => {
    const b = h("button", { class: i === 0 ? "active" : "" }, { new: "New", useful: "Marked useful", all: "All" }[s] + ` (${items.filter((d) => s === "all" || d.status === s).length})`);
    b.addEventListener("click", () => { filter.querySelectorAll("button").forEach((x) => x.classList.remove("active")); b.classList.add("active"); renderFeed(s); });
    filter.append(b);
  });
  main.append(h("div", {}, h("h3", { style: { margin: "6px 0 10px" } }, "Discovered connections"), filter, feed));
  renderFeed("new");

  const side = h("div", { class: "col", style: { gap: "16px" } });
  const rec = h("div", { class: "card" }, h("h3", {}, "Recurring problems"));
  if (!ins.recurring_issues.length) rec.append(h("div", { class: "muted small" }, "None detected."));
  ins.recurring_issues.forEach((g) => {
    const it = h("div", { class: "item" }, h("div", { class: "row small" }, h("span", { class: "badge bad" }, `${g.occurrences} sources`), h("span", { class: "muted" }, g.theme)));
    g.items.forEach((m) => it.append(h("div", { class: "small" }, h("span", { class: "faint" }, `${fmtDate(m.date)} · ${m.project || "—"}: `), m.statement)));
    rec.append(it);
  });
  const dormant = h("div", { class: "card" }, h("h3", {}, "Dormant knowledge", h("span", { class: "hint" }, "valuable, never used")));
  if (!ins.dormant.length) dormant.append(h("div", { class: "muted small" }, "Nothing dormant — or memory is still young."));
  ins.dormant.forEach((m) => dormant.append(h("div", { class: "item click", onclick: () => openSource(m.source_id) }, h("div", { class: "row small" }, typeTag(m.type), h("span", { class: "faint right" }, fmtDate(m.mem_date || m.doc_date))), h("div", { class: "small" }, m.statement), h("div", { class: "faint small" }, m.source_title))));
  side.append(h("div", { class: "card small muted" }, h("h3", {}, "How discovery works"),
    "Every new issue or decision is compared with older knowledge from all projects using five explainable signals — semantic similarity, distinctive shared terms, shared systems/people, whether the record actually helps (a fix for a problem, a precedent for a decision) and how forgotten it is. When it matches a similar past issue, NOVA follows it to the fix recorded alongside. Weak matches are suppressed."), rec, dormant);
  root.append(main, side);
  return root;
}

function discoveryCard(d) {
  const sig = d.signals || {};
  const kindLabel = { past_solution: "Past solution", lesson: "Lesson learned", past_decision: "Precedent decision", recurring_issue: "Recurring issue" }[d.kind] || d.kind;
  const card = h("div", { class: "disc" });
  const ring = h("div", { class: "score-ring", style: { "--p": Math.round(Math.min(1, d.score) * 100) } }, Math.round(Math.min(1, d.score) * 100));
  card.append(h("div", { class: "head" }, ring, h("div", {}, h("b", {}, kindLabel), h("div", { class: "small muted" }, sig.age_days ? `${sig.age_days} days older` : "", sig.cross_project ? " · from another project" : "")),
    h("span", { class: "right" }), d.status !== "new" ? h("span", { class: `badge ${d.status === "useful" ? "ok" : "dim"}` }, d.status) : null));
  const now = h("div", { class: "side" }, h("div", { class: "label" }, d.g_statement ? `Now · ${d.g_source_title || ""}` : "Now · your description"),
    d.g_statement ? h("div", {}, typeTag(d.g_type), h("div", { style: { marginTop: "4px" } }, d.g_statement)) : h("div", {}, d.trigger_text),
    d.g_evidence ? h("blockquote", { class: "evidence" }, d.g_evidence) : null);
  const past = h("div", { class: "side past" }, h("div", { class: "label" }, `Remembered · ${d.t_source_title} · ${fmtDate(d.t_doc_date || d.t_date)}`),
    h("div", {}, typeTag(d.t_type), d.t_project ? h("span", { class: "chip", style: { marginLeft: "6px" } }, d.t_project) : null),
    h("div", { style: { marginTop: "4px", fontWeight: 550 } }, d.t_statement),
    d.t_rationale ? h("div", { class: "small muted" }, `Why: ${d.t_rationale}`) : null,
    h("blockquote", { class: "evidence hl" }, d.t_evidence),
    sig.via_issue ? h("div", { class: "small muted", style: { marginTop: "6px" } }, "Matched through the similar past issue: ", h("i", {}, `“${sig.via_issue.evidence}”`)) : null);
  const arrow = h("div", { class: "arrow" }, icon("arrow", 20));
  card.append(h("div", { class: "pair" }, now, arrow, past));
  card.append(h("div", { class: "why" }, d.explanation));
  const sigs = [["semantic", sig.semantic], ["terms", sig.lexical], ["entities", sig.entities], ["helps", sig.fit], ["forgotten", sig.forgotten]];
  card.append(h("div", { class: "signals" }, sigs.map(([k, v]) => h("div", { class: "signal" }, h("span", {}, k), h("div", { class: "bar" }, h("i", { style: { width: pct(v) } })), h("div", { class: "small" }, pct(v))))));
  const shared = [...(sig.shared_entities || []), ...(sig.shared_terms || [])].slice(0, 8);
  const aiBox = h("div", {});
  if (d.ai_explanation) aiBox.append(aiExplain(d.ai_explanation));
  card.append(aiBox);
  const foot = h("div", { class: "foot" }, shared.map((s) => h("span", { class: "chip" }, s)), h("span", { class: "right" }));
  if (d.id) {
    const explainBtn = h("button", { class: "btn sm" }, icon("spark", 13), "Explain with AI");
    if (!state.settings?.llm_enabled) { explainBtn.disabled = true; explainBtn.title = "Configure an AI provider to enable"; }
    explainBtn.addEventListener("click", async () => {
      explainBtn.disabled = true; explainBtn.textContent = "Thinking…";
      try { const r = await api(`/api/discoveries/${d.id}/explain`, { method: "POST" }); aiBox.innerHTML = ""; aiBox.append(aiExplain(r)); refreshStatus(); explainBtn.remove(); }
      catch (e) { toast(e.message, "bad"); explainBtn.disabled = false; explainBtn.textContent = "Explain with AI"; }
    });
    const fb = (status) => async () => { await api(`/api/discoveries/${d.id}/feedback`, { method: "POST", body: { status } }); toast(status === "useful" ? "Marked useful — thanks" : "Dismissed", "ok"); d.status = status; card.style.opacity = status === "dismissed" ? 0.45 : 1; refreshCounts(); };
    foot.append(d.ai_explanation ? null : explainBtn, h("button", { class: "btn sm", onclick: () => openSource(d.t_source_id) }, "Open source"),
      h("button", { class: "btn sm", onclick: fb("useful") }, "👍 Useful"), h("button", { class: "btn sm ghost", onclick: fb("dismissed") }, "Dismiss"));
  } else foot.append(h("button", { class: "btn sm", onclick: () => openSource(d.t_source_id) }, "Open source"));
  card.append(foot);
  return card;
}
const aiExplain = (r) => h("div", { class: "ai-box" }, h("div", {}, h("b", {}, "Why it matters: "), r.why_relevant), h("div", { style: { marginTop: "4px" } }, h("b", {}, "How to apply: "), r.how_to_apply), r.caveats ? h("div", { class: "small muted", style: { marginTop: "4px" } }, `Caveat: ${r.caveats}`) : null);

// ------------------------------------------------------------------ memory
async function viewMemory() {
  const tab = new URLSearchParams(location.hash.split("?")[1] || "").get("tab") || "decisions";
  const root = h("div", {});
  const tabs = h("div", { class: "tabs" });
  const body = h("div", {});
  const projectSel = h("select", {}, h("option", { value: "" }, "All projects"), state.projects.map((p) => h("option", { value: p.project }, p.project)));
  const T = { decisions: "Decision log", timeline: "Timeline", conflicts: "Conflicts", units: "All knowledge units", brief: "Project brief" };
  const show = async (id) => {
    tabs.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.id === id));
    body.innerHTML = ""; body.append(loading());
    const el = await MEMTABS[id](projectSel.value);
    body.innerHTML = ""; body.append(el);
  };
  Object.entries(T).forEach(([id, label]) => tabs.append(h("button", { "data-id": id, onclick: () => show(id) }, label)));
  tabs.append(h("span", { class: "right" }), projectSel);
  projectSel.addEventListener("change", () => show(tabs.querySelector("button.active")?.dataset.id || "decisions"));
  root.append(tabs, body);
  show(tab);
  return root;
}

const MEMTABS = {
  async decisions(project) {
    const list = await api(`/api/decisions?project=${encodeURIComponent(project)}`);
    if (!list.length) return h("div", { class: "empty" }, "No decisions recorded yet.");
    const wrap = h("div", { class: "col", style: { gap: "12px" } });
    list.forEach((d) => {
      const rel = d.links.map((l) => h("span", { class: `badge ${l.relation === "contradicts" ? "warn" : "dim"}` }, l.relation === "supersedes" ? (l.direction === "out" ? "supersedes earlier" : "superseded") : l.relation));
      wrap.append(h("div", { class: "card", style: d.status !== "current" ? { opacity: 0.6 } : {} },
        h("div", { class: "row small" }, typeTag("decision"), d.project ? h("span", { class: "chip" }, d.project) : null, h("span", { class: "muted" }, fmtDate(d.date)), rel, d.status !== "current" ? h("span", { class: "badge warn" }, "superseded") : null,
          h("a", { class: "right small", href: "#", onclick: (e) => { e.preventDefault(); openSource(d.source_id); } }, d.source_title)),
        h("div", { style: { fontSize: "15px", fontWeight: 550, margin: "8px 0 4px" } }, d.statement),
        d.rationale ? h("div", {}, h("span", { class: "muted" }, "Reasoning: "), d.rationale) : h("div", { class: "faint small" }, "No explicit reasoning recorded — a gap worth filling."),
        h("blockquote", { class: "evidence" }, d.evidence),
        d.authors ? h("div", { class: "faint small", style: { marginTop: "6px" } }, `People involved: ${d.authors}`) : null));
    });
    return wrap;
  },
  async timeline(project) {
    const ev = await api(`/api/timeline?project=${encodeURIComponent(project)}`);
    if (!ev.length) return h("div", { class: "empty" }, "No dated events yet.");
    const tl = h("div", { class: "tl card" });
    let month = "";
    ev.forEach((e) => {
      const m = (e.d || "").slice(0, 7);
      if (m !== month) { month = m; tl.append(h("div", { class: "month" }, m ? new Date(m + "-01T00:00:00").toLocaleDateString(undefined, { month: "long", year: "numeric" }) : "Undated")); }
      tl.append(h("div", { class: `ev t-${e.type} ${e.status}` }, h("div", { class: "row small" }, typeTag(e.type), e.project ? h("span", { class: "chip" }, e.project) : null, h("span", { class: "faint" }, fmtDate(e.d)), h("a", { class: "right small", href: "#", onclick: (x) => { x.preventDefault(); openSource(e.source_id); } }, e.source_title)), h("div", { class: "txt" }, e.title)));
    });
    return tl;
  },
  async conflicts() {
    const list = await api("/api/conflicts");
    if (!list.length) return h("div", { class: "empty" }, h("h3", {}, "No contradictions found"), "NOVA checks every new document against current knowledge for conflicting values, retractions and incompatible choices.");
    const wrap = h("div", { class: "col", style: { gap: "12px" } });
    list.forEach((c) => {
      const aNewer = c.detail.newer_memory === c.a_id;
      const side = (p, newer) => h("div", { class: "side", style: { padding: "12px" } }, h("div", { class: "row small" }, h("b", {}, c[`${p}_source_title`]), newer ? h("span", { class: "badge ok" }, "newer") : h("span", { class: "badge dim" }, "older")),
        h("div", { class: "small muted" }, fmtDate(c[`${p}_date`])), h("div", { style: { marginTop: "4px" } }, c[`${p}_statement`]), h("blockquote", { class: "evidence" }, c[`${p}_evidence`]));
      const aiBox = h("div", {});
      if (c.detail.ai) aiBox.append(verdictBox(c.detail.ai));
      const verifyBtn = h("button", { class: "btn sm" }, icon("spark", 13), "Verify with AI");
      if (!state.settings?.llm_enabled) verifyBtn.disabled = true;
      verifyBtn.addEventListener("click", async () => { verifyBtn.disabled = true; try { const r = await api(`/api/conflicts/${c.id}/verify`, { method: "POST" }); aiBox.innerHTML = ""; aiBox.append(verdictBox(r)); refreshStatus(); } catch (e) { toast(e.message, "bad"); verifyBtn.disabled = false; } });
      const res = (status) => async () => { await api(`/api/conflicts/${c.id}/resolve`, { method: "POST", body: { status } }); toast(status === "confirmed" ? "Confirmed — newer statement is authoritative" : "Dismissed", "ok"); refreshCounts(); show(); };
      const card = h("div", { class: "disc" }, h("div", { class: "head" }, h("span", { class: "badge warn" }, c.detail.rule), h("b", {}, c.detail.reason), h("span", { class: "right small muted" }, c.status)),
        h("div", { class: "pair" }, side("a", aNewer), h("div", { class: "arrow", style: { color: "var(--warn)" } }, "≠"), side("b", !aNewer)), aiBox,
        h("div", { class: "foot" }, (c.detail.context || []).map((x) => h("span", { class: "chip" }, x)), h("span", { class: "right" }), c.detail.ai ? null : verifyBtn,
          h("button", { class: "btn sm", onclick: res("confirmed") }, "Confirm conflict"), h("button", { class: "btn sm ghost", onclick: res("dismissed") }, "Not a conflict")));
      const show = () => { card.style.opacity = 0.5; };
      wrap.append(card);
    });
    return wrap;
  },
  async units(project) {
    const typeSel = h("select", {}, h("option", { value: "" }, "All types"), ["decision", "issue", "solution", "lesson", "action", "event", "fact"].map((t) => h("option", { value: t }, t)));
    const q = h("input", { placeholder: "Semantic search across knowledge units…", style: { flex: 1 } });
    const out = h("div", {});
    const load = async () => {
      out.innerHTML = ""; out.append(loading());
      const rows = await api(`/api/memories?type=${typeSel.value}&project=${encodeURIComponent(project)}&q=${encodeURIComponent(q.value)}&limit=150`);
      out.innerHTML = "";
      if (!rows.length) { out.append(h("div", { class: "empty" }, "No matching units.")); return; }
      const tbl = h("table", { class: "tbl" }, h("tr", {}, h("th", {}, "Type"), h("th", {}, "Statement"), h("th", {}, "Source"), h("th", {}, "Status")));
      rows.forEach((m) => tbl.append(h("tr", { class: "click", onclick: () => openSource(m.source_id) }, h("td", {}, typeTag(m.type)), h("td", {}, m.statement, m.rationale ? h("div", { class: "small muted" }, `Why: ${m.rationale}`) : null),
        h("td", { class: "small muted" }, m.source_title, h("div", { class: "faint" }, fmtDate(m.mem_date))), h("td", {}, h("span", { class: `badge ${m.status === "current" ? "ok" : "warn"}` }, m.status)))));
      out.append(h("div", { class: "card", style: { padding: "6px 10px" } }, tbl));
    };
    typeSel.addEventListener("change", load);
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") load(); });
    load();
    return h("div", {}, h("div", { class: "row", style: { marginBottom: "12px" } }, typeSel, q, h("button", { class: "btn", onclick: load }, "Search")), out);
  },
  async brief(project) {
    if (!project) {
      const wrap = h("div", { class: "grid g3" });
      state.projects.forEach((p) => wrap.append(h("div", { class: "card click", style: { cursor: "pointer" }, onclick: () => { const sel = document.querySelector(".tabs select"); sel.value = p.project; sel.dispatchEvent(new Event("change")); } },
        h("b", {}, p.project), h("div", { class: "small muted" }, `${p.n} sources · ${fmtDate(p.first)} → ${fmtDate(p.last)}`))));
      return h("div", {}, h("p", { class: "muted" }, "Pick a project for its memory brief."), wrap);
    }
    const b = await api(`/api/projects/${encodeURIComponent(project)}/brief`);
    const wrap = h("div", { class: "col", style: { gap: "14px" } });
    const aiArea = h("div", {});
    const aiBtn = h("button", { class: "btn primary" }, icon("spark", 14), "Generate AI brief");
    if (!state.settings?.llm_enabled) aiBtn.disabled = true;
    aiBtn.addEventListener("click", async () => {
      aiBtn.disabled = true; aiArea.innerHTML = ""; aiArea.append(loading());
      try {
        const r = await api(`/api/projects/${encodeURIComponent(project)}/brief?ai=true`);
        aiArea.innerHTML = "";
        if (!r.ai) { aiArea.append(h("div", { class: "muted" }, r.ai_error || "AI brief unavailable")); return; }
        const list = (title, items) => items?.length ? h("div", {}, h("b", {}, title), h("ul", {}, items.map((x) => h("li", {}, x)))) : null;
        aiArea.append(h("div", { class: "card" }, h("h3", {}, icon("spark", 14), `AI brief — ${project}`), h("p", {}, r.ai.overview || ""), list("Key decisions", r.ai.key_decisions), list("Open risks", r.ai.open_risks), list("Lessons", r.ai.lessons),
          h("div", { class: "faint small" }, "Bracketed [M#] ids reference the knowledge units listed below.")));
        refreshStatus();
      } catch (e) { aiArea.innerHTML = ""; toast(e.message, "bad"); }
      aiBtn.disabled = false;
    });
    wrap.append(h("div", { class: "row" }, h("h3", { style: { margin: 0 } }, `${project} — ${b.units} current knowledge units`), h("span", { class: "right" }), aiBtn), aiArea);
    const grid = h("div", { class: "grid g2" });
    for (const [t, items] of Object.entries(b.structured)) {
      const c = h("div", { class: "card" }, h("h3", {}, typeTag(t), h("span", { class: "hint" }, items.length)));
      if (!items.length) c.append(h("div", { class: "faint small" }, "none"));
      items.forEach((m) => c.append(h("div", { class: "item" }, h("div", { class: "small" }, h("span", { class: "faint" }, `[M${m.id}] ${fmtDate(m.d)} · `), m.statement))));
      grid.append(c);
    }
    wrap.append(grid);
    return wrap;
  },
};
const verdictBox = (r) => h("div", { class: "ai-box" }, h("b", {}, `AI verdict: ${r.verdict}`), r.which_is_current && r.which_is_current !== "unknown" ? ` · current: ${r.which_is_current === "A" ? "first" : "second"} statement` : "", h("div", { style: { marginTop: "4px" } }, r.explanation));

// ------------------------------------------------------------------ library
async function viewLibrary() {
  const sources = await api("/api/sources");
  const root = h("div", { class: "grid", style: { gridTemplateColumns: "minmax(0, 1fr) 380px", alignItems: "start" } });
  const listCard = h("div", { class: "card", style: { padding: "8px 12px" } });
  const filterQ = h("input", { placeholder: "Filter by title, project…" });
  const kindSel = h("select", {}, h("option", { value: "" }, "All types"), ["document", "meeting", "email", "report", "incident", "note"].map((k) => h("option", { value: k }, k)));
  const renderList = () => {
    listCard.innerHTML = "";
    const rows = sources.filter((s) => (!kindSel.value || s.kind === kindSel.value) && (!filterQ.value || (s.title + s.project + s.summary).toLowerCase().includes(filterQ.value.toLowerCase())));
    if (!rows.length) { listCard.append(sources.length ? h("div", { class: "empty" }, "No matches.") : emptyLibrary()); return; }
    const tbl = h("table", { class: "tbl" }, h("tr", {}, h("th", {}, "Source"), h("th", {}, "Type"), h("th", {}, "Project"), h("th", {}, "Date"), h("th", {}, "Units"), h("th", {}, "")));
    rows.forEach((s) => tbl.append(h("tr", { class: "click", onclick: () => openSource(s.id) },
      h("td", {}, h("div", { style: { fontWeight: 550 } }, s.title), h("div", { class: "small muted", style: { maxWidth: "520px" } }, s.summary)),
      h("td", {}, kindChip(s.kind)), h("td", { class: "small" }, s.project || "—"), h("td", { class: "small muted" }, fmtDate(s.doc_date)), h("td", { class: "small" }, s.memories),
      h("td", {}, h("div", { class: "row wrap" }, s.version > 1 ? h("span", { class: "badge" }, `v${s.version}`) : null, s.superseded_by ? h("span", { class: "badge warn" }, "superseded") : null,
        s.visibility !== "all" ? h("span", { class: "badge dim" }, `🔒 ${s.visibility}`) : null, s.extraction === "llm" ? h("span", { class: "badge ok", title: "Knowledge units extracted by AI and verified" }, "AI") : null)))));
    listCard.append(tbl);
  };
  filterQ.addEventListener("input", renderList); kindSel.addEventListener("change", renderList);
  renderList();

  // ---- ingest panel
  const meta = {
    project: h("input", { placeholder: "Project (optional)", list: "projects-dl" }),
    kind: h("select", {}, h("option", { value: "" }, "Auto-detect type"), ["document", "meeting", "email", "report", "incident", "note"].map((k) => h("option", { value: k }, k))),
    doc_date: h("input", { type: "date" }),
    visibility: h("select", {}, h("option", { value: "all" }, "Everyone"), h("option", { value: "team" }, "Team leads +"), h("option", { value: "leadership" }, "Leadership only")),
  };
  const useLlm = h("input", { type: "checkbox" });
  useLlm.checked = !!(state.settings?.llm_enabled && state.settings?.llm_extraction);
  if (!state.settings?.llm_enabled) useLlm.disabled = true;
  const dl = h("datalist", { id: "projects-dl" }, state.projects.map((p) => h("option", { value: p.project })));
  const results = h("div", { class: "col", style: { marginTop: "10px" } });
  const fileIn = h("input", { type: "file", multiple: true, style: { display: "none" }, accept: (state.settings?.supported_extensions || []).join(",") });
  const drop = h("div", { class: "drop" }, icon("upload", 26), h("div", { style: { marginTop: "6px", fontWeight: 550 } }, "Drop files or click to upload"), h("div", { class: "small" }, "PDF, DOCX, TXT, MD, HTML, CSV, JSON, VTT/SRT transcripts, emails"));
  drop.addEventListener("click", () => fileIn.click());
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload(e.dataTransfer.files); });
  fileIn.addEventListener("change", () => upload(fileIn.files));

  const showResult = (r) => results.prepend(h("div", { class: "card", style: { padding: "10px 12px" } }, r.error ? h("div", { style: { color: "var(--bad)" } }, `${r.filename || r.title}: ${r.error}`) :
    h("div", { class: "small" }, h("b", {}, r.title), r.duplicate ? h("span", { class: "muted" }, " — already in memory") : h("div", { class: "muted" },
      `${r.chunks} chunks · ${r.memories} units (${r.extraction}) · ${r.entities} entities · ${r.elapsed_ms} ms`, r.version > 1 ? ` · v${r.version} replaces #${r.replaces}` : "",
      r.conflicts ? h("div", { style: { color: "var(--warn)" } }, `⚠ ${r.conflicts} conflict(s) with existing knowledge`) : null,
      r.discoveries ? h("div", { style: { color: "var(--accent-2)" } }, `✦ ${r.discoveries} forgotten connection(s) discovered`) : null))));
  async function upload(files) {
    if (!files?.length) return;
    const fd = new FormData();
    [...files].forEach((f) => fd.append("files", f));
    Object.entries(meta).forEach(([k, el]) => fd.append(k, el.value));
    fd.append("use_llm", useLlm.checked ? "true" : "false");
    drop.classList.add("over"); drop.querySelector("div").textContent = `Ingesting ${files.length} file(s)…`;
    try { const r = await api("/api/sources/upload", { method: "POST", body: fd }); r.results.forEach(showResult); await afterIngest(); }
    catch (e) { toast(e.message, "bad"); }
    drop.classList.remove("over"); drop.querySelector("div").textContent = "Drop files or click to upload";
  }
  const pasteTitle = h("input", { placeholder: "Title" });
  const pasteText = h("textarea", { placeholder: "Paste meeting notes, an email thread, a decision…", rows: 6 });
  const pasteBtn = h("button", { class: "btn primary" }, "Add to memory");
  pasteBtn.addEventListener("click", async () => {
    if (!pasteText.value.trim()) return toast("Nothing to add", "bad");
    pasteBtn.disabled = true;
    try {
      const r = await api("/api/sources/text", { method: "POST", body: { content: pasteText.value, title: pasteTitle.value, project: meta.project.value, kind: meta.kind.value, doc_date: meta.doc_date.value, visibility: meta.visibility.value, use_llm: useLlm.checked } });
      showResult(r); pasteText.value = ""; pasteTitle.value = ""; await afterIngest();
    } catch (e) { toast(e.message, "bad"); }
    pasteBtn.disabled = false;
  });
  async function afterIngest() {
    await loadProjects(); refreshCounts(); refreshStatus();
    const fresh = await api("/api/sources"); sources.length = 0; sources.push(...fresh); renderList();
  }
  const side = h("div", { class: "col", style: { gap: "14px" } },
    h("div", { class: "card" }, h("h3", {}, "Add knowledge"), drop, fileIn, h("div", { class: "hr" }),
      h("div", { class: "grid g2", style: { gap: "8px" } }, meta.project, meta.kind, meta.doc_date, meta.visibility), dl,
      h("label", { class: "row small muted", style: { marginTop: "10px" }, title: "One compact AI call per document; every extracted unit must quote the source verbatim" }, useLlm, "AI-assisted extraction (≈0.001 credits/doc)"),
      h("div", { class: "hr" }), h("div", { class: "col" }, pasteTitle, pasteText, pasteBtn)),
    results);
  root.append(h("div", { class: "col" }, h("div", { class: "row" }, filterQ, kindSel, h("span", { class: "right small muted" }, `${sources.length} sources`)), listCard), side);
  return root;
}

async function openSource(id) {
  let s;
  try { s = await api(`/api/sources/${id}`); } catch (e) { return toast(e.message, "bad"); }
  const body = h("div", { class: "col", style: { gap: "14px" } });
  body.append(h("div", { class: "row wrap small" }, kindChip(s.kind), s.project ? h("span", { class: "chip" }, s.project) : null, h("span", { class: "muted" }, fmtDate(s.doc_date)), s.authors ? h("span", { class: "muted" }, `· ${s.authors}`) : null,
    h("span", { class: "badge" }, `v${s.version}`), s.superseded_by ? h("span", { class: "badge warn" }, "superseded") : null, h("span", { class: "badge dim" }, `extraction: ${s.extraction}`)));
  if (s.document) {
    const dl = h("button", { class: "btn sm" }, `Download original (${(s.document.size / 1024).toFixed(1)} KB)`);
    dl.addEventListener("click", () => downloadOriginal(id, s.document.filename).catch((e) => toast(e.message, "bad")));
    body.append(h("div", { class: "row small" }, h("span", { class: "muted" }, `Original file stored in ${s.document.backend === "supabase" ? "Supabase Storage" : "the database"}`), h("span", { class: "right" }), dl));
  }
  if (s.summary) body.append(h("div", { class: "card", style: { padding: "12px 14px" } }, h("span", { class: "muted small" }, "Summary  "), s.summary));
  if (s.versions.length > 1) {
    const v = h("div", { class: "card" }, h("h3", {}, "Version history — memory evolution"));
    const diffArea = h("div", {});
    s.versions.forEach((x, i) => v.append(h("div", { class: "row small item" }, h("b", {}, `v${x.version}`), fmtDate(x.doc_date), x.id === s.id ? h("span", { class: "badge" }, "viewing") : h("a", { href: "#", onclick: (e) => { e.preventDefault(); document.querySelector(".modal-bg")?.remove(); openSource(x.id); } }, "open"),
      x.superseded_by ? h("span", { class: "badge warn" }, "superseded") : h("span", { class: "badge ok" }, "current"),
      i > 0 ? h("button", { class: "btn sm right", onclick: async () => { const d = await api(`/api/sources/${x.id}/diff?against=${s.versions[i - 1].id}`); diffArea.innerHTML = ""; diffArea.append(renderDiff(d)); } }, `Compare v${s.versions[i - 1].version} → v${x.version}`) : null)));
    v.append(diffArea);
    body.append(v);
  }
  const byType = {};
  s.memories.forEach((m) => (byType[m.type] ||= []).push(m));
  const mem = h("div", { class: "card" }, h("h3", {}, `Knowledge units (${s.memories.length})`, h("span", { class: "hint" }, "each backed by a verbatim quote")));
  Object.entries(byType).forEach(([t, items]) => { mem.append(h("div", { style: { margin: "10px 0 4px" } }, typeTag(t))); items.forEach((m) => mem.append(h("div", { class: "item" }, h("div", { class: "row" }, h("span", {}, m.statement), m.status !== "current" ? h("span", { class: "badge warn right" }, m.status) : null), m.rationale ? h("div", { class: "small muted" }, `Why: ${m.rationale}`) : null))); });
  if (!s.memories.length) mem.append(h("div", { class: "faint small" }, "No decisions, issues or lessons detected in this source."));
  body.append(mem);
  if (s.entities.length) body.append(h("div", { class: "card" }, h("h3", {}, "Entities"), h("div", { class: "row wrap" }, s.entities.map((e) => h("span", { class: "chip" }, h("span", { class: `t-${e.type === "person" ? "event" : e.type === "technology" ? "decision" : e.type === "project" ? "solution" : "fact"}` }, "●"), e.name)))));
  body.append(h("details", { class: "card" }, h("summary", { style: { cursor: "pointer" } }, `Full text (${s.chunks.length} chunks)`), h("div", { style: { whiteSpace: "pre-wrap", marginTop: "10px", fontSize: "13px", color: "#c4cde0" } }, s.content)));
  const del = h("button", { class: "btn sm danger" }, "Delete source");
  del.addEventListener("click", async () => { if (!confirm(`Delete “${s.title}” and its knowledge units?`)) return; await api(`/api/sources/${id}`, { method: "DELETE" }); toast("Deleted", "ok"); document.querySelector(".modal-bg")?.remove(); await loadProjects(); refreshCounts(); route(); });
  body.append(h("div", { class: "row" }, h("span", { class: "right" }), del));
  modal(s.title, s.filename || "", body);
}

async function downloadOriginal(id, filename) {
  const r = await fetch(`/api/sources/${id}/file`, { headers: headers() });
  if (!r.ok) throw new Error(`Download failed (HTTP ${r.status})`);
  const url = URL.createObjectURL(await r.blob());
  const a = h("a", { href: url, download: filename || "document" });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function renderDiff(d) {
  const box = h("div", {});
  if (d.changed_memories.length) {
    box.append(h("div", { class: "small muted", style: { margin: "8px 0" } }, "Changed knowledge:"));
    d.changed_memories.forEach((c) => box.append(h("div", { class: "item small" }, h("div", { style: { color: "var(--bad)" } }, `− ${c.old_statement}`), h("div", { style: { color: "var(--ok)" } }, `+ ${c.new_statement}`))));
  }
  const pre = h("div", { class: "diff" });
  d.diff.forEach((l) => pre.append(h("span", { class: l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : "" }, l + "\n")));
  box.append(pre);
  return box;
}

// ------------------------------------------------------------------ graph
async function viewGraph() {
  const g = await api("/api/graph");
  const wrap = h("div", { class: "graph-wrap" });
  const holder = h("div", { style: { position: "relative", minWidth: 0 } });
  const canvas = h("canvas");
  const side = h("div", { class: "graph-side" }, h("div", { class: "muted small" }, "Click a node to see where it appears. Drag to move nodes; scroll to zoom."));
  const COLORS = { person: "#c084fc", project: "#4ade80", technology: "#7c8cff", team: "#fbbf24", org: "#f87171", topic: "#94a3b8" };
  holder.append(canvas, h("div", { class: "legend" }, Object.entries(COLORS).map(([k, c]) => h("span", {}, h("i", { style: { background: c } }), k))));
  wrap.append(holder, side);
  if (!g.nodes.length) { side.innerHTML = ""; side.append(h("div", { class: "empty" }, "No entities yet.")); return wrap; }

  const nodes = g.nodes.map((n, i) => ({ ...n, x: Math.cos(i) * 200 + (Math.random() - 0.5) * 50, y: Math.sin(i) * 200 + (Math.random() - 0.5) * 50, vx: 0, vy: 0, r: 4 + Math.sqrt(n.weight) * 3 }));
  const idx = new Map(nodes.map((n) => [n.id, n]));
  // dense graphs: keep only repeated co-occurrences so structure stays readable
  const minW = g.edges.length > 160 ? 2 : 1;
  const edges = g.edges.filter((e) => e.weight >= minW).map((e) => ({ a: idx.get(e.source), b: idx.get(e.target), w: e.weight })).filter((e) => e.a && e.b);
  // hide entities left without any visible connection
  const linked = new Set(edges.flatMap((e) => [e.a, e.b]));
  for (let i = nodes.length - 1; i >= 0; i--) if (!linked.has(nodes[i]) && nodes.length > 12) nodes.splice(i, 1);
  let view = { x: 0, y: 0, k: 1 }, selected = null, drag = null, hover = null, alpha = 1;
  const ctx = canvas.getContext("2d");
  const size = () => { const r = holder.getBoundingClientRect(); canvas.width = r.width * devicePixelRatio; canvas.height = r.height * devicePixelRatio; };
  const neighbours = (n) => new Set(edges.filter((e) => e.a === n || e.b === n).flatMap((e) => [e.a, e.b]));
  function tick() {
    if (alpha > 0.005) {
      for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i], b = nodes[j]; let dx = b.x - a.x, dy = b.y - a.y; const d2 = dx * dx + dy * dy + 0.01; const f = 5200 / d2 * alpha; const d = Math.sqrt(d2);
        dx /= d; dy /= d; a.vx -= dx * f; a.vy -= dy * f; b.vx += dx * f; b.vy += dy * f;
      }
      for (const e of edges) { const dx = e.b.x - e.a.x, dy = e.b.y - e.a.y; const d = Math.sqrt(dx * dx + dy * dy) || 1; const f = (d - 120) * 0.006 * Math.min(3, e.w) * alpha; e.a.vx += dx / d * f; e.a.vy += dy / d * f; e.b.vx -= dx / d * f; e.b.vy -= dy / d * f; }
      for (const n of nodes) { if (n === drag) continue; n.vx -= n.x * 0.012 * alpha; n.vy -= n.y * 0.012 * alpha; n.x += n.vx; n.y += n.vy; n.vx *= 0.82; n.vy *= 0.82; }
      alpha *= 0.992;
    }
    draw(); if (document.body.contains(canvas)) requestAnimationFrame(tick);
  }
  function draw() {
    const W = canvas.width, H = canvas.height, dpr = devicePixelRatio;
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, W, H);
    ctx.setTransform(view.k * dpr, 0, 0, view.k * dpr, W / 2 + view.x * dpr, H / 2 + view.y * dpr);
    const focus = selected || hover; const nb = focus ? neighbours(focus) : null;
    for (const e of edges) { const on = !nb || (nb.has(e.a) && nb.has(e.b) && (e.a === focus || e.b === focus)); ctx.strokeStyle = on ? `rgba(124,140,255,${Math.min(0.75, 0.15 + e.w * 0.12)})` : "rgba(80,90,120,.06)"; ctx.lineWidth = Math.min(4, 0.6 + e.w * 0.5) / view.k; ctx.beginPath(); ctx.moveTo(e.a.x, e.a.y); ctx.lineTo(e.b.x, e.b.y); ctx.stroke(); }
    for (const n of nodes) {
      const dim = nb && !nb.has(n);
      ctx.globalAlpha = dim ? 0.18 : 1; ctx.fillStyle = COLORS[n.type] || "#94a3b8"; ctx.beginPath(); ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2); ctx.fill();
      if (n === selected) { ctx.strokeStyle = "#fff"; ctx.lineWidth = 2 / view.k; ctx.stroke(); }
      if (!dim && (n.weight >= 2 || nb || view.k > 1.4)) { ctx.fillStyle = "#cdd5e5"; ctx.font = `${11 / view.k}px Segoe UI, sans-serif`; ctx.fillText(n.name, n.x + n.r + 3, n.y + 4); }
      ctx.globalAlpha = 1;
    }
  }
  const toWorld = (ev) => { const r = canvas.getBoundingClientRect(); return { x: (ev.clientX - r.left - r.width / 2 - view.x) / view.k, y: (ev.clientY - r.top - r.height / 2 - view.y) / view.k }; };
  const pick = (p) => nodes.find((n) => (n.x - p.x) ** 2 + (n.y - p.y) ** 2 <= (n.r + 4) ** 2);
  let pan = null;
  canvas.addEventListener("mousedown", (ev) => { const p = toWorld(ev); const n = pick(p); if (n) { drag = n; alpha = Math.max(alpha, 0.3); } else pan = { x: ev.clientX - view.x, y: ev.clientY - view.y }; });
  canvas.addEventListener("mousemove", (ev) => { const p = toWorld(ev); if (drag) { drag.x = p.x; drag.y = p.y; } else if (pan) { view.x = ev.clientX - pan.x; view.y = ev.clientY - pan.y; } else { hover = pick(p) || null; canvas.style.cursor = hover ? "pointer" : "grab"; } });
  canvas.addEventListener("mouseup", (ev) => { const p = toWorld(ev); const n = pick(p); if (drag && n === drag) select(n); drag = null; pan = null; });
  canvas.addEventListener("wheel", (ev) => { ev.preventDefault(); view.k = Math.max(0.3, Math.min(4, view.k * (ev.deltaY < 0 ? 1.1 : 0.9))); }, { passive: false });
  async function select(n) {
    selected = n; side.innerHTML = ""; side.append(loading());
    const e = await api(`/api/entities/${n.id}`);
    side.innerHTML = "";
    side.append(h("div", { class: "row" }, h("h3", { style: { margin: 0 } }, e.name), h("span", { class: "chip right" }, e.type)));
    side.append(h("div", { class: "small muted", style: { margin: "6px 0 12px" } }, `Mentioned in ${e.sources.length} sources`));
    if (e.related.length) side.append(h("b", { class: "small" }, "Connected to"), h("div", { class: "row wrap", style: { margin: "6px 0 12px" } }, e.related.map((r) => h("span", { class: "chip click", onclick: () => { const t = idx.get(r.id); if (t) select(t); } }, r.name, h("span", { class: "faint" }, ` ${r.shared_sources}`)))));
    side.append(h("b", { class: "small" }, "Sources"));
    e.sources.forEach((s) => side.append(h("div", { class: "item click", onclick: () => openSource(s.id) }, h("div", { class: "small" }, s.title), h("div", { class: "faint small" }, `${s.project || "—"} · ${fmtDate(s.doc_date)}`))));
    if (e.memories.length) { side.append(h("b", { class: "small", style: { display: "block", marginTop: "12px" } }, "Knowledge involving it")); e.memories.slice(0, 10).forEach((m) => side.append(h("div", { class: "item" }, typeTag(m.type), h("div", { class: "small" }, m.statement)))); }
  }
  requestAnimationFrame(() => { size(); tick(); });
  window.addEventListener("resize", size);
  return wrap;
}

// ------------------------------------------------------------------ insights
async function viewInsights() {
  const [ins, lastEval] = await Promise.all([api("/api/insights"), api("/api/eval")]);
  const root = h("div", { class: "col", style: { gap: "16px" } });
  const t = ins.totals;
  root.append(h("div", { class: "grid g4" }, statCard(t.questions, "Questions asked", `${pct(ins.questions.answer_rate)} answered from memory`), statCard(pct(ins.questions.avg_grounding), "Avg. grounding", "verified quotes & cited claims"),
    statCard(pct(ins.coverage.share_used), "Knowledge in use", `${ins.coverage.memories_ever_used} of ${t.memories} units accessed`), statCard(ins.discovery.precision_feedback === null ? "—" : pct(ins.discovery.precision_feedback), "Discovery precision", `${ins.discovery.useful} useful · ${ins.discovery.dismissed} dismissed`)));

  const months = Object.entries(ins.by_month);
  const types = ["decision", "issue", "solution", "lesson", "event", "action", "fact"];
  const max = Math.max(1, ...months.map(([, v]) => Object.values(v).reduce((a, b) => a + b, 0)));
  const cols = h("div", { class: "cols" }, months.map(([m, v]) => h("div", { class: "c", title: `${m}: ${JSON.stringify(v)}`, style: { height: `${(Object.values(v).reduce((a, b) => a + b, 0) / max) * 100}%` } },
    types.filter((x) => v[x]).map((x) => h("i", { style: { flex: v[x], background: `var(--${x})` } })))));
  root.append(h("div", { class: "grid g2" },
    h("div", { class: "card" }, h("h3", {}, "Knowledge growth by month"), cols, h("div", { class: "cols-labels" }, months.map(([m]) => h("span", {}, m.slice(2)))), h("div", { class: "row wrap small muted", style: { marginTop: "10px" } }, types.map((x) => typeTag(x)))),
    h("div", { class: "card" }, h("h3", {}, "Knowledge mix"), bars(ins.by_type, (k) => `var(--${k})`), h("div", { class: "hr" }), bars(ins.by_project))));

  const gaps = h("div", { class: "card" }, h("h3", {}, "Knowledge gaps", h("span", { class: "hint" }, "questions memory could not answer")));
  if (!ins.questions.knowledge_gaps.length) gaps.append(h("div", { class: "faint small" }, "No unanswered questions yet."));
  ins.questions.knowledge_gaps.forEach((g) => gaps.append(h("div", { class: "item small" }, g.query, h("span", { class: "faint" }, fmtDate(g.created_at)))));
  const ents = h("div", { class: "card" }, h("h3", {}, "Most connected entities"), bars(Object.fromEntries(ins.top_entities.map((e) => [e.name, e.n]))));
  root.append(h("div", { class: "grid g2" }, gaps, ents));

  const L = ins.llm.status;
  const usage = h("div", { class: "card" }, h("h3", {}, icon("spark", 15), "AI usage & credits", h("span", { class: "hint" }, `${L.llm_provider} · ${L.llm_model}`)),
    h("div", { class: "grid g4" }, statCard(credits(L.spent), "Credits used", `of ${L.credit_budget} budget`), statCard(credits(L.remaining), "Remaining", L.available ? "AI enabled" : "AI disabled"), statCard(L.calls, "Calls", `${L.cache_hits} served from cache`), statCard((L.prompt_tokens + L.completion_tokens).toLocaleString(), "Tokens", `${L.errors} errors`)));
  if (ins.llm.by_purpose.length) {
    const tbl = h("table", { class: "tbl", style: { marginTop: "12px" } }, h("tr", {}, h("th", {}, "Purpose"), h("th", {}, "Calls"), h("th", {}, "Cached"), h("th", {}, "Tokens in / out"), h("th", {}, "Credits")));
    ins.llm.by_purpose.forEach((u) => tbl.append(h("tr", {}, h("td", {}, u.purpose), h("td", {}, u.calls), h("td", {}, u.cached), h("td", { class: "mono" }, `${u.pt || 0} / ${u.ct || 0}`), h("td", { class: "mono" }, credits(u.cost)))));
    usage.append(tbl);
  } else usage.append(h("div", { class: "faint small", style: { marginTop: "10px" } }, "No AI calls yet."));
  root.append(usage);

  const evalBox = h("div", {});
  const renderEval = (r) => {
    evalBox.innerHTML = "";
    if (!r || !r.retrieval) { evalBox.append(h("div", { class: "faint small" }, "Not run yet.")); return; }
    const k = (v) => h("b", { class: v >= 0.8 ? "kpi-good" : v >= 0.5 ? "kpi-mid" : "kpi-bad" }, pct(v));
    evalBox.append(h("div", { class: "grid g4" },
      h("div", { class: "card stat" }, k(r.retrieval["hit@1"]), h("span", {}, `Retrieval hit@1 (hit@5 ${pct(r.retrieval["hit@5"])}, MRR ${r.retrieval.mrr})`)),
      h("div", { class: "card stat" }, k(r.abstention.rate), h("span", {}, "Abstains on unanswerable")),
      h("div", { class: "card stat" }, k(r.discovery["hit@3"]), h("span", {}, "Forgotten-knowledge hit@3")),
      h("div", { class: "card stat" }, k(r.conflicts.recall), h("span", {}, `Conflict recall · evolution ${r.evolution.ok ? "✓" : "✗"}`))));
    if (r.answers) evalBox.append(h("div", { class: "grid g4", style: { marginTop: "12px" } },
      h("div", { class: "card stat" }, k(r.answers.keyword_coverage), h("span", {}, "AI answer key-fact coverage")),
      h("div", { class: "card stat" }, k(r.answers.citation_verification_rate), h("span", {}, "Citations verified")),
      h("div", { class: "card stat" }, k(r.answers.expected_source_cited), h("span", {}, "Expected source cited")),
      h("div", { class: "card stat" }, h("b", {}, credits(r.answers.credits_spent)), h("span", {}, "Credits for the AI eval"))));
    evalBox.append(h("div", { class: "faint small", style: { marginTop: "8px" } }, `Ran ${r.ran_at} · ${r.embedder} · ${r.elapsed_ms} ms`));
  };
  renderEval(lastEval);
  const runBtn = (label, llm) => { const b = h("button", { class: llm ? "btn" : "btn primary" }, label); if (llm && !state.settings?.llm_enabled) b.disabled = true;
    b.addEventListener("click", async () => { b.disabled = true; evalBox.innerHTML = ""; evalBox.append(loading()); try { renderEval(await api(`/api/eval/run?with_llm=${llm}`, { method: "POST" })); refreshStatus(); } catch (e) { toast(e.message, "bad"); } b.disabled = false; }); return b; };
  root.append(h("div", { class: "card" }, h("h3", {}, "Evaluation on the golden set", h("span", { class: "hint" }, "sample_data/eval.json — requires the sample organization")),
    h("div", { class: "row", style: { marginBottom: "12px" } }, runBtn("Run offline evaluation (free)", false), runBtn("Include AI answer quality (uses credits)", true)), evalBox));
  return root;
}

function bars(obj, colorFn) {
  const entries = Object.entries(obj || {}).sort((a, b) => b[1] - a[1]).slice(0, 10);
  const max = Math.max(1, ...entries.map(([, v]) => v));
  return h("div", { class: "bars" }, entries.map(([k, v]) => h("div", { class: "b" }, h("span", { class: "ellipsis" }, k), h("div", { class: "track" }, h("i", { style: { width: `${(v / max) * 100}%`, background: colorFn ? colorFn(k) : "var(--accent)" } })), h("span", { class: "muted right" }, v))));
}

// ------------------------------------------------------------------ settings
const ADAPTION_MODELS = ["qwen4-35b-a3b", "gemma-4-26b-a4b-it", "gemma-4-31b-it", "glm-5.3-flash", "deepseek-v4.1-flash-1017", "qwen3.5-397b", "glm-5.2"];

async function viewSettings() {
  const s = await api("/api/settings");
  const root = h("div", { class: "grid g2", style: { alignItems: "start" } });
  const locked = s.admin_required && !adminToken();

  // --- admin token
  const tok = h("input", { type: "password", placeholder: s.admin_configured ? "Admin token" : "Admin token (not configured on server)", autocomplete: "off" });
  const tokSave = h("button", { class: "btn" }, adminToken() ? "Forget token" : "Unlock");
  tokSave.addEventListener("click", async () => {
    if (adminToken()) { sessionStorage.removeItem("nova.admin"); toast("Admin token removed from this tab"); return route(); }
    if (!tok.value.trim()) return;
    sessionStorage.setItem("nova.admin", tok.value.trim());
    try { await api("/api/admin/check"); toast("Admin unlocked for this tab", "ok"); } catch (e) { sessionStorage.removeItem("nova.admin"); toast(e.message, "bad"); }
    route();
  });
  const adminCard = s.admin_required ? h("div", { class: "card" }, h("h3", {}, "Administrator", h("span", { class: `badge ${adminToken() ? "ok" : "dim"} right` }, adminToken() ? "unlocked" : "locked")),
    h("div", { class: "small muted" }, "Changing AI settings, seeding, deleting sources and wiping data require the admin token (NOVA_ADMIN_TOKEN). It is kept only in this browser tab."),
    h("div", { class: "row", style: { marginTop: "10px" } }, adminToken() ? null : tok, tokSave)) : null;

  // --- provider
  const prov = h("select", {}, s.providers.map((p) => h("option", { value: p.id }, `${p.label}${p.configured ? "" : " — not configured"}`)));
  prov.value = s.llm_provider;
  const model = h("input", { value: s.llm_model, list: "models-dl", placeholder: "model id" });
  const dl = h("datalist", { id: "models-dl" });
  const fillModels = (list) => { dl.innerHTML = ""; list.forEach((m) => dl.append(h("option", { value: m }))); };
  fillModels(s.llm_provider === "adaption" ? ADAPTION_MODELS : []);
  const provInfo = h("div", { class: "small muted" });
  const showProv = () => {
    const p = s.providers.find((x) => x.id === prov.value) || {};
    provInfo.textContent = prov.value === "none" ? "AI off: answers are extractive (verbatim sentences with citations). Everything else works unchanged."
      : prov.value === "ollama" ? "Runs on this computer via Ollama (free, private, slower on CPU). Available only in local development — never on the public server."
      : prov.value === "adaption" ? `Cloud AI billed in credits. API key: ${p.key_configured ? "configured on the server" : "missing — set ADAPTION_API_KEY in .env"}.`
      : "Any OpenAI-compatible endpoint configured on the server (NOVA_LLM_BASE_URL / NOVA_LLM_API_KEY).";
    if (prov.value !== s.llm_provider) model.value = p.default_model || "";
  };
  prov.addEventListener("change", () => { showProv(); fillModels(prov.value === "adaption" ? ADAPTION_MODELS : []); });
  showProv();
  const listBtn = h("button", { class: "btn sm" }, "List models");
  listBtn.addEventListener("click", async () => {
    listBtn.disabled = true;
    try { const r = await api(`/api/llm/models?provider=${encodeURIComponent(prov.value)}`); fillModels(r.models); toast(`${r.models.length} models available`, "ok"); } catch (e) { toast(e.message, "bad"); }
    listBtn.disabled = false;
  });
  const budget = h("input", { type: "number", min: 0, step: "1", value: s.credit_budget });
  const daily = h("input", { type: "number", min: 0, step: "0.5", value: s.daily_credit_cap });
  const extraction = h("input", { type: "checkbox" }); extraction.checked = s.llm_extraction;
  const save = h("button", { class: "btn primary" }, "Save");
  save.addEventListener("click", async () => {
    try {
      await api("/api/settings", { method: "POST", body: { llm_provider: prov.value, llm_model: model.value.trim() || undefined, credit_budget: parseFloat(budget.value), daily_credit_cap: parseFloat(daily.value) || 0, llm_extraction: extraction.checked } });
      toast("Settings saved", "ok"); refreshStatus(); route();
    } catch (e) { toast(e.message, "bad"); }
  });
  const ping = h("button", { class: "btn" }, "Test connection");
  ping.addEventListener("click", async () => {
    if (prov.value === "none") return toast("AI is off — nothing to test");
    ping.disabled = true; ping.textContent = "Testing…";
    try {
      const r = await api("/api/llm/ping", { method: "POST", body: { provider: prov.value, model: model.value.trim() || null } });
      toast(`Connected to ${r.model}: “${r.reply}” (${r.tokens} tokens, ${credits(r.cost)})`, "ok"); refreshStatus();
    } catch (e) { toast(e.message, "bad"); }
    ping.disabled = false; ping.textContent = "Test connection";
  });
  [prov, model, budget, daily, extraction, save, ping, listBtn].forEach((el) => { if (locked) el.disabled = true; });
  root.append(h("div", { class: "col", style: { gap: "16px" } },
    adminCard,
    h("div", { class: "card" }, h("h3", {}, "Generative AI provider", h("span", { class: `badge ${s.llm_enabled ? "ok" : "warn"} right` }, s.llm_enabled ? "active" : "off")),
      h("div", { class: "col" },
        h("label", { class: "field" }, "Provider", prov), provInfo,
        h("label", { class: "field" }, "Model", h("div", { class: "row" }, model, listBtn), dl),
        s.llm_base_url ? h("div", { class: "row small" }, h("span", { class: "muted" }, "Endpoint"), h("span", { class: "mono ellipsis" }, s.llm_base_url)) : null,
        h("div", { class: "small muted" }, `Current price: ${s.price_per_million.input} in / ${s.price_per_million.output} out credits per 1M tokens`),
        h("div", { class: "grid g2" }, h("label", { class: "field" }, "Total credit budget (hard stop)", budget), h("label", { class: "field" }, "Daily credit cap (0 = none)", daily)),
        h("label", { class: "row small" }, extraction, "Use AI to extract knowledge units during ingestion"),
        h("div", { class: "row" }, save, ping)),
      h("div", { class: "hr" }),
      h("div", { class: "small muted" }, "API keys and endpoints are read only from the server environment and are never sent to the browser. The connection test costs about 20 tokens (a fraction of a credit) on cloud providers."))));
  const spent = s.credit_budget ? s.spent / s.credit_budget : 0;
  const reset = h("button", { class: "btn danger" }, "Wipe all knowledge");
  reset.addEventListener("click", async () => { if (prompt("Type DELETE to wipe all sources, memories, discoveries and conversations (AI usage history is kept).") !== "DELETE") return; try { await api("/api/admin/reset?confirm=DELETE", { method: "POST" }); toast("Memory wiped", "ok"); await loadProjects(); refreshCounts(); location.hash = "#/overview"; } catch (e) { toast(e.message, "bad"); } });
  const seedBtn = h("button", { class: "btn" }, "Load sample organisation");
  seedBtn.addEventListener("click", async () => { seedBtn.disabled = true; seedBtn.textContent = "Loading…"; try { const r = await api("/api/demo/seed", { method: "POST" }); toast(`Loaded ${r.ingested} new documents`, "ok"); await loadProjects(); refreshCounts(); } catch (e) { toast(e.message, "bad"); } seedBtn.disabled = false; seedBtn.textContent = "Load sample organisation"; });
  const reindex = h("button", { class: "btn" }, "Rebuild vector index");
  reindex.addEventListener("click", async () => { reindex.disabled = true; try { const r = await api("/api/admin/reindex", { method: "POST" }); toast(`Re-embedded ${r.chunks} chunks and ${r.memories} units`, "ok"); } catch (e) { toast(e.message, "bad"); } reindex.disabled = false; });
  [reset, seedBtn, reindex].forEach((el) => { if (locked) el.disabled = true; });
  const st = s.storage_status || {};
  root.append(h("div", { class: "col", style: { gap: "16px" } },
    h("div", { class: "card" }, h("h3", {}, "Budget"), h("div", { class: "meter" }, h("i", { style: { width: `${Math.max(spent * 100, spent > 0 ? 1 : 0)}%` } })),
      h("div", { class: "small" }, `${credits(s.spent)} used · ${credits(s.remaining)} remaining · today ${credits(s.spent_today || 0)} · ${s.calls} calls · ${s.cache_hits} cache hits`),
      h("div", { class: "small muted", style: { marginTop: "8px" } }, "Credit-saving design: embeddings, search, discovery, conflict rules and analytics run locally for free. AI is used only for answers, optional extraction and on-demand explanations; every response is cached.")),
    h("div", { class: "card" }, h("h3", {}, "Storage & engine"),
      h("div", { class: "small" }, h("span", { class: "muted" }, "Database: "), s.database === "postgres" ? "PostgreSQL (persistent)" : "SQLite (local file)"),
      h("div", { class: "small" }, h("span", { class: "muted" }, "Original files: "), `${st.files || 0} stored in ${st.backend === "supabase" ? "Supabase Storage" : "the database"} (${((st.bytes || 0) / 1048576).toFixed(2)} MB)`),
      h("div", { class: "small" }, h("span", { class: "muted" }, "Embeddings: "), s.embedder_active),
      h("div", { class: "row", style: { marginTop: "10px" } }, reindex, seedBtn)),
    h("div", { class: "card" }, h("h3", {}, "Access personas"), h("div", { class: "small muted" }, "The persona switch in the header filters every query, answer, discovery and graph by document visibility: team members see “Everyone” documents; team leads also see team documents; executives see leadership-only documents too. (A demo of role-based access, not authentication.)")),
    h("div", { class: "card" }, h("h3", {}, "Danger zone"), reset)));
  return root;
}

const VIEWS = { overview: viewOverview, ask: viewAsk, discover: viewDiscover, memory: viewMemory, library: viewLibrary, graph: viewGraph, insights: viewInsights, settings: viewSettings };

function showDemoBanner() {
  const s = state.settings;
  if (!s || s.env !== "production") return;
  const bar = h("div", { class: "demo-banner" },
    h("b", {}, "Public demo"), " — Altair Logistics is a fictional company. Documents you upload are visible to every visitor and may be removed; please don't upload anything confidential.",
    s.seeding ? h("span", { class: "badge warn" }, "loading sample data…") : null,
    h("button", { class: "btn ghost sm right", onclick: () => { bar.remove(); sessionStorage.setItem("nova.banner", "0"); } }, "Dismiss"));
  if (sessionStorage.getItem("nova.banner") !== "0") $(".main").prepend(bar);
}

// ------------------------------------------------------------------ boot
$("#persona").value = state.persona;
$("#persona").addEventListener("change", (e) => { state.persona = e.target.value; localStorage.setItem("nova.persona", state.persona); state.conv = null; loadProjects().then(refreshCounts).then(route); });
window.addEventListener("hashchange", route);
renderNav();
await Promise.all([refreshStatus(), loadProjects()]);
showDemoBanner();
await refreshCounts();
route();
