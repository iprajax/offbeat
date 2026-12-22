/* OffBeat — Lab 2 · share module:
   Release tab   Lyric video + Shorts: make them, list them, preview the MP4 inline
   Player        Karaoke: a full-screen sing-along over the instrumental, scrolling lyrics, the singer's notes as a pitch
                 lane, your live pitch from the microphone (Web Audio, YIN autocorrelation), a score per line, saved. */
"use strict";
// ================================================================== lyric video + shorts
const VID = { id: null, list: null, err: null, aspect: store.vidAspect || "16:9", len: Number(store.shortLen) || 30, look: store.vidLook || "", win: null, winKey: "" };
async function videoWindow() {
  const m = S.cur; if (!m || !x2Has("bestWindow")) return;
  const k = m.id + "|" + VID.len; if (VID.winKey === k) return; VID.winKey = k; VID.win = null;
  try { const w = await x2Get("bestWindow", { song: m.id, seconds: VID.len }); if (VID.winKey === k) { VID.win = w; videoRender(); } } catch { }
}
async function videoLoad() {
  const m = S.cur; if (!m) return;
  const id = m.id; VID.id = id; VID.list = null; VID.err = null;
  if (!x2Has("videos")) return videoRender();
  videoRender();
  let list = [], err = null;
  try { const d = await x2Get("videos", { song: id }); list = (Array.isArray(d) ? d : pickArr(d, "clips", "videos", "items", "files", "media")).filter(isObj); } catch (e) { err = e.message; }
  if (VID.id !== id) return;
  Object.assign(VID, { list, err }); if (S.cur && S.cur.id === id) videoRender();
}
function videoShow() { const m = S.cur; if (m && VID.winKey && !VID.winKey.startsWith(m.id + "|")) { VID.win = null; VID.winKey = ""; } if (!m) { const c = $("#videoCard"); if (c) c.innerHTML = ""; return; } if (VID.id !== m.id) videoLoad(); else videoRender(); }
function videoRender() {
  const card = $("#videoCard"), m = S.cur; if (!card || !m) return;
  const whyV = x2Why("video"), whyS = x2Why("short");
  if (whyV && whyS) { card.innerHTML = card2("Lyric video & Shorts", "MP4s for YouTube, Reels and Shorts", "movie") + offBody("Makes a video with the cover art, a moving waveform and the lyrics in time with the song, and picks the best 15, 30 or 60 seconds as a vertical clip for Shorts and Reels.", whyV, ["share"]); return; }
  if (!m.has_audio) { card.innerHTML = card2("Lyric video & Shorts", "", "movie") + `<p class="muted small">This song has no audio yet.</p>`; return; }
  const cs = caps2("share"), looks = Array.isArray(cs.styles) ? cs.styles : ["cover", "minimal"];
  videoWindow();
  const win = VID.win, LOOK = { cover: "Cover art", minimal: "Minimal" };
  const list = VID.list || [];
  const vrow = v => { const url = v.url || v.mp4 || v.file, port = /9:16|vertical|portrait/i.test(`${v.size || v.aspect || ""}`) || (isNum(v.height) && isNum(v.width) && v.height > v.width);
    const bad = (v.checks || []).filter(c => isObj(c) && c.ok === false);
    return `<div class="vid${port ? " port" : ""}"><video src="${esc(url)}" controls preload="metadata" playsinline ${v.poster ? `poster="${esc(v.poster)}"` : ""}></video>
      <div class="vid-meta"><b>${/short/i.test(v.kind || "") ? "Short" : "Lyric video"}${isNum(v.seconds) ? " · " + fmt(v.seconds) : ""}</b><small class="mono">${[v.size || v.aspect, isNum(v.width) ? v.width + "×" + v.height : "", isNum(v.start) && v.start > 0.5 ? `from ${fmt(v.start)}` : "", v.style ? LOOK[v.style] || v.style : "", v.created ? ago(v.created) + " ago" : ""].filter(Boolean).join(" · ")}</small>
      ${v.timing ? `<small class="muted">Lyrics ${timingWord(v.timing)}</small>` : ""}
      ${bad.length ? `<small class="muted" style="color:var(--warn)">${bad.map(c => esc(c.text || c.id)).join(" · ")}</small>` : v.ok ? `<small class="muted">Checked: resolution, codecs, length, fast start</small>` : ""}
      <div class="vid-acts"><a class="text-btn" href="${esc(v.download || withQ(url, "download=1"))}" download><span class="ms">download</span>MP4</a>${x2Has("clipDelete") ? `<button class="icon-btn small" data-del="${esc(v.name)}" aria-label="Delete this video" title="Delete this video"><span class="ms">delete</span></button>` : ""}</div></div></div>`; };
  card.innerHTML = `<div class="label-row"><b><span class="ms ic">movie</span>Lyric video &amp; Shorts</b><span class="hint">MP4 · cover art, waveform, synced lyrics</span></div>
    <div class="vid-opts"><div class="stack">Lyric video<div class="seg small" id="vidAspect" role="radiogroup" aria-label="Lyric video shape">${[["16:9", "16:9", "wide: YouTube"], ["9:16", "9:16", "tall: Reels, Shorts, TikTok"], ["1:1", "1:1", "square: feeds"]].map(([v, l, t]) => `<button data-v="${v}" class="${VID.aspect === v ? "on" : ""}" role="radio" aria-checked="${VID.aspect === v}" title="${t}">${l}</button>`).join("")}</div></div>
      ${looks.length ? `<label class="stack">Look<select id="vidLook">${looks.map(l => `<option value="${esc(l)}" ${l === (VID.look || "cover") ? "selected" : ""}>${esc(LOOK[l] || words(l))}</option>`).join("")}</select></label>` : ""}
      <button class="btn tonal small" id="vidGo" ${labAct(whyV, x2Kind("video"))}><span class="ms">movie</span>Make lyric video</button></div>
    <div class="vid-opts"><div class="stack">Short (vertical, best part)<div class="seg small" id="vidLen" role="radiogroup" aria-label="Short length">${[15, 30, 60].map(s => `<button data-v="${s}" class="${VID.len === s ? "on" : ""}" role="radio" aria-checked="${VID.len === s}">${s} s</button>`).join("")}</div></div>
      <button class="btn tonal small" id="shortGo" ${labAct(whyS, x2Kind("short"))}><span class="ms">smartphone</span>Make a Short</button></div>
    ${win && isNum(win.start) ? `<div class="vid-win"><span>Best ${VID.len} s: <a href="#" data-seek="${win.start}" class="mono">${fmt(win.start)}–${fmt(win.end)}</a>${isNum(win.score) ? ` · score ${Math.round(to100(win.score))}` : ""}</span>${asList(win.why).slice(0, 2).map(w => `<span>${esc(w)}</span>`).join("")}</div>` : ""}
    <div class="muted small"><span class="ms" style="font-size:14px;vertical-align:-3px">info</span> The first video times the lyrics to the voice (about 40 s extra).</div>
    ${labStrip([x2Kind("video"), x2Kind("short")].join(","), m.id)}
    ${VID.err ? labErr("Could not list the videos: " + VID.err) : VID.list == null && x2Has("videos") ? `<div class="lab-loading"><span class="ms">progress_activity</span>Loading videos…</div>` : list.length ? `<div class="vid-list">${list.slice().reverse().map(vrow).join("")}</div>` : `<div class="muted small">No videos for this song yet.</div>`}`;
  labTick();
}
$("#videoCard").addEventListener("click", e => {
  const t = e.target, m = S.cur; if (!m) return;
  const a = t.closest("#vidAspect button"); if (a) { VID.aspect = a.dataset.v; store.vidAspect = VID.aspect; save(); return videoRender(); }
  const l = t.closest("#vidLen button"); if (l) { VID.len = Number(l.dataset.v); store.shortLen = VID.len; save(); VID.win = null; return videoRender(); }
  const sk = t.closest("[data-seek]"); if (sk) { e.preventDefault(); seek(Number(sk.dataset.seek)); if (audio.paused) togglePlay(); return; }
  const del = t.closest("[data-del]"); if (del) { if (!confirm("Delete this video?")) return; return x2Post("clipDelete", { song: m.id, name: del.dataset.del }).then(() => { VID.id = null; videoShow(); }).catch(err => toast("Could not delete: " + err.message)); }
  if (t.closest("#vidGo")) return x2Run("video", { song: m.id, size: VID.aspect, style: VID.look || "cover" }, "Lyric video · " + m.title);
  if (t.closest("#shortGo")) return x2Run("short", { song: m.id, seconds: VID.len, size: "9:16", style: VID.look || "cover" }, `Short ${VID.len} s · ${m.title}`);
});
$("#videoCard").addEventListener("change", e => { if (e.target.id === "vidLook") { VID.look = e.target.value; store.vidLook = VID.look; save(); } });
$("#videoCard").addEventListener("play", e => { if (e.target.tagName === "VIDEO" && !audio.paused) audio.pause(); }, true);
function share2Wire() {
  [x2Kind("video"), x2Kind("short")].forEach(k => { if (k && !LAB.done[k]) { LAB.done[k] = async (j, r) => { if (S.cur && j.song === S.cur.id) { VID.id = null; if (activeTab() === "release") await videoLoad(); } toast((j.kind === x2Kind("short") ? "Short" : "Lyric video") + " ready", r && (r.url || r.mp4) ? "Download" : null, () => dl(r.url || r.mp4), { icon: "movie", ms: 10000 }); }; LAB.done[k].own = true; } });
}
function karaPrepWire() { const k = x2Kind("karaPrep"); if (k && !LAB.done[k]) { LAB.done[k] = async j => { if (K.open && j.song === K.id) { karaClose(); await karaOpen(); } else toast("Karaoke ready", "Sing", () => karaOpen(), { icon: "mic", ms: 10000 }); }; LAB.done[k].own = true; } }
const _cc3 = lab2CapsChanged;
lab2CapsChanged = function () { _cc3(); share2Wire(); karaPrepWire(); };

// ================================================================== karaoke
const K = { open: false, id: null, lines: [], notes: [], el: null, src: "", mode: "", mic: null, an: null, buf: null, stream: null, raf: 0, trail: [], scores: [], hits: 0, tot: 0, li: -1, guide: false,
  saved: false, best: null, latency: 0.12, lo: 48, hi: 76, err: "", micErr: "", flash: null, run: 0, drawn: "", was: null, asking: false };
const timingWord = t => /^aligned/.test(t) ? "timed to the voice" : t === "score" ? "timed from the score" : t === "heard" ? "timed from the take check" : "placed by section";
const kt = () => (K.el ? K.el.currentTime : audio.currentTime) || 0;
const kPlaying = () => (K.el ? !K.el.paused : !audio.paused);
async function karaOpen() {
  const m = S.cur; if (!m || !m.has_audio) return toast("Pick a song with audio to sing along");
  if (K.open) return;
  const run = ++K.run;
  Object.assign(K, { open: true, id: m.id, lines: [], notes: [], trail: [], scores: [], hits: 0, tot: 0, li: -1, saved: false, err: "", flash: null, el: null, gv: null, mode: "", src: "",
    guide: false, serverScore: null, grade: "", rank: null, drawn: "", was: null });
  if (typeof atlasClose === "function") atlasClose();
  audio.pause();
  const box = $("#kara"); box.hidden = false; document.body.classList.add("kara-on");
  box.innerHTML = `<div class="k-top"><span class="ms">mic</span><div class="k-title"><b>${esc(m.title)}</b><small id="kSub">getting the instrumental ready…</small></div><span class="grow"></span>
      <div class="k-total" id="kTotal" title="Your score so far"><b class="mono">—</b><small>score</small></div>
      <button class="icon-btn" id="kClose" aria-label="Close karaoke (Esc)" title="Close (Esc)"><span class="ms">close</span></button></div>
    <div class="k-lane"><canvas id="kCanvas"></canvas><div class="k-lane-note" id="kLaneNote"></div></div>
    <div class="k-lyrics" id="kLyrics" aria-live="polite"></div>
    <div class="k-bar"><button class="k-play" id="kPlay" aria-label="Play or pause"><span class="ms fill">play_arrow</span></button>
      <button class="icon-btn" id="kRestart" aria-label="From the start" title="From the start"><span class="ms">replay</span></button>
      <div class="k-prog" id="kProg" role="slider" tabindex="0" aria-label="Position" aria-valuemin="0" title="Click to move · ← → jump 5 s"><i></i></div><span class="mono k-time" id="kTime">0:00</span>
      <button class="tbtn" id="kGuide" aria-pressed="false" title="Hear the original singer quietly underneath"><span class="ms">record_voice_over</span>Guide vocal</button>
      <button class="tbtn" id="kMic" aria-pressed="false" title="Sing into the microphone to be scored"><span class="ms">mic</span><span>Microphone</span><span class="k-mlv"><i id="kMicLv"></i></span></button></div>`;
  karaInert(true); $("#kPlay").focus();
  karaLayout();
  await karaLoad(m, () => !K.open || K.run !== run);
  if (!K.open || K.run !== run) return;
  karaLyrics(); karaFrame();
  karaMic(true);
}
// the page behind the karaoke screen is out of reach while it is open
function karaInert(on) { [...document.body.children].forEach(x => { if (x.id !== "kara" && x.id !== "toasts") x.inert = on; }); }
async function karaLoad(m, gone) {
  let d = null;
  if (x2Has("karaoke")) { try { d = await x2Get("karaoke", { song: m.id }); } catch (e) { K.err = e.message; } }
  if (gone()) return;
  d = isObj(d) ? d : {};
  const au = isObj(d.audio) ? d.audio : {}, inst = au.instrumental || d.instrumental;
  K.data = d; K.ready = d.ready !== false && !!Object.keys(d).length; K.missing = asList(d.missing);
  const sc = isObj(d.scoring) ? d.scoring : {}; K.tol = isNum(sc.tolerance_cents) ? sc.tolerance_cents / 100 : 0.6; K.latency = isNum(sc.latency_window_s) ? Math.min(0.3, sc.latency_window_s) : 0.12; K.minFrames = sc.min_target_frames || 4;
  K.best = d.history && isNum(d.history.best) ? d.history.best : isObj(d.history) && isObj(d.history.best) ? d.history.best.score : null;
  // lines: the tool's own, else the take check's timed lines, else nothing
  const span = (l, i, a) => (isObj(l) ? { t0: l.t0 ?? l.t ?? l.start, t1: l.t1 ?? l.end, text: l.text || l.line || "", words: (l.words || []).filter(isObj).map(w => ({ t0: w.t0 ?? w.start, t1: w.t1 ?? w.end, w: w.w || w.word || w.text || "" })), sec: l.block || l.tag || l.section || "", i: l.i } : null);
  K.lines = pickArr(d, "lines", "lyrics").map(span).filter(l => l && isNum(l.t0) && l.text);
  if (!K.lines.length) K.lines = lyricSpans().map(l => ({ t0: l.t0, t1: l.t1, text: l.line, words: [], sec: l.section || "", est: !!l.estimated }));
  K.lines.forEach((l, i) => { if (!isNum(l.t1)) l.t1 = i + 1 < K.lines.length ? K.lines[i + 1].t0 : l.t0 + 4; });
  // target notes: the tool's, else the vocal module's notes
  K.notes = pickArr(d, "notes", "melody", "targets").filter(isObj).map(n => ({ t0: n.t0 ?? n.start, t1: n.t1 ?? n.end, midi: n.midi ?? n.pitch })).filter(n => isNum(n.t0) && isNum(n.midi));
  if (!K.notes.length && labHas("vocal", "get", "notes")) { try { const v = await labGet("vocal", "notes", { song: m.id }); if (gone()) return; K.notes = (v.notes || []).filter(n => isNum(n.midi) && n.cents !== null).map(n => ({ t0: n.t0, t1: n.t1, midi: n.midi })); } catch { } }
  if (isObj(d.range) && isNum(d.range.low) && isNum(d.range.high)) { K.lo = Math.floor(d.range.low - 3); K.hi = Math.ceil(d.range.high + 3); if (K.hi - K.lo < 12) { const c = (K.hi + K.lo) / 2; K.lo = Math.floor(c - 6); K.hi = Math.ceil(c + 6); } }
  else if (K.notes.length) { const ms = K.notes.map(n => n.midi).sort((a, b) => a - b); K.lo = Math.floor(ms[Math.floor(ms.length * 0.03)] - 3); K.hi = Math.ceil(ms[Math.ceil(ms.length * 0.97) - 1] + 3); if (K.hi - K.lo < 12) { const c = (K.hi + K.lo) / 2; K.lo = Math.floor(c - 6); K.hi = Math.ceil(c + 6); } }
  // playback: the tool's instrumental, else the stems with the vocal muted, else the full mix
  if (!S.stems.length && m.has_stems) { let st = []; try { st = (await api(`/api/songs/${m.id}/stems`)).stems || []; } catch { } if (gone()) return; if (S.cur && S.cur.id === m.id) S.stems = st; }
  if (inst) { K.el = new Audio(inst); K.el.preload = "auto"; K.mode = "instrumental"; K.src = inst;
    if (au.guide) { K.gv = new Audio(au.guide); K.gv.volume = 0.3; } }
  else if (S.stems.some(s => s.name === "vocals")) { const v = chan("vocals"); K.mode = "stems"; K.was = { on: S.mix.on, mute: v.mute, db: v.db }; setMonitor(true, true); v.mute = true; applyGains(); }
  else K.mode = "mix";
  if (K.el) { K.el.addEventListener("ended", karaEnd); K.el.addEventListener("play", karaUI); K.el.addEventListener("pause", karaUI); }
  $("#kSub").textContent = (K.mode === "instrumental" ? "instrumental" : K.mode === "stems" ? "the song's stems with the voice taken out" : "the full mix (no instrumental yet: split the stems for a clean backing)")
    + (K.lines.length ? ` · ${K.lines.length} lines` + (d.timing && d.timing !== "aligned" ? ` (${timingWord(d.timing)})` : "") : " · no timed lyrics yet") + (K.notes.length ? "" : " · no target notes yet") + (isNum(K.best) ? ` · your best ${Math.round(K.best)}` : "");
  $("#kGuide").disabled = K.mode === "mix" || (K.mode === "instrumental" && !K.gv);
  if (!K.ready && x2Has("karaPrep")) $("#kLaneNote").insertAdjacentHTML("afterend", `<div class="k-prep"><span>${K.missing.length ? "Not ready: " + esc(K.missing.map(x => ({ instrumental: "no instrumental", guide: "no guide vocal", pitch: "no target notes" }[x] || x)).join(", ")) + "." : "Not prepared yet."} Prepare it once: separates the voice, times the lyrics and reads the singer's notes (a few minutes).</span><button class="btn tonal small" id="kPrep" ${labAct(null, x2Kind("karaPrep"))}><span class="ms">auto_awesome</span>Prepare karaoke</button>${labStrip(x2Kind("karaPrep"), m.id)}</div>`);
  $("#kLaneNote").textContent = K.notes.length ? "" : "No target notes for this song yet — your own pitch is still drawn.";
}
function karaLayout() { K.drawn = ""; const c = $("#kCanvas"); if (c) prepCanvas(c); }
// ---- lyrics
function karaLyrics() {
  const box = $("#kLyrics"); if (!box) return;
  if (!K.lines.length) { box.innerHTML = `<div class="k-line cur">♪</div><div class="k-line next muted">No timed lyrics yet: run a take check on this song to time them.</div>`; return; }
  box.innerHTML = K.lines.map((l, i) => `<div class="k-line" data-i="${i}">${l.words.length ? l.words.map((w, j) => `<span data-w="${j}">${esc(w.w)}</span>`).join(" ") : `<span class="whole">${esc(l.text)}</span>`}<em class="k-ls" data-ls="${i}"></em></div>`).join("");
  K.li = -2;
}
function karaLyricTick(t) {
  const i = K.lines.findIndex(l => t >= l.t0 - 0.15 && t < l.t1), cur = i >= 0 ? i : K.lines.findIndex(l => l.t0 > t) - 1;
  const box = $("#kLyrics"); if (!box || !K.lines.length) return;
  if (cur !== K.li) {
    // a line just ended: score it
    if (K.li >= 0 && K.lineTot > (K.minFrames || 4)) karaLineScore(K.li);
    K.li = cur; K.lineHits = 0; K.lineTot = 0;
    $$(".k-line", box).forEach(el => { const d = Number(el.dataset.i) - cur; el.className = "k-line" + (d === 0 ? " cur" : d === 1 ? " next" : d === 2 ? " next2" : d < 0 && d >= -1 ? " prev" : " far"); });
    const el = box.querySelector(`.k-line[data-i="${Math.max(0, cur)}"]`); if (el) box.scrollTo({ top: el.offsetTop - box.clientHeight * 0.38, behavior: "smooth" });
  }
  const l = K.lines[cur]; if (!l) return;
  const el = box.querySelector(`.k-line[data-i="${cur}"]`); if (!el) return;
  if (l.words.length) l.words.forEach((w, j) => { const s = el.querySelector(`[data-w="${j}"]`); if (s) s.style.setProperty("--f", clamp((t - w.t0) / Math.max(0.05, w.t1 - w.t0), 0, 1).toFixed(3)); });
  else { const s = el.querySelector(".whole"); if (s) s.style.setProperty("--f", clamp((t - l.t0) / Math.max(0.3, l.t1 - l.t0), 0, 1).toFixed(3)); }
}
function karaLineScore(i) {
  const sc = K.lineTot ? Math.round(100 * K.lineHits / K.lineTot) : null; if (sc == null) return;
  K.scores[i] = sc; (K.frames = K.frames || [])[i] = K.lineTot;
  const b = $(`#kLyrics [data-ls="${i}"]`); if (b) { b.textContent = sc; b.className = "k-ls " + (sc >= 80 ? "great" : sc >= 55 ? "good" : "low"); }
  K.flash = { text: sc >= 85 ? "Perfect!" : sc >= 70 ? "Great!" : sc >= 50 ? "Good" : "Keep going", sc, t: performance.now() };
  karaTotal();
}
function karaTotal() {
  const s = K.scores.filter(isNum), el = $("#kTotal b"); if (!el) return;
  el.textContent = s.length ? Math.round(s.reduce((a, b) => a + b, 0) / s.length) : "—";
}
// ---- microphone + pitch (YIN)
async function karaMic(on) {
  const btn = $("#kMic");
  if (!on) { if (K.stream) K.stream.getTracks().forEach(t => t.stop()); K.stream = null; K.an = null; if (btn) btn.setAttribute("aria-pressed", "false"); return; }
  if (!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) { K.micErr = "This browser has no microphone access."; return karaMicNote(); }
  if (K.asking) return;
  K.asking = true;
  try { K.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: true } }); }
  catch (e) { K.micErr = "Microphone not available (" + (e.name || e.message) + "): you can still sing along, without a score."; return karaMicNote(); }
  finally { K.asking = false; }
  if (!K.open) { K.stream.getTracks().forEach(t => t.stop()); K.stream = null; return; }
  const ctx = ensureCtx(), src = ctx.createMediaStreamSource(K.stream);
  K.an = ctx.createAnalyser(); K.an.fftSize = 2048; src.connect(K.an); K.buf = new Float32Array(K.an.fftSize); K.micErr = "";
  if (btn) btn.setAttribute("aria-pressed", "true"); karaMicNote();
}
function karaMicNote() { const b = $("#kMic"); if (!b) return; b.title = K.micErr || "Sing into the microphone to be scored"; b.classList.toggle("off", !!K.micErr); if (K.micErr) { const n = $("#kLaneNote"); n.textContent = K.micErr; } }
function yinPitch(buf, sr) {
  const W = 1024, maxLag = Math.min(Math.floor(sr / 70), buf.length - W), minLag = Math.floor(sr / 1000);
  let rms = 0; for (let i = 0; i < W; i++) rms += buf[i] * buf[i]; rms = Math.sqrt(rms / W);
  if (rms < 0.012) return { hz: 0, rms };
  const d = new Float32Array(maxLag + 1); let run = 0, best = -1;
  for (let tau = 1; tau <= maxLag; tau++) {
    let s = 0; for (let i = 0; i < W; i++) { const x = buf[i] - buf[i + tau]; s += x * x; }
    run += s; d[tau] = run ? s * tau / run : 1;
    if (tau > minLag && d[tau] < 0.13 && best < 0) { while (tau + 1 <= maxLag) { let s2 = 0; for (let i = 0; i < W; i++) { const x = buf[i] - buf[i + tau + 1]; s2 += x * x; } run += s2; const dn = s2 * (tau + 1) / run; if (dn < d[tau]) { tau++; d[tau] = dn; } else break; } best = tau; break; }
  }
  if (best < 0) return { hz: 0, rms };
  const a = d[best - 1] ?? d[best], c = d[best + 1] ?? d[best], den = 2 * (2 * d[best] - a - c), off = den ? (c - a) / den : 0;
  return { hz: sr / (best + clamp(off, -1, 1)), rms, conf: 1 - d[best] };
}
const noteAtK = t => K.notes.find(n => t >= n.t0 && t <= n.t1);
// ---- one frame: playhead, lyrics, pitch, score, drawing
function karaFrame() {
  if (!K.open) return;
  K.raf = requestAnimationFrame(karaFrame);
  const t = kt(), dur = (K.el && K.el.duration) || curDur() || 1, now = t + "/" + dur;
  if (!kPlaying() && !K.flash && K.drawn === now) return;      // paused: the picture stands still
  K.drawn = now;
  if (kPlaying() && K.an) {
    K.an.getFloatTimeDomainData(K.buf);
    const p = yinPitch(K.buf, ensureCtx().sampleRate), lv = $("#kMicLv"); if (lv) lv.style.width = Math.round(clamp((20 * Math.log10(p.rms + 1e-9) + 55) / 50, 0, 1) * 100) + "%";
    const tgt = noteAtK(t - K.latency);
    let midi = p.hz > 60 && p.hz < 1400 ? 69 + 12 * Math.log2(p.hz / 440) : null, hit = false;
    if (midi != null && tgt) { const d = ((midi - tgt.midi) % 12 + 18) % 12 - 6; midi = tgt.midi + d; hit = Math.abs(d) <= K.tol; }
    else if (midi != null) { while (midi > K.hi + 2) midi -= 12; while (midi < K.lo - 2) midi += 12; }
    if (tgt) { K.tot++; K.lineTot = (K.lineTot || 0) + 1; if (hit) { K.hits++; K.lineHits = (K.lineHits || 0) + 1; tgt.hit = (tgt.hit || 0) + 1; } tgt.seen = (tgt.seen || 0) + 1; }
    K.trail.push({ t, midi, hit }); if (K.trail.length > 600) K.trail.splice(0, K.trail.length - 600);
  }
  if (K.gv && K.el) { if (K.guide && kPlaying()) { if (K.gv.paused) { K.gv.currentTime = K.el.currentTime; K.gv.play().catch(() => { }); } else if (Math.abs(K.gv.currentTime - K.el.currentTime) > 0.08) K.gv.currentTime = K.el.currentTime; } else if (!K.gv.paused) K.gv.pause(); }
  karaLyricTick(t); karaDraw(t);
  const pr = $("#kProg i"); if (pr) pr.style.width = (t / dur * 100).toFixed(2) + "%";
  const tm = $("#kTime"), tx = `${fmt(t)} / ${fmt(dur)}`;
  if (tm && tm.textContent !== tx) { tm.textContent = tx; const s = $("#kProg"); s.setAttribute("aria-valuemax", Math.round(dur)); s.setAttribute("aria-valuenow", Math.round(t)); s.setAttribute("aria-valuetext", fmt(t)); }
}
function karaSeek(t) { t = clamp(t, 0, (K.el && K.el.duration) || curDur()); if (K.el) K.el.currentTime = t; else seek(t); K.trail = []; }
function karaDraw(t) {
  const c = $("#kCanvas"); if (!c) return;
  const p = prepCanvas(c); if (!p) return;
  const { g, w, h } = p, span = 8, nowX = w * 0.3, x = tt => nowX + (tt - t) / span * w, rng = K.hi - K.lo, y = mm => h - 14 - (mm - K.lo) / rng * (h - 28);
  const acc = cssv("--accent"), line = cssv("--line"), text = cssv("--text");
  for (let mm = Math.ceil(K.lo); mm <= K.hi; mm++) { g.fillStyle = line; g.globalAlpha = mm % 12 === 0 ? 0.9 : [1, 3, 6, 8, 10].includes(mm % 12) ? 0.25 : 0.5; g.fillRect(0, y(mm), w, 1); }
  g.globalAlpha = 1; g.font = `10px ${cssv("--mono")}`; g.fillStyle = cssv("--faint");
  for (let mm = Math.ceil(K.lo); mm <= K.hi; mm++) if (mm % 12 === 0 || mm % 12 === 7) g.fillText(noteName(mm), 6, y(mm) - 3);
  // target notes
  const bh = Math.max(6, (h - 28) / rng * 0.8);
  K.notes.forEach(n => { if (n.t1 < t - span * 0.35 || n.t0 > t + span) return; const x0 = x(n.t0), x1 = x(n.t1), past = n.t1 < t; const hit = n.seen ? n.hit / n.seen : 0;
    g.fillStyle = acc; g.globalAlpha = past ? 0.25 + 0.6 * hit : n.t0 <= t ? 0.9 : 0.45; rr(g, x0, y(n.midi) - bh / 2, Math.max(3, x1 - x0 - 1), bh, bh / 2); g.fill(); });
  g.globalAlpha = 1;
  // your pitch
  K.trail.forEach((q, i) => { if (q.midi == null || q.t < t - span * 0.35) return; const prev = K.trail[i - 1]; g.strokeStyle = q.hit ? text : cssv("--muted"); g.lineWidth = q.hit ? 3.2 : 2; g.globalAlpha = q.hit ? 1 : 0.7;
    if (prev && prev.midi != null && q.t - prev.t < 0.12 && Math.abs(prev.midi - q.midi) < 1.5) { g.beginPath(); g.moveTo(x(prev.t), y(prev.midi)); g.lineTo(x(q.t), y(q.midi)); g.stroke(); } });
  g.globalAlpha = 1;
  const last = K.trail[K.trail.length - 1];
  if (last && last.midi != null && t - last.t < 0.15) { g.fillStyle = last.hit ? acc : text; g.beginPath(); g.arc(nowX, y(last.midi), last.hit ? 8 : 6, 0, Math.PI * 2); g.fill(); if (last.hit) { g.globalAlpha = 0.25; g.beginPath(); g.arc(nowX, y(last.midi), 16, 0, Math.PI * 2); g.fill(); g.globalAlpha = 1; } }
  g.fillStyle = acc; g.fillRect(nowX - 1, 0, 2, h);
  if (K.flash) { const a = 1 - (performance.now() - K.flash.t) / 1400; if (a <= 0) K.flash = null; else { g.globalAlpha = a; g.fillStyle = text; g.font = `700 ${Math.round(26 + (1 - a) * 8)}px ${cssv("--font") || "sans-serif"}`; g.textAlign = "center"; g.fillText(`${K.flash.text} ${K.flash.sc}`, w * 0.66, 38); g.textAlign = "start"; g.globalAlpha = 1; } }
}
function rr(g, x, y, w, h, r) { r = Math.min(r, w / 2, h / 2); g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r); g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath(); }
function karaUI() { const b = $("#kPlay .ms"); if (b) b.textContent = kPlaying() ? "pause" : "play_arrow"; }
function karaToggle() {
  if (K.el) { K.el.paused ? K.el.play().catch(e => toast("Could not play: " + e.message)) : K.el.pause(); }
  else { ensureCtx(); audio.paused ? audio.play().catch(() => { }) : audio.pause(); }
  karaUI();
}
async function karaEnd() {
  if (K.li >= 0 && K.lineTot > 4) karaLineScore(K.li);
  karaUI();
  const s = K.scores.filter(isNum); if (!s.length || K.saved) return;
  const total = Math.round(s.reduce((a, b) => a + b, 0) / s.length), run = K.run;
  K.saved = true;
  let best = null;
  if (x2Has("karaSave")) { try { const r = await x2Post("karaSave", { song: K.id, lines: K.scores.map((v, i) => (isNum(v) ? { i: isNum((K.lines[i] || {}).i) ? K.lines[i].i : i, accuracy: v, frames: (K.frames || [])[i] } : null)).filter(Boolean), mode: K.mode, octave: "free", device: "browser", duration: Math.round(kt()) }); if (!K.open || K.run !== run) return; const ss = isObj(r.session) ? r.session : {}; if (isNum(ss.score)) K.serverScore = ss.score; K.grade = ss.grade || ""; best = isObj(r.best) ? r.best.score : pickNum(r, "best", "best_score"); K.rank = r.rank; } catch (e) { toast("Could not save the score: " + e.message, null, null, { icon: "error" }); } }
  const box = $("#kLyrics"); if (box) box.insertAdjacentHTML("beforeend", `<div class="k-end"><b>${isNum(K.serverScore) ? Math.round(K.serverScore) : total}</b>${K.grade ? `<em class="k-grade">${esc(K.grade)}</em>` : ""}<span>${total >= 85 ? "Superstar." : total >= 70 ? "Great singing." : total >= 50 ? "Nice — again?" : "Warm-up done. Again?"}</span>${isNum(best) ? `<small>Your best on this song: ${Math.round(best)}${isNum(K.rank) ? " · this run ranks #" + K.rank : ""}</small>` : ""}<small>${s.length} lines scored${x2Has("karaSave") ? " · saved" : ""}</small><button class="btn filled small" id="kAgain"><span class="ms">replay</span>Sing it again</button></div>`);
}
function karaClose() {
  if (!K.open) return;
  if (!K.saved && K.scores.some(isNum)) karaEnd();
  K.open = false; cancelAnimationFrame(K.raf); karaMic(false);
  if (K.el) { K.el.pause(); K.el.removeAttribute("src"); K.el = null; } if (K.gv) { K.gv.pause(); K.gv = null; }
  if (K.was) { Object.assign(chan("vocals"), { mute: K.was.mute, db: K.was.db }); applyGains(); if (!K.was.on) setMonitor(false); K.was = null; }
  audio.pause(); karaInert(false); $("#karaBtn").focus();
  $("#kara").hidden = true; $("#kara").innerHTML = ""; document.body.classList.remove("kara-on");
}
$("#kara").addEventListener("click", e => {
  const t = e.target;
  if (t.closest("#kClose")) return karaClose();
  if (t.closest("#kPlay")) return karaToggle();
  if (t.closest("#kRestart") || t.closest("#kAgain")) { K.scores = []; K.saved = false; K.serverScore = K.rank = null; K.grade = ""; K.hits = K.tot = 0; K.notes.forEach(n => { n.hit = n.seen = 0; }); K.trail = []; $$("#kLyrics .k-ls").forEach(b => { b.textContent = ""; b.className = "k-ls"; }); const end = $("#kLyrics .k-end"); if (end) end.remove(); karaTotal(); if (K.el) K.el.currentTime = 0; else seek(0); K.li = -2; if (!kPlaying()) karaToggle(); return; }
  if (t.closest("#kGuide")) { K.guide = !K.guide; t.closest("#kGuide").setAttribute("aria-pressed", K.guide); if (K.mode === "stems") { const v = chan("vocals"); v.mute = !K.guide; v.db = K.guide ? -12 : K.was.db; applyGains(); } return; }
  if (t.closest("#kMic")) return karaMic(!K.stream);
  if (t.closest("#kPrep")) return x2Run("karaPrep", { song: K.id }, "Karaoke · " + ((songById(K.id) || {}).title || ""));
  const pr = t.closest("#kProg"); if (pr) { const r = pr.getBoundingClientRect(), f = (e.clientX - r.left) / r.width; return karaSeek(f * ((K.el && K.el.duration) || curDur())); }
});
document.addEventListener("keydown", e => {
  if (!K.open) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); karaClose(); }
  else if (e.key === " " && (byMouse || !document.activeElement.closest("button"))) { e.preventDefault(); e.stopImmediatePropagation(); karaToggle(); }
  else if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); e.stopImmediatePropagation(); karaSeek(kt() + (e.key === "ArrowRight" ? 5 : -5)); }
}, true);
audio.addEventListener("ended", () => { if (K.open && !K.el) karaEnd(); });
audio.addEventListener("play", () => { if (K.open) karaUI(); }); audio.addEventListener("pause", () => { if (K.open) karaUI(); });
window.addEventListener("resize", () => { if (K.open) karaLayout(); });
$("#karaBtn").addEventListener("click", karaOpen);
