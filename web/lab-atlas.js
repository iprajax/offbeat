/* OffBeat — Genre atlas (genre module): a searchable atlas with a page per genre (tempo, feel, playable drum grids,
   harmony, form, instruments, vocals, lyric conventions, production targets, pitfalls, fusions, its place on the
   valence/arousal map), "Use this genre" → Create, and DNA profiles built from your own analysed songs. */
"use strict";
const ATL = { genres: null, all: null, families: [], q: "", family: "", page: "list", mode: "tiles", slug: null, entry: null, err: null, loading: false,
  variant: 0, kit: "", bpm: 0, profiles: null, pErr: null, pick: new Set(), qTimer: 0 };
const atlasOff = () => labWhy("genre", { get: "genres", model: false });

function atlasOpen(slug) {
  LAB.atlasOpen = true;
  $("#atlas").hidden = false; $("#song").hidden = true; $("#welcome").hidden = true;
  $("#atlasBtn").setAttribute("aria-pressed", "true");
  if (!audio.paused && SEQ.run) seqStop();
  if (typeof slug === "string" && slug) { ATL.page = "genre"; ATL.slug = slug; ATL.entry = null; }
  atlasRender();
  if (!atlasOff()) { atlasLoadList(); kitsLoad(); if (ATL.page === "genre") atlasLoadGenre(ATL.slug); if (ATL.page === "profiles") atlasLoadProfiles(); }
  $("#center").scrollTop = 0;
}
function atlasClose(silent) {
  if (!LAB.atlasOpen) return;
  LAB.atlasOpen = false; if (SEQ.run && SEQ.run.pat.owner === "atlas") seqStop();
  $("#atlas").hidden = true; $("#atlasBtn").setAttribute("aria-pressed", "false");
  if (silent) return;
  if (S.cur) { $("#song").hidden = false; emoSetView(EMO.view); } else $("#welcome").hidden = false;
}
$("#atlasBtn").onclick = () => (LAB.atlasOpen ? atlasClose() : atlasOpen());
$("#bAtlas").onclick = () => { const g = (ATL.all || []).find(x => x.name && B.genre && x.name.toLowerCase() === B.genre.toLowerCase()); atlasOpen(g ? g.slug : undefined); };

async function atlasLoadList() {
  const q = ATL.q; let list = null, err = null;
  try {
    const d = await labGet("genre", "genres", q ? { q } : null);
    list = d.genres || []; if (!q) { ATL.all = list; ATL.families = d.families || [...new Set(list.map(g => g.family).filter(Boolean))]; }
  } catch (e) { err = e.message; }
  if (ATL.q !== q) return;
  ATL.genres = list || ATL.genres || []; ATL.err = err;
  if (LAB.atlasOpen && ATL.page === "list") atlasBody();
}
async function atlasLoadGenre(slug) {
  ATL.loading = true; ATL.entry = null; ATL.variant = 0; atlasBody();
  if (document.activeElement === document.body) $("#gpBack").focus({ preventScroll: true });
  let entry = null, gErr = null;
  try { entry = await labGet("genre", "genre", { slug }); } catch (e) { gErr = e.message; }
  if (ATL.slug !== slug) return;
  Object.assign(ATL, { entry, gErr, loading: false }); const t = (entry || {}).tempo || []; ATL.bpm = Number(t[2] || t[0]) || 100;
  await kitsLoad(); if (ATL.slug !== slug || !LAB.atlasOpen) return;
  atlasBody(); $("#center").scrollTop = 0;
}
async function atlasLoadProfiles() {
  try { ATL.profiles = (await labGet("genre", "profiles")).profiles || []; ATL.pErr = null; } catch (e) { ATL.pErr = e.message; ATL.profiles = ATL.profiles || []; }
  if (LAB.atlasOpen && ATL.page === "profiles") atlasBody();
}
function atlasSongsChanged() { if (ATL.page === "profiles") atlasBody(); }

function atlasRender() {
  const box = $("#atlas"), off = atlasOff();
  if (off) {
    box.innerHTML = `<header class="atlas-head"><button class="icon-btn" id="atlasBack" aria-label="Close the atlas" title="Back (Esc)"><span class="ms">arrow_back</span></button><h2>Genre atlas</h2></header>`
      + labEmpty("travel_explore", "Genre atlas", "Browse genres from bhangra and qawwali to amapiano and synthwave: tempo, feel, drum patterns you can play, harmony, form, instruments, lyric habits and mix targets. Pick one to fill in Create.", labOff(off)) + labAbout("genre");
    return;
  }
  box.innerHTML = `<header class="atlas-head"><button class="icon-btn" id="atlasBack" aria-label="Close the atlas" title="Back to ${S.cur ? "the song" : "the start"} (Esc)"><span class="ms">arrow_back</span></button><h2>Genre atlas</h2>
      <div class="seg small" id="atlasTabs" role="tablist" aria-label="Atlas pages"><button data-p="list" role="tab">Genres</button><button data-p="profiles" role="tab">Your DNA profiles</button></div><span class="grow"></span>
      <div class="search"><span class="ms">search</span><input id="atlasQ" type="search" placeholder="Search genres, instruments, moods" aria-label="Search the atlas" value="${esc(ATL.q)}"></div></header>
    <div id="atlasBody"></div>${labAbout("genre")}`;
  atlasBody();
}
function atlasBody() {
  const box = $("#atlasBody"); if (!box) return;
  $$("#atlasTabs button").forEach(b => { const on = b.dataset.p === (ATL.page === "profiles" ? "profiles" : "list"); b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
  syncTabStops();
  if (SEQ.run && SEQ.run.pat.owner === "atlas") seqStop();
  if (ATL.page === "profiles") return atlasProfiles(box);
  if (ATL.page === "genre") return atlasGenre(box);
  atlasList(box);
}
// ------------------------------------------------------------------ list: tiles or the valence/arousal map
const tempoText = t => (Array.isArray(t) && t.length >= 2 ? `${Math.round(t[0])}–${Math.round(t[1])} BPM` : isNum(t) ? Math.round(t) + " BPM" : "");
function atlasList(box) {
  if (!ATL.genres) { box.innerHTML = `<div class="lab-loading"><span class="ms">progress_activity</span>Opening the atlas…</div>`; return; }
  const list = ATL.genres.filter(g => !ATL.family || g.family === ATL.family);
  const fams = ATL.families || [];
  const head = `<div class="atlas-tools"><div class="chips" id="atlasFam" role="group" aria-label="Families"><button class="chip${!ATL.family ? " on" : ""}" data-f="" aria-pressed="${!ATL.family}">All · ${(ATL.genres || []).length}</button>${fams.map(f => `<button class="chip${ATL.family === f ? " on" : ""}" data-f="${esc(f)}" aria-pressed="${ATL.family === f}">${esc(f)}</button>`).join("")}</div>
    <div class="seg small" id="atlasMode"><button data-m="tiles" class="${ATL.mode === "tiles" ? "on" : ""}" aria-pressed="${ATL.mode === "tiles"}"><span class="ms">grid_view</span>Tiles</button><button data-m="map" class="${ATL.mode === "map" ? "on" : ""}" aria-pressed="${ATL.mode === "map"}"><span class="ms">blur_on</span>Mood map</button></div></div>`;
  if (ATL.err) { box.innerHTML = head + labErr("Could not open the atlas: " + ATL.err); return; }
  if (!list.length) { box.innerHTML = head + `<div class="lab-empty small"><b>No genre matches “${esc(ATL.q || ATL.family)}”.</b><p>Try another word: an instrument, a mood, or a place.</p></div>`; return; }
  if (ATL.mode === "map") {
    box.innerHTML = head + `<section class="lab-card atlas-map"><div class="lab-h"><b>Where the genres sit</b><span class="muted">left to right: dark to bright · bottom to top: calm to intense · click a dot</span></div>${vaMapSVG(list, null, 640)}</section>`;
    return;
  }
  box.innerHTML = head + `<div class="gtiles">${list.map(g => { const e = g.emotion || {}; return `<button class="gtile" data-slug="${esc(g.slug)}"><span class="gt-top"><b>${esc(g.name)}</b>${vaDot(e)}</span>
      <small>${esc(g.family || "")}</small><span class="gt-meta mono">${esc(tempoText(g.tempo))}${g.meter ? " · " + esc(g.meter) : ""}</span>
      <span class="gt-tags">${asList(g.tags).slice(0, 4).map(t => `<i>${esc(t)}</i>`).join("")}${isNum(e.valence) ? `<i class="emo">${esc(asList(e.words)[0] || emoWord(e.valence, e.arousal, true))}</i>` : ""}</span></button>`; }).join("")}</div>`;
}
const vaDot = e => (isNum(e.valence) && isNum(e.arousal) ? `<svg class="va-dot" viewBox="0 0 24 24" aria-hidden="true"><rect x="1" y="1" width="22" height="22" rx="5" fill="none" stroke="var(--line-strong)"/><line x1="12" y1="2" x2="12" y2="22" stroke="var(--line)"/><line x1="2" y1="12" x2="22" y2="12" stroke="var(--line)"/><circle cx="${(12 + e.valence * 9).toFixed(1)}" cy="${(12 - e.arousal * 9).toFixed(1)}" r="3" fill="var(--accent)"/></svg>` : "");
function vaMapSVG(list, cur, size) {
  const C = size / 2, R = size / 2 - 40, xy = e => [C + e.valence * R, C - e.arousal * R];
  const pts = list.filter(g => g.emotion && isNum(g.emotion.valence) && isNum(g.emotion.arousal)), names = !cur && pts.length <= 48;
  let s = `<svg class="va-map${cur ? " one" : ""}" viewBox="0 0 ${size} ${size}" role="group" aria-label="Genres on the mood map: left to right is dark to bright (valence), bottom to top is calm to intense (arousal)"><circle cx="${C}" cy="${C}" r="${R}" fill="none" stroke="var(--line-strong)"/><circle cx="${C}" cy="${C}" r="${R / 2}" fill="none" stroke="var(--line)" stroke-dasharray="3 4"/>
    <line x1="${C - R - 6}" y1="${C}" x2="${C + R + 6}" y2="${C}" stroke="var(--line-strong)"/><line x1="${C}" y1="${C - R - 6}" x2="${C}" y2="${C + R + 6}" stroke="var(--line-strong)"/>
    <text x="${C + R + 34}" y="${C + 15}" text-anchor="end" class="ax" fill="${V_COL}">brighter →</text><text x="${C - R - 34}" y="${C + 15}" class="ax" fill="${V_COL}">← darker</text>
    <text x="${C}" y="${C - R - 14}" text-anchor="middle" class="ax" fill="${A_COL}">↑ more intense</text><text x="${C}" y="${C + R + 24}" text-anchor="middle" class="ax" fill="${A_COL}">calmer ↓</text>`;
  const dot = (g, on) => { const [x, y] = xy(g.emotion), left = x > C + R * 0.45;
    return `<g class="gd${on ? " on" : ""}" data-slug="${esc(g.slug)}" tabindex="0" role="button" aria-label="${esc(g.name)}"><title>${esc(g.name)}</title><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${on ? 8 : cur ? 4 : 5}"/>${on || names ? `<text x="${(x + (left ? -11 : 11)).toFixed(1)}" y="${(y + 3.5).toFixed(1)}" text-anchor="${left ? "end" : "start"}">${esc(g.name)}</text>` : ""}</g>`; };
  pts.filter(g => g.slug !== cur).forEach(g => (s += dot(g, false)));
  pts.filter(g => g.slug === cur).forEach(g => (s += dot(g, true)));
  return s + `</svg>${!cur && !names ? `<div class="muted small">Point at a dot to see its name; click to open it.</div>` : ""}`;
}

// ------------------------------------------------------------------ one genre
function rich(v, depth = 0) {
  if (v == null || v === "") return "";
  if (Array.isArray(v)) {
    if (!v.length) return "";
    if (v.every(x => typeof x === "string" || typeof x === "number")) return v.join("").length / v.length > 30 ? `<ul class="rl">${v.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : `<div class="chips">${v.map(x => `<span class="chip static">${esc(x)}</span>`).join("")}</div>`;
    return `<ul class="rl">${v.map(x => `<li>${isObj(x) ? Object.entries(x).map(([k, y]) => `<b>${esc(words(k))}</b> ${esc(asText(y))}`).join(" · ") : esc(asText(x))}</li>`).join("")}</ul>`;
  }
  if (isObj(v)) return `<dl class="rd">${Object.entries(v).filter(([, x]) => x != null && x !== "" && !(Array.isArray(x) && !x.length)).map(([k, x]) => `<dt>${esc(words(k))}</dt><dd>${depth > 1 ? esc(asText(x)) : rich(x, depth + 1)}</dd>`).join("")}</dl>`;
  return `<p>${esc(v)}</p>`;
}
function formRows(form) {
  const src = Array.isArray(form) ? form : isObj(form) && Array.isArray(form.sections) ? form.sections : null; if (!src) return null;
  const rows = src.map(x => (Array.isArray(x) ? { name: x[0], bars: Number(x[1]) } : isObj(x) ? { name: x.name || x.section, bars: Number(x.bars), label: x.label || "" } : null));
  return rows.every(r => r && r.name && r.bars > 0) && rows.length ? rows : null;
}
function atlasGenre(box) {
  const g = ATL.entry, back = `<div class="gp-nav"><button class="text-btn" id="gpBack"><span class="ms">arrow_back</span>All genres</button><span class="grow"></span>${gpNeighbours()}</div>`;
  if (ATL.loading || (!g && !ATL.gErr)) { box.innerHTML = back + `<div class="lab-loading"><span class="ms">progress_activity</span>Opening the genre…</div>`; return; }
  if (!g) { box.innerHTML = back + labErr("Could not open this genre: " + ATL.gErr); return; }
  const t = Array.isArray(g.tempo) ? g.tempo : [], [lo, hi, typ] = [Number(t[0]) || 60, Number(t[1]) || 180, Number(t[2]) || Number(t[0]) || 100];
  const e = g.emotion || {}, variants = gridVariants(Array.isArray(g.patterns) && g.patterns.length ? g.patterns : Array.isArray(g.variants) && g.variants.length ? [{ name: "Main", grids: g.grids }].concat(g.variants) : g.grids), v = variants[Math.min(ATL.variant, Math.max(0, variants.length - 1))];
  const kits = LAB.kits || [BROWSER_KIT], kit = kitBy(ATL.kit); ATL.kit = kit.slug;
  const feel = g.feel, ratio = swingRatio(isObj(feel) ? (feel.offbeat_position ?? feel.offbeat ?? feel.swing ?? feel.type) : feel);
  ATL.ratio = ratio;
  const nSteps = (v && v.steps) || Number(g.steps) || null, spb = (v && v.spb) || (isObj(feel) && Number(feel.steps_per_beat)) || 4;
  ATL.spb = spb; ATL.steps = nSteps;
  ATL.rows = v ? normGrids(v.grids, nSteps).map(r => ({ label: r.label, key: r.key, steps: r.steps, piece: pieceFor(kit, r.key, 55) })) : [];
  const sp = 220 - 30, px = b => ((Math.max(40, Math.min(220, b)) - 40) / 180 * 100).toFixed(1);
  const fr = formRows(g.form), total = fr ? fr.reduce((a, r) => a + r.bars, 0) : 0;
  const card = (title, body, cls = "", sub = "") => (body ? `<section class="lab-card ${cls}"><div class="lab-h"><b>${title}</b>${sub ? `<span class="muted">${sub}</span>` : ""}</div>${body}</section>` : "");
  const inst = isObj(g.instruments) ? `${asList(g.instruments.core).length ? `<div class="stack">The core<div class="chips">${asList(g.instruments.core).map(x => `<span class="chip static on">${esc(x)}</span>`).join("")}</div></div>` : ""}${asList(g.instruments.colour).length ? `<div class="stack">For colour<div class="chips">${asList(g.instruments.colour).map(x => `<span class="chip static">${esc(x)}</span>`).join("")}</div></div>` : ""}` : rich(g.instruments);
  const fusRows = (Array.isArray(g.fusions) ? g.fusions : []).map(f => (isObj(f) ? { to: String(f.with || f.slug || f.name || ""), how: asText(f.how || f.note || "") } : { to: String(f), how: "" })).filter(f => f.to);
  const fusChip = x => { const hit = (ATL.all || []).find(a => a.slug === x || (a.name || "").toLowerCase() === x.toLowerCase()); return hit ? `<button class="chip" data-slug="${esc(hit.slug)}" title="Open ${esc(hit.name)}">${esc(hit.name)}<span class="ms">arrow_forward</span></button>` : `<span class="chip static">${esc(words(x))}</span>`; };
  const fus = fusRows.some(f => f.how) ? `<ul class="rl fus">${fusRows.map(f => `<li>${fusChip(f.to)}${f.how ? `<span>${esc(f.how)}</span>` : ""}</li>`).join("")}</ul>` : fusRows.length ? `<div class="chips">${fusRows.map(f => fusChip(f.to)).join("")}</div>` : "";
  const prod = isObj(g.production) ? `<div class="mgrid prod">${["lufs", "low_end", "width", "tone"].filter(k => g.production[k] != null).map(k => `<div class="mcell"><i>${{ lufs: "Loudness", low_end: "Low end", width: "Width", tone: "Tone" }[k]}</i><span>${esc(asText(g.production[k]))}${k === "lufs" && isNum(g.production[k]) ? " LUFS" : ""}</span></div>`).join("")}</div>${g.production.signature_fx ? `<div class="stack">Signature effects${rich(g.production.signature_fx)}</div>` : ""}` : rich(g.production);
  const keep = $("#gpTopic") ? { t: $("#gpTopic").value, l: $("#gpLang").value } : { t: "", l: B.lang || "" };
  const langs = LANGUAGES.map(l => `<option value="${l}" ${l === keep.l ? "selected" : ""}>${l}</option>`).join("");
  const whyUse = labWhy("genre", { get: "suggest", model: false });
  box.innerHTML = back + `<div class="gp-title"><div><h2>${esc(g.name || g.slug)}</h2><div class="muted">${esc(g.family || "")}${asList(g.aka).length ? " · also called " + esc(asList(g.aka).join(", ")) : ""}</div></div>
      <div class="gp-use"><input type="text" id="gpTopic" placeholder="What is the song about? (optional)" aria-label="Song topic" maxlength="120" value="${esc(keep.t)}"><select id="gpLang" aria-label="Language"><option value="">Any language</option>${langs}</select>
        <button class="btn filled" id="gpUse" ${whyUse ? `disabled title="${esc(whyUse)}"` : ""}><span class="ms">auto_awesome</span>Use this genre</button></div></div>
    <div class="gp-grid">
      <section class="lab-card"><div class="lab-h"><b>Tempo and feel</b></div>
        <div class="tempo-bar" role="img" aria-label="Tempo ${lo} to ${hi} BPM, typically ${typ}"><i class="rng" style="left:${px(lo)}%;width:${(px(hi) - px(lo)).toFixed(1)}%"></i><i class="typ" style="left:${px(typ)}%"></i><span style="left:${px(lo)}%">${Math.round(lo)}</span><span style="left:${px(hi)}%">${Math.round(hi)}</span></div>
        <div class="tempo-facts"><div><i>Usually</i><b class="mono">${Math.round(typ)} BPM</b></div><div><i>Metre</i><b class="mono">${esc(asText(g.meter) || "—")}</b></div><div><i>Feel</i><b>${esc(swingWords(ratio))}</b></div></div>
        ${isObj(feel) ? `${feel.note ? `<p>${esc(asText(feel.note))}</p>` : ""}<p class="muted small">The off-beat lands ${Math.round(ratio * 100)}% of the way through each pair of steps (50% is straight, 67% is a triplet shuffle).</p>` : feel ? `<p>${esc(feel)}</p>` : ""}</section>
      <section class="lab-card"><div class="lab-h"><b>Mood</b><span class="muted">${isNum(e.valence) ? `valence ${sgn(e.valence)} · arousal ${sgn(e.arousal)}` : ""}</span></div>
        ${isNum(e.valence) && isNum(e.arousal) ? vaMapSVG((ATL.all || []).some(a => a.slug === g.slug) ? ATL.all : [{ slug: g.slug, name: g.name, emotion: e }].concat(ATL.all || []), g.slug, 300) : ""}
        <div class="chips">${asList(e.words).map(w => `<span class="chip static">${esc(w)}</span>`).join("")}</div></section>
      <section class="lab-card wide" id="gpGridCard"><div class="lab-h"><b>Drum pattern</b><span class="muted">${ATL.rows.length ? cycleWords(ATL.rows[0].steps.length, spb) + " · " : ""}brighter squares hit harder · press play, or the number keys for single sounds</span></div>
        ${ATL.rows.length ? `<div class="gt-pick">${variants.length > 1 ? `<label class="stack">Pattern<select id="gpVar">${variants.map((x, i) => `<option value="${i}" ${i === ATL.variant ? "selected" : ""}>${esc(x.name || "Pattern " + (i + 1))}</option>`).join("")}</select></label>` : ""}
          <label class="stack">Drum kit<select id="gpKit">${kits.map(k => `<option value="${esc(k.slug)}" ${k.slug === kit.slug ? "selected" : ""}>${esc(k.name || k.slug)}</option>`).join("")}</select></label>
          <label class="stack gp-bpm">Tempo <span class="mono" id="gpBpmVal">${Math.round(ATL.bpm)} BPM</span><input type="range" id="gpBpm" min="${Math.floor(lo)}" max="${Math.ceil(Math.max(hi, lo + 1))}" step="1" value="${Math.round(ATL.bpm)}"></label>
          <button class="btn tonal" id="gpPlay" aria-pressed="false" title="Play this pattern (Space stops)"><span class="ms">play_arrow</span><span>Play</span></button></div>
          <div id="gpGrid">${stepGridHTML(ATL.rows, ratio, spb)}</div>${v && v.note ? `<p class="muted small gp-pnote">${esc(asText(v.note))}</p>` : ""}` : `<div class="muted">No drum pattern is listed for this genre.</div>`}</section>
      ${card("Harmony", rich(g.harmony))}${card("Melody", rich(g.melody))}
      ${fr ? `<section class="lab-card wide"><div class="lab-h"><b>Form</b><span class="muted">${total} bars · about ${fmt(total * 4 * 60 / typ)} at ${Math.round(typ)} BPM</span></div><div class="form-bar">${fr.map(r => `<div class="${isSung(r.name) ? "sung" : ""}" style="flex:${r.bars}" title="${esc(r.name)}${r.label ? " — " + esc(r.label) : ""} · ${r.bars} bars"><b>${esc(r.name)}</b><small class="mono">${r.bars}</small></div>`).join("")}</div>${isObj(g.form) && (g.form.note || g.form.notes) ? `<p>${esc(asText(g.form.note || g.form.notes))}</p>` : ""}</section>` : card("Form", rich(g.form), "wide")}
      ${card("Instruments", inst)}${card("Vocals", rich(g.vocals))}${card("Lyrics", rich(g.lyrics))}${card("Mix and master targets", prod)}
      ${card("What makes it sound fake", asList(g.pitfalls).length ? `<ul class="rl warn">${asList(g.pitfalls).map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : rich(g.pitfalls), "", "avoid these")}
      ${card("Mixes well with", fus, fusRows.some(f => f.how) ? "wide" : "")}
      ${g.prompt ? `<section class="lab-card wide"><div class="lab-h"><b>Style line</b><span class="muted">what “Use this genre” starts from</span><span class="grow"></span><button class="text-btn" id="gpCopy"><span class="ms">content_copy</span>Copy</button></div><div class="style-out" id="gpPrompt">${esc(gpPromptText(g.prompt))}</div></section>` : ""}
    </div>`;
  ATL.rows.forEach(r => r.piece.url && seqLoad(r.piece.url));
}
const gpPromptText = p => { const l = ($("#gpLang") || {}).value || B.lang || ""; return String(p || "").replace(/\{language\}(,\s*)?/g, l ? l + "$1" : "").trim(); };
function gpNeighbours() {
  const l = (ATL.genres || []).filter(g => !ATL.family || g.family === ATL.family), i = l.findIndex(g => g.slug === ATL.slug); if (i < 0 || l.length < 2) return "";
  const p = l[(i - 1 + l.length) % l.length], n = l[(i + 1) % l.length];
  return `<button class="text-btn" data-slug="${esc(p.slug)}" title="Previous genre"><span class="ms">chevron_left</span>${esc(p.name)}</button><button class="text-btn" data-slug="${esc(n.slug)}" title="Next genre">${esc(n.name)}<span class="ms">chevron_right</span></button>`;
}
function atlasPlay() {
  if (!ATL.rows.length) return;
  const box = $("#gpGrid"), btn = $("#gpPlay");
  seqStart({ owner: "atlas", bpm: ATL.bpm, swing: ATL.ratio, rows: ATL.rows, steps: ATL.rows[0].steps.length, spb: ATL.spb, onStep: i => stepLight(box, i),
    onStop: () => { stepLight(box, -1); if (btn.isConnected) { btn.setAttribute("aria-pressed", "false"); btn.innerHTML = `<span class="ms">play_arrow</span><span>Play</span>`; } } });
  btn.setAttribute("aria-pressed", "true"); btn.innerHTML = `<span class="ms">stop</span><span>Stop</span>`;
}
// "Use this genre" / "Use this profile": fill Create from the module's suggestion
async function atlasUse(q, label) {
  let s;
  try { s = await labGet("genre", "suggest", q); } catch (e) { return toast("Could not prepare Create: " + e.message, null, null, { icon: "error" }); }
  store.bLink = false;
  if (isNum(Number(s.bpm)) && Number(s.bpm) > 0) B.bpm = Math.round(Number(s.bpm));
  const k = String(asList(s.keys)[0] || "").match(/^([A-G][#b]?)\s*(.*)$/);
  if (k && KEYS.includes(k[1])) { B.key = k[1]; const md = MODES.find(m => k[2] && k[2].toLowerCase().startsWith(m.k)) || (/^m(in)?\b/i.test(k[2]) ? { k: "minor" } : null); B.mode = md ? md.k : "major"; }
  if (q.language) B.lang = q.language;
  B.genre = (GENRES.find(x => x.n.toLowerCase() === String(label).toLowerCase()) || {}).n || "";
  syncBuilderUI(); renderInstr(); syncBuilderUI();
  if (s.style) { $("#style").value = s.style; store.style = s.style; }
  if (s.template && TEMPLATES[s.template]) $("#tplSel").value = s.template;
  const st = (s.structure || []).map(x => (Array.isArray(x) ? { name: x[0], bars: x[1] } : x)).filter(x => x && x.name);
  if (st.length) {
    const sk = st.map(x => `[${x.name}]\n` + (isSung(x.name) ? "\n".repeat(Math.max(1, Math.round((Number(x.bars) || 8) / 4))) : "")).join("\n");
    const ta = $("#lyrics");
    if (!ta.value.trim() || confirm(`Replace the lyrics in Create with the ${label} section plan?\n\n${st.map(x => `${x.name} ${x.bars || ""}`).join(" · ")}\n\n(Cancel keeps your lyrics and only fills in the style.)`)) { ta.value = sk; store.lyrics = sk; ta.dispatchEvent(new Event("input")); }
  }
  if (s.master_preset && ((S.caps && S.caps.presets) || []).some(p => p.key === s.master_preset)) { store.mPreset = s.master_preset; store.mTarget = null; renderPresets(); }
  lyricTips(asList(s.lyric_tips), label);
  save(); updateEstimate(); tab("create");
  $("#pane-create").scrollTop = 0;
  toast(`Create is filled in for ${label}: style${st.length ? ", sections" : ""}${s.bpm ? ", " + Math.round(s.bpm) + " BPM" : ""}${asList(s.keys)[0] ? ", " + asList(s.keys)[0] : ""}. Add your words and press Create.`, null, null, { icon: "auto_awesome", ms: 9000 });
}
function lyricTips(tips, label) {
  let el = $("#lyricTips");
  if (!el) { el = document.createElement("div"); el.id = "lyricTips"; el.className = "note-card tips"; $("#lyrics").closest(".field").appendChild(el); el.onclick = e => { if (e.target.closest("button")) { el.hidden = true; store.tips = null; save(); } }; }
  if (!tips.length) { el.hidden = true; return; }
  el.hidden = false; el.innerHTML = `<span class="ms">lightbulb</span><div><b>Lyric tips for ${esc(label)}</b><ul>${tips.map(t => `<li>${esc(t)}</li>`).join("")}</ul></div><button class="icon-btn small" aria-label="Hide the tips"><span class="ms">close</span></button>`;
}

// ------------------------------------------------------------------ DNA profiles
function atlasProfiles(box) {
  const songs = S.songs.filter(s => s.has_analysis), ps = ATL.profiles;
  const whyB = labWhy("genre", { post: "profile-build", model: false }) || (songs.length < 1 ? "Analyse at least one song first (Emotion view → Analyze emotion)." : null);
  const keep = $("#pfName") ? { n: $("#pfName").value, g: $("#pfGenre").value } : { n: "", g: "" };
  box.innerHTML = `<div class="prof-grid">
    <section class="lab-card"><div class="lab-h"><b>Build a DNA profile</b><span class="muted">the shared fingerprint of songs you choose</span></div>
      <p class="muted">Pick analysed songs that belong together. The profile averages their tempo, swing, groove, chords, tone, balance, loudness, emotion path and form, so you can measure a new song against it or start one from it.</p>
      <div class="row2"><label class="stack">Profile name<input type="text" id="pfName" maxlength="40" placeholder="Saanjh sound" value="${esc(keep.n)}"></label>
        <label class="stack">Closest genre (optional)<select id="pfGenre"><option value="">—</option>${(ATL.all || []).map(g => `<option value="${esc(g.slug)}" ${g.slug === keep.g ? "selected" : ""}>${esc(g.name)}</option>`).join("")}</select></label></div>
      <div class="stack">Songs <span class="mono" id="pfCount">${ATL.pick.size} chosen</span></div>
      <div class="pf-songs" role="group" aria-label="Analysed songs">${songs.length ? songs.map(s => `<label class="check pf-song"><input type="checkbox" data-song="${s.id}" ${ATL.pick.has(s.id) ? "checked" : ""}><span class="nm">${esc(s.title)}</span><small class="mono">${s.bpm ? esc(s.bpm) + " BPM" : ""}${s.key ? " · " + esc(s.key) : ""}${s.emotion ? " · " + esc(emoWord(s.emotion.v_mean, s.emotion.a_mean, true)) : ""}</small></label>`).join("") : `<div class="muted">No analysed songs yet.</div>`}</div>
      <div class="lab-go"><button class="btn filled" id="pfBuild" ${whyB ? `disabled data-off="1" title="${esc(whyB)}"` : ""}><span class="ms">fingerprint</span>Build profile</button><span class="muted" id="pfWhy"></span></div>${labOff(whyB)}</section>
    <section class="lab-card"><div class="lab-h"><b>Your profiles</b></div>${ATL.pErr ? labErr("Could not load your profiles: " + ATL.pErr) : ""}
      ${!ps ? `<div class="lab-loading"><span class="ms">progress_activity</span>Loading…</div>` : ps.length ? `<div class="pf-list">${ps.map(p => { const n = Array.isArray(p.songs) ? p.songs.length : p.songs; return `<div class="pf"><div class="pf-h"><span class="ms">fingerprint</span><b>${esc(p.name || p.slug)}</b><small class="muted">${n != null ? n + " song" + (n === 1 ? "" : "s") : ""}${p.created ? " · " + ago(p.created) : ""}</small></div>
        ${p.summary ? `<div class="pf-sum">${esc(asText(p.summary))}</div>` : ""}
        <div class="tool-row"><button class="text-btn" data-puse="${esc(p.slug)}" data-pname="${esc(p.name || p.slug)}" ${labHas("genre", "get", "suggest") ? "" : "disabled"}><span class="ms">auto_awesome</span>Start a song from it</button>
          <button class="text-btn" data-pdel="${esc(p.slug)}" data-pname="${esc(p.name || p.slug)}" ${labHas("genre", "post", "profile-delete") ? "" : "disabled"}><span class="ms">delete</span>Delete</button></div></div>`; }).join("")}</div>`
        : `<div class="lab-empty small"><span class="ms big">fingerprint</span><b>No profiles yet</b><p>Build one from two or more of your analysed songs. Then open a song’s Emotion view → Understand to measure it against the profile.</p></div>`}</section></div>`;
  pfState();
}
function pfState() {
  const b = $("#pfBuild"); if (!b) return;
  $("#pfCount").textContent = ATL.pick.size + " chosen";
  if (b.dataset.off === "1") return;
  const name = $("#pfName").value.trim();
  b.disabled = !(name && ATL.pick.size);
  $("#pfWhy").textContent = !ATL.pick.size ? "Choose at least one song." : !name ? "Give the profile a name." : ATL.pick.size === 1 ? "One song works; two or more make a real average." : "";
}
$("#atlas").addEventListener("click", async e => {
  const t = e.target;
  if (t.closest("#atlasBack")) return atlasClose();
  const tb = t.closest("#atlasTabs button"); if (tb) { ATL.page = tb.dataset.p; atlasBody(); if (ATL.page === "profiles") atlasLoadProfiles(); return; }
  const fm = t.closest("#atlasFam .chip"); if (fm) { ATL.family = fm.dataset.f; return atlasBody(); }
  const md = t.closest("#atlasMode button"); if (md) { ATL.mode = md.dataset.m; return atlasBody(); }
  if (t.closest("#gpBack")) { const s = ATL.slug; ATL.page = "list"; ATL.slug = null; atlasBody(); const from = $(`#atlasBody [data-slug="${CSS.escape(s || "")}"]`); if (from) from.focus(); return; }
  const hit = t.closest("#gpGrid [data-hit]"); if (hit) { const r = ATL.rows[Number(hit.dataset.hit)]; if (r) seqHit(r.piece, 0, 1); return; }
  if (t.closest("#gpPlay")) return SEQ.run ? seqStop() : atlasPlay();
  if (t.closest("#gpCopy")) return navigator.clipboard.writeText($("#gpPrompt").textContent).then(() => toast("Style line copied"), () => toast("Copy blocked by the browser"));
  if (t.closest("#gpUse")) { const g = ATL.entry; return atlasUse({ genre: g.slug, topic: $("#gpTopic").value.trim(), language: $("#gpLang").value }, g.name || g.slug); }
  const pu = t.closest("[data-puse]"); if (pu) return atlasUse({ profile: pu.dataset.puse }, pu.dataset.pname);
  const pd = t.closest("[data-pdel]");
  if (pd) {
    if (!confirm(`Delete the profile “${pd.dataset.pname}”? The songs it was built from are not touched.`)) return;
    try { await labPost("genre", "profile-delete", { profile: pd.dataset.pdel }); toast("Profile deleted"); UND.profiles = null; atlasLoadProfiles(); }
    catch (err) { toast("Could not delete the profile: " + err.message, null, null, { icon: "error" }); }
    return;
  }
  if (t.closest("#pfBuild")) {
    const b = $("#pfBuild"), body = { name: $("#pfName").value.trim(), songs: [...ATL.pick] }; if ($("#pfGenre").value) body.genre = $("#pfGenre").value;
    b.disabled = true;
    try { await labPost("genre", "profile-build", body); toast(`Profile built: ${body.name}`, null, null, { icon: "fingerprint" }); ATL.pick.clear(); $("#pfName").value = ""; UND.profiles = null; await atlasLoadProfiles(); }
    catch (err) { toast("Could not build the profile: " + err.message, null, null, { icon: "error", ms: 8000 }); pfState(); }
    return;
  }
  const sl = t.closest("[data-slug]"); if (sl) { ATL.page = "genre"; ATL.slug = sl.dataset.slug; return atlasLoadGenre(ATL.slug); }
});
$("#atlas").addEventListener("keydown", e => { const d = e.target.closest(".gd"); if (d && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); d.dispatchEvent(new MouseEvent("click", { bubbles: true })); } });
$("#atlas").addEventListener("input", e => {
  const id = e.target.id;
  if (id === "atlasQ") { ATL.q = e.target.value.trim(); clearTimeout(ATL.qTimer); ATL.qTimer = setTimeout(() => { if (ATL.page !== "list") { ATL.page = "list"; } atlasLoadList(); }, 220); }
  if (id === "gpBpm") { ATL.bpm = Number(e.target.value); $("#gpBpmVal").textContent = ATL.bpm + " BPM"; if (SEQ.run) SEQ.run.pat.bpm = ATL.bpm; }
  if (id === "pfName") pfState();
});
$("#atlas").addEventListener("change", e => {
  const id = e.target.id;
  if (id === "gpVar") { ATL.variant = Number(e.target.value); atlasBody(); }
  if (id === "gpKit") { ATL.kit = e.target.value; atlasBody(); }
  if (id === "gpLang" && ATL.entry && $("#gpPrompt")) $("#gpPrompt").textContent = gpPromptText(ATL.entry.prompt);
  if (e.target.dataset.song) { e.target.checked ? ATL.pick.add(e.target.dataset.song) : ATL.pick.delete(e.target.dataset.song); pfState(); }
});
