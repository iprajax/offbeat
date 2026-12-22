/* OffBeat — Groove view (kits module): playable drum kits, "Make a kit", groove transplant with a 16-step grid
   you can audition in the browser, ear candy and texture layers. Sounds and sequencing come from lab.js (SEQ). */
"use strict";
const GRV = Object.assign({ kit: "", tpl: "", keep: ["vocals", "guitar", "piano", "other"], bass: true, swingOn: false, swing: 54, human: 8, level: 0, master: true,
  candy: ["riser", "impact", "downlifter"], density: 2, candyLevel: -9, layerLevel: -14, pieces: null }, store.groove || {});
const grvSave = () => { store.groove = { kit: GRV.kit, tpl: GRV.tpl, keep: GRV.keep, bass: GRV.bass, human: GRV.human, level: GRV.level, master: GRV.master, fills: GRV.fills, candy: GRV.candy, density: GRV.density, candyLevel: GRV.candyLevel, layerLevel: GRV.layerLevel }; save(); };
const KIT_PIECES = ["kick", "dagga", "tilli", "clap", "snare", "hat", "shaker", "conga_lo", "conga_hi", "rim"];
const CANDY = [["riser", "Riser", "builds into a section"], ["impact", "Impact", "hit on the downbeat"], ["downlifter", "Downlifter", "falls away after a peak"], ["reverse", "Reverse", "reversed swell"], ["ambience", "Ambience", "air between sections"]];
const KEEP = [["vocals", "Vocals"], ["guitar", "Guitar"], ["piano", "Piano"], ["other", "Other instruments"]];

async function grooveTemplates(force) {
  if (force) GRV.tpls = null;
  if (GRV.tpls) return GRV.tpls;
  try { GRV.tpls = ((await labGet("kits", "templates")).templates || []).filter(t => t && gridVariants(t.grids).length); GRV.tplErr = null; }
  catch (e) { GRV.tpls = []; GRV.tplErr = e.message; }
  return GRV.tpls;
}
async function songBpm(m) {
  if (m && Number(m.bpm) > 0) return Number(m.bpm);
  if (m && m.has_analysis) { const d = await emoFetch(m.id); if (d && d.groove && d.groove.bpm) return Number(d.groove.bpm); }
  return null;
}

async function grooveShow(force) {
  const box = $("#grooveView"), m = S.cur; if (!m) return;
  const why = labWhy("kits", { get: "kits", model: false });
  if (why) {
    box._built = false;
    box.innerHTML = labEmpty("grid_view", "Groove", "Keep this song's voice and melody and rebuild its drums and bass on another groove, with real drum sounds you can play here first. It needs the song's stems, which are split automatically.", labOff(why)) + labAbout("kits");
    return;
  }
  if (!box._built) {
    box._built = true;
    box.innerHTML = `<section class="lab-card" id="kitsCard"></section><section class="lab-card" id="gtCard"></section>
      <div class="lab-two"><section class="lab-card" id="candyCard"></section><section class="lab-card" id="layerCard"></section></div>${labAbout("kits")}`;
    $("#kitsCard").innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Loading kits…</div>`;
  }
  const sid = m.id;
  await Promise.all([kitsLoad(force), grooveTemplates(force)]);
  if (!S.cur || S.cur.id !== sid || EMO.view !== "groove") return;
  const bpm = await songBpm(m);
  if (!S.cur || S.cur.id !== sid) return;
  GRV.bpm = bpm;
  renderKits(); renderTransplant(); renderCandy(); renderLayer(); labTick();
}

// ------------------------------------------------------------------ kits + pads
function renderKits() {
  const card = $("#kitsCard"); if (!card) return;
  const kits = LAB.kits || [BROWSER_KIT], kit = kitBy(GRV.kit); GRV.kit = kit.slug;
  const whyNew = labWhy("kits", { job: "kit", model: /sfx|one.?shot|drum|kit/i, what: "drum-sound model" });
  const src = k => (k.source === "generated" ? "made here" : k.source === "browser" ? "built in" : "built in");
  const open = card.querySelector(".kit-new") && !card.querySelector(".kit-new").hidden;
  const keepForm = open ? { name: $("#kName").value, style: $("#kStyle").value } : null;
  card.innerHTML = `<div class="lab-h"><b>Drum kits</b><span class="muted">click a pad or press its number key to hear it</span><span class="grow"></span>
      <button class="tbtn" id="kitNewBtn" aria-expanded="${!!open}" aria-controls="kitNew"><span class="ms">add</span>Make a kit</button></div>
    ${LAB.kitsErr ? labErr("Could not load the kits: " + LAB.kitsErr) : ""}
    <div class="kits-body">
      <div class="kit-list" role="listbox" aria-label="Drum kits">${kits.map(k => `<button class="kit${k.slug === kit.slug ? " on" : ""}" data-kit="${esc(k.slug)}" role="option" aria-selected="${k.slug === kit.slug}"><b>${esc(k.name || k.slug)}</b><small>${esc(src(k))} · ${(k.pieces || []).length} sounds</small></button>`).join("")}</div>
      <div class="kit-main">
        <div class="kit-info"><span class="muted">${esc(kit.style || "")}</span><span class="grow"></span>${kit.source === "generated" ? `<button class="text-btn" id="kitDel" ${labHas("kits", "post", "kit-delete") ? "" : "disabled title='Not available yet'"}><span class="ms">delete</span>Delete kit</button>` : ""}</div>
        <div class="pads" role="group" aria-label="Pads of ${esc(kit.name || "")}">${(kit.pieces || []).slice(0, 10).map((p, i) => `<button class="pad" data-piece="${esc(p.name)}" aria-label="Play ${esc(pieceWord(p.name))}" aria-keyshortcuts="${(i + 1) % 10}"><kbd>${(i + 1) % 10}</kbd><b>${esc(pieceWord(p.name))}</b><small class="mono">${isNum(p.dur) ? p.dur.toFixed(2) + " s" : p.url ? "" : "built in"}</small></button>`).join("") || `<span class="muted">This kit has no sounds.</span>`}</div>
      </div>
    </div>
    <form class="kit-new" id="kitNew" ${open ? "" : "hidden"}>
      <div class="row2"><label class="stack">Kit name<input type="text" id="kName" maxlength="40" placeholder="Warm dhol kit"></label>
        <label class="stack">How should it sound?<input type="text" id="kStyle" maxlength="160" placeholder="punjabi dhol, warm, close mic"></label></div>
      <div class="stack">Sounds to make<div class="chips" id="kPieces">${KIT_PIECES.map(p => `<button type="button" class="chip${!GRV.pieces || GRV.pieces.includes(p) ? " on" : ""}" data-p="${p}" aria-pressed="${!GRV.pieces || GRV.pieces.includes(p)}">${esc(pieceWord(p))}</button>`).join("")}</div></div>
      <div class="tool-row"><button class="btn filled small" id="kGo" ${labAct(whyNew, "kit")} data-lock-any="1"><span class="ms">auto_awesome</span>Make kit</button>
        <span class="muted">Makes a few tries of each sound and keeps the cleanest. Takes a few minutes.</span></div>${labOff(whyNew)}
    </form>${labStrip("kit", "")}`;
  if (keepForm) { $("#kName").value = keepForm.name; $("#kStyle").value = keepForm.style; }
  (kit.pieces || []).forEach(p => p.url && seqLoad(p.url));
}
$("#grooveView").addEventListener("click", async e => {
  const t = e.target;
  const pad = t.closest(".pad");
  if (pad) { const kit = kitBy(GRV.kit), p = (kit.pieces || []).find(x => x.name === pad.dataset.piece); if (p) { seqHit({ name: p.name, url: p.url }, 0, 1); pad.classList.remove("hit"); void pad.offsetWidth; pad.classList.add("hit"); } return; }
  const k = t.closest("[data-kit]");
  if (k) { GRV.kit = k.dataset.kit; grvSave(); renderKits(); renderTransplant(true); labTick(); return; }
  if (t.closest("#kitNewBtn")) { const f = $("#kitNew"); f.hidden = !f.hidden; $("#kitNewBtn").setAttribute("aria-expanded", !f.hidden); if (!f.hidden) $("#kName").focus(); return; }
  const pc = t.closest("#kPieces .chip");
  if (pc) { const on = pc.getAttribute("aria-pressed") !== "true"; pc.setAttribute("aria-pressed", on); pc.classList.toggle("on", on); GRV.pieces = $$("#kPieces .chip.on").map(c => c.dataset.p); return; }
  if (t.closest("#kGo")) {
    e.preventDefault();
    const name = $("#kName").value.trim(), style = $("#kStyle").value.trim(), pieces = $$("#kPieces .chip.on").map(c => c.dataset.p);
    if (!name) { $("#kName").focus(); return toast("Give the kit a name"); }
    if (!style) { $("#kStyle").focus(); return toast("Describe how the kit should sound — a few words"); }
    if (!pieces.length) return toast("Pick at least one sound to make");
    const p = { name, style }; if (pieces.length < KIT_PIECES.length) p.pieces = pieces;
    labRun("kit", p, "Kit · " + name); return;
  }
  if (t.closest("#kitDel")) {
    const kit = kitBy(GRV.kit);
    if (!confirm(`Delete the kit “${kit.name}”? Its sounds are removed. Songs already made with it keep their audio.`)) return;
    try { await labPost("kits", "kit-delete", { kit: kit.slug }); GRV.kit = ""; await kitsLoad(true); renderKits(); renderTransplant(true); toast("Kit deleted"); }
    catch (err) { toast("Could not delete the kit: " + err.message, null, null, { icon: "error" }); }
    return;
  }
  // transplant
  const hit = t.closest("[data-hit]");
  if (hit && GRV.rows) { const r = GRV.rows[Number(hit.dataset.hit)]; if (r) seqHit(r.piece, 0, 1); return; }
  if (t.closest("#gPlay")) return SEQ.run ? seqStop() : groovePlay();
  const kp = t.closest("#gKeep .chip");
  if (kp) { const v = kp.dataset.k, i = GRV.keep.indexOf(v); i >= 0 ? GRV.keep.splice(i, 1) : GRV.keep.push(v); grvSave(); kp.classList.toggle("on", i < 0); kp.setAttribute("aria-pressed", i < 0); return; }
  if (t.closest("#gGo")) return grooveGo();
  // candy
  const ck = t.closest("#cKinds .chip");
  if (ck) { const v = ck.dataset.k, i = GRV.candy.indexOf(v); i >= 0 ? GRV.candy.splice(i, 1) : GRV.candy.push(v); grvSave(); ck.classList.toggle("on", i < 0); ck.setAttribute("aria-pressed", i < 0); return; }
  const dn = t.closest("#cDensity button");
  if (dn) { GRV.density = Number(dn.dataset.v); grvSave(); $$("#cDensity button").forEach(b => { b.classList.toggle("on", b === dn); b.setAttribute("aria-pressed", b === dn); }); return; }
  if (t.closest("#cGo")) { if (!GRV.candy.length) return toast("Pick at least one kind of sound"); labRun("candy", { song: S.cur.id, kinds: GRV.candy, density: GRV.density, level_db: GRV.candyLevel }, "Ear candy · " + S.cur.title); return; }
  const mk = t.closest(".candy-map [data-t]");
  if (mk) return seek(Number(mk.dataset.t));
  // layer
  if (t.closest("#lWhole")) { $("#lStart").value = ""; $("#lEnd").value = ""; return; }
  if (t.closest("#lRegion")) { if (!S.region) return toast("Select a region first: drag on the waveform in Arrange"); $("#lStart").value = S.region[0].toFixed(1); $("#lEnd").value = S.region[1].toFixed(1); return; }
  if (t.closest("#lGo")) {
    const prompt = $("#lPrompt").value.trim(); if (!prompt) { $("#lPrompt").focus(); return toast("Describe the texture — for example “warm tanpura drone, soft, wide”"); }
    const p = { song: S.cur.id, prompt, level_db: GRV.layerLevel }, a = $("#lStart").value, b = $("#lEnd").value;
    if (a !== "") p.start = Number(a); if (b !== "") p.end = Number(b);
    if (p.start != null && p.end != null && p.end <= p.start) return toast("“To” has to be later than “From”");
    labRun("layer", p, "Texture · " + S.cur.title);
  }
});
$("#grooveView").addEventListener("submit", e => e.preventDefault());
LAB.done.kit = async (j, r) => {
  await kitsLoad(true); if (r.kit) { GRV.kit = r.kit; grvSave(); }
  if (EMO.view === "groove") { renderKits(); renderTransplant(true); }
  toast(`Kit ready: ${kitBy(r.kit || "").name || j.title || "new kit"}`, EMO.view === "groove" && !LAB.atlasOpen ? null : "Open", () => { atlasClose(); emoSetView("groove"); }, { icon: "grid_view" });
};

// ------------------------------------------------------------------ groove transplant
function curTemplate() { const t = GRV.tpls || []; return t.find(x => String(x.id) === String(GRV.tpl)) || t.find(x => x.kind === "song" && S.cur && String(x.id) !== S.cur.id && !String(x.id).endsWith(S.cur.id)) || t[0] || null; }
function renderTransplant(gridOnly) {
  const card = $("#gtCard"), m = S.cur; if (!card || !m) return;
  const tpl = curTemplate(), kit = kitBy(GRV.kit), kits = LAB.kits || [BROWSER_KIT];
  const why = !m.has_audio ? "This song has no audio yet — render it first." : labWhy("kits", { job: "groove", model: false }) || (!tpl ? "There is no groove to copy yet. Analyse a song (Emotion view) to use its groove." : null);
  if (tpl) GRV.tpl = tpl.id;
  const variants = tpl ? gridVariants(tpl.grids) : [], v = variants[Math.min(GRV.variant || 0, Math.max(0, variants.length - 1))];
  const ratio = GRV.swingOn ? GRV.swing / 100 : swingRatio(tpl ? tpl.swing : 0.5);
  GRV.steps = (v && v.steps) || (tpl && Number(tpl.steps)) || null; GRV.spb = (v && v.spb) || (tpl && Number(tpl.steps_per_beat || (isObj(tpl.feel) && tpl.feel.steps_per_beat))) || 4;
  GRV.rows = v ? normGrids(v.grids, GRV.steps).map(g => ({ label: g.label, key: g.key, steps: g.steps, piece: pieceFor(kit, g.key, bassHz(m.key)), mute: g.key === "bass" && !GRV.bass })) : [];
  GRV.ratio = ratio;
  const bpm = GRV.bpm || (tpl && Number(tpl.bpm)) || 100;
  const songs = (GRV.tpls || []).filter(t => t.kind === "song"), genres = (GRV.tpls || []).filter(t => t.kind !== "song");
  const o = t => `<option value="${esc(t.id)}" ${String(t.id) === String(GRV.tpl) ? "selected" : ""}>${esc(t.name || t.id)}${t.bpm ? " · " + Math.round(t.bpm) + " BPM" : ""}</option>`;
  const gridHTML = GRV.rows.length ? stepGridHTML(GRV.rows, ratio, GRV.spb) : `<div class="muted">${GRV.tplErr ? esc("Could not load grooves: " + GRV.tplErr) : "No groove selected."}</div>`;
  const swingHTML = `Feel: <b>${swingWords(ratio)}</b> · the off-beats land <b class="mono">${Math.round(ratio * 100)}%</b> of the way through each pair <span class="muted">(50% is straight, 67% is a triplet shuffle)</span>`;
  if (gridOnly && $("#gGrid")) { $("#gGrid").innerHTML = gridHTML; $("#gSwingText").innerHTML = swingHTML; if (gridOnly !== "swing" && SEQ.run && SEQ.run.pat.owner === "groove") groovePlay(); return; }
  if (SEQ.run && SEQ.run.pat.owner === "groove") seqStop();
  card.innerHTML = `<div class="lab-h"><b>Groove transplant</b><span class="muted">keeps the voice and melody, rebuilds drums and bass on another groove</span></div>
    <div class="gt-pick">
      <label class="stack">Groove from<select id="gTpl" ${tpl ? "" : "disabled"}>${songs.length ? `<optgroup label="Your analysed songs">${songs.map(o).join("")}</optgroup>` : ""}${genres.length ? `<optgroup label="Genre grooves">${genres.map(o).join("")}</optgroup>` : ""}${tpl ? "" : "<option>Nothing to pick yet</option>"}</select></label>
      ${variants.length > 1 ? `<label class="stack">Pattern<select id="gVar">${variants.map((x, i) => `<option value="${i}" ${i === (GRV.variant || 0) ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>` : ""}
      <label class="stack">Drum kit<select id="gKit">${kits.map(k => `<option value="${esc(k.slug)}" ${k.slug === kit.slug ? "selected" : ""}>${esc(k.name || k.slug)}</option>`).join("")}</select></label>
      <div class="gt-tempo"><span class="muted">Plays at</span><b class="mono">${Math.round(bpm)} BPM</b><small>${GRV.bpm ? "this song's tempo" : "the groove's own tempo"}${tpl && tpl.bpm && GRV.bpm && Math.abs(tpl.bpm - GRV.bpm) > 1 ? ` · the groove was at ${Math.round(tpl.bpm)}` : ""}</small></div>
      <button class="btn tonal" id="gPlay" ${GRV.rows.length ? "" : "disabled"} aria-pressed="false" title="Hear this pattern with this kit at the song's tempo (Space stops)"><span class="ms">play_arrow</span><span>Audition</span></button>
    </div>
    <div id="gGrid">${gridHTML}</div>
    <div class="gt-swing"><span id="gSwingText">${swingHTML}</span>
      <label class="check"><input type="checkbox" id="gSwingOn" ${GRV.swingOn ? "checked" : ""}> set my own swing</label>
      <input type="range" id="gSwing" min="50" max="72" step="1" value="${Math.round(ratio * 100)}" aria-label="Swing, percent" ${GRV.swingOn ? "" : "disabled"}></div>
    <div class="gt-opts">
      <div class="stack">Keep from this song<div class="chips" id="gKeep">${KEEP.map(([k, l]) => `<button class="chip${GRV.keep.includes(k) ? " on" : ""}" data-k="${k}" aria-pressed="${GRV.keep.includes(k)}">${l}</button>`).join("")}</div></div>
      <label class="stack">Loosen the timing <span class="mono" id="gHumanVal">${GRV.human} ms</span><input type="range" id="gHuman" min="0" max="25" step="1" value="${GRV.human}"></label>
      <label class="stack">New drums and bass level <span class="mono" id="gLevelVal">${dB(GRV.level)} dB</span><input type="range" id="gLevel" min="-9" max="6" step="0.5" value="${GRV.level}"></label>
      <div class="toggles"><label class="check"><input type="checkbox" id="gBass" ${GRV.bass ? "checked" : ""}> New bass line <small>from this song's chords</small></label>
        <label class="check"><input type="checkbox" id="gFills" ${GRV.fills !== false ? "checked" : ""}> Drum fills <small>into each new section</small></label>
        <label class="check"><input type="checkbox" id="gMaster" ${GRV.master ? "checked" : ""}> Master the result</label></div>
    </div>
    <div class="lab-go"><button class="btn filled" id="gGo" ${labAct(why, "groove")}><span class="ms">swap_calls</span>Make groove version</button>
      <span class="muted">Makes a new version; the original stays. ${m.has_stems ? "" : "The stems are split first (a few minutes)."}</span></div>${labOff(why)}
    ${labStrip("groove", m.id)}`;
}
function groovePlay() {
  if (!GRV.rows || !GRV.rows.length) return;
  const box = $("#gGrid"), btn = $("#gPlay");
  seqStart({ owner: "groove", bpm: GRV.bpm || (curTemplate() && Number(curTemplate().bpm)) || 100, swing: GRV.ratio, rows: GRV.rows, steps: GRV.rows[0].steps.length, spb: GRV.spb,
    onStep: i => stepLight(box, i),
    onStop: () => { stepLight(box, -1); if (btn.isConnected) { btn.setAttribute("aria-pressed", "false"); btn.innerHTML = `<span class="ms">play_arrow</span><span>Audition</span>`; } } });
  btn.setAttribute("aria-pressed", "true"); btn.innerHTML = `<span class="ms">stop</span><span>Stop</span>`;
}
$("#grooveView").addEventListener("change", e => {
  const id = e.target.id;
  if (id === "gTpl") { GRV.tpl = e.target.value; GRV.variant = 0; GRV.swingOn = false; grvSave(); renderTransplant(); labTick(); }
  if (id === "gVar") { GRV.variant = Number(e.target.value); renderTransplant(true); }
  if (id === "gKit") { GRV.kit = e.target.value; grvSave(); renderKits(); renderTransplant(true); labTick(); }
  if (id === "gSwingOn") { GRV.swingOn = e.target.checked; GRV.swing = Number($("#gSwing").value); $("#gSwing").disabled = !GRV.swingOn; renderTransplant(true); }
  if (id === "gBass") { GRV.bass = e.target.checked; grvSave(); renderTransplant(true); }
  if (id === "gMaster") { GRV.master = e.target.checked; grvSave(); }
  if (id === "gFills") { GRV.fills = e.target.checked; grvSave(); }
});
$("#grooveView").addEventListener("input", e => {
  const id = e.target.id, v = Number(e.target.value);
  if (id === "gSwing") { GRV.swing = v; renderTransplant("swing"); if (SEQ.run) SEQ.run.pat.swing = v / 100; }
  if (id === "gHuman") { GRV.human = v; $("#gHumanVal").textContent = v + " ms"; grvSave(); }
  if (id === "gLevel") { GRV.level = v; $("#gLevelVal").textContent = dB(v) + " dB"; grvSave(); }
  if (id === "cLevel") { GRV.candyLevel = v; $("#cLevelVal").textContent = dB(v) + " dB"; grvSave(); }
  if (id === "lLevel") { GRV.layerLevel = v; $("#lLevelVal").textContent = dB(v) + " dB"; grvSave(); }
});
// the server's swing uses the template's own units: send an override the same way it was given
function swingParam(tpl, ratio) {
  const s = tpl ? tpl.swing : null;
  if (isNum(s)) return s > 1 ? Math.round(ratio * 100) : s >= 0.3 ? +ratio.toFixed(3) : +((ratio - 0.5) * 2).toFixed(3);
  return +ratio.toFixed(3);
}
function grooveGo() {
  const m = S.cur, tpl = curTemplate(); if (!m || !tpl) return;
  const kit = kitBy(GRV.kit);
  const p = { song: m.id, template: tpl.id, kit: kit.slug || "synth", keep: GRV.keep.slice(), bass: GRV.bass, fills: GRV.fills !== false, humanize: GRV.human, level_db: GRV.level, master: GRV.master };
  if (GRV.swingOn) p.swing = swingParam(tpl, GRV.swing / 100);
  seqStop();
  labRun("groove", p, `Groove · ${m.title}`);
}

// ------------------------------------------------------------------ ear candy + texture layer
function renderCandy() {
  const card = $("#candyCard"), m = S.cur; if (!card || !m) return;
  const secs = m.has_audio ? sectionSpans() : [], D = songDur();
  const why = !m.has_audio ? "This song has no audio yet." : labWhy("kits", { job: "candy", model: /sfx|fx|candy/i, what: "sound-effects model" }) || (secs.length < 2 ? "This song has no section markers, so there is nowhere to place the sounds." : null);
  const lr = labResult(m), placed = (lr && lr.kind === "candy" && lr.result.placed) || [];
  const marks = placed.length ? placed.map(p => `<button class="cm placed" data-t="${p.t}" style="left:${(p.t / D * 100).toFixed(2)}%" title="${esc(words(p.kind))} at ${fmt(p.t)} — click to hear"><span>${esc(String(p.kind || "?")[0].toUpperCase())}</span></button>`).join("")
    : secs.slice(1).map(s => `<button class="cm" data-t="${Math.max(0, s.t0 - 2).toFixed(1)}" style="left:${(s.t0 / D * 100).toFixed(2)}%" title="Section change into ${esc(s.name)} at ${fmt(s.t0)} — click to listen there"></button>`).join("");
  card.innerHTML = `<div class="lab-h"><b>Ear candy</b><span class="muted">transition sounds at the section changes</span></div>
    <div class="chips" id="cKinds" role="group" aria-label="Kinds of sound">${CANDY.map(([k, l, d]) => `<button class="chip${GRV.candy.includes(k) ? " on" : ""}" data-k="${k}" aria-pressed="${GRV.candy.includes(k)}" title="${d}">${l}</button>`).join("")}</div>
    <div class="candy-map" aria-label="Where the sounds go">${secs.map(s => `<i class="cs${isSung(s.name) ? " sung" : ""}" style="left:${(s.t0 / D * 100).toFixed(2)}%;width:${((s.t1 - s.t0) / D * 100).toFixed(2)}%"><span>${esc(s.name)}</span></i>`).join("")}${marks}</div>
    <div class="muted small">${placed.length ? `${placed.length} sounds were placed in this version (letters mark them).` : secs.length > 1 ? "Markers show the section changes. Risers end on the downbeat of a chorus; impacts land on it." : ""}</div>
    <div class="row2"><div class="stack">How many<div class="seg small" id="cDensity">${[[1, "A few"], [2, "Some"], [3, "Lots"]].map(([v, l]) => `<button data-v="${v}" class="${GRV.density === v ? "on" : ""}" aria-pressed="${GRV.density === v}">${l}</button>`).join("")}</div></div>
      <label class="stack">Level <span class="mono" id="cLevelVal">${dB(GRV.candyLevel)} dB</span><input type="range" id="cLevel" min="-24" max="0" step="1" value="${GRV.candyLevel}"></label></div>
    <div class="lab-go"><button class="btn tonal" id="cGo" ${labAct(why, "candy")}><span class="ms">auto_fix_high</span>Add ear candy</button><span class="muted">Makes a new version.</span></div>${labOff(why)}${labStrip("candy", m.id)}`;
}
function renderLayer() {
  const card = $("#layerCard"), m = S.cur; if (!card || !m) return;
  const why = !m.has_audio ? "This song has no audio yet." : labWhy("kits", { job: "layer", model: /music|layer|texture/i, what: "texture model" });
  const keep = card.querySelector("#lPrompt") ? { p: $("#lPrompt").value, a: $("#lStart").value, b: $("#lEnd").value } : { p: "", a: "", b: "" };
  card.innerHTML = `<div class="lab-h"><b>Texture layer</b><span class="tagx">experimental</span><span class="muted">a pad, drone or ambience under part of the song</span></div>
    <label class="stack">What should it be?<input type="text" id="lPrompt" maxlength="200" placeholder="warm tanpura drone, soft, wide" value="${esc(keep.p)}"></label>
    <div class="layer-range"><label class="stack">From (s)<input type="number" id="lStart" min="0" step="0.1" placeholder="start" value="${esc(keep.a)}"></label>
      <label class="stack">To (s)<input type="number" id="lEnd" min="0" step="0.1" placeholder="end" value="${esc(keep.b)}"></label>
      <button class="text-btn" id="lWhole" title="Leave both empty: the layer runs under the whole song"><span class="ms">fit_width</span>Whole song</button>
      <button class="text-btn" id="lRegion" title="Use the region selected on the waveform in Arrange"><span class="ms">select</span>Selected region</button></div>
    <label class="stack">Level <span class="mono" id="lLevelVal">${dB(GRV.layerLevel)} dB</span><input type="range" id="lLevel" min="-30" max="-3" step="1" value="${GRV.layerLevel}"></label>
    <div class="lab-go"><button class="btn tonal" id="lGo" ${labAct(why, "layer")}><span class="ms">layers</span>Add texture</button><span class="muted">Makes a new version. Results vary: soft, sustained sounds work best.</span></div>${labOff(why)}${labStrip("layer", m.id)}`;
}
