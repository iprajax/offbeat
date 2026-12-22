/* OffBeat — Lab panels that live in the inspector:
   Create  → Emotion arc planner (arc module: presets, a draggable valence/arousal editor, section plan, Apply to form)
   Mix     → Add air and Pull out a sound (finish module)
   Release → Release pack (release module: readiness, details, cover art, synced lyrics, build)
   Cover   → second cover engine switch (cover2 module, non-commercial) */
"use strict";

// ================================================================== CREATE · emotion arc planner
const ARCP = Object.assign({ preset: "", points: null, dur: 150, plan: null, err: null, busy: false, focus: null }, store.arcPlan || {});
const AE = { W: 320, H: 176, l: 30, r: 10, t: 12, b: 22 };
const arcpSave = () => { store.arcPlan = { preset: ARCP.preset, points: ARCP.points, dur: ARCP.dur }; save(); };
const clamp1 = v => Math.max(-1, Math.min(1, v));
const arcOff = () => labWhy("arc", { post: "plan", model: false });
async function arcPlanInit() {
  const body = $("#arcBody"); if (!body) return;
  const off = arcOff();
  if (off) { body.innerHTML = `<p class="muted">Plan how the song should feel from start to finish, then turn that into sections with an energy level each.</p>${labOff(off)}`; $("#arcSummary").textContent = "not available"; return; }
  if (body._built && !body.querySelector(".why")) return arcEditorDraw();
  body._built = true;
  const ps = await arcPresets();
  if (!ARCP.points) { const p = ps.find(x => x.slug === ARCP.preset) || ps[0]; if (p) { ARCP.preset = p.slug; ARCP.points = p.points.map(q => q.slice(0, 3)); } else ARCP.points = [[0, 0, -0.4], [0.5, 0.2, 0.5], [1, 0.1, 0]]; }
  const shapes = ps.filter(p => !String(p.slug).startsWith("like:")), likes = ps.filter(p => String(p.slug).startsWith("like:"));
  const o = p => `<option value="${esc(p.slug)}">${esc(arcPresetName(p))}</option>`;
  body.innerHTML = `<p class="muted">Choose a shape or drag the points: <b><span style="color:${A_COL}">●</span>&nbsp;energy</b> (calm to intense) and <b><span style="color:${V_COL}">◆</span>&nbsp;mood</b> (dark to bright) across the song.</p>
    <div class="row2"><label class="stack">Shape<select id="apPreset"><option value="custom">Your own shape</option>${shapes.length ? `<optgroup label="Shapes">${shapes.map(o).join("")}</optgroup>` : ""}${likes.length ? `<optgroup label="Like one of your songs">${likes.map(o).join("")}</optgroup>` : ""}</select></label>
      <label class="stack">Length <span class="mono" id="apDurVal"></span><input type="range" id="apDur" min="30" max="360" step="5" value="${ARCP.dur}"></label></div>
    <div class="muted small" id="apDesc"></div>
    <div class="arc-ed"><svg id="apSvg" viewBox="0 0 ${AE.W} ${AE.H}" role="group" aria-label="Emotion arc editor. Tab to a point, then use the arrow keys; Delete removes it."></svg></div>
    <div class="tool-row"><button class="text-btn" id="apAdd" title="Add a point in the widest gap (or double-click the chart)"><span class="ms">add</span>Add point</button><button class="text-btn" id="apReset" title="Back to the chosen shape"><span class="ms">restart_alt</span>Reset</button><span class="grow"></span>
      <button class="btn tonal small" id="apPlan"><span class="ms">view_timeline</span>Plan sections</button></div>
    <div id="apOut"></div>`;
  $("#apPreset").value = ps.some(p => p.slug === ARCP.preset) ? ARCP.preset : "custom";
  arcEditorDraw(); arcPlanOut();
}
function arcEditorDraw() {
  const svg = $("#apSvg"); if (!svg || !ARCP.points) return;
  const { W, H, l, r, t, b } = AE, x = v => l + v * (W - l - r), y = v => t + (1 - v) / 2 * (H - t - b), pts = ARCP.points;
  let h = `<rect x="${l}" y="${t}" width="${W - l - r}" height="${H - t - b}" rx="6" fill="var(--s1)" stroke="var(--line)"/>`;
  [[1, "high"], [0, "mid"], [-1, "low"]].forEach(([v, w]) => (h += `<line x1="${l}" x2="${W - r}" y1="${y(v)}" y2="${y(v)}" stroke="${v === 0 ? "var(--line-strong)" : "var(--line)"}" stroke-dasharray="${v === 0 ? "" : "2 4"}"/><text x="${l - 5}" y="${y(v) + 3}" text-anchor="end">${w}</text>`));
  [0, 0.25, 0.5, 0.75, 1].forEach(q => (h += `<text x="${x(q)}" y="${H - 6}" text-anchor="${q === 0 ? "start" : q === 1 ? "end" : "middle"}">${fmt(q * ARCP.dur)}</text>`));
  ((ARCP.plan && ARCP.plan.sections) || []).forEach((s, i) => { const D = ARCP.plan.duration || ARCP.dur; if (i) h += `<line x1="${x(s.t0 / D).toFixed(1)}" x2="${x(s.t0 / D).toFixed(1)}" y1="${t}" y2="${H - b}" stroke="var(--line-strong)" stroke-dasharray="1 3"/>`; });
  const line = k => pts.map(p => `${x(p[0]).toFixed(1)},${y(p[k]).toFixed(1)}`).join(" ");
  h += `<polyline points="${line(1)}" fill="none" stroke="${V_COL}" stroke-width="2" stroke-linejoin="round"/><polyline points="${line(2)}" fill="none" stroke="${A_COL}" stroke-width="2.4" stroke-linejoin="round"/>`;
  pts.forEach((p, i) => [[1, "v", "Mood", V_COL], [2, "a", "Energy", A_COL]].forEach(([k, s, wd, col]) => {
    const cx = x(p[0]).toFixed(1), cy = y(p[k]).toFixed(1);
    h += `<g class="ah" data-i="${i}" data-s="${s}" tabindex="0" role="slider" aria-label="${wd} at ${fmt(p[0] * ARCP.dur)}" aria-valuemin="-1" aria-valuemax="1" aria-valuenow="${p[k].toFixed(2)}" aria-valuetext="${p[k] > 0.33 ? "high" : p[k] < -0.33 ? "low" : "middle"} (${sgn(p[k])})">
      <circle class="hitbox" cx="${cx}" cy="${cy}" r="11" fill="transparent"/>${s === "a" ? `<circle cx="${cx}" cy="${cy}" r="5.5" fill="${col}" stroke="var(--s2)" stroke-width="1.5"/>` : `<rect x="${cx - 4.5}" y="${cy - 4.5}" width="9" height="9" transform="rotate(45 ${cx} ${cy})" fill="${col}" stroke="var(--s2)" stroke-width="1.5"/>`}</g>`;
  }));
  svg.innerHTML = h;
  if (ARCP.focus) { const el = svg.querySelector(`.ah[data-i="${ARCP.focus[0]}"][data-s="${ARCP.focus[1]}"]`); if (el) el.focus({ preventScroll: true }); }
  $("#apDurVal").textContent = fmt(ARCP.dur);
  const p = (ARCV.presets || []).find(q => q.slug === ARCP.preset);
  $("#apDesc").textContent = p ? p.desc || "" : "Your own shape.";
  $("#arcSummary").textContent = `${p ? arcPresetName(p) : "your own shape"} · ${fmt(ARCP.dur)}`;
}
function arcEdited(i, s) { ARCP.preset = "custom"; $("#apPreset").value = "custom"; ARCP.focus = i == null ? null : [i, s]; arcpSave(); arcEditorDraw(); }
function arcMove(i, s, t, v) {
  const pts = ARCP.points, p = pts[i];
  if (v != null) p[s === "a" ? 2 : 1] = +clamp1(v).toFixed(3);
  if (t != null && i > 0 && i < pts.length - 1) p[0] = +Math.max(pts[i - 1][0] + 0.02, Math.min(pts[i + 1][0] - 0.02, t)).toFixed(4);
}
function arcAddPoint(t) {
  const pts = ARCP.points;
  if (pts.length >= 16) return toast("Sixteen points is the most an arc can have");
  if (t == null) { let g = 0, at = 0; for (let i = 0; i < pts.length - 1; i++) if (pts[i + 1][0] - pts[i][0] > g) { g = pts[i + 1][0] - pts[i][0]; at = i; } t = (pts[at][0] + pts[at + 1][0]) / 2; }
  const i = pts.findIndex(p => p[0] > t); if (i <= 0) return;
  const a = pts[i - 1], b = pts[i], f = (t - a[0]) / (b[0] - a[0]);
  if (t - a[0] < 0.02 || b[0] - t < 0.02) return;
  pts.splice(i, 0, [+t.toFixed(4), +(a[1] + (b[1] - a[1]) * f).toFixed(3), +(a[2] + (b[2] - a[2]) * f).toFixed(3)]);
  arcEdited(i, "a");
}
(() => {
  const body = $("#arcBody"); if (!body) return;
  let drag = null;
  const at = e => { const q = svgPt($("#apSvg"), e); return [(q.x - AE.l) / (AE.W - AE.l - AE.r), 1 - (q.y - AE.t) / (AE.H - AE.t - AE.b) * 2]; };
  body.addEventListener("pointerdown", e => {
    const h = e.target.closest(".ah"); if (!h) return;
    drag = { i: Number(h.dataset.i), s: h.dataset.s }; $("#apSvg").setPointerCapture(e.pointerId); e.preventDefault();
    ARCP.focus = [drag.i, drag.s];
  });
  body.addEventListener("pointermove", e => { if (!drag) return; const [t, v] = at(e); arcMove(drag.i, drag.s, t, v); arcEdited(drag.i, drag.s); });
  const end = () => { if (drag) { drag = null; ARCP.plan = null; arcPlanOut(); } };
  body.addEventListener("pointerup", end); body.addEventListener("pointercancel", end);
  body.addEventListener("dblclick", e => { if (e.target.closest("#apSvg") && !e.target.closest(".ah")) { const [t] = at(e); arcAddPoint(t); } });
  body.addEventListener("keydown", e => {
    const h = e.target.closest(".ah"); if (!h) return;
    const i = Number(h.dataset.i), s = h.dataset.s, p = ARCP.points[i], k = s === "a" ? 2 : 1, big = e.shiftKey ? 0.2 : 0.05;
    if (e.key === "ArrowUp") arcMove(i, s, null, p[k] + big);
    else if (e.key === "ArrowDown") arcMove(i, s, null, p[k] - big);
    else if (e.key === "ArrowLeft") arcMove(i, s, p[0] - 0.02, null);
    else if (e.key === "ArrowRight") arcMove(i, s, p[0] + 0.02, null);
    else if ((e.key === "Delete" || e.key === "Backspace") && i > 0 && i < ARCP.points.length - 1 && ARCP.points.length > 2) { ARCP.points.splice(i, 1); e.preventDefault(); e.stopPropagation(); ARCP.plan = null; arcPlanOut(); return arcEdited(Math.max(0, i - 1), s); }
    else return;
    e.preventDefault(); e.stopPropagation(); ARCP.plan = null; arcPlanOut(); arcEdited(i, s);
  });
  body.addEventListener("focusin", e => { const h = e.target.closest(".ah"); if (h) ARCP.focus = [Number(h.dataset.i), h.dataset.s]; });
  body.addEventListener("focusout", e => { if (e.target.closest(".ah") && !(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest(".ah"))) ARCP.focus = null; });
  body.addEventListener("change", e => {
    if (e.target.id !== "apPreset") return;
    const p = (ARCV.presets || []).find(q => q.slug === e.target.value);
    ARCP.preset = e.target.value; if (p) ARCP.points = p.points.map(q => q.slice(0, 3));
    ARCP.plan = null; ARCP.focus = null; arcpSave(); arcEditorDraw(); arcPlanOut();
  });
  body.addEventListener("input", e => { if (e.target.id === "apDur") { ARCP.dur = Number(e.target.value); ARCP.plan = null; arcpSave(); arcEditorDraw(); arcPlanOut(); } });
  body.addEventListener("click", e => {
    if (e.target.closest("#apAdd")) return arcAddPoint();
    if (e.target.closest("#apReset")) { const p = (ARCV.presets || []).find(q => q.slug === $("#apPreset").value) || (ARCV.presets || [])[0]; if (p) { ARCP.preset = p.slug; $("#apPreset").value = p.slug; ARCP.points = p.points.map(q => q.slice(0, 3)); } ARCP.plan = null; ARCP.focus = null; arcpSave(); arcEditorDraw(); return arcPlanOut(); }
    if (e.target.closest("#apPlan")) return arcPlanRun();
    if (e.target.closest("#apApply")) return arcApply();
  });
})();
// the arc as the module wants it: a preset name, or the edited points
const arcValue = () => (ARCP.preset && ARCP.preset !== "custom" ? ARCP.preset : { name: "Custom arc", points: ARCP.points });
async function arcPlanRun() {
  const btn = $("#apPlan"), body = { arc: arcValue(), duration: ARCP.dur };
  if (Number(B.bpm) > 0) body.bpm = Number(B.bpm);
  if (B.key) body.key = B.key + (B.mode === "minor" ? " minor" : B.mode === "major" ? " major" : " " + B.mode);
  if (B.genre) body.genre = B.genre; if (B.lang) body.language = B.lang;
  ARCP.busy = true; btn.disabled = true;
  try { ARCP.plan = await labPost("arc", "plan", body); ARCP.err = null; } catch (e) { ARCP.plan = null; ARCP.err = e.message; }
  ARCP.busy = false; btn.disabled = false;
  arcEditorDraw(); arcPlanOut();
}
function arcPlanOut() {
  const out = $("#apOut"); if (!out) return;
  if (ARCP.err && !ARCP.plan) { out.innerHTML = labErr("Could not plan the sections: " + ARCP.err); return; }
  const p = ARCP.plan;
  if (!p) { out.innerHTML = `<div class="muted small">Press <b>Plan sections</b> to turn this shape into verses and choruses${Number(B.bpm) > 0 ? ` at ${B.bpm} BPM` : ""}.</div>`; return; }
  const secs = (p.sections || []).filter(isObj), D = p.duration || (secs.length ? secs[secs.length - 1].t1 : ARCP.dur);
  const pips = n => `<span class="pips" aria-hidden="true">${[5, 4, 3, 2, 1].map(i => `<i class="${i <= n ? "on" : ""}"></i>`).join("")}</span>`;
  out.innerHTML = `<div class="plan-h"><b>${secs.length} sections</b><span class="muted mono">${p.bars ? p.bars + " bars · " : ""}${fmt(D)}${p.bpm ? " · " + Math.round(p.bpm) + " BPM" : ""}</span></div>
    <div class="plan-tl" role="list" aria-label="Section plan">${secs.map(s => `<div class="ps${s.sung === false ? " inst" : ""}" role="listitem" style="flex:${Math.max(1, s.t1 - s.t0).toFixed(1)}" title="${esc(s.name)} · ${fmt(s.t0)}–${fmt(s.t1)} · energy ${s.energy} of 5 · ${esc(s.word || "")}${s.hint ? "\n" + esc(s.hint) : ""}">${pips(s.energy)}<b>${esc(String(s.name).replace("Pre-Chorus", "Pre"))}</b></div>`).join("")}</div>
    <details class="plan-list"><summary>Section by section</summary><ol>${secs.map(s => `<li><div><b>${esc(s.name)}</b><span class="mono">${fmt(s.t0)}–${fmt(s.t1)}${s.bars ? " · " + s.bars + " bars" : ""}</span><span class="tagx">energy ${s.energy}/5</span>${s.density ? `<span class="tagx">${esc(s.density)}</span>` : ""}${s.word ? `<span class="tagx">${esc(s.word)}</span>` : ""}</div>${s.hint ? `<small>${esc(s.hint)}</small>` : ""}</li>`).join("")}</ol></details>
    ${p.style_additions ? `<div class="stack">Added to the style<div class="style-out">${esc(asText(p.style_additions))}</div></div>` : ""}
    ${asList(p.notes).length ? `<ul class="plan-notes">${asList(p.notes).map(n => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
    <div class="lab-go"><button class="btn filled small" id="apApply"><span class="ms">input</span>Apply to form</button><span class="muted">Fills the lyrics with this section plan and adds the style words.</span></div>`;
}
function arcApply() {
  const p = ARCP.plan; if (!p) return;
  const ta = $("#lyrics"), sk = p.lyrics_skeleton || (p.sections || []).map(s => `[${s.name}]\n`).join("\n");
  let didLyrics = false;
  if (!ta.value.trim() || confirm("Replace the lyrics in Create with this section plan?\n\nCancel keeps your lyrics and only adds the style words.")) { ta.value = sk; store.lyrics = sk; ta.dispatchEvent(new Event("input")); didLyrics = true; }
  const add = asText(p.style_additions).split(",").map(s => s.trim()).filter(Boolean), st = $("#style"), have = st.value.toLowerCase();
  const fresh = add.filter(a => !have.includes(a.toLowerCase()));
  if (fresh.length) { store.bLink = false; syncBuilderUI(); st.value = [st.value.trim().replace(/,\s*$/, ""), ...fresh].filter(Boolean).join(", "); store.style = st.value; }
  store.arcLast = { arc: arcValue(), name: ((ARCV.presets || []).find(q => q.slug === ARCP.preset) || {}).name || "Your own shape", t: Date.now() };
  save(); updateEstimate();
  toast(`${didLyrics ? "Section plan is in the lyrics box" : "Lyrics kept"}${fresh.length ? " · style words added" : ""}. Replace every line in brackets with your own words — anything left there is sung.`, null, null, { icon: "show_chart", ms: 10000 });
  if (didLyrics) ta.focus();
}

// ================================================================== MIX · Add air, Pull out a sound
const FIN = { amount: 50, id: null, extracts: null, eErr: null, prompt: "" };
const airWords = v => `${v}% · ${v <= 30 ? "a touch" : v <= 60 ? "natural" : v <= 85 ? "bright" : "very bright"}`;
const BAND_NAMES = ["Sub", "Bass", "Low mid", "Mid", "High mid", "Brilliance", "Air"];
function bandList(v, names) {
  if (Array.isArray(v)) return v.map((x, i) => [isObj(x) ? x.name || names[i] || "" : names[i] || BAND_NAMES[i] || "", isObj(x) ? x.db ?? x.value : x]);
  if (isObj(v)) return Object.entries(v).filter(([, x]) => isNum(x)).map(([k, x]) => [words(k), x]);
  return [];
}
function bandsHTML(before, after, labels) {
  if (!before.length && !after.length) return "";
  const all = before.concat(after).map(b => b[1]).filter(isNum), lo = Math.min(...all), hi = Math.max(...all), ht = v => (isNum(v) ? Math.max(4, (v - lo) / Math.max(1, hi - lo) * 78 + 10) : 2);
  const n = Math.max(before.length, after.length);
  return `<div class="bands2" style="grid-template-columns:repeat(${n},1fr)" role="img" aria-label="Band levels ${labels.join(" and ")}">${Array.from({ length: n }, (_, i) => { const b = before[i], a = after[i], nm = (a || b)[0], d = a && b && isNum(a[1]) && isNum(b[1]) ? a[1] - b[1] : null;
    return `<div class="band2${i >= n - 2 ? " top" : ""}" title="${esc(nm)}: ${b ? dB(b[1]) : "—"}${a ? " → " + dB(a[1]) : ""} dB"><span class="v">${d != null && Math.abs(d) >= 0.05 ? dB(d) : ""}</span><div class="bars">${b ? `<i class="b" style="height:${ht(b[1])}%"></i>` : ""}${a ? `<i class="a" style="height:${ht(a[1])}%"></i>` : ""}</div><small>${esc(String(nm).replace("Brilliance", "Brill.").replace("High mid", "Hi mid").replace("Low mid", "Lo mid"))}</small></div>`; }).join("")}</div>
    <div class="bands-legend">${labels.map((l, i) => `<span><i class="${after.length && before.length ? (i ? "a" : "b") : "b"}"></i>${l}</span>`).join("")}</div>`;
}
function finishRender() {
  const air = $("#airCard"), ex = $("#extractCard"), m = S.cur; if (!air) return;
  const offA = labWhy("finish", { job: "air", model: false }), offE = labWhy("finish", { job: "extract", model: false });
  const noSong = !m ? "Select a song first." : !m.has_audio ? "This song has no audio yet." : null;
  const whyA = offA || noSong || labWhy("finish", { job: "air", model: /air|ldsr|super|latent|sr/i, what: "top-end model" });
  const whyE = offE || noSong || labWhy("finish", { job: "extract", model: /sam|extract|sep|pull/i, what: "sound-separation model" });
  const lr = m && labResult(m), res = lr && lr.kind === "air" ? lr.result : null;
  const names = (S.meters && S.meters.band_names) || BAND_NAMES;
  const before = res ? bandList(res.bands_before, names) : [], after = res ? bandList(res.bands_after, names) : [];
  const now = !(res && after.length) && m && S.meters ? bandList(S.meters.bands, names) : [];
  air.innerHTML = `<div class="label-row"><b>Add air</b><span class="hint">give back the top end above 8 kHz</span></div>
    ${offA ? `<p class="muted">Generated songs often have a dull top end. This rebuilds only the highest frequencies and leaves everything below untouched.</p>` : `
    <label class="stack">Amount <span class="mono" id="airVal">${airWords(FIN.amount)}</span><input type="range" id="airAmt" min="10" max="100" step="5" value="${FIN.amount}"></label>
    ${res && isObj(res.lift_db) ? `<div class="muted small">This version already has air added${isNum(res.amount) ? ` (amount ${Math.round(res.amount * 100)}%)` : ""}: ${Object.entries(res.lift_db).filter(([, v]) => isNum(v)).map(([k, v]) => `${esc(k)} ${dB(v)} dB`).join(" · ")}.</div>` : ""}
    ${res && after.length ? bandsHTML(before, after, ["before", "after (this version)"]) : now.length ? bandsHTML(now, [], ["now — the two right-hand bands are what this lifts"]) : `<div class="muted small">Band levels appear here once the song is metered.</div>`}
    <div class="lab-go"><button class="btn tonal small" id="airGo" ${labAct(whyA, "air")}><span class="ms">air</span>Add air</button><span class="muted">New version, so you can A/B it.</span></div>`}
    ${labOff(whyA && whyA !== noSong ? whyA : "")}${m ? labStrip("air", m.id) : ""}`;
  const list = FIN.extracts || [];
  const keep = $("#exPrompt") ? $("#exPrompt").value : FIN.prompt;
  ex.innerHTML = `<div class="label-row"><b>Pull out a sound</b><span class="hint">name it, get it as its own track</span></div>
    ${offE ? `<p class="muted">Type what to pull out — “dhol”, “hand claps”, “female harmony” — and get that sound alone, to sample or rebalance.</p>` : `
    <div class="ask-row"><input type="text" id="exPrompt" maxlength="120" placeholder="e.g. dhol, hand claps, flute" aria-label="Sound to pull out" value="${esc(keep)}"><button class="btn tonal small" id="exGo" ${labAct(whyE, "extract")}><span class="ms">colorize</span>Pull out</button></div>
    <div class="chips" id="exChips">${["lead vocal", "dhol", "bass guitar", "hand claps", "flute", "acoustic guitar"].map(c => `<button class="chip" type="button">${c}</button>`).join("")}</div>`}
    ${labOff(whyE && whyE !== noSong ? whyE : "")}${m ? labStrip("extract", m.id) : ""}
    ${FIN.eErr ? labErr("Could not load the pulled-out sounds: " + FIN.eErr) : ""}
    <div class="file-list" id="exList">${list.map(x => `<div class="frow"><button class="icon-btn small clip-btn" data-url="${esc(x.url)}" aria-label="Play ${esc(x.name || x.prompt)}" aria-pressed="false"><span class="ms">play_arrow</span></button><span class="nm"><b>${esc(x.prompt || x.name)}</b>${x.silent ? ` <span class="tagx">nothing found</span>` : ""}</span><small class="mono">${isNum(x.rms_db) ? dB(x.rms_db) + " dB" : ""}${x.created ? " · " + ago(x.created) : ""}</small>${x.residual_url ? `<button class="icon-btn small clip-btn" data-url="${esc(x.residual_url)}" aria-label="Play the song without ${esc(x.prompt || x.name)}" title="Hear everything else (the song without it)" aria-pressed="false"><span class="ms">play_arrow</span></button>` : ""}<a href="${esc(x.url)}?download=1" download aria-label="Download ${esc(x.name || x.prompt)}" title="Download"><span class="ms">download</span></a></div>`).join("")
      || (offE || !m ? "" : `<div class="muted small">Nothing pulled out of this song yet.</div>`)}</div>
    ${labAbout("finish")}`;
  if (m && !offE && FIN.id !== m.id) extractsLoad();
  labTick();
}
async function extractsLoad() {
  const m = S.cur; if (!m) return; Object.assign(FIN, { id: m.id, extracts: null, eErr: null });
  if (!labHas("finish", "get", "extracts") && !(LAB.mock && LAB.mock["GET finish/extracts"])) return;
  let extracts = [], eErr = null;
  try { extracts = (await labGet("finish", "extracts", { song: m.id })).extracts || []; } catch (e) { eErr = e.message; }
  if (!S.cur || S.cur.id !== m.id) { if (FIN.id === m.id) FIN.id = null; return; }
  Object.assign(FIN, { extracts, eErr });
  if (activeTab() === "mix") finishRender();
}
$("#pane-mix").addEventListener("click", e => {
  const t = e.target, m = S.cur;
  const play = t.closest("#extractCard .clip-btn"); if (play) return audition(play.dataset.url, play);
  if (!m) return;
  if (t.closest("#airGo")) return labRun("air", { song: m.id, amount: FIN.amount / 100 }, "Add air · " + m.title);
  const ch = t.closest("#exChips .chip"); if (ch) { $("#exPrompt").value = ch.textContent; return $("#exPrompt").focus(); }
  if (t.closest("#exGo")) { const p = $("#exPrompt").value.trim(); if (!p) { $("#exPrompt").focus(); return toast("Name the sound to pull out"); } FIN.prompt = ""; $("#exPrompt").value = ""; return labRun("extract", { song: m.id, prompt: p }, `Pull out “${p}” · ${m.title}`); }
});
$("#pane-mix").addEventListener("input", e => { if (e.target.id === "airAmt") { FIN.amount = Number(e.target.value); $("#airVal").textContent = airWords(FIN.amount); } if (e.target.id === "exPrompt") FIN.prompt = e.target.value; });
$("#pane-mix").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.id === "exPrompt") { e.preventDefault(); const b = $("#exGo"); if (!b.disabled) b.click(); } });
LAB.done.extract = async (j, r) => {
  if (S.cur && j.song === S.cur.id) { FIN.id = null; if (activeTab() === "mix") await extractsLoad(); }
  toast(r.silent ? `Nothing that sounds like “${r.prompt || "that"}” was found in this song` : `Pulled out “${r.prompt || "the sound"}”`, r.url && !r.silent ? "Play" : null, () => audition(r.url), { icon: "colorize", ms: 9000 });
};

// ================================================================== RELEASE · release pack
const REL = Object.assign({ id: null, prev: null, err: null, lrc: null, lrcErr: null, cover: null, coverBusy: null, typed: {}, n: 0, style: "", plats: null, stems: false, formats: null, packs: {} }, store.relPack || {});
const relSave = () => { store.relPack = { plats: REL.plats, stems: REL.stems, formats: REL.formats, packs: REL.packs, style: REL.style }; save(); };
const PLATFORMS = [["soundcloud", "SoundCloud"], ["youtube", "YouTube"], ["spotify", "Spotify"], ["apple", "Apple Music"], ["bandcamp", "Bandcamp"], ["distributor", "A distributor"]];
const FORMAT_WORDS = { wav24: "WAV 24-bit", wav16: "WAV 16-bit", flac: "FLAC", mp3: "MP3 320", aac: "AAC" };
const relCaps = () => (labMod("release") || {}).caps || {};
const withQ = (url, q) => url + (String(url).includes("?") ? "&" : "?") + q;
// [key, name, note]
function relPlatforms() {
  const c = relCaps().platforms;
  if (Array.isArray(c) && c.length) return c.map(p => (isObj(p) ? [p.key || p.slug || p.id || p.name, p.name || p.label || words(p.key || p.slug || p.id), p.note || ""] : [String(p), (PLATFORMS.find(x => x[0] === p) || [0, words(p)])[1], ""]));
  if (isObj(c)) return Object.entries(c).map(([k, v]) => [k, isObj(v) ? v.name || v.label || words(k) : typeof v === "string" ? v : words(k), isObj(v) ? v.note || "" : ""]);
  return PLATFORMS.map(p => p.concat(""));
}
async function relPackLoad(force) {
  const box = $("#relPack"), m = S.cur; if (!box) return;
  const off = labWhy("release", { get: "preview", model: false });
  if (off) { box.innerHTML = `<div class="card"><div class="label-row"><b>Release pack</b><span class="hint">everything a platform asks for, in one folder</span></div><p class="muted">Checks the song against each platform, tags the files, makes cover art and synced lyrics, and packs it all into one download.</p>${labOff(off)}${labAbout("release")}</div>`; return; }
  if (!m) { box.innerHTML = ""; return; }
  const plats = relPlatforms(); if (!REL.plats || !REL.plats.some(k => plats.some(p => p[0] === k))) REL.plats = [plats[0][0]];
  if (REL.id !== m.id || force) {
    if (REL.id !== m.id) { REL.prev = null; REL.lrc = null; REL.cover = null; REL.coverErr = null; REL.typed = {}; }
    REL.id = m.id; REL.err = null; REL.lrcErr = null;
    relRender();
    const sid = m.id, n = ++REL.n, lrcOn = labHas("release", "get", "lrc") || (LAB.mock && LAB.mock["GET release/lrc"]);
    const [p, l] = await Promise.all([labGet("release", "preview", { song: sid, platforms: REL.plats.join(","), stems: REL.stems ? "1" : "" }).catch(e => ({ _err: e.message })),
      lrcOn ? labGet("release", "lrc", { song: sid }).catch(e => ({ _err: e.message })) : Promise.resolve(null)]);
    if (REL.n !== n) return;
    if (!S.cur || S.cur.id !== sid) { REL.id = null; return; }
    if (p._err) REL.err = p._err; else REL.prev = p;
    if (l) { if (l._err) REL.lrcErr = l._err; else REL.lrc = l; }
    const c = REL.prev && REL.prev.cover;
    if (isObj(c) && (c.png_url || c.svg_url) && !REL.cover) REL.cover = c;
  }
  relRender();
}
const relOpen = {};
function relRender() {
  const box = $("#relPack"), m = S.cur; if (!box || !m) return;
  $$("details[data-k]", box).forEach(d => (relOpen[d.dataset.k] = d.open));
  const isOpen = (k, def) => (k in relOpen ? relOpen[k] : def) ? "open" : "";
  const p = REL.prev, checks = ((p && p.checks) || []).filter(isObj);
  const cls = c => (/info|note/i.test(c.level || "") ? "info" : c.ok ? "ok" : /bad|block|fail|error|must/i.test(c.level || "") ? "bad" : "warn");
  const by = k => checks.filter(c => cls(c) === k), bad = by("bad"), warn = by("warn"), good = by("ok"), info = by("info"), graded = bad.length + warn.length + good.length;
  const meta = Object.assign({ title: m.title, artist: m.artist || "", album: "", genre: "", year: new Date().getFullYear(), isrc: "", language: m.language || "", explicit: null, description: "" }, (p && p.meta) || {});
  const val = k => esc(String(REL.typed[k] ?? meta[k] ?? ""));
  const exp = REL.typed.explicit ?? (meta.explicit == null ? "" : meta.explicit ? "yes" : "no");
  const plats = relPlatforms(), caps = relCaps();
  const formats = Array.isArray(caps.formats) && caps.formats.length ? caps.formats : null;
  const lp = p && isObj(p.last_pack) ? { url: p.last_pack.url, files: p.last_pack.files, t: (p.last_pack.created || 0) * 1000, attention: p.last_pack.attention } : null;
  const mine = REL.packs[m.id], pack = mine && (!lp || mine.t >= lp.t - 5000) ? mine : lp;
  const whyB = !m.has_audio ? "This song has no audio yet." : labWhy("release", { job: "release-pack", model: false }) || (!REL.plats.length ? "Tick at least one platform." : null);
  const whyC = labWhy("release", { post: "cover", model: false });
  const ICON = { ok: "check_circle", bad: "cancel", warn: "warning", info: "info" };
  const li = c => `<li class="${cls(c)}"><span class="ms">${ICON[cls(c)]}</span><span>${esc(c.text || words(c.id))}</span></li>`;
  const head = !p ? (REL.err ? "" : "Checking…") : !checks.length ? "No checks reported" : bad.length ? `${bad.length} thing${bad.length > 1 ? "s" : ""} to fix first` : warn.length ? `Ready, with ${warn.length} thing${warn.length > 1 ? "s" : ""} to look at` : "Ready to release";
  // timed lines: the server's own list when it sends one ({t, text, source: "heard" | "section"}), else the .lrc text
  const lr = REL.lrc || {};
  const lrcLines = lr.synced === false ? [] : Array.isArray(lr.lines) && lr.lines.length ? lr.lines.filter(l => isObj(l) && isNum(l.t)).map(l => ({ t: l.t, text: String(l.text || ""), est: !!l.source && l.source !== "heard" }))
    : String(lr.lrc || "").split("\n").map(l => l.match(/^\[(\d+):(\d+(?:\.\d+)?)\](.*)$/)).filter(Boolean).map(x => ({ t: Number(x[1]) * 60 + Number(x[2]), text: x[3].trim(), est: false }));
  const nEst = lrcLines.filter(l => l.est).length;
  const styles = Array.isArray(caps.cover_styles) ? caps.cover_styles : [], curStyle = $("#rcStyle") ? $("#rcStyle").value : REL.style;
  const nFiles = f => (Array.isArray(f) ? f.length : isNum(f) ? f : 0), fname = f => (isObj(f) ? f.name || f.file || f.path : f);
  box.innerHTML = `<div class="relpack-h"><span class="ms">inventory_2</span><div><b>Release pack</b><small>${esc(head)}</small></div><span class="grow"></span><span class="rp-score ${!graded ? "" : bad.length ? "bad" : warn.length ? "warn" : "ok"}" title="Checks passed">${graded ? good.length + "/" + graded : "—"}</span></div>
    ${REL.err ? labErr("Could not check this song: " + REL.err) : ""}
    <details class="card" data-k="ready" ${isOpen("ready", true)}><summary><span class="ms">checklist</span>Readiness<span class="grow"></span><span class="hint">${graded ? `${good.length} of ${graded} pass` : ""}</span></summary>
      ${checks.length ? `<ul class="rp-checks">${bad.concat(warn, good).map(li).join("")}</ul>${info.length ? `<details class="rp-files" data-k="info" ${isOpen("info", false)}><summary>${info.length} platform note${info.length > 1 ? "s" : ""}: loudness, AI disclosure, rights</summary><ul class="rp-checks">${info.map(li).join("")}</ul></details>` : ""}` : `<div class="muted small">${p ? "Nothing to check." : "…"}</div>`}</details>
    <details class="card" data-k="meta" ${isOpen("meta", false)}><summary><span class="ms">sell</span>Song details<span class="grow"></span><span class="hint">written into the files</span></summary>
      <div class="row2"><label class="stack">Title<input type="text" id="rmTitle" data-rm="title" value="${val("title")}"></label><label class="stack">Artist<input type="text" data-rm="artist" value="${val("artist")}" placeholder="your artist name"></label></div>
      <div class="row2"><label class="stack">Album or EP<input type="text" data-rm="album" value="${val("album")}" placeholder="leave empty for a single"></label><label class="stack">Genre<input type="text" data-rm="genre" value="${val("genre")}"></label></div>
      <div class="row3"><label class="stack">Year<input type="text" inputmode="numeric" maxlength="4" data-rm="year" value="${val("year")}"></label><label class="stack">Language<input type="text" data-rm="language" value="${val("language")}"></label><label class="stack" title="The recording code your distributor gives you. Leave empty if you have none.">ISRC<input type="text" data-rm="isrc" value="${val("isrc")}" placeholder="optional"></label></div>
      <label class="stack">Explicit lyrics?<select data-rm="explicit"><option value="" ${exp === "" ? "selected" : ""}>Not set yet</option><option value="no" ${exp === "no" ? "selected" : ""}>No — clean</option><option value="yes" ${exp === "yes" ? "selected" : ""}>Yes — explicit</option></select></label>
      <label class="stack">Description${meta.description_is_default && REL.typed.description == null ? ` <span class="hint">the studio's draft — edit it before uploading</span>` : ""}<textarea data-rm="description" rows="5" placeholder="A few lines for the track page">${val("description")}</textarea></label>
      <div class="lab-go"><button class="btn tonal small" id="rmSave" ${!labHas("release", "post", "metadata") ? "disabled title='Not available yet'" : p ? "" : "disabled title='The saved details are not loaded'"}><span class="ms">save</span>Save details</button><span class="muted" id="rmNote"></span></div></details>
    <details class="card" data-k="cover" ${isOpen("cover", false)}><summary><span class="ms">image</span>Cover art<span class="grow"></span><span class="hint">${REL.cover ? "made" : `${caps.cover_px || 3000} × ${caps.cover_px || 3000}, drawn from the song`}</span></summary>
      <div class="rp-cover"><div class="rp-art">${REL.cover && (REL.cover.png_url || REL.cover.svg_url) ? `<img src="${esc(REL.cover.png_url || REL.cover.svg_url)}" alt="Cover art for ${esc(m.title)}">` : `<span class="ms big">image</span>`}</div>
        <div class="rp-cside"><label class="stack">Look${styles.length ? `<select id="rcStyle"><option value="">Automatic</option>${styles.map(s => `<option value="${esc(s)}" ${s === curStyle ? "selected" : ""}>${esc(cap1(s))}</option>`).join("")}</select>` : `<input type="text" id="rcStyle" placeholder="automatic" value="${esc(curStyle || "")}">`}</label>
          <div class="tool-row"><button class="btn tonal small" id="rcGo" ${whyC ? `disabled title="${esc(whyC)}"` : ""} ${REL.coverBusy === m.id ? "disabled" : ""}><span class="ms">${REL.coverBusy === m.id ? "hourglass_top" : "auto_awesome"}</span>${REL.cover ? "Make another" : "Make cover art"}</button></div>
          ${REL.cover ? `<div class="tool-row">${REL.cover.png_url ? `<a class="text-btn" href="${esc(withQ(REL.cover.png_url, "download=1"))}" download><span class="ms">download</span>PNG</a>` : ""}${REL.cover.svg_url ? `<a class="text-btn" href="${esc(withQ(REL.cover.svg_url, "download=1"))}" download><span class="ms">download</span>SVG</a>` : ""}</div>` : ""}
          <div class="muted small">Drawn from the song's own emotion path, title and artist. No image model is used, so the picture is yours.</div></div></div>${REL.coverErr ? labErr(REL.coverErr) : ""}</details>
    <details class="card" data-k="lrc" ${isOpen("lrc", false)}><summary><span class="ms">lyrics</span>Synced lyrics<span class="grow"></span><span class="hint">${REL.lrcErr ? "not available" : lrcLines.length ? `${lrcLines.length} timed lines` : REL.lrc == null ? "" : "plain lyrics only"}</span></summary>
      ${REL.lrcErr ? labErr(REL.lrcErr) : lrcLines.length ? `<div class="rp-lrc" id="rpLrc" aria-label="Synced lyrics: click a line to hear it">${lrcLines.map(l => `<button data-t="${l.t}" class="${l.est ? "est" : ""}" ${l.est ? `title="Placed by its section, not heard in the singing: check it by ear"` : ""}><span class="mono">${l.est ? "≈" : ""}${fmtT(l.t)}</span>${esc(l.text) || "♪"}</button>`).join("")}</div>
        <div class="muted small">${lr.note ? esc(cap1(String(lr.note).replace(/\.$/, ""))) + ". " : ""}${nEst ? "Lines marked ≈ are placed, not heard. " : ""}Click a line to check it.</div>`
        : `<div class="muted small">${REL.lrc == null ? "…" : esc(lr.note || "Run a take check first: it times each sung word, and the synced lyrics are made from that.")}</div>${lr.lrc ? `<pre class="rp-plain">${esc(String(lr.lrc).trim())}</pre>` : ""}`}</details>
    <div class="card rp-build"><div class="label-row"><b>Build the pack</b><span class="hint">one folder, ready to upload</span></div>
      <div class="stack">Where is it going?<div class="rp-plats" id="rpPlats">${plats.map(([k, l, note]) => `<label class="check" title="${esc(note)}"><input type="checkbox" value="${esc(k)}" ${REL.plats.includes(k) ? "checked" : ""}> ${esc(l)}</label>`).join("")}</div></div>
      ${formats ? `<div class="stack">File types<div class="chips" id="rpFormats">${formats.map(f => { const on = (REL.formats || ["wav24", "mp3", "flac"]).includes(f); return `<button type="button" class="chip${on ? " on" : ""}" data-f="${esc(f)}" aria-pressed="${on}">${esc(FORMAT_WORDS[f] || f.toUpperCase())}</button>`; }).join("")}</div></div>` : ""}
      <label class="check"><input type="checkbox" id="rpStems" ${REL.stems ? "checked" : ""}> Include the stems <small>if they are split</small></label>
      ${p && nFiles(p.files) ? `<details class="rp-files" data-k="files" ${isOpen("files", false)}><summary>${nFiles(p.files)} files will be in the pack</summary><ul>${p.files.map(f => `<li><span class="mono">${esc(fname(f))}</span>${isObj(f) && f.note ? ` <span class="muted">${esc(f.note)}</span>` : ""}</li>`).join("")}</ul></details>` : ""}
      <div class="lab-go"><button class="btn filled" id="rpGo" ${labAct(whyB, "release-pack")}><span class="ms">inventory_2</span>Build release pack</button></div>${labOff(whyB)}${labStrip("release-pack", m.id)}
      ${pack && pack.url ? `<div class="rp-done"><a class="btn tonal small" href="${esc(pack.url)}" download><span class="ms">download</span>Download the pack</a><span class="muted">built ${ago(pack.t / 1000)} ago · ${nFiles(pack.files)} files${pack.attention ? ` · ${pack.attention} thing${pack.attention > 1 ? "s" : ""} needed attention` : ""}</span>
        ${Array.isArray(pack.files) ? `<details class="rp-files" data-k="inside" ${isOpen("inside", false)}><summary>What is inside</summary><ul>${pack.files.map(f => `<li class="mono">${esc(fname(f))}</li>`).join("")}</ul></details>` : ""}</div>` : ""}</div>
    ${labAbout("release")}`;
  labTick();
}
$("#relPack").addEventListener("click", async e => {
  const t = e.target, m = S.cur; if (!m) return;
  const ln = t.closest("#rpLrc button"); if (ln) { seek(Number(ln.dataset.t)); if (audio.paused) togglePlay(); return; }
  const fm = t.closest("#rpFormats .chip");
  if (fm) { const cur = new Set(REL.formats || ["wav24", "mp3", "flac"]); cur.has(fm.dataset.f) ? cur.delete(fm.dataset.f) : cur.add(fm.dataset.f); if (!cur.size) return toast("Keep at least one file type"); REL.formats = [...cur]; relSave(); return relRender(); }
  if (t.closest("#rmSave")) {
    const body = { song: m.id }; $$("#relPack [data-rm]").forEach(i => (body[i.dataset.rm] = i.value.trim()));
    body.explicit = body.explicit === "" ? null : body.explicit === "yes";
    const sent = REL.typed;
    try {
      await labPost("release", "metadata", body); toast("Song details saved", null, null, { icon: "sell" });
      if (REL.typed === sent) Object.keys(sent).forEach(k => { const v = sent[k].trim(); if (v === (k === "explicit" ? { true: "yes", false: "no" }[body[k]] || "" : body[k])) delete sent[k]; });
      if (S.cur && S.cur.id === m.id) { await relPackLoad(true); const n = $("#rmNote"); if (n) n.textContent = "Saved."; }
    }
    catch (err) { const n = $("#rmNote"); if (n) n.textContent = ""; toast("Could not save the details: " + err.message, null, null, { icon: "error", ms: 8000 }); }
    return;
  }
  if (t.closest("#rcGo")) {
    REL.style = $("#rcStyle").value.trim(); relSave(); REL.coverBusy = m.id; REL.coverErr = null; relRender();
    const body = { song: m.id, seed: Math.floor(Math.random() * 1e6) }; if (REL.style) body.style = REL.style;
    let cover = null, coverErr = null;
    try { cover = await labPost("release", "cover", body); } catch (err) { coverErr = "Could not make the cover art: " + err.message; }
    if (REL.coverBusy === m.id) REL.coverBusy = null;
    if (REL.id === m.id && S.cur && S.cur.id === m.id) { if (cover) REL.cover = cover; REL.coverErr = coverErr; relPackLoad(true); }
    return;
  }
  if (t.closest("#rpGo")) { const p = { song: m.id, platforms: REL.plats.slice(), stems: REL.stems }; if (REL.formats) p.formats = REL.formats.slice(); return labRun("release-pack", p, "Release pack · " + m.title); }
});
$("#relPack").addEventListener("input", e => { const k = e.target.dataset.rm; if (k) REL.typed[k] = e.target.value; });
$("#relPack").addEventListener("change", e => {
  if (e.target.closest("#rpPlats")) { REL.plats = $$("#rpPlats input:checked").map(i => i.value); relSave(); if (REL.plats.length) relPackLoad(true); else relRender(); }
  if (e.target.id === "rpStems") { REL.stems = e.target.checked; relSave(); relPackLoad(true); }
});
LAB.done["release-pack"] = async (j, r) => {
  if (r.url) { REL.packs[j.song] = { url: r.url, files: r.files || [], t: Date.now() }; const ks = Object.keys(REL.packs); if (ks.length > 30) delete REL.packs[ks[0]]; relSave(); }
  if (S.cur && j.song === S.cur.id && activeTab() === "release") await relPackLoad(true);
  // ok: false only means a check needs attention (e.g. no artist yet); no zip url is the real failure
  if (!r.url) return toast("The release pack was not made: no download came back. Open the job in the queue for details.", null, null, { icon: "error", ms: 12000 });
  toast(r.ok === false ? "Release pack built — some checks need attention" : "Release pack ready", "Download", () => location.assign(r.url), { icon: "inventory_2", ms: 12000 });
};

// ================================================================== COVER · second cover engine (non-commercial)
const cover2On = () => !!store.cover2 && !labWhy("cover2", { job: "mulacover" });
function cover2Render() {
  const card = $("#cover2Card"); if (!card) return;
  const m = labMod("cover2"), why = labWhy("cover2", { job: "mulacover" });
  if (!m && !labInfo().errors.cover2) { card.hidden = true; return updateCoverBtn(); }
  card.hidden = false;
  const on = !!store.cover2 && !why, caps = (m && m.caps) || {};
  card.innerHTML = `<label class="switch-row"><span><b>Second cover engine</b><small>experimental · works straight from the recording, no score needed</small></span>
      <span class="switch"><input type="checkbox" id="cover2Sw" role="switch" aria-label="Second cover engine" ${on ? "checked" : ""} ${why ? "disabled" : ""} aria-describedby="cover2Warn"><span></span></span></label>
    ${labOff(why)}
    ${on ? `<div class="banner warn" id="cover2Warn"><span class="ms">gpp_bad</span><div><b>Non-commercial output.</b> Songs made with this engine cannot be monetised or released commercially — the model's licence forbids it. Use the standard cover path for anything you plan to release.</div></div>
      <label class="stack">Lyrics to sing <span class="hint">with [Verse] and [Chorus] tags</span><textarea id="c2Lyrics" rows="6" placeholder="[Verse]&#10;your words&#10;&#10;[Chorus]&#10;your words">${esc($("#coverLyrics").value)}</textarea></label>
      <div class="row2"><label class="stack">Tempo (optional)<input type="number" id="c2Bpm" min="40" max="240" placeholder="automatic" value="${esc(store.c2Bpm || "")}"></label><label class="stack">Length in seconds (optional)<input type="number" id="c2Dur" min="20" max="300" placeholder="as the source" value="${esc(store.c2Dur || "")}"></label></div>
      <div class="muted small">Uses the source recording, the lyrics above and the “New style” line below. The recording needs a clear lead melody (sung or played), and it should be about 5 minutes or shorter. The result is 48 kHz stereo.</div>` : `<div class="muted small" id="cover2Warn">Off: covers are made the standard way, from the transcribed melody. Turn this on to try a different engine whose output is for non-commercial use only.</div>`}
    ${labStrip("mulacover", "")}${labAbout("cover2")}`;
  updateCoverBtn(); labTick();
}
$("#cover2Card").addEventListener("input", e => { if (e.target.id === "c2Lyrics") { $("#coverLyrics").value = e.target.value; updateCoverBtn(); } });
$("#cover2Card").addEventListener("change", e => {
  if (e.target.id === "cover2Sw") { store.cover2 = e.target.checked; save(); cover2Render(); }
  if (e.target.id === "c2Bpm") { store.c2Bpm = e.target.value; save(); }
  if (e.target.id === "c2Dur") { store.c2Dur = e.target.value; save(); }
});
function cover2Go() {
  const src = S.cover.upload || S.cover.song, tags = $("#coverStyle").value.trim(), lyrics = $("#coverLyrics").value.trim();
  if (!src) return toast("Add a song to cover first");
  if (!tags) { $("#coverStyle").focus(); return toast("Describe the new style"); }
  const p = { source: src, lyrics, tags, title: (S.cover.name || "Cover") + " · cover", language: B.lang || undefined, project: curProject() || undefined };
  if (Number(store.c2Bpm) > 0) p.bpm = Number(store.c2Bpm);
  if (Number(store.c2Dur) > 0) p.duration = Number(store.c2Dur);
  if (S.cover.song) p.parent = S.cover.song;
  labRun("mulacover", p, "Cover (second engine) · " + (S.cover.name || "song"));
}
