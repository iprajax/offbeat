/* OffBeat — the "understanding" side of a song, as two pages inside the Emotion view:
   Understand: listening notes (listen module), where they disagree with the measurements, "Ask about this song",
               and genre match (genre module: classify + match against a genre or one of your DNA profiles).
   Arc:        target emotion arc against the measured one, the fit score and "Shape to this arc" (arc module). */
"use strict";
const UND = { id: null, notes: null, nErr: null, nLoading: false, depth: "full", cls: null, cErr: null, match: null, mErr: null, target: "", genres: null, profiles: null, asking: "" };
const asList = v => (Array.isArray(v) ? v.filter(x => x != null && x !== "").map(x => (isObj(x) ? x.text || x.name || x.label || JSON.stringify(x) : String(x))) : v ? [String(v)] : []);
const asText = v => (Array.isArray(v) ? asList(v).join(", ") : isObj(v) ? Object.entries(v).map(([k, x]) => `${words(k)}: ${asList(x).join(", ")}`).join(" · ") : v ? String(v) : "");
const bar = (v, cls = "") => `<span class="hbar ${cls}"><i style="width:${Math.max(0, Math.min(100, v || 0)).toFixed(0)}%"></i></span>`;

async function understandShow(force) {
  const box = $("#emoUnderstand"), m = S.cur; if (!m) return;
  if (!m.has_audio) { box._built = false; box.innerHTML = labEmpty("music_note", "No audio yet", "Render this score first — the listening notes and the genre match are made from the recording."); return; }
  if (!box._built) { box._built = true; box.innerHTML = `<div class="und-grid"><section class="lab-card" id="listenCard"></section><section class="lab-card" id="genreCard"></section></div><div id="undAbout"></div>`; }
  $("#undAbout").innerHTML = labAbout("listen", "genre");
  if (UND.id !== m.id || force) {
    Object.assign(UND, { id: m.id, notes: null, nErr: null, cls: null, cErr: null, match: null, mErr: null, target: "", asking: "", nLoading: false, cLoading: false, mLoading: false });
    renderListen(); renderGenreMatch();
    listenLoad(); genreMatchLoad();
  } else { renderListen(); renderGenreMatch(); }
  labTick();
}
// ------------------------------------------------------------------ listening notes
async function listenLoad() {
  const sid = UND.id;
  if (labWhy("listen", { get: "notes", model: false })) return renderListen();
  UND.nLoading = true; renderListen();
  let n = null, err = null;
  try { n = await labGet("listen", "notes", { song: sid }); } catch (e) { err = e.message; }
  if (UND.id !== sid) return;
  Object.assign(UND, { notes: n || UND.notes, nErr: err, nLoading: false }); renderListen(); labTick();
}
const listenHas = () => { const n = UND.notes; return !!(n && (n.summary || (isObj(n.genre) ? n.genre.primary : n.genre) || (n.instruments || []).length)); };
const listenQA = () => ((UND.notes || {}).qa || []).map(x => (isObj(x) ? { q: x.q ?? x.question ?? "", a: x.a ?? x.answer ?? "", checks: (x.checks || []).filter(isObj) } : Array.isArray(x) ? { q: x[0], a: x[1], checks: [] } : null)).filter(x => x && (x.q || x.a));
function askHTML() {
  const whyAsk = labWhy("listen", { job: "ask", model: /flamingo|listen|audio/i, what: "listening model" }), qa = listenQA();
  return `<div class="ask"><h4><span class="ms">forum</span>Ask about this song</h4>
      <div class="ask-log" id="askLog" aria-live="polite">${qa.map(x => `<div class="qa"><div class="q">${esc(x.q)}</div><div class="a">${esc(x.a)}</div>${x.checks.filter(c => c.agrees === false).map(c => `<div class="qa-check"><span class="ms">error</span>The studio measured ${esc(asText(c.measured))}, not ${esc(asText(c.claim))}.${c.note ? " " + esc(c.note) : ""}</div>`).join("")}</div>`).join("") || `<div class="muted small">Ask anything you would ask a producer who has just heard the song.</div>`}</div>
      <div class="chips" id="askChips">${["What would make the chorus hit harder?", "Does the vocal sit well in the mix?", "Which instrument should lead the intro?"].map(q => `<button class="chip" type="button">${q}</button>`).join("")}</div>
      <div class="ask-row"><input type="text" id="askQ" maxlength="300" placeholder="e.g. Is the dhol too loud against the voice?" aria-label="Your question" value="${esc(UND.asking)}"><button class="btn tonal small" id="askGo" ${labAct(whyAsk, "ask")}><span class="ms">send</span>Ask</button></div>${labOff(whyAsk)}
    </div>`;
}
function renderListen() {
  const card = $("#listenCard"), m = S.cur; if (!card || !m) return;
  const off = labWhy("listen", { get: "notes", model: false });
  const intro = "The listening model plays the whole song and writes notes: genre, instruments, vocals, mood, structure, production, what works, what does not, and what to try. Its claims about tempo and key are checked against the studio's own measurements.";
  if (off) { card.innerHTML = labEmpty("hearing", "Listening notes", intro, labOff(off)); return; }
  if (UND.nLoading && !UND.notes) { card.innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Loading the listening notes…</div>`; return; }
  const whyRun = labWhy("listen", { job: "listen", model: /flamingo|listen|audio/i, what: "listening model" });
  const strip = labStrip("listen,ask", m.id), nc = `<div class="nc-note"><span class="ms">info</span><span>Analysis text only. The listening model is licensed for non-commercial use: let these notes guide your work, but do not publish them.</span></div>`;
  const depthSeg = `<div class="seg small" id="lsDepth" role="radiogroup" aria-label="How deep">${[["quick", "Quick · 3 questions"], ["full", "Full notes"]].map(([v, l]) => `<button data-v="${v}" class="${UND.depth === v ? "on" : ""}" role="radio" aria-checked="${UND.depth === v}">${l}</button>`).join("")}</div>`;
  if (UND.nErr) { card.innerHTML = `<div class="lab-h"><b>Listening notes</b></div>${labErr("Could not load the notes: " + UND.nErr)}<div class="lab-go"><button class="btn tonal small" id="lsRetry"><span class="ms">refresh</span>Try again</button></div>`; return; }
  if (!listenHas()) {
    card.innerHTML = labEmpty("hearing", "No listening notes yet", intro + " It needs a few minutes and a lot of memory, so it waits for other jobs to finish.",
      `${depthSeg}<button class="btn filled" id="lsGo" ${labAct(whyRun, "listen")}><span class="ms">hearing</span>Listen to this song</button>${labOff(whyRun)}`) + askHTML() + strip + nc;
    const lg = $("#askLog"); if (lg) lg.scrollTop = lg.scrollHeight;
    return;
  }
  const n = UND.notes, g = isObj(n.genre) ? n.genre : { primary: n.genre }, checks = (n.checks || []).filter(isObj);
  const bad = checks.filter(c => c.agrees === false), good = checks.filter(c => c.agrees !== false);
  const chips = (arr, cls = "") => asList(arr).map(x => `<span class="chip static ${cls}">${esc(x)}</span>`).join("");
  const fact = (l, v) => (v ? `<div class="lfact"><i>${l}</i><div>${v}</div></div>` : "");
  const lst = (title, icon, cls, arr) => { const a = asList(arr); return a.length ? `<div class="llist ${cls}"><h4><span class="ms">${icon}</span>${title}</h4><ul>${a.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""; };
  const unchecked = (n.unchecked || []).filter(isObj);
  const chk = c => `<li class="${c.agrees === false ? "no" : "yes"}"><span class="ms">${c.agrees === false ? "error" : "check_circle"}</span><div>${c.topic ? `<span class="tagx">${esc(words(c.topic))}</span> ` : ""}<b>${c.agrees === false ? "Disagrees" : "Agrees"}</b> — the notes say <q>${esc(asText(c.claim))}</q>; the studio measured <q>${esc(asText(c.measured))}</q>${c.note ? `<br><span class="muted">${esc(c.note)}</span>` : ""}</div></li>`;
  const qLabel = Object.fromEntries((((labMod("listen") || {}).caps || {}).questions || []).filter(isObj).map(q => [q.id, q.label]));
  card.innerHTML = `<div class="lab-h"><b>Listening notes</b><span class="muted">${n.created ? "written " + ago(n.created) + " ago" : ""}${n.depth ? " · " + esc(n.depth) : ""}</span><span class="grow"></span>
      <button class="tbtn" id="lsAgain" ${labAct(whyRun, "listen")} title="Listen again and rewrite the notes (full)"><span class="ms">refresh</span>Listen again</button></div>
    ${n.summary ? `<p class="lsum">${esc(asText(n.summary))}</p>` : ""}
    <div class="lfacts">
      ${fact("Genre", [g.primary ? `<b>${esc(asText(g.primary))}</b>` : "", chips(g.sub), asList(g.fusion).length ? `<span class="muted">fused with</span> ${chips(g.fusion)}` : ""].filter(Boolean).join(" "))}
      ${fact("Feel", esc(asText(n.tempo_feel)))}${fact("Instruments", chips(n.instruments))}${fact("Vocals", esc(asText(n.vocals)))}
      ${fact("Mood", chips(n.mood))}${fact("Structure", esc(asText(n.structure)))}${fact("Production", esc(asText(n.production)))}
    </div>
    ${bad.length || good.length ? `<div class="lchecks"><h4><span class="ms">fact_check</span>Checked against the measurements</h4>
      ${bad.length ? `<ul>${bad.map(chk).join("")}</ul><div class="muted small">Where they disagree, trust neither blindly: listen for yourself.</div>` : `<div class="muted small">Nothing the notes claim about tempo or key contradicts the measurements.</div>`}
      ${good.length ? `<details><summary>${good.length} claim${good.length > 1 ? "s" : ""} that agree</summary><ul>${good.map(chk).join("")}</ul></details>` : ""}
      ${unchecked.length ? `<details><summary>${unchecked.length} claim${unchecked.length > 1 ? "s" : ""} that could not be checked</summary><ul>${unchecked.map(u => `<li class="yes"><span class="ms" style="color:var(--faint)">help</span><div><q>${esc(asText(u.claim))}</q> — ${esc(u.why || "")}</div></li>`).join("")}</ul></details>` : ""}</div>` : ""}
    <div class="llists">${lst("What works", "thumb_up", "plus", n.strengths)}${lst("What holds it back", "report", "minus", n.weaknesses)}${lst("Things to try", "lightbulb", "idea", n.suggestions)}</div>
    ${askHTML()}${strip}
    ${isObj(n.raw) && Object.keys(n.raw).length ? `<details class="lraw"><summary>Everything the listening model said</summary>${Object.entries(n.raw).map(([q, a]) => `<div class="qa"><div class="q">${esc(qLabel[q] || words(q))}</div><div class="a">${esc(asText(a))}</div></div>`).join("")}</details>` : ""}${nc}`;
  const log = $("#askLog"); log.scrollTop = log.scrollHeight;
}
function listenAsk() {
  const q = $("#askQ").value.trim(), m = S.cur; if (!q) { $("#askQ").focus(); return toast("Type a question first"); }
  UND.asking = ""; $("#askQ").value = "";
  labRun("ask", { song: m.id, question: q }, "Question · " + m.title);
}
$("#emoUnderstand").addEventListener("click", e => {
  const t = e.target, m = S.cur; if (!m) return;
  const dp = t.closest("#lsDepth button"); if (dp) { UND.depth = dp.dataset.v; return renderListen(), labTick(); }
  if (t.closest("#lsRetry")) return listenLoad();
  if (t.closest("#lsGo")) return labRun("listen", { song: m.id, depth: UND.depth }, "Listening · " + m.title);
  if (t.closest("#lsAgain")) return labRun("listen", { song: m.id, depth: "full" }, "Listening · " + m.title);
  const ch = t.closest("#askChips .chip"); if (ch) { $("#askQ").value = ch.textContent; return $("#askQ").focus(); }
  if (t.closest("#askGo")) return listenAsk();
  // genre match
  const tg = t.closest("[data-target]"); if (tg) { UND.target = tg.dataset.target; return genreMatchRun(); }
  const at = t.closest("[data-atlas]"); if (at) return atlasOpen(at.dataset.atlas);
  if (t.closest("#gmRetry")) return genreMatchLoad();
  if (t.closest("#gmAnalyze")) return emoAnalyze();
});
$("#emoUnderstand").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.id === "askQ") { e.preventDefault(); const b = $("#askGo"); if (!b.disabled) listenAsk(); } });
$("#emoUnderstand").addEventListener("input", e => { if (e.target.id === "askQ") UND.asking = e.target.value; });
$("#emoUnderstand").addEventListener("change", e => { if (e.target.id === "gmTarget") { UND.target = e.target.value; genreMatchRun(); } });
LAB.done.listen = LAB.done.ask = async (j, r) => {
  const here = S.cur && j.song === S.cur.id;
  if (here) { const cur = S.cur; try { Object.assign(cur, await api("/api/songs/" + j.song)); } catch { } if (UND.id === j.song) await listenLoad(); if (j.kind === "listen") genreMatchLoad(); }
  const open = async () => { atlasClose(); if (!S.cur || S.cur.id !== j.song) await selectSong(j.song); emoSetView("emotion"); emoSetSub("understand"); };
  toast(j.kind === "ask" ? "Answer ready" + (r.answer ? ": " + String(r.answer).slice(0, 90) + (String(r.answer).length > 90 ? "…" : "") : "") : "Listening notes ready", here && EMO.view === "emotion" && EMO.sub === "understand" ? null : "Open", open, { icon: "hearing", ms: 9000 });
};

// ------------------------------------------------------------------ genre match
async function genreLists() {
  if (!UND.genres && (labHas("genre", "get", "genres") || (LAB.mock && LAB.mock["GET genre/genres"]))) try { UND.genres = (await labGet("genre", "genres")).genres || []; } catch { UND.genres = []; }
  if (labHas("genre", "get", "profiles") || (LAB.mock && LAB.mock["GET genre/profiles"])) try { UND.profiles = (await labGet("genre", "profiles")).profiles || []; } catch { UND.profiles = UND.profiles || []; }
}
async function genreMatchLoad() {
  const sid = UND.id, m = S.cur;
  if (labWhy("genre", { get: "classify", model: false }) || !m || !m.has_analysis) return renderGenreMatch();
  UND.cLoading = true; renderGenreMatch();
  await genreLists();
  let c = null, err = null;
  try { c = await labGet("genre", "classify", { song: sid }); } catch (e) { err = e.message; }
  if (UND.id !== sid) return;
  Object.assign(UND, { cls: c && (c.top || []), conf: c && c.confidence, cErr: err, cLoading: false });
  if (!UND.target && UND.cls && UND.cls[0]) UND.target = "genre:" + UND.cls[0].slug;
  if (!UND.target && (UND.genres || [])[0]) UND.target = "genre:" + UND.genres[0].slug;
  renderGenreMatch(); if (UND.target) genreMatchRun();
}
async function genreMatchRun() {
  const sid = UND.id, tg = UND.target; if (!tg) return;
  const [kind, slug] = [tg.slice(0, tg.indexOf(":")), tg.slice(tg.indexOf(":") + 1)];
  UND.mLoading = true; renderGenreMatch();
  let r = null, err = null;
  try { r = await labGet("genre", "match", { song: sid, [kind]: slug }); } catch (e) { err = e.message; }
  if (UND.id !== sid || UND.target !== tg) return;
  Object.assign(UND, { match: r, mErr: err, mLoading: false }); renderGenreMatch();
}
const PART_WORDS = { tempo: "Tempo", swing: "Swing", groove: "Groove pattern", harmony: "Harmony", tone: "Tone balance", balance: "Instrument balance", loudness: "Loudness", emotion: "Emotion", form: "Form" };
function renderGenreMatch() {
  const card = $("#genreCard"), m = S.cur; if (!card || !m) return;
  const off = labWhy("genre", { get: "classify", model: false });
  const intro = "Measures how close this song sits to a genre, or to one of your own DNA profiles, part by part: tempo, swing, groove, harmony, tone, balance, loudness, emotion and form.";
  if (off) { card.innerHTML = labEmpty("category", "Genre match", intro, labOff(off)); return; }
  if (!m.has_analysis) {
    const job = emoJobFor(m.id);
    card.innerHTML = labEmpty("category", "Genre match needs the emotion map", intro + " It reads the same analysis as the emotion map.", `<button class="btn filled" id="gmAnalyze" ${job ? "disabled" : ""}><span class="ms">auto_awesome</span>${job ? "Analyzing…" : "Analyze this song"}</button>`) + labStrip("analyze", m.id);
    return;
  }
  if (UND.cLoading && !UND.cls) { card.innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Comparing with the genre atlas…</div>`; return; }
  const fromL = x => x.source === "listen" || x.from_listening, top = (UND.cls || []).filter(x => !fromL(x)).slice(0, 5).concat((UND.cls || []).filter(fromL)), tg = UND.target;
  const maxS = Math.max(1, ...top.map(x => to100(x.score) || 0));
  const clsHTML = UND.cErr ? labErr("Could not classify: " + UND.cErr) + `<div class="lab-go"><button class="btn tonal small" id="gmRetry"><span class="ms">refresh</span>Try again</button></div>`
    : top.length ? `<ol class="gtop">${top.map((x, i) => `<li class="${tg === "genre:" + x.slug ? "on" : ""}"><div class="gt-h"><span class="rank mono">${i + 1}</span><b>${esc(x.name || x.slug)}</b>${x.source === "listen" || x.from_listening ? `<span class="tagx">from the listening notes</span>` : ""}<span class="grow"></span><span class="mono">${fmtVal(to100(x.score))}</span></div>
        ${bar((to100(x.score) || 0) / maxS * 100)}<div class="gt-why">${esc(asText(x.why))}</div>
        <div class="gt-acts">${x.slug ? `<button class="text-btn" data-target="genre:${esc(x.slug)}" aria-pressed="${tg === "genre:" + x.slug}"><span class="ms">compare</span>Compare in detail</button><button class="text-btn" data-atlas="${esc(x.slug)}"><span class="ms">travel_explore</span>Open in the atlas</button>` : ""}</div></li>`).join("")}</ol>`
      : `<div class="muted">No close genre found.</div>`;
  const gs = UND.genres || [], ps = UND.profiles || [];
  const opt = (v, l) => `<option value="${esc(v)}" ${v === tg ? "selected" : ""}>${esc(l)}</option>`;
  let mh = "";
  if (UND.mLoading) mh = `<div class="lab-loading"><span class="ms">progress_activity</span>Measuring…</div>`;
  else if (UND.mErr) mh = labErr("Could not compare: " + UND.mErr);
  else if (UND.match) {
    const mt = UND.match, parts = isObj(mt.parts) ? Object.entries(mt.parts).map(([k, v]) => [k, to100(isObj(v) ? (v.score ?? v.value) : v), isObj(v) ? v.note || v.detail || "" : ""]).filter(p => p[1] != null) : [];
    const sc = to100(mt.score), adv = (mt.advice || []).map(a => (isObj(a) ? a : { part: "", text: String(a) }));
    mh = `<div class="match-top"><div class="qc-score ${sc >= 75 ? "ok" : sc >= 50 ? "warn" : "bad"}">${sc == null ? "—" : Math.round(sc)}</div><div><b>${sc == null ? "" : sc >= 75 ? "Close match" : sc >= 50 ? "Partly matches" : "Far from it"}</b><small class="muted">out of 100 · higher means closer</small></div></div>
      <div class="parts" role="list">${parts.map(([k, v, note]) => `<div class="part" role="listitem" title="${esc(note)}"><span class="pl">${esc(PART_WORDS[k] || words(k))}</span>${bar(v, v >= 75 ? "ok" : v >= 50 ? "warn" : "bad")}<b class="mono">${Math.round(v)}</b></div>`).join("")}</div>
      ${adv.length ? `<h4><span class="ms">lightbulb</span>To move closer</h4><ul class="advice">${adv.map(a => `<li>${a.part ? `<span class="tagx">${esc(PART_WORDS[a.part] || words(a.part))}</span>` : ""}${esc(a.text || "")}</li>`).join("")}</ul>` : `<div class="muted small">No advice: the song already sits inside this style.</div>`}`;
  }
  card.innerHTML = `<div class="lab-h"><b>Genre match</b><span class="muted">closest styles in the atlas, measured from the audio</span>${UND.conf && !UND.cErr ? `<span class="grow"></span><span class="tagx" title="How clearly one genre wins">${esc({ high: "clear winner", medium: "fairly clear", low: "no clear winner" }[UND.conf] || UND.conf)}</span>` : ""}</div>${clsHTML}
    <div class="match"><label class="stack">Compare this song with<select id="gmTarget">${!tg ? `<option value="">Pick a genre or profile…</option>` : ""}${ps.length ? `<optgroup label="Your DNA profiles">${ps.map(p => opt("profile:" + p.slug, p.name || p.slug)).join("")}</optgroup>` : ""}<optgroup label="Genres">${gs.map(g => opt("genre:" + g.slug, g.name || g.slug)).join("")}</optgroup></select></label>${mh}</div>`;
}

// ------------------------------------------------------------------ Arc page: target against actual, fit, shape
const ARCV = { id: null, presets: null, target: "", fit: null, err: null, loading: false, strength: 60, master: true };
async function arcPresets(force) {
  if (ARCV.presets && !force) return ARCV.presets;
  if (!labHas("arc", "get", "presets") && !(LAB.mock && LAB.mock["GET arc/presets"])) return (ARCV.presets = []);
  try { ARCV.presets = (await labGet("arc", "presets")).presets || []; } catch { ARCV.presets = []; }
  return ARCV.presets;
}
// the target as the module wants it: a preset name, or the points planned in Create (JSON in a query string)
const arcTargetValue = (tg, forGet) => { if (tg !== "planned") return tg; const a = (store.arcLast || {}).arc; return typeof a === "string" || !forGet ? a : JSON.stringify(a); };
const arcPresetName = p => (String(p.slug).startsWith("like:") ? "Like “" + (p.name || "").replace(/^like:?\s*/i, "") + "”" : p.name || words(p.slug));
async function arcViewShow(force) {
  const box = $("#emoArc"), m = S.cur; if (!m) return;
  const off = labWhy("arc", { get: "fit", model: false });
  const intro = "Choose how the song should feel over time, see how the recording actually moves against that target, and reshape it: section by section, the drums, bass, voice and brightness are nudged toward the arc.";
  if (off) { box._built = false; box.innerHTML = labEmpty("show_chart", "Emotion arc", intro, labOff(off)) + labAbout("arc"); return; }
  if (!m.has_audio || !m.has_analysis) {
    box._built = false; const job = m.has_audio && emoJobFor(m.id);
    box.innerHTML = labEmpty("show_chart", m.has_audio ? "The arc needs the emotion map" : "No audio yet", m.has_audio ? intro + " The actual curve comes from the emotion map." : "Render this score first.",
      m.has_audio ? `<button class="btn filled" id="arcAnalyze" ${job ? "disabled" : ""}><span class="ms">auto_awesome</span>${job ? "Analyzing…" : "Analyze this song"}</button>` : "") + (m.has_audio ? labStrip("analyze", m.id) : "");
    return;
  }
  if (!box._built) { box._built = true; box.innerHTML = `<div class="arc-grid"><section class="lab-card" id="arcFitCard"></section><section class="lab-card" id="arcSideCard"></section></div>${labAbout("arc")}`; }
  await arcPresets();
  if (!S.cur || S.cur.id !== m.id) return;
  if (ARCV.id !== m.id || force) { ARCV.id = m.id; ARCV.fit = null; ARCV.err = null; ARCV.target = m.arc ? "" : store.arcLast ? "planned" : ((ARCV.presets[0] || {}).slug || ""); }
  renderArcSide(); arcFitLoad();
}
async function arcFitLoad() {
  const sid = ARCV.id, tg = ARCV.target, m = S.cur;
  if (!tg && !(m && m.arc)) { ARCV.fit = null; ARCV.err = "Pick a target arc to compare with."; return renderArcFit(); }
  ARCV.loading = true; renderArcFit();
  let f = null, err = null;
  try { f = await labGet("arc", "fit", tg ? { song: sid, arc: arcTargetValue(tg, true) } : { song: sid }); } catch (e) { err = e.message; }
  if (ARCV.id !== sid || ARCV.target !== tg) return;
  Object.assign(ARCV, { fit: f, err, loading: false }); renderArcFit(); renderArcSide(); labTick();
}
const AF = { l: 34, r: 8, t: 20, b: 20, h: 230 };
function renderArcFit() {
  const card = $("#arcFitCard"); if (!card) return;
  const f = ARCV.fit, s = f && f.series;
  const legend = `<span class="arc-legend"><span><i class="sw" style="background:${A_COL}"></i>arousal (energy)</span><span><i class="sw" style="background:${V_COL}"></i>valence (mood)</span><span><i class="sw solid"></i>actual</span><span><i class="sw dash"></i>target</span></span>`;
  if (ARCV.loading && !f) { card.innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Measuring the fit…</div>`; return; }
  if (!f || !s || !Array.isArray(s.t) || s.t.length < 2) { card.innerHTML = `<div class="lab-h"><b>Target against actual</b></div>${ARCV.err ? labErr(ARCV.err) : `<div class="muted">No comparison yet.</div>`}`; return; }
  card.innerHTML = `<div class="lab-h"><b>Target against actual</b>${legend}</div><svg id="arcFitSvg" role="img" aria-label="Target and measured emotion over time; click to jump"></svg>
    <div class="arc-secs" id="arcSecs"></div>`;
  const dur = f.duration || s.t[s.t.length - 1] || 1, cl = v => Math.max(-1, Math.min(1, v));
  const pts = k => (s[k] || []).map((v, i) => [s.t[i], isNum(v) ? cl(v) : NaN]);
  ARCV.dur = dur; ARCV.chart = null;
  const draw = () => {
    if (!$("#arcFitSvg")) return;
    ARCV.chart = timeChart($("#arcFitSvg"), {
      dur, h: AF.h, sections: (f.sections || []).filter(sec => isNum(sec.t0) && isNum(sec.t1)).map(sec => ({ t0: sec.t0, t1: sec.t1, name: sec.name || "" })),
      // the gap between target and actual energy is shaded, so the misfit shows without reading colours
      band: s.target_a && s.got_a ? { lo: pts("got_a"), hi: pts("target_a"), color: A_COL } : null,
      lines: [{ pts: pts("target_v"), color: V_COL, width: 1.6, dash: "5 4" }, { pts: pts("target_a"), color: A_COL, width: 1.6, dash: "5 4" },
        { pts: pts("got_v"), color: V_COL }, { pts: pts("got_a"), color: A_COL }],
      onClick: t => seek(t),
    });
    ARCV.W = ARCV.chart.W; arcViewTick();
  };
  needD3().then(draw).catch(e => { card.insertAdjacentHTML("beforeend", labErr("The chart could not be drawn: " + e.message)); });
  const secs = (f.sections || []).filter(isObj);
  $("#arcSecs").innerHTML = secs.length ? `<div class="as-h"><span>Section</span><span>Energy: target (outline) and actual (filled)</span><span>Off by</span></div>` + secs.map(sec => {
    const p = v => ((Math.max(-1, Math.min(1, v || 0)) + 1) / 2 * 100).toFixed(1), d = isNum(sec.delta) ? sec.delta : (sec.got_a || 0) - (sec.target_a || 0);
    return `<div class="as-row"><span class="as-n">${esc(sec.name || "")}</span><span class="as-bar" title="target ${num(sec.target_a, 2)} · actual ${num(sec.got_a, 2)}"><i class="got" style="width:${p(sec.got_a)}%"></i><i class="tgt" style="left:${p(sec.target_a)}%"></i></span>
      <span class="as-d mono ${Math.abs(d) > 0.2 ? "far" : ""}">${Math.abs(d) < 0.05 ? "on target" : (d > 0 ? "+" : "−") + Math.abs(d).toFixed(2) + (d > 0 ? " too intense" : " too calm")}</span></div>`; }).join("") : "";
  arcViewTick();
}
function renderArcSide() {
  const card = $("#arcSideCard"), m = S.cur; if (!card || !m) return;
  const f = ARCV.fit || {}, sc = to100(f.score), ps = ARCV.presets || [];
  const lr = labResult(m), last = lr && lr.kind === "arc-shape" ? resultPairs(lr.result)[0] : null;
  const whyShape = labWhy("arc", { job: "arc-shape", model: false }) || (!ARCV.target && !m.arc ? "Pick a target arc first." : null);
  const stems = !!m.has_stems;
  const row = (l, v, tip) => `<div title="${tip}"><span>${l}</span><b class="mono">${v}</b></div>`;
  card.innerHTML = `<div class="match-top"><div class="qc-score ${sc == null ? "" : sc >= 75 ? "ok" : sc >= 50 ? "warn" : "bad"}">${sc == null ? "—" : Math.round(sc)}</div><div><b>${sc == null ? "Arc fit" : sc >= 75 ? "Follows the arc" : sc >= 50 ? "Partly follows it" : "Moves differently"}</b><small class="muted">fit out of 100</small></div></div>
    ${last ? `<div class="muted small">Shaping moved this version's fit from <b>${fmtVal(to100(last[1]))}</b> to <b>${fmtVal(to100(last[2]))}</b>.</div>` : ""}
    <div class="emo-stats">${isNum(f.corr_a) ? row("Energy shape match", num(f.corr_a, 2), "How alike the rise and fall of the energy is: 1 is identical, 0 unrelated") : ""}${isNum(f.rmse_a) ? row("Energy off by", num(f.rmse_a, 2), "Average distance between target and actual arousal (scale −1 to +1)") : ""}${isNum(f.rmse_v) ? row("Mood off by", num(f.rmse_v, 2), "Average distance between target and actual valence") : ""}</div>
    <label class="stack">Target arc<select id="afTarget">${m.arc ? `<option value="" ${ARCV.target === "" ? "selected" : ""}>This song's saved target</option>` : ""}${store.arcLast ? `<option value="planned" ${ARCV.target === "planned" ? "selected" : ""}>The arc you planned in Create · ${esc(store.arcLast.name || "")}</option>` : ""}${ps.map(p => `<option value="${esc(p.slug)}" ${p.slug === ARCV.target ? "selected" : ""}>${esc(arcPresetName(p))}</option>`).join("")}</select></label>
    <div class="muted small">${esc(((ps.find(p => p.slug === ARCV.target) || {}).desc) || (ARCV.target === "" && m.arc ? "The arc you saved for this song." : ARCV.target === "planned" ? "The shape you last applied in Create → Emotion arc." : ""))}</div>
    <div class="tool-row"><button class="text-btn" id="afSave" ${ARCV.target && labHas("arc", "post", "set") ? "" : "disabled"} title="Remember this target for the song"><span class="ms">bookmark</span>Save as this song's target</button></div>
    <hr>
    <label class="stack">Shaping strength <span class="mono" id="afStrengthVal">${ARCV.strength}%</span><input type="range" id="afStrength" min="10" max="100" step="5" value="${ARCV.strength}"></label>
    <label class="check"><input type="checkbox" id="afMaster" ${ARCV.master ? "checked" : ""}> Master the result</label>
    <div class="muted small">Gentle moves only: no more than 6 dB anywhere, eased across section changes. ${stems ? "" : "The song's stems are needed for this."}</div>
    <div class="lab-go"><button class="btn filled" id="afGo" ${labAct(whyShape, "arc-shape")}><span class="ms">auto_graph</span>Shape to this arc</button><span class="muted">New version.</span></div>${labOff(whyShape)}
    ${stems ? "" : `<div class="tool-row"><button class="btn tonal small" id="afStems" data-lock="stems"><span class="ms">call_split</span>Split stems first</button></div>`}${labStrip("arc-shape,stems", m.id)}`;
}
function arcViewTick() { if (ARCV.chart && $("#arcFitSvg")) ARCV.chart.head(audio.currentTime || 0); }
$("#emoArc").addEventListener("click", async e => {
  const t = e.target, m = S.cur; if (!m) return;
  if (t.closest("#arcAnalyze")) return emoAnalyze();
  if (t.closest("#afStems")) return splitStems();
  if (t.closest("#afSave")) {
    const arc = arcTargetValue(ARCV.target);
    try { await labPost("arc", "set", { song: m.id, arc }); if (S.cur && S.cur.id === m.id) { S.cur.arc = arc; ARCV.target = ""; renderArcSide(); arcFitLoad(); } toast("Saved as this song's target arc", null, null, { icon: "bookmark" }); }
    catch (err) { toast("Could not save the target: " + err.message, null, null, { icon: "error" }); }
    return;
  }
  if (t.closest("#afGo")) { const p = { song: m.id, strength: ARCV.strength / 100, master: ARCV.master }; if (ARCV.target) p.arc = arcTargetValue(ARCV.target); return labRun("arc-shape", p, "Shape to arc · " + m.title); }
});
$("#emoArc").addEventListener("change", e => { if (e.target.id === "afTarget") { ARCV.target = e.target.value; arcFitLoad(); } if (e.target.id === "afMaster") ARCV.master = e.target.checked; });
$("#emoArc").addEventListener("input", e => { if (e.target.id === "afStrength") { ARCV.strength = Number(e.target.value); $("#afStrengthVal").textContent = ARCV.strength + "%"; } });
new ResizeObserver(() => { if (EMO.view === "emotion" && EMO.sub === "arc" && ARCV.fit && Math.abs(($("#arcFitSvg") || {}).clientWidth - ARCV.W) > 6) renderArcFit(); }).observe($("#emoArc"));
LAB.done["arc-shape"] = async () => { if (EMO.view === "emotion" && EMO.sub === "arc") arcViewShow(true); };
LAB.done.stems = null;
