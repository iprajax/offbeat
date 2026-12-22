/* OffBeat — Lab 2 core (docs/LAB2.md). Twenty more tools from seven plug-in modules: mixpro, edit, insight, raga,
   lyriclab, create, share. This file holds what the Lab 2 panels share — which endpoint each feature uses (one table,
   so a renamed endpoint is a one-line change), feature detection, small chart helpers, the song picker — plus the
   Edit view (Key & tempo, Radio edit, Mashup) and Harmonies in the Vocal view.
   Panels: lab2-mix.js (Mix tab), lab2-insight.js (Understand, Score, Groove, Sounds like), lab2-create.js (Create),
   lab2-share.js (Release videos, Karaoke). */
"use strict";
Object.assign(LAB_WORDS, {
  mixpro: { tool: "Mix tools", model: "restoration model" }, edit: { tool: "Edit tools", model: "" },
  insight: { tool: "Song insight", model: "instrument-tagging model" }, raga: { tool: "Raga and taal lens", model: "" },
  lyriclab: { tool: "Lyric lab", model: "" }, create: { tool: "Create tools", model: "melody model" }, share: { tool: "Share tools", model: "" },
});
const LAB2_MODS = ["mixpro", "edit", "insight", "raga", "lyriclab", "create", "share"];

// ------------------------------------------------------------------ endpoints per feature
// [module, type, candidate names]: the first name the loaded module really has wins.
const X2 = {
  mixer: ["mixpro", "get", ["mixer"]],
  mixPrep: ["mixpro", "job", ["mix-prepare"]],
  mixSave: ["mixpro", "post", ["mixer-save"]],
  bounce: ["mixpro", "job", ["mix-bounce"]],
  refCurves: ["mixpro", "get", ["ref-curves"]],
  refJob: ["mixpro", "job", ["ref-match"]],
  stereo: ["mixpro", "get", ["stereo"]],
  stereoFix: ["mixpro", "job", ["stereo-fix"]],
  restore: ["mixpro", "job", ["restore"]],
  restoreInfo: ["mixpro", "get", ["restore-info"]],
  songInfo: ["edit", "get", ["song-info"]],
  keyTempo: ["edit", "job", ["retune-song"]],
  radioPlan: ["edit", "get", ["cut-plan"]],
  radioJob: ["edit", "job", ["cut"]],
  mashPlan: ["edit", "get", ["mashup-plan"]],
  mashJob: ["edit", "job", ["mashup"]],
  harmonies: ["edit", "job", ["harmony"]],
  harmPlan: ["edit", "get", ["harmony-plan"]],
  structure: ["insight", "get", ["structure"]],
  structJob: ["insight", "job", ["insight"]],
  chords: ["insight", "get", ["chords"]],
  chordsJob: ["insight", "job", ["insight"]],
  midi: ["insight", "post", ["midi"]],
  midiGet: ["insight", "get", ["midi"]],
  midiJob: ["insight", "job", ["midi-export"]],
  instr: ["insight", "get", ["instruments"]],
  instrJob: ["insight", "job", ["instruments"]],
  similar: ["insight", "get", ["similar"]],
  libmap: ["insight", "get", ["library-map"]],
  simJob: ["insight", "job", ["insight-index"]],
  raga: ["raga", "get", ["raga"]],
  ragaJob: ["raga", "job", ["raga"]],
  taal: ["raga", "get", ["taal"]],
  taalJob: ["raga", "job", ["taal"]],
  lyric: ["lyriclab", "post", ["analyze"]],
  lyricGet: ["lyriclab", "get", ["analyze"]],
  rhymes: ["lyriclab", "get", ["rhymes"]],
  rhymesPost: ["lyriclab", "post", ["rhymes"]],
  hum: ["create", "job", ["hum-song"]],
  humInfo: ["create", "get", ["hum"]],
  humMelody: ["create", "job", ["hum-melody"]],
  farm: ["create", "job", ["take-farm"]],
  farmGet: ["create", "get", ["farm"]],
  farms: ["create", "get", ["farms"]],
  coach: ["create", "get", ["coach"]],
  coachPost: ["create", "post", ["coach"]],
  video: ["share", "job", ["lyric-video"]],
  short: ["share", "job", ["short-clip"]],
  bestWindow: ["share", "get", ["best-window"]],
  videos: ["share", "get", ["clips"]],
  clipDelete: ["share", "post", ["clip-delete"]],
  karaoke: ["share", "get", ["karaoke"]],
  karaPrep: ["share", "job", ["karaoke-prep"]],
  karaSave: ["share", "post", ["karaoke-score"]],
};
function x2(feat) {
  const d = X2[feat]; if (!d) return null;
  const [mod, type, names] = d, m = labMod(mod); if (!m) return null;
  const list = m[type === "job" ? "jobs" : type] || [];
  const name = names.find(n => list.includes(n)); return name ? { mod, type, name } : null;
}
const x2Has = feat => !!x2(feat);
// null when the feature can run, else one plain sentence (module missing / endpoint missing / model missing)
function x2Why(feat, opt = {}) {
  const d = X2[feat]; if (!d) return "Not available.";
  const mod = d[0], w = LAB_WORDS[mod] || { tool: mod };
  if (!S.caps) return "The studio is offline.";
  if (!labMod(mod)) return labInfo().errors[mod] ? `${w.tool} did not load when the studio started. Details are under “About this tool”.` : `${w.tool} ${LAB2_PENDING.has(mod) ? "are" : "is"} not installed in this studio yet.`;
  if (!x2(feat)) return "This action is not available in this version of the tool yet.";
  if (opt.model) return labWhy(mod, { model: opt.model, what: opt.what });
  return null;
}
const LAB2_PENDING = new Set(["mixpro", "edit", "create", "share"]);
async function x2Get(feat, q) { const e = x2(feat); if (!e) throw new Error("not available"); return labGet(e.mod, e.name, q); }
async function x2Post(feat, body) { const e = x2(feat); if (!e) throw new Error("not available"); return labPost(e.mod, e.name, body); }
function x2Run(feat, params, label) { const e = x2(feat); if (!e) { toast("Not available yet"); return Promise.resolve(null); } return labRun(e.name, params, label); }
const x2Kind = feat => (x2(feat) || {}).name || (X2[feat] || [0, 0, [""]])[2][0];
// every job kind the Lab 2 modules declare (used by lab.js to route finished jobs)
function lab2Kind(kind) { return LAB2_MODS.some(m => ((labMod(m) || {}).jobs || []).includes(kind)); }
const x2Lock = feats => feats.map(x2Kind).join(",");
// the module's caps (for limits, notes, presets)
const caps2 = mod => ((labMod(mod) || {}).caps) || {};

// ------------------------------------------------------------------ small shared helpers
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const pct = v => (isNum(v) ? Math.round(to100(v)) + "%" : "—");
const sid = () => (S.cur && S.cur.id) || null;
// pick the first array-ish value among keys
const pickArr = (o, ...ks) => { for (const k of ks) if (o && Array.isArray(o[k])) return o[k]; return []; };
const pickNum = (o, ...ks) => { for (const k of ks) if (o && isNum(o[k])) return o[k]; return null; };
const songById = id => S.songs.find(s => s.id === id) || (S.cur && S.cur.id === id ? S.cur : null);
// <select> of library songs with audio; `none` = first option text
function songPicker(id, value, opt = {}) {
  const list = S.songs.filter(s => s.has_audio && (!opt.exclude || s.id !== opt.exclude));
  const byProj = new Map(); list.forEach(s => { const k = s.project || ""; if (!byProj.has(k)) byProj.set(k, []); byProj.get(k).push(s); });
  const o = s => `<option value="${esc(s.id)}" ${s.id === value ? "selected" : ""}>${esc(s.title)}${s.bpm ? " · " + esc(s.bpm) + " BPM" : ""}${s.key ? " · " + esc(s.key) : ""}</option>`;
  return `<select id="${id}" aria-label="${esc(opt.label || "Song")}">${opt.none ? `<option value="">${esc(opt.none)}</option>` : ""}${[...byProj.entries()].sort((a, b) => (a[0] === "") - (b[0] === "") || a[0].localeCompare(b[0])).map(([k, arr]) => `<optgroup label="${esc(k || "No project")}">${arr.map(o).join("")}</optgroup>`).join("")}</select>`;
}
const card2 = (title, hint, icon) => `<div class="label-row"><b>${icon ? `<span class="ms ic">${icon}</span>` : ""}${esc(title)}</b>${hint ? `<span class="hint">${esc(hint)}</span>` : ""}</div>`;
// a disabled-state card body: one line of what it does, then why not
const offBody = (what, why, mods) => `<p class="muted small">${what}</p>${labOff(why)}${mods ? labAbout(...mods) : ""}`;
// one SVG polyline from [x, y] pairs
const poly = pts => pts.filter(p => isNum(p[0]) && isNum(p[1])).map(p => p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" ");
// seconds → x on a lane of width w
const tX = (t, dur, w, l = 0) => l + clamp(t / Math.max(0.001, dur), 0, 1) * (w - l);
// a coral ramp for heat maps (graphite → accent → cream): reuses the emotion ramp
const heat = f => rgb(emoRamp(clamp(f, 0, 1)));
// keys and notes
const PC = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
function keyParse(k) {
  const m = String(k || "").trim().match(/^([A-Ga-g])\s*([#b♯♭]?)\s*(m(?:in(?:or)?)?|maj(?:or)?|major|minor)?/);
  if (!m) return null;
  const pc = (PC[m[1].toUpperCase()] + (/[#♯]/.test(m[2]) ? 1 : /[b♭]/.test(m[2]) ? -1 : 0) + 12) % 12;
  return { pc, minor: /^m(?!aj)/i.test(m[3] || "") || /minor/i.test(k) };
}
const keyName = (pc, minor) => NOTE_NAMES[((pc % 12) + 12) % 12] + (minor ? " minor" : " major");
function keyShift(k, n) { const p = keyParse(k); return p ? keyName(p.pc + n, p.minor) : ""; }
const semis = n => (n === 0 ? "no change" : (n > 0 ? "+" : "−") + Math.abs(n) + " semitone" + (Math.abs(n) === 1 ? "" : "s"));
// a waveform strip drawn from the song's peaks into a canvas (shared by Radio edit, chords, structure)
function drawPeaks(c, id, dur, opt = {}) {
  const p = prepCanvas(c); if (!p) return null;
  const { g, w, h } = p, peaks = S.peaks.get(id) || [];
  g.fillStyle = opt.color || cssv("--wave");
  for (let x = 0; x < w; x += 2) { const v = peaks.length ? peakAt(peaks, dur, x / w * dur, (x + 2) / w * dur) : 0.04; const bh = Math.max(1, Math.pow(Math.min(1, v), 0.85) * (h - 4)); g.fillRect(x, (h - bh) / 2, 1.4, bh); }
  return p;
}
async function ensurePeaks(id) { if (!S.peaks.has(id)) try { S.peaks.set(id, (await api(`/api/songs/${id}/peaks`)).peaks || []); } catch { S.peaks.set(id, []); } return S.peaks.get(id); }
// a song's sections as [{name, t0, t1}] (from meta.sections, or an explicit list)
function secSpans(m, dur) {
  const secs = ((m && m.sections) || []).filter(s => isNum(s.t)).slice().sort((a, b) => a.t - b.t);
  return secs.map((s, i) => ({ name: s.name, t0: s.t, t1: i + 1 < secs.length ? secs[i + 1].t : dur }));
}
// download a URL (server file) without leaving the page
const dl = url => { const a = document.createElement("a"); a.href = withQ(url, "download=1"); a.download = ""; document.body.appendChild(a); a.click(); a.remove(); };

// ------------------------------------------------------------------ hooks (called from lab.js)
function lab2SongChanged(same) {
  if (EMO.view === "edit") editShow();
  if (EMO.view === "vocal") harmRender();
  if (EMO.view === "groove" && typeof taalShow === "function") taalShow();
  if (typeof simHead === "function") simHead(same);
  const tb = activeTab();
  if (tb === "mix" && typeof mix2Render === "function") { refRender(); stereoRender(); restoreRender(); }
  if (tb === "score" && typeof chordShow === "function") chordShow();
  if (tb === "release" && typeof videoShow === "function") videoShow();
  if (tb === "create" && typeof humRender === "function") humRender();
}
function lab2SongsChanged() { if (typeof libMapSongs === "function") libMapSongs(); }
function lab2ViewChanged(view) {
  if (view === "edit") editShow();
  else { radioPreviewStop(); tempoPreview(false); }
  if (view === "vocal") harmRender();
  if (view === "groove" && typeof taalShow === "function") taalShow();
}
function lab2EmoSub(sub, force) { if (sub === "understand" && typeof und2Show === "function") und2Show(force); }
function lab2Tab(name) {
  if (name === "mix" && typeof mix2Render === "function") mix2Render();
  if (name === "score" && typeof chordShow === "function") chordShow();
  if (name === "release" && typeof videoShow === "function") videoShow();
  if (name === "create" && typeof create2Render === "function") create2Render();
}
function lab2CapsChanged() {
  LAB2_PENDING.forEach(m => { if (labMod(m)) LAB2_PENDING.delete(m); });
  if (S.cur) { if (EMO.view === "edit") editShow(true); if (EMO.view === "vocal") harmRender(); if (EMO.view === "groove" && typeof taalShow === "function") taalShow(true); }
  if (typeof simHead === "function") simHead();
  if (typeof create2Render === "function") create2Render();
}
function lab2OnTick() {
  if (EMO.view === "edit") editTick();
  if (typeof und2Tick === "function" && EMO.view === "emotion" && EMO.sub === "understand") und2Tick();
  if (typeof taalTick === "function" && EMO.view === "groove") taalTick();
  if (typeof chordTick === "function" && activeTab() === "score") chordTick();
  if (typeof mixerTick === "function") mixerTick();
}

// ================================================================== EDIT VIEW: key & tempo · radio edit · mashup
const ED = Object.assign({ id: null, semi: 0, bpm: null, plan: null, pErr: null, pLoading: false, target: 180, fade: 1.5, partnerA: "", partnerB: "", mash: null, mErr: null, preview: false, cutPlay: false, keepFormants: true },
  store.edit2 ? { target: store.edit2.target || 180, fade: store.edit2.fade || 1.5, keepFormants: store.edit2.keepFormants !== false } : {});
const edSave = () => { store.edit2 = { target: ED.target, fade: ED.fade, keepFormants: ED.keepFormants }; save(); };
async function editShow(force) {
  const box = $("#editView"), m = S.cur; if (!m) return;
  if (!m.has_audio) { box._built = false; box.innerHTML = labEmpty("content_cut", "No audio yet", "Render this score first: key, tempo, cuts and mashups work on the recording."); return; }
  if (!box._built) {
    box._built = true;
    box.innerHTML = `<section class="lab-card" id="radioCard"></section><div class="lab-two"><section class="lab-card" id="ktCard"></section><section class="lab-card" id="mashCard"></section></div><div id="editAbout"></div>`;
  }
  $("#editAbout").innerHTML = labAbout("edit");
  if (ED.id !== m.id || force) {
    const id = m.id; let info = null;
    radioPreviewStop(); tempoPreview(false);
    Object.assign(ED, { id, semi: 0, bpm: null, bpm0: null, info, plan: null, pErr: null, pLoading: false, mash: null, mErr: null, mLoading: false });
    if (x2Has("songInfo")) { box.classList.add("loading"); try { info = await x2Get("songInfo", { song: id }); } catch { } box.classList.remove("loading"); }
    const bpm = info && isNum(info.bpm) ? info.bpm : await songBpm(m);
    if (S.cur && S.cur.id === id) await ensurePeaks(id);
    if (!S.cur || S.cur.id !== id) { if (ED.id === id) ED.id = null; return; }
    Object.assign(ED, { info, bpm0: bpm, bpm, partnerA: id }); if (ED.partnerB === id) ED.partnerB = "";
    if (ED.partnerB) mashPlanLoad();
  }
  renderKT(); renderRadio(); renderMash();
  { const dur = m.duration || curDur(); if (dur && ED.target > dur - 10) { ED.target = dur > 200 ? 180 : dur > 100 ? 60 : Math.max(15, Math.round(dur * 0.6 / 5) * 5); } }
  if (!ED.plan && !ED.pLoading && x2Has("radioPlan")) radioPlanLoad();
  labTick();
}
// ---- key & tempo
const ktRatio = () => (ED.bpm0 && ED.bpm ? ED.bpm / ED.bpm0 : 1);
const ktBpmText = () => { const r = ktRatio(); return ED.bpm0 ? `${Math.round(ED.bpm0)} → ${Math.round(ED.bpm)} BPM · ${r >= 1 ? "+" : "−"}${Math.abs((r - 1) * 100).toFixed(0)}%` : "tempo unknown: only the key can change"; };
const ktGoHTML = () => `<button class="btn filled small" id="ktGo" ${labAct(ED.semi || Math.abs(ktRatio() - 1) > 0.004 ? null : "Move the key or the tempo first.", x2Kind("keyTempo"))}><span class="ms">tune</span>Make this version</button>`;
function ktKeyHTML() {
  const m = S.cur, key = (ED.info && ED.info.key) || m.key || m.keyscale || "", kb = keyParse(key), toK = kb ? keyShift(key, ED.semi) : "";
  const piano = () => { const lit = kb ? new Set((kb.minor ? [0, 2, 3, 5, 7, 8, 10] : [0, 2, 4, 5, 7, 9, 11]).map(i => (i + kb.pc + ED.semi + 120) % 12)) : new Set(), root = kb ? (kb.pc + ED.semi + 120) % 12 : -1;
    return `<div class="mini-keys" aria-hidden="true">${Array.from({ length: 12 }, (_, i) => `<i class="${[1, 3, 6, 8, 10].includes(i) ? "blk" : "wht"}${lit.has(i) ? " lit" : ""}${i === root ? " root" : ""}" style="--i:${i}"></i>`).join("")}</div>`; };
  return `<div class="kt-key"><div class="kt-from"><small>Now${ED.info && ED.info.key_source ? " · from the " + esc(ED.info.key_source === "measured" ? "audio" : ED.info.key_source) : ""}</small><b>${esc(key || "key unknown")}</b></div><span class="ms">arrow_forward</span><div class="kt-to"><small>After</small><b>${esc(ED.semi ? toK || semis(ED.semi) : key || "same key")}</b></div>${piano()}</div>`;
}
// after a slider moves: everything but the sliders, so a drag is not cut off
function ktSync() {
  $("#ktCard .kt-key").outerHTML = ktKeyHTML(); $("#ktGo").outerHTML = ktGoHTML();
  $("#ktSemiVal").textContent = semis(ED.semi); $("#ktBpmVal").textContent = ktBpmText(); labTick();
}
function renderKT() {
  const card = $("#ktCard"), m = S.cur; if (!card || !m) return;
  const why = x2Why("keyTempo"), b0 = ED.bpm0;
  const lim = caps2("edit").limits || {}, maxS = Array.isArray(lim.semitones) ? lim.semitones[1] : 6, br = Array.isArray(lim.bpm_ratio) ? lim.bpm_ratio : [0.5, 1.6];
  card.innerHTML = `<div class="lab-h"><b>Key &amp; tempo</b><span class="muted">move the song to a new key or speed</span></div>
    ${why ? offBody("Shift the whole song up or down in semitones, or change its tempo, with stretching that keeps the voice sounding natural.", why) : `
    ${ktKeyHTML()}
    <label class="stack">Key <span class="mono" id="ktSemiVal">${semis(ED.semi)}</span><input type="range" id="ktSemi" min="${-maxS}" max="${maxS}" step="1" value="${ED.semi}"></label>
    <label class="stack">Tempo <span class="mono" id="ktBpmVal">${ktBpmText()}</span>
      <input type="range" id="ktBpm" min="${b0 ? Math.ceil(b0 * Math.max(br[0], 0.6)) : 60}" max="${b0 ? Math.floor(b0 * Math.min(br[1], 1.4)) : 140}" step="1" value="${b0 ? Math.round(ED.bpm) : 100}" ${b0 ? "" : "disabled"}></label>
    <div class="tool-row"><button class="tbtn" id="ktPrev" aria-pressed="${ED.preview}" title="Hear the new tempo now, in the browser (the key change is heard after rendering)"><span class="ms">speed</span>Preview tempo</button>
      <button class="text-btn" id="ktReset"><span class="ms">restart_alt</span>Reset</button>
      <label class="check" title="Keep the voice's character when shifting the key"><input type="checkbox" id="ktFormant" ${ED.keepFormants ? "checked" : ""}> keep the voice natural</label></div>
    <div class="lab-go">${ktGoHTML()}<span class="muted">New version.</span></div>`}
    ${labStrip(x2Kind("keyTempo"), m.id)}`;
}
function tempoPreview(on) {
  ED.preview = !!on;
  const r = on && ED.bpm0 && ED.bpm ? ED.bpm / ED.bpm0 : 1;
  audio.preservesPitch = true; audio.playbackRate = r;
  const b = $("#ktPrev"); if (b) b.setAttribute("aria-pressed", ED.preview);
}
// ---- radio edit
async function radioPlanLoad() {
  const m = S.cur; if (!m || !x2Has("radioPlan")) return;
  const id = m.id, target = ED.target; ED.pLoading = true; ED.pErr = null; renderRadio();
  let plan = null, pErr = null;
  try { plan = await x2Get("radioPlan", { song: id, target_seconds: target }); } catch (e) { pErr = e.message; }
  if (ED.id !== id || ED.target !== target) return;
  Object.assign(ED, { plan, pErr, pLoading: false }); if (S.cur && S.cur.id === id) renderRadio();
}
// normalise a cut plan: keep [{t0,t1}] and cut [{t0,t1}] spans, result length, notes
function radioNorm(p, dur) {
  if (!isObj(p)) return null;
  const span = x => (Array.isArray(x) ? { t0: x[0], t1: x[1] } : isObj(x) ? { t0: x.src_t0 ?? x.t0 ?? x.start ?? x.from, t1: x.src_t1 ?? x.t1 ?? x.end ?? x.to, name: x.name || x.section || "", why: x.why || x.reason || "" } : null);
  let keep = pickArr(p, "keep", "segments", "kept", "parts").map(span).filter(s => s && isNum(s.t0) && isNum(s.t1));
  let cut = pickArr(p, "cuts", "cut", "removed", "drop").map(span).filter(s => s && isNum(s.t0) && isNum(s.t1));
  if (!keep.length && cut.length) { let t = 0; cut.slice().sort((a, b) => a.t0 - b.t0).forEach(c => { if (c.t0 > t) keep.push({ t0: t, t1: c.t0 }); t = c.t1; }); if (t < dur) keep.push({ t0: t, t1: dur }); }
  if (keep.length && !cut.length) { let t = 0; keep.slice().sort((a, b) => a.t0 - b.t0).forEach(k => { if (k.t0 > t + 0.05) cut.push({ t0: t, t1: k.t0 }); t = k.t1; }); if (t < dur - 0.05) cut.push({ t0: t, t1: dur }); }
  const len = pickNum(p, "length", "duration", "new_length", "result_seconds") ?? keep.reduce((a, k) => a + (k.t1 - k.t0), 0);
  // name each cut after the sections it removes
  const secs = pickArr(p, "sections").filter(isObj);
  if (secs.length) cut.forEach(c => { if (!c.name) c.name = secs.filter(x => isNum(x.t0) && x.t0 < c.t1 - 0.5 && x.t1 > c.t0 + 0.5).map(x => x.name).join(" + "); });
  const notes = asList(p.notes || p.note || p.warnings);
  if (p.ending) notes.push(p.ending === "fade" ? `Ends with a ${isNum(p.fade_out) ? p.fade_out.toFixed(1) + " s " : ""}fade-out.` : "Ends on the song's own ending.");
  if (isNum(p.xfade)) notes.push(`${(p.xfade * 1000).toFixed(0)} ms crossfade at each join, on the beat.`);
  return { keep: keep.sort((a, b) => a.t0 - b.t0), cut: cut.sort((a, b) => a.t0 - b.t0), len, notes, fades: pickArr(p, "crossfades", "fades", "joins").map(f => (isNum(f) ? f : isObj(f) ? f.t ?? f.at : null)).filter(isNum) };
}
function renderRadio() {
  const card = $("#radioCard"), m = S.cur; if (!card || !m) return;
  const why = x2Why("radioPlan") || x2Why("radioJob"), dur = m.duration || curDur();
  const pl = radioNorm(ED.plan, dur), chips = [[60, "1:00"], [90, "1:30"], [150, "2:30"], [180, "3:00"], [210, "3:30"]].filter(([s]) => s < dur - 5);
  card.innerHTML = `<div class="lab-h"><b>Radio edit</b><span class="muted">cut to a target length on bar and section lines, with crossfades</span><span class="grow"></span>${pl ? `<span class="tagx">${fmt(dur)} → ${fmt(pl.len)}</span>` : ""}</div>
    ${why && !x2Has("radioPlan") ? offBody("Pick a length (a 3:00 radio edit, a 60 s cut) and see which sections go, drawn on the song, before anything is rendered.", why) : `
    <div class="re-tl" id="reTl"><canvas id="reWave"></canvas><div class="re-secs" id="reSecs"></div><div class="re-cuts" id="reCuts"></div><div class="re-head" id="reHead"></div></div>
    <div class="re-row"><div class="chips" id="reChips">${chips.map(([s, l]) => `<button class="chip${ED.target === s ? " on" : ""}" data-s="${s}" aria-pressed="${ED.target === s}">${l}</button>`).join("")}</div>
      <label class="re-len">Target <input type="number" id="reTarget" min="15" max="${Math.round(dur)}" step="5" value="${ED.target}"> s</label>
</div>
    ${ED.pErr ? labErr("Could not plan the cut: " + ED.pErr) : ED.pLoading ? `<div class="lab-loading"><span class="ms">progress_activity</span>Planning the cut…</div>` : pl ? `<div class="re-sum">${pl.cut.length ? `<b>${pl.cut.length} cut${pl.cut.length > 1 ? "s" : ""}</b> · removes ${fmt(dur - pl.len)} · ends at <b>${fmt(pl.len)}</b>` : "Nothing to cut: the song is already that short."}${pl.notes.length ? `<ul class="plan-notes">${pl.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}</div>` : ""}
    <div class="lab-go"><button class="tbtn" id="rePrev" aria-pressed="${ED.cutPlay}" ${pl && pl.cut.length ? "" : "disabled"} title="Play the song here, jumping over the cuts"><span class="ms">${ED.cutPlay ? "stop" : "play_arrow"}</span>Hear the cut</button>
      <button class="btn filled small" id="reGo" ${labAct(x2Why("radioJob") || (!pl ? "Plan the cut first." : !pl.cut.length ? "Nothing to cut at this length." : null), x2Kind("radioJob"))}><span class="ms">content_cut</span>Render the edit</button><span class="muted">New version.</span></div>`}
    ${labOff(x2Has("radioPlan") ? x2Why("radioJob") : "")}${labStrip(x2Kind("radioJob"), m.id)}`;
  radioDraw(pl, dur);
}
function radioDraw(pl, dur) {
  const c = $("#reWave"), m = S.cur; if (!c || !m) return;
  drawPeaks(c, m.id, dur);
  const is = (ED.plan && pickArr(ED.plan, "sections")) || (ED.info && ED.info.sections) || [];
  const secs = is.length && is.every(x => isNum(x.t0) && isNum(x.t1)) ? is.map(x => ({ name: x.name, t0: x.t0, t1: x.t1 })) : secSpans(m, dur), w = c.clientWidth || 1;
  $("#reSecs").innerHTML = secs.map(s => `<div class="re-sec ${isSung(s.name) ? "sung" : ""}" style="left:${(s.t0 / dur * 100).toFixed(2)}%;width:${((s.t1 - s.t0) / dur * 100).toFixed(2)}%" title="${esc(s.name)} · ${fmt(s.t0)}–${fmt(s.t1)}">${esc(s.name)}</div>`).join("");
  $("#reCuts").innerHTML = pl ? pl.cut.map(s => `<div class="re-cut" style="left:${(s.t0 / dur * 100).toFixed(2)}%;width:${((s.t1 - s.t0) / dur * 100).toFixed(2)}%" title="cut ${fmt(s.t0)}–${fmt(s.t1)}${s.name ? " · " + esc(s.name) : ""}${s.why ? " · " + esc(s.why) : ""}"><span class="ms">content_cut</span></div>`).join("")
    + pl.keep.slice(1).map(k => `<i class="re-x" style="left:${(k.t0 / dur * 100).toFixed(2)}%" title="crossfade"></i>`).join("") : "";
  void w; editTick();
}
// browser preview of the cut: skip over each cut while the song plays
function radioPreviewStop() { if (ED.cutPlay) { ED.cutPlay = false; const b = $("#rePrev"); if (b) { b.setAttribute("aria-pressed", "false"); b.querySelector(".ms").textContent = "play_arrow"; } } }
function editTick() {
  const m = S.cur; if (!m) return;
  const dur = m.duration || curDur(), t = audio.currentTime || 0, head = $("#reHead");
  if (head) head.style.left = (t / dur * 100).toFixed(2) + "%";
  if (ED.cutPlay && !audio.paused) { const pl = radioNorm(ED.plan, dur), c = pl && pl.cut.find(s => t >= s.t0 && t < s.t1 - 0.05); if (c) { if (c.t1 >= dur - 0.2) { audio.pause(); radioPreviewStop(); } else audio.currentTime = c.t1; } }
}
// ---- mashup
async function mashPlanLoad() {
  if (!x2Has("mashPlan") || !ED.partnerA || !ED.partnerB) { Object.assign(ED, { mash: null, mErr: null, mLoading: false }); return renderMash(); }
  const a = ED.partnerA, b = ED.partnerB, fit = ED.fit; Object.assign(ED, { mErr: null, mLoading: true }); renderMash();
  let mash = null, mErr = null;
  try { mash = await x2Get("mashPlan", { a, b, fit: fit || "extend" }); } catch (e) { mErr = e.message; }
  if (ED.partnerA !== a || ED.partnerB !== b || ED.fit !== fit) return;
  Object.assign(ED, { mash, mErr, mLoading: false }); renderMash();
}
function renderMash() {
  const card = $("#mashCard"), m = S.cur; if (!card || !m) return;
  const why = x2Why("mashJob");
  if (ED.partnerB && !songById(ED.partnerB)) Object.assign(ED, { partnerB: "", mash: null, mErr: null, mLoading: false });      // the partner was deleted
  if (ED.partnerA && !songById(ED.partnerA) && S.cur) ED.partnerA = S.cur.id;
  const A = songById(ED.partnerA), B = songById(ED.partnerB), p = ED.mash || {};
  const side = (s, role, icon) => `<div class="mash-side"><span class="ms">${icon}</span><div><small>${role}</small><b>${s ? esc(s.title) : "—"}</b><span class="mono muted">${s ? esc([s.bpm ? s.bpm + " BPM" : "", s.key || ""].filter(Boolean).join(" · ")) : ""}</span></div></div>`;
  const shift = pickNum(p, "shift", "semitones"), tr = pickNum(p, "time_ratio", "tempo_ratio"), sp = pickNum(p, "stretch_pct");
  const fitNotes = [];
  if (p.a_key && p.b_key) fitNotes.push(`Vocal ${esc(p.a_key)} → ${esc(p.vocal_key_after || p.b_key)}, over music in ${esc(p.b_key)}.`);
  if (isNum(p.a_bpm) && isNum(p.b_bpm)) fitNotes.push(`Tempo ${Math.round(p.a_bpm)} → ${Math.round(p.b_bpm)} BPM${isNum(sp) ? ` (${sp > 0 ? "+" : ""}${sp.toFixed(1)}% stretch)` : ""}.`);
  if (isObj(p.b_extend) && p.b_extend.bars) fitNotes.push(`The music is lengthened by ${p.b_extend.bars} bars so the whole vocal fits.`);
  if (isNum(p.length)) fitNotes.push(`About ${fmt(p.length)} long.`);
  card.innerHTML = `<div class="lab-h"><b>Mashup</b><span class="muted">vocals of one song over the music of another</span></div>
    ${why ? offBody("The vocal of song A is matched to the key and tempo of song B's instrumental, then the two are mixed.", why) : `
    <label class="stack">Vocals from (A)${songPicker("mashA", ED.partnerA, { label: "Vocals from" })}</label>
    <label class="stack">Music from (B)${songPicker("mashB", ED.partnerB, { none: "Pick the instrumental…", exclude: ED.partnerA, label: "Music from" })}</label>
    <div class="mash-pair">${side(A, "A · vocals", "mic")}<span class="ms mash-plus">add</span>${side(B, "B · music", "piano")}</div>
    ${ED.mErr ? labErr(ED.mErr) : ED.mLoading ? `<div class="lab-loading"><span class="ms">progress_activity</span>Matching key and tempo…</div>` : ED.mash ? `<div class="mash-fit">${isNum(shift) ? `<span class="tagx">vocal ${semis(shift)}</span>` : ""}${isNum(tr) ? `<span class="tagx">tempo ×${tr.toFixed(3)}</span>` : ""}${fitNotes.map(n => `<div class="muted small">${n}</div>`).join("")}${asList(p.notes || p.warnings).map(n => `<div class="muted small">${esc(n)}</div>`).join("")}</div>` : ""}
    <div class="stack">When the vocal is longer<div class="seg small" id="mashFit" role="radiogroup" aria-label="When the vocal is longer">${[["extend", "Lengthen the music"], ["trim", "Fade the vocal"]].map(([v, l]) => `<button data-v="${v}" class="${(ED.fit || "extend") === v ? "on" : ""}" role="radio" aria-checked="${(ED.fit || "extend") === v}">${l}</button>`).join("")}</div></div>
    <div class="lab-go"><button class="btn filled small" id="mashGo" ${labAct(!ED.partnerB ? "Pick the song whose music to use." : ED.partnerA === ED.partnerB ? "Pick two different songs." : ED.mErr ? "These two songs cannot be matched." : null, x2Kind("mashJob"))}><span class="ms">join</span>Make the mashup</button><span class="muted">New version of B.</span></div>`}
    ${labStrip(x2Kind("mashJob"), "")}`;
}
$("#editView").addEventListener("click", e => {
  const t = e.target, m = S.cur; if (!m) return;
  if (t.closest("#ktPrev")) { tempoPreview(!ED.preview); if (ED.preview && audio.paused) togglePlay(); return; }
  if (t.closest("#ktReset")) { ED.semi = 0; ED.bpm = ED.bpm0; tempoPreview(false); return renderKT(); }
  if (t.closest("#ktGo")) {
    const p = { song: m.id, semitones: ED.semi, formant: ED.keepFormants };
    if (ED.bpm0 && ED.bpm && Math.round(ED.bpm) !== Math.round(ED.bpm0)) p.bpm = Math.round(ED.bpm);
    tempoPreview(false);
    return x2Run("keyTempo", p, `Key ${semis(ED.semi)}${p.bpm ? " · " + p.bpm + " BPM" : ""} · ${m.title}`);
  }
  const ch = t.closest("#reChips .chip"); if (ch) { ED.target = Number(ch.dataset.s); edSave(); ED.plan = null; radioPreviewStop(); return radioPlanLoad(); }
  if (t.closest("#rePrev")) { if (ED.cutPlay) return radioPreviewStop(); ED.cutPlay = true; const pl = radioNorm(ED.plan, m.duration); const c = pl && pl.cut[0]; seek(Math.max(0, (c ? c.t0 : 0) - 6)); if (audio.paused) togglePlay(); return renderRadio(); }
  if (t.closest("#reGo")) { radioPreviewStop(); return x2Run("radioJob", { song: m.id, target_seconds: ED.target }, `Radio edit ${fmt(ED.target)} · ${m.title}`); }
  if (t.closest("#reTl") && !t.closest("button")) { const r = $("#reTl").getBoundingClientRect(); return seek((e.clientX - r.left) / r.width * (m.duration || curDur())); }
  const mf = t.closest("#mashFit button"); if (mf) { ED.fit = mf.dataset.v; return mashPlanLoad(); }
  if (t.closest("#mashGo")) { const A = songById(ED.partnerA), B = songById(ED.partnerB); return x2Run("mashJob", { a: ED.partnerA, b: ED.partnerB, fit: ED.fit || "extend" }, `Mashup · ${A ? A.title : ""} × ${B ? B.title : ""}`); }
});
$("#editView").addEventListener("input", e => {
  const t = e.target;
  if (t.id === "ktSemi") { ED.semi = Number(t.value); ktSync(); }
  if (t.id === "ktBpm") { ED.bpm = Number(t.value); if (ED.preview) tempoPreview(true); ktSync(); }
});
$("#editView").addEventListener("change", e => {
  const t = e.target;
  if (t.id === "ktFormant") { ED.keepFormants = t.checked; edSave(); }
  if (t.id === "reTarget") { ED.target = clamp(Number($("#reTarget").value) || 180, 15, 3600); edSave(); ED.plan = null; radioPreviewStop(); radioPlanLoad(); }
  if (t.id === "mashA") { ED.partnerA = t.value; if (ED.partnerB === ED.partnerA) ED.partnerB = ""; renderMash(); mashPlanLoad(); }
  if (t.id === "mashB") { ED.partnerB = t.value; renderMash(); mashPlanLoad(); }
});
new ResizeObserver(() => { if (EMO.view === "edit" && $("#reWave")) radioDraw(radioNorm(ED.plan, (S.cur || {}).duration || 1), (S.cur || {}).duration || 1); }).observe($("#editView"));
audio.addEventListener("pause", () => { if (ED.preview) { /* keep the preview rate for the next play */ } });

// ================================================================== VOCAL VIEW · Harmonies
const HARM = Object.assign({ voices: ["third_up", "fifth_up"], level: -8, where: "chorus", pan: 60 }, store.harm || {});
const HARM_VOICES = [["third_up", "3rd above", "+3", "3rd up"], ["fifth_up", "5th above", "+5", "5th up"], ["octave_up", "octave above", "+8", "octave up"], ["third_down", "3rd below", "−3", "3rd down"], ["sixth_down", "6th below", "−6", "6th down"], ["octave_down", "octave below", "−8", "octave down"]];
function harmRender() {
  const box = $("#vocalView"), m = S.cur; if (!box || !m || !$("#voicesCard")) return;
  let card = $("#harmCard");
  if (!card) { card = document.createElement("section"); card.className = "lab-card harm-card"; card.id = "harmCard"; $("#voicesCard").before(card); }
  const why = x2Why("harmonies"), d = (typeof VOC !== "undefined" && VOC.data) || {}, key = d.key || m.key || "";
  const stack = HARM.voices.map(v => HARM_VOICES.find(x => x[0] === v)).filter(Boolean);
  card.innerHTML = `<div class="lab-h"><b>Harmonies</b><span class="muted">backing voices that follow the lead, in the song's scale</span><span class="grow"></span>${key ? `<span class="tagx">in ${esc(key)}</span>` : ""}</div>
    ${why ? offBody("Adds a third, a fifth or an octave above or below the lead vocal, moving with the scale of the song (not a fixed interval), and mixes them in under the lead.", why) : `
    <div class="harm-grid"><div class="harm-stack" aria-hidden="true">${["octave_up", "fifth_up", "third_up", "lead", "third_down", "sixth_down", "octave_down"].map(v => v === "lead" ? `<div class="hs lead"><span>lead</span></div>` : `<div class="hs${HARM.voices.includes(v) ? " on" : ""}"><span>${esc((HARM_VOICES.find(x => x[0] === v) || [])[1] || "")}</span></div>`).join("")}</div>
      <div class="harm-opts"><div class="stack">Voices<div class="chips" id="harmVoices">${HARM_VOICES.map(([k, l]) => `<button type="button" class="chip${HARM.voices.includes(k) ? " on" : ""}" data-v="${k}" aria-pressed="${HARM.voices.includes(k)}">${esc(l)}</button>`).join("")}</div></div>
        <div class="stack">Where<div class="seg small" id="harmWhere" role="radiogroup" aria-label="Where to add harmonies">${[["chorus", "Choruses"], ["sung", "All sung parts"], ["all", "Everywhere"]].map(([v, l]) => `<button data-v="${v}" class="${HARM.where === v ? "on" : ""}" role="radio" aria-checked="${HARM.where === v}">${l}</button>`).join("")}</div></div>
        <div class="row2"><label class="stack">Level <span class="mono" id="harmLvl">${HARM.level} dB</span><input type="range" id="harmLevel" min="-24" max="0" step="1" value="${HARM.level}"></label>
          <label class="stack">Spread <span class="mono" id="harmPanV">${HARM.pan}%</span><input type="range" id="harmPan" min="0" max="100" step="5" value="${HARM.pan}"></label></div></div></div>
    <div class="lab-go"><button class="btn filled small" id="harmGo" ${labAct(!stack.length ? "Pick at least one voice." : null, x2Kind("harmonies"))}><span class="ms">queue_music</span>Add harmonies</button><span class="muted">New version. ${stack.map(s => s[2]).join(" ")}</span></div>`}
    ${labStrip(x2Kind("harmonies"), m.id)}`;
  labTick();
}
$("#vocalView").addEventListener("click", e => {
  const t = e.target, m = S.cur; if (!m || !t.closest("#harmCard")) return;
  const v = t.closest("#harmVoices .chip"); if (v) { const k = v.dataset.v; if (!HARM.voices.includes(k) && HARM.voices.length >= 4) return toast("Up to four voices"); HARM.voices = HARM.voices.includes(k) ? HARM.voices.filter(x => x !== k) : HARM.voices.concat(k); store.harm = HARM; save(); return harmRender(); }
  const w = t.closest("#harmWhere button"); if (w) { HARM.where = w.dataset.v; store.harm = HARM; save(); return harmRender(); }
  if (t.closest("#harmGo")) return x2Run("harmonies", { song: m.id, intervals: HARM.voices.map(k => (HARM_VOICES.find(x => x[0] === k) || [])[3]).filter(Boolean), level_db: HARM.level, sections: { chorus: "chorus", sung: "verse,pre-chorus,chorus,bridge,hook" }[HARM.where] || undefined, width: HARM.pan / 100 }, "Harmonies · " + m.title);
});
$("#vocalView").addEventListener("input", e => {
  if (e.target.id === "harmLevel") { HARM.level = Number(e.target.value); $("#harmLvl").textContent = HARM.level + " dB"; store.harm = HARM; save(); }
  if (e.target.id === "harmPan") { HARM.pan = Number(e.target.value); $("#harmPanV").textContent = HARM.pan + "%"; store.harm = HARM; save(); }
});
