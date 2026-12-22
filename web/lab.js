/* OffBeat — Lab core. The Lab tools are plug-in modules on the server (docs/LAB.md); this file holds what every
   Lab panel shares: feature detection (is the module loaded, is its model installed), the inline job strip, the
   browser drum sampler + 16-step sequencer, the Vocal/Groove view plumbing, versions A/B and keyboard shortcuts.
   Panels live in lab-groove.js, lab-vocal.js, lab-understand.js, lab-atlas.js and lab-panels.js. */
"use strict";
const LAB = { mock: null, atlasOpen: false, done: {}, kits: null, kitsP: null, results: store.labResults || {},
  ab: { a: null, b: null, fam: [], match: store.abMatch !== false, lufs: new Map(), trim: 0 } };

// plain words per plug-in (model names never appear in labels; they are listed once under "About this tool")
const LAB_WORDS = {
  kits: { tool: "Groove tools", model: "drum-sound model" }, vocal: { tool: "Vocal tools", model: "voice model" },
  listen: { tool: "Listening notes", model: "listening model" }, genre: { tool: "Genre atlas", model: "" },
  arc: { tool: "Emotion arc", model: "" }, finish: { tool: "Finishing tools", model: "finishing model" },
  release: { tool: "Release pack", model: "" }, cover2: { tool: "Second cover engine", model: "second cover engine" },
};
const isNum = v => typeof v === "number" && isFinite(v);
const isObj = v => !!v && typeof v === "object" && !Array.isArray(v);
const NOTE_NAMES = ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"];
const noteName = m => (isNum(m) ? NOTE_NAMES[((Math.round(m) % 12) + 12) % 12] + (Math.floor(Math.round(m) / 12) - 1) : "—");
const to100 = v => (isNum(v) ? (Math.abs(v) <= 1.0001 ? v * 100 : v) : null);       // scores arrive as 0–1 or 0–100
const num = (v, d = 1) => (isNum(v) ? Number(v).toFixed(d) : "—");
const cap1 = s => String(s || "").replace(/^./, c => c.toUpperCase());
const words = s => cap1(String(s || "").replace(/[_-]+/g, " "));

// ------------------------------------------------------------------ feature detection
const labInfo = () => {
  const real = (S.caps && S.caps.lab) || { modules: {}, errors: {} };
  return LAB.mock && LAB.mock.modules ? { modules: Object.assign({}, real.modules, LAB.mock.modules), errors: real.errors || {} } : real;
};
const labMod = n => labInfo().modules[n] || null;
const labHas = (mod, type, name) => { const m = labMod(mod); return !!(m && (m[type] || []).includes(name)); };
// every model a module declares: any object in its caps that carries `installed`
function labModels(mod) {
  const caps = (labMod(mod) || {}).caps || {}, out = [];
  const walk = (o, key, depth) => {
    if (!isObj(o) || depth > 3) return;
    if (typeof o.installed === "boolean") out.push({ key, installed: o.installed, license: o.license || "", label: o.model || o.name || o.label || (o.file ? String(o.file).split("/").pop() : key), install: o.install || "", note: o.note || o.limits || o.used_for || "",
      real: !!(o.model || o.name || o.file || o.package) });
    for (const k in o) if (isObj(o[k])) walk(o[k], k, depth + 1);
  };
  walk(caps, mod, 0);
  return out;
}
// null when the feature can run; otherwise one plain sentence saying why not. need: {job|get|post: name, model: /key/}
function labWhy(mod, need = {}) {
  const w = LAB_WORDS[mod] || { tool: mod, model: "model" };
  if (!S.caps) return "The studio is offline.";
  const m = labMod(mod);
  if (!m) return labInfo().errors[mod] ? `${w.tool} did not load when the studio started. Restart the studio; details are under “About this tool”.` : `${w.tool} is not installed in this studio yet.`;
  for (const t of ["job", "get", "post"]) if (need[t] && !(m[t === "job" ? "jobs" : t] || []).includes(need[t])) return "This action is not available in this version of the tool yet.";
  if (need.model === false) return null;
  let models = labModels(mod);
  if (need.model) { const hit = models.filter(x => need.model.test(x.key) || need.model.test(x.label)); if (hit.length) models = hit; else models = models.filter(x => x.key === mod); }
  const missing = models.find(x => !x.installed);
  if (missing) return `The ${need.what || w.model || "model"} is not downloaded yet${missing.install ? " — see “About this tool”" : ""}.`;
  return null;
}
function labAbout(...mods) {
  const rows = [];
  mods.forEach(mod => {
    const m = labMod(mod), err = labInfo().errors[mod], w = LAB_WORDS[mod] || { tool: mod };
    if (!m) { rows.push(`<li><b>${esc(w.tool)}</b> — ${err ? "did not load" : "not installed"}${err ? `<code class="err">${esc(err.trim().split("\n").slice(-1)[0].slice(0, 200))}</code>` : ""}</li>`); return; }
    const all = labModels(mod), lic = (m.caps || {}).license, models = all.some(x => x.real) ? all.filter(x => x.real) : all.slice(0, 1).filter(x => !x.installed);
    if (!models.length) rows.push(`<li><b>${esc(w.tool)}</b> — runs on this Mac without an AI model${lic ? " · " + esc(typeof lic === "string" ? lic : JSON.stringify(lic)) : ""}</li>`);
    models.forEach(x => rows.push(`<li><b>${esc(x.label)}</b> — ${x.installed ? "installed" : "not downloaded"}${x.license ? " · licence: " + esc(x.license) : ""}${x.note ? `<br><span class="muted">${esc(x.note)}</span>` : ""}${!x.installed && x.install ? `<br>To install, run in Terminal from the studio folder: <code>${esc(x.install)}</code>` : ""}</li>`));
  });
  return `<details class="about-tool"><summary><span class="ms">info</span>About ${mods.length > 1 ? "these tools" : "this tool"}</summary><ul>${rows.join("")}</ul></details>`;
}
const labEmpty = (icon, title, text, extra = "") => `<div class="lab-empty"><span class="ms big">${icon}</span><b>${esc(title)}</b><p>${text}</p>${extra}</div>`;
const labOff = why => (why ? `<div class="why" role="note"><span class="ms">block</span><span>${esc(why)}</span></div>` : "");
const labErr = msg => `<div class="why err" role="alert"><span class="ms">error</span><span>${esc(msg)}</span></div>`;
// attributes for an action button: disabled-with-reason + locked while a job of these kinds runs for this song
const labAct = (why, lock) => `${why ? `disabled data-off="1" title="${esc(why)}"` : ""}${lock ? ` data-lock="${lock}"` : ""}`;

// ------------------------------------------------------------------ module endpoints
async function labGet(mod, name, q) {
  if (LAB.mock) { const k = `GET ${mod}/${name}`; if (k in LAB.mock) { const v = LAB.mock[k]; return typeof v === "function" ? v(q || {}) : v; } }
  const qs = q ? "?" + new URLSearchParams(Object.entries(q).filter(([, v]) => v != null && v !== "")) : "";
  return api(`/api/x/${mod}/${name}${qs}`);
}
async function labPost(mod, name, body) {
  if (LAB.mock) { const k = `POST ${mod}/${name}`; if (k in LAB.mock) { const v = LAB.mock[k]; return typeof v === "function" ? v(body || {}) : v; } }
  return post(`/api/x/${mod}/${name}`, body || {});
}

// ------------------------------------------------------------------ jobs inside panels
const labActive = j => j.status === "running" || j.status === "queued";
const labJobsOf = (kinds, sid) => S.jobs.filter(j => kinds.includes(j.kind) && (sid == null || j.song === sid));
const labBusy = (kinds, sid) => labJobsOf(kinds, sid).find(labActive);
function labJobText(j) {
  const n = (j.stages || []).length;
  if (j.status === "queued") return "In the queue — starts when the job ahead finishes";
  if (j.status === "failed") return (j.error || "failed").split("\n")[0];
  if (jobWaiting(j)) return "Waiting for the engine — another model is running. This job keeps its place.";
  return `${j.stage || "Starting"}${n > 1 ? ` · step ${j.stage_index + 1} of ${n}` : ""}${j.detail ? " — " + j.detail : ""}`;
}
function labJobFill(el, j) {
  const wait = jobWaiting(j);
  el.className = `job lab-job ${j.status}${wait ? " waiting" : ""}`;
  const set = (sel, v) => { const x = el.querySelector(sel); if (x.textContent !== v) x.textContent = v; };
  set(".jt", j.title || jobWord(j)); set(".st-name", labJobText(j));
  el.querySelector(".st-name").title = j.status === "failed" ? j.error : "";
  set(".eta", j.status === "running" ? `${j.eta != null && !wait ? "about " + fmt(j.eta) + " left · " : ""}${fmt(j.elapsed)} so far` : "");
  const pc = Math.round((j.progress || 0) * 100), bar = el.querySelector(".bar"); bar.firstChild.style.width = pc + "%"; bar.setAttribute("aria-valuenow", pc);
}
function labJobEl(j) {
  const el = document.createElement("div"), failed = j.status === "failed";
  el.innerHTML = `<span class="jt"></span><button class="icon-btn small" ${failed ? `data-dismiss="${j.id}" aria-label="Dismiss" title="Dismiss"` : `data-cancel="${j.id}" aria-label="Stop this job" title="${j.status === "running" ? "Stop" : "Remove from the queue"}"`}><span class="ms">close</span></button>
    <div class="js"><span class="st-name"></span><span class="eta" aria-live="off"></span></div><div class="bar" role="progressbar" aria-label="Progress" aria-valuemin="0" aria-valuemax="100"><i></i></div>`;
  labJobFill(el, j);
  return el;
}
// <div class="lab-jobs" data-kinds="a,b" data-song="<id>|"> fills itself from the queue; [data-lock] buttons wait for it
function labTick() {
  const active = S.jobs.filter(labActive).map(j => j.id).join();
  if (S.cur && LAB.jobKey !== active) { LAB.jobKey = active; labJobsMoved(S.cur); }
  $$(".lab-jobs").forEach(box => {
    const sid = box.dataset.song || null, all = labJobsOf(box.dataset.kinds.split(","), sid);
    const list = all.filter(labActive).concat(all.filter(j => j.status === "failed" && !S.dismissed.has(j.id)).slice(-1));
    const key = list.map(j => j.id + j.status).join();
    if (box._key !== key) { box._key = key; box.replaceChildren(...list.map(labJobEl)); }
    else list.forEach((j, i) => labJobFill(box.children[i], j));
  });
  $$("[data-lock]").forEach(b => {
    const busy = !!labBusy(b.dataset.lock.split(","), b.dataset.lockAny ? null : (S.cur && S.cur.id));
    b.disabled = busy || b.dataset.off === "1"; b.classList.toggle("busy", busy);
    const BUSY = "Already in the queue for this song: its progress is shown here. Stop it there to start again.";
    if (b.dataset.off === "1") { /* keep the not-available reason */ }
    else if (busy && b.title !== BUSY) { b.dataset.title0 = b.title; b.title = BUSY; }
    else if (!busy && b.title === BUSY) { b.title = b.dataset.title0 || ""; }
  });
  if (EMO.view === "emotion") emoProgress();
}
// "Splitting…", "Checking…" and "Analyzing…" follow the queue: redraw what says so when a job starts or ends
function labJobsMoved(m) {
  if (EMO.view === "arrange" && m.has_audio) { renderStemRows(); renderQC(); }
  if (EMO.view !== "emotion" || m.has_analysis || !m.has_audio) return;
  if (EMO.sub === "map") emoEmpty("none");
  if (EMO.sub === "understand") renderGenreMatch();
  if (EMO.sub === "arc") arcViewShow();
}
document.addEventListener("click", e => { if (e.target.closest(".lab-job")) jobClick(e); });
const labStrip = (kinds, sid) => `<div class="lab-jobs" data-kinds="${kinds}" data-song="${sid || ""}" aria-live="polite"></div>`;
function labRun(kind, params, label) { return submit(kind, params, label).then(j => { labTick(); return j; }); }

// a finished Lab job: new versions go to the library with their before/after numbers; notes refresh their panel
const LAB_NEW = new Set(["groove", "candy", "layer", "vocal-tune", "vocal-clarity", "voice-swap", "arc-shape", "air", "mulacover"]);
const LAB_NOTE = new Set(["kit", "vocal-notes", "listen", "ask", "extract", "release-pack"]);
const RESULT_WORDS = { pitch_score: "Pitch score", lyric_match: "Words understood (%)", vocal_db: "Vocal level (dB)", fit: "Arc fit", score: "Score",
  groove_score: "Groove match", bands: "Top end", in_key_pct: "Notes in key (%)", rmse_a: "Energy error", rmse_v: "Mood error", corr_a: "Energy shape match",
  mean_abs_cents: "Average pitch error (cents)", in_tune_pct: "Notes in tune (%)", off_notes: "Off-pitch notes", balance_db: "Voice against music (dB)",
  qc: "Take check", words: "Words heard", corr: "Mono compatibility" };
// what is kept of a job result (it goes to localStorage): numbers, short text and small lists, not whole curves
function slimResult(r, depth = 0) {
  if (!isObj(r)) return r;
  const out = {};
  for (const [k, v] of Object.entries(r)) {
    if (v == null || typeof v === "number" || typeof v === "boolean") out[k] = v;
    else if (typeof v === "string") { if (v.length <= 300) out[k] = v; }
    else if (Array.isArray(v)) { if (v.length <= 12 && v.every(x => x == null || typeof x !== "object")) out[k] = v; else if (k === "placed" && v.length <= 60) out[k] = v.map(x => ({ kind: x.kind, t: x.t, dur: x.dur })); }
    else if (depth < 2 && !["series", "sampler", "moves", "arc"].includes(k)) out[k] = slimResult(v, depth + 1);
  }
  return out;
}
async function labJobDone(j) {
  const r = j.result || {}, sid = r.song;
  const two = typeof lab2Kind === "function" && lab2Kind(j.kind), isNew = LAB_NEW.has(j.kind) || !!(two && sid && sid !== j.song && !(LAB.done[j.kind] && LAB.done[j.kind].own));
  if (!isNew && !LAB_NOTE.has(j.kind) && !two) return false;
  if (isNew) {
    if (sid) { LAB.results[sid] = { kind: j.kind, parent: j.song || null, result: slimResult(r), t: Date.now() }; labSaveResults(); }
    await refreshSongs();
    const pairs = resultPairs(r).slice(0, 2).map(([l, a, b]) => `${l} ${fmtVal(a)} → ${fmtVal(b)}`).join(" · ");
    const msg = `${cap1(jobWord(j))} version ready${pairs ? " · " + pairs : ""}${r.non_commercial ? " · non-commercial" : ""}`;
    if (sid) toast(msg, j.song ? "Compare" : "Open", () => (j.song ? abOpen(j.song, sid) : selectSong(sid)), { icon: "library_add_check", ms: 12000 });
  }
  if (LAB.done[j.kind]) try { await LAB.done[j.kind](j, r); } catch (e) { console.warn("lab done", j.kind, e); }
  labTick();
  return true;
}
function labSaveResults() {
  const keep = Object.entries(LAB.results).sort((a, b) => b[1].t - a[1].t).slice(0, 40);
  LAB.results = Object.fromEntries(keep); store.labResults = LAB.results; save();
}
// the before/after of the tool that made a version: what this browser saw when the job finished, or else what the
// module wrote into the song itself (so versions made in another session still show their numbers)
function labResult(s) {
  if (!s) return null;
  const seen = LAB.results[s.id]; if (seen) return seen;
  const r = isObj(s.arc_shape) ? ["arc-shape", { fit_before: s.arc_shape.fit_before, fit_after: s.arc_shape.fit_after }]
    : isObj(s.air) ? ["air", { lift_db: s.air.lift_db, amount: s.air.amount }]
    : isObj(s.groove) ? ["groove", { groove_score: isObj(s.groove.score) ? s.groove.score.score ?? s.groove.score.total : s.groove.score }]
    : isObj(s.candy) ? ["candy", { placed: s.candy.placed }] : null;
  return r && s.parent ? { kind: r[0], parent: s.parent, result: r[1], t: 0 } : null;
}
const fmtVal = v => (isNum(v) ? (Math.abs(v) >= 100 || Number.isInteger(v) ? String(Math.round(v)) : v.toFixed(1)) : v == null ? "—" : String(v));
// before/after rows from a job result: x_before/x_after, before{}/after{}, and lone scores
function resultPairs(r) {
  const out = [], lab = k => RESULT_WORDS[k] || words(k);
  if (!isObj(r)) return out;
  const pair = (label, a, b) => {
    if (isNum(a) || isNum(b)) out.push([label, a, b]);
    else if (isObj(a) && isObj(b)) Object.keys(b).forEach(k => { if ((k in RESULT_WORDS) && (isNum(a[k]) || isNum(b[k]))) out.push([k === "score" ? label : `${label} · ${lab(k).toLowerCase()}`, a[k], b[k]]); });
    else if (Array.isArray(a) && Array.isArray(b) && a.length === 7 && b.length === 7) [5, 6].forEach(i => out.push([["Brilliance (dB)", "Air (dB)"][i - 5], a[i], b[i]]));
  };
  Object.keys(r).forEach(k => { const m = k.match(/^(.*)_before$/); if (m && (m[1] + "_after") in r) pair(lab(m[1]), r[k], r[m[1] + "_after"]); });
  if (isObj(r.before) && isObj(r.after)) Object.keys(r.after).forEach(k => pair(lab(k), r.before[k], r.after[k]));
  if (isObj(r.mono) && isNum(r.mono.corr_before)) out.push([lab("corr"), r.mono.corr_before, r.mono.corr_after]);
  return out;
}

// ------------------------------------------------------------------ drum sampler + 16-step sequencer (Web Audio)
const SEQ = { bufs: new Map(), run: null, out: null, noise: null };
function seqOut() {
  const ctx = ensureCtx();
  if (!SEQ.out) {
    SEQ.out = ctx.createGain(); SEQ.out.gain.value = 0.9;
    const lim = ctx.createDynamicsCompressor(); lim.threshold.value = -8; lim.ratio.value = 6; lim.attack.value = 0.002; lim.release.value = 0.12;
    SEQ.out.connect(lim); lim.connect(ctx.destination);
  }
  return SEQ.out;
}
function seqLoad(url) {
  if (!SEQ.bufs.has(url)) {
    SEQ.bufs.set(url, fetch(url).then(r => { if (!r.ok) throw new Error(r.statusText); return r.arrayBuffer(); })
      .then(b => ensureCtx().decodeAudioData(b)).then(buf => { SEQ.bufs.set(url, buf); return buf; })
      .catch(() => { SEQ.bufs.set(url, null); return null; }));
  }
  return SEQ.bufs.get(url);
}
function seqNoise() {
  if (!SEQ.noise) { const ctx = ensureCtx(), b = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate), d = b.getChannelData(0); for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1; SEQ.noise = b; }
  return SEQ.noise;
}
// built-in voices: used for the bass row, and whenever a kit has no sample for a piece
function seqSynth(name, t, vel, hz) {
  const ctx = ensureCtx(), out = seqOut(), g = ctx.createGain(); g.connect(out);
  const env = (peak, dur) => { g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(Math.max(0.001, peak * vel), t + 0.003); g.gain.exponentialRampToValueAtTime(0.0001, t + dur); };
  const tone = (type, f0, f1, dur, peak) => { const o = ctx.createOscillator(); o.type = type; o.frequency.setValueAtTime(f0, t); if (f1) o.frequency.exponentialRampToValueAtTime(f1, t + dur * 0.6); env(peak, dur); o.connect(g); o.start(t); o.stop(t + dur + 0.02); };
  const hiss = (type, f, q, dur, peak, at = t) => { const s = ctx.createBufferSource(), fl = ctx.createBiquadFilter(), gg = ctx.createGain(); s.buffer = seqNoise(); fl.type = type; fl.frequency.value = f; fl.Q.value = q;
    gg.gain.setValueAtTime(Math.max(0.001, peak * vel), at); gg.gain.exponentialRampToValueAtTime(0.0001, at + dur); s.connect(fl); fl.connect(gg); gg.connect(out); s.start(at, Math.random() * 0.5, dur + 0.02); };
  const n = String(name || "").toLowerCase();
  if (/bass/.test(n)) tone("triangle", hz || 55, 0, 0.24, 0.8);
  else if (/kick|dagga|dhol/.test(n)) tone("sine", /dagga|dhol/.test(n) ? 120 : 150, 44, 0.3, 1);
  else if (/clap/.test(n)) [0, 0.011, 0.023].forEach((d, i) => hiss("bandpass", 1500, 1.2, i === 2 ? 0.16 : 0.03, 0.7, t + d));
  else if (/snare/.test(n)) { tone("triangle", 190, 140, 0.1, 0.45); hiss("highpass", 1800, 0.7, 0.16, 0.6); }
  else if (/rim|tilli/.test(n)) { tone("square", /tilli/.test(n) ? 1700 : 820, 0, 0.04, 0.3); hiss("bandpass", 3200, 3, 0.03, 0.4); }
  else if (/shak/.test(n)) hiss("highpass", 5200, 0.6, 0.09, 0.42);
  else if (/hat/.test(n)) hiss("highpass", 7600, 0.8, 0.05, 0.4);
  else if (/conga|perc|tom|tabla/.test(n)) tone("sine", /hi/.test(n) ? 310 : 205, /hi/.test(n) ? 250 : 170, 0.2, 0.75);
  else hiss("bandpass", 2400, 1.5, 0.08, 0.5);
}
function seqHit(piece, when, vel = 1) {
  const ctx = ensureCtx(), t = when || ctx.currentTime;
  const play = (buf, at) => { const s = ctx.createBufferSource(), g = ctx.createGain(); s.buffer = buf; g.gain.value = vel; s.connect(g); g.connect(seqOut()); s.start(at); };
  if (!piece.url) return seqSynth(piece.name, t, vel, piece.hz);
  const b = SEQ.bufs.get(piece.url);
  if (b instanceof AudioBuffer) return play(b, t);
  if (b === null) return seqSynth(piece.name, t, vel, piece.hz);
  Promise.resolve(seqLoad(piece.url)).then(buf => (buf ? play(buf, Math.max(t, ctx.currentTime)) : seqSynth(piece.name, ctx.currentTime, vel, piece.hz)));
}
// pat: { bpm, swing (0.5 straight … 0.75), rows: [{ steps[n], piece }], steps? (cycle length, default 16), spb? (steps per beat, default 4),
//        onStep(i), onStop() } — bpm/swing may change while playing. Swing applies only when a beat splits in 2 or 4.
function seqStart(pat) {
  seqStop();
  const ctx = ensureCtx(); if (!audio.paused) audio.pause();
  const st = SEQ.run = { pat, step: 0, next: ctx.currentTime + 0.08, vis: [], timer: 0, raf: 0 };
  pat.rows.forEach(r => r.piece && r.piece.url && seqLoad(r.piece.url));
  const tick = () => {
    if (SEQ.run !== st) return;
    const n = Math.max(1, pat.steps || (pat.rows[0] && pat.rows[0].steps.length) || 16), spb = Math.max(1, pat.spb || 4), even = spb % 2 === 0 && n % 2 === 0;
    const sd = 60 / Math.max(30, pat.bpm || 100) / spb, sw = even ? Math.max(0, Math.min(0.25, (pat.swing || 0.5) - 0.5)) * 2 * sd : 0;
    while (st.next < ctx.currentTime + 0.14) {
      const i = st.step % n, t = st.next + (i % 2 ? sw : 0);
      pat.rows.forEach(r => { const v = r.steps[i] || 0; if (!r.mute && r.piece && v >= 0.18) seqHit(r.piece, t, 0.3 + 0.7 * Math.min(1, v)); });
      st.vis.push({ i, t }); st.step++; st.next += sd;
    }
  };
  tick(); st.timer = setInterval(tick, 25);
  const draw = () => {
    if (SEQ.run !== st) return;
    let cur = -1; while (st.vis.length && st.vis[0].t <= ctx.currentTime) cur = st.vis.shift().i;
    if (cur >= 0) { st.cur = cur; pat.onStep && pat.onStep(cur); }
    st.raf = requestAnimationFrame(draw);
  };
  draw();
  return st;
}
function seqStop() {
  const st = SEQ.run; if (!st) return;
  clearInterval(st.timer); cancelAnimationFrame(st.raf); SEQ.run = null;
  st.pat.onStop && st.pat.onStop();
}
audio.addEventListener("play", seqStop);

// swing arrives as a ratio (0.5 straight … 0.67 triplet), a percentage, an amount 0…0.33, or a word
function swingRatio(sw) {
  if (isNum(sw)) return sw > 1 ? Math.min(0.8, Math.max(0.35, sw / 100)) : sw >= 0.3 ? Math.min(0.8, sw) : Math.min(0.75, 0.5 + Math.max(0, sw) / 2);
  const s = String(sw || "").toLowerCase(), m = s.match(/(\d+(?:\.\d+)?)/);
  if (m) return swingRatio(Number(m[1]));
  return /shuffle|triplet/.test(s) ? 0.66 : /heavy/.test(s) ? 0.64 : /swing|swung|light/.test(s) ? 0.58 : 0.5;
}
const swingWords = r => (r < 0.47 ? "pushed (off-beats early)" : r < 0.515 ? "straight" : r < 0.56 ? "a light swing" : r < 0.62 ? "swung" : r < 0.69 ? "triplet shuffle" : "hard shuffle");
// grids: {kick:[16], …} or {kick:{grid:[16]}, …}; variants: {name:{kick:[…]}} or [{name, kick:[…]}]
const GRID_WORDS = { kick: "Kick", "snare/clap": "Snare / clap", clap: "Clap", snare: "Snare", "hats/shaker": "Hats / shaker", shaker: "Shaker", hat: "Hi-hat", hats: "Hi-hat", perc: "Percussion", bass: "Bass" };
const GRID_ORDER = ["kick", "snare/clap", "snare", "clap", "hats/shaker", "hat", "hats", "shaker", "perc", "bass"];
// n: the cycle length; default = the longest row (16 for song grooves), at most 32
function normGrids(g, n) {
  if (!isObj(g)) return [];
  const out = [], lens = Object.values(g).map(v => (Array.isArray(v) ? v : isObj(v) && Array.isArray(v.grid) ? v.grid : [])).filter(a => a.length >= 3 && a.every(x => typeof x === "number")).map(a => a.length);
  const len = Math.max(3, Math.min(32, Number(n) || Math.max(0, ...lens) || 16));
  for (const [k, v] of Object.entries(g)) {
    const st = Array.isArray(v) ? v : isObj(v) && Array.isArray(v.grid) ? v.grid : null;
    if (st && st.length >= 3 && st.every(x => typeof x === "number")) { const steps = st.slice(0, len).map(x => Math.max(0, Math.min(1, x))); while (steps.length < len) steps.push(0); out.push({ key: k, label: GRID_WORDS[k] || words(k), steps }); }
  }
  const rank = k => { const i = GRID_ORDER.indexOf(k); return i < 0 ? 50 : i; };
  return out.sort((a, b) => rank(a.key) - rank(b.key));
}
function gridVariants(g) {
  if (Array.isArray(g)) return g.filter(isObj).map((v, i) => ({ name: v.name || v.label || "Pattern " + (i + 1), grids: v.grids || v, steps: Number(v.steps) || null, spb: Number(v.steps_per_beat) || null, note: v.note || "" })).filter(v => normGrids(v.grids, v.steps).length);
  if (!isObj(g)) return [];
  if (normGrids(g).length) return [{ name: "", grids: g }];
  return Object.entries(g).filter(([, v]) => isObj(v) && normGrids(v.grids || v).length).map(([k, v]) => ({ name: v.name || words(k), grids: v.grids || v }));
}
const PIECE_FOR = { kick: ["kick", "dagga"], "snare/clap": ["clap", "snare"], clap: ["clap", "snare"], snare: ["snare", "clap", "rim"], "hats/shaker": ["shaker", "hat"],
  shaker: ["shaker", "hat"], hat: ["hat", "shaker"], hats: ["hat", "shaker"], perc: ["conga_hi", "tilli", "rim", "conga_lo"] };
function pieceFor(kit, key, hz) {
  if (key === "bass") return { name: "bass", hz: hz || 55 };
  const have = (kit && kit.pieces) || [];
  for (const n of PIECE_FOR[key] || [key]) { const p = have.find(x => x.name === n); if (p) return { name: p.name, url: p.url || null }; }
  return { name: (PIECE_FOR[key] || [key])[0] };
}
const PIECE_WORDS = { kick: "Kick", dagga: "Dagga (low dhol)", tilli: "Tilli (high dhol)", clap: "Clap", snare: "Snare", hat: "Hi-hat", shaker: "Shaker", conga_lo: "Low conga", conga_hi: "High conga", rim: "Rim click", bass: "Bass (built in)" };
const pieceWord = n => PIECE_WORDS[n] || words(n);
const BROWSER_KIT = { slug: "", name: "Built-in sounds", style: "simple drum sounds made in the browser", source: "browser",
  pieces: ["kick", "dagga", "tilli", "clap", "snare", "hat", "shaker", "conga_lo", "conga_hi", "rim"].map(n => ({ name: n, url: null })) };
function bassHz(key) {
  const m = String(key || "").match(/^([A-G])([#b♯♭]?)/); if (!m) return 55;
  const pc = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }[m[1]] + (/[#♯]/.test(m[2]) ? 1 : /[b♭]/.test(m[2]) ? -1 : 0);
  const midi = 24 + ((pc + 12) % 12) + (pc >= 7 ? 0 : 12);      // E1…E♭2
  return 440 * Math.pow(2, (midi - 69) / 12);
}
// kits from the Groove module, or just the built-in sounds when it is not there
function kitsLoad(force) {
  if (force) { LAB.kits = null; LAB.kitsP = null; }
  if (!LAB.kitsP) {
    LAB.kitsP = (labHas("kits", "get", "kits") || (LAB.mock && LAB.mock["GET kits/kits"]) ? labGet("kits", "kits").then(d => (d.kits || []).filter(k => k && k.slug != null)) : Promise.resolve([]))
      .catch(e => { LAB.kitsErr = e.message; return []; }).then(k => (LAB.kits = k.length ? k : [BROWSER_KIT]));
  }
  return LAB.kitsP;
}
const kitBy = slug => (LAB.kits || [BROWSER_KIT]).find(k => k.slug === slug) || (LAB.kits || [BROWSER_KIT])[0];
// rows → HTML. With 2 or 4 steps a beat, each pair of steps is split at the swing ratio (long–short), so a swung groove
// looks swung; other cycles (3 a beat, or one step per beat for 5/7/10-beat cycles) get equal columns.
function stepGridHTML(rows, ratio, spb = 4) {
  const n = Math.max(1, ...rows.map(r => r.steps.length)), b = Math.max(1, spb || 4), pairs = b % 2 === 0 && n % 2 === 0;
  const r = pairs ? Math.max(0.4, Math.min(0.72, ratio || 0.5)) : 0.5, sw = (r - 0.5) * 2;
  const cols = pairs ? `grid-template-columns:repeat(${n / 2},minmax(0,${(r * 2).toFixed(3)}fr) minmax(0,${((1 - r) * 2).toFixed(3)}fr))` : `grid-template-columns:repeat(${n},minmax(0,1fr))`;
  const off = i => (pairs ? i % 2 === 1 : i % b !== 0), beat = i => i % b === 0;
  const count = i => (beat(i) ? i / b + 1 : b === 4 && i % 2 === 0 ? "&amp;" : b === 2 ? "&amp;" : "·");
  return `<div class="sgrid" style="--sw:${sw.toFixed(3)}" data-steps="${n}">` + rows.map((r, ri) => `<div class="sg-row"><button class="sg-l" data-hit="${ri}" title="Hear this sound: ${esc(pieceWord(r.piece.name))}"><b>${esc(r.label)}</b><small>${esc(pieceWord(r.piece.name))}</small></button>
    <div class="sg-steps" style="${cols}" role="img" aria-label="${esc(r.label)}: hits on steps ${r.steps.map((v, i) => (v >= 0.18 ? i + 1 : 0)).filter(Boolean).join(", ") || "none"} of ${n}">${r.steps.map((v, i) => `<i class="sg-c${beat(i) ? " beat" : ""}${off(i) ? " off" : ""}${v >= 0.18 ? " hit" : ""}" data-s="${i}" style="--v:${v.toFixed(2)}"></i>`).join("")}</div></div>`).join("")
    + `<div class="sg-row sg-count" aria-hidden="true"><span class="sg-l"></span><div class="sg-steps" style="${cols}">${Array.from({ length: n }, (_, i) => `<span class="${off(i) ? "off" : ""}">${count(i)}</span>`).join("")}</div></div></div>`;
}
// plain words for a cycle: "one bar: 4 beats, 4 steps each" / "a cycle of 7 beats" / "a cycle of 14 steps"
function cycleWords(n, spb) {
  const b = Math.max(1, spb || 4);
  if (b === 1) return `a cycle of ${n} beats`;
  if (n % b) return `a cycle of ${n} steps`;
  return `${n / b === 4 ? "one bar" : "a cycle"}: ${n / b} beat${n / b === 1 ? "" : "s"}, ${b} steps each`;
}
const stepLight = (box, i) => $$(".sg-c", box).forEach(c => c.classList.toggle("now", Number(c.dataset.s) === i));

// ------------------------------------------------------------------ versions: lineage, A/B at the same position, keep one
function versionLabel(s, parent) {
  const t = s.title || "";
  if (parent && parent.title && t.startsWith(parent.title)) { const rest = t.slice(parent.title.length).replace(/^[\s·:–—-]+/, ""); if (rest) return rest; }
  return t;
}
function versionFamily(m) {
  const byId = new Map(S.songs.map(s => [s.id, s])); if (!byId.has(m.id)) byId.set(m.id, m);
  let root = byId.get(m.id); const seen = new Set();
  while (root.parent && byId.has(root.parent) && !seen.has(root.id)) { seen.add(root.id); root = byId.get(root.parent); }
  const kids = new Map(); byId.forEach(s => { if (s.parent && byId.has(s.parent)) { if (!kids.has(s.parent)) kids.set(s.parent, []); kids.get(s.parent).push(s); } });
  const out = []; (function walk(s, depth) { if (out.length > 60) return; out.push({ s, depth }); (kids.get(s.id) || []).sort((a, b) => a.created - b.created).forEach(k => walk(k, depth + 1)); })(root, 0);
  return out;
}
function abSync() {
  const m = S.cur, ab = LAB.ab; if (!m) { ab.a = ab.b = null; ab.fam = []; return; }
  ab.fam = versionFamily(m);
  const ids = new Set(ab.fam.map(f => f.s.id));
  if (ab.fam.length < 2) { ab.a = ab.b = null; return; }
  if (ab.a && ab.b && ids.has(ab.a) && ids.has(ab.b) && (m.id === ab.a || m.id === ab.b)) return;       // keep the pair while flipping
  if (m.parent && ids.has(m.parent)) { ab.a = m.parent; ab.b = m.id; return; }
  const kids = ab.fam.filter(f => f.s.parent === m.id).map(f => f.s).sort((x, y) => y.created - x.created);
  ab.a = m.id; ab.b = (kids[0] || ab.fam.find(f => f.s.id !== m.id).s).id;
}
const abSong = id => (LAB.ab.fam.find(f => f.s.id === id) || {}).s || S.songs.find(s => s.id === id);
function abRows(a, b) {
  const lr = labResult(b), rows = [], res = lr && lr.parent === a.id ? lr.result : null;
  if (res) {
    resultPairs(res).forEach(r => rows.push(r.concat("job")));
    if (isObj(res.lift_db) && !Array.isArray(res.bands_after)) Object.entries(res.lift_db).forEach(([k, v]) => { if (isNum(v)) rows.push([`${k} lifted by (dB)`, null, v, "job"]); });
    if (Array.isArray(res.placed)) rows.push(["Sounds added", null, res.placed.length, "job"]);
    Object.keys(res).forEach(k => { if (/score$/.test(k) && !/_(before|after)$/.test(k)) { const v = isObj(res[k]) ? (res[k].score ?? res[k].total) : res[k]; if (isNum(v)) rows.push([RESULT_WORDS[k] || words(k), null, v, "job"]); } });
  }
  const qa = a.qc || {}, qb = b.qc || {}, ma = a.meters || {}, mb = b.meters || {};
  const add = (l, x, y) => { if (isNum(x) || isNum(y)) rows.push([l, x, y, ""]); };
  add("Take check", qa.score, qb.score);
  if (!rows.some(r => /words understood/i.test(r[0]))) add("Words understood (%)", qa.lyric_match, qb.lyric_match);
  add("Loudness (LUFS)", ma.lufs, mb.lufs); add("True peak (dBTP)", ma.true_peak, mb.true_peak); add("Loudness range (LU)", ma.lra, mb.lra);
  return rows;
}
function renderVersions() {
  const box = $("#versions"), m = S.cur, ab = LAB.ab;
  if (!m || ab.fam.length < 2 || !m.has_audio) { box.hidden = true; return; }
  const A = abSong(ab.a), B = abSong(ab.b), byId = new Map(ab.fam.map(f => [f.s.id, f.s]));
  const chip = f => {
    const s = f.s, p = byId.get(s.parent), tag = s.id === ab.a ? "A" : s.id === ab.b ? "B" : "", q = s.qc || {};
    const name = f.depth === 0 ? s.title : versionLabel(s, p);
    const sub = [f.depth === 0 ? (s.parent ? KIND[s.kind] || s.kind : "Original") : (s.derived ? "" : KIND[s.kind] || s.kind), q.score != null ? "check " + q.score : "", s.duration ? fmt(s.duration) : ""].filter(Boolean).join(" · ");
    return `<button class="ver${s.id === m.id ? " cur" : ""}" data-ver="${s.id}" role="option" aria-selected="${s.id === m.id}" title="${esc(s.title)}${s.note ? " — " + esc(s.note) : ""}" ${s.has_audio ? "" : "disabled"}>
      ${tag ? `<i class="tag">${tag}</i>` : `<i class="tag none"></i>`}<span><b>${esc(name)}</b><small>${esc(sub)}${s.id === m.id ? " · playing" : ""}</small></span></button>`;
  };
  let cmp = "";
  if (A && B) {
    const rows = abRows(A, B);
    const delta = (x, y) => (isNum(x) && isNum(y) ? (y - x > 0 ? "+" : y - x < 0 ? "−" : "") + fmtVal(Math.abs(y - x)) : "");
    cmp = `<div class="ver-cmp">${B.parent === A.id && B.note ? `<div class="ver-note"><span class="ms">edit_note</span><span><b>What changed in B:</b> ${esc(B.note)}</span></div>` : ""}<table><thead><tr><th scope="col">${rows.some(r => r[3]) ? "Before → after" : "Measured"}</th><th scope="col"><i class="tag">A</i>${esc(versionLabel(A, byId.get(A.parent)).slice(0, 28))}</th><th scope="col"><i class="tag">B</i>${esc(versionLabel(B, byId.get(B.parent)).slice(0, 28))}</th><th scope="col">Change</th></tr></thead>
      <tbody>${rows.length ? rows.map(r => `<tr class="${r[3] ? "from-tool" : ""}"><th scope="row">${esc(r[0])}</th><td>${fmtVal(r[1])}</td><td>${fmtVal(r[2])}</td><td>${delta(r[1], r[2])}</td></tr>`).join("") : `<tr><td colspan="4" class="muted">No numbers yet — run a take check on both to compare them.</td></tr>`}</tbody></table>
      <div class="ver-keep"><span class="muted" id="abTrim"></span><span class="grow"></span>
        <button class="tbtn" data-keep="${A.id}" data-drop="${B.id}"><span class="ms">check</span>Keep A, delete B</button>
        <button class="tbtn" data-keep="${B.id}" data-drop="${A.id}"><span class="ms">check</span>Keep B, delete A</button></div></div>`;
  }
  // the numbers stay folded until asked for (the chevron, or "Compare" on a finished tool), so the bar stays one line
  const open = !!store.abOpen;
  const html = `<div class="ver-head"><b title="Switching keeps your place in the song">Versions</b>
      <div class="ver-row" role="listbox" aria-label="Versions of this song">${ab.fam.map(chip).join("")}</div>
      <button class="tbtn accent" id="abFlip" title="Flip between A and B at the same moment (B)" ${A && B ? "" : "disabled"}><span class="ms">compare_arrows</span>A/B</button>
      <button class="tbtn" id="abMatch" aria-pressed="${ab.match}" title="Play A and B at the same loudness, so louder does not just sound better"><span class="ms">balance</span><span class="lbl">Level match</span></button>
      <button class="icon-btn small" id="abMore" aria-expanded="${open}" aria-label="${open ? "Hide" : "Show"} the numbers and keep or delete" title="${open ? "Hide" : "Show"} the numbers · keep one, delete the other"><span class="ms">${open ? "expand_less" : "expand_more"}</span></button></div>${open ? cmp : ""}`;
  box.hidden = false;
  if (box._h !== html) {
    box.innerHTML = html; box._h = html;
    // keep the playing version in sight when the row is longer than the bar (scrolls the row only, never the page)
    const row = box.querySelector(".ver-row"), cur = row && row.querySelector(".ver.cur");
    if (cur && row.scrollWidth > row.clientWidth) row.scrollLeft = Math.max(0, cur.offsetLeft - row.offsetLeft - (row.clientWidth - cur.offsetWidth) / 2);
  }
  abTrimLabel();
}
function abTrimLabel() {
  const el = $("#abTrim"); if (!el) return;
  const ab = LAB.ab;
  el.textContent = !ab.match ? "Level match is off — the louder one will seem better." : ab.trim < -0.05 ? `Level-matched: this one is turned down ${Math.abs(ab.trim).toFixed(1)} dB while you compare.`
    : ab.matched ? "Level-matched: this is the quieter one, played as it is." : S.src.file !== "song.m4a" ? "Level match applies to the original mix, not to masters." : "";
}
async function abLufs(id) {
  const s = S.songs.find(x => x.id === id);
  if (s && s.meters && isNum(s.meters.lufs)) return s.meters.lufs;
  if (!LAB.ab.lufs.has(id)) LAB.ab.lufs.set(id, api(`/api/songs/${id}/meters`).then(m => (isNum(m.lufs) ? m.lufs : null)).catch(() => null));
  return LAB.ab.lufs.get(id);
}
async function abLevel() {
  const ab = LAB.ab, m = S.cur; let vol = 1; ab.trim = 0; ab.matched = false;
  if (ab.match && ab.a && ab.b && m && (m.id === ab.a || m.id === ab.b) && S.src.file === "song.m4a") {
    const [la, lb] = await Promise.all([abLufs(ab.a), abLufs(ab.b)]);
    if (!S.cur || S.cur.id !== m.id) return;
    if (isNum(la) && isNum(lb)) { ab.trim = Math.max(-12, Math.min(0, Math.min(la, lb) - (m.id === ab.a ? la : lb))); vol = Math.pow(10, ab.trim / 20); ab.matched = true; }
  }
  if (Math.abs(audio.volume - vol) > 0.001) audio.volume = vol;
  abTrimLabel();
}
function abFlip() {
  const ab = LAB.ab, m = S.cur; if (!m || !ab.a || !ab.b) return false;
  const to = m.id === ab.a ? ab.b : ab.a; if (!abSong(to) || !abSong(to).has_audio) return false;
  switchTake(to); return true;
}
async function abOpen(a, b) { LAB.ab.a = a; LAB.ab.b = b; store.abOpen = true; save(); if (typeof atlasClose === "function") atlasClose(); await switchTakeOrSelect(b); }
async function switchTakeOrSelect(id) { if (S.cur && S.cur.has_audio && !audio.paused) return switchTake(id); return selectSong(id, false, S.cur && S.cur.has_audio ? audio.currentTime : null); }
$("#versions").addEventListener("click", async e => {
  const v = e.target.closest("[data-ver]"), k = e.target.closest("[data-keep]"), ab = LAB.ab;
  if (v && S.cur && v.dataset.ver !== S.cur.id) {
    const cur = S.cur, other = abSong(v.dataset.ver);
    const older = (cur.created || 0) <= (other.created || 0);
    ab.a = older ? cur.id : other.id; ab.b = older ? other.id : cur.id;
    return switchTake(other.id);
  }
  if (e.target.closest("#abFlip")) return abFlip();
  if (e.target.closest("#abMore")) { store.abOpen = e.target.closest("#abMore").getAttribute("aria-expanded") !== "true"; save(); return renderVersions(); }
  if (e.target.closest("#abMatch")) { ab.match = !ab.match; store.abMatch = ab.match; save(); renderVersions(); return abLevel(); }
  if (k) {
    const keep = abSong(k.dataset.keep), drop = abSong(k.dataset.drop); if (!keep || !drop) return;
    await deleteSongs([drop.id], { title: `Keep “${keep.title}” and delete “${drop.title}”?`, ok: "Delete the other version", select: keep.id, done: `Kept “${keep.title}”` });
  }
});

// ------------------------------------------------------------------ hooks called by app.js / emotion.js / main.js
function labSongChanged(same) {
  abSync(); renderVersions(); abLevel();
  if (!same) seqStop();
  if (EMO.view === "vocal" && typeof vocalShow === "function") vocalShow();
  if (EMO.view === "groove" && typeof grooveShow === "function") grooveShow();
  if (typeof lab2SongChanged === "function") lab2SongChanged(same);
  labTab(activeTab());
  labTick();
}
function labSongsChanged() { if (S.cur) { abSync(); renderVersions(); } if (LAB.atlasOpen && typeof atlasSongsChanged === "function") atlasSongsChanged(); if (typeof lab2SongsChanged === "function") lab2SongsChanged(); }
function labViewChanged(view) {
  if (view !== "groove") { if (SEQ.run && !LAB.atlasOpen) seqStop(); }
  if (view === "vocal" && typeof vocalShow === "function") vocalShow();
  if (view === "groove" && typeof grooveShow === "function") grooveShow();
  if (typeof lab2ViewChanged === "function") lab2ViewChanged(view);
  labTick();
}
function labEmoSub(sub, force) {
  if (sub === "arc" && typeof arcViewShow === "function") arcViewShow(force);
  if (sub === "understand" && typeof understandShow === "function") understandShow(force);
  if (typeof lab2EmoSub === "function") lab2EmoSub(sub, force);
  labTick();
}
function labTab(name) {
  if (name === "create" && typeof arcPlanInit === "function") arcPlanInit();
  if (name === "mix" && typeof finishRender === "function") finishRender();
  if (name === "release" && typeof relPackLoad === "function") relPackLoad();
  if (name === "cover" && typeof cover2Render === "function") cover2Render();
  if (typeof lab2Tab === "function") lab2Tab(name);
  labTick();
}
function labCapsChanged() {
  LAB.kitsP = null;
  if (S.cur) { if (EMO.view === "vocal" && typeof vocalShow === "function") vocalShow(true); if (EMO.view === "groove" && typeof grooveShow === "function") grooveShow(true); if (EMO.view === "emotion") labEmoSub(EMO.sub, true); }
  labTab(activeTab());
  if (typeof cover2Render === "function") cover2Render();
  if (LAB.atlasOpen && typeof atlasRender === "function") atlasRender();
  if (typeof lab2CapsChanged === "function") lab2CapsChanged();
}
function labOnTick() {
  if (EMO.view === "vocal" && typeof vocalTick === "function") vocalTick();
  if (EMO.view === "emotion" && EMO.sub === "arc" && typeof arcViewTick === "function") arcViewTick();
  if (typeof lab2OnTick === "function") lab2OnTick();
}
audio.addEventListener("loadedmetadata", () => { abLevel(); });
function labKey(e) {
  const k = e.key;
  if (k === " " && SEQ.run) { e.preventDefault(); seqStop(); return true; }
  if (/^[0-9]$/.test(k)) {
    const pads = $$(".pad").filter(b => b.offsetParent !== null);
    if (pads.length) { const b = pads[k === "0" ? 9 : Number(k) - 1]; if (b) b.click(); return true; }
  }
  const low = k.length === 1 ? k.toLowerCase() : k;
  if (low === "a") { LAB.atlasOpen ? atlasClose() : atlasOpen(); return true; }
  if (low === "b") return abFlip() || (toast("A/B needs a song with another version — most Vocal, Groove and Mix tools make one"), true);
  if ((low === "v" || low === "g" || low === "d") && S.cur) { if (typeof atlasClose === "function") atlasClose(); const v = low === "v" ? "vocal" : low === "d" ? "edit" : "groove"; emoSetView(EMO.view === v ? "arrange" : v); return true; }
  if (low === "k" && typeof karaOpen === "function") { karaOpen(); return true; }
  return false;
}

// test hook: mock module answers per the contract (tools/ui-test.mjs labmock), and state for assertions
window.__lab = {
  mock: m => { LAB.mock = m; LAB.kitsP = null; LAB.kits = null; },
  state: () => ({ view: EMO.view, sub: EMO.sub, atlas: LAB.atlasOpen, seq: !!SEQ.run, step: SEQ.run ? SEQ.run.cur ?? -1 : -1, ab: { a: LAB.ab.a, b: LAB.ab.b, trim: LAB.ab.trim, match: LAB.ab.match, n: LAB.ab.fam.length }, volume: audio.volume,
    modules: Object.keys(labInfo().modules), errors: Object.keys(labInfo().errors) }),
};
