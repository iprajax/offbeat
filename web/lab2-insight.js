/* OffBeat — Lab 2 · insight (insight + raga modules):
   Emotion → Understand: Structure map (self-similarity heat map + detected vs. written sections), Instrument timeline
                         (what plays when), Raga lens (top 3 with evidence, swara wheel)
   Score tab:            chord timeline with Roman numerals, borrowed chords marked; MIDI export per part
   Groove view:          Taal lens (the cycle as a wheel of bols, sam marked, turning with playback; play the theka)
   Song header/library:  Sounds like (similar songs, near-duplicate warning) and the Library map scatter. */
"use strict";
const SEC_COLS = ["#ff8a6b", "#f5b041", "#6fd69c", "#e9d6b4", "#e76624", "#c9a27a", "#ffc2a8", "#d7c96a", "#9fd9b4", "#f09a7a"];
const secCol = (label, map) => { if (!map.has(label)) map.set(label, SEC_COLS[map.size % SEC_COLS.length]); return map.get(label); };
const U2 = { id: null, st: null, stErr: null, stL: false, ins: null, inErr: null, inL: false, rg: null, rgErr: null, rgL: false };
// a GET that may say "run the analysis first": keep the message, offer the job
const needsRun = msg => /no .*(yet|found)|run .* first|not (analy[sz]ed|computed)|missing/i.test(msg || "");

function und2Show(force) {
  const box = $("#emoUnderstand"), m = S.cur; if (!box || !m || !m.has_audio) return;
  const about = $("#undAbout"); if (!about) return;
  if (!$("#und2")) about.insertAdjacentHTML("beforebegin", `<div id="und2" class="und2"><section class="lab-card" id="structCard"></section><section class="lab-card" id="instrCard"></section><section class="lab-card" id="ragaCard"></section><div id="und2About"></div></div>`);
  $("#und2About").innerHTML = labAbout("insight", "raga");
  if (U2.id !== m.id || force) {
    Object.assign(U2, { id: m.id, st: null, stErr: null, ins: null, inErr: null, rg: null, rgErr: null });
    renderStruct(); renderInstr2(); renderRaga();
    structLoad(); instrLoad(); ragaLoad();
  } else { renderStruct(); renderInstr2(); renderRaga(); }
}
async function u2load(feat, key, render) {
  const id = U2.id, k = key; if (!x2Has(feat)) return render();
  U2[k + "L"] = true; render();
  let d = null, err = null;
  try { const r = await x2Get(feat, { song: id }); d = r && Object.keys(r).length ? r : null; } catch (e) { err = e.message; }
  if (U2.id !== id) return;
  Object.assign(U2, { [k]: d, [k + "Err"]: err, [k + "L"]: false }); render();
}
const structLoad = () => u2load("structure", "st", renderStruct);
const instrLoad = () => u2load("instr", "ins", renderInstr2);
const ragaLoad = () => u2load("raga", "rg", renderRaga);
// a card that has no data yet: either the GET failed for a real reason, or the analysis has not run
function u2empty(card, icon, title, intro, err, jobFeat, btnId, btnText) {
  const jw = jobFeat ? x2Why(jobFeat) : "Not available.";
  card.innerHTML = labEmpty(icon, title, intro + (err && !needsRun(err) ? "" : ""),
    `${err && !needsRun(err) ? labErr(err) : ""}${jobFeat && !jw ? `<button class="btn filled small" id="${btnId}" ${labAct(null, x2Kind(jobFeat))}><span class="ms">auto_awesome</span>${btnText}</button>` : err && needsRun(err) ? `<div class="muted small">${esc(err)}</div>` : ""}`) + (jobFeat ? labStrip(x2Kind(jobFeat), U2.id) : "");
}

// ------------------------------------------------------------------ structure map
function stNorm(d) {
  if (!isObj(d)) return null;
  const s = isObj(d.ssm) ? d.ssm : isObj(d.matrix) && !Array.isArray(d.matrix) ? d.matrix : d;
  let mat = Array.isArray(s.matrix) ? s.matrix : Array.isArray(s.data) ? s.data : Array.isArray(d.ssm) ? d.ssm : Array.isArray(s.values) ? s.values : null;
  let n = pickNum(s, "n", "size", "frames");
  if (mat && Array.isArray(mat[0])) { n = mat.length; mat = mat.flat(); }
  if (mat && !n) n = Math.round(Math.sqrt(mat.length));
  if (!mat || !n || mat.length < n * n) return null;
  const dur = pickNum(d, "duration") || (S.cur && S.cur.duration) || 1;
  const times = Array.isArray(s.times) && s.times.length === n ? s.times : null;
  const hop = times && n > 1 ? (times[n - 1] - times[0]) / (n - 1) : pickNum(s, "hop", "hop_s", "seconds_per_cell", "step") || dur / n;
  const sp = x => (isObj(x) ? { t0: x.t0 ?? x.start, t1: x.t1 ?? x.end, label: x.label ?? x.letter ?? x.cluster ?? "", name: x.name || x.section || x.score_name || "" } : null);
  const det = pickArr(d, "sections", "detected", "segments").map(sp).filter(x => x && isNum(x.t0));
  const wr = (isObj(d.score) ? pickArr(d.score, "sections") : pickArr(d, "score_sections", "written", "planned")).map(sp).filter(x => x && isNum(x.t0));
  const reps = pickArr(d, "repeats", "repetitions", "pairs").filter(isObj).map(r => ({ label: r.label || "", count: r.count, sim: r.similarity ?? r.score, at: (r.segments || []).map(i => det[i]).filter(Boolean) })).filter(r => r.at.length > 1);
  let lo = Infinity, hi = -Infinity; for (const v of mat) { if (isNum(v)) { if (v < lo) lo = v; if (v > hi) hi = v; } }
  const ag = isObj(d.agreement) ? d.agreement : null;
  return { mat, n, hop, times, t0: times ? times[0] : 0, dur, det, wr, reps, lo, hi, form: d.form || "", bpm: d.bpm, notes: asList(d.notes || d.summary), agree: ag ? (isNum(ag.f1) ? ag.f1 : ag.recall) : pickNum(d, "match", "score_match"), chance: ag ? ag.chance_recall : null };
}
function renderStruct() {
  const card = $("#structCard"), m = S.cur; if (!card || !m) return;
  const intro = "A map of the song against itself: each bright square is a moment that sounds like another moment. Repeated choruses show as bright diagonals; the detected sections are drawn under it next to the ones written in the score.";
  const why = x2Why("structure");
  if (why) { card.innerHTML = labEmpty("grid_on", "Structure map", intro, labOff(why)); return; }
  if (U2.stL && !U2.st) { card.innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Mapping the structure…</div>`; return; }
  const d = stNorm(U2.st);
  if (!d) return u2empty(card, "grid_on", "Structure map", intro, U2.stErr || (U2.st ? "No map in the answer." : ""), x2Has("structJob") ? "structJob" : null, "stRun", "Map the structure");
  const labs = new Map();
  const bar = (arr, cls, title) => `<div class="sm-row ${cls}"><span class="sm-l">${title}</span><div class="sm-bar">${arr.map(s => { const lab = String(s.label || s.name || "?"); return `<button class="sm-seg" data-seek="${s.t0}" style="left:${(s.t0 / d.dur * 100).toFixed(2)}%;width:${(((s.t1 ?? d.dur) - s.t0) / d.dur * 100).toFixed(2)}%;--c:${secCol(lab.replace(/['’]+$/, ""), labs)}" title="${esc(s.name || lab)} · ${fmt(s.t0)}–${fmt(s.t1 ?? d.dur)}">${esc(cls === "det" ? lab : s.name || lab)}</button>`; }).join("")}</div></div>`;
  const wr = d.wr.length ? d.wr : secSpans(m, d.dur).map(s => ({ t0: s.t0, t1: s.t1, name: s.name, label: s.name }));
  card.innerHTML = `<div class="lab-h"><b>Structure map</b><span class="muted">bright = sounds alike · click to jump</span><span class="grow"></span>${d.form ? `<span class="tagx mono" title="Form: one letter per detected section, same letter = same music">${esc(d.form)}</span>` : ""}${isNum(d.agree) ? `<span class="tagx" title="How well the detected boundaries line up with the score's sections, within one bar${isNum(d.chance) ? ` (chance: ${pct(d.chance)})` : ""}">matches the score ${pct(d.agree)}</span>` : ""}</div>
    <div class="sm-wrap"><div class="sm-map" id="smMap"><canvas id="smCanvas"></canvas><i class="sm-v" id="smV"></i><i class="sm-h" id="smH"></i></div>
      <div class="sm-side">${d.reps.length ? `<h4><span class="ms">repeat</span>Repeats</h4><ul class="sm-reps">${d.reps.slice(0, 6).map(r => `<li><b class="mono">${esc(r.label)}</b>${r.at.slice(0, 4).map(x => `<button class="text-btn" data-seek="${x.t0}">${fmt(x.t0)}</button>`).join("≈")}<span class="muted mono">${r.count ? "×" + r.count : ""}${isNum(r.sim) ? " · " + pct(r.sim) : ""}</span></li>`).join("")}</ul>` : `<div class="muted small">No section repeats closely.</div>`}
        ${d.notes.length ? `<ul class="plan-notes">${d.notes.slice(0, 4).map(n => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}</div></div>
    <div class="sm-rows">${d.det.length ? bar(d.det, "det", "Heard") : ""}${wr.length ? bar(wr, "wr", "Written") : ""}</div>`;
  structDraw(d);
}
function structDraw(d) {
  const c = $("#smCanvas"); if (!c) return;
  const off = document.createElement("canvas"); off.width = off.height = d.n;
  const g = off.getContext("2d"), img = g.createImageData(d.n, d.n), span = Math.max(1e-6, d.hi - d.lo);
  for (let i = 0; i < d.n * d.n; i++) { const v = d.mat[i], f = isNum(v) ? Math.pow((v - d.lo) / span, 1.6) : 0, col = emoRamp(f); img.data.set([col[0], col[1], col[2], 255], i * 4); }
  g.putImageData(img, 0, 0);
  const p = prepCanvas(c); if (!p) return;
  p.g.imageSmoothingEnabled = d.n < p.w; p.g.drawImage(off, 0, 0, p.w, p.h);
  U2.smDur = d.n * d.hop; U2.smT0 = d.t0 || 0; und2Tick();
}
function und2Tick() {
  const t = audio.currentTime || 0;
  const v = $("#smV"), h = $("#smH"); if (v && U2.smDur) { const f = clamp((t - (U2.smT0 || 0)) / U2.smDur, 0, 1) * 100; v.style.left = f + "%"; h.style.top = f + "%"; }
  const ih = $("#inHead"); if (ih && U2.inDur) ih.style.left = `calc(var(--lw) + (100% - var(--lw)) * ${clamp(t / U2.inDur, 0, 1).toFixed(4)})`;
}

// ------------------------------------------------------------------ instrument timeline
function inNorm(d) {
  if (!isObj(d)) return null;
  const dur = pickNum(d, "duration") || (S.cur && S.cur.duration) || 1;
  let lanes = [];
  const L = pickArr(d, "groups", "lanes", "instruments", "tracks"), times = pickArr(d, "times");
  if (L.length && isObj(L[0])) lanes = L.map(l => {
    let segs = pickArr(l, "segments", "spans", "on").map(s => (Array.isArray(s) ? { t0: s[0], t1: s[1], p: s[2] ?? 1 } : { t0: s.t0 ?? s.start, t1: s.t1 ?? s.end, p: s.p ?? s.conf ?? s.prob ?? s.score ?? 1 }));
    const vals = pickArr(l, "series", "values", "probs", "curve");
    if (!segs.length && vals.length) { const hop = pickNum(l, "hop") || pickNum(d, "hop", "window") || dur / vals.length; segs = vals.map((p, i) => { const c = times.length === vals.length ? times[i] : (i + 0.5) * hop; return { t0: Math.max(0, c - hop / 2), t1: c + hop / 2, p: Array.isArray(l.active) && l.active[i] === false ? p * 0.35 : p }; }).filter(s => isNum(s.p) && s.p > 0.05); }
    const ap = pickNum(l, "active_pct"), sh = isNum(ap) ? ap / 100 : pickNum(l, "share", "presence", "coverage");
    return { name: l.label || l.name || l.tag || "?", segs, share: sh };
  });
  else if (isObj(d.instruments)) { const hop = pickNum(d, "hop", "window") || 1; lanes = Object.entries(d.instruments).map(([k, vals]) => ({ name: k, segs: (Array.isArray(vals) ? vals : []).map((p, i) => ({ t0: i * hop, t1: (i + 1) * hop, p })).filter(s => s.p > 0.05) })); }
  else { const W = pickArr(d, "windows", "frames"); if (W.length) { const map = new Map(); W.forEach(w => { const t0 = w.t0 ?? w.t, t1 = w.t1 ?? t0 + (w.dur || 1); const tags = isObj(w.tags) ? Object.entries(w.tags) : (w.tags || w.labels || []).map(x => (isObj(x) ? [x.name || x.tag, x.p ?? x.score ?? 1] : [x, 1])); tags.forEach(([k, p]) => { if (!map.has(k)) map.set(k, []); map.get(k).push({ t0, t1, p }); }); }); lanes = [...map.entries()].map(([name, segs]) => ({ name, segs })); } }
  lanes = lanes.filter(l => l.segs.length).map(l => Object.assign(l, { tot: l.share ?? l.segs.reduce((a, s) => a + (s.t1 - s.t0) * clamp(s.p, 0, 1), 0) / dur })).sort((a, b) => b.tot - a.tot);
  return lanes.length ? { lanes: lanes.slice(0, 16), dur, model: d.model_note || d.note || "", agree: isObj(d.agreement) ? d.agreement : null } : null;
}
function renderInstr2() {
  const card = $("#instrCard"), m = S.cur; if (!card || !m) return;
  const intro = "What plays when: the song is listened to in short windows and each instrument gets a lane, darker where it is clearly there.";
  const why = x2Why("instr");
  if (why) { card.innerHTML = labEmpty("view_week", "Instrument timeline", intro, labOff(why)); return; }
  if (U2.inL && !U2.ins) { card.innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Loading the instrument timeline…</div>`; return; }
  const d = inNorm(U2.ins);
  if (!d) return u2empty(card, "view_week", "Instrument timeline", intro, U2.inErr || (U2.ins ? "No instruments found." : ""), x2Has("instrJob") ? "instrJob" : null, "inRun", "Find the instruments");
  U2.inDur = d.dur;
  const secs = secSpans(m, d.dur), labs = new Map();
  card.innerHTML = `<div class="lab-h"><b>Instrument timeline</b><span class="muted">${d.lanes.length} instruments · click a lane to jump</span></div>
    <div class="in-tl" id="inTl" style="--lw:118px">
      ${secs.length ? `<div class="in-row in-secs"><span class="in-l"></span><div class="in-track">${secs.map(s => `<i style="left:${(s.t0 / d.dur * 100).toFixed(2)}%;width:${((s.t1 - s.t0) / d.dur * 100).toFixed(2)}%;--c:${secCol(s.name.replace(/\s*\d+$/, ""), labs)}" title="${esc(s.name)}">${esc(s.name)}</i>`).join("")}</div></div>` : ""}
      ${d.lanes.map(l => `<div class="in-row"><span class="in-l" title="${esc(l.name)} · present ${pct(l.tot)} of the song">${esc(words(l.name))}<small class="mono">${pct(l.tot)}</small></span><div class="in-track">${l.segs.map(s => `<i style="left:${(s.t0 / d.dur * 100).toFixed(2)}%;width:${Math.max(0.25, (s.t1 - s.t0) / d.dur * 100).toFixed(2)}%;opacity:${(0.18 + 0.82 * clamp(s.p, 0, 1)).toFixed(2)}"></i>`).join("")}</div></div>`).join("")}
      <i class="in-head" id="inHead"></i></div>${d.model ? `<div class="muted small">${esc(d.model)}</div>` : ""}`;
  und2Tick();
}

// ------------------------------------------------------------------ raga lens
const SWARA = ["S", "r", "R", "g", "G", "m", "M", "P", "d", "D", "n", "N"];
const SWARA_FULL = ["Sa", "komal Re", "Re", "komal Ga", "Ga", "Ma", "tivra Ma", "Pa", "komal Dha", "Dha", "komal Ni", "Ni"];
function swaraIdx(x) {
  if (isNum(x)) return ((Math.round(x) % 12) + 12) % 12;
  const s = String(x).trim(); const i = SWARA.indexOf(s); if (i >= 0) return i;
  const low = s.toLowerCase().replace(/[^a-z]/g, "");
  const map = { sa: 0, s: 0, komalre: 1, re: 2, r: 2, komalga: 3, ga: 4, g: 4, ma: 5, m: 5, shuddhama: 5, tivrama: 6, pa: 7, p: 7, komaldha: 8, dha: 9, d: 9, komalni: 10, ni: 11, n: 11 };
  return low in map ? map[low] : -1;
}
function rgNorm(d) {
  if (!isObj(d)) return null;
  let hist = d.hist12 || d.histogram || d.pcp || d.pitch_classes || d.hist;
  if (isObj(hist) && !Array.isArray(hist)) { const h = new Array(12).fill(0); Object.entries(hist).forEach(([k, v]) => { const i = swaraIdx(k); if (i >= 0 && isNum(v)) h[i] = v; }); hist = h; }
  hist = Array.isArray(hist) && hist.length === 12 ? hist.map(v => (isObj(v) ? v.weight ?? v.value ?? 0 : v || 0)) : null;
  const top = pickArr(d, "top", "candidates", "ragas", "matches").filter(isObj).slice(0, 3).map(r => ({
    name: r.name || r.raga || r.slug || "?", thaat: r.thaat || r.parent || "", score: r.score ?? r.confidence ?? r.prob ?? r.match,
    evidence: asList(r.evidence || r.why || r.reasons), notes: (Array.isArray(r.notes) ? r.notes : String((r.aroha || "") + " " + (r.avaroha || "")).split(/[\s,]+/)).map(x => swaraIdx(String(x).replace(/['.’]/g, ""))).filter(i => i >= 0),
    vadi: r.vadi, samvadi: r.samvadi, aroha: r.aroha || r.arohana, avaroha: r.avaroha || r.avarohana, phrases: (r.phrases_found || r.pakad_found || r.phrases || []).map(x => (isObj(x) ? x.phrase + (x.count ? " ×" + x.count : "") : String(x))), time: r.time || r.prahar || "", mood: r.rasa || r.mood || "" }));
  const ton = isObj(d.tonic) ? d.tonic : null, th = isObj(d.thaat) ? d.thaat : null;
  return { hist, top, sa: ton ? ton.name : d.sa || d.tonic || "", saConf: ton ? ton.confidence : "", thaat: th ? th.name : d.thaat || "", scale: isObj(d.scale) ? d.scale : null, conf: d.confidence || (ton && ton.confidence) || "", note: asList(d.verdict || d.notes || d.note || d.caveat) };
}
function renderRaga() {
  const card = $("#ragaCard"), m = S.cur; if (!card || !m) return;
  const intro = "Reads the sung notes against the tonic (Sa), counts how long each swara is held, and names the closest ragas and their thaat — with the evidence: which notes are used, which are left out, and the characteristic phrases it heard.";
  const why = x2Why("raga");
  if (why) { card.innerHTML = labEmpty("music_note", "Raga lens", intro, labOff(why)); return; }
  if (U2.rgL && !U2.rg) { card.innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Listening for the raga…</div>`; return; }
  const d = rgNorm(U2.rg);
  if (!d || (!d.top.length && !d.hist)) return u2empty(card, "music_note", "Raga lens", intro, U2.rgErr || (U2.rg ? "No raga could be read from this song." : ""), x2Has("ragaJob") ? "ragaJob" : null, "rgRun", "Read the raga");
  const t0 = d.top[0], maxS = Math.max(...d.top.map(r => to100(r.score) || 0), 1);
  card.innerHTML = `<div class="lab-h"><b>Raga lens</b><span class="muted">${d.sa ? "Sa = " + esc(d.sa) + " · " : ""}${d.thaat ? esc(d.thaat) + " thaat" : ""}${d.scale && d.scale.western ? " · " + esc(d.scale.western) : ""}</span><span class="grow"></span>${d.conf ? `<span class="tagx" title="How sure the tonic (Sa) is">Sa ${esc(d.conf)} confidence</span>` : ""}</div>
    <div class="rg-wrap"><svg class="rg-wheel" id="rgWheel" viewBox="-110 -110 220 220" role="img" aria-label="Swara wheel: how long each note is held"></svg>
      <ol class="rg-top">${d.top.map((r, i) => `<li class="${i ? "" : "first"}"><div class="rg-h"><span class="rank mono">${i + 1}</span><b>${esc(r.name)}</b>${r.thaat ? `<span class="tagx">${esc(r.thaat)}</span>` : ""}<span class="grow"></span><span class="mono">${isNum(r.score) ? Math.round(to100(r.score)) : ""}</span></div>
        ${isNum(r.score) ? bar((to100(r.score) || 0) / maxS * 100) : ""}
        ${r.aroha || r.avaroha ? `<div class="rg-ar mono">${r.aroha ? `<span title="Aroha (ascent)">↑ ${esc(asText(r.aroha))}</span>` : ""}${r.avaroha ? `<span title="Avaroha (descent)">↓ ${esc(asText(r.avaroha))}</span>` : ""}</div>` : ""}
        ${r.vadi || r.samvadi ? `<div class="muted small">${r.vadi ? "vadi " + esc(r.vadi) : ""}${r.samvadi ? " · samvadi " + esc(r.samvadi) : ""}${r.time ? " · " + esc(r.time) : ""}</div>` : ""}
        ${r.evidence.length ? `<ul class="rg-ev">${r.evidence.slice(0, i ? 2 : 5).map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
        ${r.phrases.length ? `<div class="chips">${r.phrases.slice(0, 4).map(p => `<span class="chip static">${esc(p)}</span>`).join("")}</div>` : ""}</li>`).join("") || `<li class="muted">No close raga.</li>`}</ol></div>
    ${d.note.length ? `<div class="muted small">${d.note.map(esc).join(" ")}</div>` : ""}`;
  ragaWheel(d, t0);
}
function ragaWheel(d, top) {
  const svg = $("#rgWheel"); if (!svg) return;
  const h = d.hist || new Array(12).fill(0), mx = Math.max(...h, 1e-6), inR = new Set((top && top.notes) || []);
  let s = `<circle r="96" class="rg-ring"/><circle r="34" class="rg-core"/>`;
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * Math.PI * 2 - Math.PI / 2, f = h[i] / mx, r0 = 36, r1 = 36 + f * 56, w = 0.2;
    const pt = (r, da) => `${(Math.cos(a + da) * r).toFixed(1)},${(Math.sin(a + da) * r).toFixed(1)}`;
    s += `<polygon points="${pt(r0, -w)} ${pt(r1, -w * 0.8)} ${pt(r1, w * 0.8)} ${pt(r0, w)}" class="rg-bar${i === 0 ? " sa" : ""}${inR.size && !inR.has(i) ? " out" : ""}" style="opacity:${(0.35 + 0.65 * f).toFixed(2)}"><title>${SWARA_FULL[i]}: ${Math.round(f * 100)}% of the longest-held note</title></polygon>`;
    s += `<text x="${(Math.cos(a) * 104).toFixed(1)}" y="${(Math.sin(a) * 104 + 4).toFixed(1)}" text-anchor="middle" class="rg-lbl${inR.has(i) ? " in" : ""}${i === 0 ? " sa" : ""}">${SWARA[i]}</text>`;
  }
  s += `<text y="-2" text-anchor="middle" class="rg-c1">${esc(top ? top.name : "")}</text><text y="12" text-anchor="middle" class="rg-c2">${esc(d.sa ? "Sa " + d.sa : "")}</text>`;
  svg.innerHTML = s;
}
$("#emoUnderstand").addEventListener("click", e => {
  const t = e.target, m = S.cur; if (!m || !t.closest("#und2")) return;
  const sk = t.closest("[data-seek]"); if (sk) return seek(Number(sk.dataset.seek));
  if (t.closest("#smMap")) { const r = $("#smMap").getBoundingClientRect(); return seek((U2.smT0 || 0) + (e.clientX - r.left) / r.width * (U2.smDur || m.duration)); }
  const tr = t.closest("#inTl .in-track"); if (tr) { const r = tr.getBoundingClientRect(); return seek((e.clientX - r.left) / r.width * (U2.inDur || m.duration)); }
  if (t.closest("#stRun")) return x2Run("structJob", { song: m.id }, "Structure · " + m.title);
  if (t.closest("#inRun")) return x2Run("instrJob", { song: m.id }, "Instruments · " + m.title);
  if (t.closest("#rgRun")) return x2Run("ragaJob", { song: m.id }, "Raga · " + m.title);
});
new ResizeObserver(() => { if (EMO.view === "emotion" && EMO.sub === "understand") { const d = stNorm(U2.st); if (d) structDraw(d); } }).observe($("#emoUnderstand"));

// ================================================================== SCORE TAB · chords + MIDI
const CH = { id: null, d: null, err: null, loading: false, parts: store.midiParts || ["melody", "chords", "bass", "drums"], midi: null, mBusy: false };
function chNorm(d) {
  if (!isObj(d)) return null;
  const list = pickArr(d, "chords", "timeline", "segments").map(c => (isObj(c) ? { t0: c.t0 ?? c.start ?? c.t, t1: c.t1 ?? c.end, name: c.chord || c.name || c.label || "", roman: c.roman || c.numeral || c.rn || "", borrowed: !!(c.borrowed || c.borrowed_from || c.modal_mixture || c.kind === "borrowed" || c.kind === "secondary" || c.kind === "chromatic"), kind: c.kind || "", from: c.borrowed_from || c.note || "", fn: c.function || c.role || "", conf: c.conf ?? c.confidence } : null)).filter(c => c && isNum(c.t0) && c.name);
  list.forEach((c, i) => { if (!isNum(c.t1)) c.t1 = i + 1 < list.length ? list[i + 1].t0 : (S.cur && S.cur.duration) || c.t0 + 2; });
  const loops = pickArr(d, "loops").map(l => (isObj(l) ? `${l.roman}${l.names ? " (" + asText(l.names) + ")" : ""}${l.count ? " ×" + l.count : ""}` : String(l)));
  const notes = asList(d.notes).concat(pickArr(d, "borrowed").filter(isObj).map(b => `${b.name} (${b.roman}): ${b.note || b.kind}${b.count > 1 ? " · " + b.count + " times" : ""}`));
  const ag = isObj(d.agreement) ? d.agreement : null; if (ag && isNum(ag.root_pct)) notes.push(`Agrees with the recording on ${Math.round(ag.root_pct)}% of chord roots.`);
  return { list, key: isObj(d.key) ? d.key.name : d.key || "", summary: typeof d.summary === "string" ? d.summary : "", prog: loops.length ? loops : asList(d.progressions || d.progression), notes, source: d.source || "", sources: pickArr(d, "sources") };
}
async function chordLoad() {
  const m = S.cur; if (!m) return;
  const id = m.id; Object.assign(CH, { id, d: null, err: null, midi: null, mBusy: false, loading: false });
  if (!x2Has("chords") || !m.has_audio) return chordRender();
  CH.loading = true; chordRender();
  let d = null, err = null;
  try { d = await x2Get("chords", { song: id }); } catch (e) { err = e.message; }
  if (CH.id !== id) return;
  Object.assign(CH, { d, err, loading: false }); if (S.cur && S.cur.id === id) chordRender();
}
function chordShow() { const m = S.cur; if (!$("#chordCard")) return; if (!m) { $("#chordCard").innerHTML = card2("Chords", "", "piano") + `<p class="muted small">Select a song.</p>`; return; } if (CH.id !== m.id) chordLoad(); else chordRender(); }
function chordRender() {
  const card = $("#chordCard"), m = S.cur; if (!card || !m) return;
  const why = x2Why("chords");
  const intro = "The chords heard in the recording, on a timeline, with their Roman numerals in the song's key. Chords borrowed from another mode are marked.";
  if (why) { card.innerHTML = card2("Chords", "heard in the recording", "piano") + offBody(intro, why); return; }
  if (!m.has_audio) { card.innerHTML = card2("Chords", "", "piano") + `<p class="muted small">Render this score first: the chords are read from the recording.</p>`; return; }
  const d = chNorm(CH.d);
  const midiWhy = x2Has("midi") || x2Has("midiGet") || x2Has("midiJob") ? null : x2Why("midi");
  const midi = `<div class="stack">MIDI parts<div class="chips" id="midiParts">${[["melody", "Melody"], ["lead", "Lead"], ["chords", "Chords"], ["bass", "Bass"], ["drums", "Drums"]].map(([k, l]) => `<button type="button" class="chip${CH.parts.includes(k) ? " on" : ""}" data-k="${k}" aria-pressed="${CH.parts.includes(k)}">${l}</button>`).join("")}</div></div>
    <div class="lab-go"><button class="btn tonal small" id="midiGo" ${labAct(midiWhy || (!CH.parts.length ? "Pick at least one part." : null) || (CH.mBusy ? "Exporting…" : null), x2Has("midiJob") ? x2Kind("midiJob") : "")}><span class="ms">piano</span>${CH.mBusy ? "Exporting…" : "Export MIDI"}</button><span class="muted">From the recording, one track per part.</span></div>
    ${CH.midi ? `<div class="file-list">${CH.midi.map(f => `<div class="frow"><span class="ms">piano</span><span class="nm">${esc(f.name)}</span><a href="${esc(withQ(f.url, "download=1"))}" download><span class="ms">download</span>MIDI</a></div>`).join("")}</div>` : ""}${labStrip(x2Kind("midiJob"), m.id)}`;
  if (CH.loading && !d) { card.innerHTML = card2("Chords", "", "piano") + `<div class="lab-loading"><span class="ms">progress_activity</span>Reading the chords…</div>`; return; }
  if (!d || !d.list.length) {
    const jw = x2Has("chordsJob") ? null : "x";
    card.innerHTML = card2("Chords", "heard in the recording", "piano") + `<p class="muted small">${intro}</p>${CH.err && !needsRun(CH.err) ? labErr(CH.err) : CH.err ? `<div class="muted small">${esc(CH.err)}</div>` : ""}${!jw ? `<button class="btn tonal small" id="chRun" ${labAct(null, x2Kind("chordsJob"))}><span class="ms">auto_awesome</span>Read the chords</button>${labStrip(x2Kind("chordsJob"), m.id)}` : ""}<hr>${midi}`;
    return labTick();
  }
  const dur = m.duration || d.list[d.list.length - 1].t1, nB = d.list.filter(c => c.borrowed).length;
  card.innerHTML = `<div class="label-row"><b><span class="ms ic">piano</span>Chords</b><span class="hint">${d.key ? "in " + esc(d.key) + " · " : ""}${d.list.length} changes${nB ? ` · ${nB} outside the key` : ""}${d.source ? " · from the " + esc(d.source === "transcribed" ? "transcription" : d.source) : ""}</span></div>
    ${d.summary ? `<div class="ch-sum mono">${esc(d.summary)}</div>` : ""}
    <div class="ch-tl" id="chTl" role="group" aria-label="Chord timeline: click a chord to hear it in the song">${d.list.map((c, i) => `<button class="ch${c.borrowed ? " bor" : ""}" data-i="${i}" data-seek="${c.t0}" style="flex:${Math.max(0.6, c.t1 - c.t0).toFixed(2)} 0 ${Math.max(34, (c.t1 - c.t0) * 9).toFixed(0)}px" title="${esc(c.name)}${c.roman ? " · " + esc(c.roman) : ""} · ${fmt(c.t0)}${c.borrowed ? " · " + esc(c.kind || "borrowed") + (c.from ? ": " + esc(c.from) : "") : ""}${c.fn ? " · " + esc(c.fn) : ""}"><b>${esc(c.name)}</b><small>${esc(c.roman || "")}</small></button>`).join("")}</div>
    <div class="ch-legend"><span><i class="sw"></i>diatonic</span><span><i class="sw bor"></i>borrowed or secondary</span><span class="grow"></span><span class="mono muted" id="chNow"></span></div>
    ${d.prog.length ? `<div class="stack">Loops<div class="chips">${d.prog.slice(0, 5).map(p => `<span class="chip static">${esc(p)}</span>`).join("")}</div></div>` : ""}
    ${d.notes.length ? `<ul class="plan-notes">${d.notes.slice(0, 3).map(n => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}<hr>${midi}`;
  void dur; chordTick(); labTick();
}
function chordTick() {
  const d = chNorm(CH.d); if (!d || !$("#chTl")) return;
  const t = audio.currentTime || 0, i = d.list.findIndex(c => t >= c.t0 && t < c.t1);
  if (i === CH.cur) return; CH.cur = i;
  $$("#chTl .ch").forEach(b => b.classList.toggle("now", Number(b.dataset.i) === i));
  const b = $(`#chTl .ch[data-i="${i}"]`); if (b && !audio.paused) { const tl = $("#chTl"); if (b.offsetLeft < tl.scrollLeft || b.offsetLeft + b.offsetWidth > tl.scrollLeft + tl.clientWidth) tl.scrollLeft = b.offsetLeft - tl.clientWidth / 3; }
  const now = $("#chNow"); if (now) now.textContent = i >= 0 ? `now ${d.list[i].name}${d.list[i].roman ? " · " + d.list[i].roman : ""}` : "";
}
$("#chordCard").addEventListener("click", async e => {
  const t = e.target, m = S.cur; if (!m) return;
  const sk = t.closest("[data-seek]"); if (sk) { seek(Number(sk.dataset.seek)); if (audio.paused) togglePlay(); return; }
  const p = t.closest("#midiParts .chip"); if (p) { const k = p.dataset.k; CH.parts = CH.parts.includes(k) ? CH.parts.filter(x => x !== k) : CH.parts.concat(k); store.midiParts = CH.parts; save(); return chordRender(); }
  if (t.closest("#chRun")) return x2Run("chordsJob", { song: m.id }, "Chords · " + m.title);
  if (t.closest("#midiGo")) {
    if (x2Has("midiJob") && !x2Has("midi") && !x2Has("midiGet")) return x2Run("midiJob", { song: m.id, parts: CH.parts }, "MIDI · " + m.title);
    CH.mBusy = true; chordRender();
    try { const r = x2Has("midiGet") ? await x2Get("midiGet", { song: m.id, tracks: CH.parts.join(",") }) : await x2Post("midi", { song: m.id, tracks: CH.parts }); const files = midiFiles(r, m.id); if (CH.id === m.id) CH.midi = files; if (files.length === 1) dl(files[0].url); toast(`MIDI ready: ${files.length} file${files.length === 1 ? "" : "s"}`, null, null, { icon: "piano" }); }
    catch (err) { toast("Could not export MIDI: " + err.message, null, null, { icon: "error" }); }
    if (CH.id === m.id) CH.mBusy = false; chordRender();
  }
});
function midiFiles(r, id) {
  if (!isObj(r)) return [];
  const f = pickArr(r, "files", "midis", "parts").map(x => (isObj(x) ? { name: x.name || x.part || x.file || "midi", url: x.url || (x.file ? `/files/songs/${id}/${x.file}` : "") } : { name: String(x).split("/").pop(), url: String(x).startsWith("/") ? x : `/files/songs/${id}/${x}` })).filter(x => x.url);
  if (r.url) f.unshift({ name: r.name || r.file || String(r.url).split("/").pop().split("?")[0], url: r.url });
  else if (r.file && !f.length) f.push({ name: r.file, url: `/files/songs/${id}/${r.file}` });
  return f;
}
LAB.done.midi = null;

// ================================================================== GROOVE VIEW · taal lens
const TL2 = { id: null, d: null, err: null, loading: false, playing: false };
function tlNorm(d) {
  if (!isObj(d)) return null;
  const t = isObj(d.taal) ? d.taal : isObj(d.best) ? d.best : d;
  const beats = pickNum(t, "beats", "matras", "n", "length") || (Array.isArray(t.bols) ? t.bols.length : null);
  if (!beats) return null;
  let vib = pickArr(t, "vibhag", "vibhags", "divisions", "groups").map(Number).filter(isNum);
  if (!vib.length) vib = [beats];
  const cyc0 = pickArr(d, "cycle").filter(isObj);
  const bols = (cyc0.length ? cyc0.map(c => c.bol || "") : pickArr(t, "bols", "theka").map(b => (isObj(b) ? b.bol || b.text || "" : String(b))));
  const marks = pickArr(t, "marks", "clap_pattern", "tali_khali").map(String);
  const beatMarks = cyc0.length ? cyc0.map(c => (c.mark == null ? "" : String(c.mark))) : null;
  const khaliIdx = new Set(pickArr(t, "khali", "khali_beats").map(Number));
  const cyc = pickNum(d, "cycle_sec") || pickNum(t, "cycle_seconds", "cycle_s", "cycle") || (pickNum(d, "bpm", "tempo") ? beats * 60 / pickNum(d, "bpm", "tempo") : null) || (pickNum(t, "bpm") ? beats * 60 / t.bpm : null);
  return { name: t.name || t.taal || t.slug || "", beats, vib, bols, marks, beatMarks, khaliIdx, western: t.western || "", sams: pickArr(d, "sams"), source: d.source || "", evidence: asList(d.evidence), sam: pickNum(t, "sam", "sam_t", "first_sam", "offset") ?? pickNum(d, "sam", "first_sam") ?? 0, cyc,
    cands: pickArr(d, "candidates", "top", "alternatives").filter(isObj).map(c => ({ name: c.name || c.taal || c.slug, score: c.score ?? c.confidence, beats: c.beats || c.matras })),
    conf: isNum(d.score) ? d.score : d.confidence ?? t.confidence ?? t.score, confWord: typeof d.confidence === "string" ? d.confidence : "", notes: asList(d.notes || d.note || t.note), family: t.family || t.region || "" };
}
async function taalShow(force) {
  const box = $("#grooveView"), m = S.cur; if (!box || !m || !m.has_audio) return;
  const anchor = $("#gtCard"); let card = $("#taalCard");
  if (!card) { card = document.createElement("section"); card.className = "lab-card taal-card"; card.id = "taalCard"; if (anchor) anchor.after(card); else if (box.querySelector(".lab-empty")) return; else box.appendChild(card); }
  if (TL2.id !== m.id || force) {
    taalStop(); Object.assign(TL2, { id: m.id, d: null, err: null, loading: false });
    if (x2Has("taal")) {
      TL2.loading = true; taalRender(); let d = null, err = null;
      try { d = await x2Get("taal", { song: m.id }); } catch (e) { err = e.message; }
      if (TL2.id !== m.id) return;
      Object.assign(TL2, { d, err, loading: false }); if (!S.cur || S.cur.id !== m.id) return;
    }
  }
  taalRender();
}
function taalRender() {
  const card = $("#taalCard"), m = S.cur; if (!card || !m) return;
  const why = x2Why("taal"), intro = "Finds the rhythm cycle in the drums — teentaal, keherwa, dadra, rupak, bhangra chaal and more — and draws it as a wheel of bols with the sam (the strong first beat) marked. It turns as the song plays.";
  if (why) { card.innerHTML = labEmpty("cyclone", "Taal lens", intro, labOff(why)); return; }
  if (TL2.loading && !TL2.d) { card.innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Finding the cycle…</div>`; return; }
  const d = tlNorm(TL2.d);
  if (!d) { card.innerHTML = labEmpty("cyclone", "Taal lens", intro, (TL2.err && !needsRun(TL2.err) ? labErr(TL2.err) : "") + (isObj(TL2.d) && TL2.d.note ? `<div class="muted small">${esc(TL2.d.note)}</div>` : "") + (x2Has("taalJob") ? `<button class="btn filled small" id="tlRun" ${labAct(null, x2Kind("taalJob"))}><span class="ms">auto_awesome</span>${isObj(TL2.d) && TL2.d.note ? "Listen again" : "Find the taal"}</button>` : `<div class="muted small">No cycle was found in this song's drums.</div>`)) + (x2Has("taalJob") ? labStrip(x2Kind("taalJob"), m.id) : ""); return labTick(); }
  card.innerHTML = `<div class="lab-h"><b>Taal lens</b><span class="muted">${d.beats} matras${d.vib.length > 1 ? " · " + d.vib.join("+") : ""}${d.cyc ? " · cycle " + d.cyc.toFixed(1) + " s" : ""}</span><span class="grow"></span>${isNum(d.conf) ? `<span class="tagx" title="${esc(d.confWord ? d.confWord + " confidence" : "")}">${Math.round(to100(d.conf))}/100${d.confWord ? " · " + esc(d.confWord) : ""}</span>` : ""}</div>
    <div class="tl-wrap"><svg class="tl-wheel" id="tlWheel" viewBox="-130 -130 260 260" role="img" aria-label="${esc(d.name)}: a cycle of ${d.beats} beats"></svg>
      <div class="tl-side"><div class="tl-name">${esc(d.name || "Cycle")}</div>${d.family || d.western ? `<div class="muted small">${esc([d.family, d.western].filter(Boolean).join(" · "))}</div>` : ""}
        ${d.bols.length ? `<div class="tl-bols mono">${d.vib.reduce((acc, n, gi) => { const s = acc.i; acc.h += `<span class="vg">${d.bols.slice(s, s + n).map((b, k) => `<i data-b="${s + k}">${esc(b)}</i>`).join(" ")}</span>${gi < d.vib.length - 1 ? '<span class="bar">|</span>' : ""}`; acc.i += n; return acc; }, { h: "", i: 0 }).h}</div>` : ""}
        <div class="tool-row"><button class="tbtn" id="tlPlay" aria-pressed="${TL2.playing}"><span class="ms">${TL2.playing ? "stop" : "play_arrow"}</span>${TL2.playing ? "Stop" : "Play the theka"}</button><button class="text-btn" id="tlSong" title="Play the song and watch the cycle turn"><span class="ms">sync</span>Follow the song</button></div>
        ${d.cands.length > 1 ? `<div class="stack">Also possible<div class="chips">${d.cands.slice(1, 5).map(c => `<span class="chip static" title="${isNum(c.score) ? pct(c.score) : ""}">${esc(c.name)}${c.beats ? " · " + c.beats : ""}</span>`).join("")}</div></div>` : ""}
        ${d.evidence.length ? `<ul class="rg-ev">${d.evidence.slice(0, 4).map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
        ${d.notes.filter(n => n !== d.western && n !== d.family).length ? `<div class="muted small">${d.notes.filter(n => n !== d.western && n !== d.family).map(esc).join(" ")}</div>` : ""}
        ${x2Has("taalJob") ? `<div><button class="text-btn" id="tlRun" ${labAct(null, x2Kind("taalJob"))}><span class="ms">refresh</span>Listen again</button></div>` : ""}</div></div>${x2Has("taalJob") ? labStrip(x2Kind("taalJob"), m.id) : ""}`;
  taalWheel(d); taalTick(true);
}
function taalWheel(d) {
  const svg = $("#tlWheel"); if (!svg) return;
  const N = d.beats, R = 92, ang = i => (i / N) * Math.PI * 2 - Math.PI / 2;
  let starts = [0]; d.vib.slice(0, -1).forEach(n => starts.push(starts[starts.length - 1] + n));
  const mark = i => { if (d.beatMarks) return d.beatMarks[i] || ""; const gi = starts.indexOf(i); if (gi < 0) return ""; const mk = d.marks[gi]; if (mk) return mk; if (gi === 0) return "X"; if (d.khaliIdx.has(i) || d.khaliIdx.has(i + 1)) return "0"; return String(gi + 1); };
  let s = `<circle r="${R}" class="tl-ring"/>`;
  starts.forEach((i, gi) => { const a0 = ang(i), a1 = ang(i + d.vib[gi]), large = d.vib[gi] / N > 0.5 ? 1 : 0; if (gi % 2) s += `<path d="M ${(Math.cos(a0) * (R + 14)).toFixed(1)} ${(Math.sin(a0) * (R + 14)).toFixed(1)} A ${R + 14} ${R + 14} 0 ${large} 1 ${(Math.cos(a1) * (R + 14)).toFixed(1)} ${(Math.sin(a1) * (R + 14)).toFixed(1)}" class="tl-vib"/>`;
    s += `<line x1="${(Math.cos(a0) * (R - 12)).toFixed(1)}" y1="${(Math.sin(a0) * (R - 12)).toFixed(1)}" x2="${(Math.cos(a0) * (R + 20)).toFixed(1)}" y2="${(Math.sin(a0) * (R + 20)).toFixed(1)}" class="tl-div"/>`; });
  for (let i = 0; i < N; i++) {
    const a = ang(i), x = Math.cos(a) * R, y = Math.sin(a) * R, mk = mark(i), sam = i === 0, kh = mk === "0";
    s += `<g class="tl-beat${sam ? " sam" : ""}${kh ? " khali" : ""}" data-i="${i}"><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${sam ? 9 : 6.5}"/>${mk ? `<text x="${(Math.cos(a) * (R - 24)).toFixed(1)}" y="${(Math.sin(a) * (R - 24) + 4).toFixed(1)}" text-anchor="middle" class="tl-mk">${esc(mk)}</text>` : ""}
      ${d.bols[i] ? `<text x="${(Math.cos(a) * (R + 30)).toFixed(1)}" y="${(Math.sin(a) * (R + 30) + 4).toFixed(1)}" text-anchor="middle" class="tl-bol">${esc(d.bols[i])}</text>` : ""}</g>`;
  }
  s += `<line id="tlHand" x1="0" y1="0" x2="0" y2="${-R + 12}" class="tl-hand"/><circle r="5" class="tl-hub"/>`;
  svg.innerHTML = s;
}
// the hand follows the song (or the theka being played); the current matra lights up
function taalTick(force) {
  const d = tlNorm(TL2.d), hand = $("#tlHand"); if (!d || !hand) return;
  let f = null;
  if (TL2.playing && SEQ.run && SEQ.run.cur != null) f = (SEQ.run.cur + 0.5) / d.beats;
  else if (d.cyc && (!audio.paused || force)) f = (((audio.currentTime || 0) - d.sam) / d.cyc) % 1;
  if (f == null) return; if (f < 0) f += 1;
  hand.setAttribute("transform", `rotate(${(f * 360).toFixed(1)})`);
  const i = Math.floor(f * d.beats) % d.beats;
  if (TL2.lit !== i) { TL2.lit = i; $$("#tlWheel .tl-beat").forEach(g => g.classList.toggle("now", Number(g.dataset.i) === i)); $$("#taalCard .tl-bols i").forEach(b => b.classList.toggle("now", Number(b.dataset.b) === i)); }
}
// the theka on the built-in drum voices: dha/dhin/ghe on the low drum, na/ta/tin/ti on the high one, ke/kat on the rim
function taalPlay() {
  const d = tlNorm(TL2.d); if (!d) return;
  const N = d.beats, bols = d.bols.length === N ? d.bols : Array.from({ length: N }, (_, i) => (i === 0 ? "dha" : "ta"));
  const row = (piece, test) => ({ piece: { name: piece }, steps: bols.map((b, i) => (test(String(b).toLowerCase()) ? (i === 0 ? 1 : 0.75) : 0)) });
  const low = b => /^(dha|dhin|dhi|ghe|ge|dhe|dhaa|dham|dhet)/.test(b), high = b => /(na|ta|tin|ti|ra|te|tun|dhin|dha|thun)/.test(b), rim = b => /(ke|kat|ka|kit|tak)/.test(b);
  const bpm = d.cyc ? 60 / (d.cyc / N) : 120;
  TL2.playing = true;
  seqStart({ bpm, swing: 0.5, steps: N, spb: 1, rows: [row("tabla_lo dagga", low), row("tabla_hi conga_hi", high), row("rim", rim)], onStep: () => taalTick(), onStop: () => { TL2.playing = false; const b = $("#tlPlay"); if (b) { b.setAttribute("aria-pressed", "false"); b.innerHTML = `<span class="ms">play_arrow</span>Play the theka`; } } });
  const b = $("#tlPlay"); if (b) { b.setAttribute("aria-pressed", "true"); b.innerHTML = `<span class="ms">stop</span>Stop`; }
}
function taalStop() { if (TL2.playing) seqStop(); TL2.playing = false; }
$("#grooveView").addEventListener("click", e => {
  const t = e.target; if (!t.closest("#taalCard")) return;
  if (t.closest("#tlPlay")) return TL2.playing ? taalStop() : taalPlay();
  if (t.closest("#tlSong")) { taalStop(); if (audio.paused) togglePlay(); }
  if (t.closest("#tlRun") && S.cur) return x2Run("taalJob", { song: S.cur.id }, "Taal · " + S.cur.title);
});

// ================================================================== SOUNDS LIKE · song header + library map
const SIM = { id: null, d: null, err: null, loading: false, map: null, mErr: null };
function simNorm(d) {
  if (!isObj(d)) return null;
  const list = pickArr(d, "similar", "results", "neighbours", "neighbors", "songs").filter(isObj).map(x => ({ id: x.id || x.song, score: x.score ?? x.similarity ?? (isNum(x.distance) ? 1 - x.distance : null), why: x.why || x.parts || x.reasons || null, reason: x.reason || "", title: x.title || "", rel: x.relation || "", dup: !!(x.duplicate || x.near_duplicate) })).filter(x => x.id && x.id !== (S.cur || {}).id && songById(x.id));
  const dupRaw = d.duplicate || d.near_duplicate || d.duplicates;
  const dups = (Array.isArray(dupRaw) ? dupRaw : dupRaw ? [dupRaw] : []).map(x => (isObj(x) ? { id: x.id || x.song, score: x.score ?? x.similarity } : { id: String(x) })).filter(x => x.id && songById(x.id));
  list.forEach(x => { if (x.dup && !dups.some(y => y.id === x.id)) dups.push({ id: x.id, score: x.score }); });
  // a remix / master / tuned version of the same song is expected to sound the same: only other songs are warned about
  const rel = new Map(list.map(x => [x.id, x.rel]));
  dups.forEach(x => { x.version = rel.get(x.id) === "version"; });
  return { list, dups: dups.filter(x => !x.version), versionDups: dups.filter(x => x.version), note: asList(d.notes || d.note), missing: isNum(d.missing) ? d.missing : Array.isArray(d.missing) ? d.missing.length : 0, indexed: d.indexed };
}
async function simHead(same) {
  const btn = $("#simBtn"), m = S.cur; if (!btn) return;
  btn.hidden = !m || !m.has_audio || !x2Has("similar");
  if (btn.hidden) { $("#simPop").hidden = true; return; }
  if (SIM.id === m.id && same !== false) return simBadge();
  SIM.id = m.id; SIM.d = null; SIM.err = null; SIM.loading = true; simBadge();
  let d = null, err = null;
  try { d = await x2Get("similar", { song: m.id, n: 8 }); } catch (e) { err = e.message; }
  if (SIM.id !== m.id) return;
  Object.assign(SIM, { d, err, loading: false }); simBadge(); if (!$("#simPop").hidden) simPop();
}
function simBadge() {
  const btn = $("#simBtn"), d = simNorm(SIM.d); if (!btn) return;
  const dup = d && d.dups[0], ds = dup && songById(dup.id);
  btn.classList.toggle("dup", !!dup);
  btn.querySelector(".ms").textContent = dup ? "warning" : "join_inner";
  btn.querySelector(".lbl").textContent = dup ? "Near-duplicate" : "Sounds like";
  btn.title = dup ? `Sounds almost the same as “${ds ? ds.title : dup.id}”${isNum(dup.score) ? ` (${pct(dup.score)})` : ""}` : "Songs in your library that sound like this one";
}
function simPop() {
  const pop = $("#simPop"), m = S.cur; if (!pop || !m) return;
  const d = simNorm(SIM.d);
  const why = w => (isObj(w) ? Object.entries(w).filter(([, v]) => isNum(v) || typeof v === "string").slice(0, 4).map(([k, v]) => `<span class="tagx" title="${esc(words(k))}">${esc(words(k))}${isNum(v) ? " " + Math.round(to100(v)) : ""}</span>`).join("") : asList(w).slice(0, 4).map(x => `<span class="tagx">${esc(x)}</span>`).join(""));
  pop.innerHTML = `<div class="sim-h"><b>Sounds like</b><span class="muted">tempo, key, timbre, mood, groove</span></div>
    ${d && d.dups.length ? `<div class="banner warn sim-dup"><span class="ms">content_copy</span><div><b>Near-duplicate.</b> ${d.dups.map(x => { const s = songById(x.id); return `<a href="#" data-open="${esc(x.id)}">${esc(s ? s.title : x.id)}</a>${isNum(x.score) ? ` (${pct(x.score)})` : ""}`; }).join(", ")} sound${d.dups.length > 1 ? "" : "s"} almost the same. Keep one, or make them more different before release.</div></div>` : ""}
    ${SIM.loading ? `<div class="lab-loading"><span class="ms">progress_activity</span>Searching the library…</div>` : SIM.err ? labErr(SIM.err) : d && d.list.length ? `<ol class="sim-list">${d.list.slice(0, 8).map(x => { const s = songById(x.id); return `<li><button class="mini" data-hear="${esc(x.id)}" aria-label="Open and play ${esc(s ? s.title : x.id)}"><span class="ms fill">play_arrow</span></button>
      <div class="sim-it"><a href="#" data-open="${esc(x.id)}"><b>${esc(s ? s.title : x.title || x.id)}</b></a>${x.reason || x.rel ? `<small class="muted">${esc([x.rel === "version" ? "a version of this song" : "", x.reason].filter(Boolean).join(" · "))}</small>` : ""}<div class="sim-why">${why(x.why)}</div></div>${isNum(x.score) ? `<span class="sim-sc">${bar(to100(x.score))}<b class="mono">${Math.round(to100(x.score))}</b></span>` : ""}</li>`; }).join("")}</ol>` : `<div class="muted small">No similar songs found${d ? "" : " yet"}.</div>`}
    ${simIndexRow(d && d.missing)}
    <div class="tool-row"><button class="text-btn" id="simMap"><span class="ms">scatter_plot</span>Library map</button></div>`;
  labTick();
}
$("#simBtn").addEventListener("click", e => { e.stopPropagation(); const pop = $("#simPop"), open = pop.hidden; $$(".menu").forEach(x => (x.hidden = true)); pop.hidden = !open; $("#simBtn").setAttribute("aria-expanded", open); if (open) simPop(); });
$("#simPop").addEventListener("click", async e => {
  e.stopPropagation();
  const o = e.target.closest("[data-open]"), h = e.target.closest("[data-hear]");
  if (o) { e.preventDefault(); $("#simPop").hidden = true; return selectSong(o.dataset.open); }
  if (h) { $("#simPop").hidden = true; return selectSong(h.dataset.hear, true); }
  if (e.target.closest("#simMap")) { $("#simPop").hidden = true; return libMapOpen(); }
  if (e.target.closest("[data-simidx]")) return simIndexRun();
});
// songs not yet in the "sounds like" index: one CPU job indexes them all (about 2 s a song)
function simIndexRow(missing) {
  if (!missing || !x2Has("simJob")) return "";
  return `<div class="sim-idx"><span class="muted small">${missing} song${missing === 1 ? " is" : "s are"} not compared yet.</span><button class="btn tonal small" data-simidx="1" ${labAct(null, x2Kind("simJob"))} data-lock-any="1"><span class="ms">manage_search</span>Index the library</button></div>${labStrip(x2Kind("simJob"), "")}`;
}
function simIndexRun() { return x2Run("simJob", {}, "Index the library for Sounds like"); }
function simWire() { const k = x2Kind("simJob"); if (k && x2Has("simJob") && !LAB.done[k]) { LAB.done[k] = () => { SIM.id = null; simHead(false); if ($("#libMap").open) libMapOpen(); }; LAB.done[k].own = true; } }
const _cc4 = lab2CapsChanged; lab2CapsChanged = function () { _cc4(); simWire(); };
// ---- library map
function mapNorm(d) {
  if (!isObj(d)) return null;
  const pts = pickArr(d, "points", "songs", "map", "items").filter(isObj).map(p => ({ id: p.id || p.song, x: p.x ?? (Array.isArray(p.xy) ? p.xy[0] : null), y: p.y ?? (Array.isArray(p.xy) ? p.xy[1] : null), c: p.cluster ?? p.group ?? p.project ?? null, label: [p.project, p.bpm ? Math.round(p.bpm) + " BPM" : "", p.key].filter(Boolean).join(" · ") })).filter(p => p.id && isNum(p.x) && isNum(p.y));
  for (let i = pts.length - 1; i >= 0; i--) if (!pts[i].id || !songById(pts[i].id)) pts.splice(i, 1);     // deleted since the map was made
  const clusters = pickArr(d, "clusters", "groups").filter(isObj);
  const missing = isNum(d.missing) ? d.missing : Array.isArray(d.missing) ? d.missing.length : 0;
  return pts.length ? { pts, clusters, missing, axes: d.axes || null, edges: pickArr(d, "edges", "links").filter(Array.isArray) } : missing ? { pts: [], clusters: [], missing } : null;
}
async function libMapOpen() {
  const dlg = $("#libMap"); if (!dlg.open) dlg.showModal();
  const why = x2Why("libmap");
  if (why) { $("#libMapBody").innerHTML = labEmpty("scatter_plot", "Library map", "Every song placed by how it sounds — tempo, key, timbre, mood and groove — so songs that sound alike sit together.", labOff(why) + labAbout("insight")); return; }
  $("#libMapBody").innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Placing your songs…</div>`;
  try { SIM.map = await x2Get("libmap", {}); SIM.mErr = null; } catch (e) { SIM.map = null; SIM.mErr = e.message; }
  libMapRender();
}
function libMapRender() {
  const body = $("#libMapBody"); if (!body || !$("#libMap").open) return;
  if (SIM.mErr) { body.innerHTML = labErr("Could not draw the map: " + SIM.mErr); return; }
  const d = mapNorm(SIM.map); if (!d || d.pts.length < 3) { body.innerHTML = labEmpty("scatter_plot", "Nothing to place yet", "Songs appear here once they have been compared: index the library and they are placed by how they sound.", simIndexRow((d && d.missing) || 1)); return labTick(); }
  const xs = d.pts.map(p => p.x), ys = d.pts.map(p => p.y), x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const W = 900, H = 560, P = 28, X = v => P + (v - x0) / Math.max(1e-9, x1 - x0) * (W - 2 * P), Y = v => H - P - (v - y0) / Math.max(1e-9, y1 - y0) * (H - 2 * P);
  const cmap = new Map(), cur = S.cur && S.cur.id, near = new Set((simNorm(SIM.d) || { list: [] }).list.slice(0, 5).map(x => x.id));
  const cp = d.pts.find(p => p.id === cur);
  let s = `<rect x="0" y="0" width="${W}" height="${H}" rx="12" class="lm-bg"/>`;
  if (cp) d.pts.filter(p => near.has(p.id)).forEach(p => (s += `<line x1="${X(cp.x)}" y1="${Y(cp.y)}" x2="${X(p.x)}" y2="${Y(p.y)}" class="lm-edge"/>`));
  d.pts.forEach(p => { const song = songById(p.id), col = p.c != null ? secCol(String(p.c), cmap) : "var(--muted)", me = p.id === cur;
    s += `<g class="lm-pt${me ? " me" : ""}${near.has(p.id) ? " near" : ""}" data-id="${esc(p.id)}" tabindex="0" role="button" aria-label="${esc(song ? song.title : p.id)}"><circle cx="${X(p.x).toFixed(1)}" cy="${Y(p.y).toFixed(1)}" r="${me ? 9 : 6}" style="--c:${col}"/>${me || near.has(p.id) ? `<text x="${(X(p.x) + 11).toFixed(1)}" y="${(Y(p.y) + 4).toFixed(1)}">${esc((song ? song.title : p.id).slice(0, 26))}</text>` : ""}<title>${esc(song ? song.title : p.id)}${p.label ? " · " + esc(p.label) : ""}</title></g>`; });
  body.innerHTML = `<svg class="libmap" viewBox="0 0 ${W} ${H}" role="img" aria-label="Library map">${s}</svg>
    <div class="lm-legend">${d.clusters.length ? d.clusters.slice(0, 8).map((c, i) => `<span><i style="background:${secCol(String(c.id ?? c.cluster ?? i), cmap)}"></i>${esc(c.name || c.label || "group " + (i + 1))}</span>`).join("") : [...cmap.entries()].slice(0, 8).map(([k, c]) => `<span><i style="background:${c}"></i>${esc(k)}</span>`).join("")}<span class="grow"></span><span class="muted">${d.pts.length} songs · click one to open it</span></div>${simIndexRow(d.missing)}`;
  labTick();
}
$("#libMapBody").addEventListener("click", e => { if (e.target.closest("[data-simidx]")) return simIndexRun(); const g = e.target.closest(".lm-pt"); if (g) { $("#libMap").close(); selectSong(g.dataset.id); } });
$("#libMapBody").addEventListener("keydown", e => { const g = e.target.closest(".lm-pt"); if (g && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); $("#libMap").close(); selectSong(g.dataset.id); } });
$("#mapBtn").addEventListener("click", libMapOpen);
function libMapSongs() { if ($("#libMap").open) libMapRender(); }
