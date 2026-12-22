/* OffBeat — arrangement view: overview, ruler, sections, waveform with region selection, loop flags,
   vocal presence, synced lyrics, stem lanes with a Web Audio monitor mixer, karaoke list and the QC card. */
"use strict";

// ------------------------------------------------------------------ view geometry
let laneWidth = 0;      // reading it on every frame would force a layout: the ResizeObserver below clears it
const laneW = () => laneWidth || (laneWidth = $("#waveLane").clientWidth) || 1;
const songDur = () => curDur() || (S.cur && S.cur.duration) || 1;
const tx = t => (t - S.view.t0) / S.view.dur * laneW();
const xt = x => S.view.t0 + x / laneW() * S.view.dur;
function clampView() {
  const D = songDur();
  S.view.dur = Math.max(Math.min(D, 2), Math.min(D, S.view.dur || D));
  S.view.t0 = Math.max(0, Math.min(D - S.view.dur, S.view.t0 || 0));
}
function zoomBy(f, center) {
  const D = songDur(), c = center != null ? center : (audio.paused ? S.view.t0 + S.view.dur / 2 : audio.currentTime);
  const nd = Math.max(Math.min(D, 2), Math.min(D, S.view.dur / f));
  const rel = (c - S.view.t0) / S.view.dur;
  S.view.dur = nd; S.view.t0 = c - rel * nd; clampView(); drawAll();
}
const zoomFit = () => { S.view = { t0: 0, dur: songDur() }; drawAll(); };
$("#zoomInBtn").onclick = () => zoomBy(2);
$("#zoomOutBtn").onclick = () => zoomBy(.5);
$("#zoomFitBtn").onclick = zoomFit;
function syncToggles() {
  $("#snapBtn").setAttribute("aria-pressed", !!store.snap); $("#followBtn").setAttribute("aria-pressed", !!store.follow);
  $("#loopBtn").setAttribute("aria-pressed", !!S.loop); $("#loopBtn").classList.toggle("on", !!S.loop);
}
$("#snapBtn").onclick = () => { store.snap = !store.snap; save(); syncToggles(); };
$("#followBtn").onclick = () => { store.follow = !store.follow; save(); syncToggles(); };
function toggleLoop() {
  if (!S.region) { S.loop = false; toast("Drag on the waveform to select a region to loop"); }
  else { S.loop = !S.loop; if (S.loop && (audio.currentTime < S.region[0] || audio.currentTime > S.region[1])) seek(S.region[0]); }
  syncToggles(); renderRegion();
}
$("#loopBtn").onclick = toggleLoop;

const cssv = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
function prepCanvas(c) {
  const w = c.clientWidth, h = c.clientHeight, dpr = devicePixelRatio || 1;
  if (!w || !h) return null;
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
  return { g, w, h };
}
function peakAt(peaks, D, a, b) {
  const n = peaks.length; let i0 = Math.floor(a / D * n), i1 = Math.ceil(b / D * n); let v = 0;
  if (i1 <= i0) i1 = i0 + 1;
  for (let i = Math.max(0, i0); i < Math.min(n, i1); i++) if (peaks[i] > v) v = peaks[i];
  return v;
}

// ------------------------------------------------------------------ drawing
function drawAll() {
  if (!S.cur || !S.cur.has_audio || $("#arrange").hidden) return;
  clampView(); drawOverview(); drawRuler(); drawWave(); drawStems(); layoutLanes(); renderRegion(); movePlayhead();
  const z = songDur() / S.view.dur; $("#zoomVal").textContent = (z < 10 ? z.toFixed(z < 2 ? 1 : 0) : Math.round(z)) + "×";
  $("#viewSpan").textContent = `${fmt(S.view.t0)}–${fmt(S.view.t0 + S.view.dur)}`;
}
function drawOverview() {
  const c = prepCanvas($("#overview")); if (!c) return;
  const { g, w, h } = c, peaks = S.peaks.get(S.cur.id) || [], D = songDur();
  g.fillStyle = cssv("--wave");
  for (let x = 0; x < w; x += 2) { const v = peaks.length ? peakAt(peaks, D, x / w * D, (x + 2) / w * D) : 0.05; const bh = Math.max(1, v * (h - 6)); g.fillRect(x, (h - bh) / 2, 1.5, bh); }
  (S.qc && S.qc.loops || []).forEach(l => { g.fillStyle = cssv("--bad"); g.globalAlpha = .7; g.fillRect(l.t0 / D * w, h - 3, Math.max(2, (l.t1 - l.t0) / D * w), 3); g.globalAlpha = 1; });
  if (S.region) { g.fillStyle = cssv("--text"); g.globalAlpha = .18; g.fillRect(S.region[0] / D * w, 0, (S.region[1] - S.region[0]) / D * w, h); g.globalAlpha = 1; }
  const vb = $("#viewBox"); const full = S.view.dur >= D - 0.01;
  vb.hidden = full; vb.style.left = (S.view.t0 / D * w) + "px"; vb.style.width = Math.max(4, S.view.dur / D * w) + "px";
  g.fillStyle = cssv("--accent"); g.fillRect((audio.currentTime || 0) / D * w, 0, 1.5, h);
}
function drawRuler() {
  const c = prepCanvas($("#ruler")); if (!c) return;
  const { g, w, h } = c, v = S.view;
  const pxPerS = w / v.dur, steps = [0.5, 1, 2, 5, 10, 15, 30, 60, 120];
  const step = steps.find(s => s * pxPerS >= 64) || 120, minor = step / (step >= 10 ? 5 : step >= 2 ? 4 : 5);
  g.fillStyle = cssv("--faint"); g.font = `10px ${cssv("--mono")}`; g.textBaseline = "top";
  for (let t = Math.ceil(v.t0 / minor) * minor; t <= v.t0 + v.dur; t += minor) {
    const x = Math.round(tx(t)) + .5, major = Math.abs(t / step - Math.round(t / step)) < 1e-6;
    g.fillRect(x, major ? h - 9 : h - 4, 1, major ? 9 : 4);
    if (major) g.fillText(step < 1 ? fmtT(t) : fmt(t), x + 3, 3);
  }
  g.fillStyle = cssv("--line"); g.fillRect(0, h - 1, w, 1);
}
let lastWaveDraw = 0, lastWaveX = -1;
function drawWave() {
  const c = prepCanvas($("#wave")); if (!c) return;
  lastWaveDraw = performance.now(); lastWaveX = Math.floor(tx(audio.currentTime || 0));
  const { g, w, h } = c, peaks = S.peaks.get(S.cur.id), D = songDur(), now = audio.currentTime || 0;
  const cWave = cssv("--wave"), cPlayed = cssv("--wave-played"), cSel = cssv("--wave-sel");
  g.fillStyle = cssv("--line"); g.fillRect(0, Math.round(h / 2), w, 1);
  const r = S.region, mid = h / 2, t0 = xt(0), dt = xt(1) - t0;      // read the lane width once, not per pixel
  for (let x = 0; x < w; x++) {
    const a = t0 + x * dt, b = a + dt;
    let v = peaks && peaks.length ? peakAt(peaks, D, a, b) : 0.04 + 0.03 * Math.sin(x * .2);
    v = Math.pow(Math.min(1, v), .85);
    const bh = Math.max(1, v * (h - 10));
    g.fillStyle = r && a >= r[0] && a <= r[1] ? cSel : a < now ? cPlayed : cWave;
    g.fillRect(x, mid - bh / 2, 1, bh);
  }
}
function drawStems() {
  $$("#stemRows .r-stem").forEach(row => {
    const st = S.stems.find(s => s.name === row.dataset.name); if (!st) return;
    const c = prepCanvas(row.querySelector("canvas")); if (!c) return;
    const { g, w, h } = c, D = songDur(), pk = st.peaks || [], t0 = xt(0), dt = xt(1) - t0;
    const ch = chan(st.name), audible = chanGain(ch) > 0;
    g.fillStyle = cssv(audible ? "--wave-played" : "--wave"); g.globalAlpha = audible ? .8 : .5;
    for (let x = 0; x < w; x += 1) { const v = pk.length ? peakAt(pk, D, t0 + x * dt, t0 + (x + 1) * dt) : 0; const bh = Math.max(.5, Math.min(1, v) * (h - 6)); g.fillRect(x, (h - bh) / 2, 1, bh); }
    g.globalAlpha = 1;
  });
}

// ------------------------------------------------------------------ DOM lanes
function sectionSpans() {
  const m = S.cur, D = songDur();
  const secs = (m.sections || []).filter(s => s.t < D).slice().sort((a, b) => a.t - b.t);
  return secs.map((s, i) => ({ name: s.name, t0: s.t, t1: i + 1 < secs.length ? secs[i + 1].t : D }));
}
function lyricSpans() {
  const lines = (S.qc && S.qc.lines) || [];
  const D = songDur(), secs = sectionSpans();
  return lines.filter(l => l.t != null).map((l, i, a) => {
    let t1 = i + 1 < a.length ? a[i + 1].t : D;
    const sec = secs.find(s => l.t >= s.t0 && l.t < s.t1); if (sec && t1 > sec.t1 && sec.t1 > l.t) t1 = sec.t1;
    return Object.assign({}, l, { t0: l.t, t1: Math.min(t1, l.t + 12), i });
  });
}
const isSung = n => SUNG_TAGS.includes(String(n || "").toLowerCase().split(/[\s\d]/)[0]);
function layoutLanes() {
  const m = S.cur, W = laneW(), vis = (a, b) => b >= S.view.t0 && a <= S.view.t0 + S.view.dur;
  const box = (a, b) => `left:${tx(a).toFixed(1)}px;width:${Math.max(2, tx(b) - tx(a) - 2).toFixed(1)}px`;
  // sections
  const secs = sectionSpans(), eng = engineOf(m);
  let h = secs.filter(s => vis(s.t0, s.t1)).map(s => `<div class="sec ${isSung(s.name) ? "sung" : "hum"}" data-t0="${s.t0}" data-t1="${s.t1}" style="${box(s.t0, s.t1)}" title="${esc(s.name)} · ${fmt(s.t0)}–${fmt(s.t1)}${isSung(s.name) || eng !== "yue2" ? "" : " · YuE2 hums here"} — click: seek · double-click: select">${esc(s.name)}</div>`).join("");
  if (m.switch_at != null) h += `<div class="sec marker" style="left:${tx(m.switch_at)}px;width:80px">→ style B</div>`;
  if (m.from_seconds != null) h += `<div class="sec marker" style="left:${tx(m.from_seconds)}px;width:80px">new take</div>`;
  if (!secs.length) h += `<div class="lane-empty">${eng === "ace" ? "ACE-Step songs carry no score sections" : eng === "yue2" ? "No sections (direct mode)" : "No score sections"}</div>`;
  $("#secLane").innerHTML = h;
  // loops + prior region
  let lh = ((S.qc && S.qc.loops) || []).filter(l => vis(l.t0, l.t1)).map(l => `<div class="loop-span" style="${box(l.t0, l.t1)}" title="Loop: “${esc(l.phrase)}” ×${l.repeats}"><span>loop “${esc(l.phrase)}” ×${l.repeats}</span></div>`).join("");
  if (m.region && vis(m.region[0], m.region[1])) lh += `<div class="prior-region" style="${box(m.region[0], m.region[1])}"><span>${m.kind === "replace" ? "replaced" : "repainted"}</span></div>`;
  $("#loopsLayer").innerHTML = lh;
  // vocal presence
  const vs = (S.qc && S.qc.vocal_sections) || [];
  $("#vocLane").innerHTML = vs.length ? vs.filter(v => vis(v.t0, v.t1)).map(v => {
    const o = Math.max(.08, Math.min(.95, (v.db + 50) / 35));
    return `<div class="voc" style="${box(v.t0, v.t1)};opacity:${o.toFixed(2)}" title="${esc(v.name)} · vocal ${dB(v.db)} dB"></div>`;
  }).join("") : `<div class="lane-empty">${S.qc && S.qc.score != null ? "—" : "run a check to measure vocals per section"}</div>`;
  // lyrics
  const ls = lyricSpans();
  $("#lyrLaneHint").textContent = ls.length ? `${ls.length} lines` : "";
  $("#lyrLane").innerHTML = ls.length ? ls.filter(l => vis(l.t0, l.t1)).map(l => `<div class="ll ${l.estimated ? "est" : ""}" data-i="${l.i}" data-t="${l.t0}" style="${box(l.t0, l.t1)}" title="${fmtT(l.t0)} · ${esc(l.line)}${l.estimated ? " (estimated)" : ""}">${esc(l.line)}</div>`).join("")
    : `<div class="lane-empty">${(m.lyrics || "").trim() ? "No timing yet — Re-check the take to sync lyrics" : "Instrumental"}</div>`;
  S.lyrIdx = -2; highlightLyric();
}
$("#secLane").onclick = e => { const s = e.target.closest(".sec[data-t0]"); if (s) seek(Number(s.dataset.t0)); };
$("#secLane").ondblclick = e => { const s = e.target.closest(".sec[data-t0]"); if (s) { S.region = [Number(s.dataset.t0), Number(s.dataset.t1)]; renderRegion(); drawWave(); drawOverview(); } };
$("#lyrLane").onclick = e => { const l = e.target.closest(".ll"); if (l) seek(Number(l.dataset.t)); };

// ------------------------------------------------------------------ playhead, follow, lyric sync
function movePlayhead() {
  const t = audio.currentTime || 0, x = tx(t), ph = $("#playhead");
  const inView = x >= -1 && x <= laneW() + 1;
  ph.style.display = inView ? "" : "none";
  ph.style.transform = `translateX(${x.toFixed(1)}px)`;
}
function onTick() {
  if (!S.cur || !S.cur.has_audio) return;
  if ($("#arrange").hidden) return mixerDrift();      // the other views draw themselves; arrangeSong() catches up on return
  const t = audio.currentTime || 0, D = songDur();
  if (store.follow && !audio.paused && S.view.dur < D - 0.01 && (t > S.view.t0 + S.view.dur * .92 || t < S.view.t0)) {
    S.view.t0 = Math.max(0, Math.min(D - S.view.dur, t - S.view.dur * .08)); drawAll(); return;
  }
  movePlayhead();
  if (audio.paused || (performance.now() - lastWaveDraw > 90 && Math.floor(tx(t)) !== lastWaveX)) { drawWave(); drawOverview(); }
  highlightLyric();
  mixerDrift();
}
function highlightLyric() {
  const ls = lyricSpans(), t = audio.currentTime || 0;
  let idx = -1;
  for (let i = 0; i < ls.length; i++) { if (ls[i].t0 <= t + 0.05) idx = i; else break; }
  if (idx >= 0 && t > ls[idx].t1 + 1.5) idx = -1;
  if (idx === S.lyrIdx) return;
  S.lyrIdx = idx;
  $$("#lyrLane .ll.cur, #karaoke .kl.cur").forEach(e => e.classList.remove("cur"));
  if (idx < 0) return;
  const lane = $(`#lyrLane .ll[data-i="${idx}"]`); if (lane) lane.classList.add("cur");
  const k = $(`#karaoke .kl[data-i="${idx}"]`);
  if (k) {
    k.classList.add("cur");
    const box = $("#sub-lyrics");
    if (!audio.paused && box.offsetParent) { const top = k.offsetTop - box.offsetTop; if (top < box.scrollTop + 20 || top > box.scrollTop + box.clientHeight - 40) box.scrollTop = top - box.clientHeight / 3; }
  }
}

// ------------------------------------------------------------------ region selection
function snapT(t, px = 9) {
  if (!store.snap) return t;
  const cands = [0, songDur()];
  sectionSpans().forEach(s => cands.push(s.t0));
  lyricSpans().forEach(l => cands.push(l.t0));
  let best = t, bd = px / laneW() * S.view.dur;
  cands.forEach(c => { const d = Math.abs(c - t); if (d < bd) { bd = d; best = c; } });
  return best;
}
function renderRegion() {
  const r = S.region, box = $("#regionBox");
  if (!r) { box.hidden = true; } else {
    box.hidden = false; box.classList.toggle("looping", !!S.loop);
    box.style.left = tx(r[0]) + "px"; box.style.width = Math.max(1, tx(r[1]) - tx(r[0])) + "px";
  }
  const info = $("#regionInfo");
  info.innerHTML = r ? `<span><i>IN</i>${fmtT(r[0])}</span><span><i>OUT</i>${fmtT(r[1])}</span><span><i>LEN</i>${(r[1] - r[0]).toFixed(1)} s</span><button class="icon-btn small" id="regionClear" aria-label="Clear region" title="Clear (Esc)"><span class="ms">close</span></button>`
    : `<span class="muted">Drag on the waveform to select · double-click a section</span>`;
  const m = S.cur, tokens = hasTokens(m), ace = S.caps && S.caps.tools && S.caps.tools.ace;
  const len = r ? r[1] - r[0] : 0;
  const set = (id, ok, why) => { const b = $("#" + id); b.disabled = !ok; b.dataset.why = ok ? "" : why; };
  set("rReplace", r && tokens && len >= 1, !tokens ? "Replace needs a YuE2 or Flash song with saved tokens" : "Select a region of at least 1 s");
  set("rRepaint", r && ace && len >= 1, !ace ? "ACE-Step is not installed" : "Select a region of at least 1 s");
  set("rRedo", tokens, "Redo needs a YuE2 or Flash song with saved tokens");
  set("rExtend", !$("#aExtend").disabled, "Needs audio");
}
$("#regionInfo").onclick = e => { if (e.target.closest("#regionClear")) clearRegion(); };
function clearRegion() { S.region = null; S.loop = false; syncToggles(); renderRegion(); drawWave(); drawOverview(); }
$("#rReplace").onclick = () => openInline("replace");
$("#rRepaint").onclick = () => openInline("repaint");
$("#rRedo").onclick = () => redoFrom(at());
$("#rExtend").onclick = () => openInline("extend");
$$(".region-acts .tbtn").forEach(b => b.addEventListener("pointerenter", () => { if (b.disabled && b.dataset.why) b.title = b.dataset.why; }));

const wl = $("#waveLane");
let drag = null;
wl.addEventListener("pointerdown", e => {
  if (e.button !== 0 || !S.cur) return;
  const rect = wl.getBoundingClientRect(), x = e.clientX - rect.left, t = xt(x);
  const r = S.region;
  if (r && Math.abs(x - tx(r[0])) < 6) drag = { mode: "l", fixed: r[1] };
  else if (r && Math.abs(x - tx(r[1])) < 6) drag = { mode: "r", fixed: r[0] };
  else drag = { mode: "new", x0: x, t0: t, moved: false };
  wl.setPointerCapture(e.pointerId);
});
wl.addEventListener("pointermove", e => {
  const rect = wl.getBoundingClientRect(), x = e.clientX - rect.left, t = Math.max(0, Math.min(songDur(), xt(x)));
  const ht = $("#hoverTime"); ht.hidden = false; ht.style.left = x + "px"; ht.textContent = fmtT(t);
  const r = S.region;
  wl.style.cursor = drag ? (drag.mode === "new" ? "crosshair" : "ew-resize") : (r && (Math.abs(x - tx(r[0])) < 6 || Math.abs(x - tx(r[1])) < 6) ? "ew-resize" : "crosshair");
  if (!drag) return;
  if (drag.mode === "new") {
    if (!drag.moved && Math.abs(x - drag.x0) < 4) return;
    drag.moved = true;
    const a = snapT(Math.min(drag.t0, t)), b = snapT(Math.max(drag.t0, t));
    S.region = [a, b];
  } else {
    const v = snapT(t); S.region = drag.mode === "l" ? [Math.min(v, drag.fixed - .2), drag.fixed] : [drag.fixed, Math.max(v, drag.fixed + .2)];
  }
  renderRegion(); drawWave();
});
wl.addEventListener("pointerup", e => {
  if (!drag) return;
  const rect = wl.getBoundingClientRect(), x = e.clientX - rect.left;
  if (drag.mode === "new" && !drag.moved) seek(xt(x));
  else if (S.region && S.region[1] - S.region[0] < 0.2) clearRegion();
  else { drawOverview(); if (S.loop && S.region) seek(S.region[0]); }
  drag = null;
});
wl.addEventListener("pointercancel", () => { drag = null; });
wl.addEventListener("pointerleave", () => { if (!drag) $("#hoverTime").hidden = true; });

// overview: click / drag to pan; ruler: click to seek; wheel: zoom (⌘/ctrl) or pan (shift / horizontal)
const ov = $("#ovLane");
let ovDrag = false;
function ovPan(e) { const r = ov.getBoundingClientRect(), D = songDur(); S.view.t0 = (e.clientX - r.left) / r.width * D - S.view.dur / 2; clampView(); drawAll(); }
ov.addEventListener("pointerdown", e => { if (S.view.dur >= songDur() - 0.01) { const r = ov.getBoundingClientRect(); seek((e.clientX - r.left) / r.width * songDur()); return; } ovDrag = true; ov.setPointerCapture(e.pointerId); ovPan(e); });
ov.addEventListener("pointermove", e => { if (ovDrag) ovPan(e); });
ov.addEventListener("pointerup", () => (ovDrag = false));
ov.addEventListener("pointercancel", () => (ovDrag = false));
$("#rulerLane").addEventListener("click", e => { const r = e.currentTarget.getBoundingClientRect(); seek(xt(e.clientX - r.left)); });
$("#tracks").addEventListener("wheel", e => {
  if (!S.cur || !e.target.closest(".tc")) return;
  const r = wl.getBoundingClientRect();
  if (e.ctrlKey || e.metaKey) { e.preventDefault(); zoomBy(Math.exp(-e.deltaY * 0.01), xt(e.clientX - r.left)); }
  else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
    e.preventDefault(); const d = (e.shiftKey ? e.deltaY : e.deltaX) / laneW() * S.view.dur;
    S.view.t0 += d; clampView(); drawAll();
  }
}, { passive: false });
{ const ro = new ResizeObserver(() => { laneWidth = 0; drawAll(); }); ro.observe($("#tracks")); ro.observe($("#waveLane")); }

// ------------------------------------------------------------------ stems & monitor mixer
S.mix = { on: false, ch: new Map(), focus: null, ctx: null };
function ensureCtx() {
  if (!S.mix.ctx) S.mix.ctx = new (window.AudioContext || window.webkitAudioContext)();
  if (S.mix.ctx.state === "suspended") S.mix.ctx.resume();
  clearTimeout(ctxTimer); ctxTimer = setTimeout(ctxRest, 5000);
  return S.mix.ctx;
}
// a running context keeps the audio thread and the output device awake: suspend it when nothing has used it for a while
let ctxTimer = 0;
function ctxRest() {
  if ((S.mix.on && !audio.paused) || SEQ.run || S.synth || K.stream || (HUM.rec && HUM.rec.state === "recording")) ctxTimer = setTimeout(ctxRest, 5000);
  else S.mix.ctx.suspend();
}
const audioCtx = ensureCtx;
function chan(name) {
  if (!S.mix.ch.has(name)) S.mix.ch.set(name, { name, db: 0, pan: 0, mute: false, solo: false, el: null, gain: null, panner: null, an: null });
  return S.mix.ch.get(name);
}
// the stems' shared output: every channel → bus → destination, with an analyser on the bus for the master meter
function mixBus() {
  const ctx = ensureCtx();
  if (!S.mix.bus) { S.mix.bus = ctx.createGain(); S.mix.busAn = ctx.createAnalyser(); S.mix.busAn.fftSize = 1024; S.mix.bus.connect(S.mix.busAn); S.mix.bus.connect(ctx.destination); }
  return S.mix.bus;
}
function chanGain(c) {
  const anySolo = [...S.mix.ch.values()].some(x => x.solo);
  if (c.mute || (anySolo && !c.solo)) return 0;
  return Math.pow(10, c.db / 20);
}
function resetMixer() {
  for (const c of S.mix.ch.values()) if (c.el) { c.el.pause(); c.el.removeAttribute("src"); c.el.load(); }
  S.mix.ch = new Map(); S.mix.on = false; S.mix.focus = null; audio.muted = false;
}
function applyGains() {
  for (const c of S.mix.ch.values()) { if (c.gain) c.gain.gain.setTargetAtTime(chanGain(c), S.mix.ctx.currentTime, 0.015); if (c.panner) c.panner.pan.setTargetAtTime(c.pan || 0, S.mix.ctx.currentTime, 0.015); }
  if (typeof mixerSync === "function") mixerSync();
  $$("#stemRows .r-stem").forEach(row => {
    const c = chan(row.dataset.name), g = chanGain(c);
    row.querySelector(".m").classList.toggle("on", c.mute); row.querySelector(".m").setAttribute("aria-pressed", c.mute);
    row.querySelector(".s").classList.toggle("on", c.solo); row.querySelector(".s").setAttribute("aria-pressed", c.solo);
    row.querySelector(".db").textContent = (c.db > 0 ? "+" : "") + c.db.toFixed(1) + " dB";
    row.querySelector("input").value = c.db;
    row.classList.toggle("silent", g === 0); row.classList.toggle("focus", S.mix.focus === c.name);
  });
  drawStems();
}
function renderStemRows() {
  const m = S.cur, has = S.stems.length > 0, tools = S.caps && S.caps.tools || {};
  const running = m && labBusy(["stems"], m.id);
  $("#stemHint").textContent = has ? `${S.stems.length} stems · fader, M, S — then Monitor or Print` : running ? "Splitting stems…" : tools.stems ? "No stems yet — split the mix into vocals, drums, bass, guitar, piano, other" : "Stem tools not installed";
  $("#splitStemsBtn").hidden = has; $("#splitStemsBtn").disabled = !tools.stems || !!running;
  $("#stemReset").hidden = !has; $("#printRemix").hidden = !has; $("#monitorBtn").disabled = !has;
  $("#monitorBtn").setAttribute("aria-pressed", !!S.mix.on);
  const html = S.stems.map(s => {
    const c = chan(s.name);
    return `<div class="row r-stem ${s.rms != null && s.rms < -50 ? "quiet" : ""}" data-name="${esc(s.name)}">
      <div class="th" tabindex="0" aria-label="${esc(s.name)} stem"><span class="nm" title="${esc(s.name)} · RMS ${dB(s.rms)} dB">${esc(s.name)}</span>
        <button class="ms-btn m" aria-label="Mute ${esc(s.name)}" aria-pressed="${c.mute}" title="Mute (M)">M</button><button class="ms-btn s" aria-label="Solo ${esc(s.name)}" aria-pressed="${c.solo}" title="Solo (S)">S</button>
        <span class="fader"><input type="range" min="-40" max="12" step="0.5" value="${c.db}" aria-label="${esc(s.name)} gain (dB)" title="double-click: 0 dB"></span><span class="db"></span></div>
      <div class="tc"><canvas></canvas></div></div>`;
  }).join("");
  const box = $("#stemRows");
  if (box.dataset.h !== html) { box.innerHTML = html; box.dataset.h = html; }
  applyGains();
}
$("#stemRows").addEventListener("click", e => {
  const row = e.target.closest(".r-stem"); if (!row) return;
  const c = chan(row.dataset.name); S.mix.focus = c.name;
  if (e.target.closest(".m")) { c.mute = !c.mute; autoMonitor(); }
  if (e.target.closest(".s")) { c.solo = !c.solo; autoMonitor(); }
  if (e.target.closest(".tc")) { const r = e.target.closest(".tc").getBoundingClientRect(); seek(xt(e.clientX - r.left)); }
  applyGains();
});
$("#stemRows").addEventListener("focusin", e => { const row = e.target.closest(".r-stem"); if (row && S.mix.focus !== row.dataset.name) { S.mix.focus = row.dataset.name; applyGains(); } });
$("#stemRows").addEventListener("input", e => { const row = e.target.closest(".r-stem"); if (!row || e.target.type !== "range") return; const c = chan(row.dataset.name); c.db = Number(e.target.value); S.mix.focus = c.name; autoMonitor(); applyGains(); });
$("#stemRows").addEventListener("dblclick", e => { const row = e.target.closest(".r-stem"); if (row && e.target.type === "range") { chan(row.dataset.name).db = 0; applyGains(); } });
function autoMonitor() { if (!S.mix.on) setMonitor(true, true); }
function setMonitor(on, quiet) {
  if (on && !S.stems.length) return;
  S.mix.on = on;
  if (on) {
    const ctx = ensureCtx();
    S.stems.forEach(s => {
      const c = chan(s.name);
      if (!c.el) {
        c.el = new Audio(); c.el.preload = "auto"; c.el.crossOrigin = "anonymous";
        c.el.src = `/files/songs/${S.cur.id}/stems/${s.file.split("/").pop()}`;
        c.gain = ctx.createGain(); c.panner = ctx.createStereoPanner(); c.an = ctx.createAnalyser(); c.an.fftSize = 1024;
        ctx.createMediaElementSource(c.el).connect(c.gain).connect(c.panner).connect(c.an).connect(mixBus());
      }
    });
    audio.muted = true; applyGains();
    if (!audio.paused) mixerPlay(); else mixerSeek();
    if (!quiet) toast("Monitoring stems — your balance plays instead of the mix", null, null, { icon: "headphones" });
  } else { mixerPause(); audio.muted = false; }
  if (typeof mixerSync === "function") mixerSync();
  $("#monitorBtn").setAttribute("aria-pressed", on);
  $("#mixSrcLabel").textContent = on ? "Stems monitor" : S.src.label;
}
$("#monitorBtn").onclick = () => setMonitor(!S.mix.on);
$("#stemReset").onclick = () => { for (const c of S.mix.ch.values()) { c.db = 0; c.pan = 0; c.mute = false; c.solo = false; } applyGains(); };
function mixerPlay() { if (!S.mix.on) return; ensureCtx(); for (const c of S.mix.ch.values()) if (c.el) { c.el.currentTime = audio.currentTime; c.el.play().catch(() => {}); } }
function mixerPause() { for (const c of S.mix.ch.values()) if (c.el) c.el.pause(); }
function mixerSeek() { if (!S.mix.on) return; for (const c of S.mix.ch.values()) if (c.el) c.el.currentTime = audio.currentTime; }
let driftAt = 0;
function mixerDrift() {
  if (!S.mix.on || audio.paused || performance.now() - driftAt < 500) return;
  driftAt = performance.now();
  for (const c of S.mix.ch.values()) if (c.el && Math.abs(c.el.currentTime - audio.currentTime) > 0.07) c.el.currentTime = audio.currentTime;
}
function remixGains() { const g = {}; S.stems.forEach(s => { const c = chan(s.name), v = chanGain(c); g[s.name] = v === 0 ? -60 : Math.round(c.db * 10) / 10; }); return g; }
function printRemix() {
  if (!S.stems.length) return toast("Split the stems first");
  const p = { song: S.cur.id, gains: remixGains() };
  if (store.remixMaster) Object.assign(p, { master: true }, masterOpts());
  submit("remix", p, "Remix" + (p.master ? " + master" : "") + " · " + S.cur.title);
}
$("#printRemix").onclick = printRemix;
const splitStems = () => submit("stems", { song: S.cur.id }, "Stems · " + S.cur.title);
$("#splitStemsBtn").onclick = splitStems;

// ------------------------------------------------------------------ karaoke list & QC card
function renderKaraoke() {
  const m = S.cur, ls = lyricSpans(), box = $("#karaoke");
  if (ls.length) {
    let last = null, h = "";
    ls.forEach(l => {
      if (l.section !== last) { h += `<span class="kl tag">${esc(l.section || "")}</span>`; last = l.section; }
      h += `<span class="kl ${l.estimated ? "est" : ""}" data-i="${l.i}" data-t="${l.t0}" title="${l.estimated ? "estimated time" : "sung at " + fmtT(l.t0)}"><span class="t">${fmt(l.t0)}</span>${esc(l.line)}</span>`;
    });
    box.innerHTML = h;
  } else {
    const lines = (m.lyrics || "").split("\n");
    box.innerHTML = `<div class="kara-note">${m.has_audio ? "Not synced yet — run a check (QC card) to time each line." : "Score only."}</div>` +
      (lines.filter(l => l.trim()).length ? lines.map(l => /^\[.+\]$/.test(l.trim()) ? `<span class="kl tag">${esc(l.trim().slice(1, -1))}</span>` : l.trim() ? `<span class="kl notime">${esc(l)}</span>` : "").join("") : `<span class="kl notime">(instrumental)</span>`);
  }
  S.lyrIdx = -2; highlightLyric();
}
$("#karaoke").onclick = e => { const k = e.target.closest(".kl[data-t]"); if (k) { seek(Number(k.dataset.t)); if (audio.paused) togglePlay(); } };

function renderQC() {
  const m = S.cur, q = S.qc || {}, card = $("#qcCard"), tools = S.caps && S.caps.tools || {};
  const running = labBusy(["check"], m.id);
  if (!m.has_audio) { card.innerHTML = `<div class="qc-top"><div class="qc-score">—</div><div><b>Take check</b><small>Render the score to check it.</small></div></div>`; return; }
  if (q.score == null) {
    card.innerHTML = `<div class="qc-top"><div class="qc-score">—</div><div><b>Not checked</b><small>Length, ending, dropouts, peaks, vocals per section, lyric match, loops.</small></div></div>
      <div class="tool-row"><button class="btn tonal small" id="qcRecheck" ${tools.separator && tools.asr ? "" : "disabled"}><span class="ms">rule</span>${running ? "Checking…" : "Check this take"}</button></div>`;
    return;
  }
  const v = verdictOf(q), checks = q.checks || [];
  const bad = checks.filter(c => !c.ok), good = checks.filter(c => c.ok);
  const icon = l => l === "bad" ? "cancel" : l === "warn" ? "error" : "check_circle";
  card.innerHTML = `<div class="qc-top"><div class="qc-score ${v}">${q.score}</div><div><b>${v === "ok" ? "Good take" : v === "warn" ? "Usable, with issues" : "Flagged"}</b>
      <small>${q.lyric_match != null ? `lyric match ${Math.round(q.lyric_match)}% · ` : ""}${(q.loops || []).length ? `${q.loops.length} loop${q.loops.length > 1 ? "s" : ""} · ` : ""}${q.checked ? "checked " + ago(q.checked) + " ago" : ""}</small></div></div>
    <ul class="qc-list">${bad.map(c => `<li class="${c.level}"><span class="ms">${icon(c.level)}</span><span>${esc(c.msg)}</span></li>`).join("")}
      ${good.length ? `<li class="ok"><span class="ms">check_circle</span><span>${good.length} check${good.length > 1 ? "s" : ""} passed: ${good.map(c => esc(c.key)).join(", ")}</span></li>` : ""}</ul>
    <div class="tool-row">
      <button class="btn tonal small" id="qcRecheck"><span class="ms">refresh</span>${running ? "Checking…" : "Re-check"}</button>
      ${q.fix ? `<button class="btn filled small" id="qcFix" ${hasTokens(m) ? "" : "disabled title='Needs a YuE2 or Flash song with saved tokens'"}><span class="ms">healing</span>Fix from ${fmt(q.fix.at)}</button>` : ""}
      ${(q.loops || []).length ? `<button class="text-btn" id="qcShowLoop"><span class="ms">center_focus_strong</span>Select loop</button>` : ""}
    </div>
    ${q.heard ? `<details><summary class="small">What the checker heard</summary><div class="heard">${esc(q.heard)}</div></details>` : ""}`;
}
$("#qcCard").onclick = e => {
  if (e.target.closest("#qcRecheck")) submit("check", { song: S.cur.id }, "Check · " + S.cur.title);
  if (e.target.closest("#qcFix")) { const f = S.qc.fix; redoFrom(f.at); }
  if (e.target.closest("#qcShowLoop")) { const l = S.qc.loops[0]; S.region = [l.t0, l.t1]; if (S.view.dur < songDur()) S.view.t0 = l.t0 - 2; drawAll(); seek(l.t0); }
};

// ------------------------------------------------------------------ entry point after song/data load
function arrangeSong() {
  if (!S.cur) return;
  renderStemRows(); renderKaraoke(); renderQC(); syncToggles();
  if (S.meters && activeTab() === "mix") finishRender();
  if (S.cur.has_audio) { clampView(); requestAnimationFrame(drawAll); }
  renderRegion();
}
window.addEventListener("resize", () => drawAll());
