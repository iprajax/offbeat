/* OffBeat — Lab 2 · Create tab (lyriclab + create modules):
   Lyric lab     inline in the lyrics editor: syllables per line against the melody's notes, rhyme-scheme letters in a
                 margin, hook lines highlighted behind the text, rhyme suggestions for the selected word (debounced)
   Prompt coach  under the style box: which words have worked in your own library, and which have not
   Hum to song   record (MediaRecorder) or upload a hum → a YuE2 song that follows its melody
   Take farm     N seeds of the Create form, queued, ranked, best kept. */
"use strict";
const LY = { at: "", d: null, err: null, timer: 0, sel: "", rhymes: null, rErr: null, rTimer: 0, busy: false };
const RHYME_COLS = ["#ff8a6b", "#f5b041", "#6fd69c", "#e9d6b4", "#e76624", "#d7c96a", "#ffc2a8", "#9fd9b4"];
const lyLang = () => { const l = String(B.lang || "").toLowerCase(); return /punjabi|^pa/.test(l) ? "pa" : /hindi|urdu|^hi/.test(l) ? "hi" : /english|^en/.test(l) ? "en" : "auto"; };
function create2Render() { if (FARM.err) FARM.list = null; lyricLabSchedule(true); coachSchedule(true); humRender(); farmRender(); }

// ================================================================== lyric lab
function lyricLabSchedule(now) {
  clearTimeout(LY.timer);
  const go = () => lyricLabRun();
  if (now) go(); else LY.timer = setTimeout(go, 700);
}
async function lyricLabRun() {
  const why = x2Why("lyric"), txt = $("#lyrics").value;
  if (why || !txt.trim()) { Object.assign(LY, { d: null, at: "", busy: false }); lyricDecor(); return lyricLabPanel(why); }
  if (txt === LY.at && LY.d) { LY.busy = false; lyricDecor(); return lyricLabPanel(); }
  LY.busy = true; lyricLabPanel();
  const body = { lyrics: txt, lang: lyLang() };
  // the song in the player lends its score (notes per line) when these are its lyrics
  const first = (txt.split("\n").map(x => x.trim()).find(x => x && !/^\[.+\]$/.test(x)) || "").toLowerCase();
  if (S.cur && S.cur.has_score !== false && first && String(S.cur.lyrics || "").toLowerCase().includes(first)) body.song = S.cur.id;
  let d = null, err = null;
  try { d = await x2Post("lyric", body); } catch (e) { err = e.message; }
  if ($("#lyrics").value !== txt) return lyricLabSchedule();
  Object.assign(LY, { d, err, at: d ? txt : "", busy: false }); lyricDecor(); lyricLabPanel();
}
// per textarea line: { syl, notes, rhyme, hook, stress }
function lyNorm() {
  const d = LY.d; if (!isObj(d)) return null;
  const tl = $("#lyrics").value.split("\n"), out = tl.map(() => null);
  const L = pickArr(d, "lines", "analysis", "rows").filter(isObj);
  const hasIdx = L.length && L.every(l => isNum(l.i ?? l.index ?? l.line_index ?? l.n) && !(l.text || l.line));
  if (hasIdx) L.forEach(l => { const i = l.i ?? l.index ?? l.line_index ?? l.n; if (i >= 0 && i < out.length) out[i] = l; });
  else { let j = 0; tl.forEach((t, i) => { const s = t.trim(); if (!s || /^\[.+\]$/.test(s)) return; for (let k = j; k < L.length; k++) { const lt = String(L[k].text ?? L[k].line ?? "").trim(); if (!lt || lt === s) { out[i] = L[k]; j = k + 1; break; } } }); }
  const H = pickArr(d, "hooks", "hook_lines", "repeats");
  const hookTxt = new Set(H.map(h => (isObj(h) ? String(h.text || h.line || "").trim().toLowerCase() : String(h).trim().toLowerCase())).filter(Boolean));
  const hookIdx = new Set(H.filter(isObj).flatMap(h => (Array.isArray(h.lines) ? h.lines : [])));
  return out.map((l, i) => {
    const s = tl[i].trim(); if (!l && !(s && hookTxt.has(s.toLowerCase()))) return null; l = l || {};
    return { syl: l.syllables ?? l.syl ?? l.n_syllables, notes: l.notes ?? l.n_notes ?? l.melody_notes, rhyme: l.rhyme ?? l.letter ?? l.scheme ?? "", rkey: l.rhyme_key || "", hook: !!(l.hook || l.is_hook || hookTxt.has(s.toLowerCase()) || (isNum(l.i) && hookIdx.has(l.i))), fit: l.fit ?? l.status ?? "", end: l.end_word || l.rhyme_word || "" };
  });
}
function lyricDecor() {
  const rows = lyNorm(), gut = $("#rhymeGut"), back = $("#lyrBack"), syl = $("#syll"), ta = $("#lyrics");
  const on = !!rows && rows.some(Boolean);
  gut.hidden = !on; $(".lyr-editor").classList.toggle("lab", on);
  if (!on) { back.innerHTML = ""; gut.innerHTML = ""; if (typeof renderSyll === "function") renderSyll(); return; }
  const cmap = new Map(), col = r => { if (!cmap.has(r)) cmap.set(r, RHYME_COLS[cmap.size % RHYME_COLS.length]); return cmap.get(r); };
  const tl = ta.value.split("\n");
  gut.innerHTML = rows.map(r => (r && r.rhyme ? `<div style="--c:${col(String(r.rkey || r.rhyme))}" title="rhymes on “${esc(r.end)}”">${esc(String(r.rhyme).slice(0, 2))}</div>` : "<div></div>")).join("");
  back.innerHTML = rows.map(r => `<div class="${r && r.hook ? "hook" : ""}"></div>`).join("");
  syl.innerHTML = rows.map((r, i) => {
    const s = tl[i].trim();
    if (/^\[.+\]$/.test(s)) return `<div class="tagl">§</div>`;
    if (!r || !isNum(r.syl)) { const n = s ? syllables(s) : ""; return `<div>${n}</div>`; }
    if (!isNum(r.notes)) return `<div class="${r.syl > 14 ? "long" : ""}">${r.syl}</div>`;
    const dd = r.syl - r.notes, cls = r.fit === "ok" ? "fit" : r.fit === "long" || r.fit === "short" ? (Math.abs(dd) <= 3 ? "near" : "off") : Math.abs(dd) <= 1 ? "fit" : Math.abs(dd) <= 3 ? "near" : "off";
    return `<div class="${cls}" title="${r.syl} syllables for ${r.notes} notes${dd > 1 ? ": too many words for the melody" : dd < -1 ? ": the melody has room for more words, or held notes" : ": fits"}">${r.syl}<small>/${r.notes}</small></div>`;
  }).join("");
  syl.classList.toggle("wide", rows.some(r => r && isNum(r.notes)));
  lyrScroll();
}
function lyrScroll() { const t = $("#lyrics").scrollTop; $("#syll").scrollTop = t; $("#rhymeGut").scrollTop = t; $("#lyrBack").style.transform = `translateY(${-t}px)`; }
function lyricLabPanel(why) {
  const box = $("#lyrLab"); if (!box) return;
  if (why === undefined) why = x2Why("lyric");
  if (why) { box.innerHTML = labMod("lyriclab") || labInfo().errors.lyriclab ? `<div class="ll-bar muted small"><span class="ms">spellcheck</span>Lyric lab: ${esc(why)}</div>` : ""; return; }
  const d = LY.d || {}, rows = lyNorm() || [], scheme = d.scheme || d.rhyme_scheme;
  const secs = pickArr(d, "sections").filter(isObj), hooks = pickArr(d, "hooks", "hook_lines").map(h => (isObj(h) ? { text: h.phrase || h.text || h.line, n: h.count ?? h.n ?? h.repeats, title: h.title } : { text: String(h) })).filter(h => h.text);
  const sugg = pickArr(d, "suggestions").map(x => (isObj(x) ? x.text : String(x))).filter(Boolean), st = isObj(d.stats) ? d.stats : {};
  const fit = rows.filter(r => r && isNum(r.notes) && isNum(r.syl)), off = fit.filter(r => Math.abs(r.syl - r.notes) > 3).length;
  const rh = LY.rhymes, rList = rh ? (Array.isArray(rh) ? rh : pickArr(rh, "rhymes", "words", "perfect", "results")).map(x => (isObj(x) ? { w: x.word || x.text, k: x.kind || x.type || "", s: x.score } : { w: String(x), k: "perfect rhyme" })).filter(x => x.w) : [];
  const near = rh && !Array.isArray(rh) ? pickArr(rh, "near", "slant").concat(pickArr(rh, "more")).map(x => (isObj(x) ? x.word || x.text : String(x))).filter(Boolean) : [];
  box.innerHTML = `<div class="ll-bar"><span class="ms">spellcheck</span><b>Lyric lab</b>${LY.busy ? `<span class="muted small">reading…</span>` : LY.err ? `<span class="muted small" title="${esc(LY.err)}">could not read the lyrics</span>` : ""}
      ${isObj(scheme) ? Object.entries(scheme).slice(0, 4).map(([k, v]) => `<span class="tagx" title="rhyme scheme of ${esc(k)}">${esc(words(k))} ${esc(v)}</span>`).join("") : scheme ? `<span class="tagx">rhymes ${esc(String(scheme).slice(0, 24))}</span>` : secs.slice(0, 4).map(s => s.scheme ? `<span class="tagx">${esc(s.name || "")} ${esc(s.scheme)}</span>` : "").join("")}
      ${fit.length ? `<span class="tagx ${off ? "warn" : "ok"}" title="Lines whose syllables are more than 3 away from the melody's notes">${off ? off + " line" + (off > 1 ? "s" : "") + " off the melody" : "all lines fit the melody"}</span>` : ""}
      ${hooks.length ? `<span class="tagx hook" title="${esc(hooks.map(h => h.text + (h.n ? " ×" + h.n : "")).join(" / "))}">hook “${esc(String(hooks[0].text).slice(0, 28))}”${hooks[0].n ? " ×" + hooks[0].n : ""}</span>` : ""}
      ${isNum(st.rhymed_pct) ? `<span class="tagx" title="Lines whose end word rhymes with another line">${Math.round(st.rhymed_pct)}% rhymed</span>` : ""}
      ${isObj(d.melody) && d.melody.source ? `<span class="tagx" title="${esc(d.melody.note || "")}">notes from the score</span>` : ""}</div>
    ${sugg.length ? `<ul class="ll-tips">${sugg.slice(0, 3).map(t => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}
    ${LY.sel ? `<div class="ll-rhymes"><span class="muted small">Rhymes for <b>${esc(LY.sel)}</b></span>${LY.rErr ? `<span class="muted small">${esc(LY.rErr)}</span>` : rh == null ? `<span class="muted small">…</span>` : rList.length || near.length ? rList.slice(0, 14).map(x => `<button class="chip" data-rw="${esc(x.w)}" title="${esc(x.k || "rhyme")} · click to use it">${esc(x.w)}</button>`).join("") + near.slice(0, 8).map(w => `<button class="chip near" data-rw="${esc(w)}" title="near rhyme">${esc(w)}</button>`).join("") : `<span class="muted small">none found</span>`}</div>` : ""}`;
}
function lyricSelWord() {
  const ta = $("#lyrics"), v = ta.value; let a = ta.selectionStart, b = ta.selectionEnd;
  if (a === b) return "";
  const s = v.slice(a, b).trim();
  return /^[\p{L}\p{M}'’-]{2,30}$/u.test(s) ? s : "";
}
function rhymeSchedule() {
  clearTimeout(LY.rTimer);
  LY.rTimer = setTimeout(async () => {
    const w = lyricSelWord(); if (!w || w === LY.sel) { if (!w && LY.sel) { LY.sel = ""; LY.rhymes = null; lyricLabPanel(); } return; }
    if (!x2Has("rhymes") && !x2Has("rhymesPost")) return;
    LY.sel = w; LY.rhymes = null; LY.rErr = null; lyricLabPanel();
    try { const q = { word: w, lang: lyLang(), limit: 24 }; LY.rhymes = x2Has("rhymes") ? await x2Get("rhymes", q) : await x2Post("rhymesPost", q); } catch (e) { LY.rErr = e.message; }
    if (LY.sel === w) lyricLabPanel();
  }, 320);
}
$("#lyrics").addEventListener("input", () => { lyricLabSchedule(); });
$("#lyrics").addEventListener("scroll", lyrScroll);
["select", "mouseup", "keyup"].forEach(ev => $("#lyrics").addEventListener(ev, rhymeSchedule));
$("#lyrLab").addEventListener("mousedown", e => { if (e.target.closest("[data-rw]")) e.preventDefault(); });
$("#lyrLab").addEventListener("click", e => {
  const b = e.target.closest("[data-rw]"); if (!b) return;
  const ta = $("#lyrics"), a = ta.selectionStart, z = ta.selectionEnd, w = b.dataset.rw;
  if (a === z || ta.value.slice(a, z).trim() !== LY.sel) { navigator.clipboard && navigator.clipboard.writeText(w); return toast(`“${w}” copied — select a word to replace it`); }
  ta.setRangeText(w, a, z, "select"); ta.focus(); ta.dispatchEvent(new Event("input")); store.lyrics = ta.value; save();
  LY.sel = w; LY.rhymes = null; rhymeSchedule();
});

// ================================================================== prompt coach
const CO = { at: "", d: null, err: null, timer: 0, n: 0, open: store.coachOpen !== false };
function coachSchedule(now) { clearTimeout(CO.timer); CO.timer = setTimeout(coachRun, now ? 0 : 900); }
async function coachRun() {
  const box = $("#coachBox"); if (!box) return;
  const why = x2Has("coach") || x2Has("coachPost") ? null : x2Why("coach");
  if (why) { box.hidden = !labMod("create") && !labInfo().errors.create; box.innerHTML = box.hidden ? "" : `<div class="co-h muted small"><span class="ms">school</span>Prompt coach: ${esc(why)}</div>`; return; }
  const style = $("#style").value.trim(), engine = { ace: "ace_step", flash: "ace_music" }[store.engine] || "yue2", key = engine + "|" + style + "|" + (B.lang || ""), n = ++CO.n;
  if (key === CO.at && CO.d) return coachPanel();
  let d = null, err = null;
  try { const q = { prompt: style, engine }; d = x2Has("coach") ? await x2Get("coach", q) : await x2Post("coachPost", q); } catch (e) { err = e.message; }
  if (CO.n !== n) return;
  Object.assign(CO, { d, err, at: d ? key : "" }); coachPanel();
}
function coachPanel() {
  const box = $("#coachBox"); if (!box) return; box.hidden = false;
  const d = CO.d || {}, style = $("#style").value.toLowerCase();
  const item = x => (isObj(x) ? { w: x.term || x.word || x.tag || "", lift: x.effect ?? x.lift ?? x.delta, n: x.n ?? x.count, conf: x.confidence || "", why: [x.text, x.note, x.confidence ? x.confidence + " evidence" : "", isNum(x.n) ? "in " + x.n + " prompts" : ""].filter(Boolean).join(" · ") } : { w: String(x) });
  const works = pickArr(d, "works", "good", "positive").map(item).filter(x => x.w && x.conf !== "weak");
  const avoid = pickArr(d, "struggles", "avoid", "bad", "negative").map(item).filter(x => x.w && x.conf !== "weak");
  const dr = isObj(d.draft) ? d.draft : {};
  const tips = pickArr(d, "suggestions", "tips").map(x => (isObj(x) ? { text: x.text || "", add: x.add || "" } : { text: String(x) }))
    .concat((dr.add || []).slice(0, 3).map(a => (isObj(a) ? { text: `Try adding “${a.term}”${isNum(a.effect) ? ` (${a.effect > 0 ? "+" : ""}${Math.round(a.effect * 100)} in your ratings)` : ""}.`, add: a.term, tip: a.text } : { text: `Try adding “${a}”.`, add: String(a) })))
    .concat(dr.note ? [{ text: dr.note }] : []).concat(asList(d.caveats).map(c => ({ text: c }))).filter(x => x.text || x.add);
  const n = pickNum(d, "songs", "prompts", "based_on");
  const has = w => style.includes(String(w).toLowerCase());
  const liftT = v => (isNum(v) ? (v > 0 ? "+" : "") + (Math.abs(v) <= 1 ? Math.round(v * 100) : Math.round(v)) : "");
  box.innerHTML = `<details class="co" ${CO.open ? "open" : ""}><summary><span class="ms">school</span><b>Prompt coach</b><span class="muted small">${CO.err ? "could not load" : n ? `learned from ${n} of your songs` : "learns from your ratings and take checks"}</span></summary>
    ${CO.err ? `<div class="muted small">${esc(CO.err)}</div>` : !works.length && !avoid.length && !tips.length ? `<div class="muted small">${esc(asText(d.note || d.message) || "Rate a few songs and run take checks: the coach learns which words work for you.")}</div>` : `
    ${works.length ? `<div class="co-row"><span class="co-l">Works for you</span><div class="chips">${works.slice(0, 6).map(x => `<button type="button" class="chip co-add${has(x.w) ? " on" : ""}" data-add="${esc(x.w)}" title="${esc(x.why || (x.n ? "in " + x.n + " songs" : ""))}${has(x.w) ? " · already in the style" : " · click to add"}"><span class="ms">${has(x.w) ? "check" : "add"}</span>${esc(x.w)}${isNum(x.lift) ? `<small>${liftT(x.lift)}</small>` : ""}</button>`).join("")}</div></div>` : ""}
    ${avoid.length ? `<div class="co-row"><span class="co-l">Has not worked</span><div class="chips">${avoid.slice(0, 5).map(x => `<button type="button" class="chip co-rm${has(x.w) ? " hit" : ""}" data-rm="${esc(x.w)}" title="${esc(x.why || "")}${has(x.w) ? " · in your style now: click to remove" : ""}">${has(x.w) ? `<span class="ms">remove</span>` : ""}${esc(x.w)}${isNum(x.lift) ? `<small>${liftT(x.lift)}</small>` : ""}</button>`).join("")}</div></div>` : ""}
    ${tips.length ? `<ul class="co-tips">${tips.slice(0, 2).map(t => `<li title="${esc(t.tip || "")}">${esc(t.text)}${t.add && !has(t.add) ? ` <button class="text-btn" data-add="${esc(t.add)}"><span class="ms">add</span>${esc(t.add)}</button>` : ""}</li>`).join("")}</ul>` : ""}`}</details>`;
}
$("#coachBox").addEventListener("toggle", e => { if (e.target.matches("details.co")) { CO.open = e.target.open; store.coachOpen = CO.open; save(); } }, true);
$("#coachBox").addEventListener("click", e => {
  const a = e.target.closest("[data-add]"), r = e.target.closest("[data-rm]"), st = $("#style");
  if (a) { const w = a.dataset.add; if (st.value.toLowerCase().includes(w.toLowerCase())) return; st.value = [st.value.trim().replace(/,\s*$/, ""), w].filter(Boolean).join(", "); }
  else if (r) { const w = r.dataset.rm, re = new RegExp(`(^|,)\\s*[^,]*\\b${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b[^,]*`, "i"); if (!re.test(st.value)) return; st.value = st.value.replace(re, "").replace(/^\s*,\s*/, "").replace(/,\s*,/g, ","); }
  else return;
  store.bLink = false; syncBuilderUI(); store.style = st.value; save(); updateEstimate(); coachPanel(); coachSchedule();
});
$("#style").addEventListener("input", () => coachSchedule());
$("#engineSeg").addEventListener("click", () => coachSchedule(true));      // the coach learns per engine

// ================================================================== hum to song
const HUM = { rec: null, chunks: [], blob: null, url: "", upload: null, name: "", t0: 0, timer: 0, an: null, stream: null, busy: false, err: null, lvl: 0, useCreate: true };
function humRender() {
  const body = $("#humBody"); if (!body) return;
  const why = x2Why("hum");
  $("#humSummary").textContent = why ? "not available yet" : HUM.upload ? "recording ready" : "record a tune, get a song that follows it";
  if (why) { body.innerHTML = offBody("Hum, whistle or sing a tune for 10–40 seconds. The melody is written down as a score, and a song is sung on it with your style and lyrics.", why, ["create"]); return; }
  const recOK = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
  const recording = HUM.rec && HUM.rec.state === "recording";
  body.innerHTML = `<div class="hum-rec">
      <button class="hum-btn${recording ? " on" : ""}" id="humRec" ${recOK ? "" : "disabled title='This browser cannot record'"} aria-pressed="${recording}" aria-label="${recording ? "Stop recording" : "Record"}"><span class="ms fill">${recording ? "stop" : "mic"}</span></button>
      <div class="hum-meter"><div class="hum-lv" id="humLv"><i style="width:${Math.round(HUM.lvl * 100)}%"></i></div><span class="mono" id="humT">${recording ? fmtT((performance.now() - HUM.t0) / 1000) : HUM.blob || HUM.upload ? (HUM.name || "recording") : recOK ? "press to record · 10–40 s" : "recording is not available here: upload a file"}</span></div></div>
    ${HUM.url ? `<audio controls src="${esc(HUM.url)}" class="hum-audio"></audio>` : ""}
    <div class="dropzone small" id="humDrop"><span class="ms">upload_file</span><div>…or drop a recording, or <label class="link">browse<input type="file" id="humFile" accept="audio/*" hidden></label></div></div>
    <label class="check"><input type="checkbox" id="humUse" ${HUM.useCreate ? "checked" : ""}> Use the style and lyrics above <small>otherwise the melody is hummed with no words</small></label>
    ${HUM.err ? labErr(HUM.err) : ""}
    <div class="lab-go"><button class="btn filled small" id="humGo" ${labAct(!HUM.blob && !HUM.upload ? "Record or upload a tune first." : HUM.busy ? "Uploading…" : null, x2Kind("hum"))} data-lock-any="1"><span class="ms">auto_awesome</span>Make the song</button>${x2Has("humMelody") ? `<button class="text-btn" id="humScore" ${HUM.blob || HUM.upload ? "" : "disabled"}><span class="ms">music_note</span>Score only</button>` : ""}<span class="muted">A few minutes; the new song opens when it is ready.</span></div>
    ${labStrip(x2Kind("hum") + (x2Has("humMelody") ? "," + x2Kind("humMelody") : ""), "")}
    ${humFollow()}`;
  const dz = $("#humDrop"); dropZone(dz, humFile);
  labTick();
}
// the song in the player was made from a hum: how closely it follows it (vs. chance), and the hum itself
function humFollow() {
  const m = S.cur; if (!m || m.kind !== "hum" || !x2Has("humInfo")) return "";
  if (HUM.infoId !== m.id) { HUM.infoId = m.id; HUM.info = null; x2Get("humInfo", { song: m.id }).then(d => { if (HUM.infoId === m.id) { HUM.info = d || {}; humRender(); } }).catch(() => { HUM.info = {}; }); return ""; }
  const d = HUM.info || {}, ag = isObj(d.agreement) ? d.agreement : null, tl = ag && ag.time_locked, ch = ag && ag.chance;
  const w = tl && isNum(tl.within_1_pct) ? tl.within_1_pct : null, c = ch && isNum(ch.time_locked_within_1_pct) ? ch.time_locked_within_1_pct : null;
  return `<div class="hum-follow"><div class="label-row"><b><span class="ms ic">graphic_eq</span>${esc(m.title)}</b><span class="hint">made from a hum</span></div>
    <audio controls preload="none" class="hum-audio" src="/files/songs/${esc(m.id)}/hum.wav"></audio>
    <div class="muted small">${[d.bpm ? Math.round(d.bpm) + " BPM" + (d.bpm_source ? " (" + esc(d.bpm_source) + ")" : "") : "", d.key ? esc(d.key) : "", isNum(d.melody_bars) ? d.melody_bars + " bars of melody" : "", Array.isArray(d.notes) ? d.notes.length + " notes" : ""].filter(Boolean).join(" · ")}</div>
    ${isNum(w) ? `<div class="hum-ag"><span>Follows the hum</span>${bar(w)}<b class="mono">${Math.round(w)}%</b>${isNum(c) ? `<small class="muted">chance ${Math.round(c)}%</small>` : ""}</div>${ag.note ? `<div class="muted small">${esc(ag.note)}</div>` : ""}` : ""}</div>`;
}
async function humRecToggle() {
  if (HUM.rec && HUM.rec.state === "recording") { HUM.rec.stop(); return; }
  if (HUM.asking) return;
  HUM.asking = true;
  try {
    HUM.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: true } });
  } catch (e) { HUM.err = "The microphone is not available: " + e.message; return humRender(); } finally { HUM.asking = false; }
  HUM.err = null; HUM.chunks = []; HUM.blob = null; HUM.upload = null; if (HUM.url) URL.revokeObjectURL(HUM.url); HUM.url = "";
  const ctx = ensureCtx(), src = ctx.createMediaStreamSource(HUM.stream); HUM.an = ctx.createAnalyser(); HUM.an.fftSize = 1024; src.connect(HUM.an);
  HUM.rec = new MediaRecorder(HUM.stream);
  HUM.rec.ondataavailable = e => e.data.size && HUM.chunks.push(e.data);
  HUM.rec.onstop = () => { clearInterval(HUM.timer); HUM.stream.getTracks().forEach(t => t.stop()); HUM.blob = new Blob(HUM.chunks, { type: HUM.rec.mimeType || "audio/webm" }); HUM.url = URL.createObjectURL(HUM.blob); HUM.name = `hum ${fmtT((performance.now() - HUM.t0) / 1000)}`; HUM.lvl = 0; humRender(); };
  HUM.rec.start(250); HUM.t0 = performance.now();
  if (!audio.paused) audio.pause();
  const buf = new Float32Array(1024);
  HUM.timer = setInterval(() => {
    HUM.an.getFloatTimeDomainData(buf); let ss = 0; for (const v of buf) ss += v * v; HUM.lvl = clamp((20 * Math.log10(Math.sqrt(ss / buf.length) + 1e-9) + 60) / 60, 0, 1);
    const lv = $("#humLv i"), t = $("#humT"); if (lv) lv.style.width = Math.round(HUM.lvl * 100) + "%"; const s = (performance.now() - HUM.t0) / 1000; if (t) t.textContent = fmtT(s) + (s > 45 ? " · long enough" : "");
    if (s > 90) HUM.rec.stop();
  }, 80);
  humRender();
}
function humFile(f) { if (!/^audio\//.test(f.type) && !/\.(wav|mp3|m4a|flac|aac|ogg|webm|aiff?)$/i.test(f.name)) return toast("That is not an audio file"); HUM.blob = f; HUM.upload = null; HUM.name = f.name; if (HUM.url) URL.revokeObjectURL(HUM.url); HUM.url = URL.createObjectURL(f); humRender(); }
async function humSubmit(feat) {
  if (!HUM.upload && HUM.blob) {
    HUM.busy = true; humRender();
    try { const f = HUM.blob instanceof File ? HUM.blob : new File([HUM.blob], "hum." + (/ogg/.test(HUM.blob.type) ? "ogg" : /mp4|m4a/.test(HUM.blob.type) ? "m4a" : "webm"), { type: HUM.blob.type }); HUM.upload = (await uploadFile(f)).upload; }
    catch (e) { HUM.busy = false; HUM.err = "Upload failed: " + e.message; return humRender(); }
    HUM.busy = false;
  }
  const p = Object.assign(HUM.useCreate ? baseParams() : { project: curProject(), steps: Number(store.qual) }, { upload: HUM.upload, source: HUM.upload });
  if (!HUM.useCreate) { p.lyrics = ""; p.style = $("#style").value.trim(); }
  const t = (HUM.useCreate && titleOf(p)) || "Hummed tune";
  x2Run(feat, p, (feat === "hum" ? "Hum to song · " : "Hum → score · ") + t);
  humRender();
}
$("#humBody").addEventListener("click", e => {
  if (e.target.closest("#humRec")) return humRecToggle();
  if (e.target.closest("#humGo")) return humSubmit("hum");
  if (e.target.closest("#humScore")) return humSubmit("humMelody");
});
$("#humBody").addEventListener("change", e => { if (e.target.id === "humFile" && e.target.files[0]) humFile(e.target.files[0]); if (e.target.id === "humUse") HUM.useCreate = e.target.checked; });

// ================================================================== take farm
const FARM_RANK = [["qc", "Take check"], ["lyric", "Words understood"], ["genre", "Genre fit"], ["groove", "Groove"]];
const FARM = { n: Number(store.farmN) || 3, rank: (store.farmRank || ["qc", "lyric"]).filter(k => FARM_RANK.some(r => r[0] === k)), list: null, err: null, loading: false, last: null };
async function farmLoad() {
  if (!x2Has("farms")) return farmRender();
  FARM.loading = true;
  try {
    const d = await x2Get("farms", {}); FARM.list = Array.isArray(d) ? d : pickArr(d, "farms", "runs", "items"); FARM.err = null;
    const f0 = FARM.list[0]; if (f0 && x2Has("farmGet") && (!FARM.last || FARM.last.id !== f0.id || FARM.last.status === "running")) FARM.last = await x2Get("farmGet", { id: f0.id });
  } catch (e) { FARM.err = e.message; FARM.list = FARM.list || []; }
  FARM.loading = false; farmRender();
}
function farmTakes(f) {
  const tbl = pickArr(f, "table").length ? pickArr(f, "table") : pickArr(f, "takes", "ranked", "results");
  return tbl.filter(isObj).map((t, i) => ({ id: t.song || t.id, rank: t.rank ?? i + 1, score: t.score ?? t.total, parts: isObj(t.parts) ? t.parts : isObj(t.scores) ? t.scores : {}, seed: t.seed, kept: !!(t.kept || t.best || (f.best && t.song === f.best)), status: t.error ? "failed" : t.verdict || t.status || "", deleted: !!t.deleted }))
    .sort((a, b) => (isNum(b.score) ? b.score : -1) - (isNum(a.score) ? a.score : -1));
}
function farmRender() {
  const body = $("#farmBody"); if (!body) return;
  const why = x2Why("farm");
  $("#farmSummary").textContent = why ? "not available yet" : "many seeds, ranked, best kept";
  if (why) { body.innerHTML = offBody("Queues several takes of the song in the form above with different seeds, scores each one (take check, groove, genre fit) and keeps the best.", why, ["create"]); return; }
  if (FARM.list == null && !FARM.loading && x2Has("farms")) setTimeout(farmLoad);
  const f = FARM.last || (FARM.list || [])[0], takes = f ? farmTakes(f) : [];
  const partW = { qc: "check", groove: "groove", genre: "genre", lyric: "words" };
  body.innerHTML = `<div class="row2"><div class="stack">Takes<div class="seg small" id="farmN" role="radiogroup" aria-label="Number of takes">${[2, 3, 4, 6].map(n => `<button data-v="${n}" class="${FARM.n === n ? "on" : ""}" role="radio" aria-checked="${FARM.n === n}">${n}</button>`).join("")}</div></div>
      <div class="stack">Rank by<div class="chips" id="farmRank">${FARM_RANK.map(([k, l]) => `<button type="button" class="chip${FARM.rank.includes(k) ? " on" : ""}" data-k="${k}" aria-pressed="${FARM.rank.includes(k)}">${l}</button>`).join("")}</div></div></div>
    <div class="muted small">Uses the style, lyrics, length and quality set above.${FARM.rank.includes("genre") || FARM.rank.includes("groove") ? " Genre and groove add about 2 minutes of listening per take." : ""} ${FARM.n} takes at ${{ 8: "Fast", 16: "High", 32: "Studio" }[store.qual] || "Fast"} quality is roughly ${fmt(FARM.n * (((typeof estimateSecs === "function" ? estimateSecs(baseParams()) : {}).t || 120) + 30) + (FARM.rank.includes("genre") || FARM.rank.includes("groove") ? FARM.n * 110 : 0))} of work.</div>
    <div class="lab-go"><button class="btn filled small" id="farmGo" ${labAct(!$("#style").value.trim() ? "Write a style above first." : !FARM.rank.length ? "Pick at least one way to rank." : null, x2Kind("farm"))} data-lock-any="1"><span class="ms">agriculture</span>Grow ${FARM.n} takes</button></div>
    ${labStrip(x2Kind("farm"), "")}
    ${FARM.err ? labErr(FARM.err) : ""}
    ${takes.length ? `<div class="farm-h"><b>${esc(f.title || f.name || "Last farm")}</b><span class="muted small">${f.created ? ago(f.created) + " ago · " : ""}${takes.length}${f.n ? "/" + f.n : ""} takes${f.status && f.status !== "done" ? " · " + esc(f.status) : ""}</span></div>${f.summary ? `<div class="muted small">${esc(asText(f.summary))}</div>` : ""}
      <table class="farm-tbl"><thead><tr><th>#</th><th></th><th>Take</th>${FARM_RANK.map(([k]) => `<th title="${k}">${partW[k] || k}</th>`).join("")}<th>Score</th></tr></thead><tbody>
      ${takes.map((t, i) => { const s = songById(t.id); return `<tr class="${i === 0 ? "best" : ""}${t.kept ? " kept" : ""}"><td class="mono">${i + 1}</td><td>${t.id && s && s.has_audio ? `<button class="icon-btn small" data-hear="${esc(t.id)}" aria-label="Play take ${i + 1}"><span class="ms fill">play_arrow</span></button>` : ""}</td>
        <td class="nm">${t.kept || i === 0 ? `<span class="ms fill star" title="${t.kept ? "kept" : "best"}">star</span>` : ""}${s ? `<a href="#" data-open="${esc(t.id)}">${esc(s.title)}</a>` : `<span class="muted">${t.id && (t.deleted || S.songs.length) ? "deleted" : esc(t.status || "pending")}</span>`}${t.seed != null ? `<small class="mono"> · seed ${t.seed}</small>` : ""}</td>
        ${FARM_RANK.map(([k]) => { const v = t.parts[k]; const p = isObj(v) ? v.score : v; return `<td class="mono">${isNum(p) ? Math.round(to100(p)) : "—"}</td>`; }).join("")}
        <td><span class="farm-sc">${isNum(t.score) ? bar(to100(t.score)) + `<b class="mono">${Math.round(to100(t.score))}</b>` : "—"}</span></td></tr>`; }).join("")}</tbody></table>` : ""}`;
  labTick();
}
$("#farmBody").addEventListener("click", e => {
  const t = e.target;
  const n = t.closest("#farmN button"); if (n) { FARM.n = Number(n.dataset.v); store.farmN = FARM.n; save(); return farmRender(); }
  const r = t.closest("#farmRank .chip"); if (r) { const k = r.dataset.k; FARM.rank = FARM.rank.includes(k) ? FARM.rank.filter(x => x !== k) : FARM.rank.concat(k); store.farmRank = FARM.rank; save(); return farmRender(); }
  const h = t.closest("[data-hear]"); if (h) return selectSong(h.dataset.hear, true);
  const o = t.closest("[data-open]"); if (o) { e.preventDefault(); return selectSong(o.dataset.open); }
  if (t.closest("#farmGo")) {
    const weights = {}; FARM_RANK.forEach(([k]) => { weights[k] = FARM.rank.includes(k) ? 1 : 0; });
    const p = Object.assign(baseParams(), { n: FARM.n, weights }); delete p.seed;
    if (FARM.rank.includes("genre") || FARM.rank.includes("groove")) p.analyze = true;
    if (FARM.rank.includes("groove") && S.cur && S.cur.has_analysis) p.reference = S.cur.id;
    return x2Run("farm", p, `Take farm ×${FARM.n} · ${titleOf(p)}`); }
});
// a farm finishing (or one take of it) refreshes the table; the best take opens if nothing is playing
function farmDone(j, r) {
  FARM.last = isObj(r) && farmTakes(r).length ? Object.assign({ title: j.title }, r) : FARM.last;
  farmLoad();
  const best = isObj(r) && (r.best || r.song || (farmTakes(r)[0] || {}).id);
  toast("Take farm finished" + (best && songById(best) ? ": best is “" + songById(best).title + "”" : ""), best ? "Open" : null, () => selectSong(best), { icon: "agriculture", ms: 12000 });
}
// register "done" handlers once the real job kinds are known
function create2Wire() {
  const fk = x2Kind("farm"); if (fk && !LAB.done[fk]) { LAB.done[fk] = farmDone; LAB.done[fk].own = true; }
  const hk = x2Kind("hum"); if (hk && !LAB.done[hk]) LAB.done[hk] = async (j, r) => { if (r && r.song && audio.paused) await selectSong(r.song); };
}
const _cc2 = lab2CapsChanged;
lab2CapsChanged = function () { _cc2(); create2Wire(); };
