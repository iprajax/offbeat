/* OffBeat — Vocal view (vocal module): the pitch lane (sung notes as a piano-roll with the pitch curve over it,
   off-pitch notes marked with their cents, synced to the playhead), Tune / Clearer words / Change voice, and the
   voices library with its consent step. */
"use strict";
const VOC = Object.assign({ id: null, data: null, words: null, err: null, loading: false, voices: null, vErr: null, up: null, geo: null,
  strength: 70, scale: "key", maxCents: 0, clarity: "medium", duck: true, voice: "", shift: "auto", mix: 100 }, store.vocal || {});
const vocSave = () => { store.vocal = { strength: VOC.strength, scale: VOC.scale, clarity: VOC.clarity, duck: VOC.duck, voice: VOC.voice, shift: VOC.shift, mix: VOC.mix }; save(); };
const OFF_CENTS = 35;
const centsText = c => (isNum(c) ? (c > 0 ? "+" : c < 0 ? "−" : "") + Math.abs(Math.round(c)) + "¢" : "");
const hzToMidi = hz => 69 + 12 * Math.log2(hz / 440);

// one shared player for short clips (voices, pulled-out sounds); the song pauses while a clip plays
const CLIP = new Audio(); CLIP.preload = "none";
function audition(url, btn) {
  const same = CLIP.dataset.url === url && !CLIP.paused;
  $$(".clip-btn.on").forEach(b => { b.classList.remove("on"); b.querySelector(".ms").textContent = "play_arrow"; b.setAttribute("aria-pressed", "false"); });
  CLIP.pause(); if (same) return;
  if (!audio.paused) audio.pause(); seqStop();
  CLIP.dataset.url = url; CLIP.src = url; CLIP.play().catch(e => { if (e.name === "AbortError") return; CLIP.dispatchEvent(new Event("ended")); toast("Could not play that clip"); });
  if (btn) { btn.classList.add("on"); btn.querySelector(".ms").textContent = "stop"; btn.setAttribute("aria-pressed", "true"); }
}
CLIP.addEventListener("ended", () => $$(".clip-btn.on").forEach(b => { b.classList.remove("on"); b.querySelector(".ms").textContent = "play_arrow"; b.setAttribute("aria-pressed", "false"); }));
audio.addEventListener("play", () => { if (!CLIP.paused) { CLIP.pause(); CLIP.dispatchEvent(new Event("ended")); } });

async function vocalShow(force) {
  const box = $("#vocalView"), m = S.cur; if (!m) return;
  const why = labWhy("vocal", { get: "notes", model: false });
  const intro = "See every sung note against the pitch it should be, then tune it, make the words clearer, or change the voice. It needs a song with vocals; the first analysis takes about a minute.";
  if (why) { box._built = false; box.innerHTML = labEmpty("mic_external_on", "Vocal", intro, labOff(why)) + labAbout("vocal"); return; }
  if (!m.has_audio) { box._built = false; box.innerHTML = labEmpty("music_note", "No audio yet", "Render this score first — the vocal tools work on the recording."); return; }
  if (!box._built) {
    box._built = true;
    box.innerHTML = `<section class="lab-card" id="vocLaneCard"></section>
      <div class="lab-three"><section class="lab-card" id="tuneCard"></section><section class="lab-card" id="clarCard"></section><section class="lab-card" id="swapCard"></section></div>
      <section class="lab-card" id="voicesCard"></section>${labAbout("vocal")}`;
  }
  if (VOC.id !== m.id || force) {
    VOC.id = m.id; VOC.data = null; VOC.words = null; VOC.err = null; VOC.loading = true; renderVocLane();
    const sid = m.id; let data = null, err = null;
    try { data = await labGet("vocal", "notes", { song: sid }); } catch (e) { err = e.message; }
    if (!S.cur || S.cur.id !== sid) { if (VOC.id === sid) VOC.id = null; return; }
    Object.assign(VOC, { data, err, loading: false });
    if (VOC.data && (VOC.data.notes || []).some(n => n.word_index != null)) api(`/api/songs/${sid}/words`).then(w => { if (S.cur && S.cur.id === sid) { VOC.words = w.words || []; vocDraw(); } }).catch(() => { });
  }
  renderVocLane(); renderVocActions();
  if (!VOC.voices || force) voicesLoad(); else renderVoices();
  labTick();
}
const vocHas = () => !!(VOC.data && Array.isArray(VOC.data.notes) && VOC.data.notes.length);
const vocOff = () => { const d = VOC.data || {}; return (d.off && d.off.length ? d.off : (d.notes || []).filter(n => Math.abs(n.cents || 0) > OFF_CENTS)).slice().sort((a, b) => a.t0 - b.t0); };

function renderVocLane() {
  const card = $("#vocLaneCard"), m = S.cur; if (!card || !m) return;
  const whyAn = labWhy("vocal", { job: "vocal-notes", model: /rosvot|note|pitch|transcri/i, what: "note-reading model" });
  const strip = labStrip("vocal-notes", m.id);
  if (VOC.loading) { card.innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Loading the vocal notes…</div>`; return; }
  if (VOC.err) { card.innerHTML = `<div class="lab-h"><b>Pitch lane</b></div>${labErr("Could not load the vocal notes: " + VOC.err)}<div class="lab-go"><button class="btn tonal small" id="vocRetry"><span class="ms">refresh</span>Try again</button></div>`; return; }
  if (!vocHas()) {
    card.innerHTML = labEmpty("graphic_eq", "No vocal notes yet", "Analyse the vocal to see each sung note, how far off pitch it is, the singer's range and how many notes sit in the song's key. The vocal is separated from the music first.",
      `<button class="btn filled" id="vocAnalyse" ${labAct(whyAn, "vocal-notes")}><span class="ms">auto_awesome</span>Analyse vocal</button>${labOff(whyAn)}`) + strip;
    return;
  }
  const d = VOC.data, r = d.range || {}, off = vocOff(), score = to100(d.pitch_score), inKey = to100(d.in_key_pct);
  const verdict = score == null ? "" : score >= 85 ? "in tune" : score >= 70 ? "mostly in tune" : score >= 50 ? "drifts off pitch" : "often off pitch";
  const tile = (l, v, sub, cls = "") => `<div class="vstat ${cls}"><i>${l}</i><b>${v}</b><small>${sub || ""}</small></div>`;
  const vib = isObj(d.vibrato) ? [isNum(d.vibrato.rate_hz ?? d.vibrato.rate) ? num(d.vibrato.rate_hz ?? d.vibrato.rate) + " Hz" : "", isNum(d.vibrato.extent_cents ?? d.vibrato.depth_cents ?? d.vibrato.extent) ? "±" + Math.round(d.vibrato.extent_cents ?? d.vibrato.depth_cents ?? d.vibrato.extent) + "¢" : ""].filter(Boolean).join(" ") : isNum(d.vibrato) ? num(d.vibrato) : "";
  card.innerHTML = `<div class="lab-h"><b>Pitch lane</b><span class="muted">click a note to hear it</span><span class="grow"></span>
      <div class="tgroup"><button class="icon-btn small" id="vocZoomOut" aria-label="Zoom out" title="Zoom out"><span class="ms">zoom_out</span></button><button class="icon-btn small" id="vocZoomIn" aria-label="Zoom in" title="Zoom in"><span class="ms">zoom_in</span></button><button class="icon-btn small" id="vocFit" aria-label="Show the whole song" title="Whole song"><span class="ms">fit_width</span></button></div>
      <div class="tgroup"><button class="tbtn" id="vocPrev" ${off.length ? "" : "disabled"} title="Jump to the off-pitch note before the playhead"><span class="ms">chevron_left</span>Off-pitch</button><button class="tbtn" id="vocNext" ${off.length ? "" : "disabled"} title="Jump to the next off-pitch note">Off-pitch<span class="ms">chevron_right</span></button></div>
      <button class="tbtn" id="vocAnalyse" ${labAct(whyAn, "vocal-notes")} title="Read the notes again"><span class="ms">refresh</span>Analyse again</button></div>
    <div class="voc-stats">
      ${tile("Pitch score", score == null ? "—" : Math.round(score), verdict, score == null ? "" : score >= 70 ? "good" : score >= 50 ? "warn" : "bad")}
      ${tile("Range", `${noteName(r.low)} – ${noteName(r.high)}`, isNum(r.median) ? "sits around " + noteName(r.median) : "")}
      ${tile("In key", inKey == null ? "—" : Math.round(inKey) + "%", d.key ? "of notes fit " + esc(d.key) : "")}
      ${tile("Off pitch", off.length, `of ${d.notes.length} notes, by over ${OFF_CENTS}¢`, off.length ? "warn" : "good")}
      ${vib ? tile("Vibrato", esc(vib), "") : ""}
    </div>
    <div class="voc-lane" id="vocLane"><canvas id="vocCanvas" role="img" aria-label="Pitch lane: ${d.notes.length} sung notes, ${off.length} off pitch. The buttons above jump between the off-pitch notes."></canvas><div class="voc-head" id="vocHead"></div><div class="voc-tip" id="vocTip" hidden></div></div>
    <div class="voc-legend"><span><i class="lg note"></i>sung note, in tune</span><span><i class="lg off"></i>off pitch (striped, with cents: + sharp, − flat)</span><span><i class="lg line"></i>pitch of the voice</span><span><i class="lg key"></i>rows in the song's key</span></div>${strip}`;
  requestAnimationFrame(() => { vocDraw(); vocalTick(); });
}

function vocGeo(w, h) {
  const d = VOC.data, r = d.range || {};
  let lo = Infinity, hi = -Infinity;
  d.notes.forEach(n => { if (isNum(n.midi)) { lo = Math.min(lo, n.midi); hi = Math.max(hi, n.midi); } });
  if (isNum(r.low)) lo = Math.min(lo, r.low); if (isNum(r.high)) hi = Math.max(hi, r.high);
  if (!isFinite(lo)) { lo = 48; hi = 72; }
  lo = Math.floor(lo) - 2; hi = Math.ceil(hi) + 2;
  while (hi - lo < 11) { lo--; hi++; }
  const GUT = 44, TOP = 18, BOT = 18, rowH = (h - TOP - BOT) / (hi - lo + 1), v = S.view;
  return { GUT, TOP, BOT, lo, hi, rowH, w, h, x: t => GUT + (t - v.t0) / v.dur * (w - GUT), t: x => v.t0 + (x - GUT) / (w - GUT) * v.dur, y: m => TOP + (hi - m + 0.5) * rowH, m: y => hi + 0.5 - (y - TOP) / rowH };
}
function keyClasses(key) {
  const m = String(key || "").match(/^([A-G])([#b♯♭]?)\s*(m(?!aj)|min|minor)?/i); if (!m) return null;
  const root = ({ C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }[m[1].toUpperCase()] + (/[#♯]/.test(m[2]) ? 1 : /[b♭]/.test(m[2]) ? 11 : 0)) % 12;
  return new Set((m[3] ? [0, 2, 3, 5, 7, 8, 10] : [0, 2, 4, 5, 7, 9, 11]).map(i => (root + i) % 12));
}
function vocDraw() {
  const cv = $("#vocCanvas"); if (!cv || !vocHas()) return;
  clampView();
  const c = prepCanvas(cv); if (!c) return;
  const { g, w, h } = c, d = VOC.data, G = VOC.geo = vocGeo(w, h), v = S.view, t1 = v.t0 + v.dur;
  const col = n => cssv(n), mono = `10px ${col("--mono")}`, font = `10.5px ${col("--font")}`;
  const kc = keyClasses(d.key || (S.cur && S.cur.key));
  // pitch rows + note names
  for (let m = G.lo; m <= G.hi; m++) {
    const y = G.y(m) - G.rowH / 2, pc = ((m % 12) + 12) % 12, inKey = !kc || kc.has(pc);
    g.fillStyle = col(inKey ? "--s3" : "--s1"); g.globalAlpha = inKey ? 0.55 : 1; g.fillRect(G.GUT, y, w - G.GUT, G.rowH - (G.rowH > 5 ? 1 : 0)); g.globalAlpha = 1;
    if (pc === 0) { g.fillStyle = col("--line-strong"); g.fillRect(G.GUT, y + G.rowH - 1, w - G.GUT, 1); }
    if (pc === 0 || (G.rowH >= 11 && inKey) || m === G.lo || m === G.hi) { g.fillStyle = col(pc === 0 ? "--text" : "--faint"); g.font = mono; g.textBaseline = "middle"; g.textAlign = "right"; g.fillText(noteName(m), G.GUT - 6, G.y(m)); }
  }
  g.textAlign = "left";
  // sections along the top, time along the bottom
  g.font = font; g.textBaseline = "middle";
  sectionSpans().forEach(s => { if (s.t1 < v.t0 || s.t0 > t1) return; const x0 = Math.max(G.GUT, G.x(s.t0)); g.fillStyle = col("--line-strong"); g.fillRect(x0, 0, 1, h - G.BOT); g.fillStyle = col("--muted"); g.fillText(s.name, x0 + 5, 9); });
  const step = [1, 2, 5, 10, 15, 30, 60, 120].find(s => s * (w - G.GUT) / v.dur >= 70) || 120;
  g.font = mono; g.fillStyle = col("--faint");
  for (let t = Math.ceil(v.t0 / step) * step; t <= t1; t += step) { const x = G.x(t); g.fillRect(x, h - G.BOT, 1, 4); g.fillText(fmt(t), x + 3, h - 7); }
  // pitch curve of the voice
  const f0 = d.f0 || {}, hz = f0.hz || [], hop = f0.fps ? 1 / f0.fps : !f0.hop ? 0.02 : f0.hop < 1 ? f0.hop : f0.sr ? f0.hop / f0.sr : f0.hop / 1000, off0 = f0.t0 || 0;
  if (hz.length) {
    g.strokeStyle = col("--text"); g.globalAlpha = 0.6; g.lineWidth = 1.2; g.lineJoin = "round"; g.beginPath();
    const i0 = Math.max(0, Math.floor((v.t0 - off0) / hop)), i1 = Math.min(hz.length - 1, Math.ceil((t1 - off0) / hop)), skip = Math.max(1, Math.floor((i1 - i0) / (w * 2)));
    let pen = false;
    for (let i = i0; i <= i1; i += skip) { const f = hz[i]; if (!(f > 30)) { pen = false; continue; } const x = G.x(off0 + i * hop), y = G.y(hzToMidi(f)); pen ? g.lineTo(x, y) : g.moveTo(x, y); pen = true; }
    g.stroke(); g.globalAlpha = 1;
  }
  // notes
  const acc = col("--accent"), warn = col("--warn"), text = col("--text"), nh = Math.max(3, Math.min(G.rowH - 1, 14));
  d.notes.forEach(n => {
    if (n.t1 < v.t0 || n.t0 > t1 || !isNum(n.midi)) return;
    const x0 = Math.max(G.GUT, G.x(n.t0)), x1 = Math.max(x0 + 2, G.x(n.t1)), y = G.y(Math.round(n.midi)) - nh / 2, wd = x1 - x0, bad = Math.abs(n.cents || 0) > OFF_CENTS;
    g.fillStyle = bad ? warn : acc; g.globalAlpha = bad ? 0.9 : 0.78; g.beginPath(); g.roundRect ? g.roundRect(x0, y, wd, nh, Math.min(3, nh / 2)) : g.rect(x0, y, wd, nh); g.fill(); g.globalAlpha = 1;
    if (bad) {
      g.save(); g.beginPath(); g.rect(x0, y, wd, nh); g.clip(); g.strokeStyle = "rgba(0,0,0,.5)"; g.lineWidth = 1.5; g.beginPath();
      for (let k = x0 - nh; k < x1; k += 5) { g.moveTo(k, y + nh); g.lineTo(k + nh, y); } g.stroke(); g.restore();
      g.strokeStyle = text; g.lineWidth = 1; g.strokeRect(x0 + 0.5, y + 0.5, wd - 1, nh - 1);
      const yy = G.y(Math.round(n.midi) + (n.cents || 0) / 100);                 // where the voice really sat
      g.fillStyle = text; g.fillRect(x0, yy - 0.75, wd, 1.5);
      if (wd > 16) { g.font = mono; g.textBaseline = "bottom"; g.fillStyle = text; g.fillText(centsText(n.cents), x0, Math.min(y, yy) - 2); }
    }
    if (VOC.words && n.word_index != null && VOC.words[n.word_index] && wd > 26 && G.rowH >= 7) {
      const prev = d.notes[d.notes.indexOf(n) - 1];
      if (!prev || prev.word_index !== n.word_index) { g.font = font; g.textBaseline = "top"; g.fillStyle = col("--muted"); g.fillText(String(VOC.words[n.word_index].word).slice(0, Math.floor(wd / 6)), x0, y + nh + 2); }
    }
  });
  g.fillStyle = col("--s2"); g.globalAlpha = 0.001; g.fillRect(0, 0, 1, 1); g.globalAlpha = 1;
}
function vocalTick() {
  const head = $("#vocHead"); if (!head || !VOC.geo || EMO.view !== "vocal") return;
  const t = audio.currentTime || 0, D = songDur();
  if (store.follow && !audio.paused && S.view.dur < D - 0.01 && (t > S.view.t0 + S.view.dur * 0.92 || t < S.view.t0)) { S.view.t0 = Math.max(0, Math.min(D - S.view.dur, t - S.view.dur * 0.08)); vocDraw(); }
  const x = VOC.geo.x(t), vis = x >= VOC.geo.GUT - 1 && x <= VOC.geo.w + 1;
  head.style.display = vis ? "" : "none"; head.style.transform = `translateX(${x.toFixed(1)}px)`;
}
function vocNoteAt(t, m) { return (VOC.data.notes || []).find(n => t >= n.t0 && t <= n.t1 && Math.abs(Math.round(n.midi) - m) <= 0.75); }
function vocJump(dir) {
  const off = vocOff(), t = audio.currentTime || 0; if (!off.length) return;
  const n = dir > 0 ? off.find(o => o.t0 > t + 0.15) || off[0] : off.slice().reverse().find(o => o.t0 < t - 0.6) || off[off.length - 1];
  if (S.view.dur < songDur() - 0.01 && (n.t0 < S.view.t0 || n.t0 > S.view.t0 + S.view.dur)) { S.view.t0 = n.t0 - S.view.dur * 0.3; clampView(); vocDraw(); }
  seek(Math.max(0, n.t0 - 0.05)); vocalTick();
  toast(`Off pitch at ${fmtT(n.t0)}: ${centsText(n.cents)} ${n.cents > 0 ? "sharp" : "flat"}`, null, null, { ms: 1800 });
}
const vv = $("#vocalView");
vv.addEventListener("click", async e => {
  const t = e.target, m = S.cur; if (!m) return;
  if (t.closest("#vocRetry")) return vocalShow(true);
  if (t.closest("#vocAnalyse")) return labRun("vocal-notes", { song: m.id }, "Vocal notes · " + m.title);
  if (t.closest("#vocZoomIn")) { zoomBy(2); return vocDraw(), vocalTick(); }
  if (t.closest("#vocZoomOut")) { zoomBy(0.5); return vocDraw(), vocalTick(); }
  if (t.closest("#vocFit")) { S.view = { t0: 0, dur: songDur() }; return vocDraw(), vocalTick(); }
  if (t.closest("#vocPrev")) return vocJump(-1);
  if (t.closest("#vocNext")) return vocJump(1);
  if (t.closest("#vocCanvas") && VOC.geo) { const r = $("#vocCanvas").getBoundingClientRect(), x = e.clientX - r.left; if (x >= VOC.geo.GUT) { seek(VOC.geo.t(x)); vocalTick(); } return; }
  // actions
  const sc = t.closest("#tScale button"); if (sc) { VOC.scale = sc.dataset.v; vocSave(); return renderVocActions(); }
  const cl = t.closest("#cAmount button"); if (cl) { VOC.clarity = cl.dataset.v; vocSave(); return renderVocActions(); }
  if (t.closest("#tGo")) { const p = { song: m.id, strength: VOC.strength / 100, scale: VOC.scale }; if (VOC.maxCents) p.max_cents = VOC.maxCents; return labRun("vocal-tune", p, "Tune · " + m.title); }
  if (t.closest("#cGo")) return labRun("vocal-clarity", { song: m.id, amount: VOC.clarity, duck: VOC.duck }, "Clearer words · " + m.title);
  if (t.closest("#sGo")) {
    if (!VOC.voice) return toast("Pick a voice first");
    const p = { song: m.id, voice: VOC.voice, pitch_shift: VOC.shift === "auto" ? "auto" : Number(VOC.shift), mix: VOC.mix / 100 };
    return labRun("voice-swap", p, "Change voice · " + m.title);
  }
  // voices
  const play = t.closest(".clip-btn"); if (play) return audition(play.dataset.url, play);
  const del = t.closest("[data-vdel]");
  if (del) {
    const v = (VOC.voices || []).find(x => x.slug === del.dataset.vdel);
    if (!confirm(`Delete the voice “${v ? v.name : del.dataset.vdel}”? Songs already made with it keep their audio.`)) return;
    try { await labPost("vocal", "voice-delete", { voice: del.dataset.vdel }); if (VOC.voice === del.dataset.vdel) VOC.voice = ""; toast("Voice deleted"); voicesLoad(); }
    catch (err) { toast("Could not delete the voice: " + err.message, null, null, { icon: "error" }); }
    return;
  }
  if (t.closest("#vAdd")) return voiceAdd();
  if (t.closest("#vClear")) { VOC.up = null; return renderVoices(); }
});
vv.addEventListener("input", e => {
  const id = e.target.id, v = e.target.value;
  if (id === "tStrength") { VOC.strength = Number(v); $("#tStrengthVal").textContent = tuneWords(VOC.strength); vocSave(); }
  if (id === "tMax") { VOC.maxCents = Number(v); $("#tMaxVal").textContent = v + "¢"; }
  if (id === "sMix") { VOC.mix = Number(v); $("#sMixVal").textContent = v + "%"; vocSave(); }
  if (id === "vName" || id === "vConsent") voiceFormState();
});
vv.addEventListener("change", e => {
  const id = e.target.id;
  if (id === "cDuck") { VOC.duck = e.target.checked; vocSave(); }
  if (id === "sVoice") { VOC.voice = e.target.value; vocSave(); renderVocActions(); }
  if (id === "sShift") { VOC.shift = e.target.value; vocSave(); }
  if (id === "vFile" && e.target.files[0]) voiceUpload(e.target.files[0]);
  if (id === "vConsent") voiceFormState();
});
vv.addEventListener("mousemove", e => {
  const cv = e.target.closest("#vocCanvas"), tip = $("#vocTip"); if (!tip) return;
  if (!cv || !VOC.geo) { tip.hidden = true; return; }
  const r = cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, G = VOC.geo;
  if (x < G.GUT) { tip.hidden = true; return; }
  const t = G.t(x), mm = Math.round(G.m(y)), n = vocNoteAt(t, mm);
  let h = `<b class="mono">${fmtT(t)}</b>`;
  if (n) { const bad = Math.abs(n.cents || 0) > OFF_CENTS, w = VOC.words && n.word_index != null && VOC.words[n.word_index]; h += ` · <b>${noteName(n.midi)}</b> ${isNum(n.cents) ? centsText(n.cents) + (bad ? (n.cents > 0 ? " sharp" : " flat") : " · in tune") : ""}${w ? `<br>“${esc(w.word)}”` : ""}<br><small>${(n.t1 - n.t0).toFixed(2)} s · click to jump here</small>`; }
  else { const f0 = VOC.data.f0 || {}, hop = f0.fps ? 1 / f0.fps : !f0.hop ? 0.02 : f0.hop < 1 ? f0.hop : f0.sr ? f0.hop / f0.sr : f0.hop / 1000, f = (f0.hz || [])[Math.round((t - (f0.t0 || 0)) / hop)]; h += f > 30 ? ` · voice at ${noteName(hzToMidi(f))} ${centsText((hzToMidi(f) - Math.round(hzToMidi(f))) * 100)}` : ` · ${noteName(mm)} row`; }
  tip.innerHTML = h; tip.hidden = false;
  tip.style.left = Math.min(r.width - 190, x + 12) + "px"; tip.style.top = Math.max(4, y - 48) + "px";
});
vv.addEventListener("mouseleave", () => { const tip = $("#vocTip"); if (tip) tip.hidden = true; });
vv.addEventListener("wheel", e => {
  if (!e.target.closest("#vocLane") || !vocHas() || !VOC.geo) return;
  const r = $("#vocCanvas").getBoundingClientRect();
  if (e.ctrlKey || e.metaKey) { e.preventDefault(); zoomBy(Math.exp(-e.deltaY * 0.01), VOC.geo.t(e.clientX - r.left)); vocDraw(); vocalTick(); }
  else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) { e.preventDefault(); S.view.t0 += (e.shiftKey ? e.deltaY : e.deltaX) / (r.width - VOC.geo.GUT) * S.view.dur; clampView(); vocDraw(); vocalTick(); }
}, { passive: false });
new ResizeObserver(() => { if (EMO.view === "vocal" && vocHas()) { vocDraw(); vocalTick(); } }).observe(vv);

// ------------------------------------------------------------------ Tune · Clearer words · Change voice
const tuneWords = s => `${s}% · ${s <= 30 ? "gentle" : s <= 65 ? "natural" : s <= 85 ? "firm" : "hard, robotic"}`;
function renderVocActions() {
  const m = S.cur; if (!m || !$("#tuneCard")) return;
  const d = VOC.data || {}, q = S.qc || m.qc || {}, key = d.key || m.key || "";
  const whyT = labWhy("vocal", { job: "vocal-tune", model: /rosvot|note|pitch|transcri/i, what: "note-reading model" });
  const whyC = labWhy("vocal", { job: "vocal-clarity", model: false });
  const whyS = labWhy("vocal", { job: "voice-swap", model: /svc|voice|soulx|swap|convert/i, what: "voice model" }) || (!(VOC.voices || []).length ? "Add a voice to the library below first." : !VOC.voice ? "Pick a voice." : null);
  $("#tuneCard").innerHTML = `<div class="lab-h"><b>Tune</b><span class="muted">pull off-pitch notes into place</span></div>
    <label class="stack">Strength <span class="mono" id="tStrengthVal">${tuneWords(VOC.strength)}</span><input type="range" id="tStrength" min="0" max="100" step="5" value="${VOC.strength}"></label>
    <div class="stack">Pull notes to<div class="seg small" id="tScale" role="radiogroup" aria-label="Pull notes to"><button data-v="key" class="${VOC.scale === "key" ? "on" : ""}" role="radio" aria-checked="${VOC.scale === "key"}" title="Only the notes of the song's key">The song's key${key ? " · " + esc(key) : ""}</button><button data-v="chromatic" class="${VOC.scale === "chromatic" ? "on" : ""}" role="radio" aria-checked="${VOC.scale === "chromatic"}" title="The nearest of all twelve notes — safer for ragas and bent notes">Nearest note</button></div></div>
    <label class="stack">Leave slides alone beyond <span class="mono" id="tMaxVal">${VOC.maxCents ? VOC.maxCents + "¢" : "automatic"}</span><input type="range" id="tMax" min="40" max="200" step="10" value="${VOC.maxCents || 100}" title="Notes further off than this are treated as slides and ornaments, and left as sung"></label>
    <div class="lab-go"><button class="btn filled small" id="tGo" ${labAct(whyT, "vocal-tune")}><span class="ms">tune</span>Tune vocal</button><span class="muted">New version.</span></div>${labOff(whyT)}${labStrip("vocal-tune", m.id)}`;
  $("#clarCard").innerHTML = `<div class="lab-h"><b>Clearer words</b><span class="muted">bring the voice forward</span></div>
    <div class="stack">How much<div class="seg small" id="cAmount" role="radiogroup" aria-label="How much">${[["light", "Light"], ["medium", "Medium"], ["strong", "Strong"]].map(([v, l]) => `<button data-v="${v}" class="${VOC.clarity === v ? "on" : ""}" role="radio" aria-checked="${VOC.clarity === v}">${l}</button>`).join("")}</div></div>
    <label class="check"><input type="checkbox" id="cDuck" ${VOC.duck ? "checked" : ""}> Duck the music under the voice <small>1–2 dB</small></label>
    <div class="muted small">${isNum(q.lyric_match) ? `Right now the take check understands <b>${Math.round(q.lyric_match)}%</b> of the words. ` : ""}Cleans rumble, softens harsh “s” sounds, adds presence and evens the level, then checks the words again.</div>
    <div class="lab-go"><button class="btn filled small" id="cGo" ${labAct(whyC, "vocal-clarity")}><span class="ms">record_voice_over</span>Make words clearer</button><span class="muted">New version.</span></div>${labOff(whyC)}${labStrip("vocal-clarity", m.id)}`;
  const vs = VOC.voices || [];
  $("#swapCard").innerHTML = `<div class="lab-h"><b>Change voice</b><span class="muted">same performance, another voice</span></div>
    <label class="stack">Voice<select id="sVoice" ${vs.length ? "" : "disabled"}>${vs.length ? `<option value="">Pick a voice…</option>` + vs.map(v => `<option value="${esc(v.slug)}" ${v.slug === VOC.voice ? "selected" : ""}>${esc(v.name || v.slug)}</option>`).join("") : "<option>No voices yet — add one below</option>"}</select></label>
    <div class="row2"><label class="stack">Pitch<select id="sShift"><option value="auto" ${VOC.shift === "auto" ? "selected" : ""}>Automatic (fit the voice)</option>${[-12, -7, -5, -3, -2, -1, 0, 1, 2, 3, 5, 7, 12].map(n => `<option value="${n}" ${String(VOC.shift) === String(n) ? "selected" : ""}>${n === 0 ? "As sung" : (n > 0 ? "+" : "−") + Math.abs(n) + " semitone" + (Math.abs(n) > 1 ? "s" : "")}</option>`).join("")}</select></label>
      <label class="stack">New voice amount <span class="mono" id="sMixVal">${VOC.mix}%</span><input type="range" id="sMix" min="0" max="100" step="5" value="${VOC.mix}" title="100% is all new voice; lower keeps some of the original underneath"></label></div>
    <div class="muted small">The result is marked “voice changed” in Release. Singing the melody again from written notes is <b>not available for Hindi or Punjabi</b> (that tool only sings Mandarin, English and Cantonese); this keeps the original performance and changes the voice.</div>
    <div class="lab-go"><button class="btn filled small" id="sGo" ${labAct(whyS, "voice-swap")}><span class="ms">switch_account</span>Change voice</button><span class="muted">New version.</span></div>${labOff(whyS)}${labStrip("voice-swap", m.id)}`;
}

// ------------------------------------------------------------------ voices library
async function voicesLoad() {
  if (!labHas("vocal", "get", "voices") && !(LAB.mock && LAB.mock["GET vocal/voices"])) { VOC.voices = []; VOC.vErr = null; renderVoices(); return; }
  try { VOC.voices = (await labGet("vocal", "voices")).voices || []; VOC.vErr = null; } catch (e) { VOC.voices = VOC.voices || []; VOC.vErr = e.message; }
  if (VOC.voice && !VOC.voices.some(v => v.slug === VOC.voice)) VOC.voice = "";
  renderVoices(); renderVocActions(); labTick();
}
function renderVoices() {
  const card = $("#voicesCard"); if (!card) return;
  const vs = VOC.voices || [], why = labWhy("vocal", { post: "voice-add", model: false }), up = VOC.up;
  const keep = card.querySelector("#vName") ? { n: $("#vName").value, t: $("#vNotes").value, c: $("#vConsent").checked } : { n: "", t: "", c: false };
  card.innerHTML = `<div class="lab-h"><b>Voices</b><span class="muted">recordings you can use with Change voice</span></div>
    ${VOC.vErr ? labErr("Could not load the voices: " + VOC.vErr) : ""}
    <div class="voice-list">${vs.length ? vs.map(v => `<div class="frow voice"><button class="icon-btn small clip-btn" data-url="${esc(v.url || "")}" aria-label="Play ${esc(v.name || v.slug)}" aria-pressed="false" ${v.url ? "" : "disabled"}><span class="ms">play_arrow</span></button>
        <span class="nm"><b>${esc(v.name || v.slug)}</b>${v.notes ? ` <span class="muted">${esc(v.notes)}</span>` : ""}</span><small>${(v.warnings || []).map(w => `<span class="ms" role="img" aria-label="${esc(w)}" title="${esc(w)}">info</span> `).join("")}${isNum(v.dur) ? fmt(v.dur) : ""}${isNum(v.median_midi) ? " · around " + noteName(v.median_midi) : ""}${v.created ? " · " + ago(v.created) : ""}</small>
        <button class="icon-btn small" data-vdel="${esc(v.slug)}" aria-label="Delete the voice ${esc(v.name || v.slug)}" title="Delete" ${labHas("vocal", "post", "voice-delete") ? "" : "disabled"}><span class="ms">delete</span></button></div>`).join("")
      : `<div class="muted">No voices yet. Add a clean recording of one voice singing or speaking for 10–60 seconds, without music behind it.</div>`}</div>
    <div class="voice-add">
      <div class="dropzone small" id="vDrop"><span class="ms">mic</span><div>${up ? (up.busy ? "Uploading " + esc(up.name) + "…" : `<b>${esc(up.name)}</b> is ready <button class="text-btn" id="vClear" type="button"><span class="ms">close</span>Remove</button>`) : `<b>Add a voice</b> — drop a recording or <label class="link">browse<input type="file" id="vFile" accept="audio/*" hidden></label>`}</div></div>
      <div class="row2"><label class="stack">Name<input type="text" id="vName" maxlength="40" placeholder="My voice — warm" value="${esc(keep.n)}"></label><label class="stack">Notes (optional)<input type="text" id="vNotes" maxlength="120" placeholder="recorded on my phone, quiet room" value="${esc(keep.t)}"></label></div>
      <label class="check consent"><input type="checkbox" id="vConsent" ${keep.c ? "checked" : ""} required aria-required="true"> This is my voice, or I have permission to use it.</label>
      <div class="lab-go"><button class="btn tonal small" id="vAdd" ${why ? `disabled data-off="1"` : ""}><span class="ms">person_add</span>Add voice</button><span class="muted" id="vWhy"></span></div>${labOff(why)}
    </div>`;
  dropZone($("#vDrop"), voiceUpload);
  voiceFormState();
}
function voiceFormState() {
  const b = $("#vAdd"); if (!b || b.dataset.off === "1") return;
  const up = VOC.up && !VOC.up.busy, name = $("#vName").value.trim(), ok = $("#vConsent").checked;
  b.disabled = !(up && name && ok);
  $("#vWhy").textContent = !VOC.up ? "Add a recording first." : VOC.up.busy ? "Uploading…" : !name ? "Give the voice a name." : !ok ? "Tick the box to confirm you may use this voice." : "";
}
async function voiceUpload(f) {
  if (!/^audio\//.test(f.type) && !/\.(wav|mp3|m4a|flac|aac|ogg|aiff?)$/i.test(f.name)) return toast("That is not an audio file");
  VOC.up = { name: f.name, busy: true }; renderVoices();
  try { const j = await uploadFile(f); VOC.up = { name: f.name, upload: j.upload }; const n = $("#vName"); if (n && !n.value) n.value = f.name.replace(/\.\w+$/, "").replace(/[_-]+/g, " ").slice(0, 40); }
  catch (e) { VOC.up = null; toast("Upload failed: " + e.message, null, null, { icon: "error" }); }
  renderVoices();
}
async function voiceAdd() {
  if (!VOC.up || !VOC.up.upload) return;
  if (!$("#vConsent").checked) return toast("Tick the box to confirm you may use this voice");
  const b = $("#vAdd"), body = { upload: VOC.up.upload, name: $("#vName").value.trim(), consent: true, notes: $("#vNotes").value.trim() || undefined };
  b.disabled = true;
  try {
    const r = await labPost("vocal", "voice-add", body);
    VOC.up = null; VOC.voice = r.voice || VOC.voice; vocSave();
    $("#vName").value = ""; $("#vNotes").value = ""; $("#vConsent").checked = false;
    toast(`Voice added: ${body.name}`, null, null, { icon: "person_add" }); await voicesLoad();
  } catch (e) { $("#vWhy").textContent = ""; toast("Could not add the voice: " + e.message, null, null, { icon: "error", ms: 8000 }); voiceFormState(); }
}
LAB.done["vocal-notes"] = async j => {
  if (S.cur && j.song === S.cur.id) { VOC.id = null; if (EMO.view === "vocal") await vocalShow(true); }
  const sc = to100((j.result || {}).pitch_score);
  toast(`Vocal notes ready${sc != null ? " · pitch score " + Math.round(sc) : ""}`, S.cur && j.song === S.cur.id && EMO.view === "vocal" ? null : "Open", async () => { atlasClose(); if (!S.cur || S.cur.id !== j.song) await selectSong(j.song); emoSetView("vocal"); }, { icon: "graphic_eq" });
};
