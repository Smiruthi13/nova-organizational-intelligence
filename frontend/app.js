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

const S = 'stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"';
const ICONS = {
  overview: `<path d="M4 11l8-7 8 7v9a1 1 0 0 1-1 1h-5v-6h-4v6H5a1 1 0 0 1-1-1z" ${S}/>`,
  ask: `<path d="M4 5h16v11H8l-4 4z" ${S}/>`,
  discover: `<circle cx="12" cy="12" r="9" ${S}/><path d="M15.5 8.5l-2 5-5 2 2-5z" ${S}/>`,
  memory: `<path d="M4 6h16M4 12h16M4 18h10" ${S}/>`,
  library: `<path d="M6 3h8l4 4v14H6z" ${S}/><path d="M9 12h6M9 16h6" ${S}/>`,
  graph: `<circle cx="6" cy="6" r="2.5" ${S}/><circle cx="18" cy="8" r="2.5" ${S}/><circle cx="10" cy="18" r="2.5" ${S}/><path d="M8.4 6.4l7.2 1.2M16.6 10l-5.2 6M7 8.3l2.2 7.4" ${S}/>`,
  insights: `<path d="M5 20V11M11 20V5M17 20v-6M3 20h18" ${S}/>`,
  settings: `<circle cx="12" cy="12" r="3" ${S}/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1" ${S}/>`,
  arrow: `<path d="M5 12h14M13 6l6 6-6 6" ${S}/>`,
  spark: '<path d="M12 2l2.2 6.8L21 11l-6.8 2.2L12 20l-2.2-6.8L3 11l6.8-2.2z"/>',
  upload: `<path d="M12 16V4M6 10l6-6 6 6M4 20h16" ${S}/>`,
  close: `<path d="M6 6l12 12M18 6L6 18" ${S}/>`,
  check: `<path d="M5 12.5l4.5 4.5L19 7.5" ${S}/>`,
  alert: `<path d="M12 3.5l9 16H3z" ${S}/><path d="M12 10v4" ${S}/><circle cx="12" cy="17" r="1.1"/>`,
  info: `<circle cx="12" cy="12" r="9" ${S}/><path d="M12 11v5" ${S}/><circle cx="12" cy="7.8" r="1.1"/>`,
  lock: `<rect x="5" y="11" width="14" height="9" rx="2" ${S}/><path d="M8 11V8a4 4 0 0 1 8 0v3" ${S}/>`,
  history: `<path d="M4 12a8 8 0 1 0 2.3-5.7M4 4v4h4" ${S}/><path d="M12 8v4l3 2" ${S}/>`,
  plus: `<path d="M12 5v14M5 12h14" ${S}/>`,
  minus: `<path d="M5 12h14" ${S}/>`,
  target: `<circle cx="12" cy="12" r="7" ${S}/><circle cx="12" cy="12" r="2"/>`,
  search: `<circle cx="11" cy="11" r="7" ${S}/><path d="M20 20l-4-4" ${S}/>`,
};
const icon = (name, size = 18) => {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("width", size); s.setAttribute("height", size); s.setAttribute("fill", "currentColor");
  s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false");
  s.innerHTML = ICONS[name] || ""; return s;
};

const ROUTES = [
  { id: "overview", group: "Use", label: "Home", sub: "A summary of everything NOVA remembers" },
  { id: "ask", group: "Use", label: "Ask", sub: "Ask a question and get an answer with sources you can check" },
  { id: "discover", group: "Use", label: "Discoveries", sub: "Past knowledge that NOVA thinks you may have forgotten" },
  { id: "memory", group: "Use", label: "Memory", sub: "Decisions, timeline and contradictions across all documents" },
  { id: "library", group: "Manage", label: "Documents", sub: "Add documents and browse everything NOVA has read" },
  { id: "graph", group: "Manage", label: "Connections", sub: "How people, projects and tools are linked" },
  { id: "insights", group: "Manage", label: "Insights", sub: "How NOVA is used and where knowledge is missing" },
  { id: "settings", group: "Manage", label: "Settings", sub: "Roles and administration" },
];
const PERSONAS = {
  executive: { label: "Executive", sees: "every document, including leadership-only ones" },
  lead: { label: "Team lead", sees: "shared and team documents, but not leadership-only ones" },
  member: { label: "Team member", sees: "only documents shared with everyone" },
};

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

// Shape guards: render from whatever the server returns instead of assuming every field exists.
const arr = (x) => (Array.isArray(x) ? x : []);
const obj = (x) => (x && typeof x === "object" && !Array.isArray(x) ? x : {});
const num = (x) => (typeof x === "number" && isFinite(x) ? x : 0);

// The page and the API must come from the same deploy. index.html carries the frontend build id and every
// API response carries the server's; a tab left open across a deploy (or a stale cached script) is told to reload.
const PAGE_BUILD = document.querySelector('meta[name="nova-build"]')?.content || "";
let buildMismatch = false;
function checkBuild(r) {
  const server = r.headers.get("X-Nova-Build");
  if (!PAGE_BUILD || !server || server === PAGE_BUILD || buildMismatch) return;
  buildMismatch = true;
  const bar = h("div", { class: "demo-banner update-banner", role: "status" }, h("b", {}, "NOVA was updated."),
    " Reload to get the latest version of this page.",
    h("button", { class: "btn primary sm right", onclick: () => location.reload() }, "Reload"));
  $(".main").prepend(bar);
}

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: headers() };
  if (opts.body instanceof FormData) init.body = opts.body;
  else if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, init);
  checkBuild(r);
  let data = null;
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok) {
    const msg = data && data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : `HTTP ${r.status}`;
    const err = new Error(r.status === 401 ? `${msg} — enter the admin token in Settings` : msg); err.status = r.status; throw err;
  }
  return data;
}

// ------------------------------------------------------------------ ui helpers
function toast(msg, kind = "") {
  const t = h("div", { class: `toast ${kind}` }, icon(kind === "bad" ? "alert" : kind === "ok" ? "check" : "info", 18), h("div", {}, msg));
  const remove = () => t.remove();
  if (kind === "bad") t.append(h("button", { class: "btn ghost sm", "aria-label": "Dismiss message", onclick: remove }, icon("close", 14)));
  $("#toasts").append(t);
  setTimeout(remove, kind === "bad" ? 9000 : 4000);
}

// Accessible dialog: focus moves in, Tab stays inside, Escape closes, focus returns to the opener.
function modal(title, sub, body, opts = {}) {
  const opener = document.activeElement;
  const titleId = `dlg-${Math.random().toString(36).slice(2)}`;
  const bg = h("div", { class: "modal-bg" });
  const close = () => { bg.remove(); document.removeEventListener("keydown", onKey); if (opener && document.body.contains(opener)) opener.focus(); };
  const closeBtn = h("button", { class: "btn ghost sm right", "aria-label": "Close", onclick: close }, icon("close", 16), h("span", { class: "hide-sm" }, "Close"));
  const box = h("div", { class: `modal${opts.narrow ? " narrow" : ""}`, role: "dialog", "aria-modal": "true", "aria-labelledby": titleId },
    h("header", {}, h("div", { style: { minWidth: 0 } }, h("h3", { id: titleId }, title), sub ? h("div", { class: "small muted" }, sub) : null), closeBtn),
    h("div", { class: "body" }, body));
  const onKey = (e) => {
    if (e.key === "Escape") { e.stopPropagation(); close(); return; }
    if (e.key !== "Tab") return;
    const f = [...box.querySelectorAll("button, a[href], input, select, textarea, summary, [tabindex]:not([tabindex='-1'])")].filter((x) => !x.disabled && x.offsetParent !== null);
    if (!f.length) return;
    if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
  };
  bg.addEventListener("click", (e) => { if (e.target === bg) close(); });
  bg.close = close;
  bg.append(box);
  document.body.append(bg);
  document.addEventListener("keydown", onKey);
  closeBtn.focus();
  return bg;
}
const closeModals = () => document.querySelectorAll(".modal-bg").forEach((m) => (m.close ? m.close() : m.remove()));

// Any non-button element that acts like one: focusable, and Enter/Space activate it.
function clickable(el, fn) {
  el.classList.add("click"); el.tabIndex = 0;
  if (el.tagName !== "TR") el.setAttribute("role", "button");
  el.addEventListener("click", fn);
  el.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && e.target === el) { e.preventDefault(); fn(e); } });
  return el;
}

// One drawer at a time (menu on small screens, conversation history, sources), with a shared scrim.
let drawer = null;
function openDrawer(el, opener) {
  closeDrawer(false);
  drawer = { el, opener };
  el.classList.add("open");
  if (el.id === "sidebar") $("#app").classList.add("nav-open");
  opener?.setAttribute("aria-expanded", "true");
  $("#scrim").classList.add("show");
  setTimeout(() => el.querySelector("a, button, input, select, textarea")?.focus(), 60);
}
function closeDrawer(restoreFocus = true) {
  if (!drawer) return;
  const { el, opener } = drawer; drawer = null;
  el.classList.remove("open");
  if (el.id === "sidebar") $("#app").classList.remove("nav-open");
  opener?.setAttribute("aria-expanded", "false");
  $("#scrim").classList.remove("show");
  if (restoreFocus && opener && document.body.contains(opener)) opener.focus();
}
const inDrawerMode = (el) => getComputedStyle(el).position === "fixed";

const field = (label, control, help) => h("label", { class: "field" }, label, control, help ? h("span", { class: "help" }, help) : null);
const extractionLabel = (x) => (x === "llm" ? "AI-assisted" : "automatic");
const statusLabel = (s) => (s === "superseded" ? "outdated" : s);
const fmtDate = (d) => { if (!d) return "undated"; const dt = new Date(d.length === 10 ? d + "T00:00:00" : d.replace(" ", "T") + (/[zZ]|[+-]\d\d:?\d\d$/.test(d) ? "" : "Z")); return isNaN(dt) ? d : dt.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }); };
const typeTag = (t) => h("span", { class: `type t-${t}` }, t);
const kindChip = (k) => h("span", { class: "chip" }, k);
const loading = () => h("div", { class: "col", "aria-label": "Loading", role: "status" }, h("div", { class: "skeleton", style: { width: "60%" } }), h("div", { class: "skeleton" }), h("div", { class: "skeleton", style: { width: "80%" } }));
const pct = (x) => `${Math.round((x || 0) * 100)}%`;
const VISIBILITY = { all: "Everyone", team: "Team leads and executives", leadership: "Leadership only" };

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
  html = html.replace(/\[(S\d+)\]/g, (_, ref) => {
    const bad = citeState[ref] === false;
    return `<button class="cite ${bad ? "unverified" : ""}" data-ref="${ref}" title="${bad ? "Quote could not be verified" : "Show the exact source sentence"}" aria-label="Source ${ref.slice(1)}${bad ? " (not verified)" : ""}">${ref.slice(1)}</button>`;
  });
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

// ------------------------------------------------------------------ help
const EXAMPLES = ["Why did we choose Postgres over MongoDB for Atlas?", "What is the current API rate limit?", "How did we fix the telemetry gateway timeouts?", "Do contractors need MFA?"];
const askHref = (q) => `#/ask?q=${encodeURIComponent(q)}`;

function guideSteps() {
  const step = (n, title, text, action) => h("div", { class: "step" }, h("span", { class: "num", "aria-hidden": "true" }, n), h("b", {}, title), h("p", {}, text), h("div", {}, action));
  return h("div", { class: "steps" },
    step(1, "Ask a question", "Type a question in everyday words. The answer shows numbered sources, so you can check the exact sentence it came from.",
      h("a", { class: "btn sm primary", href: askHref(EXAMPLES[0]) }, "Try an example")),
    step(2, "See what was forgotten", "When new work repeats an old problem or decision, NOVA shows the earlier fix, decision or lesson on the Discoveries page.",
      h("a", { class: "btn sm", href: "#/discover" }, "Open Discoveries")),
    step(3, "Add your documents", "Upload reports, meeting notes or emails. NOVA reads them, keeps every version and flags anything that contradicts what it already knows.",
      h("a", { class: "btn sm", href: "#/library" }, "Add documents")));
}

function openHelp() {
  const terms = [
    ["Sources", "Every answer shows numbers like [1] and [2]. Click one to see the exact sentence the answer is based on."],
    ["Discovery", "An earlier fix, decision or lesson that NOVA links to something new, so the same work isn't repeated."],
    ["Contradiction", "Two documents that disagree, for example an old and a new rate limit. You confirm which one is right."],
    ["Key point", "A decision, problem, fix, lesson or fact that NOVA found in a document, always with the exact quote."],
    ["Outdated version", "An older copy of a document that was replaced. NOVA keeps it for history but answers from the newest one."],
    ["Viewing as", "Switch roles at the top of the page to see what an executive, team lead or team member is allowed to see."],
  ];
  modal("How NOVA works", "NOVA reads your organization's documents and remembers what was decided, what went wrong and what was learned.",
    h("div", { class: "stack" }, guideSteps(),
      h("div", {}, h("div", { class: "section-title" }, "Words you'll see"),
        h("dl", { class: "glossary" }, terms.map(([t, d]) => [h("dt", {}, t), h("dd", {}, d)]))),
      h("div", { class: "card small muted" }, h("b", { class: "ok-text" }, "Trustworthy by design. "),
        "NOVA only shows a quote after checking it word for word against the original document. If the answer isn't in your documents, it says so instead of guessing.")));
}

// ------------------------------------------------------------------ shell
function renderNav() {
  const nav = $("#nav"); nav.innerHTML = "";
  let group = "";
  for (const r of ROUTES) {
    if (r.group !== group) { group = r.group; nav.append(h("div", { class: "nav-group" }, group)); }
    const a = h("a", { href: `#/${r.id}`, "data-id": r.id }, icon(r.id), h("span", {}, r.label));
    if (r.id === "discover" && state.counts.discoveries) a.append(h("span", { class: "badge", title: "New discoveries" }, h("span", { class: "sr-only" }, "New: "), state.counts.discoveries));
    if (r.id === "memory" && state.counts.conflicts) a.append(h("span", { class: "badge warn", title: "Contradictions to review" }, h("span", { class: "sr-only" }, "To review: "), state.counts.conflicts));
    a.addEventListener("click", () => closeDrawer(false));
    nav.append(a);
  }
  highlightNav();
}
function highlightNav() {
  const id = currentRoute().id;
  document.querySelectorAll("#nav a").forEach((a) => {
    const on = a.dataset.id === id;
    a.classList.toggle("active", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
}
function currentRoute() { const id = (location.hash.replace(/^#\//, "").split("?")[0]) || "overview"; return ROUTES.find((r) => r.id === id) || ROUTES[0]; }

async function refreshStatus() {
  try {
    const s = await api("/api/settings");
    state.settings = s;
    const on = s.llm_enabled && s.available;
    $("#ai-status").classList.toggle("on", !!on);
    $("#ai-text").textContent = on ? "AI answers are on" : "Answers quote your documents";
  } catch { $("#ai-status").classList.remove("on"); $("#ai-text").textContent = "Can't reach the server"; }
}
async function refreshCounts() {
  try {
    const [d, c] = await Promise.all([api("/api/discoveries?status=new"), api("/api/conflicts?status=open")]);
    state.counts = { discoveries: d.length, conflicts: c.length };
  } catch { state.counts = {}; }
  renderNav();
}
async function loadProjects() { try { state.projects = await api("/api/projects"); } catch { state.projects = []; } }

async function route(opts = {}) {
  const r = currentRoute();
  closeDrawer(false);
  $("#view-title").textContent = r.label;
  $("#view-sub").textContent = r.sub;
  document.title = `${r.label} · NOVA`;
  highlightNav();
  const content = $("#content");
  content.className = "content" + (["ask", "graph"].includes(r.id) ? " flush" : "");
  content.innerHTML = "";
  content.append(h("div", { class: "page" }, loading()));
  try {
    const view = await VIEWS[r.id]();
    content.innerHTML = "";
    content.append(view);
  } catch (e) {
    content.innerHTML = "";
    console.error(`NOVA view "${r.id}" failed`, e);
    content.append(h("div", { class: "empty" }, h("span", { class: "ico" }, icon("alert", 24)), h("h3", {}, "This page couldn't load"),
      h("p", {}, e.message || String(e)),
      h("button", { class: "btn primary", onclick: () => location.reload() }, "Reload page")));
  }
  if (opts.focus) $("#view-title").focus({ preventScroll: true });
}

// ------------------------------------------------------------------ home
async function viewOverview() {
  const [ins, disc, conf, sources] = await Promise.all([api("/api/insights"), api("/api/discoveries"), api("/api/conflicts"), api("/api/sources")]);
  const root = h("div", { class: "page stack" });
  if (!sources.length) { root.append(emptyLibrary()); return root; }
  const t = obj(ins.totals);

  if (localStorage.getItem("nova.guide") !== "hidden") {
    const guide = h("div", { class: "card guide" },
      h("h3", {}, "New to NOVA? Here's how it works",
        h("button", { class: "btn ghost sm right", onclick: () => { localStorage.setItem("nova.guide", "hidden"); guide.remove(); toast("Guide hidden. Open it again any time with the ? button at the top."); } }, "Hide guide")),
      guideSteps());
    root.append(guide);
  }

  const input = h("input", { id: "home-ask", placeholder: "e.g. Why did we choose Postgres for Atlas?", autocomplete: "off", enterkeyhint: "search" });
  const go = (q) => { q = (q ?? input.value).trim(); if (!q) { input.focus(); return; } sessionStorage.setItem("nova.pending", q); location.hash = "#/ask"; };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  root.append(h("div", { class: "hero first-sm" },
    h("h2", {}, "What would you like to know?"),
    h("div", { class: "muted" }, `NOVA has read ${num(t.sources)} documents and remembers ${num(t.memories)} key points from them.`),
    h("label", { class: "sr-only", for: "home-ask" }, "Your question"),
    h("div", { class: "askbar" }, input, h("button", { class: "btn primary", onclick: () => go() }, icon("search", 16), "Ask")),
    h("div", { class: "suggest", style: { marginTop: "12px" } }, h("span", { class: "small muted", style: { alignSelf: "center" } }, "Try:"), EXAMPLES.slice(0, 3).map((q) => h("button", { onclick: () => go(q) }, q)))));

  const newDisc = disc.filter((d) => d.status === "new").length, openConf = conf.filter((c) => c.status === "open").length;
  root.append(h("div", { class: "grid g4" },
    statCard(t.sources, "Documents", num(t.versions_superseded) === 1 ? "1 older version kept" : `${num(t.versions_superseded)} older versions kept`, "#/library"),
    statCard(t.memories, "Key points", "decisions, problems, fixes, lessons"),
    statCard(newDisc, "New discoveries", "past knowledge worth a look", "#/discover"),
    statCard(openConf, "Contradictions", "documents that disagree", "#/memory?tab=conflicts")));

  const discCard = h("div", { class: "card" }, h("h3", {}, icon("spark", 16), "You may have forgotten", h("a", { class: "hint", href: "#/discover" }, "See all")));
  if (!disc.length) discCard.append(h("div", { class: "muted small" }, "Nothing yet. When a new document repeats an old problem or decision, it appears here."));
  disc.slice(0, 3).forEach((d) => discCard.append(clickable(h("div", { class: "item" },
    h("div", { class: "row wrap small" }, typeTag(d.t_type), h("span", { class: "muted" }, `from ${d.t_source_title}`)),
    h("div", { class: "title" }, d.t_statement),
    h("div", { class: "small muted clamp-2" }, d.g_statement ? `Linked to: ${d.g_statement}` : `Linked to your search: ${d.trigger_text}`)), () => (location.hash = "#/discover"))));

  const confCard = h("div", { class: "card" }, h("h3", {}, icon("alert", 16), "Documents that disagree", h("a", { class: "hint", href: "#/memory?tab=conflicts" }, "Review")));
  if (!conf.length) confCard.append(h("div", { class: "muted small" }, "No contradictions found."));
  conf.slice(0, 3).forEach((c) => confCard.append(h("div", { class: "item" },
    h("div", { class: "small warn-text" }, obj(c.detail).reason),
    h("div", {}, h("span", { class: "muted small" }, `${c.a_source_title}: `), c.a_statement),
    h("div", {}, h("span", { class: "muted small" }, `${c.b_source_title}: `), c.b_statement))));
  root.append(h("div", { class: "grid g2" }, discCard, confCard));

  const recent = h("div", { class: "card" }, h("h3", {}, "Recently added", h("a", { class: "hint", href: "#/library" }, "All documents")));
  sources.slice(0, 6).forEach((s) => recent.append(clickable(h("div", { class: "item" },
    h("div", { class: "row" }, h("span", { class: "title ellipsis" }, s.title), s.superseded_by ? h("span", { class: "badge dim" }, "outdated") : null, h("span", { class: "right small muted", style: { whiteSpace: "nowrap" } }, fmtDate(s.doc_date))),
    h("div", { class: "row wrap small muted" }, kindChip(s.kind), s.project ? h("span", { class: "chip" }, s.project) : null, `${s.memories} key points`)), () => openSource(s.id))));
  const rec = h("div", { class: "card" }, h("h3", {}, "Problems that keep coming back"));
  const recurring = arr(ins.recurring_issues);
  if (!recurring.length) rec.append(h("div", { class: "muted small" }, "No repeated problems found across documents."));
  recurring.slice(0, 4).forEach((g) => rec.append(h("div", { class: "item" },
    h("div", { class: "row wrap small" }, h("span", { class: "badge bad" }, `seen ${g.occurrences} times`), h("span", { class: "muted" }, `${fmtDate(g.first_seen)} to ${fmtDate(g.last_seen)}`)),
    h("div", { class: "title" }, g.items[g.items.length - 1].statement),
    h("div", { class: "row wrap small" }, arr(g.projects).map((p) => h("span", { class: "chip" }, p))))));
  root.append(h("div", { class: "grid g2" }, recent, rec));
  return root;
}

function statCard(value, label, hint, href) {
  const inner = [h("b", {}, value ?? 0), h("span", { class: "label" }, label), h("span", { class: "hint" }, hint)];
  return href ? h("a", { class: "card stat click", href, style: { color: "inherit", textDecoration: "none" } }, inner) : h("div", { class: "card stat" }, inner);
}

function emptyLibrary() {
  const seedBtn = h("button", { class: "btn primary" }, "Load the sample company");
  seedBtn.addEventListener("click", async () => {
    seedBtn.disabled = true; seedBtn.replaceChildren(h("span", { class: "spinner" }), "Reading the sample documents…");
    try { const r = await api("/api/demo/seed", { method: "POST" }); toast(`Loaded ${r.ingested} documents`, "ok"); await loadProjects(); await refreshCounts(); route(); }
    catch (e) { toast(e.message, "bad"); seedBtn.disabled = false; seedBtn.textContent = "Load the sample company"; }
  });
  return h("div", { class: "card empty" },
    h("span", { class: "ico" }, icon("spark", 26)),
    h("h3", {}, "NOVA hasn't read anything yet"),
    h("p", {}, "Add your own documents, reports, meeting notes or emails. Or load Altair Logistics, a made-up company with 18 months of history, to see how NOVA finds forgotten knowledge and contradictions."),
    h("div", { class: "row wrap", style: { justifyContent: "center" } }, seedBtn, h("a", { class: "btn", href: "#/library" }, icon("upload", 16), "Add documents")));
}

// ------------------------------------------------------------------ ask
async function viewAsk() {
  let convs = await api("/api/conversations");
  const wrap = h("div", { class: "ask" });
  const thread = h("div", { class: "thread", "aria-live": "polite" });

  // conversation history (a column on wide screens, a drawer otherwise)
  const convBody = h("div", {});
  const convs$ = h("aside", { class: "convs", id: "ask-history", "aria-label": "Conversation history" },
    h("div", { class: "drawer-head" }, h("b", {}, "Conversations"), h("button", { class: "btn ghost sm right", "aria-label": "Close conversations", onclick: () => closeDrawer() }, icon("close", 16))),
    convBody);
  // sources for the current answer (a column on wide screens, a drawer otherwise)
  const evBody = h("div", {}, h("div", { class: "muted small" }, "After you ask, the documents behind the answer appear here, with the exact sentences highlighted."));
  const evidence = h("aside", { class: "evidence-panel", id: "ask-sources", "aria-label": "Sources for this answer" },
    h("div", { class: "drawer-head" }, h("b", {}, "Sources"), h("button", { class: "btn ghost sm right", "aria-label": "Close sources", onclick: () => closeDrawer() }, icon("close", 16))),
    evBody);

  const ta = h("textarea", { placeholder: "Ask a question…", rows: 2, "aria-label": "Your question", enterkeyhint: "send" });
  const projectSel = h("select", {}, h("option", { value: "" }, "All projects"), state.projects.map((p) => h("option", { value: p.project }, p.project)));
  const asOf = h("input", { type: "date" });
  const hist = h("input", { type: "checkbox" });
  const modeSel = h("select", {}, h("option", { value: "auto" }, "AI-written answer"), h("option", { value: "extractive" }, "Exact quotes only"));
  if (!state.settings?.llm_enabled) modeSel.value = "extractive";
  const sendBtn = h("button", { class: "btn primary send", "aria-label": "Send question" }, icon("arrow", 16), h("span", { class: "hide-sm" }, "Ask"));

  const newConv = () => { state.conv = null; thread.innerHTML = ""; thread.append(askIntro()); renderConvs(); closeDrawer(false); evBody.replaceChildren(h("div", { class: "muted small" }, "After you ask, the documents behind the answer appear here.")); sourcesBtn.lastChild.textContent = "Sources"; ta.focus(); };
  const histBtn = h("button", { class: "btn sm", "aria-controls": "ask-history", "aria-expanded": "false" }, icon("history", 15), "History");
  histBtn.addEventListener("click", () => openDrawer(convs$, histBtn));
  const sourcesBtn = h("button", { class: "btn sm sources-btn right", "aria-controls": "ask-sources", "aria-expanded": "false" }, icon("library", 15), h("span", {}, "Sources"));
  sourcesBtn.addEventListener("click", () => openDrawer(evidence, sourcesBtn));
  const chatbar = h("div", { class: "chatbar" }, histBtn, h("button", { class: "btn sm ghost", onclick: newConv }, icon("plus", 15), "New"), sourcesBtn);

  const renderConvs = () => {
    convBody.innerHTML = "";
    convBody.append(h("button", { class: "btn sm", style: { width: "100%", marginBottom: "10px" }, onclick: newConv }, icon("plus", 15), "New conversation"));
    if (!convs.length) convBody.append(h("div", { class: "small muted", style: { padding: "4px 6px" } }, "Your questions will be listed here."));
    convs.forEach((c) => convBody.append(clickable(h("div", { class: "item" + (c.id === state.conv ? " active" : ""), "aria-current": c.id === state.conv ? "true" : null },
      h("div", { class: "ellipsis small", style: { fontWeight: 550 } }, c.title), h("div", { class: "faint small" }, (c.messages / 2 | 0) === 1 ? "1 question" : `${c.messages / 2 | 0} questions`)), () => openConv(c.id))));
  };

  const askIntro = () => h("div", { class: "empty" }, h("span", { class: "ico" }, icon("ask", 24)), h("h3", {}, "Ask your organization's memory"),
    h("p", {}, "NOVA answers from your organization's documents. Each answer has numbered sources: click a number to see the exact sentence it came from."),
    h("div", { class: "suggest", style: { justifyContent: "center" } }, EXAMPLES.map((q) => h("button", { onclick: () => send(q) }, q))));

  const showEvidence = (res, focusRef) => {
    evBody.innerHTML = "";
    const cmap = {}; arr(res.citations).forEach((c) => { cmap[c.ref] = c; });
    const srcs = arr(res.sources);
    sourcesBtn.lastChild.textContent = srcs.length ? `Sources (${srcs.length})` : "Sources";
    if (!srcs.length) { evBody.append(h("div", { class: "muted small" }, "No documents matched this question.")); return; }
    evBody.append(h("div", { class: "small muted", style: { marginBottom: "10px" } }, "Highlighted text is the exact sentence the answer relies on."));
    srcs.forEach((s) => {
      const c = cmap[s.ref];
      const card = h("div", { class: "src-card" + (s.ref === focusRef ? " focus" : ""), id: `src-${s.ref}` },
        h("div", { class: "row small" }, h("span", { class: "cite", style: { cursor: "default" }, "aria-hidden": "true" }, s.ref.slice(1)), h("b", { class: "ellipsis" }, s.title)),
        h("div", { class: "row wrap small muted", style: { marginTop: "4px" } }, kindChip(s.kind), s.project ? h("span", { class: "chip" }, s.project) : null, fmtDate(s.date),
          s.superseded ? h("span", { class: "badge warn" }, "outdated version") : null, s.cited ? h("span", { class: "badge ok" }, "used in answer") : h("span", { class: "badge dim" }, "background")),
        highlight(s.text, c?.quote),
        c ? h("div", { class: `row small ${c.verified ? "ok-text" : "warn-text"}`, style: { marginTop: "6px", gap: "6px" } }, icon(c.verified ? "check" : "alert", 14),
          c.verified ? "Quote checked against the document" : "Quote could not be found word for word") : null,
        h("button", { class: "btn ghost sm link", style: { marginTop: "6px" }, onclick: () => openSource(s.source_id) }, "Open document", icon("arrow", 14)));
      evBody.append(card);
      const box = card.querySelector(".text"), mk = box?.querySelector("mark");
      if (mk) requestAnimationFrame(() => { box.scrollTop = Math.max(0, mk.offsetTop - 24); });
    });
    const mems = arr(res.memories);
    if (mems.length) {
      evBody.append(h("div", { class: "hr" }), h("b", {}, "Related key points"));
      mems.slice(0, 4).forEach((m) => evBody.append(h("div", { class: "item" }, h("div", { class: "row small" }, typeTag(m.type), m.status === "superseded" ? h("span", { class: "badge warn" }, "outdated") : null), h("div", { class: "small" }, m.statement), h("div", { class: "faint small" }, m.source_title))));
    }
    if (focusRef) {
      if (inDrawerMode(evidence)) openDrawer(evidence, sourcesBtn);
      setTimeout(() => $(`#src-${focusRef}`, evBody)?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" }), 80);
    }
  };

  const renderAnswer = (res) => {
    const citeState = {}; arr(res.citations).forEach((c) => { citeState[c.ref] = c.verified; });
    const bubble = h("div", { class: "bubble" }, renderMarkdown(res.answer, (ref) => showEvidence(res, ref), citeState));
    const method = {
      llm: h("span", { class: "badge", title: "Written by AI from your documents; each claim is checked against a quote" }, icon("spark", 12), "AI answer"),
      extractive: h("span", { class: "badge dim", title: "Sentences copied exactly from your documents" }, "Exact quotes"),
      abstain: h("span", { class: "badge warn" }, "Not in your documents"),
    }[res.method] || null;
    const g = num(res.grounding);
    const meta = h("div", { class: "meta small muted" }, method,
      res.method !== "abstain" ? h("span", { class: "gmeter", title: "Share of the answer backed by checked quotes" }, "Backed by sources", h("i", {}, h("b", { style: { width: pct(g), background: g >= 0.7 ? "var(--ok)" : g >= 0.4 ? "var(--warn)" : "var(--bad)" } })), pct(g)) : null,
      res.confidence && res.method === "llm" ? h("span", {}, `Confidence: ${res.confidence}`) : null,
      res.insufficient && res.method === "llm" ? h("span", { class: "badge warn" }, "Partial answer") : null,
      res.retrieval?.expanded_with ? h("span", {}, "Used your previous question for context") : null);
    const box = h("div", { class: "msg bot" }, bubble, meta);
    if (res.notice) box.append(h("div", { class: "small warn-text", style: { marginTop: "6px" } }, res.notice));
    if (arr(res.forgotten).length) {
      const f = h("div", { class: "forgot" }, h("div", { class: "label" }, icon("spark", 13), "You may have forgotten"));
      res.forgotten.forEach((d) => f.append(h("div", { style: { marginTop: "8px" } }, h("div", { class: "row wrap small" }, typeTag(d.target.type), h("span", { class: "muted" }, `${d.target.source_title} · ${fmtDate(d.target.date)}`)), h("div", {}, d.target.statement), h("div", { class: "small muted" }, d.explanation))));
      box.append(f);
    }
    if (arr(res.follow_ups).length) box.append(h("div", { class: "suggest", style: { marginTop: "10px" } }, h("span", { class: "small muted", style: { alignSelf: "center" } }, "Ask next:"), res.follow_ups.map((q) => h("button", { onclick: () => send(q) }, q))));
    return box;
  };

  async function send(q) {
    q = (q ?? ta.value).trim(); if (!q) { ta.focus(); return; }
    ta.value = ""; sendBtn.disabled = true;
    if (thread.querySelector(".empty")) thread.innerHTML = "";
    thread.append(h("div", { class: "msg user" }, q));
    const pending = h("div", { class: "msg bot", role: "status" }, h("div", { class: "bubble row muted" }, h("span", { class: "spinner" }), "Searching your documents and checking quotes…"));
    thread.append(pending); thread.scrollTop = thread.scrollHeight;
    try {
      const res = await api("/api/ask", { method: "POST", body: { question: q, conversation_id: state.conv, mode: modeSel.value, project: projectSel.value, as_of: asOf.value, include_history: hist.checked } });
      state.conv = res.conversation_id;
      pending.replaceWith(renderAnswer(res));
      showEvidence(res);
      convs = await api("/api/conversations"); renderConvs();
      refreshStatus();
    } catch (e) {
      pending.replaceWith(h("div", { class: "msg bot" }, h("div", { class: "bubble bad-text", role: "alert" }, `Sorry, that didn't work: ${e.message}`)));
    }
    sendBtn.disabled = false; thread.scrollTop = thread.scrollHeight;
    if (!matchMedia("(max-width: 640px)").matches) ta.focus();
  }

  async function openConv(id) {
    state.conv = id;
    closeDrawer(false);
    const c = await api(`/api/conversations/${id}`);
    thread.innerHTML = "";
    let last = null;
    arr(c.messages).forEach((m) => { if (m.role === "user") thread.append(h("div", { class: "msg user" }, m.content)); else { thread.append(renderAnswer(m.payload)); last = m.payload; } });
    if (last) showEvidence(last);
    renderConvs();
  }

  sendBtn.addEventListener("click", () => send());
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } });
  renderConvs();
  thread.append(askIntro());
  const options = h("details", { class: "more", style: { marginTop: "6px" } }, h("summary", {}, "Options"),
    h("div", { class: "options" },
      field("Project", projectSel),
      field("As of date", asOf, "Answer with what was known on that day"),
      field("Answer style", modeSel),
      h("label", { class: "check" }, hist, "Include outdated versions")));
  const composer = h("div", { class: "composer" },
    h("div", { class: "row", style: { alignItems: "stretch" } }, ta, sendBtn),
    h("div", { class: "row wrap" }, options, h("span", { class: "small faint right hide-sm" }, h("kbd", {}, "Enter"), " to send · ", h("kbd", {}, "Shift"), "+", h("kbd", {}, "Enter"), " new line")));
  wrap.append(convs$, h("div", { class: "chat" }, chatbar, thread, composer), evidence);
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const pendingQ = sessionStorage.getItem("nova.pending") || params.get("q");
  if (params.get("q")) history.replaceState(null, "", "#/ask");  // don't resend when the page re-renders
  if (pendingQ) { sessionStorage.removeItem("nova.pending"); setTimeout(() => send(pendingQ), 50); }
  return wrap;
}

// ------------------------------------------------------------------ discover
async function viewDiscover() {
  const [items, rawIns] = await Promise.all([api("/api/discoveries"), api("/api/insights")]);
  const ins = obj(rawIns);
  const root = h("div", { class: "page with-side" });
  const main = h("div", { class: "stack" });
  const radarText = h("textarea", { id: "radar-text", placeholder: "e.g. Our tablet app loses edits made offline when workers reconnect." });
  const radarProject = h("select", {}, h("option", { value: "" }, "Any project"), state.projects.map((p) => h("option", { value: p.project }, p.project)));
  const radarOut = h("div", { "aria-live": "polite" });
  const radarBtn = h("button", { class: "btn primary" }, icon("search", 16), "Search past work");
  radarBtn.addEventListener("click", async () => {
    if (radarText.value.trim().length < 10) { toast("Describe the problem or plan in a sentence or two", "bad"); radarText.focus(); return; }
    radarBtn.disabled = true; radarOut.innerHTML = ""; radarOut.append(loading());
    try {
      const res = await api("/api/radar", { method: "POST", body: { text: radarText.value, project: radarProject.value } });
      radarOut.innerHTML = "";
      if (!res.length) radarOut.append(h("div", { class: "muted small", style: { padding: "12px 0 0" } }, "Nothing similar found in past work. NOVA only shows strong matches rather than guessing."));
      else radarOut.append(h("div", { class: "section-title", style: { marginTop: "16px" } }, `What NOVA found (${res.length})`));
      res.forEach((r) => radarOut.append(discoveryCard({ id: r.id, kind: r.kind, score: r.score, signals: { ...r.signals, via_issue: r.via_issue }, explanation: r.explanation, status: "new",
        trigger_text: radarText.value, t_type: r.target.type, t_statement: r.target.statement, t_evidence: r.target.evidence, t_rationale: r.target.rationale, t_source_title: r.target.source_title, t_source_id: r.target.source_id, t_project: r.target.project, t_doc_date: r.target.date })));
      refreshCounts();
    } catch (e) { radarOut.innerHTML = ""; toast(e.message, "bad"); }
    radarBtn.disabled = false;
  });
  main.append(h("div", { class: "card" }, h("h3", {}, icon("search", 16), "Check before you start"),
    h("p", { class: "lead" }, "Describe a problem you're facing or something you plan to do. NOVA looks through every past project for fixes, decisions and lessons that apply."),
    h("label", { class: "sr-only", for: "radar-text" }, "Describe your problem or plan"), radarText,
    h("div", { class: "row wrap", style: { marginTop: "12px", alignItems: "flex-end" } }, field("Project (optional)", radarProject), h("span", { class: "right" }), radarBtn), radarOut));

  const tabs = h("div", { class: "tablist", role: "tablist", "aria-label": "Filter discoveries" });
  const feed = h("div", { role: "tabpanel" });
  const renderFeed = (status) => {
    feed.innerHTML = "";
    const list = items.filter((d) => (status === "all" ? true : d.status === status));
    if (!list.length) feed.append(h("div", { class: "card empty" }, h("h3", {}, status === "useful" ? "Nothing marked useful yet" : "Nothing new right now"),
      h("p", {}, "Discoveries appear automatically when a new document repeats an old problem or decision.")));
    list.forEach((d) => feed.append(discoveryCard(d)));
  };
  ["new", "useful", "all"].forEach((s, i) => {
    const b = h("button", { role: "tab", "aria-selected": i === 0 ? "true" : "false", class: i === 0 ? "active" : "" }, { new: "New", useful: "Marked useful", all: "All" }[s] + ` (${items.filter((d) => s === "all" || d.status === s).length})`);
    b.addEventListener("click", () => { tabs.querySelectorAll("button").forEach((x) => { x.classList.remove("active"); x.setAttribute("aria-selected", "false"); }); b.classList.add("active"); b.setAttribute("aria-selected", "true"); renderFeed(s); });
    tabs.append(b);
  });
  main.append(h("div", {}, h("div", { class: "section-title" }, "Found automatically"),
    h("p", { class: "lead", style: { margin: "0 0 8px" } }, "Each time a document is added, NOVA compares it with older ones and lists strong matches here."),
    h("div", { class: "tabs" }, tabs), feed));
  renderFeed("new");

  const side = h("div", { class: "stack" });
  const rec = h("div", { class: "card" }, h("h3", {}, "Problems that keep coming back"));
  const recurring = arr(ins.recurring_issues);
  if (!recurring.length) rec.append(h("div", { class: "muted small" }, "None found."));
  recurring.forEach((g) => {
    const it = h("div", { class: "item" }, h("div", { class: "row wrap small" }, h("span", { class: "badge bad" }, `${g.occurrences} documents`), h("span", { class: "muted" }, g.theme)));
    arr(g.items).forEach((m) => it.append(h("div", { class: "small" }, h("span", { class: "faint" }, `${fmtDate(m.date)} · ${m.project || "no project"}: `), m.statement)));
    rec.append(it);
  });
  const dormant = h("div", { class: "card" }, h("h3", {}, "Useful but never used"), h("p", { class: "lead" }, "Important knowledge nobody has looked at yet."));
  const dorm = arr(ins.dormant);
  if (!dorm.length) dormant.append(h("div", { class: "muted small" }, "Nothing here yet."));
  dorm.forEach((m) => dormant.append(clickable(h("div", { class: "item" }, h("div", { class: "row small" }, typeTag(m.type), h("span", { class: "faint right" }, fmtDate(m.mem_date || m.doc_date))), h("div", { class: "small" }, m.statement), h("div", { class: "faint small" }, m.source_title)), () => openSource(m.source_id))));
  side.append(h("div", { class: "card" }, h("h3", {}, icon("info", 16), "How NOVA decides"),
    h("p", { class: "small muted" }, "When a new document mentions a problem or a decision, NOVA compares it with older records from every project. It looks at:"),
    h("ul", { class: "small muted", style: { margin: "0 0 8px", paddingLeft: "18px" } },
      ["similar meaning", "the same unusual words", "the same people, teams or systems", "whether the old record actually helps (for example, a fix for the problem)", "how long it has been forgotten", "whether an old decision is being reversed"].map((x) => h("li", {}, x))),
    h("p", { class: "small muted", style: { margin: 0 } }, "Weak matches are hidden, so you only see the strong ones.")), rec, dormant);
  root.append(main, side);
  return root;
}

function discoveryCard(d) {
  const sig = d.signals || {};
  const kindLabel = { past_solution: "A fix from the past", lesson: "A lesson learned", past_decision: "An earlier decision", recurring_issue: "A problem seen before" }[d.kind] || d.kind;
  const score = Math.round(Math.min(1, d.score || 0) * 100);
  const card = h("article", { class: "disc" });
  card.append(h("div", { class: "head" },
    h("div", { class: "score", title: "How strongly the two records match (0–100)" }, h("div", { class: "score-ring", style: { "--p": score }, "aria-hidden": "true" }, score), h("span", { class: "sr-only" }, `Match strength ${score} out of 100`)),
    h("div", { style: { minWidth: 0 } }, h("b", {}, kindLabel), h("div", { class: "small muted" }, [sig.age_days ? `${sig.age_days} days older` : "", sig.cross_project ? "from another project" : ""].filter(Boolean).join(" · "))),
    h("span", { class: "right" }), sig.reversal ? h("span", { class: "badge warn" }, icon("alert", 12), "Reverses an earlier decision") : null,
    d.status !== "new" ? h("span", { class: `badge ${d.status === "useful" ? "ok" : "dim"}` }, d.status === "useful" ? "Marked useful" : "Dismissed") : null));
  const now = h("div", { class: "side" }, h("div", { class: "label" }, d.g_statement ? `New · ${d.g_source_title || ""}` : "New · what you described"),
    d.g_statement ? h("div", {}, typeTag(d.g_type), h("div", { style: { marginTop: "4px" } }, d.g_statement)) : h("div", {}, d.trigger_text),
    d.g_evidence ? h("blockquote", { class: "evidence" }, d.g_evidence) : null);
  const past = h("div", { class: "side past" }, h("div", { class: "label" }, `From the past · ${d.t_source_title} · ${fmtDate(d.t_doc_date || d.t_date)}`),
    h("div", { class: "row wrap" }, typeTag(d.t_type), d.t_project ? h("span", { class: "chip" }, d.t_project) : null),
    h("div", { style: { marginTop: "4px", fontWeight: 600 } }, d.t_statement),
    d.t_rationale ? h("div", { class: "small muted" }, `Why: ${d.t_rationale}`) : null,
    h("blockquote", { class: "evidence hl" }, d.t_evidence),
    sig.via_issue ? h("div", { class: "small muted", style: { marginTop: "6px" } }, "Found through a similar past problem: ", h("i", {}, `“${sig.via_issue.evidence}”`)) : null);
  card.append(h("div", { class: "pair" }, now, h("div", { class: "arrow", "aria-hidden": "true" }, icon("arrow", 20)), past));
  card.append(h("div", { class: "why" }, d.explanation));
  const sigs = [["Similar meaning", sig.semantic], ["Same words", sig.lexical], ["Same people or systems", sig.entities], ["Actually helps", sig.fit], ["Forgotten for a while", sig.forgotten]];
  const shared = [...(sig.shared_entities || []), ...(sig.shared_terms || [])].slice(0, 8);
  card.append(h("div", { class: "details" }, h("details", { class: "more" }, h("summary", {}, "Why this match?"),
    h("div", { class: "signals" }, sigs.map(([k, v]) => h("div", { class: "signal" }, h("span", {}, k), h("div", { class: "bar", "aria-hidden": "true" }, h("i", { style: { width: pct(v) } })), h("div", { class: "small" }, pct(v))))),
    shared.length ? h("div", { class: "row wrap small", style: { marginTop: "10px" } }, h("span", { class: "muted" }, "In common:"), shared.map((s) => h("span", { class: "chip" }, s))) : null)));
  const aiBox = h("div", {});
  if (d.ai_explanation) aiBox.append(aiExplain(d.ai_explanation));
  card.append(aiBox);
  const foot = h("div", { class: "foot" });
  if (d.id) {
    const explainBtn = h("button", { class: "btn sm" }, icon("spark", 14), "Explain with AI");
    if (!state.settings?.llm_enabled) { explainBtn.disabled = true; explainBtn.title = "AI is turned off"; }
    explainBtn.addEventListener("click", async () => {
      explainBtn.disabled = true; explainBtn.replaceChildren(h("span", { class: "spinner" }), "Thinking…");
      try { const r = await api(`/api/discoveries/${d.id}/explain`, { method: "POST" }); aiBox.innerHTML = ""; aiBox.append(aiExplain(r)); refreshStatus(); explainBtn.remove(); }
      catch (e) { toast(e.message, "bad"); explainBtn.disabled = false; explainBtn.replaceChildren(icon("spark", 14), "Explain with AI"); }
    });
    const fb = (status) => async () => {
      try { await api(`/api/discoveries/${d.id}/feedback`, { method: "POST", body: { status } }); }
      catch (e) { toast(e.message, "bad"); return; }
      toast(status === "useful" ? "Marked as useful. Thanks!" : "Dismissed", "ok"); d.status = status; card.style.opacity = status === "dismissed" ? 0.5 : 1; refreshCounts();
    };
    foot.append(h("button", { class: "btn sm primary", onclick: fb("useful") }, icon("check", 15), "Useful"),
      h("button", { class: "btn sm ghost", onclick: fb("dismissed") }, "Dismiss"), h("span", { class: "right" }),
      d.ai_explanation ? null : explainBtn, h("button", { class: "btn sm", onclick: () => openSource(d.t_source_id) }, "Open document"));
  } else foot.append(h("button", { class: "btn sm right", onclick: () => openSource(d.t_source_id) }, "Open document"));
  card.append(foot);
  return card;
}
const aiExplain = (r) => h("div", { class: "ai-box" }, h("div", {}, h("b", {}, "Why it matters: "), r.why_relevant), h("div", { style: { marginTop: "4px" } }, h("b", {}, "How to apply it: "), r.how_to_apply), r.caveats ? h("div", { class: "small muted", style: { marginTop: "4px" } }, `Keep in mind: ${r.caveats}`) : null);

// ------------------------------------------------------------------ memory
async function viewMemory() {
  const tab = new URLSearchParams(location.hash.split("?")[1] || "").get("tab") || "decisions";
  const root = h("div", { class: "page" });
  const tablist = h("div", { class: "tablist", role: "tablist", "aria-label": "Memory views" });
  const lead = h("p", { class: "lead", style: { margin: "0 0 14px" } });
  const body = h("div", { role: "tabpanel" });
  const projectSel = h("select", { "aria-label": "Project" }, h("option", { value: "" }, "All projects"), state.projects.map((p) => h("option", { value: p.project }, p.project)));
  const T = {
    decisions: ["Decisions", "Every decision found in your documents, with the reason and the exact quote."],
    timeline: ["Timeline", "What happened, month by month."],
    conflicts: ["Contradictions", "Places where documents disagree. Confirm which statement is right, or dismiss it."],
    units: ["All key points", "Search every decision, problem, fix, lesson and fact NOVA has found."],
    brief: ["Project summaries", "A one-page summary of each project."],
  };
  let current = tab in T ? tab : "decisions";
  const ctx = { pickProject: (p) => { projectSel.value = p; show(current); } };
  const show = async (id) => {
    current = id;
    tablist.querySelectorAll("button").forEach((b) => { const on = b.dataset.id === id; b.classList.toggle("active", on); b.setAttribute("aria-selected", on ? "true" : "false"); });
    lead.textContent = T[id][1];
    projectSel.style.display = id === "conflicts" ? "none" : "";
    body.innerHTML = ""; body.append(loading());
    try { const el = await MEMTABS[id](projectSel.value, ctx); body.innerHTML = ""; body.append(el); }
    catch (e) { body.innerHTML = ""; body.append(h("div", { class: "card empty" }, h("h3", {}, "Couldn't load this view"), h("p", {}, e.message))); }
  };
  Object.entries(T).forEach(([id, [label]]) => tablist.append(h("button", { role: "tab", "data-id": id, onclick: () => show(id) }, label)));
  projectSel.addEventListener("change", () => show(current));
  root.append(h("div", { class: "tabs" }, tablist, h("span", { class: "right" }), projectSel), lead, body);
  show(current);
  return root;
}

const MEMTABS = {
  async decisions(project) {
    const list = await api(`/api/decisions?project=${encodeURIComponent(project)}`);
    if (!list.length) return h("div", { class: "card empty" }, h("h3", {}, "No decisions yet"), h("p", {}, "Decisions appear here once documents that record them are added."));
    const wrap = h("div", { class: "col", style: { gap: "12px" } });
    list.forEach((d) => {
      const rel = arr(d.links).map((l) => h("span", { class: `badge ${l.relation === "contradicts" ? "warn" : "dim"}` }, l.relation === "supersedes" ? (l.direction === "out" ? "replaces an earlier decision" : "replaced later") : l.relation === "contradicts" ? "contradicted" : l.relation));
      wrap.append(h("article", { class: "card", style: d.status !== "current" ? { opacity: 0.65 } : {} },
        h("div", { class: "row wrap small" }, typeTag("decision"), d.project ? h("span", { class: "chip" }, d.project) : null, h("span", { class: "muted" }, fmtDate(d.date)), rel, d.status !== "current" ? h("span", { class: "badge warn" }, "outdated") : null),
        h("div", { style: { fontSize: "16px", fontWeight: 600, margin: "8px 0 4px" } }, d.statement),
        d.rationale ? h("div", {}, h("span", { class: "muted" }, "Why: "), d.rationale) : h("div", { class: "faint small" }, "No reason was written down. Worth asking the people involved."),
        h("blockquote", { class: "evidence" }, d.evidence),
        h("div", { class: "row wrap small", style: { marginTop: "8px" } }, d.authors ? h("span", { class: "faint" }, `People involved: ${d.authors}`) : null,
          h("button", { class: "btn ghost sm link right", onclick: () => openSource(d.source_id) }, d.source_title, icon("arrow", 14)))));
    });
    return wrap;
  },
  async timeline(project) {
    const ev = await api(`/api/timeline?project=${encodeURIComponent(project)}`);
    if (!ev.length) return h("div", { class: "card empty" }, h("h3", {}, "No dated events yet"));
    const tl = h("div", { class: "tl card" });
    let month = "";
    ev.forEach((e) => {
      const m = (e.d || "").slice(0, 7);
      if (m !== month) { month = m; tl.append(h("div", { class: "month" }, m ? new Date(m + "-01T00:00:00").toLocaleDateString(undefined, { month: "long", year: "numeric" }) : "Undated")); }
      tl.append(h("div", { class: `ev t-${e.type} ${e.status}` }, h("div", { class: "row wrap small" }, typeTag(e.type), e.project ? h("span", { class: "chip" }, e.project) : null, h("span", { class: "faint" }, fmtDate(e.d)), e.status === "superseded" ? h("span", { class: "badge dim" }, "outdated") : null),
        h("div", { class: "txt" }, e.title),
        h("button", { class: "btn ghost sm link", style: { minHeight: "30px" }, onclick: () => openSource(e.source_id) }, e.source_title)));
    });
    return tl;
  },
  async conflicts() {
    const list = await api("/api/conflicts");
    if (!list.length) return h("div", { class: "card empty" }, h("span", { class: "ico" }, icon("check", 24)), h("h3", {}, "No contradictions found"), h("p", {}, "NOVA checks every new document against what it already knows, for changed numbers, retractions and incompatible choices."));
    const wrap = h("div", { class: "col", style: { gap: "12px" } });
    list.forEach((c) => {
      const det = obj(c.detail);
      const aNewer = det.newer_memory === c.a_id;
      const side = (p, newer) => h("div", { class: "side" }, h("div", { class: "row wrap small" }, h("b", {}, c[`${p}_source_title`]), newer ? h("span", { class: "badge ok" }, "newer") : h("span", { class: "badge dim" }, "older")),
        h("div", { class: "small muted" }, fmtDate(c[`${p}_date`])), h("div", { style: { marginTop: "4px" } }, c[`${p}_statement`]), h("blockquote", { class: "evidence" }, c[`${p}_evidence`]));
      const aiBox = h("div", {});
      if (det.ai) aiBox.append(verdictBox(det.ai));
      const verifyBtn = h("button", { class: "btn sm" }, icon("spark", 14), "Check with AI");
      if (!state.settings?.llm_enabled) { verifyBtn.disabled = true; verifyBtn.title = "AI is turned off"; }
      verifyBtn.addEventListener("click", async () => { verifyBtn.disabled = true; try { const r = await api(`/api/conflicts/${c.id}/verify`, { method: "POST" }); aiBox.innerHTML = ""; aiBox.append(verdictBox(r)); refreshStatus(); verifyBtn.remove(); } catch (e) { toast(e.message, "bad"); verifyBtn.disabled = false; } });
      const status = h("span", { class: "badge dim" }, c.status === "open" ? "to review" : c.status);
      const resolve = (st) => async () => {
        try { await api(`/api/conflicts/${c.id}/resolve`, { method: "POST", body: { status: st } }); }
        catch (e) { toast(e.message, "bad"); return; }
        toast(st === "confirmed" ? "Confirmed: the newer statement is now the correct one" : "Dismissed: not a real contradiction", "ok");
        status.textContent = st; card.style.opacity = 0.55; refreshCounts();
      };
      const card = h("article", { class: "disc" }, h("div", { class: "head" }, h("span", { class: "badge warn" }, icon("alert", 12), "Contradiction"), h("b", { style: { minWidth: 0 } }, det.reason), h("span", { class: "right" }), status),
        h("div", { class: "pair" }, side("a", aNewer), h("div", { class: "arrow warn-text", "aria-label": "disagrees with" }, "≠"), side("b", !aNewer)), aiBox,
        h("div", { class: "foot" }, arr(det.context).map((x) => h("span", { class: "chip" }, x)), h("span", { class: "right" }), det.ai ? null : verifyBtn,
          h("button", { class: "btn sm primary", onclick: resolve("confirmed") }, "Yes, they disagree"), h("button", { class: "btn sm ghost", onclick: resolve("dismissed") }, "Not a contradiction")));
      wrap.append(card);
    });
    return wrap;
  },
  async units(project) {
    const typeSel = h("select", { "aria-label": "Type" }, h("option", { value: "" }, "All types"), ["decision", "issue", "solution", "lesson", "action", "event", "fact"].map((t) => h("option", { value: t }, t)));
    const q = h("input", { type: "search", placeholder: "Search key points…", "aria-label": "Search key points", style: { flex: 1, minWidth: "160px" } });
    const out = h("div", { "aria-live": "polite" });
    const load = async () => {
      out.innerHTML = ""; out.append(loading());
      const rows = await api(`/api/memories?type=${typeSel.value}&project=${encodeURIComponent(project)}&q=${encodeURIComponent(q.value)}&limit=150`);
      out.innerHTML = "";
      if (!rows.length) { out.append(h("div", { class: "card empty" }, h("h3", {}, "No matching key points"), h("p", {}, "Try other words or choose “All types”."))); return; }
      const tbl = h("table", { class: "tbl" }, h("thead", {}, h("tr", {}, h("th", { class: "hide-sm" }, "Type"), h("th", {}, "Key point"), h("th", { class: "hide-md" }, "Document"), h("th", {}, "Status"))), h("tbody", {}));
      rows.forEach((m) => tbl.tBodies[0].append(clickable(h("tr", {}, h("td", { class: "hide-sm" }, typeTag(m.type)),
        h("td", {}, m.statement, m.rationale ? h("div", { class: "small muted" }, `Why: ${m.rationale}`) : null, h("div", { class: "sub-line small faint" }, `${m.source_title} · ${fmtDate(m.mem_date)}`)),
        h("td", { class: "small muted hide-md" }, m.source_title, h("div", { class: "faint" }, fmtDate(m.mem_date))), h("td", {}, h("span", { class: `badge ${m.status === "current" ? "ok" : "warn"}` }, statusLabel(m.status)))), () => openSource(m.source_id))));
      out.append(h("div", { class: "card", style: { padding: "6px 10px" } }, h("div", { class: "small muted", style: { padding: "8px 10px 0" } }, `${rows.length} key points · click one to open its document`), tbl));
    };
    typeSel.addEventListener("change", load);
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") load(); });
    load();
    return h("div", {}, h("div", { class: "row wrap", style: { marginBottom: "12px" } }, typeSel, q, h("button", { class: "btn", onclick: load }, icon("search", 15), "Search")), out);
  },
  async brief(project, ctx) {
    if (!project) {
      if (!state.projects.length) return h("div", { class: "card empty" }, h("h3", {}, "No projects yet"));
      const wrap = h("div", { class: "grid g3" });
      state.projects.forEach((p) => wrap.append(clickable(h("div", { class: "card" },
        h("b", {}, p.project), h("div", { class: "small muted" }, `${p.n} documents · ${fmtDate(p.first)} to ${fmtDate(p.last)}`)), () => ctx.pickProject(p.project))));
      return h("div", {}, h("p", { class: "muted" }, "Choose a project to see its summary."), wrap);
    }
    const b = await api(`/api/projects/${encodeURIComponent(project)}/brief`);
    const wrap = h("div", { class: "col", style: { gap: "14px" } });
    const aiArea = h("div", {});
    const aiBtn = h("button", { class: "btn primary" }, icon("spark", 15), "Write a summary with AI");
    if (!state.settings?.llm_enabled) { aiBtn.disabled = true; aiBtn.title = "AI is turned off"; }
    aiBtn.addEventListener("click", async () => {
      aiBtn.disabled = true; aiArea.innerHTML = ""; aiArea.append(loading());
      try {
        const r = await api(`/api/projects/${encodeURIComponent(project)}/brief?ai=true`);
        aiArea.innerHTML = "";
        if (!r.ai) { aiArea.append(h("div", { class: "muted" }, r.ai_error || "The AI summary isn't available right now.")); return; }
        const list = (title, items) => arr(items).length ? h("div", {}, h("b", {}, title), h("ul", {}, items.map((x) => h("li", {}, x)))) : null;
        aiArea.append(h("div", { class: "card" }, h("h3", {}, icon("spark", 15), `AI summary: ${project}`), h("p", {}, r.ai.overview || ""), list("Key decisions", r.ai.key_decisions), list("Open risks", r.ai.open_risks), list("Lessons", r.ai.lessons),
          h("div", { class: "faint small" }, "Codes like [M12] refer to the key points listed below.")));
        refreshStatus();
      } catch (e) { aiArea.innerHTML = ""; toast(e.message, "bad"); }
      aiBtn.disabled = false;
    });
    wrap.append(h("div", { class: "row wrap" }, h("h3", { style: { margin: 0 } }, `${project}: ${b.units} key points`), h("span", { class: "right" }), aiBtn), aiArea);
    const grid = h("div", { class: "grid g2" });
    for (const [t, items] of Object.entries(obj(b.structured))) {
      const c = h("div", { class: "card" }, h("h3", {}, typeTag(t), h("span", { class: "hint" }, items.length)));
      if (!items.length) c.append(h("div", { class: "faint small" }, "None"));
      items.forEach((m) => c.append(h("div", { class: "item" }, h("div", { class: "small" }, h("span", { class: "faint" }, `[M${m.id}] ${fmtDate(m.d)} · `), m.statement))));
      grid.append(c);
    }
    wrap.append(grid);
    return wrap;
  },
};
const verdictBox = (r) => h("div", { class: "ai-box" }, h("b", {}, `AI check: ${r.verdict}`), r.which_is_current && r.which_is_current !== "unknown" ? ` · the ${r.which_is_current === "A" ? "first" : "second"} statement is current` : "", h("div", { style: { marginTop: "4px" } }, r.explanation));

// ------------------------------------------------------------------ documents
async function viewLibrary() {
  const sources = await api("/api/sources");
  const root = h("div", { class: "page with-side" });
  const listCard = h("div", { class: "card", style: { padding: "8px 12px" } });
  const filterQ = h("input", { type: "search", placeholder: "Search by title or project…", "aria-label": "Search documents", style: { flex: 1, minWidth: "160px" } });
  const kinds = ["document", "meeting", "email", "report", "incident", "note"];
  const kindSel = h("select", { "aria-label": "Document type" }, h("option", { value: "" }, "All types"), kinds.map((k) => h("option", { value: k }, k)));
  const count = h("span", { class: "small muted" });
  const renderList = () => {
    listCard.innerHTML = "";
    const rows = sources.filter((s) => (!kindSel.value || s.kind === kindSel.value) && (!filterQ.value || `${s.title} ${s.project || ""} ${s.summary || ""}`.toLowerCase().includes(filterQ.value.toLowerCase())));
    count.textContent = rows.length === sources.length ? `${sources.length} documents` : `${rows.length} of ${sources.length} documents`;
    if (!rows.length) { listCard.append(sources.length ? h("div", { class: "empty" }, h("h3", {}, "No matching documents"), h("p", {}, "Try a different search or type.")) : emptyLibrary()); return; }
    const tbl = h("table", { class: "tbl" }, h("thead", {}, h("tr", {}, h("th", {}, "Document"), h("th", { class: "hide-md" }, "Type"), h("th", { class: "hide-md" }, "Project"), h("th", { class: "hide-sm" }, "Date"), h("th", { class: "hide-md" }, "Key points"), h("th", {}, h("span", { class: "sr-only" }, "Labels")))), h("tbody", {}));
    rows.forEach((s) => tbl.tBodies[0].append(clickable(h("tr", {},
      h("td", {}, h("div", { style: { fontWeight: 600 } }, s.title), h("div", { class: "small muted clamp-2", style: { maxWidth: "560px" } }, s.summary),
        h("div", { class: "sub-line small faint" }, [s.kind, s.project, fmtDate(s.doc_date)].filter(Boolean).join(" · "))),
      h("td", { class: "hide-md" }, kindChip(s.kind)), h("td", { class: "small hide-md" }, s.project || "—"), h("td", { class: "small muted hide-sm", style: { whiteSpace: "nowrap" } }, fmtDate(s.doc_date)), h("td", { class: "small hide-md" }, s.memories),
      h("td", {}, h("div", { class: "row wrap", style: { gap: "6px" } }, s.version > 1 ? h("span", { class: "badge", title: "Newer version of an earlier document" }, `v${s.version}`) : null, s.superseded_by ? h("span", { class: "badge warn" }, "outdated") : null,
        s.visibility !== "all" ? h("span", { class: "badge dim", title: `Visible to: ${VISIBILITY[s.visibility] || s.visibility}` }, icon("lock", 12), s.visibility === "leadership" ? "Leadership" : "Team") : null,
        s.extraction === "llm" ? h("span", { class: "badge ok", title: "Key points found with AI help, each checked against a quote" }, "AI") : null))), () => openSource(s.id))));
    listCard.append(tbl);
  };
  filterQ.addEventListener("input", renderList); kindSel.addEventListener("change", renderList);
  renderList();

  // ---- add documents
  const meta = {
    project: h("input", { placeholder: "e.g. Atlas", list: "projects-dl" }),
    kind: h("select", {}, h("option", { value: "" }, "Detect automatically"), kinds.map((k) => h("option", { value: k }, k))),
    doc_date: h("input", { type: "date" }),
    visibility: h("select", {}, Object.entries(VISIBILITY).map(([v, l]) => h("option", { value: v }, l))),
  };
  const useLlm = h("input", { type: "checkbox" });
  useLlm.checked = !!(state.settings?.llm_enabled && state.settings?.llm_extraction);
  if (!state.settings?.llm_enabled) useLlm.disabled = true;
  const dl = h("datalist", { id: "projects-dl" }, state.projects.map((p) => h("option", { value: p.project })));
  const results = h("div", { class: "col", "aria-live": "polite" });
  const fileIn = h("input", { type: "file", multiple: true, class: "sr-only", tabindex: "-1", "aria-hidden": "true", accept: arr(state.settings?.supported_extensions).join(",") });
  const dropLabel = h("b", {}, "Choose files or drop them here");
  const drop = h("button", { type: "button", class: "drop" }, icon("upload", 26), dropLabel, h("span", { class: "small" }, "PDF, Word, text, Markdown, HTML, CSV, JSON, meeting transcripts and emails"));
  drop.addEventListener("click", () => fileIn.click());
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload(e.dataTransfer.files); });
  fileIn.addEventListener("change", () => upload(fileIn.files));

  const showResult = (r) => results.prepend(h("div", { class: "card", style: { padding: "12px 14px" } }, r.error ? h("div", { class: "row bad-text small", style: { alignItems: "flex-start" } }, icon("alert", 16), `${r.filename || r.title}: ${r.error}`) :
    h("div", { class: "small" }, h("div", { class: "row" }, icon("check", 16), h("b", {}, r.title)), r.duplicate ? h("div", { class: "muted" }, "Already in memory, nothing changed.") : h("div", { class: "muted", style: { marginTop: "4px" } },
      `Found ${r.memories} key points (${extractionLabel(r.extraction)}) and ${r.entities} people, projects or tools.`, r.version > 1 ? " This is a newer version; the earlier copy is kept as outdated." : "",
      r.conflicts ? h("div", { class: "row warn-text", style: { marginTop: "4px" } }, icon("alert", 14), `${r.conflicts} contradiction(s) with what NOVA already knew`) : null,
      r.discoveries ? h("div", { class: "row", style: { marginTop: "4px", color: "var(--accent-2)" } }, icon("spark", 14), `${r.discoveries} link(s) to forgotten knowledge`) : null))));
  async function upload(files) {
    if (!files?.length) return;
    const fd = new FormData();
    [...files].forEach((f) => fd.append("files", f));
    Object.entries(meta).forEach(([k, el]) => fd.append(k, el.value));
    fd.append("use_llm", useLlm.checked ? "true" : "false");
    drop.disabled = true; drop.classList.add("over"); dropLabel.textContent = `Reading ${files.length} file(s)…`;
    try { const r = await api("/api/sources/upload", { method: "POST", body: fd }); r.results.forEach(showResult); await afterIngest(); }
    catch (e) { toast(e.message, "bad"); }
    drop.disabled = false; drop.classList.remove("over"); dropLabel.textContent = "Choose files or drop them here"; fileIn.value = "";
  }
  const pasteTitle = h("input", { placeholder: "e.g. Sprint 15 retro notes" });
  const pasteText = h("textarea", { placeholder: "Paste meeting notes, an email thread, a decision…", rows: 6 });
  const pasteBtn = h("button", { class: "btn primary" }, "Add to memory");
  pasteBtn.addEventListener("click", async () => {
    if (!pasteText.value.trim()) { toast("Paste some text first", "bad"); pasteText.focus(); return; }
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
  const addCard = h("div", { class: "card" }, h("h3", {}, icon("upload", 16), "Add documents"),
    h("p", { class: "lead" }, "NOVA reads each document, finds the decisions, problems, fixes and lessons in it, and links it to older ones."),
    drop, fileIn,
    h("details", { class: "more", style: { marginTop: "12px" } }, h("summary", {}, "Details (optional)"),
      h("div", { class: "grid g2", style: { gap: "10px", marginTop: "8px" } }, field("Project", meta.project), field("Type", meta.kind), field("Date written", meta.doc_date, "Leave empty to detect it"), field("Who can see it", meta.visibility)), dl,
      h("label", { class: "check", style: { marginTop: "10px" }, title: useLlm.disabled ? "AI is turned off" : "" }, useLlm, "Use AI to find key points"),
      h("div", { class: "help" }, "Every key point must quote the document word for word, with or without AI.")),
    h("div", { class: "hr" }),
    h("details", { class: "more" }, h("summary", {}, "Or paste text instead"),
      h("div", { class: "col", style: { marginTop: "8px" } }, field("Title", pasteTitle), field("Text", pasteText), h("div", {}, pasteBtn))));
  root.append(
    h("div", { class: "col" }, h("div", { class: "row wrap" }, filterQ, kindSel, h("span", { class: "right" }), count), listCard),
    h("div", { class: "stack first-sm" }, addCard, results));
  return root;
}

async function openSource(id) {
  let s;
  try { s = await api(`/api/sources/${id}`); } catch (e) { return toast(e.message, "bad"); }
  const body = h("div", { class: "stack" });
  body.append(h("div", { class: "row wrap small" }, kindChip(s.kind), s.project ? h("span", { class: "chip" }, s.project) : null, h("span", { class: "muted" }, fmtDate(s.doc_date)), s.authors ? h("span", { class: "muted" }, `· ${s.authors}`) : null,
    h("span", { class: "badge" }, `version ${s.version}`), s.superseded_by ? h("span", { class: "badge warn" }, "outdated") : null,
    s.visibility && s.visibility !== "all" ? h("span", { class: "badge dim" }, icon("lock", 12), VISIBILITY[s.visibility] || s.visibility) : null,
    h("span", { class: "badge dim" }, `read ${extractionLabel(s.extraction) === "automatic" ? "automatically" : "with AI help"}`)));
  if (s.superseded_by) body.append(h("div", { class: "demo-banner", style: { borderRadius: "10px", border: 0 } }, icon("info", 16), "A newer version of this document exists. NOVA answers from the newest one."));
  if (s.document) {
    const dl = h("button", { class: "btn sm" }, icon("upload", 14), `Download original (${(s.document.size / 1024).toFixed(1)} KB)`);
    dl.querySelector("svg").style.transform = "rotate(180deg)";
    dl.addEventListener("click", () => downloadOriginal(id, s.document.filename).catch((e) => toast(e.message, "bad")));
    body.append(h("div", { class: "row wrap" }, dl));
  }
  if (s.summary) body.append(h("div", { class: "card", style: { padding: "12px 14px" } }, h("b", { class: "small" }, "Summary  "), s.summary));
  if (arr(s.versions).length > 1) {
    const v = h("div", { class: "card" }, h("h3", {}, "Versions"), h("p", { class: "lead" }, "Older versions are kept for history. Compare them to see what changed."));
    const diffArea = h("div", {});
    s.versions.forEach((x, i) => v.append(h("div", { class: "row wrap small item", style: { flexDirection: "row" } }, h("b", {}, `Version ${x.version}`), fmtDate(x.doc_date),
      x.id === s.id ? h("span", { class: "badge" }, "you are viewing this") : h("button", { class: "btn ghost sm", onclick: () => { closeModals(); openSource(x.id); } }, "Open"),
      x.superseded_by ? h("span", { class: "badge warn" }, "outdated") : h("span", { class: "badge ok" }, "current"),
      i > 0 ? h("button", { class: "btn sm right", onclick: async () => { try { const d = await api(`/api/sources/${x.id}/diff?against=${s.versions[i - 1].id}`); diffArea.innerHTML = ""; diffArea.append(renderDiff(d)); } catch (e) { toast(e.message, "bad"); } } }, `What changed in v${x.version}?`) : null)));
    v.append(diffArea);
    body.append(v);
  }
  const byType = {};
  arr(s.memories).forEach((m) => (byType[m.type] ||= []).push(m));
  const mem = h("div", { class: "card" }, h("h3", {}, `Key points (${arr(s.memories).length})`, h("span", { class: "hint" }, "each backed by an exact quote")));
  Object.entries(byType).forEach(([t, items]) => { mem.append(h("div", { style: { margin: "10px 0 4px" } }, typeTag(t))); items.forEach((m) => mem.append(h("div", { class: "item" }, h("div", { class: "row", style: { alignItems: "flex-start" } }, h("span", {}, m.statement), m.status !== "current" ? h("span", { class: "badge warn right" }, statusLabel(m.status)) : null), m.rationale ? h("div", { class: "small muted" }, `Why: ${m.rationale}`) : null))); });
  if (!arr(s.memories).length) mem.append(h("div", { class: "faint small" }, "No decisions, problems or lessons were found in this document."));
  body.append(mem);
  if (arr(s.entities).length) body.append(h("div", { class: "card" }, h("h3", {}, "People, projects and tools mentioned"), h("div", { class: "row wrap" }, s.entities.map((e) => h("span", { class: "chip", title: e.type }, h("span", { class: `t-${e.type === "person" ? "event" : e.type === "technology" ? "decision" : e.type === "project" ? "solution" : "fact"}`, "aria-hidden": "true" }, "●"), e.name)))));
  body.append(h("details", { class: "card more" }, h("summary", {}, "Show the full text"), h("div", { class: "fulltext" }, s.content)));
  const del = h("button", { class: "btn sm danger" }, "Delete this document");
  del.addEventListener("click", async () => {
    if (!confirm(`Delete “${s.title}” and everything NOVA learned from it? This can't be undone.`)) return;
    try { await api(`/api/sources/${id}`, { method: "DELETE" }); } catch (e) { toast(e.message, "bad"); return; }
    toast("Document deleted", "ok"); closeModals(); await loadProjects(); refreshCounts(); route();
  });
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
  if (arr(d.changed_memories).length) {
    box.append(h("div", { class: "small muted", style: { margin: "8px 0" } }, "What changed:"));
    d.changed_memories.forEach((c) => box.append(h("div", { class: "item small" }, h("div", { class: "bad-text" }, `Before: ${c.old_statement}`), h("div", { class: "ok-text" }, `After: ${c.new_statement}`))));
  }
  const pre = h("div", { class: "diff" });
  arr(d.diff).forEach((l) => pre.append(h("span", { class: l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : "" }, l + "\n")));
  box.append(h("details", { class: "more" }, h("summary", {}, "Show line-by-line changes"), pre));
  return box;
}

// ------------------------------------------------------------------ connections (graph)
const TYPE_VAR = { person: "--event", project: "--solution", technology: "--decision", team: "--lesson", org: "--issue", topic: "--fact" };
const TYPE_LABEL = { person: "Person", project: "Project", technology: "Tool or tech", team: "Team", org: "Organization", topic: "Topic" };
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

async function viewGraph() {
  const g = await api("/api/graph");
  const wrap = h("div", { class: "graph-wrap" });
  const holder = h("div", { class: "graph-holder" });
  const canvas = h("canvas", { role: "img", "aria-label": "Map of people, projects and tools. Use the list beside it to explore with a keyboard." });
  const side = h("div", { class: "graph-side" });
  const legend = h("div", { class: "legend", "aria-hidden": "true" }, h("div", {}, Object.entries(TYPE_VAR).map(([k, v]) => h("span", {}, h("i", { style: { background: `var(${v})` } }), TYPE_LABEL[k]))));
  holder.append(canvas, legend);
  wrap.append(holder, side);
  const intro = () => h("div", {}, h("h3", { style: { margin: "0 0 6px" } }, "Explore connections"),
    h("p", { class: "small muted" }, "Each dot is a person, project, team or tool. Lines join things that appear in the same documents. Tap a dot, or pick a name below, to see where it's mentioned."));
  if (!arr(g.nodes).length) { side.append(intro(), h("div", { class: "empty" }, h("h3", {}, "Nothing to show yet"), h("p", {}, "Add documents to build the map."))); return wrap; }

  const nodes = g.nodes.map((n, i) => ({ ...n, x: Math.cos(i) * 200 + (Math.random() - 0.5) * 50, y: Math.sin(i) * 200 + (Math.random() - 0.5) * 50, vx: 0, vy: 0, r: 4 + Math.sqrt(n.weight) * 3 }));
  const idx = new Map(nodes.map((n) => [n.id, n]));
  // dense graphs: keep only repeated co-occurrences so structure stays readable
  const minW = g.edges.length > 160 ? 2 : 1;
  const edges = arr(g.edges).filter((e) => e.weight >= minW).map((e) => ({ a: idx.get(e.source), b: idx.get(e.target), w: e.weight })).filter((e) => e.a && e.b);
  // hide entities left without any visible connection
  const linked = new Set(edges.flatMap((e) => [e.a, e.b]));
  for (let i = nodes.length - 1; i >= 0; i--) if (!linked.has(nodes[i]) && nodes.length > 12) nodes.splice(i, 1);
  let view = { x: 0, y: 0, k: 1 }, selected = null, drag = null, hover = null, alpha = 1, pan = null, downAt = null;
  const ctx = canvas.getContext("2d");
  let theme = {};
  const readTheme = () => { theme = { label: cssVar("--text-2"), edge: cssVar("--accent-rgb") || "79,70,229", ring: cssVar("--text"), colors: Object.fromEntries(Object.entries(TYPE_VAR).map(([k, v]) => [k, cssVar(v) || "#888"])) }; };
  readTheme();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", readTheme);
  const size = () => { const r = holder.getBoundingClientRect(); canvas.width = Math.max(1, r.width * devicePixelRatio); canvas.height = Math.max(1, r.height * devicePixelRatio); };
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
    draw(); if (document.body.contains(canvas)) requestAnimationFrame(tick); else ro.disconnect();
  }
  function draw() {
    const W = canvas.width, H = canvas.height, dpr = devicePixelRatio;
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, W, H);
    ctx.setTransform(view.k * dpr, 0, 0, view.k * dpr, W / 2 + view.x * dpr, H / 2 + view.y * dpr);
    const focus = selected || hover; const nb = focus ? neighbours(focus) : null;
    for (const e of edges) { const on = !nb || (nb.has(e.a) && nb.has(e.b) && (e.a === focus || e.b === focus)); ctx.strokeStyle = on ? `rgba(${theme.edge},${Math.min(0.75, 0.18 + e.w * 0.12)})` : `rgba(${theme.edge},.05)`; ctx.lineWidth = Math.min(4, 0.6 + e.w * 0.5) / view.k; ctx.beginPath(); ctx.moveTo(e.a.x, e.a.y); ctx.lineTo(e.b.x, e.b.y); ctx.stroke(); }
    for (const n of nodes) {
      const dim = nb && !nb.has(n);
      ctx.globalAlpha = dim ? 0.18 : 1; ctx.fillStyle = theme.colors[n.type] || theme.colors.topic; ctx.beginPath(); ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2); ctx.fill();
      if (n === selected) { ctx.strokeStyle = theme.ring; ctx.lineWidth = 2.5 / view.k; ctx.stroke(); }
      if (!dim && (n.weight >= 2 || nb || view.k > 1.4)) { ctx.fillStyle = theme.label; ctx.font = `${12 / view.k}px Segoe UI, system-ui, sans-serif`; ctx.fillText(n.name, n.x + n.r + 3, n.y + 4); }
      ctx.globalAlpha = 1;
    }
  }
  const toWorld = (ev) => { const r = canvas.getBoundingClientRect(); return { x: (ev.clientX - r.left - r.width / 2 - view.x) / view.k, y: (ev.clientY - r.top - r.height / 2 - view.y) / view.k }; };
  const pick = (p, touch) => { const extra = (touch ? 12 : 4) / view.k; return nodes.find((n) => (n.x - p.x) ** 2 + (n.y - p.y) ** 2 <= (n.r + extra) ** 2); };
  canvas.addEventListener("pointerdown", (ev) => {
    canvas.setPointerCapture(ev.pointerId);
    const n = pick(toWorld(ev), ev.pointerType !== "mouse");
    downAt = { x: ev.clientX, y: ev.clientY, n };
    if (n) { drag = n; alpha = Math.max(alpha, 0.3); } else pan = { x: ev.clientX - view.x, y: ev.clientY - view.y };
  });
  canvas.addEventListener("pointermove", (ev) => {
    const p = toWorld(ev);
    if (drag) { drag.x = p.x; drag.y = p.y; }
    else if (pan) { view.x = ev.clientX - pan.x; view.y = ev.clientY - pan.y; }
    else if (ev.pointerType === "mouse") { hover = pick(p, false) || null; canvas.style.cursor = hover ? "pointer" : "grab"; }
  });
  const end = (ev) => {
    if (downAt && downAt.n && Math.hypot(ev.clientX - downAt.x, ev.clientY - downAt.y) < 8) select(downAt.n);
    drag = null; pan = null; downAt = null;
  };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", () => { drag = null; pan = null; downAt = null; });
  canvas.addEventListener("wheel", (ev) => { ev.preventDefault(); zoom(ev.deltaY < 0 ? 1.1 : 0.9); }, { passive: false });
  const zoom = (f) => { view.k = Math.max(0.3, Math.min(4, view.k * f)); };
  holder.append(h("div", { class: "graph-tools" },
    h("button", { class: "icon-btn", "aria-label": "Zoom in", title: "Zoom in", onclick: () => zoom(1.25) }, icon("plus", 18)),
    h("button", { class: "icon-btn", "aria-label": "Zoom out", title: "Zoom out", onclick: () => zoom(0.8) }, icon("minus", 18)),
    h("button", { class: "icon-btn", "aria-label": "Reset view", title: "Reset view", onclick: () => { view = { x: 0, y: 0, k: 1 }; selected = null; showIntro(); } }, icon("target", 18))));

  const showIntro = () => {
    side.replaceChildren(intro());
    const top = [...nodes].sort((a, b) => b.weight - a.weight).slice(0, 14);
    side.append(h("b", { class: "small" }, "Most connected"), h("div", { class: "row wrap", style: { marginTop: "8px", gap: "6px" } },
      top.map((n) => h("button", { class: "chip click", onclick: () => select(n) }, h("span", { style: { color: `var(${TYPE_VAR[n.type] || "--fact"})` }, "aria-hidden": "true" }, "●"), n.name))));
  };
  async function select(n) {
    selected = n; side.innerHTML = ""; side.append(loading());
    let e;
    try { e = await api(`/api/entities/${n.id}`); } catch (err) { side.innerHTML = ""; toast(err.message, "bad"); showIntro(); return; }
    side.innerHTML = "";
    side.append(h("button", { class: "btn ghost sm", style: { paddingLeft: 0, marginBottom: "6px" }, onclick: () => { selected = null; showIntro(); } }, "← All connections"));
    side.append(h("div", { class: "row" }, h("h3", { style: { margin: 0 } }, e.name), h("span", { class: "chip right" }, TYPE_LABEL[e.type] || e.type)));
    side.append(h("div", { class: "small muted", style: { margin: "6px 0 12px" } }, `Mentioned in ${arr(e.sources).length} documents`));
    if (arr(e.related).length) side.append(h("b", { class: "small" }, "Often mentioned with"), h("div", { class: "row wrap", style: { margin: "6px 0 14px", gap: "6px" } }, e.related.map((r) => h("button", { class: "chip click", onclick: () => { const t = idx.get(r.id); if (t) select(t); } }, r.name, h("span", { class: "faint" }, ` ${r.shared_sources}`)))));
    side.append(h("b", { class: "small" }, "Documents"));
    arr(e.sources).forEach((s) => side.append(clickable(h("div", { class: "item" }, h("div", { class: "small", style: { fontWeight: 550 } }, s.title), h("div", { class: "faint small" }, `${s.project || "no project"} · ${fmtDate(s.doc_date)}`)), () => openSource(s.id))));
    if (arr(e.memories).length) { side.append(h("b", { class: "small", style: { display: "block", marginTop: "14px" } }, "Key points about it")); e.memories.slice(0, 10).forEach((m) => side.append(h("div", { class: "item" }, typeTag(m.type), h("div", { class: "small" }, m.statement)))); }
  }
  showIntro();
  const ro = new ResizeObserver(size); ro.observe(holder);
  requestAnimationFrame(() => { size(); tick(); });
  return wrap;
}

// ------------------------------------------------------------------ insights
async function viewInsights() {
  const [raw, lastEval] = await Promise.all([api("/api/insights"), api("/api/eval").catch(() => ({}))]);
  const ins = normalizeInsights(raw);
  const root = h("div", { class: "page stack" });
  const t = ins.totals;
  if (!num(t.sources)) {
    root.append(h("div", { class: "card empty" }, h("h3", {}, "No knowledge yet"),
      h("p", {}, "Add documents (or load the sample company from Home) to see insights here."), h("a", { class: "btn primary", href: "#/library" }, "Add documents")));
  }
  root.append(h("div", { class: "grid g4" },
    statCard(num(t.questions), "Questions asked", `${pct(ins.questions.answer_rate)} answered from documents`),
    statCard(pct(ins.questions.avg_grounding), "Backed by sources", "share of answers with checked quotes"),
    statCard(pct(ins.coverage.share_used), "Knowledge in use", `${num(ins.coverage.memories_ever_used)} of ${num(t.memories)} key points used`),
    statCard(ins.discovery.precision_feedback === null ? "—" : pct(ins.discovery.precision_feedback), "Discoveries rated useful", `${num(ins.discovery.useful)} useful · ${num(ins.discovery.dismissed)} dismissed`)));

  const months = Object.entries(ins.by_month);
  const types = ["decision", "issue", "solution", "lesson", "event", "action", "fact"];
  const total = (v) => Object.values(obj(v)).reduce((a, b) => a + b, 0);
  const max = Math.max(1, ...months.map(([, v]) => total(v)));
  const cols = !months.length ? h("div", { class: "faint small" }, "No dated knowledge yet.") : h("div", { class: "cols", role: "img", "aria-label": `Key points added per month, ${months[0][0]} to ${months[months.length - 1][0]}. Busiest month: ${months.reduce((a, b) => (total(b[1]) > total(a[1]) ? b : a))[0]}.` },
    months.map(([m, v]) => h("div", { class: "c", title: `${m}: ${total(v)} key points`, style: { height: `${(total(v) / max) * 100}%` } },
      types.filter((x) => obj(v)[x]).map((x) => h("i", { style: { flex: v[x], background: `var(--${x})` } })))));
  root.append(h("div", { class: "grid g2" },
    h("div", { class: "card" }, h("h3", {}, "New knowledge per month"), cols, h("div", { class: "cols-labels", "aria-hidden": "true" }, months.map(([m], i) => h("span", { title: m }, monthLabel(m, i)))), h("div", { class: "row wrap small muted", style: { marginTop: "12px" } }, types.map((x) => typeTag(x)))),
    h("div", { class: "card" }, h("h3", {}, "What's in memory"), h("div", { class: "small muted", style: { marginBottom: "8px" } }, "By type"), bars(ins.by_type, (k) => `var(--${k})`, (k) => k.charAt(0).toUpperCase() + k.slice(1)), h("div", { class: "hr" }), h("div", { class: "small muted", style: { marginBottom: "8px" } }, "By project"), bars(ins.by_project, null, (k) => (k === "(none)" || !k ? "No project" : k)))));

  const gaps = h("div", { class: "card" }, h("h3", {}, "Questions NOVA couldn't answer"), h("p", { class: "lead" }, "Adding documents that cover these would fill the gaps."));
  if (!ins.questions.knowledge_gaps.length) gaps.append(h("div", { class: "faint small" }, "None yet. Every question so far was answered."));
  ins.questions.knowledge_gaps.forEach((g) => gaps.append(h("div", { class: "item small" }, g.query, h("span", { class: "faint" }, fmtDate(g.created_at)))));
  const ents = h("div", { class: "card" }, h("h3", {}, "Most mentioned people, projects and tools"),
    ins.top_entities.length ? bars(Object.fromEntries(ins.top_entities.map((e) => [e.name, e.n]))) : h("div", { class: "faint small" }, "Nothing yet."));
  root.append(h("div", { class: "grid g2" }, gaps, ents));

  const evalBox = h("div", { "aria-live": "polite" });
  const renderEval = (r) => {
    evalBox.innerHTML = "";
    if (!r || !r.retrieval || !r.abstention || !r.discovery || !r.conflicts) { evalBox.append(h("div", { class: "faint small" }, "Not run yet. It takes a few seconds.")); return; }
    const k = (v) => h("b", { class: v >= 0.8 ? "kpi-good" : v >= 0.5 ? "kpi-mid" : "kpi-bad" }, pct(v));
    const tile = (v, label, title) => h("div", { class: "card stat", title }, k(v), h("span", { class: "label" }, label));
    evalBox.append(h("div", { class: "grid g4" },
      tile(r.retrieval["hit@1"], "Finds the right document first", `hit@1 · hit@5 ${pct(r.retrieval["hit@5"])} · MRR ${r.retrieval.mrr}`),
      tile(r.abstention.rate, "Says “not found” when it should", "abstention on unanswerable questions"),
      tile(r.discovery["hit@3"], "Finds the forgotten knowledge", "discovery hit@3"),
      tile(r.conflicts.recall, `Catches contradictions${r.evolution?.ok ? " · tracks versions" : ""}`, "conflict recall")));
    if (r.answers) evalBox.append(h("div", { class: "grid g4", style: { marginTop: "12px" } },
      tile(r.answers.keyword_coverage, "Key facts in AI answers"), tile(r.answers.citation_verification_rate, "Quotes verified"), tile(r.answers.expected_source_cited, "Right document cited")));
    evalBox.append(h("div", { class: "faint small", style: { marginTop: "8px" } }, `Last run: ${fmtDate(r.ran_at)}`));
  };
  renderEval(lastEval);
  const runBtn = (label, llm) => {
    const b = h("button", { class: llm ? "btn" : "btn primary" }, label); if (llm && !state.settings?.llm_enabled) b.disabled = true;
    b.addEventListener("click", async () => { b.disabled = true; evalBox.innerHTML = ""; evalBox.append(loading()); try { renderEval(await api(`/api/eval/run?with_llm=${llm}`, { method: "POST" })); refreshStatus(); } catch (e) { toast(e.message, "bad"); renderEval(lastEval); } b.disabled = false; });
    return b;
  };
  root.append(h("div", { class: "card" }, h("h3", {}, "Accuracy check"),
    h("p", { class: "lead" }, "Tests NOVA with 17 questions about the sample company whose right answers are known. Needs the sample company to be loaded."),
    h("div", { class: "row wrap", style: { marginBottom: "12px" } }, runBtn("Run accuracy check", false), state.settings?.is_admin ? runBtn("Include AI answer quality", true) : null), evalBox));
  return root;
}

function normalizeInsights(raw) {
  const d = obj(raw);
  const q = obj(d.questions);
  return {
    totals: obj(d.totals),
    questions: { ...q, answer_rate: num(q.answer_rate), avg_grounding: num(q.avg_grounding), knowledge_gaps: arr(q.knowledge_gaps) },
    coverage: { share_used: 0, memories_ever_used: 0, ...obj(d.coverage) },
    discovery: { precision_feedback: null, useful: 0, dismissed: 0, ...obj(d.discovery) },
    by_month: obj(d.by_month), by_type: obj(d.by_type), by_project: obj(d.by_project),
    top_entities: arr(d.top_entities),
  };
}

const monthLabel = (m, i) => { const d = new Date(`${m}-01T00:00:00`); if (isNaN(d)) return m; const mon = d.toLocaleDateString(undefined, { month: "short" }); return i === 0 || d.getMonth() === 0 ? `${mon}\n’${String(d.getFullYear()).slice(2)}` : mon; };

function bars(data, colorFn, labelFn) {
  const entries = Object.entries(data || {}).sort((a, b) => b[1] - a[1]).slice(0, 10);
  if (!entries.length) return h("div", { class: "faint small" }, "Nothing yet.");
  const max = Math.max(1, ...entries.map(([, v]) => v));
  return h("div", { class: "bars" }, entries.map(([k, v]) => h("div", { class: "b" }, h("span", { class: "ellipsis", title: labelFn ? labelFn(k) : k }, labelFn ? labelFn(k) : k), h("div", { class: "track", "aria-hidden": "true" }, h("i", { style: { width: `${(v / max) * 100}%`, background: colorFn ? colorFn(k) : "var(--accent)" } })), h("span", { class: "muted" }, v))));
}

// ------------------------------------------------------------------ settings
async function viewSettings() {
  const s = await api("/api/settings");
  state.settings = s;
  const providers = arr(s.providers);
  const root = h("div", { class: "page grid g2", style: { alignItems: "start" } });
  const locked = !s.is_admin;

  // --- admin token
  const tok = h("input", { type: "password", placeholder: s.admin_configured ? "Admin token" : "Admin token (not set up on this server)", autocomplete: "current-password", "aria-label": "Admin token" });
  const tokSave = h("button", { class: "btn" }, adminToken() ? "Lock again" : "Unlock");
  tokSave.addEventListener("click", async () => {
    if (adminToken()) { sessionStorage.removeItem("nova.admin"); toast("Admin access removed from this tab"); return route(); }
    if (!tok.value.trim()) { tok.focus(); return; }
    sessionStorage.setItem("nova.admin", tok.value.trim());
    try { await api("/api/admin/check"); toast("Admin access unlocked for this tab", "ok"); } catch (e) { sessionStorage.removeItem("nova.admin"); toast(e.message, "bad"); }
    route();
  });
  tok.addEventListener("keydown", (e) => { if (e.key === "Enter") tokSave.click(); });
  const adminCard = s.admin_required ? h("div", { class: "card" }, h("h3", {}, icon("lock", 16), "Administrator", h("span", { class: `badge ${adminToken() ? "ok" : "dim"} right` }, adminToken() ? "unlocked" : "locked")),
    h("p", { class: "small muted" }, "Administrators can change AI settings and manage data. The token is kept only in this browser tab."),
    h("div", { class: "row" }, adminToken() ? null : tok, tokSave)) : null;
  const personasCard = h("div", { class: "card" }, h("h3", {}, "Roles (“Viewing as”)"),
    h("p", { class: "small muted" }, "The role switch at the top changes what you can see everywhere in NOVA: answers, discoveries, documents and connections."),
    h("dl", { class: "glossary small" }, Object.values(PERSONAS).map((p) => [h("dt", {}, p.label), h("dd", {}, `Sees ${p.sees}.`)])),
    h("p", { class: "small faint", style: { margin: "10px 0 0" } }, "This is a demonstration of role-based access, not a login."));
  if (!s.is_admin) {
    root.append(h("div", { class: "stack" }, adminCard,
      h("div", { class: "card" }, h("h3", {}, "Assistant", h("span", { class: `badge ${s.llm_enabled && s.available ? "ok" : "dim"} right` }, s.llm_enabled && s.available ? "AI on" : "quotes only")),
        h("p", { class: "small muted", style: { margin: 0 } }, s.llm_enabled && s.available
          ? "Answers are written by AI from your organization's documents, and every claim links to a checked quote."
          : "Answers are made of exact sentences from your organization's documents, each with its source."))),
      h("div", { class: "stack" }, personasCard));
    return root;
  }

  // --- provider
  const prov = h("select", {}, providers.map((p) => h("option", { value: p.id }, `${p.label}${p.configured ? "" : " (not set up)"}`)));
  prov.value = s.llm_provider;
  const provInfo = h("div", { class: "help" });
  const showProv = () => {
    const p = providers.find((x) => x.id === prov.value) || {};
    provInfo.textContent = prov.value === "none" ? "AI off: answers use exact sentences from documents, with sources. Everything else works the same."
      : prov.value === "ollama" ? "Runs on this computer with Ollama (free and private, slower). Only available in local development, never on the public server."
      : prov.value === "adaption" ? `Cloud AI. API key: ${p.key_configured ? "set on the server" : "missing (set ADAPTION_API_KEY in .env)"}.`
      : "Any OpenAI-compatible service set up on the server (NOVA_LLM_BASE_URL / NOVA_LLM_API_KEY).";
  };
  prov.addEventListener("change", showProv);
  showProv();
  const budget = h("input", { type: "number", min: 0, step: "1", value: s.credit_budget, inputmode: "decimal" });
  const daily = h("input", { type: "number", min: 0, step: "0.5", value: s.daily_credit_cap, inputmode: "decimal" });
  const extraction = h("input", { type: "checkbox" }); extraction.checked = s.llm_extraction;
  const save = h("button", { class: "btn primary" }, "Save changes");
  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      await api("/api/settings", { method: "POST", body: { llm_provider: prov.value, credit_budget: parseFloat(budget.value), daily_credit_cap: parseFloat(daily.value) || 0, llm_extraction: extraction.checked } });
      toast("Settings saved", "ok"); refreshStatus(); route();
    } catch (e) { toast(e.message, "bad"); save.disabled = false; }
  });
  const ping = h("button", { class: "btn" }, "Test connection");
  ping.addEventListener("click", async () => {
    if (prov.value === "none") return toast("AI is off, so there's nothing to test");
    ping.disabled = true; ping.replaceChildren(h("span", { class: "spinner" }), "Testing…");
    try {
      await api("/api/llm/ping", { method: "POST", body: { provider: prov.value } });
      toast("Connection OK: the AI service is responding", "ok"); refreshStatus();
    } catch (e) { toast(e.message, "bad"); }
    ping.disabled = false; ping.textContent = "Test connection";
  });
  [prov, budget, daily, extraction, save, ping].forEach((el) => { if (locked) el.disabled = true; });
  root.append(h("div", { class: "stack" },
    adminCard,
    h("div", { class: "card" }, h("h3", {}, icon("spark", 16), "AI assistant", h("span", { class: `badge ${s.llm_enabled ? "ok" : "warn"} right` }, s.llm_enabled ? "on" : "off")),
      h("div", { class: "col", style: { gap: "14px" } },
        h("label", { class: "field" }, "Provider", prov, provInfo),
        h("div", { class: "grid g2" }, field("Total AI limit", budget, "AI stops when this is reached"), field("Daily AI limit", daily, "0 means no daily limit")),
        h("label", { class: "check" }, extraction, "Use AI to find key points when documents are added"),
        h("div", { class: "row wrap" }, save, ping)),
      h("div", { class: "hr" }),
      h("div", { class: "small muted" }, "API keys and addresses stay on the server and are never sent to the browser."))));
  const reset = h("button", { class: "btn danger" }, "Delete all knowledge");
  reset.addEventListener("click", async () => { if (prompt("This deletes every document, key point, discovery and conversation. Type DELETE to confirm.") !== "DELETE") return; try { await api("/api/admin/reset?confirm=DELETE", { method: "POST" }); toast("All knowledge deleted", "ok"); await loadProjects(); refreshCounts(); location.hash = "#/overview"; } catch (e) { toast(e.message, "bad"); } });
  const seedBtn = h("button", { class: "btn" }, "Load the sample company");
  seedBtn.addEventListener("click", async () => { seedBtn.disabled = true; seedBtn.replaceChildren(h("span", { class: "spinner" }), "Loading…"); try { const r = await api("/api/demo/seed", { method: "POST" }); toast(`Loaded ${r.ingested} new documents`, "ok"); await loadProjects(); refreshCounts(); } catch (e) { toast(e.message, "bad"); } seedBtn.disabled = false; seedBtn.textContent = "Load the sample company"; });
  const reindex = h("button", { class: "btn" }, "Rebuild search index");
  reindex.addEventListener("click", async () => { reindex.disabled = true; try { const r = await api("/api/admin/reindex", { method: "POST" }); toast(`Search index rebuilt (${r.chunks} passages, ${r.memories} key points)`, "ok"); } catch (e) { toast(e.message, "bad"); } reindex.disabled = false; });
  [reset, seedBtn, reindex].forEach((el) => { if (locked) el.disabled = true; });
  const st = s.storage_status || {};
  root.append(h("div", { class: "stack" },
    h("div", { class: "card" }, h("h3", {}, "Storage"),
      h("div", { class: "small" }, h("span", { class: "muted" }, "Database: "), s.database === "postgres" ? "PostgreSQL (permanent)" : "SQLite (a local file)"),
      h("div", { class: "small" }, h("span", { class: "muted" }, "Original files: "), `${st.files || 0} kept in ${st.backend === "supabase" ? "Supabase Storage" : "the database"} (${((st.bytes || 0) / 1048576).toFixed(2)} MB)`),
      h("div", { class: "row wrap", style: { marginTop: "12px" } }, seedBtn, reindex)),
    personasCard,
    h("div", { class: "card", style: { borderColor: "color-mix(in srgb, var(--bad) 35%, var(--line))" } }, h("h3", { class: "bad-text" }, icon("alert", 16), "Danger zone"),
      h("p", { class: "small muted" }, "Permanently removes everything NOVA has learned. This can't be undone."), reset)));
  return root;
}

const VIEWS = { overview: viewOverview, ask: viewAsk, discover: viewDiscover, memory: viewMemory, library: viewLibrary, graph: viewGraph, insights: viewInsights, settings: viewSettings };

function showDemoBanner() {
  const s = state.settings;
  if (!s || s.env !== "production") return;
  const bar = h("div", { class: "demo-banner", role: "note" },
    h("b", {}, "Public demo."), " Altair Logistics is a made-up company. Anything you upload can be seen by every visitor, so please don't upload private documents.",
    s.seeding ? h("span", { class: "badge warn" }, "loading sample data…") : null,
    h("button", { class: "btn ghost sm right", onclick: () => { bar.remove(); sessionStorage.setItem("nova.banner", "0"); } }, "Got it"));
  if (sessionStorage.getItem("nova.banner") !== "0") $(".main").prepend(bar);
}

// ------------------------------------------------------------------ boot
$("#persona").value = state.persona;
$("#persona").addEventListener("change", (e) => {
  state.persona = e.target.value; localStorage.setItem("nova.persona", state.persona); state.conv = null;
  const p = PERSONAS[state.persona];
  if (p) toast(`Viewing as ${p.label}: you now see ${p.sees}.`);
  loadProjects().then(refreshCounts).then(() => route());
});
$("#menu-btn").addEventListener("click", (e) => openDrawer($("#sidebar"), e.currentTarget));
$("#scrim").addEventListener("click", () => closeDrawer());
$("#help-btn").addEventListener("click", openHelp);
$("#skip").addEventListener("click", (e) => { e.preventDefault(); $("#view-title").focus(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && drawer && !document.querySelector(".modal-bg")) closeDrawer(); });
window.addEventListener("hashchange", () => { closeModals(); route({ focus: true }); });
window.addEventListener("resize", () => { if (drawer && !inDrawerMode(drawer.el)) closeDrawer(false); });
renderNav();
await Promise.all([refreshStatus(), loadProjects()]);
showDemoBanner();
await refreshCounts();
route();
