/* OffBeat — Lab 2 · Mix tab (mixpro module): stem mixer (live Web Audio: gain, pan, mute, solo, meters; then
   Bounce to a new version), Reference match (band curves before / after / reference), Stereo & mono check
   (correlation over time, width per band, warnings, Fix), Restore. The mixer shares its channels with the stem lanes
   in the arrangement (arrange.js: chan(), applyGains(), setMonitor()), so both stay in step. */
"use strict";
const STEM_ORDER = ["vocals", "drums", "bass", "guitar", "piano", "other"];
const stemCol = n => (typeof STEM_COLS !== "undefined" && STEM_COLS[n]) || "#c9a27a";
// mixpro GETs one at a time: two measurements of the same song at once collide in its cache (see the UI notes)
let MP_Q = Promise.resolve();
const mpGet = (feat, q) => { const p = MP_Q.catch(() => {}).then(() => x2Get(feat, q)); MP_Q = p; return p; };
function mix2Render() { mixerRender(); refRender(); stereoRender(); restoreRender(); }

// ================================================================== stem mixer
function mixerRender() {
  const card = $("#stemMixCard"), m = S.cur; if (!card) return;
  if (!m || !m.has_audio) { card.innerHTML = card2("Stem mixer", "", "tune") + `<p class="muted small">Select a song with audio.</p>`; return; }
  const stems = S.stems.slice().sort((a, b) => (STEM_ORDER.indexOf(a.name) + 99) % 99 - (STEM_ORDER.indexOf(b.name) + 99) % 99);
  const tools = (S.caps && S.caps.tools) || {}, splitting = labBusy(["stems"], m.id);
  const whyB = x2Why("bounce"), bounceKind = x2Has("bounce") ? x2Kind("bounce") : "remix";
  if (!stems.length) {
    card.innerHTML = card2("Stem mixer", "split first", "tune") + `<div class="mixer-empty"><div class="mx-ghost" aria-hidden="true">${STEM_ORDER.map(n => `<i style="--c:${stemCol(n)}"></i>`).join("")}</div>
      <p class="muted small">Split the song into vocals, drums, bass, guitar, piano and other, then balance them here with faders, pan and solo, and bounce the balance to a new version.</p>
      <button class="btn tonal small" id="mxSplit" ${tools.stems ? "" : "disabled title='Stem tools not installed'"} data-lock="stems"><span class="ms">call_split</span>${splitting ? "Splitting…" : "Split stems"}</button></div>${labStrip("stems", m.id)}`;
    return labTick();
  }
  const strip = s => {
    const c = chan(s.name);
    return `<div class="mx-strip" data-name="${esc(s.name)}" style="--c:${stemCol(s.name)}">
      <div class="mx-db mono" data-db>${(c.db > 0 ? "+" : "") + (Math.abs(c.db) >= 10 ? c.db.toFixed(0) : c.db.toFixed(1))}</div>
      <div class="mx-fader"><div class="mx-meter" aria-hidden="true"><i data-lv></i><b data-pk></b></div><input type="range" class="vfader" min="-30" max="12" step="0.5" value="${c.db}" aria-label="${esc(s.name)} level (dB)" title="${esc(s.name)} · double-click for 0 dB"></div>
      <input type="range" class="mx-pan" min="-1" max="1" step="0.05" value="${c.pan || 0}" aria-label="${esc(s.name)} pan" title="Pan · double-click to centre">
      <div class="mx-ms"><button class="ms-btn m" aria-pressed="${c.mute}" aria-label="Mute ${esc(s.name)}" title="Mute">M</button><button class="ms-btn s" aria-pressed="${c.solo}" aria-label="Solo ${esc(s.name)}" title="Solo">S</button></div>
      <div class="mx-name" title="${esc(s.name)} · RMS ${dB(s.rms)} dB"><i></i>${esc(stems.length > 6 ? s.name.slice(0, 4) : s.name)}</div></div>`;
  };
  card.innerHTML = `<div class="label-row"><b><span class="ms ic">tune</span>Stem mixer</b><span class="hint">${stems.length} stems · live in the browser</span></div>
    <div class="mx-top"><button class="tbtn${S.mix.on ? " accent" : ""}" id="mxMon" aria-pressed="${!!S.mix.on}" title="Hear your balance instead of the original mix"><span class="ms">headphones</span>${S.mix.on ? "Hearing the stems" : "Hear the stems"}</button>
      <button class="icon-btn small" id="mxPlay" aria-label="Play or pause"><span class="ms fill">${audio.paused ? "play_arrow" : "pause"}</span></button><span class="grow"></span>
      <button class="text-btn" id="mxReset" title="All faders to 0 dB, pans centred, no mute or solo"><span class="ms">restart_alt</span>Reset</button></div>
    <div class="mixer${stems.length <= 6 ? " wide" : ""}" role="group" aria-label="Stem mixer">${stems.map(strip).join("")}
      <div class="mx-strip master"><div class="mx-db mono" id="mxMasterDb">—</div><div class="mx-fader"><div class="mx-meter wide" aria-hidden="true"><i data-lv id="mxMasterL"></i><b data-pk id="mxMasterPk"></b></div></div><div class="mx-pan-sp"></div><div class="mx-ms"></div><div class="mx-name"><i></i>Mix</div></div></div>
    <label class="check"><input type="checkbox" id="mxMaster" ${store.remixMaster ? "checked" : ""}> master the result <small>with the preset below</small></label>
    <div class="lab-go"><button class="btn filled small" id="mxBounce" ${labAct(null, bounceKind)}><span class="ms">save</span>Bounce to a new version</button><span class="muted">${x2Has("bounce") ? "Renders your balance (levels, pans, mutes)." : whyB && labMod("mixpro") ? "Pan is not rendered yet: levels and mutes are." : "Renders your levels and mutes; pan needs the mix tools."}</span></div>
    <div class="mx-foot"><button class="text-btn" id="mxResplit" data-lock="stems"><span class="ms">call_split</span>Split again</button></div>
    ${labStrip(bounceKind + ",stems", m.id)}`;
  mixerSync(); labTick();
}
// keep the strips in step with the channels (called by applyGains after any change, here or on the stem lanes)
function mixerSync() {
  const card = $("#stemMixCard"); if (!card) return;
  $$(".mx-strip[data-name]", card).forEach(st => {
    const c = chan(st.dataset.name), g = chanGain(c), f = st.querySelector(".vfader"), p = st.querySelector(".mx-pan");
    if (document.activeElement !== f) f.value = c.db; if (document.activeElement !== p) p.value = c.pan || 0;
    st.querySelector("[data-db]").textContent = (c.db > 0 ? "+" : "") + (Math.abs(c.db) >= 10 ? c.db.toFixed(0) : c.db.toFixed(1));
    st.querySelector(".m").setAttribute("aria-pressed", c.mute); st.querySelector(".s").setAttribute("aria-pressed", c.solo);
    st.classList.toggle("silent", g === 0);
    st.querySelector(".mx-pan").title = "Pan " + (Math.abs(c.pan || 0) < 0.03 ? "centre" : Math.round(Math.abs(c.pan) * 100) + "% " + (c.pan < 0 ? "left" : "right"));
  });
  const mon = $("#mxMon"); if (mon) { mon.setAttribute("aria-pressed", !!S.mix.on); mon.classList.toggle("accent", !!S.mix.on); mon.lastChild.textContent = S.mix.on ? "Hearing the stems" : "Hear the stems"; }
  const pl = $("#mxPlay .ms"); if (pl) pl.textContent = audio.paused ? "play_arrow" : "pause";
  if (audio.paused) mixerIdle();
}
const MX_BUF = new Float32Array(1024);
const lvl = an => { an.getFloatTimeDomainData(MX_BUF); let pk = 0, ss = 0; for (let i = 0; i < MX_BUF.length; i++) { const v = Math.abs(MX_BUF[i]); if (v > pk) pk = v; ss += v * v; } return [20 * Math.log10(Math.sqrt(ss / MX_BUF.length) + 1e-9), 20 * Math.log10(pk + 1e-9)]; };
const lvPct = db => clamp((db + 60) / 60 * 100, 0, 100);
// live meters while the stems play; resting meters show each stem's average level
function mixerTick() {
  if (activeTab() !== "mix") return;
  const sh = $("#stHead"), svg = sh && sh.ownerSVGElement; if (sh && svg._x) { const x = svg._x(Math.min(audio.currentTime || 0, svg._dur)).toFixed(1); sh.setAttribute("x1", x); sh.setAttribute("x2", x); }
  const card = $("#stemMixCard"); if (!card || !S.mix.on || audio.paused) return;
  const now = performance.now(); if (now - (mixerTick.t || 0) < 33) return; mixerTick.t = now;
  $$(".mx-strip[data-name]", card).forEach(st => {
    const c = chan(st.dataset.name); if (!c.an) return;
    const [r, p] = lvl(c.an), hold = c.hold = Math.max(p, (c.hold ?? -60) - 0.6);
    st.querySelector("[data-lv]").style.height = lvPct(r).toFixed(1) + "%"; st.querySelector("[data-pk]").style.bottom = lvPct(hold).toFixed(1) + "%";
    st.querySelector("[data-lv]").classList.toggle("hot", p > -1);
  });
  if (S.mix.busAn) { const [r, p] = lvl(S.mix.busAn); S.mix.hold = Math.max(p, (S.mix.hold ?? -60) - 0.5); $("#mxMasterL").style.height = lvPct(r).toFixed(1) + "%"; $("#mxMasterPk").style.bottom = lvPct(S.mix.hold).toFixed(1) + "%"; $("#mxMasterDb").textContent = p > -59 ? p.toFixed(1) : "—"; $("#mxMasterL").classList.toggle("hot", p > -1); }
}
function mixerIdle() {
  $$("#stemMixCard .mx-strip[data-name]").forEach(st => { const s = S.stems.find(x => x.name === st.dataset.name), c = chan(st.dataset.name); const r = s && isNum(s.rms) ? s.rms + c.db : -60; st.querySelector("[data-lv]").style.height = (chanGain(c) ? lvPct(r) : 0).toFixed(1) + "%"; st.querySelector("[data-pk]").style.bottom = "-4px"; c.hold = -60; });
  const ml = $("#mxMasterL"); if (ml) { ml.style.height = "0%"; $("#mxMasterPk").style.bottom = "-4px"; $("#mxMasterDb").textContent = "—"; }
}
audio.addEventListener("play", () => { if (activeTab() === "mix") mixerSync(); });
audio.addEventListener("pause", () => { if (activeTab() === "mix") mixerSync(); });
$("#stemMixCard").addEventListener("input", e => {
  const st = e.target.closest(".mx-strip[data-name]"); if (!st) return;
  const c = chan(st.dataset.name);
  if (e.target.classList.contains("vfader")) { c.db = Number(e.target.value); autoMonitor(); }
  if (e.target.classList.contains("mx-pan")) { c.pan = Math.abs(Number(e.target.value)) < 0.04 ? 0 : Number(e.target.value); autoMonitor(); }
  S.mix.focus = c.name; applyGains();
});
$("#stemMixCard").addEventListener("dblclick", e => { const st = e.target.closest(".mx-strip[data-name]"); if (!st) return; const c = chan(st.dataset.name); if (e.target.classList.contains("vfader")) c.db = 0; if (e.target.classList.contains("mx-pan")) c.pan = 0; applyGains(); });
$("#stemMixCard").addEventListener("change", e => { if (e.target.id === "mxMaster") { store.remixMaster = e.target.checked; save(); } });
$("#stemMixCard").addEventListener("click", e => {
  const t = e.target, m = S.cur; if (!m) return;
  if (t.closest("#mxSplit") || t.closest("#mxResplit")) return splitStems();
  if (t.closest("#mxMon")) return setMonitor(!S.mix.on);
  if (t.closest("#mxPlay")) { if (!S.mix.on && audio.paused) setMonitor(true, true); return togglePlay(); }
  if (t.closest("#mxReset")) { for (const c of S.mix.ch.values()) { c.db = 0; c.pan = 0; c.mute = false; c.solo = false; } return applyGains(); }
  const st = t.closest(".mx-strip[data-name]");
  if (st && t.closest(".ms-btn")) { const c = chan(st.dataset.name); if (t.closest(".m")) c.mute = !c.mute; else c.solo = !c.solo; autoMonitor(); return applyGains(); }
  if (t.closest("#mxBounce")) {
    if (!x2Has("bounce")) return printRemix();
    const stems = {};
    S.stems.forEach(s => { const c = chan(s.name); stems[s.name] = { gain_db: +c.db.toFixed(1), pan: +(c.pan || 0).toFixed(2), mute: !!c.mute, solo: !!c.solo }; });
    const p = { song: m.id, stems };
    if (store.remixMaster) { const mo = masterOpts(); if (mo.preset) p.preset = mo.preset; if (isNum(mo.target)) p.target = mo.target; }
    if (x2Has("mixSave")) x2Post("mixSave", { song: m.id, stems }).catch(() => {});
    return x2Run("bounce", p, "Stem mix · " + m.title);
  }
});

// ================================================================== reference match
const REF = { id: null, ref: store.refSong || "", data: null, err: null, loading: false, amount: store.refAmount || 70, parts: store.refParts || ["tone", "loudness", "width"] };
function refDefault() {
  if (REF.ref && songById(REF.ref)) return REF.ref;
  const s = S.songs.find(x => /ref0$/.test(x.id) && x.has_audio) || S.songs.find(x => /reference/i.test(x.project || "") && x.has_audio);
  return s ? s.id : "";
}
// normalise curves: {hz:[], before:[], ref:[], after:[]} from whatever names the module uses
function refNorm(d) {
  if (!isObj(d)) return null;
  const c = isObj(d.curves) ? d.curves : isObj(d.bands) && !Array.isArray(d.bands) ? d.bands : d;
  const hz = pickArr(c, "hz", "freqs", "freq", "f", "centers", "centres");
  const get = (...ks) => { for (const k of ks) { const v = c[k]; if (Array.isArray(v) && v.length) return v.map(x => (isObj(x) ? x.db ?? x.value : x)); if (isObj(v) && Array.isArray(v.db)) return v.db; } return []; };
  const before = get("song", "before", "mix", "source", "current"), ref = get("reference", "ref", "target"), after = get("after", "matched", "result", "predicted");
  const n = Math.max(before.length, ref.length);
  const freqs = hz.length >= n ? hz : Array.from({ length: n }, (_, i) => 20 * Math.pow(1000, (i + 0.5) / n));
  const names = pickArr(c, "names", "labels", "band_names");
  const notes = asList(d.notes || d.advice || d.warnings);
  const db0 = pickNum(d, "distance_before"), db1 = d.planned ? pickNum(d, "distance_predicted") : pickNum(d, "distance_after", "distance_predicted");
  if (isNum(db0) && isNum(db1)) notes.unshift(`Tone distance to the reference: ${db0.toFixed(1)} dB now, ${db1.toFixed(1)} dB ${d.planned ? "after matching (predicted)" : "after matching"}.`);
  if (isNum(d.width_db) && Math.abs(d.width_db) >= 0.3) notes.push(`Stereo width moves ${d.width_db > 0 ? "+" : ""}${d.width_db.toFixed(1)} dB toward the reference.`);
  const lufs = isObj(d.loudness) ? d.loudness : null;
  return { hz: freqs, before, ref, after, names, lufs, width: null, eq: pickArr(d, "eq_db"), notes, score: pickNum(d, "score", "match", "similarity"), label: d.reference_label };
}
async function refLoad() {
  const m = S.cur; if (!m || !REF.ref || !x2Has("refCurves")) return refRender();
  const id = m.id, r = REF.ref; REF.loading = true; REF.err = null; refRender();
  try { REF.data = await mpGet("refCurves", { song: id, reference: r, strength: REF.amount / 100, width: REF.parts.includes("width") ? 1 : 0 }); } catch (e) { REF.data = null; REF.err = e.message; }
  REF.loading = false;
  if (!S.cur || S.cur.id !== id || REF.ref !== r) { REF.data = null; REF.err = null; REF.id = null; return refRender(); }
  REF.id = id + "|" + r; refRender();
}
function refRender() {
  const card = $("#refCard"), m = S.cur; if (!card) return;
  const why = x2Why("refCurves") && x2Why("refJob");
  if (!m || !m.has_audio) { card.innerHTML = card2("Reference match", "", "compare") + `<p class="muted small">Select a song with audio.</p>`; return; }
  if (why) { card.innerHTML = card2("Reference match", "sound like a song you love", "compare") + offBody("Pick a reference track. See its tone curve against yours, then match tone, loudness and stereo width to it.", why, ["mixpro"]); return; }
  if (!REF.ref || !songById(REF.ref)) { REF.ref = refDefault(); REF.data = null; REF.err = null; }      // none yet, or the saved one was deleted
  if (REF.ref && REF.id !== m.id + "|" + REF.ref && !REF.loading) { REF.id = m.id + "|" + REF.ref; REF.data = null; REF.err = null; setTimeout(refLoad); }
  const d = refNorm(REF.data), ref = songById(REF.ref);
  const lf = d && d.lufs, wd = d && d.width;
  const pair = (l, o, u) => { if (!isObj(o)) return ""; const a = pickNum(o, "song", "before", "mix"), b = pickNum(o, "reference", "ref", "target"), c = pickNum(o, "after", "matched"); return isNum(a) || isNum(b) ? `<div class="rm-num"><i>${l}</i><b class="mono">${fmtVal(a)}${u}</b><span class="ms">arrow_forward</span><b class="mono acc">${isNum(c) ? fmtVal(c) + u : "—"}</b><small>ref ${fmtVal(b)}${u}</small></div>` : ""; };
  card.innerHTML = `<div class="label-row"><b><span class="ms ic">compare</span>Reference match</b><span class="hint">tone · loudness · width</span></div>
    <label class="stack">Reference${songPicker("refSel", REF.ref, { none: "Pick a reference song…", exclude: m.id, label: "Reference song" })}</label>
    ${REF.err ? labErr("Could not compare: " + REF.err) : REF.loading ? `<div class="lab-loading"><span class="ms">progress_activity</span>Comparing with ${esc(ref ? ref.title : "the reference")}…</div>` : d && (d.before.length || d.ref.length) ? `
      <svg class="rm-chart" id="rmChart" role="img" aria-label="Tone curves: this song, the reference, and after matching"></svg>
      <div class="rm-legend"><span><i class="ln b"></i>this song</span><span><i class="ln r"></i>reference</span>${d.after.length ? `<span><i class="ln a"></i>after matching</span>` : ""}</div>
      <div class="rm-nums">${pair("Loudness", lf, " LUFS")}${pair("Width", wd, "")}</div>
      ${d.notes.length ? `<ul class="plan-notes">${d.notes.slice(0, 4).map(n => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}` : REF.ref ? "" : `<p class="muted small rm-pick">Pick a song whose sound you want: its tone curve is drawn against yours.</p>`}
    <div class="stack">Match<div class="chips" id="rmParts">${[["tone", "Tone"], ["loudness", "Loudness"], ["width", "Width"]].map(([k, l]) => `<button type="button" class="chip${REF.parts.includes(k) ? " on" : ""}" data-k="${k}" aria-pressed="${REF.parts.includes(k)}">${l}</button>`).join("")}</div></div>
    <label class="stack">Amount <span class="mono" id="rmAmtV">${REF.amount}%</span><input type="range" id="rmAmt" min="10" max="100" step="5" value="${REF.amount}"></label>
    <div class="lab-go"><button class="btn filled small" id="rmGo" ${labAct(x2Why("refJob") || (!REF.ref ? "Pick a reference first." : !REF.parts.length ? "Pick at least one thing to match." : null), x2Kind("refJob"))}><span class="ms">auto_fix_high</span>Match to reference</button><span class="muted">New version.</span></div>
    ${labStrip(x2Kind("refJob"), m.id)}`;
  if (d) refChart(d);
  labTick();
}
function refChart(d) {
  const svg = $("#rmChart"); if (!svg) return;
  const W = Math.max(260, svg.clientWidth || 320), H = 150, L = 30, R = 6, T = 8, B = 18;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const all = d.before.concat(d.ref, d.after).filter(isNum); if (!all.length) return;
  let lo = Math.min(...all), hi = Math.max(...all); if (hi - lo < 6) { const c = (hi + lo) / 2; lo = c - 3; hi = c + 3; }
  const f0 = Math.log10(Math.max(15, Math.min(...d.hz))), f1 = Math.log10(Math.max(...d.hz) * 1.05);
  const x = f => L + (Math.log10(Math.max(15, f)) - f0) / (f1 - f0) * (W - L - R), y = v => T + (hi - v) / (hi - lo) * (H - T - B);
  const line = arr => poly(arr.map((v, i) => [x(d.hz[i]), isNum(v) ? y(v) : NaN]));
  let h = "";
  [100, 1000, 10000].forEach(f => { if (Math.log10(f) > f0 && Math.log10(f) < f1) h += `<line x1="${x(f)}" x2="${x(f)}" y1="${T}" y2="${H - B}" class="grid"/><text x="${x(f)}" y="${H - 5}" text-anchor="middle">${f >= 1000 ? f / 1000 + "k" : f}</text>`; });
  const step = (hi - lo) > 24 ? 12 : 6;
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) h += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="grid"/><text x="${L - 4}" y="${y(v) + 3}" text-anchor="end">${v}</text>`;
  if (d.before.length && d.ref.length) h += `<polygon points="${line(d.before)} ${poly(d.ref.map((v, i) => [x(d.hz[i]), y(v)]).reverse())}" class="gap"/>`;
  h += `<polyline points="${line(d.before)}" class="b"/><polyline points="${line(d.ref)}" class="r"/>${d.after.length ? `<polyline points="${line(d.after)}" class="a"/>` : ""}`;
  svg.innerHTML = h;
}
$("#refCard").addEventListener("change", e => { if (e.target.id === "refSel") { REF.ref = e.target.value; store.refSong = REF.ref; save(); REF.data = null; REF.err = null; REF.id = null; refRender(); } });
$("#refCard").addEventListener("input", e => { if (e.target.id === "rmAmt") { REF.amount = Number(e.target.value); $("#rmAmtV").textContent = REF.amount + "%"; store.refAmount = REF.amount; save(); clearTimeout(REF.t); REF.t = setTimeout(() => { REF.id = null; refLoad(); }, 500); } });
$("#refCard").addEventListener("click", e => {
  const t = e.target, m = S.cur; if (!m) return;
  const p = t.closest("#rmParts .chip"); if (p) { const k = p.dataset.k; REF.parts = REF.parts.includes(k) ? REF.parts.filter(x => x !== k) : REF.parts.concat(k); store.refParts = REF.parts; save(); if (k === "width") { REF.id = null; return refLoad(); } return refRender(); }
  if (t.closest("#rmGo")) { const r = songById(REF.ref); return x2Run("refJob", { song: m.id, reference: REF.ref, strength: REF.parts.includes("tone") ? REF.amount / 100 : 0, loudness: REF.parts.includes("loudness"), width: REF.parts.includes("width") }, `Match to ${r ? r.title : "reference"} · ${m.title}`); }
});

// ================================================================== stereo & mono check
const STE = { id: null, data: null, err: null, loading: false, bassHz: store.monoHz || 120, width: 0 };
function steNorm(d) {
  if (!isObj(d)) return null;
  let corr = d.correlation || d.corr || d.series || {};
  let t = [], v = [];
  if (Array.isArray(corr)) { if (corr.length && isObj(corr[0])) { t = corr.map(p => p.t); v = corr.map(p => p.corr ?? p.v ?? p.value); } else { v = corr; const hop = pickNum(d, "hop", "corr_hop") || ((d.duration || (S.cur || {}).duration || v.length) / Math.max(1, v.length)); t = v.map((_, i) => i * hop); } }
  else if (isObj(corr)) { t = pickArr(corr, "t", "time", "times"); v = pickArr(corr, "series", "v", "corr", "values", "value"); if (!t.length && v.length) { const hop = pickNum(corr, "step_s", "hop") || ((S.cur || {}).duration || v.length) / v.length; t = v.map((_, i) => i * hop); } }
  const bands = pickArr(d, "bands", "band_width", "widths").map((b, i) => (isObj(b) ? { name: isNum(b.hz) ? (b.hz >= 1000 ? +(b.hz / 1000).toFixed(1) + " kHz" : Math.round(b.hz) + " Hz") : b.name || b.label || (isNum(b.lo) ? `${b.lo}–${b.hi} Hz` : "band " + (i + 1)), width: isNum(b.width_db) ? clamp(Math.pow(10, b.width_db / 20), 0, 1) : b.width ?? b.side_ratio ?? b.value, wdb: b.width_db, corr: b.corr ?? b.correlation, lo: b.lo, hi: b.hi, mono_loss: b.mono_loss_db ?? b.loss_db } : { name: "band " + (i + 1), width: b })).filter(b => isNum(b.width) || isNum(b.corr));
  const warns = pickArr(d, "warnings", "issues", "problems").map(w => (isObj(w) ? { text: w.text || w.msg || w.message || "", level: w.level || "warn", t0: w.t0 ?? w.t, t1: w.t1 } : { text: String(w), level: "warn" }));
  return { t, v, bands, warns, mono: pickNum(d, "mono_loss_db", "mono_loss", "fold_loss_db", "mono_drop_db"), mean: isObj(d.corr) && isNum(d.corr.mean) ? d.corr.mean : pickNum(d, "corr_mean", "mean", "correlation_mean"), min: isObj(d.corr) && isNum(d.corr.min) ? d.corr.min : pickNum(d, "corr_min", "min"), sideMid: pickNum(d, "side_mid_db"), score: pickNum(d, "score", "mono_score"), fix: isObj(d.fix) ? d.fix : isObj(d.suggest) ? d.suggest : null };
}
async function stereoLoad() {
  const m = S.cur; if (!m || !x2Has("stereo")) return stereoRender();
  const id = m.id; STE.loading = true; STE.err = null; STE.id = id; stereoRender();
  STE.data = null;
  try { STE.data = await mpGet("stereo", { song: id }); } catch (e) { STE.data = null; STE.err = e.message; }
  if (!S.cur || S.cur.id !== id) { STE.loading = false; STE.data = null; STE.id = null; return stereoRender(); }
  STE.loading = false; const f = (steNorm(STE.data) || {}).fix; if (f && isNum(f.mono_below) && f.mono_below > 0) STE.bassHz = f.mono_below; if (f && isNum(f.width)) STE.width = clamp(Math.round((f.width - 100) / 5) * 5, -50, 50); stereoRender();
}
function stereoRender() {
  const card = $("#stereoCard"), m = S.cur; if (!card) return;
  if (!m || !m.has_audio) { card.innerHTML = card2("Stereo & mono check", "", "surround_sound") + `<p class="muted small">Select a song with audio.</p>`; return; }
  const why = x2Why("stereo");
  if (why) { card.innerHTML = card2("Stereo & mono check", "phone speakers, clubs, radio", "surround_sound") + offBody("See where the left and right channels fight each other, how wide each band is, and how much is lost when the song plays in mono; then fix it (mono bass, width).", why); return; }
  if (STE.id !== m.id && !STE.loading) { Object.assign(STE, { id: m.id, data: null, err: null }); setTimeout(stereoLoad); }
  const d = steNorm(STE.data);
  const ICON = { bad: "cancel", warn: "warning", info: "info", ok: "check_circle" };
  card.innerHTML = `<div class="label-row"><b><span class="ms ic">surround_sound</span>Stereo &amp; mono check</b><span class="hint">${d && isNum(d.mean) ? "correlation " + d.mean.toFixed(2) : ""}</span></div>
    ${STE.err ? labErr("Could not check: " + STE.err) : STE.loading && !d ? `<div class="lab-loading"><span class="ms">progress_activity</span>Listening in stereo and in mono…</div>` : d ? `
      <div class="st-top">${isNum(d.mono) ? `<div class="st-big ${d.mono < -3 ? "bad" : d.mono < -1.5 ? "warn" : "ok"}"><b class="mono">${dB(d.mono)}</b><small>dB in mono</small></div>` : ""}
        ${isNum(d.min) ? `<div class="st-big ${d.min < -0.2 ? "bad" : d.min < 0 ? "warn" : "ok"}"><b class="mono">${d.min.toFixed(2)}</b><small>lowest correlation</small></div>` : ""}
        ${isNum(d.score) ? `<div class="st-big"><b class="mono">${Math.round(to100(d.score))}</b><small>mono safety</small></div>` : isNum(d.sideMid) ? `<div class="st-big ${d.sideMid > -4 ? "warn" : d.sideMid < -22 ? "warn" : "ok"}"><b class="mono">${dB(d.sideMid)}</b><small>side vs mid (dB)</small></div>` : ""}</div>
      ${d.v.length > 1 ? `<div class="st-h">Correlation over time <span class="muted">+1 mono · 0 wide · below 0 cancels in mono</span></div><svg class="st-corr" id="stCorr" role="img" aria-label="Correlation over time; click to jump"></svg>` : ""}
      ${d.bands.length ? `<div class="st-h">Width per band <span class="muted">side level against the middle</span></div><div class="st-bands">${d.bands.map(b => { const wv = isNum(b.width) ? clamp(to100(b.width), 0, 100) : null, cv = b.corr; return `<div class="st-band" title="${esc(b.name)}${isNum(b.corr) ? " · correlation " + b.corr.toFixed(2) : ""}${isNum(b.mono_loss) ? " · " + dB(b.mono_loss) + " dB in mono" : ""}"><span>${esc(b.name)}</span><span class="st-w"><i style="width:${wv == null ? 0 : wv}%" class="${isNum(cv) && cv < 0 ? "bad" : ""}"></i></span><b class="mono">${isNum(b.wdb) ? dB(b.wdb) : wv == null ? (isNum(cv) ? cv.toFixed(2) : "—") : Math.round(wv) + "%"}</b></div>`; }).join("")}</div>` : ""}
      ${d.warns.length ? `<ul class="rp-checks">${d.warns.map(w => `<li class="${/bad|error/.test(w.level) ? "bad" : /info/.test(w.level) ? "info" : "warn"}"><span class="ms">${ICON[/bad|error/.test(w.level) ? "bad" : /info/.test(w.level) ? "info" : "warn"]}</span><span>${esc(w.text)}${isNum(w.t0) ? ` <a href="#" data-seek="${w.t0}" class="mono">${fmt(w.t0)}</a>` : ""}</span></li>`).join("")}</ul>` : `<div class="muted small"><span class="ms" style="font-size:14px;vertical-align:-3px;color:var(--ok)">check_circle</span> Nothing to worry about in mono.</div>`}` : ""}
    <div class="row2"><label class="stack">Mono bass below <span class="mono" id="stHzV">${STE.bassHz} Hz</span><input type="range" id="stHz" min="40" max="300" step="10" value="${STE.bassHz}"></label>
      <label class="stack">Width <span class="mono" id="stWV">${STE.width > 0 ? "+" : ""}${STE.width}%</span><input type="range" id="stW" min="-50" max="50" step="5" value="${STE.width}"></label></div>
    <div class="lab-go"><button class="btn filled small" id="stGo" ${labAct(x2Why("stereoFix"), x2Kind("stereoFix"))}><span class="ms">healing</span>Fix</button><span class="muted">New version.</span><span class="grow"></span><button class="text-btn" id="stAgain"><span class="ms">refresh</span>Check again</button></div>
    ${labStrip(x2Kind("stereoFix"), m.id)}`;
  if (d) stereoChart(d);
  labTick();
}
function stereoChart(d) {
  const svg = $("#stCorr"); if (!svg) return;
  const W = Math.max(260, svg.clientWidth || 320), H = 70, dur = (S.cur && S.cur.duration) || d.t[d.t.length - 1] || 1;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const x = t => t / dur * W, y = v => 4 + (1 - clamp(v, -1, 1)) / 2 * (H - 8);
  const pts = d.t.map((t, i) => [x(t), isNum(d.v[i]) ? y(d.v[i]) : NaN]).filter(p => !isNaN(p[1]));
  if (pts.length < 2) return;
  let h = `<line x1="0" x2="${W}" y1="${y(0)}" y2="${y(0)}" class="zero"/><line x1="0" x2="${W}" y1="${y(1)}" y2="${y(1)}" class="grid"/>`;
  h += `<polygon points="${pts[0][0]},${y(0)} ${poly(pts)} ${pts[pts.length - 1][0]},${y(0)}" class="area"/>`;
  // below zero: phase trouble
  d.t.forEach((t, i) => { if (isNum(d.v[i]) && d.v[i] < 0) h += `<rect x="${x(t).toFixed(1)}" y="${y(0)}" width="${Math.max(1.5, W / d.t.length).toFixed(1)}" height="${(y(d.v[i]) - y(0)).toFixed(1)}" class="neg"/>`; });
  h += `<polyline points="${poly(pts)}" class="ln"/><line id="stHead" y1="0" y2="${H}" class="head"/>`;
  svg.innerHTML = h; svg._x = x; svg._dur = dur; svg._W = W;
}
$("#stereoCard").addEventListener("input", e => {
  if (e.target.id === "stHz") { STE.bassHz = Number(e.target.value); $("#stHzV").textContent = STE.bassHz + " Hz"; store.monoHz = STE.bassHz; save(); }
  if (e.target.id === "stW") { STE.width = Number(e.target.value); $("#stWV").textContent = (STE.width > 0 ? "+" : "") + STE.width + "%"; }
});
$("#stereoCard").addEventListener("click", e => {
  const t = e.target, m = S.cur; if (!m) return;
  const sk = t.closest("[data-seek]"); if (sk) { e.preventDefault(); return seek(Number(sk.dataset.seek)); }
  if (t.closest("#stCorr")) { const svg = $("#stCorr"), q = svgPt(svg, e); return seek(q.x / svg._W * svg._dur); }
  if (t.closest("#stAgain")) { STE.id = null; return stereoLoad(); }
  if (t.closest("#stGo")) return x2Run("stereoFix", { song: m.id, mono_below: STE.bassHz, width: 100 + STE.width }, "Stereo fix · " + m.title);
});

// ================================================================== restore
const RST = { amount: store.restoreAmt || "medium" };
function restoreRender() {
  const card = $("#restoreCard"), m = S.cur; if (!card) return;
  const mods = caps2("mixpro").models || {}, why = x2Why("restore") || (isObj(mods.apollo) && mods.apollo.installed === false ? "The restoration model is not installed yet (download_models.sh lab)." : null);
  const lr = m && labResult(m), res = lr && lr.kind === x2Kind("restore") ? lr.result : null;
  card.innerHTML = `<div class="label-row"><b><span class="ms ic">auto_fix_high</span>Restore</b><span class="hint">clean codec artefacts, bring back smeared highs</span></div>
    ${!m || !m.has_audio ? `<p class="muted small">Select a song with audio.</p>` : why ? offBody("Generated and compressed audio can sound swirly or smeared at the top. Restore rebuilds the damaged detail with a restoration model and keeps the mix as it is.", why, ["mixpro"]) : `
    <div class="stack">How much<div class="seg small" id="rsAmt" role="radiogroup" aria-label="How much to restore">${[["light", "Light"], ["medium", "Medium"], ["strong", "Strong"]].map(([v, l]) => `<button data-v="${v}" class="${RST.amount === v ? "on" : ""}" role="radio" aria-checked="${RST.amount === v}">${l}</button>`).join("")}</div></div>
    ${res ? `<div class="muted small">This version was restored. ${resultPairs(res).slice(0, 3).map(([l, a, b]) => `${esc(l)} ${fmtVal(a)} → ${fmtVal(b)}`).join(" · ")}</div>` : ""}
    <div class="lab-go"><button class="btn filled small" id="rsGo" ${labAct(null, x2Kind("restore"))}><span class="ms">auto_fix_high</span>Restore</button><span class="muted">New version · takes a few minutes.</span></div>`}
    ${m ? labStrip(x2Kind("restore"), m.id) : ""}`;
  labTick();
}
$("#restoreCard").addEventListener("click", e => {
  const t = e.target, m = S.cur; if (!m) return;
  const a = t.closest("#rsAmt button"); if (a) { RST.amount = a.dataset.v; store.restoreAmt = RST.amount; save(); return restoreRender(); }
  if (t.closest("#rsGo")) return x2Run("restore", { song: m.id, amount: { light: 0.35, medium: 0.65, strong: 1 }[RST.amount] }, "Restore · " + m.title);
});
new ResizeObserver(() => { if (activeTab() === "mix") { const d = refNorm(REF.data); if (d) refChart(d); const s = steNorm(STE.data); if (s) stereoChart(s); } }).observe($("#pane-mix"));
