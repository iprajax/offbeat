/* OffBeat — inspector panels: Create (engines, prompt builder v2, lyrics tools, advanced, LoRA), Score
   (editor, sheet, Check for YuE2, MIDI), Cover (+ Describe this track), Mix & Master, Release, Agent. */
"use strict";

// ================================================================== CREATE
function seg(id, key, onchange) {
  const el = $(id), label = el.parentElement.querySelector(".label-row label");
  if (!el.hasAttribute("role")) { el.setAttribute("role", "group"); if (label) el.setAttribute("aria-label", label.textContent); }
  const set = v => { $$("button", el).forEach(b => { const on = b.dataset.v === String(v); b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); }); };
  el.onclick = e => { const b = e.target.closest("button"); if (!b || b.disabled) return; store[key] = b.dataset.v; save(); set(b.dataset.v); onchange && onchange(b.dataset.v); };
  set(store[key]);
  return set;
}
const setEngine = seg("#engineSeg", "engine", v => applyEngine(v));
function applyEngine(v) {
  document.body.dataset.engine = v;
  $("#engineNote").textContent = {
    yue2: "YuE2-3B · writes an editable ABC score, then sings it · best in English and Mandarin · remakes reuse the saved tokens.",
    flash: "ACE Music v1 Flash · up to 10 minutes · 30 languages incl. Hindi; Punjabi, Urdu and 18 more can be tried · writes an editable score, or goes straight to audio · free to sell under US$500k yearly revenue.",
    ace: "ACE-Step 1.5 Turbo · MIT licence · fastest draft · sings 50+ languages incl. Hindi and Sanskrit · no score, so no score edits or redo-from-playhead.",
  }[v];
  $("#createBtn").innerHTML = `<span class="ms">play_arrow</span>${v === "ace" ? "Create draft" : "Create song"}`;
  const dur = $("#aceDur"); dur.max = v === "flash" ? 600 : 240; dur.value = store.aceDur || 60; aceDurLabel(); fillLangs();
  renderTagbar(); renderSyll(); updateEstimate();
}
const setDepth = seg("#depthSeg", "flashDepth", updateEstimate);
const setCot = seg("#cotSeg", "cot", v => { $("#cotHint").textContent = COT_HINT[v]; updateEstimate(); });
$("#cotHint").textContent = COT_HINT[store.cot];
seg("#lenSeg", "len", updateEstimate);
seg("#qualSeg", "qual", updateEstimate);
seg("#takesSeg", "takes", updateEstimate);
seg("#scoreCotSeg", "scoreCot");
const setCoverEng = seg("#coverEngSeg", "coverEng");

// ---- prompt builder
const B = store.b = Object.assign({ lang: "", genre: "", bpm: "", feel: "straight", key: "", mode: "major", metre: "4/4", voice: "", register: "",
  delivery: [], instr: [], mood: [], prod: [], exclude: "" }, store.b || {});
const opt = (v, l) => `<option value="${esc(v)}">${esc(l == null ? v : l)}</option>`;
$("#bLang").innerHTML = opt("", "—") + LANGUAGES.map(l => opt(l)).join("");
$("#bGenre").innerHTML = opt("", "—") + GENRES.map(g => opt(g.n, `${g.n}  ·  ${g.bpm[0]}–${g.bpm[1]}`)).join("");
$("#bFeel").innerHTML = FEELS.map(f => opt(f)).join("");
$("#bKey").innerHTML = opt("", "—") + KEYS.map(k => opt(k)).join("");
$("#bMode").innerHTML = MODES.map(m => opt(m.k, `${m.k} · ${m.mood}`)).join("");
$("#bVoice").innerHTML = opt("", "—") + VOICES.map(v => opt(v)).join("");
$("#bRegister").innerHTML = REGISTERS.map(r => opt(r, r || "—")).join("");
$("#bMetre").innerHTML = METRES.map(m => `<button data-v="${m}">${m}</button>`).join("");
const chipList = (el, list, key) => { el.innerHTML = list.map(c => `<button class="chip" data-c="${esc(c)}" aria-pressed="false">${esc(c)}</button>`).join(""); el.onclick = e => { const c = e.target.closest(".chip"); if (!c) return; toggleIn(key, c.dataset.c); }; };
chipList($("#bDelivery"), DELIVERY, "delivery"); chipList($("#bMood"), MOODS, "mood"); chipList($("#bProd"), PRODUCTION, "prod");
let instrCat = Object.keys(INSTRUMENTS)[0];
function renderInstr() {
  $("#bInstrCats").innerHTML = Object.keys(INSTRUMENTS).map(k => { const n = INSTRUMENTS[k].filter(i => B.instr.includes(i)).length; return `<button data-k="${k}" class="${k === instrCat ? "on" : ""}">${k}${n ? `<span class="n">${n}</span>` : ""}</button>`; }).join("");
  chipList($("#bInstr"), INSTRUMENTS[instrCat], "instr");
  $("#bInstrPicked").innerHTML = B.instr.length ? B.instr.map(i => `<button class="chip on" data-c="${esc(i)}" title="remove">${esc(i)} <span class="ms">close</span></button>`).join("") : "";
}
$("#bInstrCats").onclick = e => { const b = e.target.closest("button"); if (!b) return; instrCat = b.dataset.k; renderInstr(); syncBuilderUI(); };
$("#bInstrPicked").onclick = e => { const c = e.target.closest(".chip"); if (c) toggleIn("instr", c.dataset.c); };
function toggleIn(key, v) { const a = B[key]; const i = a.indexOf(v); i >= 0 ? a.splice(i, 1) : a.push(v); builderChanged(); }
const genreOf = n => GENRES.find(g => g.n === n);
function keyString() { return B.key ? `${B.key} ${B.mode || "major"}` : ""; }
function compileStyle() {
  const p = [], g = genreOf(B.genre);
  if (B.lang) p.push(B.lang);
  const adj = B.delivery.filter(d => !d.includes(" ")), phr = B.delivery.filter(d => d.includes(" "));
  if (B.voice === "instrumental") p.push("instrumental");
  else if (B.voice || B.register || adj.length) {
    const who = B.voice === "duet" ? "duet vocals" : B.voice === "choir" ? "choir" : [B.voice, B.register, "vocal"].filter(Boolean).join(" ");
    p.push([...adj, who].join(" "));
  }
  p.push(...phr);
  if (g) p.push(g.w + (B.feel && B.feel !== "straight" ? `, ${B.feel} feel` : ""));
  else if (B.feel && B.feel !== "straight") p.push(B.feel + " feel");
  if (B.bpm) p.push(`${B.bpm} BPM`);
  if (B.key) p.push(keyString());
  if (B.metre && B.metre !== "4/4") p.push(`${B.metre} time`);
  p.push(...B.instr, ...B.mood, ...B.prod);
  (B.exclude || "").split(",").map(s => s.trim()).filter(Boolean).forEach(x => p.push(/^no\s/i.test(x) ? x : "no " + x));
  return p.join(", ");
}
function syncBuilderUI() {
  $("#bLang").value = B.lang; $("#bGenre").value = B.genre; $("#bBpm").value = B.bpm; $("#bFeel").value = B.feel;
  $("#bKey").value = B.key; $("#bMode").value = B.mode; $("#bVoice").value = B.voice; $("#bRegister").value = B.register; $("#bExclude").value = B.exclude;
  $$("#bMetre button").forEach(b => b.classList.toggle("on", b.dataset.v === B.metre));
  [["#bDelivery", "delivery"], ["#bMood", "mood"], ["#bProd", "prod"], ["#bInstr", "instr"]].forEach(([s, k]) => $$(".chip", $(s)).forEach(c => { const on = B[k].includes(c.dataset.c); c.classList.toggle("on", on); c.setAttribute("aria-pressed", on); }));
  const g = genreOf(B.genre);
  let hint = "";
  if (g) {
    hint = `${g.bpm[0]}–${g.bpm[1]} BPM${g.feel ? " · " + g.feel : ""} · ${TEMPLATES[g.tpl].n}${g.ed ? " · editorial range" : ""}`;
    if (B.bpm && (B.bpm < g.bpm[0] || B.bpm > g.bpm[1])) hint += ` · ${B.bpm} is outside the usual range`;
  }
  $("#bGenreHint").textContent = hint;
  $("#bLink").checked = !!store.bLink;
}
function builderChanged() {
  save(); syncBuilderUI(); renderInstr(); syncBuilderUI();
  if (store.bLink) { const s = compileStyle(); if (s) { $("#style").value = s; store.style = s; save(); updateEstimate(); } }
}
[["#bLang", "lang"], ["#bFeel", "feel"], ["#bKey", "key"], ["#bMode", "mode"], ["#bVoice", "voice"], ["#bRegister", "register"]].forEach(([s, k]) => $(s).onchange = () => { B[k] = $(s).value; builderChanged(); });
$("#bGenre").onchange = () => {
  B.genre = $("#bGenre").value; const g = genreOf(B.genre);
  if (g) { B.bpm = g.d; if (g.feel) B.feel = g.feel; $("#tplSel").value = g.tpl; }
  builderChanged();
};
$("#bBpm").oninput = () => { B.bpm = $("#bBpm").value ? Number($("#bBpm").value) : ""; builderChanged(); };
$("#bExclude").oninput = () => { B.exclude = $("#bExclude").value; builderChanged(); };
$("#bMetre").onclick = e => { const b = e.target.closest("button"); if (!b) return; B.metre = b.dataset.v; builderChanged(); };
$("#bLink").onchange = () => { store.bLink = $("#bLink").checked; builderChanged(); };
$("#bApply").onclick = () => { const s = compileStyle(); if (!s) return toast("Pick a few builder fields first"); $("#style").value = s; store.style = s; save(); updateEstimate(); toast("Style line compiled — edit it freely"); };
$("#bClear").onclick = () => { Object.assign(B, { lang: "", genre: "", bpm: "", feel: "straight", key: "", mode: "major", metre: "4/4", voice: "", register: "", delivery: [], instr: [], mood: [], prod: [], exclude: "" }); store.bLink = false; builderChanged(); };
$("#builder").ontoggle = () => { store.builderOpen = $("#builder").open; save(); };
if (store.builderOpen === false) $("#builder").open = false;

// ---- presets, style & lyrics
$("#preset").innerHTML = `<option value="">Blank — write your own</option>` + PRESETS.map((p, i) => `<option value="${i}">${esc(p.name)}</option>`).join("");
$("#preset").onchange = () => {
  const p = PRESETS[$("#preset").value]; if (!p) return;
  store.bLink = false; syncBuilderUI();
  $("#style").value = p.style; $("#lyrics").value = p.lyrics;
  if (p.seed != null) { $("#seed").value = p.seed; store.random = false; }
  ["style", "lyrics", "seed"].forEach(k => $("#" + k).dispatchEvent(new Event("input")));
  renderSeed();
};
const ADV = ["guidance", "abc_temperature", "abc_top_p", "abc_top_k", "semantic_temperature", "semantic_top_p", "semantic_top_k", "semantic_repetition_penalty", "min_seconds"];
["style", "lyrics", "seed", "coverStyle", "aceNeg", ...ADV].forEach(k => {
  const el = $("#" + k); if (store[k] != null) el.value = store[k];
  el.addEventListener("input", () => { store[k] = el.value; save(); updateEstimate(); });
});
$("#style").addEventListener("input", e => { if (e.isTrusted && store.bLink) { store.bLink = false; save(); syncBuilderUI(); } });

function renderTagbar() {
  const yue = store.engine === "yue2";
  $("#tagbar").innerHTML = SECTION_TAGS.map(t => { const hum = yue && !isSung(t); return `<button data-t="${t}" class="${hum ? "hum" : ""}" title="${hum ? "YuE2 may hum through this section (no words)" : "insert [" + t + "]"}">[${t}]</button>`; }).join("");
}
$("#tagbar").onclick = e => {
  const t = e.target.dataset.t; if (!t) return;
  const ta = $("#lyrics"), pos = ta.selectionStart, v = ta.value;
  const before = v.slice(0, pos), ins = (before && !before.endsWith("\n\n") ? (before.endsWith("\n") ? "\n" : "\n\n") : "") + `[${t}]\n`;
  ta.value = before + ins + v.slice(pos); ta.focus(); ta.selectionStart = ta.selectionEnd = pos + ins.length;
  ta.dispatchEvent(new Event("input"));
};
$("#tplSel").innerHTML = Object.entries(TEMPLATES).map(([k, t]) => `<option value="${k}">${esc(t.n)} — ${t.s.reduce((a, s) => a + s[1], 0)} bars</option>`).join("");
if (genreOf(B.genre)) $("#tplSel").value = genreOf(B.genre).tpl;
$("#tplInsert").onclick = () => {
  const t = TEMPLATES[$("#tplSel").value], ta = $("#lyrics");
  const sk = t.s.map(([tag, bars]) => `[${tag}]\n` + (isSung(tag) ? "\n".repeat(Math.max(1, Math.round(bars / 4))) : "")).join("\n");
  if (ta.value.trim() && !confirm("Replace the lyrics with this section skeleton? (Cancel inserts it at the cursor.)")) {
    const pos = ta.selectionStart; ta.value = ta.value.slice(0, pos) + sk + ta.value.slice(pos);
  } else ta.value = sk;
  ta.dispatchEvent(new Event("input")); ta.focus();
  toast(`${t.n}: ${t.s.map(s => s[0] + " " + s[1]).join(" · ")} bars`, null, null, { ms: 6000, icon: "view_agenda" });
};

// syllable gutter
function syllables(line) {
  const s = line.trim(); if (!s) return "";
  if (/^\[.+\]$/.test(s)) return "§";
  let n = 0;
  n += (s.match(/[一-鿿぀-ヿ가-힯]/g) || []).length;
  const dev = s.match(/[ऄ-हक़-ॡ](?!्)/g); n += dev ? dev.length : 0;
  (s.match(/[A-Za-zÀ-ÿ']+/g) || []).forEach(w => {
    w = w.toLowerCase().replace(/'/g, "");
    if (w.length <= 3) { n += 1; return; }
    w = w.replace(/(?:[^laeiouy]es|ed|[^laeiouy]e)$/, "").replace(/^y/, "");
    n += Math.max(1, (w.match(/[aeiouy]{1,2}/g) || []).length);
  });
  return n || "";
}
function renderSyll() {
  const lines = $("#lyrics").value.split("\n");
  $("#syll").innerHTML = lines.map(l => { const n = syllables(l); return `<div class="${n === "§" ? "tagl" : n > 14 ? "long" : ""}">${n}</div>`; }).join("");
  $("#syll").scrollTop = $("#lyrics").scrollTop;
  const sung = lines.filter(l => l.trim() && !/^\[.+\]$/.test(l.trim())).length, tags = lines.filter(l => /^\[.+\]$/.test(l.trim())).length;
  const over = store.engine === "flash" ? flashChars() - flashLimit() : 0;
  $("#lyricsHint").textContent = `${sung} lines · ${tags} sections · ${over > 0 ? over + " characters too long for ACE Flash" : store.engine === "flash" ? `${flashChars()} / ${flashLimit()} characters${/[\u0900-\u097f]/.test($("#lyrics").value) ? " · Hindi is sent in Latin letters: it sings that far better" : ""}` : store.engine === "ace" ? "any language" : "English / Mandarin best"}`;
  $("#lyricsHint").classList.toggle("bad", over > 0);
}
$("#lyrics").addEventListener("input", renderSyll);
$("#lyrics").addEventListener("scroll", () => ($("#syll").scrollTop = $("#lyrics").scrollTop));
new ResizeObserver(() => ($("#syll").style.height = $("#lyrics").offsetHeight + "px")).observe($("#lyrics"));

// ---- seed
function renderSeed() {
  $("#seedDice").classList.toggle("on", !!store.random); $("#seedDice").setAttribute("aria-pressed", !!store.random);
  $("#seed").placeholder = store.random ? "random each time" : "seed";
  $("#seed").disabled = !!store.random;
  if (store.random) $("#seed").value = "";
}
$("#seedDice").onclick = () => { store.random = !store.random; save(); renderSeed(); };
$("#seedLast").onclick = () => { if (S.lastSeed == null) return toast("Select a song first"); store.random = false; renderSeed(); $("#seed").value = S.lastSeed; store.seed = S.lastSeed; save(); };
renderSeed();

// ---- ACE-specific
const engineLangs = () => ((S.caps && S.caps.languages) || {})[store.engine] || {};       // {name: code}
function fillLangs(pick = store.aceLang || "") {
  const names = Object.keys(engineLangs());
  $("#aceLang").innerHTML = opt("", "Automatic") + names.map(n => opt(n, n[0].toUpperCase() + n.slice(1))).join("");
  $("#aceLang").value = names.includes(pick) ? pick : "";
}
$("#aceLang").onchange = () => { store.aceLang = $("#aceLang").value; save(); };
$("#style").addEventListener("input", () => store.engine === "flash" && renderSyll());   // the character limit counts the style too
$("#aceDur").value = store.aceDur;
const aceDurLabel = () => ($("#aceDurVal").textContent = fmt(Number($("#aceDur").value)));
$("#aceDur").oninput = () => { store.aceDur = $("#aceDur").value; save(); aceDurLabel(); updateEstimate(); };
aceDurLabel();
S.ref = store.ref || null;
function renderRef() { $("#refName").innerHTML = S.ref ? `<span class="ms">audio_file</span>${esc(S.ref.name)}<button class="icon-btn small" id="refClear" aria-label="Remove reference"><span class="ms">close</span></button>` : ""; }
async function uploadFile(f, headers = {}) {
  const r = await fetch("/api/upload", { method: "POST", headers: Object.assign({ "X-Filename": f.name }, headers), body: f });
  const j = await r.json().catch(() => ({})); if (!r.ok || j.error) throw new Error(j.error || r.statusText); return j;
}
async function setRef(f) {
  $("#refName").textContent = "Uploading " + f.name + "…";
  try { const j = await uploadFile(f); S.ref = { upload: j.upload, name: f.name }; store.ref = S.ref; save(); toast("Reference ready — timbre & style, not a voice clone"); }
  catch (e) { toast("Upload failed: " + e.message); }
  renderRef();
}
dropZone($("#refDrop"), setRef);
$("#refFile").onchange = e => { const f = e.target.files[0]; if (f) setRef(f); };
$("#refName").onclick = e => { if (e.target.closest("#refClear")) { S.ref = null; store.ref = null; save(); renderRef(); } };
renderRef();
function dropZone(el, fn) {
  ["dragenter", "dragover"].forEach(ev => el.addEventListener(ev, e => { e.preventDefault(); el.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => el.addEventListener(ev, e => { e.preventDefault(); el.classList.remove("over"); }));
  el.addEventListener("drop", e => { const f = e.dataTransfer.files[0]; if (f) fn(f); });
}

// ---- advanced
const advBool = ["lengthGuard", "autoCheck", "autoFix", "flashCheck"];
$("#flashGpu").checked = !!store.flashGpu; $("#flashGpu").onchange = () => { store.flashGpu = $("#flashGpu").checked; save(); updateEstimate(); };
advBool.forEach(k => { $("#" + k).checked = store[k] !== false; $("#" + k).onchange = () => { store[k] = $("#" + k).checked; save(); }; });
$("#followWords").checked = Number($("#guidance").value) === 1.2;
$("#followWords").onchange = () => { $("#guidance").value = $("#followWords").checked ? "1.2" : ""; store.guidance = $("#guidance").value; save(); };
$("#guidance").addEventListener("input", () => ($("#followWords").checked = Number($("#guidance").value) === 1.2));
function winLabel(id, def) { const v = Number($("#" + id).value); $("#" + id + "Val").textContent = v ? `${v} frames · ${(v / FPS).toFixed(1)} s` : `engine default${def ? " (" + def + ")" : ""}`; }
[["semWin", 50], ["abcWin", 0]].forEach(([k, d]) => { $("#" + k).value = store[k] || 0; winLabel(k, d); $("#" + k).oninput = () => { store[k] = $("#" + k).value; save(); winLabel(k, d); }; });
["arLoraScale", "narLoraScale", "aceLoraScale", "flashLoraScale"].forEach(k => { $("#" + k).value = store[k] || 1; const l = () => ($("#" + k + "Val").textContent = Number($("#" + k).value).toFixed(2)); l(); $("#" + k).oninput = () => { store[k] = $("#" + k).value; save(); l(); }; });
["arLora", "narLora", "aceLora", "flashLora"].forEach(k => ($("#" + k).onchange = () => { store[k] = $("#" + k).value; save(); }));
$("#resetAdv").onclick = () => {
  ADV.forEach(k => { $("#" + k).value = ""; store[k] = ""; });
  ["semWin", "abcWin"].forEach(k => { $("#" + k).value = 0; store[k] = "0"; winLabel(k, k === "semWin" ? 50 : 0); });
  advBool.forEach(k => { $("#" + k).checked = true; store[k] = true; });
  $("#followWords").checked = false; $("#flashGpu").checked = store.flashGpu = false; save(); updateEstimate();
};
$("#loraFile").onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  toast("Uploading adapter " + f.name + "…");
  try { const j = await uploadFile(f, { "X-Kind": "lora" }); if (S.caps) S.caps.loras = j.loras; fillLoras(); toast("Adapter added: " + j.lora); }
  catch (err) { toast("Adapter upload failed: " + err.message); }
  e.target.value = "";
};
function fillLoras() {
  const list = (S.caps && S.caps.loras) || [];
  ["arLora", "narLora", "aceLora", "flashLora"].forEach(k => {
    const sel = $("#" + k);
    sel.innerHTML = opt("", list.length ? "None" : "None — add one below") + list.map(l => opt(l.name, `${l.name}${l.mb ? " · " + l.mb + " MB" : ""}`)).join("");
    sel.value = list.some(l => l.name === store[k]) ? store[k] : "";
  });
}

// ---- params, estimate, submit
function sampling() {
  const o = {};
  ["abc_temperature", "abc_top_p", "abc_top_k", "semantic_temperature", "semantic_top_p", "semantic_top_k", "semantic_repetition_penalty"].forEach(k => { const v = $("#" + k).value; if (v !== "") o[k] = Number(v); });
  const ms = $("#min_seconds").value; if (ms !== "") o.semantic_min_tokens = Math.round(Number(ms) * FPS);
  const sw = Number($("#semWin").value), aw = Number($("#abcWin").value);
  if (sw) o.semantic_penalty_window = sw; if (aw) o.abc_penalty_window = aw;
  return o;
}
// tempo / key / language / metre as written in the style line (the builder may be out of sync with a preset or hand edits)
function styleFacts(style) {
  const f = {}, t = style || "";
  const bpm = t.match(/\b(\d{2,3})\s*BPM\b/i); if (bpm) f.bpm = Number(bpm[1]);
  const key = t.match(/\b([A-G][#b♯♭]?)\s+(major|minor|dorian|phrygian|lydian|mixolydian|aeolian|locrian)\b/i); if (key) f.key = `${key[1]} ${key[2].toLowerCase()}`;
  const first = t.split(",")[0].trim().toLowerCase(), lang = LANGUAGES.find(l => l.toLowerCase() === first); if (lang) f.language = lang.toLowerCase();
  const metre = t.match(/\b(\d{1,2})\/(\d{1,2})\s*(time|metre|meter)?\b/); if (metre) f.metre = `${metre[1]}/${metre[2]}`;
  return f;
}
const curProject = () => (store.project && store.project !== "-" ? store.project : undefined);
function baseParams() {
  const p = {
    style: $("#style").value.trim(), lyrics: $("#lyrics").value, cot: store.cot,
    seed: store.random ? -1 : Number($("#seed").value || -1), steps: Number(store.qual),
    max_seconds: Number(store.len) || null, guidance: $("#guidance").value === "" ? null : Number($("#guidance").value),
    sampling: sampling(), model: $("#modelSel").value || "q8_0", vae: $("#vaeSel").value || "f16",
    length_guard: $("#lengthGuard").checked, auto_check: $("#autoCheck").checked, autofix: $("#autoFix").checked, project: curProject(),
  };
  const f = styleFacts(p.style); if (f.bpm) p.bpm = f.bpm; if (f.key) p.key = f.key; if (f.language) p.language = f.language;
  if ($("#arLora").value) { p.ar_lora = $("#arLora").value; p.ar_lora_scale = Number($("#arLoraScale").value); }
  if ($("#narLora").value) { p.nar_lora = $("#narLora").value; p.nar_lora_scale = Number($("#narLoraScale").value); }
  return p;
}
function aceParams() {
  const p = { route: "text2music", style: $("#style").value.trim(), lyrics: $("#lyrics").value, language: $("#aceLang").value,
    max_seconds: Number($("#aceDur").value), seed: store.random ? -1 : Number($("#seed").value || -1), negative: $("#aceNeg").value.trim() || undefined,
    reference: S.ref ? S.ref.upload : undefined, project: curProject() };
  const f = styleFacts(p.style); if (f.bpm) p.bpm = f.bpm; if (f.key) p.keyscale = f.key; if (f.metre) p.timesignature = f.metre.split("/")[0];
  if ($("#aceLora").value) { p.ace_lora = $("#aceLora").value; p.ace_lora_scale = Number($("#aceLoraScale").value); }
  return p;
}
// the engine cuts description + lyrics at this size without a word, so the UI counts and the server refuses
const flashLimit = () => (S.caps && S.caps.flash_text_limit) || 4096;
const flashChars = () => $("#style").value.trim().length + $("#lyrics").value.split("\n").map(l => l.trim()).join("\n").length + 23;
function flashParams() {
  const p = { style: $("#style").value.trim(), lyrics: $("#lyrics").value, language: $("#aceLang").value, max_seconds: Number($("#aceDur").value),
    seed: store.random ? -1 : Number($("#seed").value || -1), score: store.cot !== "off", loop_depth: Number(store.flashDepth) || 2,
    flash_model: $("#flashModel").value || undefined, decoder: $("#flashGpu").checked ? "gpu" : undefined, auto_check: $("#flashCheck").checked, project: curProject() };
  const f = styleFacts(p.style); if (f.bpm) p.bpm = f.bpm; if (f.key) p.key = f.key;
  if ($("#flashLora").value) { p.flash_lora = $("#flashLora").value; p.flash_lora_scale = Number($("#flashLoraScale").value); }
  return p;
}
function flashSecs(p, abc) {
  const r = (S.caps && S.caps.rates) || {}, s = p.max_seconds || 60, pass = { 1: .8, 2: 1, 3: 1.25 }[p.loop_depth || 2];
  return (r.flash_load_s || 14) + (p.score && !abc ? (r.flash_abc_s || 12) * Math.max(.5, s / 60) : 0) + s * FPS / (r.flash_tps || 85) * pass
    + s * (p.decoder === "gpu" ? r.flash_gpu_s || .9 : r.flash_ane_s || .38);
}
function songLength(lyrics, maxS, abc) {
  let est = abc ? scoreLength(abc) : 0;
  if (!est) {
    const lines = (lyrics || "").split("\n").map(l => l.trim()).filter(Boolean);
    const words = lines.filter(l => !l.startsWith("[")).length, tags = lines.length - words;
    est = 10 + words * 4.2 + tags * 5;
  }
  est = Math.max(30, Math.min(330, est));
  return maxS ? Math.min(est, maxS) : est;
}
function estimateSecs(p, abc, renderOnly) {
  const r = (S.caps && S.caps.rates) || { load_s: 7, abc_tps: 50, sem_tps: 50, nar_ms_frame_step: 1.3, nar_fixed_s: 2.5, vae_ms_frame: 2.3 };
  const secs = songLength(p.lyrics, p.max_seconds, abc), frames = secs * FPS;
  const lines = (p.lyrics || "").split("\n").filter(l => l.trim()).length;
  let t = r.load_s + r.nar_fixed_s + frames * (p.steps || 8) * r.nar_ms_frame_step / 1000 + frames * r.vae_ms_frame / 1000 + 2;
  if (!renderOnly) t += frames / r.sem_tps;
  if (p.cot !== "off" && !abc) t += ((r.abc_tok_base || 240) + (r.abc_tok_line || 45) * lines) / r.abc_tps;
  return { secs, t };
}
function updateEstimate() {
  const el = $("#estimate"); if (!el) return;
  const ace = store.engine === "ace", n = Number(store.takes) || 1;
  const ahead = S.jobs.filter(j => j.status === "running" || j.status === "queued").length;
  const tail = `${n > 1 ? ` (${n} takes)` : ""}${ahead ? ` · ${ahead} ahead in queue` : ""}`;
  if (ace) { const d = Number($("#aceDur").value) || 60; el.textContent = `ACE-Step · ${fmt(d)} audio · ~${fmt((16 + d) * n)} to render${tail}`; return; }
  if (store.engine === "flash") { const p = flashParams(); el.textContent = `ACE Flash · ${fmt(p.max_seconds)} audio · ~${fmt(flashSecs(p) * n)} to render${tail}`; return; }
  const p = baseParams(); if (!p.lyrics.trim() && !p.style) { el.textContent = ""; return; }
  const { secs, t } = estimateSecs(p);
  el.textContent = `YuE2 · ≈ ${fmt(secs)} song · ~${fmt(t * n)} to render${tail}`;
}
$("#createBtn").onclick = () => {
  if (store.engine === "ace") {
    if (!(S.caps && S.caps.tools.ace)) return toast("ACE-Step is not installed (models/ACE-Step1.5-GGUF)");
    const p = aceParams(); if (!p.style) return toast("Add a style / caption");
    return submit("ace", p, "ACE · " + titleOf(p));
  }
  if (store.engine === "flash") {
    const p = flashParams(); if (!p.style) return toast("Add a style: ACE Flash needs a description");
    return submit("flash", Object.assign(p, { mode: "create" }), titleOf(p));
  }
  const p = baseParams();
  if (!p.lyrics.trim() && !p.style) return toast("Add a style and lyrics first");
  if (!p.style) return toast("Add a style prompt");
  submit("song", Object.assign(p, { mode: "create" }), titleOf(p));
};
$("#planBtn").onclick = () => {
  if (store.engine === "flash") {
    const p = flashParams(); if (!p.style) return toast("Add a style prompt");
    return submit("flash", Object.assign(p, { mode: "plan", score_only: true }), "Score · " + titleOf(p), 1);
  }
  const p = baseParams(); if (!p.style) return toast("Add a style prompt");
  if (p.cot === "off") p.cot = "full";
  submit("plan", Object.assign(p, { mode: "plan" }), "Score · " + titleOf(p));
};
function loadIntoCreate(m, withSeed) {
  const eng = engineOf(m), ace = eng !== "yue2", secs = eng === "flash" ? m.max_seconds : m.duration;
  if (ace && secs) store.aceDur = Math.round(secs / 5) * 5;
  store.engine = eng; setEngine(eng); applyEngine(eng);
  store.bLink = false;
  if (m.bpm) B.bpm = Number(m.bpm) || B.bpm;
  const k = String(m.key || m.keyscale || "").match(/^([A-G][#b]?)\s*(m(?:in(?:or)?)?|maj(?:or)?|major|minor)?$/i);
  if (k) { B.key = k[1]; B.mode = /^m(in)?/i.test(k[2] || "") && !/maj/i.test(k[2] || "") ? "minor" : "major"; }
  syncBuilderUI(); save();
  $("#style").value = m.style || ""; $("#lyrics").value = m.lyrics || ""; $("#preset").value = "";
  if (eng !== "ace") { store.cot = m.cot === "ace" ? "full" : (m.cot || "full"); setCot(store.cot); $("#cotHint").textContent = COT_HINT[store.cot]; }
  if (eng === "flash") { store.flashDepth = String(m.loop_depth || 2); setDepth(store.flashDepth); }
  if (ace) fillLangs(Object.keys(engineLangs()).find(n => n === m.language || engineLangs()[n] === m.language) || "");
  if (withSeed) { store.random = false; $("#seed").value = m.seed; store.seed = m.seed; renderSeed(); if (!ace) { store.qual = String(m.steps || 8); seg("#qualSeg", "qual", updateEstimate); } }
  ["style", "lyrics"].forEach(k => { store[k] = $("#" + k).value; $("#" + k).dispatchEvent(new Event("input")); });
  save();
}

// ================================================================== capabilities → controls
function capsChanged() {
  const c = S.caps;
  const fill = (sel, list, key) => { if (!list || !list.length) return; sel.innerHTML = list.map(m => `<option value="${m.key}" ${m.available ? "" : "disabled"}>${esc(m.label)}${m.available ? "" : " — not downloaded"}</option>`).join(""); sel.value = store[key] && list.find(m => m.key === store[key] && m.available) ? store[key] : list[0].key; sel.onchange = () => { store[key] = sel.value; save(); renderEngine(); }; };
  if (c) { fill($("#modelSel"), c.models, "model"); fill($("#vaeSel"), c.vaes, "vae"); }
  const tools = (c && c.tools) || {};
  if (c) { fill($("#flashModel"), c.flash_models, "flashModel"); fillLangs(); }
  const need = { ace: "Run ./download_models.sh ace", flash: c && (c.flash_models || []).some(m => m.available) ? "Needs a newer engine: run ./install_engine.sh" : "Run ./download_models.sh flash" };
  for (const k in need) { const b = $(`#engineSeg button[data-v=${k}]`); b.disabled = !tools[k]; b.title = tools[k] ? "" : need[k]; }
  $("#coverEngSeg button[data-v=flash]").disabled = !tools.flash; $("#coverEngSeg button[data-v=flash]").title = tools.flash ? "" : need.flash;
  if (c && store.coverEng === "flash" && !tools.flash) { store.coverEng = "yue2"; setCoverEng("yue2"); }
  if (c && store.engine !== "yue2" && !tools[store.engine]) { store.engine = "yue2"; setEngine("yue2"); applyEngine("yue2"); }
  $("#transcribeBtn").title = tools.sheetsage2 ? "" : "Run ./download_models.sh cover";
  $("#coverLyr").disabled = !tools.asr; $("#coverSep").disabled = !tools.separator;
  $("#agentHint").textContent = c && c.agent ? "uses Claude Code on this Mac" : "Claude Code not found — use the manual prompt";
  fillLoras(); renderPresets(); fillExportFormats();
  $("#relVerified").textContent = (c && c.licenses_verified) || "—";
  if (S.cur) renderRegion();
}

// ================================================================== SCORE
function scoreLength(abc) {          // songstudio.score_length(): bars written, less the rests before the first chord
  let bar = 1, whole = 2, unit = 1 / 16, secs = 0, lead = null, vocal = false;
  const frac = s => { const [a, b] = s.trim().split("/").map(Number); return b ? a / b : a; };
  for (const raw of (abc || "").split("\n")) {
    const line = raw.trim();
    if (line.startsWith("M:")) bar = frac(line.slice(2)) || bar;
    else if (line.startsWith("L:")) unit = frac(line.slice(2)) || unit;
    else if (line.startsWith("Q:")) { const [u, t] = line.slice(2).split("="); whole = 60 / (Number(t) * frac(u)) || whole; }
    else if (line.startsWith("V:")) vocal = line.replace(/\s/g, "").startsWith("V:Vocal");
    else if (vocal && line.includes("|") && !/^(w:|%)/.test(line)) for (const text of line.split("|").slice(0, -1)) {
      const rest = text.trim().match(/^Z(\d*)$/);
      if (lead == null && text.includes('"')) {
        lead = secs;
        for (const [, num, div] of text.slice(0, text.indexOf('"')).matchAll(/[_^=]*[A-Ga-gz][,']*(\d*)(\/?\d*)/g))
          lead += Number(num || 1) / (div ? Number(div.slice(1) || 2) : 1) * unit * whole;
      }
      secs += (rest ? Number(rest[1] || 1) : 1) * bar * whole;
    }
  }
  return secs ? Math.max(0, secs - (lead ?? 35 / FPS)) : 0;
}
function loadScore(abc, song) {
  S.score = { source: song ? song.id : null, original: abc || "", seed: song ? song.seed : null, title: song ? song.title : null };
  $("#abc").value = abc || "";
  $("#scoreSource").innerHTML = song ? `Score from <b>${esc(song.title)}</b> (${esc(KIND[song.kind] || song.kind)}, seed ${song.seed}) — style &amp; lyrics loaded into Create.` : "Pasted / custom score.";
  if (song) { store.scoreCot = song.cot === "melody" ? "melody" : "full"; seg("#scoreCotSeg", "scoreCot"); }
  $("#checkOut").innerHTML = "";
  renderSheet();
}
let sheetTimer;
$("#abc").addEventListener("input", () => { clearTimeout(sheetTimer); sheetTimer = setTimeout(renderSheet, 350); });
function renderSheet() {
  const abc = $("#abc").value;
  const len = scoreLength(abc), secs = (abc.match(/^% .+$/gm) || []).length;
  $("#abcInfo").textContent = abc.trim() ? `${len ? "≈ " + fmt(len) : ""}${secs ? " · " + secs + " sections" : ""}` : "";
  if (!window.ABCJS || !$("#pane-score").classList.contains("active")) return;
  if (!abc.trim()) { S.visual = null; $("#sheet").innerHTML = '<div class="empty-sheet">The sheet music appears here.</div>'; $("#sheetErr").textContent = ""; return; }
  try {
    $("#sheet").innerHTML = '<div id="sheetInner"></div>';
    const vis = ABCJS.renderAbc("sheetInner", abc, { responsive: "resize", add_classes: true, scale: S.scoreScale, staffwidth: 640, wrap: { minSpacing: 1.6, maxSpacing: 2.6, preferredMeasuresPerLine: 3 } });
    S.visual = vis[0];
    const warn = vis[0] && vis[0].warnings; $("#sheetErr").textContent = warn && warn.length ? warn.length + " notation warning(s) — the engine may still accept it" : "";
  } catch (e) { $("#sheetErr").textContent = "Could not draw: " + e.message; }
}
function renderSongSheet() {
  if (!window.ABCJS || !S.cur) return;
  if (!S.cur.abc) { $("#songSheet").innerHTML = `<div class="empty-sheet">${engineOf(S.cur) === "ace" ? "ACE-Step songs have no score." : "This song was made without a score (Direct)."}</div>`; return; }
  $("#songSheet").innerHTML = '<div id="songSheetInner"></div>';
  ABCJS.renderAbc("songSheetInner", S.cur.abc, { responsive: "resize", add_classes: true, wrap: { minSpacing: 1.6, maxSpacing: 2.6, preferredMeasuresPerLine: 4 }, staffwidth: 900 });
}
$$(".subtab").forEach(t => (t.onclick = () => {
  $$(".subtab").forEach(x => { x.classList.toggle("active", x === t); x.setAttribute("aria-selected", x === t); });
  $$(".subpane").forEach(p => p.classList.toggle("active", p.id === "sub-" + t.dataset.sub));
  if (t.dataset.sub === "sheet") renderSongSheet();
}));
$("#zoomIn").onclick = () => { S.scoreScale = Math.min(1.6, S.scoreScale + .15); renderSheet(); };
$("#zoomOut").onclick = () => { S.scoreScale = Math.max(.6, S.scoreScale - .15); renderSheet(); };
// plays a score with plain oscillators (a sound library would have to come from the internet); notes are scheduled 2 s ahead
function playScore(visual, onEnd) {
  const ctx = audioCtx(), out = ctx.createGain(), meter = visual.getMeterFraction(), t0 = ctx.currentTime + 0.1;
  const whole = visual.millisecondsPerMeasure() / 1000 / (meter.num / meter.den);
  const notes = visual.setUpAudio({}).tracks.flat().filter(n => n.cmd === "note").sort((a, b) => a.start - b.start);
  let next = 0, end = t0, timer = 0;
  out.connect(ctx.destination);
  const stop = () => { clearInterval(timer); out.disconnect(); onEnd(); };
  const tick = () => {
    for (; next < notes.length && t0 + notes[next].start * whole < ctx.currentTime + 2; next++) {
      const n = notes[next], at = t0 + n.start * whole, off = at + Math.max(0.05, n.duration * whole), o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "triangle"; o.frequency.value = 440 * 2 ** ((n.pitch - 69) / 12);
      g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(n.volume / 500, at + 0.01); g.gain.setTargetAtTime(n.volume / 900, at + 0.01, 0.15); g.gain.setTargetAtTime(0, off, 0.03);
      o.connect(g).connect(out); o.start(at); o.stop(off + 0.2); end = Math.max(end, off + 0.2);
    }
    if (next === notes.length && ctx.currentTime > end) stop();
  };
  timer = setInterval(tick, 500); tick();
  return { stop };
}
$("#playMelody").onclick = () => {
  if (S.synth) return S.synth.stop();
  if (!S.visual) return toast("Nothing to play");
  const btn = $("#playMelody");
  S.synth = playScore(S.visual, () => { S.synth = null; btn.innerHTML = '<span class="ms">play_arrow</span>Play melody'; });
  btn.innerHTML = '<span class="ms">stop</span>Stop';
};
const stripChords = abc => abc.split("\n").map(l => (/^[A-Za-z]:/.test(l) || l.startsWith("%")) ? l : l.replace(/"[^"]*"/g, "")).join("\n");
$("#stripChords").onclick = () => { $("#abc").value = stripChords($("#abc").value); store.scoreCot = "melody"; seg("#scoreCotSeg", "scoreCot"); renderSheet(); toast("Chords removed — rendering as melody only"); };
$("#resetAbc").onclick = () => { if (S.score.original) { $("#abc").value = S.score.original; renderSheet(); } };
$("#copyAbc").onclick = () => { navigator.clipboard.writeText($("#abc").value).then(() => toast("Score copied"), () => toast("Copy blocked by the browser")); };
const downloadBlob = (data, name, type) => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([data], { type })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 4000); };
$("#dlAbc").onclick = () => downloadBlob($("#abc").value, (S.score.title || "score").replace(/\W+/g, "-") + ".abc", "text/plain");
$("#midiBtn").onclick = async () => {
  const abc = $("#abc").value.trim(); if (!abc) return toast("No score to export");
  const sid = S.score.source || (S.cur && S.cur.has_score ? S.cur.id : null);
  if (sid && abc === (S.score.source ? S.score.original : (S.cur.abc || "")).trim()) {
    try { const r = await act(`/api/songs/${sid}/score-midi`, {}); location.assign(`/files/songs/${sid}/score.mid?download=1`); toast(`MIDI exported. The song's audio starts ${r.lead} s into it.`); return; }
    catch (e) { toast("MIDI export: " + e.message + " — using the browser converter"); }
  }
  try {
    const midi = ABCJS.synth.getMidiFile(abc, { midiOutputType: "binary" });
    downloadBlob(midi[0] || midi, (S.score.title || "score").replace(/\W+/g, "-") + ".mid", "audio/midi");
    toast(sid ? "Edited score exported in the browser (not saved to the song)" : "MIDI exported in the browser");
  } catch (e) { toast("MIDI export failed: " + e.message); }
};
$("#toAgent").onclick = () => tab("agent");
$("#goCreate").onclick = e => { e.preventDefault(); tab("create"); };
$("#checkBtn").onclick = async () => {
  const abc = $("#abc").value.trim(); if (!abc) return toast("Load or paste a score first");
  const out = $("#checkOut"); out.innerHTML = '<span class="small">Checking…</span>';
  try {
    const r = await post("/api/score-check", { abc, lyrics: $("#lyrics").value, style: $("#style").value, bpm: styleFacts($("#style").value).bpm || null, key: styleFacts($("#style").value).key || null });
    const icon = l => l === "bad" ? "cancel" : l === "warn" ? "error" : "check_circle";
    out.innerHTML = (r.issues.length ? r.issues.map(i => `<div class="issue ${i.level}"><span class="ms">${icon(i.level)}</span><span>${esc(i.msg)}</span></div>`).join("")
      : `<div class="issue ok"><span class="ms">check_circle</span><span>Looks good for YuE2.</span></div>`) +
      `<div class="facts">${r.length ? "≈ " + fmt(r.length) + " · " : ""}key ${esc(r.key || "?")} · tempo ${esc(r.tempo || "?")} · sections: ${esc((r.sections || []).join(", ") || "none")}</div>`;
  } catch (e) { out.innerHTML = `<div class="issue bad"><span class="ms">cancel</span><span>${esc(e.message)}</span></div>`; }
};
$("#renderScoreBtn").onclick = () => {
  const abc = $("#abc").value.trim(); if (!abc) return toast("No score to render");
  const flash = store.engine === "flash", p = flash ? flashParams() : baseParams(); if (!p.style) { tab("create"); return toast("Add a style in Create"); }
  if (flash) p.max_seconds = Math.min(600, Math.max(p.max_seconds, Math.ceil(scoreLength(abc)))); else p.cot = store.scoreCot;
  p.abc = abc; p.mode = "remake"; p.parent = S.score.source;
  if ($("#scoreKeepSeed").checked && S.score.seed != null) p.seed = S.score.seed;
  p.note = abc === S.score.original ? "rendered from score" : "edited score";
  submit(flash ? "flash" : "song", p, (S.score.title ? "Remake · " + S.score.title : titleOf(p)));
};

// ================================================================== COVER
dropZone($("#drop"), f => uploadCover(f));
$("#coverFile").onchange = e => { const f = e.target.files[0]; if (f) uploadCover(f); };
async function uploadCover(f) {
  $("#coverName").textContent = "Uploading " + f.name + "…"; $("#coverSrc").hidden = false;
  try { const j = await uploadFile(f); S.cover = { upload: j.upload, name: f.name.replace(/\.\w+$/, "") }; showCoverSrc(URL.createObjectURL(f)); }
  catch (e) { toast("Upload failed: " + e.message); }
}
async function fetchCover() {
  const url = $("#coverUrl").value.trim(); if (!url) return toast("Paste a link first");
  const btn = $("#fetchBtn"); btn.disabled = true; btn.innerHTML = '<span class="ms">hourglass_top</span>Fetching…';
  $("#coverSrc").hidden = false; $("#coverName").textContent = "Downloading audio…";
  try {
    const j = await post("/api/fetch-url", { url });
    const clean = (j.name || "YouTube audio").replace(/#\S+/g, "").split(/\s[-|–—]\s|\s\(|\[/)[0].trim().slice(0, 48) || "YouTube audio";
    S.cover = { upload: j.upload, name: clean, url, yt: true };
    showCoverSrc("/files/uploads/" + encodeURIComponent(j.upload));
    toast(`Fetched “${S.cover.name}”${j.duration ? " · " + fmt(j.duration) : ""} — personal use only. Now Transcribe or Describe.`, null, null, { icon: "gpp_maybe", ms: 7000 });
  } catch (e) { $("#coverName").textContent = ""; $("#coverSrc").hidden = true; toast("Fetch failed: " + e.message); }
  btn.disabled = false; btn.innerHTML = '<span class="ms">download</span>Fetch';
}
$("#fetchBtn").onclick = fetchCover;
$("#coverUrl").addEventListener("keydown", e => { if (e.key === "Enter") fetchCover(); });
function showCoverSrc(url) {
  URL.revokeObjectURL($("#coverAudio").src);
  $("#coverSrc").hidden = false; $("#coverName").textContent = S.cover.name + (S.cover.yt ? " · YouTube" : S.cover.song ? " · from library" : ""); $("#coverAudio").src = url;
  $("#transcribeBtn").disabled = !(S.caps && S.caps.tools.sheetsage2);
  $("#describeBtn").disabled = false;
  $("#coverResults").hidden = true; $("#describeOut").hidden = true; updateCoverBtn();
}
$("#transcribeBtn").onclick = () => {
  if (!S.cover.upload && !S.cover.song) return toast("Add a song first");
  submit("transcribe", { upload: S.cover.upload, song: S.cover.song, separate: $("#coverSep").checked, lyrics: $("#coverLyr").checked }, "Transcribe · " + S.cover.name);
  $("#transcribeBtn").disabled = true; setTimeout(() => ($("#transcribeBtn").disabled = false), 3000);
};
function applyTranscript(t) {
  $("#coverAbc").value = t.abc || ""; $("#coverLyrics").value = t.lyrics || "";
  S.cover.asr = !!(t.lyrics_raw || t.lyrics) && $("#coverLyr").checked;
  if (!S.cover.upload && t.upload) S.cover.upload = t.upload;
  $("#coverResults").hidden = false; updateCoverBtn();
  tab("cover"); toast(t.lead_swapped ? "Instrumental source — the lead instrument's melody becomes the sung line. Add lyrics, pick a style, Make cover" : "Transcribed — check the lyrics, pick a style, then Make cover", null, null, { icon: "graphic_eq", ms: 7000 });
}
function updateCoverBtn() {
  const c2 = typeof cover2On === "function" && cover2On(), btn = $("#coverBtn"), style = $("#coverStyle").value.trim();
  if (c2) { const ly = $("#c2Lyrics"); if (ly && document.activeElement !== ly && ly.value !== $("#coverLyrics").value) ly.value = $("#coverLyrics").value; }
  $("#coverEngField").hidden = c2;
  btn.disabled = c2 ? !((S.cover.upload || S.cover.song) && style && $("#coverLyrics").value.trim()) : !($("#coverAbc").value.trim() && style);
  btn.title = !btn.disabled ? "" : c2 ? "Needs a source song, lyrics and a style" : "Needs the transcribed melody and a style";
  const label = c2 ? "Make cover (second engine)" : "Make cover";
  if (btn.dataset.label !== label) { btn.dataset.label = label; btn.innerHTML = `<span class="ms">play_arrow</span>${label}`; }
}
["coverAbc", "coverStyle"].forEach(k => $("#" + k).addEventListener("input", updateCoverBtn));
$("#coverFromBuilder").onclick = () => { $("#coverStyle").value = $("#style").value; $("#coverStyle").dispatchEvent(new Event("input")); };
$("#coverOpenScore").onclick = () => { loadScore($("#coverAbc").value, null); $("#lyrics").value = $("#coverLyrics").value; store.lyrics = $("#lyrics").value; if ($("#coverStyle").value) $("#style").value = $("#coverStyle").value; save(); store.scoreCot = "melody"; seg("#scoreCotSeg", "scoreCot"); renderSyll(); tab("score"); };
$("#coverBtn").onclick = () => {
  if (typeof cover2On === "function" && cover2On()) return cover2Go();
  const flash = store.coverEng === "flash", p = flash ? flashParams() : baseParams(), abc = $("#coverAbc").value.trim();
  if (flash) { p.max_seconds = Math.min(600, Math.max(10, Math.ceil(scoreLength(abc)) + 2)); p.language = undefined; }
  Object.assign(p, { mode: "cover", cot: "melody", abc, lyrics: $("#coverLyrics").value, style: $("#coverStyle").value.trim(),
    parent: S.cover.song || null, note: "cover of " + (S.cover.name || "a song"), source_upload: S.cover.upload || undefined, lyrics_from_asr: !!S.cover.asr });
  submit(flash ? "flash" : "song", p, "Cover · " + (S.cover.name || titleOf(p)));
};
$("#describeBtn").onclick = () => {
  if (!S.cover.upload && !S.cover.song) return toast("Add a song first");
  submit("describe", S.cover.upload ? { upload: S.cover.upload } : { song: S.cover.song }, "Describe · " + S.cover.name);
  $("#describeOut").hidden = false; $("#describeOut").innerHTML = '<span class="small">Measuring, tagging, reading tempo and key… (see the queue)</span>';
};
function applyDescribe(d) {
  S.describe = d;
  const me = d.meters || {};
  $("#describeOut").hidden = false;
  $("#describeOut").innerHTML = `<div class="facts"><span><i>tempo</i>${d.tempo ? d.tempo + " BPM" : "?"}</span><span><i>key</i>${esc(d.key || "?")}</span><span><i>metre</i>${esc(d.metre || "?")}</span><span><i>LUFS</i>${dB(me.lufs)}</span><span><i>vocal</i>${d.vocal_db != null ? dB(d.vocal_db) + " dB" : "?"}</span></div>
    <div class="chips">${(d.tags || []).slice(0, 10).map(t => `<span class="chip" title="${(t.score * 100).toFixed(0)}%">${esc(t.label)}</span>`).join("")}</div>
    <div class="style">${esc(d.style || "")}</div>
    <div class="tool-row"><button class="text-btn" id="descToCover"><span class="ms">mic</span>Use as cover style</button><button class="text-btn" id="descToCreate"><span class="ms">auto_awesome</span>Open in Create</button></div>`;
  // fill the prompt builder: tempo and key, style line (unlinked so the derived line is kept)
  if (d.tempo) B.bpm = d.tempo;
  const k = String(d.key || "").match(/^([A-G][#b]?)(m)?/);
  if (k) { B.key = k[1]; B.mode = k[2] ? "minor" : "major"; }
  store.bLink = false; syncBuilderUI(); save();
  if (d.style) { $("#style").value = d.style; store.style = d.style; save(); }
  toast("Described — style line, tempo and key are in the Create builder", "Open", () => tab("create"), { icon: "query_stats" });
  $("#descToCover").onclick = () => { $("#coverStyle").value = d.style || ""; $("#coverStyle").dispatchEvent(new Event("input")); };
  $("#descToCreate").onclick = () => tab("create");
}

// ================================================================== MIX & MASTER
function renderPresets() {
  const list = (S.caps && S.caps.presets) || [];
  if (!list.find(p => p.key === store.mPreset) && list.length) store.mPreset = list[0].key;
  $("#presetCards").innerHTML = list.map(p => `<button class="pcard ${p.key === store.mPreset ? "on" : ""}" data-k="${p.key}" role="radio" aria-checked="${p.key === store.mPreset}"><b>${esc(p.label)}</b><small>${esc(p.desc)}</small><span class="t">${p.target} LUFS</span></button>`).join("");
  const p = list.find(x => x.key === store.mPreset);
  if (store.mTarget == null && p) store.mTarget = p.target;
  $("#mTarget").value = store.mTarget != null ? store.mTarget : -14; $("#mTargetVal").textContent = Number($("#mTarget").value).toFixed(1) + " LUFS";
}
$("#presetCards").onclick = e => { const c = e.target.closest(".pcard"); if (!c) return; store.mPreset = c.dataset.k; const p = S.caps.presets.find(x => x.key === c.dataset.k); store.mTarget = p.target; save(); renderPresets(); };
$("#mTarget").oninput = () => { store.mTarget = Number($("#mTarget").value); save(); $("#mTargetVal").textContent = store.mTarget.toFixed(1) + " LUFS"; };
["mAir", "mDeharsh", "mMono"].forEach(k => { $("#" + k).checked = !!store[k]; $("#" + k).onchange = () => { store[k] = $("#" + k).checked; save(); }; });
function masterOpts() {
  const moves = []; if ($("#mAir").checked) moves.push("air"); if ($("#mDeharsh").checked) moves.push("deharsh");
  return { preset: store.mPreset, target: Number($("#mTarget").value), moves, monobass: $("#mMono").checked };
}
$("#masterBtn").onclick = () => {
  if (!S.cur || !S.cur.has_audio) return toast("Select a song with audio");
  submit("master", Object.assign({ song: S.cur.id, source: $("#mSource").value || "song.wav" }, masterOpts()), `Master (${store.mPreset}) · ${S.cur.title}`);
};
$("#audioMidiBtn").onclick = () => { if (!S.cur || !S.cur.has_audio) return toast("Select a song with audio"); submit("midi", { song: S.cur.id, source: $("#midiSource").value }, "Audio → MIDI · " + S.cur.title); };
function renderAB() {
  const box = $("#abSeg"), src = sources();
  box.innerHTML = src.length ? src.map(s => `<button data-f="${esc(s.file)}" class="${s.file === S.src.file ? "on" : ""}" role="radio" aria-checked="${s.file === S.src.file}" title="${esc(s.label)}">${esc(s.label.replace(/^Master · /, "M · "))}</button>`).join("") : `<button disabled>—</button>`;
}
$("#abSeg").onclick = e => { const b = e.target.closest("button[data-f]"); if (!b) return; const s = sources().find(x => x.file === b.dataset.f); setSource(s.file, s.label); };
function renderMeters() {
  const me = S.srcMeters, box = $("#meters");
  if (!S.cur || !S.cur.has_audio) { box.innerHTML = '<span class="small">No audio selected.</span>'; return; }
  if (!me) { box.innerHTML = `<div class="mhead"><b>Meters · ${esc(S.src.label)}</b></div><span class="small">${S.src.file === "song.m4a" ? "Measuring…" : "No meters for this source — master it to measure."}</span>`; return; }
  const c = (l, v, u, cls) => `<div class="mcell ${cls || ""}"><i>${l}</i><b>${v}<small>${u || ""}</small></b></div>`;
  const tp = me.true_peak, plr = me.plr;
  const bands = me.bands || [], names = me.band_names || [];
  const bmax = Math.max(...bands.filter(x => x != null)), bmin = Math.min(...bands.filter(x => x != null));
  const toneMsg = { air: "Top end is dull for the balance — try <b>Air</b>.", deharsh: "Presence region is harsh — try <b>De-harsh</b>.", none: "Tonal balance is in range." }[me.tone_hint] || "";
  box.innerHTML = `<div class="mhead"><b>Meters · ${esc(S.src.label)}</b><small>EBU R128 · ${me.duration ? fmt(me.duration) : ""}</small></div>
    <div class="mgrid">${c("Integrated", dB(me.lufs), " LUFS")}${c("True peak", dB(tp), " dBTP", tp > -1 ? "hot" : "good")}${c("LRA", me.lra != null ? Number(me.lra).toFixed(1) : "—", " LU")}
      ${c("PLR", plr != null ? Number(plr).toFixed(1) : "—", " dB")}${c("Corr. mean", me.corr_mean != null ? Number(me.corr_mean).toFixed(2) : "—", "")}${c("Corr. min", me.corr_min != null ? Number(me.corr_min).toFixed(2) : "—", "", me.corr_min < 0 ? "hot" : "")}</div>
    ${bands.length ? `<div class="bands" role="img" aria-label="Band balance">${bands.map((b, i) => `<div class="band" title="${esc(names[i] || "")}: ${dB(b)} dB"><span class="v">${b != null ? Math.round(b) : ""}</span><div class="bar" style="height:${b == null ? 2 : Math.max(4, ((b - bmin) / Math.max(1, bmax - bmin)) * 70 + 8)}%"></div><small>${esc((names[i] || "").replace("Brilliance", "Brill."))}</small></div>`).join("")}</div>` : ""}
    ${(me.warnings || []).length ? `<ul class="mwarn">${me.warnings.map(w => `<li><span class="ms">warning</span><span>${esc(w)}</span></li>`).join("")}</ul>` : ""}
    ${toneMsg ? `<div class="tone">${toneMsg}</div>` : ""}`;
  ["mAir", "mDeharsh"].forEach(k => { const lab = $("#" + k).parentElement.querySelector("small"); lab.textContent = (k === "mAir" ? "gentle top lift" : "tame 2–5 kHz") + ((me.tone_hint === "air" && k === "mAir") || (me.tone_hint === "deharsh" && k === "mDeharsh") ? " · suggested" : ""); });
}
function renderMix() {
  const m = S.cur;
  const nStems = (S.stems.length || ((m && m.stems) || []).length);
  $("#mixSource").innerHTML = m ? `Metering and mastering <b>${esc(m.title)}</b>${nStems ? " · stems ready" : ""}` : "Select a song to meter and master it.";
  renderAB(); renderMeters(); renderPresets();
  const has = !!(m && m.has_audio);
  ["masterBtn", "audioMidiBtn"].forEach(id => ($("#" + id).disabled = !has));
  $("#mSource").innerHTML = opt("song.wav", "Original mix (song.wav)") + (m && m.remix ? opt("mix-remix.wav", "Stem remix (mix-remix.wav)") : "");
  if (typeof mixerRender === "function") mixerRender();
  $("#midiSource").innerHTML = opt("song.wav", "Whole mix") + ((m && m.stems) || S.stems || []).map(s => opt(s.file, "Stem · " + s.name)).join("");
  const base = m ? `/files/songs/${m.id}/` : "";
  $("#mastersList").innerHTML = m ? (m.masters || []).slice().reverse().map(x => `<div class="frow"><span class="ms">equalizer</span><span class="nm">${esc(x.label || x.preset)} · ${x.target} LUFS${(x.moves || []).length ? " · " + x.moves.join("+") : ""}${x.monobass ? " · mono bass" : ""}${x.source === "mix-remix.wav" ? " · remix" : ""}</span><small>${ago(x.created)}</small>
    <a href="#" data-listen="${esc(x.preview || x.file)}" data-label="${esc("Master · " + (x.label || x.preset))}"><span class="ms">hearing</span>A/B</a><a href="${base + x.file}?download=1" download><span class="ms">download</span></a></div>`).join("") : "";
  $("#midiList").innerHTML = m ? (m.midis || []).map(f => `<div class="frow"><span class="ms">piano</span><span class="nm">${esc(f)}</span><a href="${base + f}?download=1" download><span class="ms">download</span>MIDI</a></div>`).join("") : "";
}
$("#mastersList").onclick = e => { const a = e.target.closest("[data-listen]"); if (a) { e.preventDefault(); setSource(a.dataset.listen, a.dataset.label); } };

// ================================================================== RELEASE
async function loadRelease() {
  const m = S.cur;
  if (!m) { $("#relSource").textContent = "Select a song."; return; }
  $("#relSource").innerHTML = `Release checklist for <b>${esc(m.title)}</b>`;
  let r = null, err;
  try { r = await api(`/api/songs/${m.id}/release`); } catch (e) { err = e; }
  if (!S.cur || S.cur.id !== m.id) return;
  S.release = r;
  if (err) { $("#relLight").innerHTML = `<span class="small">Could not load release info: ${esc(err.message)}</span>`; return; }
  renderRelease();
}
function renderRelease() {
  const m = S.cur, r = S.release; if (!m || !r) return;
  const light = (r.rights || {}).light || "amber";
  $("#relLight").innerHTML = `<div class="light ${light}"><i></i></div><div><b>${{ green: "Clear for commercial release", amber: "Release with conditions", red: "Not cleared for release" }[light] || light}</b>
    <ul>${((r.rights || {}).reasons || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul>
    <div class="models">${(r.models || []).map(x => `<div><b>${esc(x.name)}</b><span>${esc(x.license)}</span>${x.url ? `<a href="${esc(x.url)}" target="_blank" rel="noopener">licence</a>` : ""}</div>`).join("")}</div></div>`;
  $("#relVerified").textContent = r.verified || (S.caps && S.caps.licenses_verified) || "—";
  $("#relProject").value = m.project || ""; $("#relArtist").value = m.artist || ""; $("#relTags").value = (m.tags || []).join(", "); $("#relNotes").value = m.notes || "";
  const a = r.authorship || {};
  const asr = (m.rights_flags || []).some(f => /asr|lyric/i.test(f));
  $("#authGrid").innerHTML = AUTHORSHIP.map(([k, l]) => `<span>${l}</span><select data-k="${k}" aria-label="${l}">${[["", "not set"], ["human", "Human"], ["ai", "AI"], ["human+ai", "Human + AI"], ["third-party", "Third party"]].map(([v, t]) => `<option value="${v}" ${a[k] === v ? "selected" : ""}>${t}</option>`).join("")}</select>`).join("")
    + (asr ? `<small class="muted" style="grid-column:1/-1">Lyrics were transcribed from a recording (speech recognition) — they are not your own words.</small>` : "");
  $("#editLog").innerHTML = (r.edits || []).map(e => `<li><span>${new Date(e.t * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" })}</span>${esc(e.what)}</li>`).join("");
  const LBL = { classification: "Classification", short: "Short credit", youtube: "YouTube (altered / synthetic)", distributor: "Distributor note", credits: "Credits line" };
  $("#disclosures").innerHTML = Object.entries(r.disclosure || {}).map(([k, v]) => `<div class="disc"><div class="dh">${esc(LBL[k] || k)}<button class="text-btn" data-copy="${esc(v)}" aria-label="Copy ${esc(LBL[k] || k)}"><span class="ms">content_copy</span>Copy</button></div><p>${esc(v)}</p></div>`).join("");
  $("#platDate").textContent = "rules checked " + (r.verified || "—");
  $("#platforms").innerHTML = (r.platforms || []).map(p => `<div class="plat"><b>${esc(p.name)}</b><span class="st ${esc(p.status)}">${esc(p.status)}</span><small>${esc(p.rule)}</small></div>`).join("");
  // export sources
  const srcs = [["song.wav", "Original mix"]].concat((m.masters || []).map(x => [x.file, "Master · " + (x.label || x.preset)]), m.remix ? [["mix-remix.wav", "Stem remix"]] : [], (m.stems || []).map(s => [s.file, "Stem · " + s.name]));
  const prev = $("#exSource").value;
  $("#exSource").innerHTML = srcs.map(([v, l]) => opt(v, l)).join("");
  $("#exSource").value = srcs.some(s => s[0] === prev) ? prev : (m.masters && m.masters.length ? m.masters[m.masters.length - 1].file : "song.wav");
  if (!$("#exArtist").value) $("#exArtist").value = m.artist || "";
  ["exportBtn", "bundleBtn"].forEach(id => ($("#" + id).disabled = !m.has_audio));
}
function fillExportFormats() { const ex = (S.caps && S.caps.exports) || []; if (ex.length) { $("#exFmt").innerHTML = ex.map(x => opt(x.key, x.label)).join(""); $("#exFmt").value = store.exFmt || ex[0].key; } }
$("#exFmt").onchange = () => { store.exFmt = $("#exFmt").value; save(); };
$("#disclosures").onclick = e => { const b = e.target.closest("[data-copy]"); if (b) navigator.clipboard.writeText(b.dataset.copy).then(() => toast("Copied"), () => toast("Copy blocked by the browser")); };
$("#relSave").onclick = async () => {
  const tags = $("#relTags").value.split(",").map(s => s.trim()).filter(Boolean);
  await saveMeta({ project: $("#relProject").value.trim() || null, artist: $("#relArtist").value.trim() || null, tags, notes: $("#relNotes").value });
  toast("Song info saved"); loadRelease();
};
$("#authSave").onclick = async () => {
  const a = {}; $$("#authGrid select").forEach(s => { if (s.value) a[s.dataset.k] = s.value; });
  await saveMeta({ authorship: a, edit: "authorship updated: " + (Object.entries(a).map(([k, v]) => k + "=" + v).join(", ") || "cleared") });
  toast("Authorship saved to the provenance record"); loadRelease();
};
$("#editAdd").onclick = async () => { const t = $("#editNote").value.trim(); if (!t) return; await saveMeta({ edit: t }); $("#editNote").value = ""; loadRelease(); };
$("#editNote").addEventListener("keydown", e => { if (e.key === "Enter") $("#editAdd").click(); });
function fileRow(r, icon, label) { return `<div class="frow"><span class="ms">${icon}</span><span class="nm">${esc(label || r.file.split("/").pop())}</span><a href="${esc(r.url)}" download><span class="ms">download</span>Download</a></div>`; }
$("#exportBtn").onclick = async () => {
  const btn = $("#exportBtn"); btn.disabled = true; btn.innerHTML = '<span class="ms">hourglass_top</span>Exporting…';
  try {
    const r = await act(`/api/songs/${S.cur.id}/export`, { fmt: $("#exFmt").value, source: $("#exSource").value, artist: $("#exArtist").value.trim() || undefined, album: $("#exAlbum").value.trim() || undefined });
    $("#exportOut").insertAdjacentHTML("afterbegin", fileRow(r, "audio_file")); toast("Exported " + r.file.split("/").pop(), "Download", () => location.assign(r.url));
  } catch (e) { toast("Export failed: " + e.message); }
  btn.disabled = false; btn.innerHTML = '<span class="ms">ios_share</span>Export';
};
$("#bundleBtn").onclick = async () => {
  const btn = $("#bundleBtn"); btn.disabled = true; btn.innerHTML = '<span class="ms">hourglass_top</span>Packing…';
  try { const r = await act(`/api/songs/${S.cur.id}/bundle`, { stems: $("#bundleStems").checked }); $("#bundleOut").innerHTML = fileRow(r, "folder_zip"); toast("Release bundle ready", "Download", () => location.assign(r.url)); }
  catch (e) { toast("Bundle failed: " + e.message); }
  btn.disabled = false; btn.innerHTML = '<span class="ms">folder_zip</span>Release bundle (zip)';
};

// ================================================================== AGENT
$("#agentChips").innerHTML = AGENT_CHIPS.map(c => `<button class="chip">${esc(c)}</button>`).join("");
$("#agentChips").onclick = e => { const c = e.target.closest(".chip"); if (c) $("#feedback").value = c.textContent; };
function agentBase() {
  if (S.cur) return { style: S.cur.style, lyrics: S.cur.lyrics, abc: S.cur.abc || "", song: S.cur };
  return { style: $("#style").value, lyrics: $("#lyrics").value, abc: $("#abc").value, song: null };
}
function agentContext() {
  const b = agentBase();
  $("#agentSource").innerHTML = b.song ? `Editing <b>${esc(b.song.title)}</b> — ${b.abc ? "style, lyrics and score" : "style and lyrics (no score)"}.` : "Editing the Create form + Score editor (no song selected).";
}
$("#agentBtn").onclick = async () => {
  const fb = $("#feedback").value.trim(); if (!fb) return toast("Describe the change");
  const b = agentBase(), btn = $("#agentBtn");
  btn.disabled = true; btn.innerHTML = '<span class="ms">hourglass_top</span>Thinking… (up to a minute)';
  try {
    const r = await post("/api/agent", { feedback: fb, style: b.style, lyrics: b.lyrics, abc: b.abc });
    if (r.ok) applyRevision(r.revision, b.song);
    else { S.agent.prompt = r.prompt; $("#agentManual").open = true; toast("Agent: " + (r.error || "no answer").slice(0, 120)); }
  } catch (e) { toast("Agent failed: " + e.message); }
  btn.disabled = false; btn.innerHTML = '<span class="ms">forum</span>Ask the agent';
};
function applyRevision(rev, song) {
  S.agent.rev = rev; S.agent.song = song;
  $("#agentSummary").textContent = rev.summary || "Revision ready.";
  $("#agentStyle").value = rev.style || ""; $("#agentLyrics").value = rev.lyrics || ""; $("#agentAbc").value = rev.abc || "";
  $("#agentOut").hidden = false; $("#agentRender").disabled = false;
}
$("#agentCopy").onclick = async () => {
  const b = agentBase();
  const r = await post("/api/agent-prompt", { feedback: $("#feedback").value, style: b.style, lyrics: b.lyrics, abc: b.abc });
  navigator.clipboard.writeText(r.prompt).then(() => toast("Prompt copied"), () => toast("Copy blocked by the browser"));
};
$("#agentApplyPaste").onclick = () => {
  const t = $("#agentPaste").value, m = t.match(/\{[\s\S]*\}/);
  try { applyRevision(JSON.parse(m[0]), agentBase().song); } catch { toast("That isn't the JSON answer"); }
};
$("#agentToEditors").onclick = () => {
  $("#style").value = $("#agentStyle").value; $("#lyrics").value = $("#agentLyrics").value; store.style = $("#style").value; store.lyrics = $("#lyrics").value; save(); renderSyll();
  if ($("#agentAbc").value.trim()) loadScore($("#agentAbc").value, null);
  toast("Loaded into Create and Score");
};
$("#agentRender").onclick = () => {
  const song = S.agent.song, abc = $("#agentAbc").value.trim();
  const p = song ? fromSong(song, {}) : baseParams();
  Object.assign(p, { mode: "agent", style: $("#agentStyle").value.trim(), lyrics: $("#agentLyrics").value, abc, cot: abc ? "full" : (p.cot || "full"),
    seed: $("#agentKeepSeed").checked && song ? song.seed : -1, note: (S.agent.rev && S.agent.rev.summary || "").slice(0, 160), parent: song ? song.id : null });
  submit("song", p, "Agent edit · " + (song ? song.title : titleOf(p)));
};

function songChangedPanels() {
  const m = S.cur;
  $("#midiBtn").title = m && m.has_score ? "Exact MIDI of the written score" : "Exports the editor's ABC as MIDI in the browser";
}
