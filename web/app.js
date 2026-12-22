/* OffBeat — core: state, API, theme, job queue dock, library browser, song selection, transport, remake menu.
   Plain JS, no build. Loaded after data.js; arrange.js, panels.js and main.js follow and share these globals. */
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const FPS = 25;
const KEY = "yue.v1";

// ------------------------------------------------------------------ state
const S = {
  caps: null, songs: [], jobs: [], cur: null, mine: new Set(), seen: new Set(), dismissed: new Set(),
  filters: new Set(), peaks: new Map(), qc: null, stems: [], meters: null, srcMeters: null, release: null,
  score: { source: null, original: "" }, cover: {}, agent: { rev: null }, scoreScale: 1, synth: null, lastSeed: null,
  src: { file: "song.m4a", label: "Original" }, view: { t0: 0, dur: 1 }, region: null, loop: false,
};
const saved = (() => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } })();
const store = Object.assign({ cot: "full", len: "0", qual: "8", random: true, accent: "coral", theme: "dark", takes: "1", engine: "yue2",
  snap: true, follow: true, group: false, aceDur: "60", flashDepth: "2", coverEng: "yue2", lengthGuard: true, autoCheck: true, autoFix: true, semWin: "0", abcWin: "0",
  bLink: true, b: {}, mPreset: "streaming", mTarget: null, scoreCot: "full" }, saved);
const save = () => localStorage.setItem(KEY, JSON.stringify(store));
S.dismissed = new Set(store.dismissed || []);

async function api(path, opts = {}) {
  const r = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, opts));
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });
async function act(path, body) { const j = await post(path, body); if (j && j.error) throw new Error(j.error); return j; }
const fmt = s => { s = Math.max(0, Math.round(s || 0)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
const fmtT = s => { s = Math.max(0, s || 0); const m = Math.floor(s / 60), r = s - m * 60; return m + ":" + r.toFixed(1).padStart(4, "0"); };
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const ago = t => { const d = (Date.now() / 1000 - t); return d < 60 ? "now" : d < 3600 ? Math.floor(d / 60) + "m" : d < 86400 ? Math.floor(d / 3600) + "h" : Math.floor(d / 86400) + "d"; };
const dB = v => v == null || isNaN(v) ? "—" : (v > 0 ? "+" : "") + Number(v).toFixed(1);
const ENGINES = { yue2: "YuE2-3B", flash: "ACE Music v1 Flash", ace: "ACE-Step 1.5 Turbo" };
const engineOf = m => ({ ace_step: "ace", ace_music: "flash" })[m && m.engine] || "yue2";
// YuE2 and ACE Music share one token format, so YuE2 can redo, replace, extend or re-render songs of either
const langName = code => { for (const l of Object.values((S.caps && S.caps.languages) || {})) { const f = Object.entries(l).find(x => x[1] === code); if (f) return f[0][0].toUpperCase() + f[0].slice(1); } return code; };
const hasTokens = m => !!m && engineOf(m) !== "ace" && (m.frames || 0) > 0;
const verdictOf = q => q && q.score != null ? (q.verdict || (q.score >= 75 ? "ok" : q.score >= 55 ? "warn" : "bad")) : null;
// replace/extend/repaint/redo results copy the parent's group/take fields; they are not takes of that group
const DERIVED = new Set(["replace", "extend", "ace-repaint", "ace-extend", "redo", "autofix", "render", "switch", "restyle"]);
const isTake = s => !!(s && s.group && s.take && !DERIVED.has(s.kind));
const isCoverish = m => !!(m && ((m.rights_flags || []).length || m.kind === "cover" || m.source_upload));

function toast(msg, action, fn, opt = {}) {
  const box = $("#toasts"), t = document.createElement("div");
  t.className = "toast " + (opt.cls || "");
  t.innerHTML = (opt.icon ? `<span class="ms">${opt.icon}</span>` : "") + `<span>${esc(msg)}</span>` + (action ? `<button>${esc(action)}</button>` : "");
  if (action) t.querySelector("button").onclick = () => { t.remove(); fn(); };
  box.appendChild(t);
  while (box.children.length > 4) box.firstChild.remove();
  setTimeout(() => t.remove(), opt.ms || (action ? 9000 : 3600));
}

// ------------------------------------------------------------------ theme
function applyTheme() {
  document.documentElement.dataset.theme = store.theme;
  document.documentElement.dataset.accent = store.accent;
  $("#themeBtn .ms").textContent = store.theme === "dark" ? "light_mode" : "dark_mode";
  $$("#accents button").forEach(b => b.classList.toggle("on", b.dataset.a === store.accent));
  if (S.cur && typeof drawAll === "function") requestAnimationFrame(drawAll);
}
$("#accents").innerHTML = Object.entries(ACCENTS).map(([k, c]) => `<button data-a="${k}" title="${k}" aria-label="Accent ${k}" style="background:${c}"></button>`).join("");
$("#accents").onclick = e => { const a = e.target.dataset.a; if (a) { store.accent = a; save(); applyTheme(); } };
$("#themeBtn").onclick = () => { store.theme = store.theme === "dark" ? "light" : "dark"; save(); applyTheme(); };
$("#keysList").innerHTML = SHORTCUTS.map(([k, d]) => `<dt>${k.split(" ").map(x => x === "/" || x === "–" ? x : `<kbd>${esc(x)}</kbd>`).join(" ")}</dt><dd>${esc(d)}</dd>`).join("");
$("#helpBtn").onclick = () => $("#help").showModal();
$("#libToggle").onclick = () => document.body.classList.toggle("lib-open");

// ------------------------------------------------------------------ inspector tabs
function tab(name) {
  $$(".tab").forEach(t => { const on = t.dataset.tab === name; t.classList.toggle("active", on); t.setAttribute("aria-selected", on); });
  $$(".tabpane").forEach(p => p.classList.toggle("active", p.id === "pane-" + name));
  store.tab = name; save();
  if (name === "score") renderSheet();
  if (name === "agent") agentContext();
  if (name === "mix") renderMix();
  if (name === "release") loadRelease();
  if (typeof labTab === "function") labTab(name);
}
$$(".tab").forEach(t => (t.onclick = () => tab(t.dataset.tab)));
const activeTab = () => ($(".tab.active") || {}).dataset?.tab || "create";

// ------------------------------------------------------------------ submitting jobs
async function submit(kind, params, label, takes) {
  const n = ["song", "ace", "flash"].includes(kind) ? (takes || Number(store.takes) || 1) : 1;
  if (n > 1) {
    const group = Math.random().toString(36).slice(2, 10), seed = Number(params.seed);
    let first;
    for (let i = 0; i < n; i++) {
      const p = Object.assign({}, params, { group, take: i + 1, takes: n, seed: seed >= 0 ? seed + i : -1 });
      const job = await submit(kind, p, `${label || params.title} · take ${i + 1}/${n}`, 1);
      first = first || job;
    }
    toast(`${n} takes queued — they appear side by side as they finish`, null, null, { icon: "queue_music" });
    return first;
  }
  try {
    const job = await post("/api/generate", Object.assign({ kind }, params, { title: label || params.title }));
    S.mine.add(job.id); S.jobs.push(job); renderJobs(); poll(true);
    if (!params.group) toast((label || "Job") + " — queued", null, null, { icon: "schedule" });
    return job;
  } catch (e) { toast("Could not start: " + e.message, null, null, { icon: "error" }); }
}
function titleOf(p) { const l = (p.lyrics || "").split("\n").map(s => s.trim()).find(s => s && !s.startsWith("[")); return (l || (p.style || "Untitled").split(",")[0]).slice(0, 48); }

// ------------------------------------------------------------------ capabilities & engine status
async function loadCaps() {
  try { S.caps = await api("/api/capabilities"); } catch { S.caps = null; }
  if (typeof capsChanged === "function") capsChanged();
  if (typeof labCapsChanged === "function") labCapsChanged();
  renderEngine();
}
function renderEngine() {
  const chip = $("#engineChip"), txt = $("#engineText");
  const run = S.jobs.find(j => j.status === "running");
  const q = S.jobs.filter(j => j.status === "queued").length;
  chip.className = "engine-chip";
  document.body.classList.toggle("busy", !!run);
  let t, title = "OffBeat";
  if (!S.caps) { chip.classList.add("bad"); t = "Studio offline — run ./start.sh"; }
  else if (!S.caps.cli) { chip.classList.add("bad"); t = "Engine missing — run ./install_engine.sh"; }
  else if (run) {
    chip.classList.add("busy");
    t = jobWaiting(run) ? `${jobWord(run)} · waiting for the engine${q ? ` · +${q}` : ""}`
      : `${jobWord(run)} · ${run.stage || "Starting"} · ${Math.round(run.progress * 100)}%${run.eta != null ? " · ~" + fmt(run.eta) : ""}${q ? ` · +${q}` : ""}`;
    title = `(${Math.round(run.progress * 100)}%) OffBeat`;
  } else {
    chip.classList.add("ok");
    const m = (S.caps.models || []).find(m => m.key === ($("#modelSel").value || "q8_0"));
    t = `Ready · YuE2 ${(m ? m.key : "q8_0").toUpperCase()}${S.caps.tools.flash ? " · ACE Flash" : ""}${S.caps.tools.ace ? " · ACE-Step" : ""} · Metal`;
  }
  if (txt.textContent !== t) txt.textContent = t;
  chip.title = t;
  if (document.title !== title) document.title = title;
}

// ------------------------------------------------------------------ polling & job dock
let pollTimer = null;
async function poll(now) {
  clearTimeout(pollTimer);
  const busy = () => S.jobs.some(j => j.status === "running" || j.status === "queued");
  if (!now && document.hidden && S.caps && !busy()) return;       // visibilitychange starts it again
  if (!now) {
    try {
      const d = await api("/api/status");
      const prev = new Map(S.jobs.map(j => [j.id, j.status]));
      S.jobs = d.jobs;
      if (typeof LAB !== "undefined" && LAB.mock && LAB.mock.jobs) S.jobs = S.jobs.concat(LAB.mock.jobs);   // test hook
      for (const j of S.jobs) {
        const was = prev.get(j.id);
        if (j.status === "done" && was && was !== "done" && !S.seen.has(j.id)) { S.seen.add(j.id); onJobDone(j); }
        if (j.status === "failed" && was && was !== "failed") toast("Failed: " + (j.title || j.kind) + (j.error ? " — " + j.error.split("\n")[0].slice(0, 120) : ""), null, null, { icon: "error", cls: "qc-bad", ms: 8000 });
      }
      if (!S.caps) loadCaps();
    } catch { if (S.caps) { S.caps = null; } }
    renderJobs(); renderEngine();
    if (typeof updateEstimate === "function") updateEstimate();
    if (typeof labTick === "function") labTick();
    if (isTake(S.cur)) renderTakes();
  }
  pollTimer = setTimeout(() => poll(false), now ? 300 : busy() ? 1000 : 4000);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(false); });

async function onJobDone(j) {
  const r = j.result || {};
  if (r.transcript) { applyTranscript(r.transcript); return; }
  if (r.describe) { applyDescribe(r.describe); return; }
  if (j.kind === "analyze") { await refreshSongs(); if (typeof emoJobDone === "function") emoJobDone(j); return; }
  if (typeof labJobDone === "function" && await labJobDone(j)) return;
  const sid = r.song;
  if (["master", "stems", "remix", "midi", "check"].includes(j.kind)) {
    await refreshSongs();
    if (S.cur && sid === S.cur.id) await reloadCur();
    if (j.kind === "master" && r.master) toast(`Master ready · ${r.master.label || r.master.preset} · ${dB((r.master.meters || {}).lufs)} LUFS · TP ${dB((r.master.meters || {}).true_peak)}`, S.cur && sid === S.cur.id ? "Listen" : null, () => setSource(r.master.preview, r.master.label), { icon: "equalizer" });
    else if (j.kind === "stems") toast("Stems ready — balance them in the arrangement", null, null, { icon: "call_split" });
    else if (j.kind === "remix") toast("Remix printed" + (r.master ? " and mastered" : ""), null, null, { icon: "save" });
    else if (j.kind === "midi") toast("MIDI ready: " + (r.midi || ""), "Download", () => location.assign(`/files/songs/${sid}/${r.midi}?download=1`), { icon: "piano" });
    else if (j.kind === "check") qcToast(sid, j, "Re-checked");
    return;
  }
  await refreshSongs();
  if (!sid) return;
  const mine = S.mine.has(j.id);
  if (["song", "flash", "replace", "extend"].includes(j.kind)) qcToast(sid, j);
  if (j.group && isTake(S.cur) && S.cur.group === j.group && ["song", "ace", "flash"].includes(j.kind)) { renderTakes(); toast(`Take ${j.take} ready`, "Listen", () => switchTake(sid), { icon: "library_add_check" }); return; }
  if (mine && (audio.paused || !S.cur) && !(typeof LAB !== "undefined" && LAB.atlasOpen)) { await selectSong(sid); if (j.kind !== "plan") toast("Ready: " + (j.title || "song"), null, null, { icon: "check_circle" }); }
  else toast("Ready: " + (j.title || "song"), "Open", () => selectSong(sid, true), { icon: "check_circle" });
}
async function qcToast(sid, j, prefix) {
  let q = {};
  try { q = await api(`/api/songs/${sid}/qc`); } catch { }
  if (q.score == null) return;
  const v = verdictOf(q);
  const fix = j.result && j.result.autofix_job;
  const msg = `${prefix || (j.take ? "Take " + j.take : "Take")} scored ${q.score}${q.lyric_match != null ? ` — lyric match ${Math.round(q.lyric_match)}%` : ""}${fix ? " · auto-fix queued (" + (q.fix ? q.fix.kind + " at " + fmt(q.fix.at) : "redo") + ")" : ""}`;
  toast(msg, S.cur && S.cur.id === sid ? null : "Open", () => selectSong(sid), { icon: v === "ok" ? "verified" : v === "warn" ? "warning" : "report", cls: "qc-" + v, ms: 10000 });
}

// a job that holds its place in the queue but is blocked on the shared engine lock (another model is running)
const jobWaiting = j => !!j && j.status === "running" && /^waiting for the engine/i.test(j.detail || "");
const jobWord = j => (typeof JOB_WORDS !== "undefined" && JOB_WORDS[j.kind]) || j.kind;
const jobEls = new Map();
function renderJobs() {
  const box = $("#jobs");
  const list = S.jobs.filter(j => j.status === "running" || j.status === "queued" || (j.status === "failed" && !S.dismissed.has(j.id)));
  const active = list.filter(j => j.status !== "failed").length;
  $("#queueCount").textContent = active ? `${active} active` : "idle";
  const ids = new Set(list.map(j => j.id));
  for (const [id, el] of jobEls) if (!ids.has(id)) { el.remove(); jobEls.delete(id); }
  let idle = box.querySelector(".idle");
  if (!list.length) { if (!idle) { idle = document.createElement("div"); idle.className = "idle"; box.appendChild(idle); } idle.textContent = "No jobs running. Renders, checks, masters and exports queue here."; }
  else if (idle) idle.remove();
  list.forEach((j, i) => {
    let el = jobEls.get(j.id);
    if (!el) {
      el = document.createElement("div"); el.dataset.id = j.id;
      el.innerHTML = `<span class="jt"></span><button class="icon-btn small retry" aria-label="Try again" title="Try again" data-retry="${esc(j.id)}"><span class="ms">refresh</span></button><button class="icon-btn small end" aria-label="Cancel"><span class="ms">close</span></button><div class="js"><span class="st-name"></span><span class="eta"></span></div><div class="bar"><i></i></div>`;
      jobEls.set(j.id, el);
    }
    if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null);
    const wait = jobWaiting(j);
    el.className = "job " + j.status + (wait ? " waiting" : "");
    const title = `<span class="k">${esc(jobWord(j))}</span>${esc(j.title || j.kind)}`;
    const jt = el.querySelector(".jt"); if (jt._html !== title) jt.innerHTML = jt._html = title;
    jt.title = j.title || j.kind;
    const btn = el.querySelector(".end");
    el.querySelector(".retry").hidden = j.status !== "failed";
    if (j.status === "failed") { btn.dataset.dismiss = j.id; delete btn.dataset.cancel; btn.title = "Dismiss"; btn.setAttribute("aria-label", "Dismiss"); }
    else { btn.dataset.cancel = j.id; delete btn.dataset.dismiss; btn.title = j.status === "running" ? "Stop" : "Remove from queue"; btn.setAttribute("aria-label", btn.title); }
    const n = (j.stages || []).length;
    const stage = j.status === "queued" ? "Queued" : j.status === "failed" ? esc((j.error || "failed").split("\n")[0]) : wait ? "Waiting for the engine — another model is running"
      : `${esc(j.stage || "Starting")}${n > 1 ? ` · ${j.stage_index + 1}/${n}` : ""}`;
    const sn = el.querySelector(".st-name"); if (sn._html !== stage) sn.innerHTML = sn._html = stage;
    sn.title = j.status === "failed" ? j.error : (j.detail || "");
    el.querySelector(".eta").textContent = j.status === "running" ? `${j.eta != null && !wait ? "~" + fmt(j.eta) + " · " : ""}${fmt(j.elapsed)}` : "";
    el.querySelector(".bar i").style.width = Math.round((j.progress || 0) * 100) + "%";
  });
}
$("#jobs").onclick = jobClick;
async function jobClick(e) {
  const c = e.target.closest("[data-cancel]"), d = e.target.closest("[data-dismiss]"), again = e.target.closest("[data-retry]");
  if (again) {
    try { const j = await act(`/api/jobs/${again.dataset.retry}/retry`, {}); S.mine.add(j.id); S.dismissed.add(again.dataset.retry); toast("Queued again", null, null, { icon: "refresh" }); }
    catch (err) { toast("Could not retry: " + err.message, null, null, { icon: "error" }); }
    poll(false); return;
  }
  if (c) {
    const j = S.jobs.find(x => x.id === c.dataset.cancel);
    if (j && j.status === "running" && !confirm("Stop this job? Work done so far is discarded.")) return;
    try { await post(`/api/jobs/${c.dataset.cancel}/cancel`, {}); } catch (err) { toast("Cancel failed: " + err.message); }
    poll(false);
  }
  if (d) { S.dismissed.add(d.dataset.dismiss); store.dismissed = [...S.dismissed].slice(-50); save(); renderJobs(); if (typeof labTick === "function") labTick(); }
}

// ------------------------------------------------------------------ library browser
async function refreshSongs() {
  try { S.songs = (await api("/api/songs")).songs; } catch { /* server away: keep the list we have */ }
  renderProjects(); renderList(); if (S.cur) renderTakes();
  if (typeof labSongsChanged === "function") labSongsChanged();
}
function renderProjects() {
  const projects = [...new Set(S.songs.map(s => s.project).filter(Boolean))].sort();
  const sel = $("#projectSel"), cur = store.project || "";
  sel.innerHTML = `<option value="">All projects</option>` + projects.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join("") + `<option value="-">No project</option>`;
  sel.value = projects.includes(cur) || cur === "-" ? cur : "";
  $("#projectList").innerHTML = projects.map(p => `<option value="${esc(p)}">`).join("");
}
$("#projectSel").onchange = () => { store.project = $("#projectSel").value; save(); renderList(); };
$("#groupBtn").onclick = () => { store.group = !store.group; save(); renderList(); };
function songFlags(s) {
  const q = s.qc || {};
  return { fav: !!s.favorite, yue2: engineOf(s) === "yue2", ace: engineOf(s) === "ace", flash: engineOf(s) === "flash", checked: q.score != null,
    flagged: q.score != null && (verdictOf(q) !== "ok" || (q.loops || 0) > 0), master: !!(s.masters && s.masters.length), scores: !s.has_audio,
    emo: !!(s.has_analysis || s.emotion) };
}
// versions made by the Lab tools (meta.derived) sit indented under the song they came from
function lineage(list) {
  const ids = new Set(list.map(s => s.id)), kids = new Map(), out = [];
  list.forEach(s => { if (s.derived && s.parent && ids.has(s.parent)) { if (!kids.has(s.parent)) kids.set(s.parent, []); kids.get(s.parent).push(s); } });
  const walk = (s, depth) => { out.push([s, depth]); (kids.get(s.id) || []).sort((a, b) => a.created - b.created).forEach(k => walk(k, depth + 1)); };
  list.forEach(s => { if (!(s.derived && s.parent && ids.has(s.parent))) walk(s, 0); });
  return out;
}
function itemHTML(s, byId, depth = 0) {
  const parent = s.parent && byId.get(s.parent);
  const q = s.qc || {}, v = verdictOf(q), light = (s.rights || {}).light;
  const cur = !!(S.cur && S.cur.id === s.id), playing = cur && !audio.paused, picked = S.pick.has(s.id);
  const stars = s.rating ? `<span class="stars" aria-label="${s.rating} stars">${"★".repeat(s.rating)}</span> · ` : "";
  const what = depth && typeof versionLabel === "function" ? versionLabel(s, parent) : "";
  const emo = s.emotion && typeof emoWord === "function" ? ` · <span class="emo-w" title="Emotion map: mostly ${esc(emoWord(s.emotion.v_mean, s.emotion.a_mean))}">${esc(emoWord(s.emotion.v_mean, s.emotion.a_mean, true))}</span>` : "";
  // "from <parent>" only when the parent is still in the library; a deleted parent is said once, quietly
  const from = parent ? " · from " + esc(parent.title) : s.parent && !depth ? ` · <span class="gone" title="The song this was made from has been deleted">original deleted</span>` : "";
  const label = `${esc(depth && what ? what : s.title)}`;
  return `<div class="item ${cur ? "sel" : ""}${depth ? " child" : ""}${picked ? " is-picked" : ""}" style="${depth ? "--d:" + Math.min(depth, 3) : ""}" data-id="${s.id}" role="option" tabindex="-1"
      aria-selected="${S.pickMode ? picked : cur}" aria-label="${esc(s.title)}${s.duration ? ", " + fmt(s.duration) : ""}">
    ${S.pickMode ? `<span class="pick-box" aria-hidden="true"><span class="ms">${picked ? "check_box" : "check_box_outline_blank"}</span></span>` : ""}
    <button class="mini" data-play="${s.id}" tabindex="-1" aria-label="${s.has_audio ? (playing ? "Pause" : "Play") : "Score only:"} ${esc(s.title)}"><span class="ms fill">${s.has_audio ? (playing ? "pause" : "play_arrow") : "music_note"}</span></button>
    <div class="it"><b title="${esc(s.title)}">${depth ? '<span class="ms twig" aria-hidden="true">subdirectory_arrow_right</span>' : ""}${s.favorite ? '<span class="ms fill fav-ic" aria-label="Favourite">favorite</span> ' : ""}${label}</b>
      <small>${stars}${depth ? "Version" : esc(KIND[s.kind] || s.kind)}${isTake(s) ? ` · take ${s.take}/${s.takes}` : ""}${emo}${from}</small></div>
    <div class="meta"><div class="badges">${engineOf(s) === "ace" ? '<span class="eng-tag">ACE</span>' : engineOf(s) === "flash" ? '<span class="eng-tag">Flash</span>' : ""}${q.score != null ? `<span class="qc-pill ${v}" title="Take check ${q.score} · ${v}">${q.score}</span>` : ""}${light ? `<span class="ldot ${light}" title="Licence: ${light}"></span>` : ""}</div>
      <span>${s.duration ? fmt(s.duration) : "score"} · ${ago(s.created)}</span></div>
    <div class="row-acts"><button class="icon-btn small" data-rowdel="${s.id}" tabindex="-1" aria-label="Delete ${esc(s.title)}" title="Delete… (Delete key)"><span class="ms">delete</span></button>
      <button class="icon-btn small" data-rowmenu="${s.id}" tabindex="-1" aria-label="More actions for ${esc(s.title)}" title="More (right-click)"><span class="ms">more_vert</span></button></div>
  </div>`;
}
function renderList() {
  const q = $("#search").value.trim().toLowerCase();
  const proj = store.project || "";
  const list = S.songs.filter(s => {
    const f = songFlags(s);
    for (const k of S.filters) if (!f[k]) return false;
    if (proj === "-" && s.project) return false;
    if (proj && proj !== "-" && s.project !== proj) return false;
    if (q && !`${s.title} ${s.style} ${s.lyrics} ${s.project || ""} ${(s.tags || []).join(" ")}`.toLowerCase().includes(q)) return false;
    return true;
  });
  $("#libCount").textContent = S.songs.length ? (list.length !== S.songs.length ? `${list.length}/${S.songs.length}` : S.songs.length) : "";
  $("#groupBtn").setAttribute("aria-pressed", !!store.group);
  const byId = new Map(S.songs.map(s => [s.id, s]));
  let html;
  if (!list.length) html = `<div class="empty-list">${S.songs.length ? "Nothing matches." : "Your songs appear here."}</div>`;
  else if (store.group) {
    const groups = new Map();
    list.forEach(s => { const k = s.project || ""; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(s); });
    html = [...groups.entries()].sort((a, b) => (a[0] === "") - (b[0] === "") || a[0].localeCompare(b[0]))
      .map(([k, arr]) => `<div class="group-head"><span class="ms">${k ? "folder" : "folder_open"}</span>${esc(k || "No project")} · ${arr.length}</div>` + lineage(arr).map(([s, d]) => itemHTML(s, byId, d)).join("")).join("");
  } else html = lineage(list).map(([s, d]) => itemHTML(s, byId, d)).join("");
  const focused = document.activeElement && document.activeElement.closest && document.activeElement.closest("#list .item");
  const focusId = focused ? focused.dataset.id : null;
  $("#list").innerHTML = html;
  $("#list").setAttribute("aria-multiselectable", S.pickMode);
  // one tab stop for the whole list (arrow keys move inside): the focused row, else the playing song, else the first
  const rows = $$("#list .item"), stop = rows.find(r => r.dataset.id === focusId) || rows.find(r => r.classList.contains("sel")) || rows[0];
  if (stop) { stop.tabIndex = 0; if (focusId && stop.dataset.id === focusId) stop.focus({ preventScroll: true }); }
  renderPickBar();
}
$("#search").oninput = renderList;
$("#filters").onclick = e => {
  const c = e.target.closest(".chip"); if (!c) return;
  const f = c.dataset.f;
  S.filters.has(f) ? S.filters.delete(f) : S.filters.add(f);
  if (ENGINES[f]) Object.keys(ENGINES).forEach(k => k !== f && S.filters.delete(k));
  $$("#filters .chip").forEach(x => x.setAttribute("aria-pressed", S.filters.has(x.dataset.f)));
  renderList();
};
// rows: click opens; ⌘/Ctrl-click and Shift-click select (and switch on selection mode); in selection mode a click
// toggles. Hover / focus shows Delete and More; right-click (or the context-menu key / ⇧F10) opens the row menu.
$("#list").onclick = async e => {
  const it = e.target.closest(".item"); if (!it) return;
  const id = it.dataset.id;
  if (e.target.closest("[data-rowdel]")) return deleteSongs(S.pick.has(id) && S.pick.size > 1 ? [...S.pick] : [id]);
  if (e.target.closest("[data-rowmenu]")) { const r = e.target.closest("[data-rowmenu]").getBoundingClientRect(); return rowMenu(id, r.right - 4, r.bottom + 2, e.target.closest("[data-rowmenu]")); }
  if (e.shiftKey || e.metaKey || e.ctrlKey || (S.pickMode && !e.target.closest("[data-play]"))) { pickRow(id, e.shiftKey ? "range" : "toggle"); return; }
  const play = e.target.closest("[data-play]");
  if (play && S.cur && S.cur.id === id && S.cur.has_audio) return togglePlay();
  S.pickAnchor = id;
  document.body.classList.remove("lib-open");
  if (typeof atlasClose === "function") atlasClose();
  await selectSong(id, !!play);
};
$("#list").oncontextmenu = e => { const it = e.target.closest(".item"); if (!it) return; e.preventDefault(); rowMenu(it.dataset.id, e.clientX, e.clientY, it); };
$("#list").addEventListener("keydown", e => {
  const it = e.target.closest(".item"); if (!it || e.target !== it) return;
  const rows = $$("#list .item"), i = rows.indexOf(it), k = e.key;
  const go = j => { const r = rows[Math.max(0, Math.min(rows.length - 1, j))]; if (!r) return; rows.forEach(x => (x.tabIndex = -1)); r.tabIndex = 0; r.focus(); if (e.shiftKey) pickRow(r.dataset.id, "range"); };
  let used = true;
  if (k === "ArrowDown") go(i + 1);
  else if (k === "ArrowUp") go(i - 1);
  else if (k === "Home") go(0);
  else if (k === "End") go(rows.length - 1);
  else if (k === "Enter") { if (S.pickMode) pickRow(it.dataset.id, "toggle"); else { S.pickAnchor = it.dataset.id; selectSong(it.dataset.id); } }
  else if (k === " " && S.pickMode) pickRow(it.dataset.id, e.shiftKey ? "range" : "toggle");
  else if (k === "Delete" || k === "Backspace") deleteSongs(S.pick.size && S.pick.has(it.dataset.id) ? [...S.pick] : [it.dataset.id]);
  else if ((k === "a" || k === "A") && (e.metaKey || e.ctrlKey)) { setPickMode(true); rows.forEach(r => S.pick.add(r.dataset.id)); renderList(); }
  else if (k === "Escape" && (S.pickMode || S.pick.size)) setPickMode(false);
  else if (k === "ContextMenu" || (k === "F10" && e.shiftKey)) { const r = it.getBoundingClientRect(); rowMenu(it.dataset.id, r.left + 40, r.bottom, it); }
  else used = false;
  if (used) { e.preventDefault(); e.stopPropagation(); }
});

// ------------------------------------------------------------------ selecting several songs, deleting songs
S.pick = new Set(); S.pickMode = false; S.pickAnchor = null;
function setPickMode(on) {
  S.pickMode = !!on; if (!on) S.pick.clear();
  $("#pickBtn").setAttribute("aria-pressed", S.pickMode);
  $("#pickBtn").title = S.pickMode ? "Leave selection mode (Esc)" : "Select songs (or ⌘/Ctrl-click, Shift-click a row)";
  renderList();
}
function visibleIds() { return $$("#list .item").map(r => r.dataset.id); }
function pickRow(id, how) {
  if (!S.pickMode) { S.pickMode = true; $("#pickBtn").setAttribute("aria-pressed", true); if (S.cur && how === "range" && !S.pickAnchor) S.pickAnchor = S.cur.id; }
  if (how === "range" && S.pickAnchor) {
    const ids = visibleIds(), a = ids.indexOf(S.pickAnchor), b = ids.indexOf(id);
    if (a >= 0 && b >= 0) ids.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(x => S.pick.add(x)); else S.pick.add(id);
  } else { S.pick.has(id) ? S.pick.delete(id) : S.pick.add(id); S.pickAnchor = id; }
  renderList();
}
function renderPickBar() {
  const bar = $("#pickBar"); if (!bar) return;
  const n = [...S.pick].filter(id => S.songs.some(s => s.id === id)).length;
  bar.hidden = !S.pickMode;
  $("#pickCount").textContent = n ? `${n} selected` : "Select songs";
  const del = $("#pickDel"); del.disabled = !n; del.querySelector(".lbl").textContent = n > 1 ? `Delete ${n} songs` : "Delete";
  del.title = n ? "" : "Select one or more songs first";
}
$("#pickBtn").onclick = () => setPickMode(!S.pickMode);
$("#pickAll").onclick = () => { visibleIds().forEach(id => S.pick.add(id)); renderList(); };
$("#pickNone").onclick = () => setPickMode(false);
$("#pickDel").onclick = () => deleteSongs([...S.pick]);

// a small menu for one row (right-click, ⋮ or the context-menu key)
function rowMenu(id, x, y, from) {
  const s = S.songs.find(v => v.id === id); if (!s) return;
  const m = $("#rowMenu"), many = S.pick.size > 1 && S.pick.has(id);
  m.innerHTML = `<div class="mhead">${esc(many ? S.pick.size + " songs selected" : s.title)}</div>
    ${many ? "" : `<button role="menuitem" data-m="open"><span class="ms">open_in_new</span>Open</button>`}
    ${many || !s.has_audio ? "" : `<button role="menuitem" data-m="play"><span class="ms">play_arrow</span>Play</button>`}
    <button role="menuitem" data-m="pick"><span class="ms">${S.pick.has(id) ? "check_box" : "check_box_outline_blank"}</span>${S.pick.has(id) ? "Unselect" : "Select"}</button>
    <div class="sep"></div>
    <button role="menuitem" data-m="del" class="danger"><span class="ms">delete</span>${many ? `Delete ${S.pick.size} songs…` : "Delete…"}</button>`;
  $$(".menu").forEach(x => (x.hidden = true));
  m.hidden = false; m._from = from; m._id = id;
  const r = m.getBoundingClientRect();
  m.style.left = Math.min(x, innerWidth - r.width - 8) + "px"; m.style.top = Math.min(y, innerHeight - r.height - 8) + "px";
  m.querySelector("button").focus();
}
$("#rowMenu").addEventListener("click", e => {
  const b = e.target.closest("[data-m]"), m = $("#rowMenu"); if (!b) return;
  const id = m._id, many = S.pick.size > 1 && S.pick.has(id); m.hidden = true;
  if (b.dataset.m === "open") selectSong(id);
  if (b.dataset.m === "play") selectSong(id, true);
  if (b.dataset.m === "pick") pickRow(id, "toggle");
  if (b.dataset.m === "del") deleteSongs(many ? [...S.pick] : [id]);
});
$("#rowMenu").addEventListener("keydown", e => {
  const items = $$("#rowMenu [role=menuitem]"), i = items.indexOf(document.activeElement);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length].focus(); }
  if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); e.stopPropagation(); const m = $("#rowMenu"); m.hidden = true; if (m._from && m._from.focus) m._from.focus(); }
});

// one confirm dialog for every song delete: names the songs, says it is permanent, Cancel has the focus
function confirmDelete(songs, opts = {}) {
  return new Promise(res => {
    const d = $("#confirmDlg"), n = songs.length, ids = new Set(songs.map(s => s.id));
    const kids = S.songs.filter(s => s.parent && ids.has(s.parent) && !ids.has(s.id)).length;
    const busy = S.jobs.filter(j => (j.status === "running" || j.status === "queued") && [j.song, (j.params || {}).song, (j.params || {}).parent].some(x => ids.has(x))).length;
    const names = songs.slice(0, 8).map(s => `<li><b>${esc(s.title)}</b><span class="muted">${esc(KIND[s.kind] || s.kind || "")}${s.duration ? " · " + fmt(s.duration) : ""}</span></li>`).join("")
      + (n > 8 ? `<li class="muted">and ${n - 8} more</li>` : "");
    $("#confirmTitle").textContent = opts.title || (n > 1 ? `Delete ${n} songs?` : `Delete “${songs[0].title}”?`);
    $("#confirmBody").innerHTML = `<ul class="del-list">${names}</ul>
      <p><b>This is permanent.</b> ${n > 1 ? "Their" : "Its"} audio, score, stems, masters and analysis are removed from this Mac. There is no undo.</p>
      ${opts.note ? `<p>${opts.note}</p>` : ""}
      ${kids ? `<p class="muted">${kids} other version${kids > 1 ? "s" : ""} made from ${n > 1 ? "them" : "it"} stay${kids > 1 ? "" : "s"} in the library, marked “original deleted”.</p>` : ""}
      ${busy ? `<p class="warn-line"><span class="ms">warning</span>${busy} job${busy > 1 ? "s are" : " is"} still working on ${n > 1 ? "these songs" : "this song"}; ${busy > 1 ? "they" : "it"} will fail.</p>` : ""}`;
    const ok = $("#confirmOk"); ok.querySelector(".lbl").textContent = opts.ok || (n > 1 ? `Delete ${n} songs` : "Delete song");
    const back = document.activeElement;
    const backId = back && back.closest && back.closest("#list .item") ? back.closest("#list .item").dataset.id : null;
    const done = v => {
      d.onclose = null; if (d.open) d.close();
      // the list may have been redrawn while the dialog was open: find the same row again
      const el = back && back.isConnected ? back : backId ? $(`#list .item[data-id="${CSS.escape(backId)}"]`) : null;
      if (el && el.focus) { if (el.classList.contains("item")) el.tabIndex = 0; el.focus(); }
      res(v);
    };
    ok.onclick = () => done(true); $("#confirmCancel").onclick = () => done(false);
    d.onclose = () => done(false);
    d.showModal(); $("#confirmCancel").focus();
  });
}
// delete songs after an explicit confirm, then select a sensible next song (the row below, else above) and refresh
async function deleteSongs(ids, opts = {}) {
  const songs = ids.map(id => S.songs.find(s => s.id === id)).filter(Boolean);
  if (!songs.length) return false;
  if (!(await confirmDelete(songs, opts))) return false;
  const gone = new Set(songs.map(s => s.id)), order = visibleIds();
  let next = opts.select || null;
  if (!next && S.cur && gone.has(S.cur.id)) {
    const i = order.indexOf(S.cur.id), after = order.slice(i + 1).find(x => !gone.has(x)), before = order.slice(0, Math.max(0, i)).reverse().find(x => !gone.has(x));
    next = after || before || (S.songs.find(s => !gone.has(s.id)) || {}).id || null;
  }
  const curGone = !!(S.cur && gone.has(S.cur.id)), t = audio.currentTime || 0;
  if (curGone) audio.pause();
  const failed = [];
  for (const s of songs) {
    try { await api("/api/songs/" + s.id, { method: "DELETE" }); }
    catch (e) { if (!/not found/i.test(e.message)) failed.push(s.title + ": " + e.message); }
    S.peaks.delete(s.id); S.pick.delete(s.id);
    if (typeof LAB !== "undefined" && LAB.results[s.id]) { delete LAB.results[s.id]; labSaveResults(); }
    if (typeof EMO !== "undefined") EMO.cache.delete(s.id);
  }
  if (!S.pick.size) S.pickMode = false, $("#pickBtn").setAttribute("aria-pressed", false);
  if (typeof LAB !== "undefined") LAB.ab.a = LAB.ab.b = null;
  await refreshSongs();
  if (curGone || opts.select) { if (next) await selectSong(next, false, opts.select ? t : null); else showWelcome(); }
  else if (S.cur) { if (typeof abSync === "function") { abSync(); renderVersions(); } renderHead(); }
  const n = songs.length - failed.length;
  if (failed.length) toast("Could not delete: " + failed.join("; "), null, null, { icon: "error", cls: "qc-bad", ms: 9000 });
  if (n) toast(opts.done || (n > 1 ? `Deleted ${n} songs` : `Deleted “${songs[0].title}”`), null, null, { icon: "delete" });
  const row = S.cur && $(`#list .item[data-id="${S.cur.id}"]`); if (row && document.activeElement === document.body) { row.tabIndex = 0; row.focus({ preventScroll: true }); }
  return true;
}
function updateListPlayIcons() {
  $$("#list .item").forEach(it => {
    const s = S.songs.find(x => x.id === it.dataset.id); if (!s || !s.has_audio) return;
    const ic = it.querySelector(".mini .ms"), want = S.cur && S.cur.id === s.id && !audio.paused ? "pause" : "play_arrow";
    if (ic.textContent !== want) ic.textContent = want;
  });
}

// ------------------------------------------------------------------ song selection
const audio = $("#audio");
let selSeq = 0;
async function selectSong(id, autoplay, keepTime) {
  const n = ++selSeq;
  let m;
  try { m = await api("/api/songs/" + id); } catch { if (n === selSeq) toast("Song not found"); return; }
  if (n !== selSeq) return;       // another song was picked while this one loaded
  const same = S.cur && S.cur.id === id;
  S.cur = m; S.lastSeed = m.seed;
  history.replaceState(null, "", "#song=" + id);
  const atlas = typeof LAB !== "undefined" && LAB.atlasOpen;
  $("#welcome").hidden = true; $("#song").hidden = atlas; $("#inlineForm").hidden = true;
  if (!same) { S.region = null; S.loop = false; S.qc = null; S.stems = []; S.meters = null; S.srcMeters = null; S.release = null; S.view = { t0: 0, dur: m.duration || 1 }; resetMixer(); }
  renderHead();
  const engine = engineOf(m);
  $("#planOnly").hidden = !!m.has_audio; $("#arrange").hidden = !m.has_audio;
  // remake availability
  const scored = engine !== "ace", tokens = hasTokens(m);
  const noScore = !m.has_score || m.cot === "off";
  const dis = (id, off, why) => { const b = $("#" + id); b.disabled = !!off; b.title = off ? why : ""; };
  dis("aRedo", !tokens, "Needs a YuE2 or Flash song with saved tokens");
  dis("aRestyle", !scored || noScore, "Needs a song made with a score");
  dis("aSwitch", !tokens || noScore || (m.duration || 0) < 56, !tokens || noScore ? "Needs a YuE2 or Flash song made with a score" : "Needs a song longer than ~56 s");
  dis("aEdit", !m.has_score, "This song has no score");
  dis("aStudio", !tokens, "Needs a YuE2 or Flash song with saved tokens");
  $("#aStudio").title = !tokens ? $("#aStudio").title : engine === "flash" ? "Render this song's tokens with YuE2, 32 steps: same song, YuE2's sound" : "";
  dis("aExtend", !m.has_audio || (!tokens && !(S.caps && S.caps.tools.ace)), "Needs saved tokens, or ACE-Step installed");
  // audio
  if (m.has_audio) {
    const keepSrc = same && S.src.file !== "song.m4a" && ((m.masters || []).some(x => x.preview === S.src.file) || S.src.file === "mix-remix.m4a");
    if (!keepSrc) S.src = { file: "song.m4a", label: "Original" };
    const url = `/files/songs/${m.id}/${S.src.file}`;
    if (!audio.src.endsWith(url)) {
      const t = keepTime != null ? keepTime : 0;
      audio.src = url;
      if (t) onLoaded(() => { audio.currentTime = Math.min(t, Math.max(0, (audio.duration || t) - 0.5)); });
    }
    if (autoplay) audio.play().catch(() => {});
    loadSongData(m.id);
  } else { audio.pause(); audio.removeAttribute("src"); audio.load(); }
  renderSourceUI(); updatePlay(); renderList(); updateAt(); renderTakes();
  if (typeof arrangeSong === "function") arrangeSong();
  if ($("#sub-sheet").classList.contains("active")) renderSongSheet();
  const t = activeTab();
  if (t === "agent") agentContext();
  if (t === "mix") renderMix();
  if (t === "release") loadRelease();
  if (typeof songChangedPanels === "function") songChangedPanels();
  if (typeof emoSongChanged === "function") emoSongChanged();
  if (typeof labSongChanged === "function") labSongChanged(same);
}
async function reloadCur() {
  if (!S.cur) return;
  const t = audio.currentTime;
  await selectSong(S.cur.id, false, t);
}
async function loadSongData(id) {
  const get = p => api(`/api/songs/${id}/${p}`).catch(() => null);
  const [pk, qc, st, me] = await Promise.all([
    S.peaks.has(id) ? null : get("peaks"), get("qc"), S.cur && S.cur.has_stems ? get("stems") : null, get("meters")]);
  if (!S.cur || S.cur.id !== id) return;
  if (pk) S.peaks.set(id, pk.peaks || []);
  S.qc = qc && qc.score != null ? qc : (qc || {});
  S.stems = (st && st.stems) || [];
  S.meters = me && me.lufs !== undefined ? me : null;
  await updateSrcMeters();
  if (typeof arrangeSong === "function") arrangeSong();
  renderHead();
  if (activeTab() === "mix") renderMix();
}

function renderHead() {
  const m = S.cur; if (!m) return;
  const parent = m.parent && S.songs.find(s => s.id === m.parent);
  const steps = m.steps || 8, eng = engineOf(m);
  const key = m.key || m.keyscale, bpm = m.bpm;
  $("#songKicker").innerHTML = [
    `<span class="pill eng">${{ ace: "ACE-Step", flash: "ACE Flash", yue2: "YuE2" }[eng]}</span>`,
    `<span class="pill">${esc(KIND[m.kind] || m.kind)}</span>`,
    m.duration ? `<span class="pill mono">${fmt(m.duration)}</span>` : "",
    // songwriting mode, quality and seed live in Details (Lyrics · Score · Details below): the header keeps what you scan for
    bpm ? `<span class="pill mono">${esc(bpm)} BPM</span>` : "", key ? `<span class="pill">${esc(key)}</span>` : "",
    m.language ? `<span class="pill">${esc(langName(m.language))}</span>` : "",
    m.project ? `<span class="pill"><span class="ms" style="font-size:12px;vertical-align:-2px">folder</span> ${esc(m.project)}</span>` : "",
    parent ? `<span>from <a data-goto="${parent.id}" tabindex="0" role="link">${esc(parent.title)}</a></span>` : (m.parent ? `<span class="muted gone-parent" title="The song this was made from has been deleted">original deleted</span>` : ""),
    m.note ? `<span class="muted">${esc(m.note)}</span>` : "",
  ].join("");
  $("#songTitle").textContent = m.title; $("#songStyle").textContent = m.style || "";
  $("#songStyle").title = m.style || "";
  $("#favBtn").classList.toggle("on", !!m.favorite); $("#favBtn").setAttribute("aria-pressed", !!m.favorite);
  $("#rating").innerHTML = [1, 2, 3, 4, 5].map(i => `<button data-r="${i}" class="${(m.rating || 0) >= i ? "on" : ""}" role="radio" aria-checked="${m.rating === i}" aria-label="${i} star${i > 1 ? "s" : ""}"><span class="ms">star</span></button>`).join("");
  // QC badge
  const q = S.qc && S.qc.score != null ? S.qc : m.qc;
  const b = $("#qcBadge");
  if (q && q.score != null) { const v = verdictOf(q); b.hidden = false; b.className = "qc-badge " + v; b.innerHTML = `<span class="v"></span>QC ${q.score}`; b.title = `Take check: ${q.score}/100 (${v})`; }
  else b.hidden = true;
  // rights banner (covers / YouTube sources)
  const flags = m.rights_flags || [];
  if (isCoverish(m)) {
    $("#rightsBanner").hidden = false;
    $("#rightsBannerText").innerHTML = `<b>Personal use — not cleared for release.</b> ${flags.length ? "Flags: " + flags.map(esc).join(", ") + ". " : ""}This ${m.kind === "cover" ? "cover" : "song"} derives from someone else's recording or words; it needs licences before any release. See Release.`;
  } else $("#rightsBanner").hidden = true;
  renderDownloads();
  renderDetails();
}
function renderDetails() {
  const m = S.cur, steps = m.steps || 8;
  const d = {
    Engine: ENGINES[engineOf(m)] + (m.route ? " · " + m.route : "") + (engineOf(m) === "yue2" && (m.tools_used || []).includes("ace_music") ? " · tokens from " + ENGINES.flash : ""),
    Kind: KIND[m.kind] || m.kind, Created: new Date(m.created * 1000).toLocaleString(), Duration: m.duration ? fmt(m.duration) + (m.frames ? ` (${m.frames} tokens)` : "") : "—",
    Songwriting: { full: "Full score", melody: "Melody", off: "Direct" }[m.cot] || m.cot, Quality: engineOf(m) === "yue2" && m.has_audio ? `${steps >= 32 ? "Studio" : steps >= 16 ? "High" : "Fast"} (${steps} steps)` : engineOf(m) === "flash" && m.has_audio ? `${m.loop_depth === 3 ? "High" : "Standard"} (${steps} steps, ${m.loop_depth || 2} passes)` : null, Score: m.abc_source || null, Seed: m.seed, Guidance: m.guidance ?? "auto",
    Model: m.model, VAE: m.vae || null, "Render time": m.seconds_taken ? m.seconds_taken + " s" : "—",
    Sampling: Object.keys(m.sampling || {}).length ? JSON.stringify(m.sampling) : "defaults",
    "Max length": m.max_seconds ? fmt(m.max_seconds) : "full", "Redo from": m.from_seconds != null ? fmt(m.from_seconds) : null,
    Region: m.region ? m.region.map(x => fmt(x)).join(" – ") : null, "Length guard": m.length_guard != null ? String(m.length_guard) : null,
    "Style B": m.style_b || null, "Switch at": m.switch_at != null ? fmt(m.switch_at) : null, Reference: m.reference || null,
    LoRA: m.ar_lora || m.nar_lora || m.ace_lora || m.flash_lora || null, Truncated: m.truncated ? "yes" : null, Folder: "outputs/songs/" + m.id,
  };
  $("#details").innerHTML = Object.entries(d).filter(([, v]) => v != null && v !== "").map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("");
}
function renderDownloads() {
  const m = S.cur;
  const it = (href, label, ext, icon = "download") => `<a href="${esc(href)}" download role="menuitem"><span class="ms">${icon}</span>${esc(label)}<small>${esc(ext)}</small></a>`;
  const base = `/files/songs/${m.id}/`;
  let h = `<div class="mhead">Song</div>`;
  if (m.has_audio) h += it(base + "song.wav?download=1", "Mix · WAV 48 kHz", "wav") + it(base + "song.m4a?download=1", "Mix · AAC", "m4a");
  (m.masters || []).forEach(x => { h += it(base + x.file + "?download=1", "Master · " + (x.label || x.preset), "wav", "equalizer"); });
  if (m.remix) h += it(base + "mix-remix.wav?download=1", "Stem remix", "wav", "tune");
  if ((m.stems || []).length) { h += `<div class="sep"></div><div class="mhead">Stems</div>`; m.stems.forEach(s => { h += it(`${base}stems/${s.file.split("/").pop()}?download=1`, s.name, "wav", "graphic_eq"); }); }
  h += `<div class="sep"></div><div class="mhead">Data</div>`;
  if (m.has_score) h += it(base + "score.abc?download=1", "ABC score", "abc", "music_note");
  (m.midis || []).forEach(f => { h += it(base + f + "?download=1", f, "mid", "piano"); });
  if (m.frames) h += it(base + "semantic.json?download=1", "Semantic tokens", "json", "data_object");
  h += it(base + "meta.json?download=1", "Settings", "json", "tune");
  h += `<a href="/api/songs/${m.id}/provenance" download="${esc(fileBase(m.title))}-provenance.json" role="menuitem"><span class="ms">fingerprint</span>Provenance record<small>json</small></a>`;
  if (m.has_audio && m.kind !== "switch") h += it(base + "run.log.txt?download=1", "Engine log", "txt", "terminal");
  $("#dlMenu").innerHTML = h;
  $("#dlMenu").dataset.song = m.id; $("#dlMenu").dataset.checked = "";
}
const fileBase = t => (String(t || "song").replace(/[^\w -]/g, "").trim().replace(/\s+/g, "-").slice(0, 40) || "song");
// when the Downloads menu opens: drop entries whose file is not there (an old song without a log, a deleted song),
// so a click never saves an error page as a file. One tiny ranged GET per entry, once per song.
async function checkDownloads() {
  const box = $("#dlMenu"), sid = box.dataset.song; if (!sid || box.dataset.checked === sid) return;
  box.dataset.checked = sid;
  await Promise.all($$("a[href]", box).map(async a => {
    let ok = false;
    try { const r = await fetch(a.getAttribute("href").replace(/[?&]download=1/, ""), { headers: { Range: "bytes=0-0" } }); ok = r.ok; if (r.body) r.body.cancel().catch(() => {}); } catch { }
    if (!ok && box.dataset.song === sid) { a.hidden = true; a.setAttribute("aria-hidden", "true"); }
  }));
  $$(".mhead", box).forEach(h => { let n = h.nextElementSibling, any = false; while (n && !n.classList.contains("mhead")) { if (n.tagName === "A" && !n.hidden) any = true; n = n.nextElementSibling; } h.hidden = !any; });
}

// takes
function renderTakes() {
  const box = $("#takes"), m = S.cur;
  if (!isTake(m)) { box.hidden = true; return; }
  const done = S.songs.filter(s => s.group === m.group && isTake(s));
  const pend = S.jobs.filter(j => j.group === m.group && (j.status === "running" || j.status === "queued"));
  // the other takes were deleted (or never finished): nothing to compare, so no takes bar
  if (done.length < 2 && !pend.length) { box.hidden = true; box.dataset.h = ""; return; }
  const n = Math.max(m.takes || 0, done.length + pend.length);
  const cells = [];
  for (let t = 1; t <= n; t++) {
    const s = done.find(x => x.take === t), j = pend.find(x => x.take === t);
    if (s) {
      const q = s.qc || {}, v = verdictOf(q);
      cells.push(`<button class="take ${s.id === m.id ? "cur" : ""}" data-take="${s.id}" aria-label="Take ${t}"><b>${s.favorite ? '<span class="ms">favorite</span>' : ""}Take ${t} <kbd>${t}</kbd></b>${q.score != null ? `<span class="qc-pill ${v}" title="QC ${q.score}${q.lyric_match != null ? " · lyric match " + Math.round(q.lyric_match) + "%" : ""}">${q.score}</span>` : "<span></span>"}<small>${fmt(s.duration)} · seed ${s.seed}${q.lyric_match != null ? ` · words ${Math.round(q.lyric_match)}%` : ""}</small></button>`);
    } else if (j) cells.push(`<div class="take pending"><b>Take ${t}</b><span></span><small>${j.status === "queued" ? "queued" : esc(j.stage)}</small><div class="tbar"><i style="width:${Math.round(j.progress * 100)}%"></i></div></div>`);
  }
  box.hidden = false;
  const html = `<div class="takes-head"><b>Takes</b><span class="hint">switching keeps the playhead — compare the same moment</span><span class="grow"></span>
    <button class="text-btn" id="keepTake"><span class="ms">favorite</span>Keep this take</button>
    <button class="text-btn" id="discardTakes" ${done.length > 1 && !pend.length ? "" : "disabled"}><span class="ms">delete_sweep</span>Discard others</button></div>
    <div class="take-row">${cells.join("")}</div>`;
  if (box.dataset.h !== html) { box.innerHTML = html; box.dataset.h = html; }
}
async function switchTake(id) {
  const t = audio.currentTime || 0, playing = !audio.paused;
  await selectSong(id, false, t);
  const go = () => { audio.currentTime = Math.min(t, Math.max(0, (audio.duration || t) - 0.5)); if (playing) audio.play().catch(() => {}); tickOnce(); };
  audio.readyState >= 1 ? go() : onLoaded(go);
}
$("#takes").onclick = async e => {
  const t = e.target.closest("[data-take]"); if (t) return switchTake(t.dataset.take);
  if (e.target.closest("#keepTake")) { if (!S.cur.favorite) await setFav(true); toast("Kept take " + S.cur.take + " (favorite)"); }
  if (e.target.closest("#discardTakes")) {
    const others = S.songs.filter(s => s.group === S.cur.group && isTake(s) && s.id !== S.cur.id);
    await deleteSongs(others.map(o => o.id), { title: `Keep take ${S.cur.take} and delete the other ${others.length}?`, ok: `Delete ${others.length} take${others.length > 1 ? "s" : ""}`, done: "Kept take " + S.cur.take });
  }
};

// header actions
$("#songKicker").onclick = e => { const g = e.target.closest("[data-goto]"); if (g) selectSong(g.dataset.goto); };
$("#songKicker").onkeydown = e => { const g = e.target.closest("[data-goto]"); if (g && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); selectSong(g.dataset.goto); } };
function showWelcome() { if (typeof atlasClose === "function") atlasClose(true); S.cur = null; audio.pause(); $("#song").hidden = true; $("#welcome").hidden = false; history.replaceState(null, "", "#"); renderList(); renderSourceUI(); }
$("#homeBtn").onclick = showWelcome;
async function saveMeta(patch) {
  const cur = S.cur, m = await post("/api/songs/" + cur.id, patch);
  Object.assign(cur, m); refreshSongs(); if (S.cur === cur) renderHead();
  return m;
}
$("#songTitle").onclick = async () => { const t = prompt("Rename", S.cur.title); if (!t || !t.trim()) return; await saveMeta({ title: t.trim() }); };
$("#songTitle").onkeydown = e => { if (e.key === "Enter") $("#songTitle").click(); };
async function setFav(f) { await saveMeta({ favorite: f }); }
$("#favBtn").onclick = () => setFav(!S.cur.favorite);
$("#rating").onclick = e => { const b = e.target.closest("[data-r]"); if (!b) return; const r = Number(b.dataset.r); saveMeta({ rating: S.cur.rating === r ? 0 : r }); };
$("#qcBadge").onclick = () => $("#qcCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
$("#delBtn").onclick = () => S.cur && deleteSongs([S.cur.id]);
function menu(btn, m) {
  btn.onclick = e => {
    e.stopPropagation(); const open = m.hidden; $$(".menu").forEach(x => (x.hidden = true)); m.hidden = !open; btn.setAttribute("aria-expanded", open);
    if (open) { updateAt(); if (m.id === "dlMenu") checkDownloads(); const f = m.querySelector("[role=menuitem]:not([hidden]):not(:disabled)"); if (f && e.detail === 0) f.focus(); }
  };
  // arrow keys move inside an open menu; Esc closes it (handled globally)
  m.addEventListener("keydown", e => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const items = $$("[role=menuitem]", m).filter(x => !x.hidden && !x.disabled), i = items.indexOf(document.activeElement);
    e.preventDefault(); e.stopPropagation(); if (items.length) items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length].focus();
  });
}
menu($("#dlBtn"), $("#dlMenu")); menu($("#remakeBtn"), $("#remakeMenu"));
document.addEventListener("click", e => { if (!e.target.closest(".menu") && !e.target.closest("[data-rowmenu]")) closeMenus(); });
// open popup menus close with Esc (focus goes back to the button that opened them)
function closeMenus(focusBack) {
  let closed = false;
  $$(".menu").forEach(x => { if (!x.hidden) { x.hidden = true; closed = true; const b = x.id === "rowMenu" ? x._from : x.parentElement && x.parentElement.querySelector("[aria-haspopup]"); if (b) { b.setAttribute && b.hasAttribute("aria-expanded") && b.setAttribute("aria-expanded", "false"); if (focusBack && b.focus) b.focus(); } } });
  return closed;
}
$("#remakeMenu").addEventListener("click", () => ($("#remakeMenu").hidden = true));

// ------------------------------------------------------------------ transport & playback source
function togglePlay() { if (!S.cur || !S.cur.has_audio) return; if (S.mix.on) ensureCtx(); audio.paused ? audio.play().catch(() => {}) : audio.pause(); }
function updatePlay() {
  const p = !audio.paused;
  $("#playIcon").textContent = p ? "pause" : "play_arrow"; $("#playBtn").classList.toggle("playing", p);
  updateListPlayIcons();
}
function curDur() { return audio.duration && isFinite(audio.duration) ? audio.duration : (S.cur && S.cur.duration) || 0; }
function updateAt() {
  const t = audio.currentTime || 0;
  const put = (el, v) => { if (el.textContent !== v) el.textContent = v; };
  $$(".at").forEach(s => put(s, fmt(t)));
  put($("#tCur"), fmtT(t)); put($("#tDur"), fmtT(curDur()));
}
$("#playBtn").onclick = togglePlay;
$("#tStart").onclick = () => seek(0);
function seek(t) { if (!S.cur || !S.cur.has_audio) return; audio.currentTime = Math.max(0, Math.min(curDur() - 0.05, t)); tickOnce(); }
audio.addEventListener("play", () => { updatePlay(); startTick(); if (typeof mixerPlay === "function") mixerPlay(); });
audio.addEventListener("pause", () => { updatePlay(); tickOnce(); if (typeof mixerPause === "function") mixerPause(); });
audio.addEventListener("ended", updatePlay);
audio.addEventListener("seeked", () => { tickOnce(); if (typeof mixerSeek === "function") mixerSeek(); });
audio.addEventListener("loadedmetadata", () => { updateAt(); if (typeof drawAll === "function") drawAll(); });
audio.addEventListener("timeupdate", () => { if (document.hidden) tickOnce(); });      // a background tab gets no animation frames: keep the loop going
// run fn once the audio just set has loaded, unless another file replaced it first
function onLoaded(fn) { const src = audio.src; audio.addEventListener("loadedmetadata", () => { if (audio.src === src) fn(); }, { once: true }); }
let raf = 0;
function startTick() { cancelAnimationFrame(raf); const loop = () => { tickOnce(); if (!audio.paused) raf = requestAnimationFrame(loop); }; raf = requestAnimationFrame(loop); }
function tickOnce() {
  if (S.loop && S.region && !audio.paused && audio.currentTime >= S.region[1]) { audio.currentTime = S.region[0]; if (typeof mixerSeek === "function") mixerSeek(); }
  updateAt();
  if (typeof onTick === "function") onTick();
  if (typeof labOnTick === "function") labOnTick();
  if (typeof emoTick === "function") emoTick();
}

// A/B: original / masters / remix — same playhead
function sources() {
  const m = S.cur; if (!m || !m.has_audio) return [];
  const out = [{ file: "song.m4a", label: "Original", meters: "song" }];
  (m.masters || []).forEach(x => out.push({ file: x.preview || x.file, label: (x.source === "mix-remix.wav" ? "Remix · " : "Master · ") + (x.label || x.preset), master: x }));
  if (m.remix) out.push({ file: "mix-remix.m4a", label: "Remix (raw)" });
  return out;
}
async function setSource(file, label) {
  if (!S.cur) return;
  const t = audio.currentTime || 0, playing = !audio.paused;
  S.src = { file, label: label || file };
  audio.src = `/files/songs/${S.cur.id}/${file}`;
  onLoaded(() => { audio.currentTime = Math.min(t, Math.max(0, audio.duration - 0.3)); if (playing) audio.play().catch(() => {}); });
  renderSourceUI(); await updateSrcMeters();
}
function renderSourceUI() {
  const chip = $("#srcChip"), src = sources();
  chip.hidden = !S.cur || !S.cur.has_audio;
  chip.textContent = S.src.label; chip.classList.toggle("master", S.src.file !== "song.m4a");
  chip.title = src.length > 1 ? "Playback source — click to cycle (A/B keeps the playhead)" : "Original mix (master the song in Mix & Master to A/B)";
  $("#mixSrcLabel").textContent = S.src.label;
  if (typeof renderAB === "function") renderAB();
}
$("#srcChip").onclick = () => {
  const src = sources(); if (src.length < 2) { tab("mix"); return; }
  const i = src.findIndex(s => s.file === S.src.file), n = src[(i + 1) % src.length];
  setSource(n.file, n.label);
};
async function updateSrcMeters() {
  const m = S.cur; let me = null;
  if (m && S.src.file === "song.m4a") me = S.meters;
  else if (m && S.src.file.startsWith("master-")) {
    const json = S.src.file.replace(/\.(m4a|wav)$/, ".json");
    try { me = (await api(`/files/songs/${m.id}/${json}`)).meters || null; } catch { me = null; }
    if (!me && m.master_meters) me = m.master_meters;
  }
  S.srcMeters = me;
  const set = (id, v, hot) => { const el = $(id); el.textContent = v; el.classList.toggle("hot", !!hot); };
  set("#rdLufs", me ? dB(me.lufs) : "—"); set("#rdTp", me ? dB(me.true_peak) : "—", me && me.true_peak > -1); set("#rdLra", me && me.lra != null ? Number(me.lra).toFixed(1) : "—");
  if (activeTab() === "mix") renderMeters();
}

// ------------------------------------------------------------------ remake menu
function fromSong(m, extra) {
  return Object.assign({ style: m.style, lyrics: m.lyrics, cot: m.cot, steps: engineOf(m) === "yue2" ? m.steps || 8 : 8, max_seconds: m.max_seconds, guidance: m.guidance,
    sampling: m.sampling || {}, model: m.model && m.model.includes("q4") ? "q4_0" : m.model && m.model.includes("bf16") ? "bf16" : "q8_0",
    vae: m.vae && m.vae.includes("f32") ? "f32" : "f16", parent: m.id, project: m.project || undefined, bpm: m.bpm, key: m.key, language: m.language,
    rights_flags: m.rights_flags || undefined }, extra);
}
function aceFromSong(m, extra) {
  return Object.assign({ route: "text2music", style: m.style, lyrics: m.lyrics, language: m.language, bpm: m.bpm, keyscale: m.keyscale,
    timesignature: m.timesignature, max_seconds: m.duration, seed: -1, reference: m.reference || undefined, project: m.project || undefined,
    ace_lora: m.ace_lora || undefined }, extra);
}
function flashFromSong(m, extra) {
  const file = String(m.model || "");
  return Object.assign({ style: m.style, lyrics: m.lyrics, language: m.language, max_seconds: m.max_seconds, score: m.cot !== "off", loop_depth: m.loop_depth,
    flash_steps: m.steps, flash_model: file.includes("q4_0") ? "q4_0" : file.includes("f16") ? "f16" : "q8_0", flash_lora: m.flash_lora, parent: m.id,
    project: m.project || undefined, bpm: m.bpm, key: m.key, rights_flags: m.rights_flags || undefined }, extra);
}
// a new version of a song with the engine that made it: `extra` is what differs (style, seed, score, note…)
function again(m, extra, label, takes = 1) {
  const e = engineOf(m);
  if (e === "ace") return submit("ace", aceFromSong(m, { parent: m.id, seed: extra.seed, style: extra.style || m.style }), label, takes);
  return submit(e === "flash" ? "flash" : "song", (e === "flash" ? flashFromSong : fromSong)(m, extra), label, takes);
}
const at = () => Math.round((audio.currentTime || 0) * 10) / 10;
const ownScore = m => m.abc_source === "supplied" ? m.abc : "";
$("#aVariation").onclick = () => { const m = S.cur; again(m, { mode: "variation", seed: -1, abc: ownScore(m) }, "Variation · " + m.title); };
$("#aBest").onclick = () => { const m = S.cur; again(m, { mode: "variation", seed: -1, abc: ownScore(m), note: "best of 4 · " + m.title }, "Best of 4 · " + m.title, 4); };
function redoFrom(t) {
  const m = S.cur;
  if (!hasTokens(m)) return toast("Redo from the playhead needs a YuE2 or Flash song with saved tokens");
  if (t < 2 || t > (m.duration || 0) - 3) return toast("Put the playhead where the new take should start (2 s in, 3 s before the end)");
  submit("song", fromSong(m, { mode: "redo", seed: -1, from_seconds: Math.round(t * 10) / 10 }), `Redo from ${fmt(t)} · ${m.title}`, 1);
}
$("#aRedo").onclick = () => redoFrom(at());
$("#aRestyle").onclick = () => openInline("restyle");
$("#aSwitch").onclick = () => openInline("switch");
$("#aExtend").onclick = () => openInline("extend");
$("#aEdit").onclick = $("#planEdit").onclick = () => { loadIntoCreate(S.cur); loadScore(S.cur.abc, S.cur); tab("score"); };
$("#planRender").onclick = () => { const m = S.cur; again(m, Object.assign({ mode: "remake", abc: m.abc, seed: m.seed }, engineOf(m) === "yue2" ? { steps: Number(store.qual) } : {}), m.title); };
$("#aStudio").onclick = () => {
  const m = S.cur, f32 = S.caps && S.caps.vaes.find(v => v.key === "f32" && v.available);
  submit("render", { parent: m.id, steps: 32, vae: f32 ? "f32" : (m.vae && m.vae.includes("f32") ? "f32" : "f16") }, "Studio render · " + m.title);
};
$("#aAgent").onclick = () => { tab("agent"); $("#feedback").focus(); };
// a song imported without the browser preview (song.m4a) still plays: fall back to its WAV once
audio.addEventListener("error", () => {
  const u = audio.currentSrc || audio.src || "", m = u.match(/\/files\/songs\/([^/]+)\/song\.m4a$/);
  if (m && S.cur && S.cur.id === m[1]) { const t = audio.currentTime; audio.src = `/files/songs/${m[1]}/song.wav`; if (t) onLoaded(() => (audio.currentTime = t)); }
});
$("#aCover").onclick = () => { S.cover = { song: S.cur.id, name: S.cur.title }; showCoverSrc(`/files/songs/${S.cur.id}/song.m4a`); tab("cover"); };
$("#aReuse").onclick = () => { loadIntoCreate(S.cur, true); tab("create"); toast("Settings loaded into Create"); };

// inline form: restyle / switch / extend / region replace / repaint
let inlineMode = null;
function openInline(mode) {
  const m = S.cur; inlineMode = mode; const f = $("#inlineForm"), body = $("#inlineBody");
  f.hidden = false;
  const r = S.region, t = at();
  const styleBox = (v, ph) => `<textarea id="inlineStyle" rows="2" placeholder="${esc(ph || "style")}">${esc(v || "")}</textarea>`;
  const seedBox = `<label>Seed<input type="number" id="inlineSeed" placeholder="random"></label>`;
  let label = "", hint = "", go = "Go";
  if (mode === "restyle") { label = "Restyle — same score, same lyrics, new sound"; body.innerHTML = styleBox(m.style); go = "Restyle"; hint = "keeps the melody & chords"; }
  if (mode === "switch") { label = `Switch style at ${fmt(t)}`; body.innerHTML = styleBox("", "style after the switch"); go = `Switch at ${fmt(t)}`; hint = t < 47 ? "put the playhead after 0:47" : "blends in over ~10 s · 4 engine passes"; }
  if (mode === "extend") {
    label = "Extend the ending";
    const ace = S.caps && S.caps.tools.ace;
    body.innerHTML = `<div class="row3"><label>Engine<select id="inlineEngine">${hasTokens(m) ? `<option value="yue2">YuE2 · continue tokens</option>` : ""}${ace ? `<option value="ace">ACE-Step · repaint the tail</option>` : ""}</select></label>
      <label>Add seconds<input type="number" id="inlineSecs" value="20" min="5" max="120" step="5"></label>${seedBox}</div>${styleBox(m.style, "style (optional)")}`;
    go = "Extend"; hint = "YuE2 continues without a score (direct); ACE-Step repaints a padded tail";
  }
  if (mode === "replace") {
    label = `Replace ${fmtT(r[0])} – ${fmtT(r[1])} (YuE2, experimental)`;
    body.innerHTML = `<div class="row3">${seedBox}</div>${styleBox(m.style, "style (optional)")}`;
    go = "Replace region"; hint = "keeps everything before and after; the seam at the end can be audible";
  }
  if (mode === "repaint") {
    label = `Repaint ${fmtT(r[0])} – ${fmtT(r[1])} (ACE-Step)`;
    body.innerHTML = `<div class="row3"><label>Mode<select id="inlineRmode"><option value="balanced">balanced</option><option value="conservative">conservative</option><option value="aggressive">aggressive</option></select></label>
      <label>Strength <span class="mono" id="inlineStrVal">0.70</span><input type="range" id="inlineStr" min="0" max="1" step="0.05" value="0.7"></label>${seedBox}</div>
      ${styleBox(m.style, "style for the region")}<textarea id="inlineLyrics" rows="3" placeholder="lyrics (optional — defaults to the song's)">${esc(m.lyrics || "")}</textarea>`;
    go = "Repaint region"; hint = "works on any audio, including YuE2 renders";
    $("#inlineStr").oninput = () => ($("#inlineStrVal").textContent = Number($("#inlineStr").value).toFixed(2));
  }
  $("#inlineLabel").textContent = label; $("#inlineHint").textContent = hint; $("#inlineGoText").textContent = go;
  const s = $("#inlineStyle"); if (s) s.focus();
  f.scrollIntoView({ block: "nearest" });
}
$("#inlineClose").onclick = () => ($("#inlineForm").hidden = true);
$("#inlineGo").onclick = () => {
  const m = S.cur, st = ($("#inlineStyle") || {}).value?.trim() || "";
  const seedV = $("#inlineSeed") && $("#inlineSeed").value !== "" ? Number($("#inlineSeed").value) : -1;
  if (inlineMode === "restyle") { if (!st) return toast("Describe the style"); again(m, { mode: "restyle", style: st, abc: m.abc, seed: m.seed, note: "restyle of " + m.title }, "Restyle · " + m.title); }
  if (inlineMode === "switch") {
    const t = at(); if (!st) return toast("Describe the new style");
    if (t < 47 || t > m.duration - 6) return toast("Pick a point after 0:47 and 6 s before the end");
    submit("switch", { parent: m.id, at_seconds: t, style_b: st, steps: fromSong(m).steps }, `Switch at ${fmt(t)} · ${m.title}`);
  }
  if (inlineMode === "extend") {
    const secs = Number($("#inlineSecs").value) || 20, eng = $("#inlineEngine").value;
    if (eng === "yue2") submit("extend", { parent: m.id, extend_seconds: secs, seed: seedV, style: st || undefined }, `Extend +${secs}s · ${m.title}`);
    else submit("ace", { route: "extend", parent: m.id, extend_seconds: secs, seed: seedV, style: st || m.style, lyrics: m.lyrics, language: m.language, title: m.title }, `Extend +${secs}s (ACE) · ${m.title}`);
  }
  if (inlineMode === "replace") { const r = S.region; submit("replace", { parent: m.id, start: +r[0].toFixed(2), end: +r[1].toFixed(2), seed: seedV, style: st && st !== m.style ? st : undefined }, `Replace ${fmt(r[0])}–${fmt(r[1])} · ${m.title}`); }
  if (inlineMode === "repaint") {
    const r = S.region;
    submit("ace", { route: "repaint", parent: m.id, start: +r[0].toFixed(2), end: +r[1].toFixed(2), seed: seedV, style: st || m.style, lyrics: $("#inlineLyrics").value || m.lyrics,
      repaint_mode: $("#inlineRmode").value, repaint_strength: Number($("#inlineStr").value), language: m.language, title: m.title }, `Repaint ${fmt(r[0])}–${fmt(r[1])} · ${m.title}`);
  }
  $("#inlineForm").hidden = true;
};
