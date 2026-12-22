/* OffBeat — Emotion view: the emotion map (the song's path through valence × arousal, drawn in 2D with D3 by
   emochart.js), the HUD, the timeline / groove / harmony / shape cards, compare overlay, analyze job, library badges.
   Uses the studio's own <audio> element as the clock; never creates a second player. No WebGL and no animation loop of
   its own: the app's playback tick (only while audio plays, paused by the browser on hidden tabs) moves the playhead. */
"use strict";
const EMO_WORDS = ["pleased", "happy", "excited", "energised", "intense", "tense", "agitated", "distressed",
  "sad", "melancholic", "gloomy", "weary", "still", "relaxed", "calm", "content"];
const STEM_COLS = { vocals: "#ffe0b8", drums: "#ff8a6b", bass: "#e0562c", guitar: "#f5b041", piano: "#f2e6d0", other: "#c9a27a" };
const EMO_RAMP = [[0, [91, 43, 20]], [0.3, [176, 69, 26]], [0.55, [231, 102, 36]], [0.78, [247, 166, 90]], [1, [255, 227, 189]]];
const A_COL = "#e76624", V_COL = "#00a888", CMP_COL = "#b9a58c";
const EMO = {
  view: ["emotion", "vocal", "groove", "edit"].includes(store.view) ? store.view : "arrange", sub: "map", id: null, data: null, prep: null, cache: new Map(),
  cmp: null, cmpId: "", map: null, tl: null, full: false, job: null, hud: {}, step: -1, drawnFor: "", err: null,
};

function emoRamp(f) {
  f = Math.max(0, Math.min(1, f));
  for (let i = 1; i < EMO_RAMP.length; i++) if (f <= EMO_RAMP[i][0]) {
    const [f0, c0] = EMO_RAMP[i - 1], [f1, c1] = EMO_RAMP[i], k = (f - f0) / (f1 - f0 || 1);
    return c0.map((c, j) => Math.round(c + (c1[j] - c) * k));
  }
  return EMO_RAMP[EMO_RAMP.length - 1][1];
}
const rgb = c => `rgb(${c[0]},${c[1]},${c[2]})`;
function emoWord(v, a, short) {
  const r = Math.hypot(v, a); if (r < 0.12) return "neutral";
  let ang = Math.atan2(a, v) * 180 / Math.PI; if (ang < 0) ang += 360;
  const w = EMO_WORDS[Math.round(ang / 22.5) % 16];
  return !short && r < 0.3 ? "mildly " + w : w;
}
const sgn = x => (x >= 0 ? "+" : "−") + Math.abs(x).toFixed(2);

// ------------------------------------------------------------------ data
async function emoFetch(id) {
  if (EMO.cache.has(id)) return EMO.cache.get(id);
  const m = (S.cur && S.cur.id === id) ? S.cur : S.songs.find(x => x.id === id);
  if (!m || !m.has_analysis) return null;          // nothing to fetch: no 404 noise
  let d = null;
  try { const r = await fetch(`/files/songs/${id}/analysis.json`, { cache: "no-store" }); if (r.ok) d = await r.json(); } catch { }
  if (!d || !d.trajectory) { try { d = await api(`/api/songs/${id}/analysis`); } catch { } }
  d = d && Array.isArray(d.trajectory) && d.trajectory.length > 1 ? d : null;
  if (d) EMO.cache.set(id, d);
  return d;
}
// clean + index the analysis once per song
function emoPrep(d, dur) {
  const tr = d.trajectory.filter(p => isFinite(p.v) && isFinite(p.a) && isFinite(p.t));
  dur = dur || d.duration || tr[tr.length - 1].t;
  const sections = (d.sections || []).map(s => Object.assign({}, s, { t0: Math.max(0, Math.min(dur, s.t0)), t1: Math.max(0, Math.min(dur, s.t1 ?? dur)) })).filter(s => s.t1 - s.t0 >= 1);
  return { tr, dur, sections, chords: d.chords || [], lyrics: d.lyrics || [], events: d.events || [] };
}
function emoAt(P, t) {
  const tr = P.tr, n = tr.length;
  if (t <= tr[0].t) return tr[0]; if (t >= tr[n - 1].t) return tr[n - 1];
  let lo = 0, hi = n - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (tr[m].t <= t) lo = m; else hi = m; }
  const a = tr[lo], b = tr[hi], f = (t - a.t) / (b.t - a.t || 1), L = {};
  for (const k in (a.layers || {})) L[k] = a.layers[k] * (1 - f) + ((b.layers || {})[k] ?? a.layers[k]) * f;
  return { t, v: a.v + (b.v - a.v) * f, a: a.a + (b.a - a.a) * f, loud: (a.loud ?? -30) + ((b.loud ?? -30) - (a.loud ?? -30)) * f, word: f < 0.5 ? a.word : b.word, layers: L };
}
const spanAt = (arr, t, k0, k1) => arr.find(x => t >= x[k0] && t < x[k1]);

// ------------------------------------------------------------------ view switching
// song views: arrange | vocal | groove | emotion (vocal and groove are drawn by lab-vocal.js / lab-groove.js)
function emoSetView(v, opts) {
  EMO.view = ["emotion", "vocal", "groove", "edit"].includes(v) ? v : "arrange"; store.view = EMO.view; save();
  const emo = EMO.view === "emotion", arr = EMO.view === "arrange";
  $$("#viewSwitch button").forEach(b => { const on = b.dataset.view === EMO.view; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
  const hasAudio = S.cur && S.cur.has_audio;
  $("#arrange").hidden = !arr || !hasAudio;
  $("#emotionView").hidden = !emo;
  $("#vocalView").hidden = EMO.view !== "vocal"; $("#grooveView").hidden = EMO.view !== "groove"; $("#editView").hidden = EMO.view !== "edit";
  $("#takes").classList.toggle("emo-hide", !arr);
  $(".lower").hidden = !arr;
  if (emo) { emoSetSub(EMO.sub); }
  else { if (EMO.full) emoFullscreen(false); if (arr && typeof arrangeSong === "function") arrangeSong(); }
  if (typeof labViewChanged === "function") labViewChanged(EMO.view);
}
// pages inside the Emotion view: map | arc | understand (each draws only while it is showing)
function emoSetSub(sub) {
  EMO.sub = ["arc", "understand"].includes(sub) ? sub : "map";
  $$("#emoSub button").forEach(b => { const on = b.dataset.sub === EMO.sub; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
  $("#emoMap").hidden = EMO.sub !== "map"; $("#emoArc").hidden = EMO.sub !== "arc"; $("#emoUnderstand").hidden = EMO.sub !== "understand";
  if (EMO.sub !== "map" && EMO.full) emoFullscreen(false);
  emoLoad();
  if (typeof labEmoSub === "function") labEmoSub(EMO.sub);
}
$("#emoSub").onclick = e => { const b = e.target.closest("button[data-sub]"); if (b) emoSetSub(b.dataset.sub); };
$("#viewSwitch").onclick = e => { const b = e.target.closest("button[data-view]"); if (b) emoSetView(b.dataset.view); };
function emoToggle() { if (!S.cur) return; emoSetView(EMO.view === "emotion" ? "arrange" : "emotion"); }
function emoFullscreen(on) {
  if (!S.cur) return;
  if (on === undefined) on = !EMO.full;
  if (on && EMO.view !== "emotion") emoSetView("emotion");
  if (on && EMO.sub !== "map") emoSetSub("map");
  EMO.full = on;
  const el = $("#emotionView");
  el.classList.toggle("emo-full", on); document.body.classList.toggle("emo-fs", on);
  $("#emoFull .ms").textContent = on ? "fullscreen_exit" : "fullscreen";
  $("#emoFull").setAttribute("aria-label", on ? "Exit fullscreen" : "Fullscreen");
  try {
    if (on && !document.fullscreenElement && el.requestFullscreen) el.requestFullscreen().catch(() => { });
    if (!on && document.fullscreenElement) document.exitFullscreen().catch(() => { });
  } catch { }
  EMO.drawnFor = ""; requestAnimationFrame(() => emoRender2D());
}
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement && EMO.full) emoFullscreen(false); });

// ------------------------------------------------------------------ song changes / loading
function emoSongChanged() {
  const m = S.cur; if (!m) return;
  if (m.id !== EMO.id) { EMO.id = m.id; EMO.data = null; EMO.prep = null; EMO.step = -1; EMO.hud = {}; EMO.map = null; EMO.tl = null; EMO.drawnFor = ""; }
  $("#emoChip").innerHTML = m.emotion ? `<span class="ms">blur_on</span>${esc(emoWord(m.emotion.v_mean, m.emotion.a_mean, true))}` : "";
  $("#emoChip").title = m.emotion ? `Emotion map: mostly ${emoWord(m.emotion.v_mean, m.emotion.a_mean)} · valence ${sgn(m.emotion.v_mean)} · arousal ${sgn(m.emotion.a_mean)} · path ${m.emotion.path_length}` : "";
  emoSetView(EMO.view);
}
// only the Map page draws here (Arc and Understand draw themselves when shown): fetch once, draw once, then tick
async function emoLoad() {
  const m = S.cur; if (!m || EMO.view !== "emotion" || EMO.sub !== "map") return;
  emoCompareOptions();
  if (!m.has_audio) { $("#emoLoading").hidden = true; return emoEmpty("score"); }
  const id = m.id;
  if (!(EMO.data && EMO.id === id)) {
    $("#emoLoading").hidden = false;
    const d = await emoFetch(id);
    if (!S.cur || S.cur.id !== id) return;
    $("#emoLoading").hidden = true;
    if (!d) { emoEmpty("none"); emoRender2D(); return; }
    EMO.data = d; EMO.prep = emoPrep(d, m.duration); EMO.drawnFor = "";
  }
  emoEmpty(null); emoLegend(); emoRender2D();
}
function emoEmpty(kind) {
  const box = $("#emoEmpty");
  $("#emotionView").classList.toggle("is-empty", !!kind);
  if (!kind) { box.hidden = true; return; }
  box.hidden = false;
  if (kind === "score") { box.innerHTML = `<span class="ms big">music_note</span><b>No audio yet</b><p>Render this score first — the emotion map is measured from the audio.</p>`; return; }
  const job = emoJobFor(S.cur.id);
  box.innerHTML = `<span class="ms big">blur_on</span><b>No emotion map yet</b>
    <p>Analyze the mix: stems, groove, chords and a second-by-second valence / arousal path. Takes about a minute per minute of audio.</p>
    <button class="btn filled" id="emoAnalyze"${job ? " disabled" : ""}><span class="ms">auto_awesome</span>${job ? "Analyzing…" : "Analyze emotion"}</button>
    <div class="emo-prog" id="emoProg"${job ? "" : " hidden"}><div class="bar"><i></i></div><span class="mono"></span></div>`;
  $("#emoAnalyze").onclick = emoAnalyze;
  emoProgress();
}
const emoJobFor = id => labBusy(["analyze"], id);
async function emoAnalyze() {
  if (!S.cur) return;
  const b = $("#emoAnalyze"); if (b) { b.disabled = true; b.lastChild.textContent = "Starting…"; }
  const job = await submit("analyze", { song: S.cur.id }, "Emotion · " + S.cur.title);
  if (!job) { if (b) { b.disabled = false; b.lastChild.textContent = "Analyze emotion"; } return; }
  emoProgress();
}
function emoProgress() {
  const p = $("#emoProg"); if (!p || !S.cur) return;
  const j = emoJobFor(S.cur.id); if (!j) return;
  p.hidden = false;
  p.querySelector(".bar i").style.width = Math.round((j.progress || 0) * 100) + "%";
  p.querySelector("span").textContent = j.status === "queued" ? "Queued — waiting for the engine" : `${j.stage || "Starting"}${j.eta != null ? " · ~" + fmt(j.eta) : ""}`;
}
// called by the job poller when an analyze job finishes
async function emoJobDone(j) {
  const sid = (j.result || {}).song || j.song, cur = S.cur;
  EMO.cache.delete(sid);
  const m = cur && cur.id === sid && await api("/api/songs/" + sid).catch(() => cur);
  if (m && S.cur.id === sid) {
    S.cur = m; EMO.id = null; emoSongChanged();
    if (typeof labEmoSub === "function" && EMO.view === "emotion") labEmoSub(EMO.sub, true);
    toast("Emotion map ready", EMO.view === "emotion" ? null : "Open", () => emoSetView("emotion"), { icon: "blur_on" });
  } else toast("Emotion map ready: " + (j.title || ""), "Open", async () => { await selectSong(sid); emoSetView("emotion"); }, { icon: "blur_on" });
}

// ------------------------------------------------------------------ playback tick (called from app.js tickOnce: only while playing, or once on seek/pause)
function emoVisible() { return EMO.view === "emotion" && EMO.sub === "map" && !document.hidden && !$("#emotionView").hidden && !!S.cur && !!EMO.prep; }
function emoTick() {
  if (!emoVisible()) return;
  const t = audio.currentTime || 0;
  if (EMO.map) EMO.map.tick(t);
  if (EMO.tl) EMO.tl.head(t);
  emoHud(t, !audio.paused);
  emoTick2D(t);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) emoTick(); });

// ------------------------------------------------------------------ HUD
function setTxt(id, v) { if (EMO.hud[id] !== v) { EMO.hud[id] = v; const el = document.getElementById(id); if (el) el.textContent = v; } }
function emoHud(t, playing) {
  const P = EMO.prep, p = emoAt(P, t);
  const sec = spanAt(P.sections, t, "t0", "t1"), ch = P.chords.find(c => t >= c[0] && t < c[1]);
  const ly = P.lyrics.find(l => t >= l.t0 && t < l.t1), ev = P.events.find(e => t >= e.t0 && t <= e.t1);
  setTxt("hudSec", sec ? sec.section : "—");
  setTxt("hudWord", p.word || emoWord(p.v, p.a));
  setTxt("hudV", sgn(p.v)); setTxt("hudA", sgn(p.a));
  const vb = $("#hudVb"), ab = $("#hudAb");
  vb.style.left = (p.v < 0 ? 50 + p.v * 50 : 50) + "%"; vb.style.width = Math.abs(p.v) * 50 + "%";
  ab.style.left = (p.a < 0 ? 50 + p.a * 50 : 50) + "%"; ab.style.width = Math.abs(p.a) * 50 + "%";
  setTxt("hudLyric", ly ? ly.text : "");
  setTxt("hudChord", ch ? ch[2] : "—");
  setTxt("hudTime", `${fmtT(t)} / ${fmtT(curDur())}`);
  setTxt("hudEv", ev ? ev.kind : "");
  $("#hudEv").hidden = !ev;
  setTxt("emoPlayIcon", playing ? "pause" : "play_arrow");
  const L = p.layers || {};
  for (const k in STEM_COLS) {
    const el = EMO.legend && EMO.legend[k]; if (!el) continue;
    const db = L[k] ?? -90, lev = Math.max(0, Math.min(1, (db + 60) / 45));
    el.bar.style.width = Math.round(lev * 100) + "%"; const txt = db < -59 ? "—" : Math.round(db) + " dB";
    if (el.db.textContent !== txt) el.db.textContent = txt;
    el.row.classList.toggle("quiet", lev < 0.05);
  }
}
function emoLegend() {
  const box = $("#emoLegend"); EMO.legend = {};
  const L = (EMO.prep && EMO.prep.tr[0] && EMO.prep.tr[0].layers) || {};
  box.innerHTML = `<div class="lg-h">Layers</div>` + Object.keys(STEM_COLS).filter(k => k in L).map(k =>
    `<div class="lg-row" data-k="${k}"><i class="sw" style="background:${STEM_COLS[k]}"></i><span class="nm">${k}</span><span class="lv"><i></i></span><span class="db mono">—</span></div>`).join("")
    + `<div class="lg-h lg-paths">Paths</div><div class="lg-row"><i class="sw line" style="background:${rgb(emoRamp(0.7))}"></i><span class="nm" title="${esc(S.cur ? S.cur.title : "")}">${esc(S.cur ? S.cur.title : "")}</span></div>`
    + (EMO.cmp ? `<div class="lg-row"><i class="sw line dim" style="background:${CMP_COL}"></i><span class="nm" title="${esc(EMO.cmp.title)}">${esc(EMO.cmp.title)}</span></div>` : "");
  $$(".lg-row[data-k]", box).forEach(r => (EMO.legend[r.dataset.k] = { row: r, bar: r.querySelector(".lv i"), db: r.querySelector(".db") }));
}
function emoTipAt(tip, e) { tip.hidden = false; tip.style.left = Math.min(innerWidth - 230, e.clientX + 14) + "px"; tip.style.top = (e.clientY - 56) + "px"; }
function emoMapHover(p, e) {
  const tip = $("#emoTip2");
  if (!p || !EMO.prep) { tip.hidden = true; return; }
  const sec = spanAt(EMO.prep.sections, p.t, "t0", "t1");
  tip.innerHTML = `<b class="mono">${fmt(p.t)}</b>${sec ? " · " + esc(sec.section) : ""}<br>${esc(p.word || emoWord(p.v, p.a))} · V ${sgn(p.v)} · A ${sgn(p.a)}<br><small>click to jump here</small>`;
  emoTipAt(tip, e);
}
$("#emoPlay").onclick = () => togglePlay();
$("#emoFull").onclick = () => emoFullscreen();

// ------------------------------------------------------------------ compare
function emoCompareOptions() {
  const sel = $("#emoCompare"), cur = S.cur ? S.cur.id : "";
  const list = S.songs.filter(s => s.has_analysis && s.id !== cur);
  const extra = EMO.cmpExtra ? `<option value="url:${esc(EMO.cmpExtra.url)}">${esc(EMO.cmpExtra.title)}</option>` : "";
  sel.title = list.length || extra ? "Overlay another song's emotion path" : "No other songs have an emotion map yet";
  sel.innerHTML = `<option value="">${list.length || extra ? "Compare with…" : "Compare…"}</option>` + list.map(s => `<option value="${s.id}">${esc(s.title)}</option>`).join("") + extra;
  if (![...sel.options].some(o => o.value === EMO.cmpId)) { EMO.cmpId = ""; EMO.cmp = null; }      // the compared song is the open one now, or deleted
  sel.value = EMO.cmpId || "";
  sel.disabled = !list.length && !extra;
}
$("#emoCompare").onchange = () => emoCompare($("#emoCompare").value);
async function emoCompare(v) {
  EMO.cmpId = v || ""; EMO.drawnFor = "";
  if (!v) { EMO.cmp = null; emoLegend(); emoRender2D(); return; }
  let d, title, url;
  if (v.startsWith("url:")) { url = v.slice(4); try { d = await (await fetch(url)).json(); } catch { } title = (EMO.cmpExtra && EMO.cmpExtra.title) || (d && d.title) || "Reference"; }
  else { d = await emoFetch(v); const s = S.songs.find(x => x.id === v); title = s ? s.title : "another song"; }
  if (EMO.cmpId !== v) return;
  if (!d || !d.trajectory) { toast("That song's emotion map could not be loaded"); EMO.cmpId = ""; emoCompareOptions(); return; }
  EMO.cmp = { d, title, url, prep: emoPrep(d) };
  emoCompareOptions(); emoLegend(); emoRender2D();
}

// ------------------------------------------------------------------ drawing (once per song / size / compare change)
async function emoRender2D() {
  const P = EMO.prep, has = !!P;
  $("#emoPanel").hidden = !has;
  if (!has || EMO.view !== "emotion" || EMO.sub !== "map") return;
  try { await needD3(); } catch (e) { EMO.err = e.message; $("#emoNo3d").hidden = false; return; }
  if (EMO.prep !== P) return;
  const svg = $("#emoMapSvg"), key = [S.cur.id, EMO.cmpId, svg.clientWidth, svg.clientHeight, $("#emoTl").clientWidth].join("|");
  if (key === EMO.drawnFor && EMO.map) return emoTick();
  EMO.drawnFor = key;
  const tl = $("#emoHud .hud-tl").getBoundingClientRect(), sr = svg.getBoundingClientRect();
  EMO.map = emoMapChart(svg, P, EMO.cmp && EMO.cmp.prep, { seek: t => seek(t), hover: emoMapHover, avoid: tl.width ? tl.right - sr.left : 0 });
  emoTimeline(); emoGroove(); emoHarmony(); emoStats();
  EMO.hot = null; emoTick();
}
function emoTimeline() {
  const P = EMO.prep, c = EMO.cmp && EMO.cmp.prep ? EMO.cmp.prep.tr.filter(p => p.t <= P.dur) : null;
  const lines = [];
  if (c) lines.push({ pts: c.map(p => [p.t, p.a]), color: A_COL, width: 1.3, dash: "4 3", opacity: 0.45 }, { pts: c.map(p => [p.t, p.v]), color: V_COL, width: 1.3, dash: "4 3", opacity: 0.45 });
  lines.push({ pts: P.tr.map(p => [p.t, p.a]), color: A_COL }, { pts: P.tr.map(p => [p.t, p.v]), color: V_COL });
  EMO.tl = timeChart($("#emoTl"), {
    dur: P.dur, h: 190, sections: P.sections.map(s => ({ t0: s.t0, t1: s.t1, name: s.section })), lines,
    events: P.events.map(e => ({ t: (e.t0 + e.t1) / 2, up: (e.da || 0) > 0.05, title: `${e.kind} · ${fmt(e.t0)}–${fmt(e.t1)}` })),
    onClick: t => seek(t),
    onHover: (t, e) => {
      const tip = $("#emoTip2"); if (t == null || !EMO.prep) { tip.hidden = true; return; }
      const p = emoAt(EMO.prep, t), sec = spanAt(EMO.prep.sections, t, "t0", "t1");
      let extra = ""; if (EMO.cmp && EMO.cmp.prep) { const q = emoAt(EMO.cmp.prep, t); extra = `<br><span class="muted">${esc(EMO.cmp.title)}: V ${sgn(q.v)} · A ${sgn(q.a)}</span>`; }
      tip.innerHTML = `<b class="mono">${fmt(t)}</b> · ${esc(sec ? sec.section : "")} · ${esc(p.word || "")}<br><span style="color:${A_COL}">A ${sgn(p.a)}</span> · <span style="color:${V_COL}">V ${sgn(p.v)}</span> · ${Math.round(p.loud)} dB${extra}`; emoTipAt(tip, e);
    },
  });
  $("#emoTlLegend").innerHTML = `<span><i class="sw" style="background:${A_COL}"></i>arousal</span><span><i class="sw" style="background:${V_COL}"></i>valence</span>${EMO.cmp ? `<span><i class="sw dash"></i>${esc(EMO.cmp.title)}</span>` : ""}<span><span class="tri">▲</span> build · <span style="color:#a0806a">▲</span> release</span>`;
}
function emoGroove() {
  const g = (EMO.data && EMO.data.groove) || {}, rows = Object.keys(g).filter(k => g[k] && Array.isArray(g[k].grid));
  const steps = g.grid_steps || 16;
  $("#emoGroove").innerHTML = rows.length ? rows.map(k => `<div class="gr-row"><span class="gr-l">${esc(k)}</span>${g[k].grid.slice(0, steps).map((v, i) => `<i class="gr-c${i % 4 === 0 ? " beat" : ""}" data-s="${i}" style="--v:${Math.max(0.06, v).toFixed(2)}" title="${esc(k)} step ${i + 1}: ${Math.round(v * 100)}%"></i>`).join("")}</div>`).join("") : `<span class="muted">No groove data</span>`;
  const swing = g.swing || "—";
  $("#emoGrooveInfo").innerHTML = `<b class="mono">${g.bpm ? (+g.bpm).toFixed(1) : "—"}</b> BPM · ${esc(g.meter || EMO.data.meter || "")} · ${esc(String(swing))}${g.drum_hits_per_bar ? ` · ${g.drum_hits_per_bar} hits/bar` : ""}`;
  EMO.step = -1; EMO.grooveCells = $$("#emoGroove .gr-c");
}
function emoHarmony() {
  const d = EMO.data, h = d.harmony || {}, loop = (h.loops || [])[0];
  const chips = loop ? loop.loop.split(/\s*[–-]\s*/).filter(Boolean) : (h.chord_counts || []).slice(0, 4).map(c => c[0]);
  $("#emoChords").innerHTML = chips.map(c => `<span class="ch" data-c="${esc(c)}">${esc(c)}</span>`).join(`<span class="arr">›</span>`) || `<span class="muted">No chords detected</span>`;
  $("#emoChordInfo").innerHTML = `Key <b>${esc(d.key || "—")}</b>${loop ? ` · loop ×${loop.count}` : ""}${(h.chord_counts || []).length ? ` · ${h.chord_counts.length} chords` : ""}`;
  EMO.chordEls = $$("#emoChords .ch"); EMO.curChord = null;
}
function emoStats() {
  const st = EMO.data.stats || {}, r = x => (Array.isArray(x) ? `${sgn(x[0])} … ${sgn(x[1])}` : "—");
  const row = (k, v) => `<div><span>${k}</span><b class="mono">${v}</b></div>`;
  $("#emoStats").innerHTML = row("Mood", esc(emoWord(st.v_mean || 0, st.a_mean || 0))) + row("Valence mean", st.v_mean != null ? sgn(st.v_mean) : "—") + row("Arousal mean", st.a_mean != null ? sgn(st.a_mean) : "—")
    + row("Valence range", r(st.v_range)) + row("Arousal range", r(st.a_range)) + row("Path length", st.path_length ?? "—")
    + `<div><span>Peak energy</span><button class="linkbtn mono" data-seek="${st.peak_arousal_t ?? ""}">${st.peak_arousal_t != null ? fmt(st.peak_arousal_t) : "—"}</button></div>`
    + `<div><span>Calmest</span><button class="linkbtn mono" data-seek="${st.low_arousal_t ?? ""}">${st.low_arousal_t != null ? fmt(st.low_arousal_t) : "—"}</button></div>`;
}
$("#emoStats").addEventListener("click", e => { const b = e.target.closest("[data-seek]"); if (b && b.dataset.seek !== "") seek(Number(b.dataset.seek)); });
function emoTick2D(t) {
  const P = EMO.prep;
  const g = (EMO.data.groove || {}), bpm = g.bpm || 0, steps = g.grid_steps || 16;
  const st = bpm && !audio.paused ? Math.floor(t * bpm / 60 * 4) % steps : -1;
  if (st !== EMO.step) { EMO.step = st; (EMO.grooveCells || []).forEach(c => c.classList.toggle("now", Number(c.dataset.s) === st)); }
  const ch = P.chords.find(c => t >= c[0] && t < c[1]), name = ch ? ch[2] : "";
  if (EMO.curChord !== name) { EMO.curChord = name; (EMO.chordEls || []).forEach(c => c.classList.toggle("on", c.dataset.c === name)); setTxt("emoChordNow", name || "—"); }
}
// redraw on size changes (debounced; never while hidden)
let emoRO = 0;
new ResizeObserver(() => { clearTimeout(emoRO); emoRO = setTimeout(() => { if (EMO.prep && emoVisible()) emoRender2D(); }, 150); }).observe($("#emoMap"));

// ------------------------------------------------------------------ library: badge word + filter
function emoBadge(s) {
  if (!s.emotion) return "";
  const w = emoWord(s.emotion.v_mean, s.emotion.a_mean, true);
  return `<span class="emo-tag" title="Emotion map: mostly ${esc(emoWord(s.emotion.v_mean, s.emotion.a_mean))} (valence ${sgn(s.emotion.v_mean)}, arousal ${sgn(s.emotion.a_mean)})"><span class="ms">blur_on</span>${esc(w)}</span>`;
}

// test hook
window.__emo = {
  state: () => ({ view: EMO.view, sub: EMO.sub, has: !!EMO.prep, drawn: !!EMO.map, err: EMO.err, full: EMO.full, cmp: EMO.cmp ? EMO.cmp.title : null,
    paths: document.querySelectorAll("#emoMapSvg .emo-path").length }),
  dot: () => { const d = document.querySelector("#emoMapSvg .emo-dot"); return d ? { x: +d.getAttribute("cx"), y: +d.getAttribute("cy") } : null; },
  project: t => (EMO.map ? EMO.map.project(t) : null),
  compareUrl: async (url, title) => { EMO.cmpExtra = { url, title: title || "Reference" }; emoCompareOptions(); await emoCompare("url:" + url); },
};
