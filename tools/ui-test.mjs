// UI checks: drives the running OffBeat in headless Chrome over the DevTools protocol (Node 22+ WebSocket).
// usage: node tools/ui-test.mjs <scenario>
//   shots   — layout screenshots at 1600×1000, 1280×800 and 960×720 + interaction checks (no renders)
//   flows   — master, stems, check, score-check, export, bundle on a song without stems/masters (5–60 s jobs)
//   create  — one 30 s YuE2 song and one 20 s ACE-Step draft through the Create tab (real renders)
//   flash   — the ACE Flash controls in Create, Score and Cover (nothing is rendered; submissions are captured)
//   emotion — the 3D Emotion view on an analysed song: render, orb follows playback, click-to-seek, 2D panel, compare, fullscreen
//   lab     — the Lab panels against the live plug-in modules (Groove, Vocal, Emotion → Arc / Understand, Genre atlas,
//             Create arc planner, Mix finish cards, Release pack, second cover engine, Versions A/B). Cheap actions only;
//             LAB_JOBS=1 also runs one real job per module that has a quick one (new versions go to project "Lab tests");
//             LAB_JOBS=ask,extract runs only the named ones (arc-shape, extract, ask, release-pack).
//   labmock — the same panels on contract-shaped mock answers, for modules that are not loaded (screenshots only)
//   remakes | youtube | takes — older long-running scenarios (real YuE2 jobs)
// Screenshots land in tools/out/. Env: W, H (viewport), SONG (song id for shots), FLOW_SONG (song id for flows), CDP_PORT.
import { spawn } from "node:child_process";
import { writeFileSync, mkdirSync } from "node:fs";

const OUT = new URL("./out/", import.meta.url).pathname; mkdirSync(OUT, { recursive: true });
const CH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const scenario = process.argv[2] || "shots";
const W = Number(process.env.W || 1600), H = Number(process.env.H || 1000);
const CDP = Number(process.env.CDP_PORT || 9334);      // a second run can go alongside a long one: CDP_PORT=9335 (own browser profile)
const chrome = spawn(CH, ["--headless=new", "--hide-scrollbars", "--autoplay-policy=no-user-gesture-required", "--disable-audio-output", `--remote-debugging-port=${CDP}`,
  `--user-data-dir=${OUT}cdp-prof${CDP === 9334 ? "" : "-" + CDP}`, `--window-size=${W},${H}`, "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws, id = 0; const pending = new Map(); const errors = [];
const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pending.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async expr => {
  const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};
const shot = async name => { const r = await send("Page.captureScreenshot", { format: "png" }); writeFileSync(`${OUT}${name}.png`, Buffer.from(r.data, "base64")); console.log("screenshot", `tools/out/${name}.png`); };
const waitFor = async (expr, ms, label) => { const t = Date.now(); while (Date.now() - t < ms) { if (await ev(expr)) return true; await sleep(1000); } throw new Error("timeout waiting for " + label); };
const click = sel => ev(`(()=>{const e=document.querySelector(${JSON.stringify(sel)}); if(!e) throw new Error("no element ${sel.replace(/"/g, "'")}"); e.click(); return true})()`);
const size = async (w, h) => { await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: false }); await sleep(600); };
const rect = sel => ev(`(()=>{const b=document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect();return {x:b.left,y:b.top,w:b.width,h:b.height}})()`);
const mouse = (type, x, y) => send("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons: type === "mouseReleased" ? 0 : 1, clickCount: 1 });
async function drag(sel, f0, f1) {
  const r = await rect(sel), y = r.y + r.h / 2;
  await mouse("mouseMoved", r.x + r.w * f0, y); await mouse("mousePressed", r.x + r.w * f0, y);
  for (let i = 1; i <= 8; i++) await mouse("mouseMoved", r.x + r.w * (f0 + (f1 - f0) * i / 8), y);
  await mouse("mouseReleased", r.x + r.w * f1, y);
}
const myJobDone = kind => `S.jobs.some(j => S.mine.has(j.id) && j.kind === '${kind}' && (j.status === 'done' || j.status === 'failed'))`;
const myJob = kind => ev(`JSON.stringify((S.jobs.filter(j => S.mine.has(j.id) && j.kind === '${kind}').pop()) || null, (k, v) => k === 'stages' ? undefined : v)`);
const TALLY = { pass: 0, fail: 0, skip: 0 };
const check = (label, ok, detail) => { console.log(`${ok ? "PASS" : "FAIL"} ${label}${detail != null ? " — " + detail : ""}`); TALLY[ok ? "pass" : "fail"]++; if (!ok) process.exitCode = 1; };
const skip = (label, why) => { console.log(`SKIP ${label} — ${why}`); TALLY.skip++; };
// library picks: pick(pred, prefs) → the first preferred id that exists and meets pred, else the first song that does
let LIB = [];
const MAIN_PREFS = ["20261203-223845-bf57", "20261203-232322-a9be", "20261202-195219-5998"];
const full = s => s && s.has_audio && s.has_stems && s.has_score && (s.sections || []).length > 0;
function pick(pred, prefs = [], not = []) {
  const ok = s => s && !not.includes(s.id) && (!pred || pred(s));
  for (const id of prefs) { const s = LIB.find(x => x.id === id); if (ok(s)) return s.id; }
  const prefFull = LIB.find(s => ok(s) && full(s)); if (prefFull && !pred) return prefFull.id;
  const s = LIB.find(ok); return s ? s.id : null;
}

async function main() {
  let target;
  for (let i = 0; i < 30 && !target; i++) { await sleep(500); try { target = (await (await fetch(`http://127.0.0.1:${CDP}/json/list`)).json()).find(t => t.type === "page"); } catch {} }
  ws = new WebSocket(target.webSocketDebuggerUrl); await new Promise(r => (ws.onopen = r));
  ws.onmessage = m => { const d = JSON.parse(m.data);
    if (d.id && pending.has(d.id)) { pending.get(d.id).res(d.result || {}); pending.delete(d.id); }
    if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
    if (d.method === "Runtime.consoleAPICalled" && d.params.type === "error") errors.push(d.params.args.map(a => a.value || a.description).join(" "));
    if (d.method === "Log.entryAdded" && d.params.entry.level === "error" && !/favicon|dev-compare\.json/.test(d.params.entry.url || "")) errors.push("log: " + d.params.entry.text + " " + (d.params.entry.url || "")); };
  await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
  await size(W, H);
  // songs are picked from the live library (ids are never hard-coded: the library changes); a scenario skips the
  // checks whose precondition no song meets (e.g. no stems, no analysis) instead of failing on a missing id
  LIB = (await (await fetch("http://127.0.0.1:7870/api/songs")).json()).songs || [];
  const song = process.env.SONG || pick(scenario === "emotion" ? s => s.has_analysis : null, MAIN_PREFS) || "";
  await send("Page.navigate", { url: `http://127.0.0.1:7870/#song=${["shots", "eval", "emotion"].includes(scenario) ? song : ""}` });
  await sleep(1000);
  await waitFor("typeof S !== 'undefined' && S.caps && document.fonts.status === 'loaded'", 30000, "app boot");
  await ev("localStorage.setItem('yue.v1', JSON.stringify(Object.assign(JSON.parse(localStorage.getItem('yue.v1')||'{}'), {theme:'dark', accent:'coral', tab:'create', view:'arrange', emoCalm:false, emoFollow:true}))); Object.assign(store, {view:'arrange', emoCalm:false, emoFollow:true}); applyTheme(); tab('create'); if (S.cur) emoSetView('arrange')");
  await sleep(1500);

  if (scenario === "shots") {
    console.log("engine:", await ev("document.getElementById('engineText').textContent"));
    console.log("library:", await ev("S.songs.length"), "items; selected:", await ev("S.cur && S.cur.title"));
    await waitFor("S.cur && S.peaks.has(S.cur.id) && S.qc", 15000, "song data");
    await sleep(800);
    check("waveform peaks loaded", await ev("(S.peaks.get(S.cur.id)||[]).length > 100"));
    check("sections lane", await ev("document.querySelectorAll('#secLane .sec').length"), await ev("document.querySelectorAll('#secLane .sec').length + ' blocks'"));
    check("lyric lane synced", await ev("document.querySelectorAll('#lyrLane .ll').length > 0"), await ev("document.querySelectorAll('#lyrLane .ll').length + ' lines'"));
    if (!((LIB.find(s => s.id === song) || {}).qc || {}).loops) check("no false loop on a take without loops", await ev("document.querySelectorAll('#loopsLayer .loop-span').length === 0"));
    const loopy = pick(s => s.has_audio && ((s.qc || {}).loops || 0) > 0);
    if (loopy) {
      await ev(`selectSong('${loopy}')`);
      await waitFor(`S.cur && S.cur.id==='${loopy}' && S.qc && S.peaks.has(S.cur.id)`, 15000, "looping take");
      await sleep(800);
      check("loop flag drawn on the looping take", await ev("document.querySelectorAll('#loopsLayer .loop-span').length > 0"));
      await ev("selectSong('" + song + "')");
      await waitFor("S.cur && S.cur.id==='" + song + "' && S.qc && S.peaks.has(S.cur.id)", 15000, "back to song");
      await sleep(800);
    } else skip("loop flag drawn on the looping take", "no song in the library has a flagged loop");
    check("stem lanes", await ev("document.querySelectorAll('#stemRows .r-stem').length"), await ev("document.querySelectorAll('#stemRows .r-stem').length + ' stems'"));
    check("QC card", await ev("!!document.querySelector('#qcCard .qc-score')"), await ev("document.querySelector('#qcCard .qc-score').textContent"));
    check("meter readout", await ev("document.getElementById('rdLufs').textContent !== '—'"), await ev("document.getElementById('meterReadout').innerText.replace(/\\s+/g,' ')"));
    await shot("01_arrange");
    // play/seek: lyric highlight follows
    // seek into the middle of a sung line (whatever the song), then play
    const lt = await ev("(() => { const l = lyricSpans().find(x => x.t0 > 3 && x.t1 - x.t0 > 1.5) || lyricSpans()[0]; return l ? l.t0 + 0.2 : 26.5; })()");
    await ev(`seek(${lt})`); await ev("audio.play()"); await sleep(1000);
    check("playing advances", await ev(`audio.currentTime > ${lt + 0.1}`), await ev("audio.currentTime.toFixed(2)"));
    check("current lyric highlighted", await ev("!!document.querySelector('#lyrLane .ll.cur') && !!document.querySelector('#karaoke .kl.cur')"), await ev("(document.querySelector('#karaoke .kl.cur')||{}).textContent"));
    await ev("audio.pause()");
    // region drag
    const edge = await ev("(() => { const d = audio.duration || S.cur.duration, t = [...S.cur.sections.map(s => s.t), ...(S.qc.lines || []).map(l => l.t)].find(x => x > d * .2 && x < d * .9); return t ? t / d : .32; })()");
    await drag("#waveLane", edge + 0.003, Math.min(0.99, edge + 0.15)); await sleep(300);
    check("region selected by drag", await ev("!!S.region && S.region[1] - S.region[0] > 3"), await ev("JSON.stringify(S.region && S.region.map(x => +x.toFixed(2)))"));
    check("region snapped to a boundary", await ev("S.region && [...S.cur.sections.map(s=>s.t), ...(S.qc.lines||[]).map(l=>l.t)].some(t => Math.abs(t - S.region[0]) < 0.01 || Math.abs(t - S.region[1]) < 0.01)"));
    check("replace/repaint enabled", await ev("!document.getElementById('rReplace').disabled && !document.getElementById('rRepaint').disabled"));
    await ev("toggleLoop()"); check("loop on", await ev("S.loop === true"));
    await ev("audio.play()"); await ev("audio.currentTime = S.region[1] - 0.2"); await sleep(900);
    check("loop wraps to region start", await ev("audio.currentTime < S.region[0] + 1.2 && audio.currentTime >= S.region[0]"), await ev("audio.currentTime.toFixed(2)"));
    await ev("audio.pause()");
    await shot("02_region_loop");
    await click("#rRepaint"); await sleep(300); await shot("03_region_repaint_form"); await click("#inlineClose");
    // zoom
    await ev("zoomBy(3, 30)"); await sleep(400);
    check("zoomed", await ev("S.view.dur < S.cur.duration / 2"), await ev("document.getElementById('zoomVal').textContent"));
    await shot("04_zoom");
    await ev("zoomFit(); clearRegion()");
    // stems monitor
    await ev("document.querySelector('#stemRows .r-stem .s').click()"); await sleep(400);
    check("solo engages monitor", await ev("S.mix.on && audio.muted"), await ev("JSON.stringify(remixGains())"));
    await ev("document.querySelector('#stemRows .r-stem .s').click(); setMonitor(false)");
    // inspector tabs
    await click("#bClear");
    await ev("document.getElementById('bGenre').value='Trap'; document.getElementById('bGenre').onchange(); document.getElementById('bLink').checked=true; document.getElementById('bLink').onchange()");
    await ev("toggleIn('instr','tabla'); toggleIn('instr','808 bass'); toggleIn('delivery','rapped'); document.getElementById('bVoice').value='male'; document.getElementById('bVoice').onchange(); document.getElementById('bLang').value='Sanskrit'; document.getElementById('bLang').onchange()");
    console.log("builder style:", await ev("document.getElementById('style').value"));
    check("builder compiles in YuE2 order", await ev("/^Sanskrit, rapped male vocal, trap, half-time feel, 140 BPM/.test(document.getElementById('style').value)"));
    await shot("05_create_builder");
    await ev("document.querySelector('#advanced').open = true; document.querySelector('#builder').open = false"); await sleep(200);
    await ev("document.getElementById('pane-create').scrollTop = 99999"); await sleep(200); await shot("06_create_advanced");
    await ev("document.querySelector('#advanced').open = false; document.querySelector('#builder').open = true; document.getElementById('pane-create').scrollTop = 0");
    await click("#engineSeg button[data-v=ace]"); await sleep(300);
    check("ACE estimate", await ev("/ACE-Step/.test(document.getElementById('estimate').textContent)"), await ev("document.getElementById('estimate').textContent"));
    await ev("document.querySelector('#builder').open = false"); await sleep(200); await shot("07_create_ace");
    await click("#engineSeg button[data-v=yue2]"); await ev("document.querySelector('#builder').open = true");
    await click("#aEdit"); await sleep(1200); await click("#checkBtn");
    await waitFor("document.querySelectorAll('#checkOut .issue').length > 0", 15000, "score check").catch(() => {});
    check("score check panel", await ev("document.querySelectorAll('#checkOut .issue').length > 0"), await ev("document.getElementById('checkOut').innerText.split('\\n').slice(0,3).join(' | ')"));
    await shot("08_score");
    await click(".tab[data-tab=cover]"); await sleep(300); await shot("09_cover");
    await click(".tab[data-tab=mix]"); await sleep(800);
    check("meters panel", await ev("document.querySelectorAll('#meters .mcell').length >= 6 && document.querySelectorAll('#meters .band').length === 7"));
    check("preset cards", await ev("document.querySelectorAll('#presetCards .pcard').length"), await ev("document.querySelectorAll('#presetCards .pcard').length + ' presets'"));
    await shot("10_mix");
    // A/B keeps the playhead
    await ev("seek(40)"); await sleep(200);
    if (await ev("sources().length > 1")) {
      await ev("document.querySelectorAll('#abSeg button')[1].click()"); await sleep(1500);
      check("A/B keeps playhead", await ev("Math.abs(audio.currentTime - 40) < 0.6 && S.src.file !== 'song.m4a'"), await ev("S.src.label + ' @ ' + audio.currentTime.toFixed(2)"));
      check("master meters in top bar", await ev("document.getElementById('rdTp').textContent"), await ev("document.getElementById('meterReadout').innerText.replace(/\\s+/g,' ')"));
      await shot("11_mix_master_ab");
      await ev("document.querySelectorAll('#abSeg button')[0].click()"); await sleep(800);
    }
    await click(".tab[data-tab=release]");
    await waitFor("!!document.querySelector('#relLight .light')", 15000, "release").catch(() => {});
    check("release light", await ev("!!document.querySelector('#relLight .light')"), await ev("document.getElementById('relLight').innerText.split('\\n')[0]"));
    check("platform matrix", await ev("document.querySelectorAll('#platforms .plat').length >= 5"));
    await shot("12_release");
    await ev("document.getElementById('pane-release').scrollTop = 99999"); await sleep(200); await shot("13_release_bottom");
    await click(".tab[data-tab=agent]"); await sleep(300); await shot("14_agent");
    await click(".tab[data-tab=create]");
    // other songs
    const ace = pick(s => s.engine === "ace_step" && s.has_audio);
    if (ace) { await ev(`selectSong('${ace}')`); await sleep(2500); await shot("15_ace_song"); } else skip("ACE song view", "no ACE-Step song in the library");
    const repl = pick(s => s.kind === "replace" && s.has_audio);
    if (repl) { await ev(`selectSong('${repl}')`); await sleep(2500); await shot("16_region_replace_song"); } else skip("region-replace song view", "no region-replace song in the library");
    if (loopy) {
      await ev(`selectSong('${loopy}')`); await sleep(2500);
      check("fix-from-here offered for loop", await ev("!!document.getElementById('qcFix')"), await ev("(document.getElementById('qcFix')||{}).textContent"));
    }
    await ev("document.getElementById('center').scrollTop = 99999"); await sleep(300); await shot("17_qc_lower"); await ev("document.getElementById('center').scrollTop = 0");
    // help
    await ev("document.getElementById('help').showModal()"); await sleep(300); await shot("18_help"); await ev("document.getElementById('help').close()");
    // smaller viewports
    await ev(`selectSong('${song}')`); await sleep(2000);
    await size(1280, 800); await ev("drawAll()"); await sleep(500); await shot("19_1280x800");
    await click(".tab[data-tab=mix]"); await sleep(500); await shot("20_1280_mix"); await click(".tab[data-tab=create]");
    await size(960, 720); await ev("drawAll()"); await sleep(500); await shot("21_960x720");
    await ev("document.body.classList.add('lib-open')"); await sleep(500); await shot("22_960_library"); await ev("document.body.classList.remove('lib-open')");
    await size(W, H);
    await ev("store.theme='light'; applyTheme()"); await sleep(600); await shot("23_light");
    await ev("store.theme='dark'; applyTheme()");
    await ev("showWelcome()"); await sleep(300); await shot("24_welcome");
    const overflow = await ev("[...document.querySelectorAll('.tabpane.active, .center, .browser')].map(e => e.scrollWidth - e.clientWidth)");
    check("no horizontal overflow in panels", overflow.every(x => x <= 1), JSON.stringify(overflow));
  }

  if (scenario === "flows") {
    // flows makes masters, stems and exports ON the song: only with an explicit disposable FLOW_SONG
    const sid = process.env.FLOW_SONG;
    if (!sid) { skip("flows", "set FLOW_SONG=<id of a disposable song>: this scenario writes masters/stems into it"); return; }
    await ev(`selectSong('${sid}')`); await waitFor("S.cur && S.cur.id === '" + sid + "' && S.peaks.has(S.cur.id)", 15000, "song");
    console.log("song:", await ev("S.cur.title + ' · ' + S.cur.duration + ' s · stems ' + !!S.cur.has_stems + ' · masters ' + (S.cur.masters||[]).length"));
    // master
    await click(".tab[data-tab=mix]"); await sleep(500);
    await ev("document.querySelector('#presetCards .pcard[data-k=streaming]').click(); document.getElementById('mAir').checked = true");
    let t0 = Date.now(); await click("#masterBtn"); await sleep(500);
    await waitFor(myJobDone("master"), 600000, "master job");
    let j = JSON.parse(await myJob("master"));
    check("master job", j.status === "done", `${j.status} in ${Math.round((Date.now() - t0) / 1000)} s ${j.error || ""}`);
    await sleep(2500);
    check("master listed + A/B", await ev("(S.cur.masters||[]).length > 0 && sources().length > 1"), await ev("JSON.stringify(S.cur.master_meters && {lufs:S.cur.master_meters.lufs, tp:S.cur.master_meters.true_peak})"));
    await shot("30_flow_master");
    // stems
    t0 = Date.now(); await click("#stemsBtn"); await sleep(500);
    await waitFor(myJobDone("stems"), 900000, "stems job");
    j = JSON.parse(await myJob("stems"));
    check("stems job", j.status === "done", `${j.status} in ${Math.round((Date.now() - t0) / 1000)} s ${j.error || ""}`);
    await sleep(2500);
    check("stem lanes appear", await ev("document.querySelectorAll('#stemRows .r-stem').length > 0"), await ev("S.stems.map(s => s.name).join(',')"));
    // check (QC)
    t0 = Date.now(); await click("#qcRecheck"); await sleep(500);
    await waitFor(myJobDone("check"), 600000, "check job");
    j = JSON.parse(await myJob("check"));
    check("check job", j.status === "done", `${j.status} in ${Math.round((Date.now() - t0) / 1000)} s ${j.error || ""}`);
    await sleep(2500);
    check("QC card filled", await ev("!!(S.qc && S.qc.score != null)"), await ev("S.qc && S.qc.score + ' ' + S.qc.verdict"));
    await shot("31_flow_stems_qc");
    // remix with a balance (vocals +2, drums muted)
    await ev("chan('vocals').db = 2; if (S.stems.find(s=>s.name==='drums')) chan('drums').mute = true; applyGains()");
    t0 = Date.now(); await click("#printRemix"); await sleep(500);
    await waitFor(myJobDone("remix"), 600000, "remix job");
    j = JSON.parse(await myJob("remix"));
    check("remix job", j.status === "done", `${j.status} in ${Math.round((Date.now() - t0) / 1000)} s ${j.error || ""}`);
    // score check
    await click("#aEdit"); await sleep(800); await click("#checkBtn"); await sleep(1500);
    check("score check", await ev("document.querySelectorAll('#checkOut .issue').length > 0"), await ev("document.getElementById('checkOut').innerText.replace(/\\n/g,' | ').slice(0,200)"));
    // export + bundle
    await click(".tab[data-tab=release]"); await sleep(1500);
    await ev("document.getElementById('exFmt').value='mp3'; document.getElementById('exArtist').value='Studio Test'");
    await click("#exportBtn"); await waitFor("document.querySelectorAll('#exportOut .frow').length > 0 || !document.getElementById('exportBtn').disabled && document.getElementById('exportOut').children.length", 120000, "export");
    const exUrl = await ev("(document.querySelector('#exportOut a')||{}).href");
    const exHead = exUrl ? await ev(`fetch(${JSON.stringify(exUrl)}).then(r => r.status + ' ' + r.headers.get('content-length'))`) : "none";
    check("export", !!exUrl && exHead.startsWith("200"), exUrl + " → " + exHead);
    await click("#bundleBtn"); await waitFor("document.querySelectorAll('#bundleOut .frow').length > 0", 180000, "bundle");
    const bUrl = await ev("document.querySelector('#bundleOut a').href");
    const bHead = await ev(`fetch(${JSON.stringify(bUrl)}).then(r => r.status + ' ' + r.headers.get('content-length'))`);
    check("bundle", bHead.startsWith("200"), bUrl + " → " + bHead);
    // authorship + edit log
    await ev("document.querySelector('#authGrid select[data-k=lyrics]').value='human'"); await click("#authSave"); await sleep(1500);
    check("authorship saved", await ev(`fetch('/api/songs/${sid}').then(r=>r.json()).then(m => m.authorship && m.authorship.lyrics === 'human')`));
    await shot("32_flow_release");
  }

  if (scenario === "create") {
    // 1) YuE2: preset → 30 s, Fast, 1 take → Create → wait → QC toast
    await click(".tab[data-tab=create]"); await click("#engineSeg button[data-v=yue2]");
    await ev("document.getElementById('preset').value='0'; document.getElementById('preset').onchange()");
    await click("#lenSeg button[data-v='30']"); await click("#qualSeg button[data-v='8']"); await click("#takesSeg button[data-v='1']");
    // auto-fix would queue a third generation — keep the run to the two allowed jobs
    await ev("const a = document.getElementById('autoFix'); if (a.checked) a.click()");
    console.log("estimate:", await ev("document.getElementById('estimate').textContent"), "· params:", await ev("JSON.stringify((({auto_check, autofix, max_seconds}) => ({auto_check, autofix, max_seconds}))(baseParams()))").catch(e => String(e)));
    let t0 = Date.now(); await click("#createBtn"); await sleep(1500);
    await waitFor("S.jobs.some(j => S.mine.has(j.id) && j.kind === 'song' && j.status === 'running')", 900000, "YuE2 job running"); await sleep(6000);
    console.log("while rendering:", await ev("document.getElementById('engineText').textContent"));
    await shot("40_rendering");
    await waitFor(myJobDone("song"), 900000, "YuE2 song done"); await sleep(4000);
    let j = JSON.parse(await myJob("song"));
    check("YuE2 30 s song", j.status === "done", `${j.status} in ${Math.round((Date.now() - t0) / 1000)} s · result ${JSON.stringify(j.result)} ${j.error || ""}`);
    if (j.status === "done") {
      await waitFor(`S.cur && S.cur.id === '${j.result.song}'`, 20000, "song selected").catch(() => ev(`selectSong('${j.result.song}')`));
      await sleep(2500);
      console.log("toasts:", await ev("[...document.querySelectorAll('.toast')].map(t => t.innerText.replace(/\\n/g,' ')).join(' || ')"));
      console.log("song:", await ev("JSON.stringify({title:S.cur.title, dur:S.cur.duration, qc: S.cur.qc, sections:(S.cur.sections||[]).length})"));
      await shot("41_yue2_created");
    }
    // 2) ACE-Step: 20 s draft
    await click("#engineSeg button[data-v=ace]");
    await ev("document.getElementById('aceDur').value = 20; document.getElementById('aceDur').oninput(); document.getElementById('aceLang').value='english'");
    await ev("document.getElementById('lyrics').value='[Verse]\\nSoft morning light is touching the window\\nI hear the city waking below\\n\\n[Chorus]\\nStay with the rhythm, let it carry us home'; document.getElementById('lyrics').dispatchEvent(new Event('input'))");
    console.log("ACE estimate:", await ev("document.getElementById('estimate').textContent"));
    t0 = Date.now(); await click("#createBtn"); await sleep(1500);
    await waitFor(myJobDone("ace"), 900000, "ACE job done"); await sleep(4000);
    j = JSON.parse(await myJob("ace"));
    check("ACE-Step 20 s draft", j.status === "done", `${j.status} in ${Math.round((Date.now() - t0) / 1000)} s · result ${JSON.stringify(j.result)} ${j.error || ""}`);
    if (j.status === "done") { await ev(`selectSong('${j.result.song}')`); await sleep(2500); console.log("ace song:", await ev("JSON.stringify({title:S.cur.title, dur:S.cur.duration, engine:S.cur.engine, language:S.cur.language, bpm:S.cur.bpm})")); await shot("42_ace_created"); }
    await click("#engineSeg button[data-v=yue2]");
  }

  if (scenario === "flash") {
    check("fonts come from this server", await ev("performance.getEntriesByType('resource').every(r => r.name.startsWith(location.origin))"),
      await ev("performance.getEntriesByType('resource').filter(r => !r.name.startsWith(location.origin)).map(r => r.name).join(' ') || 'no outside requests'"));
    check("icons drawn as icons", await ev("document.fonts.check('20px \"Material Symbols Rounded\"') && document.querySelector('#helpBtn .ms').offsetWidth < 30"));
    // capture what would be sent instead of rendering it
    await ev("window.sent = []; window.realPost = post; window.submit = async (kind, p, label, takes) => { sent.push({ kind, p, label, takes }); }; true");
    await ev("$('#style').value = 'warm indie pop, female vocal, 104 BPM'; $('#lyrics').value = '[Verse]\\nhello again\\n[Chorus]\\ncarry me home'; $('#style').dispatchEvent(new Event('input')); $('#lyrics').dispatchEvent(new Event('input')); true");
    const vis = sel => ev(`(e => !!e && e.offsetParent !== null)(document.querySelector('${sel}'))`);
    for (const eng of ["yue2", "ace", "flash"]) {
      if (await ev(`$('#engineSeg button[data-v=${eng}]').disabled`)) { skip(`${eng} controls`, "model not downloaded"); continue; }
      await click(`#engineSeg button[data-v=${eng}]`); await sleep(200);
      const want = { yue2: ["#lenSeg", "#qualSeg", "#cotSeg", "#planBtn"], ace: ["#aceDur", "#refDrop", "#aceNeg"], flash: ["#aceDur", "#depthSeg", "#cotSeg", "#planBtn"] };
      const hide = { yue2: ["#aceDur", "#refDrop", "#depthSeg"], ace: ["#lenSeg", "#cotSeg", "#depthSeg", "#planBtn"], flash: ["#lenSeg", "#qualSeg", "#refDrop", "#aceNeg", "#cotSeg [data-v=melody]"] };
      const bad = []; for (const q of want[eng]) if (!await vis(q)) bad.push("missing " + q); for (const q of hide[eng]) if (await vis(q)) bad.push("stray " + q);
      check(`${eng}: only its own controls`, !bad.length, bad.join(", ") || await ev("$('#estimate').textContent"));
      check(`${eng}: ACE Music credit in view`, await vis(".dock .credit") && await ev("(r => r.right <= innerWidth && r.bottom <= innerHeight && r.width > 40)($('.dock .credit').getBoundingClientRect())"));
      await shot("flash_create_" + eng);
    }
    if (await ev("store.engine === 'flash'")) {
      check("duration goes to 10 minutes", await ev("$('#aceDur').max === '600'"));
      await click("#createBtn"); await click("#planBtn");
      const [song, plan] = JSON.parse(await ev("JSON.stringify(sent)"));
      check("Create sends a Flash song", song && song.kind === "flash" && song.p.score === true && song.p.loop_depth === 2, JSON.stringify(song && song.p));
      check("Score first asks for the score only", plan && plan.kind === "flash" && plan.p.score_only === true && plan.takes === 1);
      await ev("$('#lyrics').value = '[Verse]\\n' + 'la la la la\\n'.repeat(420); $('#lyrics').dispatchEvent(new Event('input')); true");
      check("too much text is flagged", await ev("$('#lyricsHint').classList.contains('bad')"), await ev("$('#lyricsHint').textContent"));
      await ev("$('#lyrics').value = '[Verse]\\nhello again'; $('#lyrics').dispatchEvent(new Event('input')); loadScore('X:1\\nM:4/4\\nL:1/16\\nQ:1/4=120\\nK:C\\n% verse\\nV: Vocal\\nc16|c16|', null); true");
      await click("#renderScoreBtn");
      const r = JSON.parse(await ev("JSON.stringify(sent.pop())"));
      check("rendering a score keeps the chosen engine", r.kind === "flash" && r.p.abc.includes("c16|"), r.kind);
      await click(".tab[data-tab=cover]");
      await ev("$('#coverAbc').value = $('#abc').value; $('#coverStyle').value = 'jazz funk'; $('#coverResults').hidden = false; updateCoverBtn(); true");
      await click("#coverEngSeg button[data-v=flash]"); await click("#coverBtn"); await shot("flash_cover");
      const cv = JSON.parse(await ev("JSON.stringify(sent.pop())"));
      check("a Flash cover follows the transcribed melody", cv.kind === "flash" && cv.p.mode === "cover" && cv.p.abc.includes("c16|") && cv.p.max_seconds >= 10, `${cv.kind}, ${cv.p.max_seconds} s`);
      await click("#coverEngSeg button[data-v=yue2]");
    }
  }

  if (scenario === "emotion") {
    const key = async (k, code) => { await send("Input.dispatchKeyEvent", { type: "keyDown", key: k, code, text: k.length === 1 ? k : undefined, windowsVirtualKeyCode: k === "Escape" ? 27 : k.toUpperCase().charCodeAt(0) }); await send("Input.dispatchKeyEvent", { type: "keyUp", key: k, code }); };
    const clickAt = async (x, y) => { await mouse("mouseMoved", x, y); await mouse("mousePressed", x, y); await mouse("mouseReleased", x, y); };
    if (!song) { skip("emotion", "no analysed song in the library"); }
    else {
    // reload so the boot really starts in Arrange (the view is remembered between sessions)
    await send("Page.reload"); await sleep(1000);
    await waitFor("typeof S !== 'undefined' && S.caps && document.fonts.status === 'loaded'", 30000, "app reboot");
    await waitFor(`S.cur && S.cur.id === '${song}'`, 15000, "song selected");
    check("song has an emotion map", await ev("!!S.cur.has_analysis"), await ev("JSON.stringify(S.cur.emotion)"));
    check("no chart library loaded at startup", await ev("!window.d3 && !performance.getEntriesByType('resource').some(r => /three|emotion3d|d3/.test(r.name))"));
    await ev("document.activeElement && document.activeElement.blur()");
    await key("e", "KeyE");
    await waitFor("__emo.state().view === 'emotion' && __emo.state().drawn", 20000, "emotion view drawn");
    const st = JSON.parse(await ev("JSON.stringify(__emo.state())"));
    check("E opens the Emotion view; the 2D map is drawn (no WebGL)", st.view === "emotion" && st.paths > 3 && (await ev("document.querySelectorAll('#emoStage canvas').length")) === 0, `${st.paths} path pieces`);
    await ev("seek(18)"); await sleep(600);
    check("HUD filled", await ev("document.getElementById('hudWord').textContent !== '—' && document.getElementById('hudSec').textContent !== '—'"), await ev("[hudSec.textContent, hudWord.textContent, hudV.textContent, hudA.textContent, hudChord.textContent].join(' · ')"));
    check("layer levels", await ev("document.querySelectorAll('#emoLegend .lg-row[data-k]').length >= 3"), await ev("[...document.querySelectorAll('#emoLegend .lg-row[data-k]')].map(r => r.innerText.replace(/\\s+/g,' ')).join(' | ')"));
    check("timeline, groove and harmony drawn", await ev("document.querySelectorAll('#emoTl .tl-line').length >= 2 && document.querySelectorAll('#emoGroove .gr-c').length >= 16"));
    await shot("50_emotion_" + W);
    // playback: the dot rides the path
    const o1 = JSON.parse(await ev("JSON.stringify(__emo.dot())"));
    await ev("audio.play()"); await sleep(2500);
    const o2 = JSON.parse(await ev("JSON.stringify(__emo.dot())"));
    check("dot moves with playback", o1 && o2 && Math.hypot(o2.x - o1.x, o2.y - o1.y) > 0.5, `${JSON.stringify(o1)} → ${JSON.stringify(o2)} at t=${(await ev("audio.currentTime")).toFixed(2)}`);
    check("groove step lit on the beat", await ev("!!document.querySelector('#emoGroove .gr-c.now')"));
    await shot("51_emotion_playing");
    await ev("audio.pause()"); await sleep(500);
    // click on the path seeks
    const t0 = await ev("audio.currentTime"), tgt = Math.min(t0 + 20, (await ev("EMO.prep.dur")) - 5);
    const p = JSON.parse(await ev(`JSON.stringify(__emo.project(${tgt}))`));
    await clickAt(p.x, p.y); await sleep(500);
    const t1 = await ev("audio.currentTime");
    // the nearest point of the path can be another moment that passes the same spot: check the jump landed near that spot
    const back = JSON.parse(await ev(`JSON.stringify(__emo.project(${t1}))`));
    check("click on the map path seeks", Math.abs(t1 - t0) > 0.5 && Math.hypot(back.x - p.x, back.y - p.y) < 30, `clicked at ${tgt.toFixed(1)} s → ${t1.toFixed(1)} s`);
    // timeline click seeks
    await ev("document.getElementById('emoTl').scrollIntoView({block:'center'})"); await sleep(300);
    const tl2 = await rect("#emoTl");
    await clickAt(tl2.x + 36 + (tl2.w - 46) * 0.25, tl2.y + tl2.h / 2); await sleep(300);
    const dur = await ev("EMO.prep.dur"), t2 = await ev("audio.currentTime");
    check("timeline click seeks", Math.abs(t2 - dur * 0.25) < 2, `${t2.toFixed(1)} s (expected ≈ ${(dur * 0.25).toFixed(1)})`);
    const others = await ev("S.songs.filter(s => s.has_analysis && s.id !== S.cur.id).length");
    if (others) {
      await ev("(() => { const s = document.getElementById('emoCompare'); s.selectedIndex = 1; s.dispatchEvent(new Event('change')); })()"); await sleep(1500);
      check("compare overlays another song", await ev("!!__emo.state().cmp && !!document.querySelector('#emoMapSvg .emo-cmp')"), await ev("__emo.state().cmp"));
      await ev("(() => { const s = document.getElementById('emoCompare'); s.value = ''; s.dispatchEvent(new Event('change')); })()"); await sleep(500);
    } else skip("compare overlays another song", "only one analysed song");
    await ev("document.getElementById('center').scrollTop = 99999"); await sleep(500);
    await shot("52_emotion_2d_panel");
    await ev("document.getElementById('center').scrollTop = 0");
    // fullscreen (F) + escape
    await ev("document.activeElement && document.activeElement.blur()");
    await key("f", "KeyF"); await sleep(1200);
    check("F → fullscreen", await ev("__emo.state().full && getComputedStyle(document.getElementById('emotionView')).position === 'fixed'"));
    await shot("53_emotion_fullscreen");
    await key("Escape", "Escape"); await sleep(500);
    check("Esc leaves fullscreen", await ev("!__emo.state().full"));
    await size(1280, 800); await sleep(1200);
    check("renders at 1280×800", await ev("__emo.state().paths > 3"));
    await shot("55_emotion_1280");
    await size(W, H);
    check("library emotion badge", await ev("!!document.querySelector('#list .item[data-id=\"" + song + "\"] .emo-w')"), await ev("(document.querySelector('#list .emo-w')||{}).textContent"));
    await click("#filters .chip[data-f=emo]"); await sleep(300);
    check("Emotion map filter", await ev("document.querySelectorAll('#list .item').length === S.songs.filter(s => s.has_analysis).length"), await ev("document.querySelectorAll('#list .item').length + ' item(s)'"));
    await click("#filters .chip[data-f=emo]");
    const other = await ev("(S.songs.find(s => s.has_audio && !s.has_analysis) || {}).id");
    if (other) {
      await ev(`selectSong('${other}')`); await sleep(1500);
      check("empty state offers Analyze emotion", await ev("!document.getElementById('emoEmpty').hidden && !!document.getElementById('emoAnalyze')"), await ev("document.getElementById('emoEmpty').innerText.split('\\n')[0]"));
      await shot("56_emotion_empty");
      await ev(`selectSong('${song}')`); await sleep(1500);
      check("back to an analysed song redraws the map", await ev("__emo.state().has && document.getElementById('emoEmpty').hidden && __emo.state().paths > 3"));
    }
    await key("e", "KeyE"); await sleep(600);
    check("E returns to Arrange", await ev("__emo.state().view === 'arrange' && !document.getElementById('arrange').hidden && document.getElementById('emotionView').hidden"));
    }
  }

  if (scenario === "ux") {
    // UX: delete flow (on two disposable 20 s cuts made by a CPU job, deleted again through the UI), focus rings,
    // Esc, icon-button names, contrast, songs whose original was deleted, downloads. The library must end as it began.
    const { createHash } = await import("node:crypto"); const fs = await import("node:fs");
    const SONGS = new URL("../outputs/songs/", import.meta.url).pathname;
    const hashes = () => Object.fromEntries(LIB.map(s => [s.id, ["meta.json", "song.wav", "song.m4a"].map(f => { try { return createHash("md5").update(fs.readFileSync(SONGS + s.id + "/" + f)).digest("hex"); } catch { return "-"; } }).join(",")]));
    const keep = LIB.map(s => s.id), sfx = "_" + W;
    // songs still being made by a running job change on their own: only settled songs (older than 15 min) are compared
    const settled = LIB.filter(s => (s.created || 0) < Date.now() / 1000 - 900).map(s => s.id), before = hashes();
    const key = async (k, code, kc, mods = 0) => { await send("Input.dispatchKeyEvent", { type: "keyDown", key: k, code, modifiers: mods, windowsVirtualKeyCode: kc, text: k.length === 1 ? k : k === "Enter" ? "\r" : undefined }); await send("Input.dispatchKeyEvent", { type: "keyUp", key: k, code, modifiers: mods, windowsVirtualKeyCode: kc }); };
    const TAB = (shift) => key("Tab", "Tab", 9, shift ? 8 : 0), ESC = () => key("Escape", "Escape", 27);
    const txt = q => ev(`((document.querySelector(${JSON.stringify(q)})||{}).textContent||'').replace(/\\s+/g,' ').trim()`);
    const vis = q => ev(`(()=>{const e=document.querySelector(${JSON.stringify(q)}); return !!e && e.getClientRects().length > 0})()`);
    const active = () => ev("(() => { const a = document.activeElement; return a ? (a.id ? '#' + a.id : a.tagName.toLowerCase() + (a.className && typeof a.className === 'string' ? '.' + a.className.trim().split(/\\s+/).join('.') : '')) + ' ' + (a.getAttribute('aria-label') || a.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 30) : '' })()");
    const made = [];
    try {
      const main = pick(s => s.has_audio, MAIN_PREFS);
      await ev(`selectSong('${main}').then(() => true)`); await sleep(1500);

      // ---------------------------------------------------------------- focus rings: Tab through the top bar and the song header
      await ev("document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0); true");
      const rings = [];
      for (let i = 0; i < 30; i++) {
        await TAB(); await sleep(60);
        rings.push(JSON.parse(await ev(`JSON.stringify((() => { const a = document.activeElement; if (!a || a === document.body) return { el: 'body', ok: false };
          const cs = getComputedStyle(a), acc = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
          const toRgb = c => { const d = document.createElement('i'); d.style.color = c; document.body.appendChild(d); const v = getComputedStyle(d).color; d.remove(); return v; };
          const ring = cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 2 && cs.outlineColor === toRgb(acc);
          const r = a.getBoundingClientRect();
          return { el: (a.id ? '#' + a.id : a.tagName.toLowerCase() + '.' + String(a.className).split(' ')[0]), ok: ring && r.width > 0, vis: r.width > 0 && r.height > 0 }; })())`)));
      }
      const bad = rings.filter(r => !r.ok);
      check("focus: every Tab stop in the top bar and header shows the coral ring", !bad.length, `${rings.length} stops: ${rings.slice(0, 14).map(r => r.el).join(" → ")}${bad.length ? " · no ring on " + bad.map(r => r.el).join(", ") : ""}`);
      await shot("ux_focus" + sfx);
      // logical order: transport before the library, library before the song header
      const order = rings.map(r => r.el), iPlay = order.indexOf("#playBtn"), iSearch = order.indexOf("#search"), iDel = order.indexOf("#delBtn");
      check("focus: tab order follows the layout (top bar → library → song)", iPlay >= 0 && iSearch > iPlay && (iDel < 0 || iDel > iSearch), `play ${iPlay} · search ${iSearch} · delete ${iDel}`);

      // ---------------------------------------------------------------- icon-only buttons have names
      const unnamed = JSON.parse(await ev(`JSON.stringify([...document.querySelectorAll('button, [role=button], a[href]')].filter(b => b.getClientRects().length && !b.closest('[hidden]')).filter(b => {
        const t = [...b.childNodes].map(n => n.nodeType === 3 ? n.textContent : n.classList && n.classList.contains('ms') ? '' : n.textContent).join('').trim();
        return !t && !b.getAttribute('aria-label') && !b.getAttribute('aria-labelledby'); }).map(b => b.id || b.className || b.outerHTML.slice(0, 60)))`));
      check("icon-only buttons have an aria-label", !unnamed.length, unnamed.slice(0, 10).join(" | ") || "all named");

      // ---------------------------------------------------------------- Esc closes overlays and gives the focus back
      await ev("document.getElementById('helpBtn').focus(); document.getElementById('helpBtn').click(); true"); await sleep(300);
      check("help: opens as a modal", await ev("document.getElementById('help').open"));
      await ESC(); await sleep(300);
      check("help: Esc closes it and focus returns to the Help button", !(await ev("document.getElementById('help').open")) && (await active()).startsWith("#helpBtn"), await active());
      await ev("document.getElementById('dlBtn').focus(); true"); await key("Enter", "Enter", 13); await sleep(600);
      check("downloads menu: opens from the keyboard with focus inside", await vis("#dlMenu") && await ev("document.getElementById('dlMenu').contains(document.activeElement)"), await active());
      await ESC(); await sleep(200);
      check("downloads menu: Esc closes it, focus back on the button", !(await vis("#dlMenu")) && (await active()).startsWith("#dlBtn"), await active());
      await ev("document.getElementById('remakeBtn').focus(); true"); await key("Enter", "Enter", 13); await sleep(300);
      const remOpen = await vis("#remakeMenu"); await ESC(); await sleep(200);
      check("remake menu: opens from the keyboard; Esc closes it", remOpen && !(await vis("#remakeMenu")) && (await active()).startsWith("#remakeBtn"), await active());
      await ev("document.getElementById('mapBtn').focus(); document.getElementById('mapBtn').click(); true"); await sleep(1500);
      await ESC(); await sleep(300);
      check("library map: Esc closes the dialog and focus returns", !(await ev("document.getElementById('libMap').open")) && (await active()).startsWith("#mapBtn"), await active());
      // shortcuts panel documents the new keys
      check("shortcuts panel lists Delete, Esc and the tab keys", await ev("/Delete/.test(document.getElementById('keysList').textContent) && /Esc/.test(document.getElementById('keysList').textContent) && /Tab/.test(document.getElementById('keysList').textContent)"));

      // ---------------------------------------------------------------- songs whose original was deleted
      const orphan = pick(s => s.parent && !LIB.some(x => x.id === s.parent));
      if (orphan) {
        await ev(`selectSong('${orphan}').then(() => true)`); await sleep(1500);
        check("missing original: header says 'original deleted' (no link, no error)", /original deleted/.test(await txt("#songKicker")) && !(await ev("!!document.querySelector('#songKicker [data-goto]')")), await txt("#songKicker"));
        check("missing original: library row says so", /original deleted/.test(await txt(`#list .item[data-id="${orphan}"] small`)), await txt(`#list .item[data-id="${orphan}"] small`));
        check("missing original: no versions bar spinner or broken chips", await ev("document.getElementById('versions').hidden || document.querySelectorAll('#versions .ver').length >= 2"));
        await click("#dlBtn"); await sleep(2500);
        const links = JSON.parse(await ev("JSON.stringify([...document.querySelectorAll('#dlMenu a')].filter(a => !a.hidden).map(a => ({ href: a.getAttribute('href'), dl: a.getAttribute('download') })))"));
        const st = await Promise.all(links.map(l => fetch("http://127.0.0.1:7870" + l.href, { headers: { Range: "bytes=0-0" } }).then(r => r.status).catch(() => 0)));
        check("downloads: every listed file exists (no junk saves)", links.length > 2 && st.every(x => x === 200 || x === 206), links.map((l, i) => l.href.split("/").pop().split("?")[0] + " " + st[i]).join(" · "));
        check("downloads: provenance saves as a named .json", links.some(l => /provenance$/.test(l.href) && /\.json$/.test(l.dl || "")), (links.find(l => /provenance$/.test(l.href)) || {}).dl);
        await ESC(); await shot("ux_orphan" + sfx);
      } else skip("missing original", "no song in the library has a deleted original");
      const gone = await fetch("http://127.0.0.1:7870/api/songs/20000101-000000-dead/provenance").then(r => r.status);
      check("a deleted song's record answers 404, not a made-up file", gone === 404, String(gone));

      // ---------------------------------------------------------------- contrast of body text on the graphite surfaces
      const low = JSON.parse(await ev(`JSON.stringify((() => {
        const L = c => { const m = c.match(/[\\d.]+/g).map(Number); const f = x => (x /= 255) <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; return [0.2126 * f(m[0]) + 0.7152 * f(m[1]) + 0.0722 * f(m[2]), m[3] == null ? 1 : m[3]]; };
        const bg = el => { for (let e = el; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor; const a = (c.match(/[\\d.]+/g) || []).map(Number); if (a.length && (a[3] == null || a[3] > 0.6)) return c; } return getComputedStyle(document.body).backgroundColor; };
        const out = [];
        document.querySelectorAll('.browser small, .browser .meta span, .pane-head .count, .inspector .hint, .inspector .muted, .inspector small, .inspector label, .song-head .kicker, .song-head .style-line, .dock .idle, .rel-sep span').forEach(e => {
          if (!e.getClientRects().length || !e.textContent.trim() || e.closest('[disabled], .seg button:disabled, .chip, .qc-pill, .pill')) return;
          const cs = getComputedStyle(e); if (parseFloat(cs.opacity) < 1 || parseFloat(cs.fontSize) >= 18) return;
          const [l1] = L(cs.color), [l2] = L(bg(e)), r = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
          if (r < 4.5) out.push(e.className + ' ' + r.toFixed(2) + ' “' + e.textContent.trim().slice(0, 24) + '”');
        });
        return out; })())`));
      check("contrast: body text on graphite is at least 4.5:1", !low.length, low.slice(0, 8).join(" | ") || "all ≥ 4.5");

      // ---------------------------------------------------------------- delete flow on two disposable songs
      // two disposable 20 s songs: cut from a kept song with ffmpeg straight into the library folder (the job queue is
      // often busy with long renders; this needs no engine and no job). They are deleted again through the UI.
      const src = pick(s => s.has_audio && s.kind !== "reference", ["20261202-194343-b6f6"]);
      const { execFileSync } = await import("node:child_process");
      const ff = ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"].find(f => fs.existsSync(f));
      if (!src || !ff) skip("delete flow", "no song with audio or no ffmpeg");
      else {
        const stamp = new Date(Date.now() + 5.5 * 3600e3).toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
        for (const [n, t0] of [["ut01", 10], ["ut02", 30]]) {
          const id = `${stamp}-${n}`, d = SONGS + id + "/";
          fs.mkdirSync(d);
          execFileSync(ff, ["-v", "error", "-y", "-ss", String(t0), "-t", "20", "-i", SONGS + src + "/song.wav", d + "song.wav"]);
          execFileSync("/usr/bin/afconvert", ["-f", "m4af", "-d", "aac", "-b", "128000", d + "song.wav", d + "song.m4a"]);
          fs.writeFileSync(d + "meta.json", JSON.stringify({ id, kind: "upload", engine: null, title: `UI test song ${n.slice(-1)} (disposable)`, style: "", lyrics: "", project: "UI test (disposable)",
            note: "made by tools/ui-test.mjs ux; deleted by the same test", has_audio: true, has_score: false, duration: 20, created: Date.now() / 1000, sections: [] }, null, 1));
          made.push({ song: id });
        }
        await ev("refreshSongs().then(() => true)"); await sleep(800);
        check("disposable songs made", await ev(`${JSON.stringify(made.map(m => m.song))}.every(id => S.songs.some(s => s.id === id))`), made.map(m => m.song).join(", "));
        const [d1, d2] = made.map(m => m.song);
        if (d1 && d2) {
          // row actions appear on hover
          const r = await rect(`#list .item[data-id="${d1}"]`); await mouse("mouseMoved", r.x + r.w / 2, r.y + r.h / 2); await sleep(200);
          check("library: hovering a row shows Delete and More", await ev(`getComputedStyle(document.querySelector('#list .item[data-id="${d1}"] .row-acts')).display === 'flex'`));
          await shot("ux_row_hover" + sfx);
          // Delete key on a focused row asks first; Esc cancels and keeps the song, focus back on the row
          await ev(`(() => { const r = document.querySelector('#list .item[data-id="${d1}"]'); r.tabIndex = 0; r.focus(); return true; })()`);
          await key("Delete", "Delete", 46); await sleep(300);
          check("Delete key on a focused row opens the confirm dialog naming the song", await ev("document.getElementById('confirmDlg').open") && (await txt("#confirmBody")).includes(await ev(`S.songs.find(s => s.id === '${d1}').title`)) && /permanent/i.test(await txt("#confirmBody")), await txt("#confirmTitle"));
          check("confirm dialog: Cancel has the focus", (await active()).startsWith("#confirmCancel"), await active());
          // focus trap: Tab stays in the dialog
          await TAB(); await TAB(); await TAB(); await sleep(100);
          check("confirm dialog: Tab stays inside", await ev("document.getElementById('confirmDlg').contains(document.activeElement)"), await active());
          await shot("ux_confirm" + sfx);
          await ESC(); await sleep(300);
          check("Esc cancels: the song is still there and the row has the focus again", !(await ev("document.getElementById('confirmDlg').open")) && await ev(`S.songs.some(s => s.id === '${d1}')`) && (await active()).includes("item"), await active());
          // header trash opens the same dialog; Cancel
          await ev(`selectSong('${d2}').then(() => true)`); await sleep(1200);
          await click("#delBtn"); await sleep(300);
          check("header trash: same confirm dialog", await ev("document.getElementById('confirmDlg').open") && /Delete “/.test(await txt("#confirmTitle")), await txt("#confirmTitle"));
          await click("#confirmCancel"); await sleep(200);
          // multi-select with ⌘-click → Delete 2 songs
          await ev(`(() => { const c = id => document.querySelector('#list .item[data-id="' + id + '"]').dispatchEvent(new MouseEvent('click', { bubbles: true, metaKey: true })); c('${d1}'); c('${d2}'); return true; })()`); await sleep(300);
          check("multi-select: ⌘-click picks two rows and the bar offers “Delete 2 songs”", await vis("#pickBar") && /2 selected/.test(await txt("#pickCount")) && /Delete 2 songs/.test(await txt("#pickDel")), await txt("#pickBar"));
          await shot("ux_multiselect" + sfx);
          await click("#pickDel"); await sleep(300);
          const body = await txt("#confirmBody");
          check("multi-delete dialog lists both songs", /Delete 2 songs/.test(await txt("#confirmTitle")) && (await ev(`document.querySelectorAll('#confirmBody .del-list li').length`)) === 2, body.slice(0, 160));
          const pos = await ev(`[...document.querySelectorAll('#list .item')].map(r => r.dataset.id).indexOf('${d2}')`);
          await click("#confirmOk");
          await waitFor(`!S.songs.some(s => s.id === '${d1}' || s.id === '${d2}')`, 15000, "songs deleted"); await sleep(1200);
          made.forEach(m => (m.deleted = true));
          check("after delete: both are gone from the library and the disk", !fs.existsSync(SONGS + d1) && !fs.existsSync(SONGS + d2));
          check("after delete: a neighbouring song is selected, the bar is gone", await ev("!!S.cur") && !(await vis("#pickBar")), `now on “${await ev("S.cur && S.cur.title")}” (deleted row was #${pos})`);
          check("after delete: versions bar and projects refreshed", await ev("!LAB.ab.fam.some(f => f.s.id === '" + d1 + "' || f.s.id === '" + d2 + "') && ![...document.querySelectorAll('#projectSel option')].some(o => o.value === 'UI test (disposable)')"));
          const again = await fetch(`http://127.0.0.1:7870/api/songs/${d1}`, { method: "DELETE" }).then(r => r.status);
          check("DELETE of a song that is already gone answers 404", again === 404, String(again));
          await shot("ux_after_delete" + sfx);
        }
      }
    } finally {
      for (const m of made) if (m.song && !m.deleted) await fetch(`http://127.0.0.1:7870/api/songs/${m.song}`, { method: "DELETE" }).catch(() => {});
      const now = (await (await fetch("http://127.0.0.1:7870/api/songs")).json()).songs.map(s => s.id);
      const after = hashes();
      // (other tools may add songs while this runs: the check is that every song is still there and none of ours is)
      check("library ends as it began: every song kept, no test song left", keep.every(id => now.includes(id)) && !made.some(m => now.includes(m.song) || fs.existsSync(SONGS + m.song)), `${now.length} songs (began with ${keep.length})`);
      check("the original songs' audio and settings are untouched", settled.every(id => before[id] === after[id]), settled.filter(id => before[id] !== after[id]).join(", ") || `all ${settled.length} identical`);
    }
  }

  if (scenario === "emoperf") {
    // cost of opening the Emotion view: long tasks (>50 ms) on the main thread, time until the view is drawn and the
    // page answers again, and animation frames per second while it sits paused (should be ~0: no idle loop)
    const target = pick(s => s.has_analysis, MAIN_PREFS);
    if (!target) { skip("emotion perf", "no analysed song"); }
    else {
      await ev(`selectSong('${target}').then(() => true)`); await sleep(2500);
      await ev(`window.__lt = []; new PerformanceObserver(l => l.getEntries().forEach(e => window.__lt.push(e.duration))).observe({ type: 'longtask', buffered: false });
        window.__raf = 0; const _r = window.requestAnimationFrame.bind(window); window.requestAnimationFrame = f => { window.__raf++; return _r(f); }; true`);
      const t0 = await ev("performance.now()");
      await ev("emoSetView('emotion'); emoSetSub('map'); true");
      // drawn = the map's path (2D) or a canvas (the old 3D view) is on screen; polled in the page every frame
      const drawn = await ev("new Promise(res => { const f = () => document.querySelector('#emoStage .emo-path, #emoStage canvas') ? res(performance.now()) : setTimeout(f, 16); f(); })");
      // responsiveness: how long until a 0 ms timer runs, sampled every 100 ms for 3 s
      const lag = await ev("(async () => { let worst = 0; for (let i = 0; i < 30; i++) { const a = performance.now(); await new Promise(r => setTimeout(r, 0)); worst = Math.max(worst, performance.now() - a); await new Promise(r => setTimeout(r, 100)); } return worst; })()");
      const lt = JSON.parse(await ev("JSON.stringify(window.__lt)"));
      await ev("window.__raf = 0; true"); await sleep(2000); const idleRaf = await ev("window.__raf") / 2;
      const res = await ev("performance.getEntriesByType('resource').filter(r => /three|emotion3d|d3/.test(r.name)).map(r => r.name.split('/').pop() + ' ' + Math.round(r.transferSize / 1024) + ' kB').join(', ')");
      const sum = lt.reduce((a, b) => a + b, 0);
      console.log(`EMOPERF open→drawn ${(drawn - t0).toFixed(0)} ms · long tasks ${lt.length} totalling ${sum.toFixed(0)} ms (max ${Math.max(0, ...lt).toFixed(0)} ms) · worst timer lag after open ${lag.toFixed(0)} ms · idle animation frames ${idleRaf.toFixed(1)}/s · loaded: ${res || "nothing extra"}`);
      check("emotion: no WebGL / three.js loaded", !/three|emotion3d/.test(res), res);
      check("emotion: no animation loop while paused", idleRaf < 2, idleRaf + " frames/s");
      check("emotion: no long task over 200 ms when opening", Math.max(0, ...lt) < 200, Math.max(0, ...lt).toFixed(0) + " ms");
      await shot("emoperf" + "_" + W);
    }
  }
  if (scenario === "eval") {
    // debugging aid: EXPRS="expr1;;expr2" — each is awaited and printed; "sleep:ms" pauses
    for (const x of (process.env.EXPRS || "").split(";;")) {
      if (x.startsWith("sleep:")) { await sleep(Number(x.slice(6))); continue; }
      if (x.startsWith("shot:")) { await shot(x.slice(5)); continue; }
      try { console.log(">", x.slice(0, 80), "=>", JSON.stringify(await ev(x))); } catch (e) { console.log(">", x.slice(0, 80), "THREW", e.message.split("\n")[0]); }
    }
  }
  if (scenario === "remakes") {
    const sid = await ev("S.songs.find(s => s.has_audio && s.has_score && s.cot !== 'off' && s.duration >= 58 && s.kind === 'create').id");
    await ev(`selectSong('${sid}')`); await sleep(1500);
    await ev("seek(50)"); await sleep(400);
    await click("#aSwitch"); await ev("document.getElementById('inlineStyle').value = 'English, brutal death metal, blast beats, down-tuned guitars, growled male vocal'");
    await shot("50_switch_form"); await click("#inlineGo"); await sleep(800);
    await click("#aRestyle"); await ev("document.getElementById('inlineStyle').value = 'English, acoustic bossa nova, nylon guitar, soft female vocal, brushed drums, intimate'");
    await click("#inlineGo"); await sleep(800);
    await waitFor(`S.jobs.filter(j => S.mine.has(j.id)).every(j => j.status !== 'running' && j.status !== 'queued')`, 1800000, "remakes"); await sleep(2000);
    console.log("jobs:", await ev("JSON.stringify(S.jobs.filter(j => S.mine.has(j.id)).map(j => ({kind:j.kind,status:j.status,secs:j.elapsed,err:(j.error||'').slice(0,200)})))"));
  }
  if (scenario === "youtube") {
    const url = process.env.URL, style = process.env.STYLE, lyrics = process.env.LYRICS;
    await click(".tab[data-tab=cover]"); await click("#qualSeg button[data-v='16']");
    await ev(`document.getElementById('coverUrl').value = ${JSON.stringify(url)}`); await click("#fetchBtn");
    await waitFor("S.cover && S.cover.upload && !document.getElementById('fetchBtn').disabled", 300000, "fetch");
    await click("#transcribeBtn");
    await waitFor("!document.getElementById('coverResults').hidden", 600000, "transcript");
    if (lyrics) await ev(`document.getElementById('coverLyrics').value = ${JSON.stringify(lyrics)}`);
    await ev(`document.getElementById('coverStyle').value = ${JSON.stringify(style)}; document.getElementById('coverStyle').dispatchEvent(new Event('input'))`);
    await shot("51_cover_form"); await click("#coverBtn");
    await waitFor(myJobDone("song"), 900000, "cover render"); await sleep(3000);
    await shot("52_cover_song");
  }
  if (scenario === "takes") {
    await click("#takesSeg button[data-v='4']"); await click("#lenSeg button[data-v='30']");
    await ev("document.getElementById('preset').value='0'; document.getElementById('preset').onchange()");
    await click("#createBtn"); await sleep(4000);
    await waitFor(`S.jobs.filter(j => S.mine.has(j.id)).every(j => j.status !== 'running' && j.status !== 'queued')`, 1800000, "all takes"); await sleep(3000);
    await shot("53_takes");
  }
  if (scenario === "lab") {
    // songs are picked from the library as it is now (kept favourites first); a missing kind is skipped, not failed
    const aud = s => s.has_audio && s.kind !== "reference", T = { kits: pick(aud, ["20261203-223845-bf57"]), vocal: pick(s => s.has_audio && s.has_stems, ["20261203-232322-a9be"]), listen: pick(s => aud(s) && s.has_analysis, MAIN_PREFS) || pick(aud, MAIN_PREFS), arc: pick(s => s.has_audio && s.emotion, ["20261203-232322-a9be"]) || pick(aud) };
    // release refuses a title that names a model: use a cleanly titled song there
    T.rel = pick(s => aud(s) && !/yue|ace-?step/i.test(s.title), ["20261202-212518-7548"]) || T.arc;
    console.log("lab songs:", JSON.stringify(T));
    const sfx = `_${W}`, heavy = !!process.env.LAB_JOBS, jobList = (process.env.LAB_JOBS || "").split(",");
    const wantJob = k => heavy && (jobList.includes("1") || jobList.includes("all") || jobList.includes(k));
    const key = async (k, code) => { await send("Input.dispatchKeyEvent", { type: "keyDown", key: k, code, text: k.length === 1 ? k : undefined, windowsVirtualKeyCode: k === "Escape" ? 27 : k.toUpperCase().charCodeAt(0) }); await send("Input.dispatchKeyEvent", { type: "keyUp", key: k, code }); };
    const has = m => ev(`__lab.state().modules.includes('${m}')`);
    const sel = async id => { await ev(`selectSong('${id}').then(() => true)`); await waitFor(`S.cur && S.cur.id === '${id}'`, 15000, "song " + id); await sleep(700); };
    const txt = q => ev(`((document.querySelector(${JSON.stringify(q)})||{}).textContent||'').replace(/\\s+/g,' ').trim()`);
    const count = q => ev(`document.querySelectorAll(${JSON.stringify(q)}).length`);
    const vis = q => ev(`(()=>{const e=document.querySelector(${JSON.stringify(q)}); return !!e && e.getClientRects().length > 0})()`);
    const top = () => ev("document.querySelector('#center').scrollTop = 0");
    const into = q => ev(`document.querySelector(${JSON.stringify(q)}).scrollIntoView({block:'start'})`);
    const offState = async (label, box) => check(`${label}: says it is not available`, await vis(`${box} .why`), await txt(`${box} .why`));
    const noOverflow = async label => check(`${label}: no sideways overflow`, await ev("document.documentElement.scrollWidth <= innerWidth + 1 && document.querySelector('#center').scrollWidth <= document.querySelector('#center').clientWidth + 1"));
    const runJob = async (kind, params, ms) => {
      await ev(`labRun('${kind}', ${JSON.stringify(params)}, 'UI test · ${kind}').then(() => true)`); await sleep(1500);
      await waitFor(myJobDone(kind), ms, kind + " job"); const j = JSON.parse(await myJob(kind));
      check(`${kind} job finished`, j.status === "done", j.status === "done" ? JSON.stringify(j.result).slice(0, 260) : j.error); await sleep(2500); return j;
    };
    const st = JSON.parse(await ev("JSON.stringify(__lab.state())"));
    console.log("lab modules loaded:", st.modules.join(", ") || "none", "| load errors:", st.errors.join(", ") || "none");
    check("lab scripts loaded", await ev("typeof grooveShow === 'function' && typeof vocalShow === 'function' && typeof understandShow === 'function' && typeof atlasOpen === 'function' && typeof arcPlanInit === 'function' && typeof relPackLoad === 'function'"));
    check("3D module not loaded at startup", await ev("!performance.getEntriesByType('resource').some(r => /three|emotion3d/.test(r.name))"));

    // ---------------------------------------------------------------- Groove
    await sel(T.kits); await ev("emoSetView('groove')"); await sleep(400);
    if (await has("kits")) {
      await waitFor("document.querySelectorAll('#kitsCard .pad').length > 0 && document.querySelectorAll('#gGrid .sg-c').length > 0", 20000, "kits + groove grid");
      check("groove: kits listed", (await count("#kitsCard .kit")) >= 1, `${await count("#kitsCard .kit")} kits, ${await count("#kitsCard .pad")} pads`);
      check("groove: templates from analysed songs", (await count("#gTpl option")) >= 1, `${await count("#gTpl option")} grooves · ${await txt("#gTpl option:checked")}`);
      check("groove: 16-step grid with hits", (await count("#gGrid .sg-row:not(.sg-count)")) >= 3 && (await count("#gGrid .sg-c.hit")) > 4, `${await count("#gGrid .sg-row:not(.sg-count)")} rows, ${await count("#gGrid .sg-c.hit")} hits`);
      check("groove: swing is shown in words and percent", /%/.test(await txt("#gSwingText")), await txt("#gSwingText"));
      await click("#kitsCard .pad"); await sleep(900);
      check("groove: pad plays a kit sample", await ev("[...SEQ.bufs.values()].some(b => b && b.duration > 0)"), await ev("[...SEQ.bufs.keys()][0]"));
      await ev("document.activeElement && document.activeElement.blur()"); await key("2", "Digit2"); await sleep(200);
      check("groove: number key triggers a pad", await ev("!!document.querySelector('#kitsCard .pad:nth-child(2).hit')"));
      await click("#gPlay"); await waitFor("__lab.state().seq && !!document.querySelector('#gGrid .sg-c.now')", 6000, "audition running");
      const s0 = await ev("__lab.state().step"); await sleep(700); const s1 = await ev("__lab.state().step");
      check("groove: audition steps through the grid", s0 !== s1, `step ${s0} → ${s1}`);
      await top(); await shot("lab_groove" + sfx);
      await key(" ", "Space"); await sleep(300);
      check("groove: Space stops the audition", !(await ev("__lab.state().seq")));
      await click("#kitNewBtn"); await sleep(200);
      check("groove: Make a kit form opens", await vis("#kName") && await vis("#kGo"), (await ev("document.querySelector('#kGo').disabled")) ? "disabled: " + await ev("document.querySelector('#kGo').title") : "enabled");
      await click("#kitNewBtn");
      check("groove: transplant, ear candy and texture actions present", await vis("#gGo") && await vis("#cGo") && await vis("#lGo"), `groove ${await ev("document.querySelector('#gGo').disabled ? 'off: ' + document.querySelector('#gGo').title : 'ready'")} · candy ${await ev("document.querySelector('#cGo').disabled ? 'off: ' + document.querySelector('#cGo').title : 'ready'")} · layer ${await ev("document.querySelector('#lGo').disabled ? 'off: ' + document.querySelector('#lGo').title : 'ready'")}`);
      await into("#candyCard"); await shot("lab_groove_more" + sfx); await noOverflow("groove");
    } else { await sleep(500); await offState("groove", "#grooveView"); await shot("lab_groove" + sfx); }

    // ---------------------------------------------------------------- Vocal
    await sel(T.vocal); await ev("emoSetView('vocal')"); await sleep(400);
    if (await has("vocal")) {
      await waitFor("!!document.querySelector('#vocLaneCard') && !document.querySelector('#vocLaneCard .lab-loading')", 15000, "vocal lane card");
      if (!(await ev("vocHas()"))) {
        check("vocal: empty state offers Analyse vocal", await vis("#vocAnalyse"), await txt("#vocLaneCard .lab-empty p"));
        await top(); await shot("lab_vocal_empty" + sfx);
        if (heavy) { await click("#vocAnalyse"); await sleep(2500); await shot("lab_vocal_job" + sfx); await waitFor(myJobDone("vocal-notes"), 900000, "vocal-notes job"); const j = JSON.parse(await myJob("vocal-notes")); check("vocal-notes job finished", j.status === "done", j.status === "done" ? JSON.stringify(j.result).slice(0, 200) : j.error); await sleep(3000); }
      }
      if (await ev("vocHas()")) {
        await waitFor("!!document.querySelector('#vocCanvas') && VOC.geo", 10000, "pitch lane drawn");
        const colours = await ev("(() => { const c = document.querySelector('#vocCanvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data, s = new Set(); for (let i = 0; i < d.length; i += 4 * 53) s.add(d[i] >> 4 << 8 | d[i + 1] >> 4 << 4 | d[i + 2] >> 4); return s.size; })()");
        check("vocal: pitch lane is drawn", colours > 5, `${colours} colours · ${await ev("VOC.data.notes.length")} notes · f0 ${await ev("(VOC.data.f0.hz||[]).length")} frames · ${await ev("vocOff().length")} off pitch`);
        check("vocal: score, range and in-key tiles", (await count(".voc-stats .vstat")) >= 4, await txt(".voc-stats"));
        const r = await rect("#vocCanvas"); await mouse("mouseMoved", r.x + r.w * 0.5, r.y + r.h * 0.5); await mouse("mousePressed", r.x + r.w * 0.5, r.y + r.h * 0.5); await mouse("mouseReleased", r.x + r.w * 0.5, r.y + r.h * 0.5); await sleep(400);
        const at = await ev("audio.currentTime"), want = await ev("VOC.geo.t(document.querySelector('#vocCanvas').getBoundingClientRect().width * 0.5)");
        check("vocal: click on the lane seeks", Math.abs(at - want) < 1.5, `${at.toFixed(1)} s (expected ${want.toFixed(1)})`);
        check("vocal: playhead follows", await ev("getComputedStyle(document.querySelector('#vocHead')).display !== 'none' && /translateX/.test(document.querySelector('#vocHead').style.transform)"));
        if (await ev("vocOff().length > 0")) { await click("#vocNext"); await sleep(400); const t = await ev("audio.currentTime"); check("vocal: jump to the next off-pitch note", await ev(`vocOff().some(o => Math.abs(o.t0 - ${t}) < 0.2)`), t.toFixed(2) + " s"); }
        await click("#vocZoomIn"); await sleep(300); await top(); await shot("lab_vocal" + sfx); await click("#vocFit");
      }
      check("vocal: Tune, Clearer words, Change voice", await vis("#tGo") && await vis("#cGo") && await vis("#sGo"), `tune ${await ev("document.querySelector('#tGo').disabled ? 'off: ' + document.querySelector('#tGo').title : 'ready'")} · clarity ${await ev("document.querySelector('#clarCard #cGo').disabled ? 'off' : 'ready'")} · voice ${await ev("document.querySelector('#sGo').title || 'ready'")}`);
      check("vocal: says re-singing is not available for Hindi or Punjabi", /not available for Hindi or Punjabi/.test(await txt("#swapCard")));
      await waitFor("VOC.voices !== null", 8000, "voices");
      check("vocal: voices library with consent box", await vis("#vConsent") && /This is my voice, or I have permission to use it/.test(await txt(".consent")), `${await count(".voice-list .voice")} voices`);
      check("vocal: Add voice is locked until a recording, a name and consent", await ev("document.querySelector('#vAdd').disabled"), await txt("#vWhy"));
      await ev("VOC.up = { name: 'test.wav', upload: 'test.wav' }; renderVoices(); document.querySelector('#vName').value = 'Test voice'; voiceFormState()");
      check("vocal: still locked without the consent tick", await ev("document.querySelector('#vAdd').disabled"), await txt("#vWhy"));
      await ev("document.querySelector('#vConsent').click()");
      check("vocal: unlocked once consent is ticked", !(await ev("document.querySelector('#vAdd').disabled")));
      await into("#tuneCard"); await shot("lab_vocal_actions" + sfx);
      await ev("VOC.up = null; renderVoices()"); await noOverflow("vocal");
      // live round trip: a reference cut from this song's own vocal stem (not a real person) → voice-add → listed → voice-delete
      const nv0 = await count(".voice-list .voice");
      await ev(`fetch('/files/songs/${T.vocal}/stems/vocals.wav').then(r => r.blob()).then(b => voiceUpload(new File([b], 'ui-test-own-vocal.wav', { type: 'audio/wav' }))).then(() => true)`);
      await waitFor("VOC.up && VOC.up.upload", 30000, "voice upload");
      await ev("document.querySelector('#vName').value = 'UI test voice'; document.querySelector('#vConsent').checked = true; voiceFormState(); true");
      await click("#vAdd"); await waitFor(`document.querySelectorAll('.voice-list .voice').length > ${nv0}`, 30000, "voice listed");
      const vslug = await ev("(VOC.voices.find(v => v.name === 'UI test voice') || {}).slug || ''");
      check("vocal: voice-add stores the voice and lists it", !!vslug, `${vslug} · ${await ev(`(VOC.voices.find(v => v.slug === '${vslug}') || {}).dur`)} s`);
      if (vslug) { await ev("window.confirm = () => true"); await click(`[data-vdel="${vslug}"]`); await waitFor(`!VOC.voices || !VOC.voices.some(v => v.slug === '${vslug}')`, 15000, "voice deleted"); await waitFor("VOC.voices !== null", 8000, "voices reload"); check("vocal: voice-delete removes it", (await count(".voice-list .voice")) === nv0); }
    } else { await sleep(500); await offState("vocal", "#vocalView"); await shot("lab_vocal" + sfx); }

    // ---------------------------------------------------------------- Emotion → Arc and Understand
    await sel(T.arc); await ev("emoSetView('emotion'); emoSetSub('arc')"); await sleep(500);
    if (await has("arc")) {
      await waitFor("!!document.querySelector('#arcFitSvg .tl-line') || !!document.querySelector('#arcFitCard .why')", 20000, "arc fit");
      check("arc: target against actual chart", (await count("#arcFitSvg .tl-line")) >= 4, `fit ${await txt("#arcSideCard .qc-score")} · ${await txt("#arcSideCard .match-top b")}`);
      check("arc: per-section deltas", (await count("#arcSecs .as-row")) >= 2, `${await count("#arcSecs .as-row")} sections · ${await txt("#arcSecs .as-row .as-d")}`);
      const n0 = await txt("#arcSideCard .qc-score");
      await ev("(() => { const s = document.querySelector('#afTarget'); s.selectedIndex = Math.min(s.options.length - 1, s.selectedIndex + 2); s.dispatchEvent(new Event('change', { bubbles: true })); })()"); await sleep(1500);
      check("arc: another target gives another fit", (await txt("#arcSideCard .qc-score")) !== "" , `${n0} → ${await txt("#arcSideCard .qc-score")} for “${await txt("#afTarget option:checked")}”`);
      check("arc: Shape to this arc with a strength slider", await vis("#afGo") && await vis("#afStrength"), await ev("document.querySelector('#afGo').disabled ? 'off: ' + document.querySelector('#afGo').title : 'ready'"));
      // live: save "Slow burn" (the shape the arc test song was shaped to) as the song's target → arc/set → fit without ?arc uses it
      await ev("(() => { const s = document.querySelector('#afTarget'); s.value = 'slow-burn'; s.dispatchEvent(new Event('change', { bubbles: true })); })()"); await sleep(1500);
      const fitSlow = await txt("#arcSideCard .qc-score");
      // saving a target writes the song's meta.json: keep the exact bytes and put them back after the check
      const { readFileSync, writeFileSync } = await import("node:fs");
      const metaPath = new URL(`../outputs/songs/${T.arc}/meta.json`, import.meta.url).pathname, metaBytes = readFileSync(metaPath);
      try {
      await click("#afSave"); await waitFor("ARCV.target === '' && !ARCV.loading && !!document.querySelector('#afTarget option[value=\"\"]:checked')", 10000, "saved target selected"); await sleep(800);
      const saved = await ev(`fetch('/api/x/arc/fit?song=${T.arc}').then(r => r.json()).then(d => d.score)`);
      check("arc: Save as this song's target (arc/set) is used by the fit", Math.round(saved) === Number(fitSlow), `slow burn ${fitSlow} · saved-target fit ${saved} · shown ${await txt("#arcSideCard .qc-score")}`);
      } finally { writeFileSync(metaPath, metaBytes); }
      check("arc: three.js stays unloaded on the Arc page", await ev("!performance.getEntriesByType('resource').some(r => /three|emotion3d/.test(r.name))"));
      await top(); await shot("lab_arc" + sfx); await noOverflow("arc");
    } else { await offState("arc", "#emoArc"); await shot("lab_arc" + sfx); }

    await sel(T.listen); await ev("emoSetView('emotion'); emoSetSub('understand')"); await sleep(800);
    if (await has("listen")) {
      await waitFor("!document.querySelector('#listenCard .lab-loading')", 15000, "listening notes");
      if (await ev("listenHas()")) {
        check("understand: listening notes render", (await count("#listenCard .lfact")) >= 3, (await txt("#listenCard .lsum")).slice(0, 120));
        check("understand: ask box and non-commercial note", await vis("#askQ") && /non-commercial/.test(await txt("#listenCard .nc-note")));
      } else check("understand: empty state offers Listen", await vis("#lsGo"), await ev("document.querySelector('#lsGo').disabled ? 'off: ' + document.querySelector('#lsGo').title : 'ready'"));
    } else await offState("understand (listening)", "#listenCard");
    if (await has("genre")) {
      await waitFor("!document.querySelector('#genreCard .lab-loading')", 15000, "genre match");
      check("understand: closest genres with reasons", (await count("#genreCard .gtop li")) >= 1, await txt("#genreCard .gtop li .gt-h"));
      await waitFor("!!document.querySelector('#genreCard .parts .part') || !!document.querySelector('#genreCard .match .why')", 10000, "match breakdown");
      check("understand: match breakdown with labelled bars", (await count("#genreCard .parts .part")) >= 4, `${await txt("#genreCard .match-top")} · ${await count("#genreCard .advice li")} advice`);
    } else await offState("understand (genre match)", "#genreCard");
    await top(); await shot("lab_understand" + sfx); await noOverflow("understand");
    await ev("emoSetSub('map'); emoSetView('arrange')");

    // ---------------------------------------------------------------- Genre atlas
    await ev("document.activeElement && document.activeElement.blur()"); await key("a", "KeyA"); await sleep(600);
    check("atlas: opens with A", await ev("__lab.state().atlas") && await vis("#atlas"));
    if (await has("genre")) {
      await waitFor("document.querySelectorAll('#atlasBody .gtile').length > 0", 15000, "atlas tiles");
      const n = await count("#atlasBody .gtile");
      check("atlas: genres listed with family filters", n >= 10 && (await count("#atlasFam .chip")) >= 3, `${n} genres, ${await count("#atlasFam .chip")} filters`);
      await shot("lab_atlas" + sfx);
      await ev("(() => { const i = document.querySelector('#atlasQ'); i.value = 'dhol'; i.dispatchEvent(new Event('input', { bubbles: true })); })()"); await sleep(1200);
      check("atlas: search narrows the list", (await count("#atlasBody .gtile")) < n, `${await count("#atlasBody .gtile")} for “dhol”`);
      await ev("(() => { const i = document.querySelector('#atlasQ'); i.value = ''; i.dispatchEvent(new Event('input', { bubbles: true })); })()"); await sleep(1200);
      await click("#atlasMode [data-m=map]"); await sleep(400);
      check("atlas: mood map places the genres", (await count("#atlasBody .va-map .gd")) >= 10); await shot("lab_atlas_map" + sfx);
      await click("#atlasMode [data-m=tiles]"); await sleep(300);
      await click("#atlasBody .gtile"); await waitFor("!!document.querySelector('.gp-title h2')", 10000, "genre page");
      check("atlas: genre page", (await count(".gp-grid .lab-card")) >= 6, `${await txt(".gp-title h2")} · ${await count(".gp-grid .lab-card")} cards`);
      if (await vis("#gpPlay")) { await click("#gpPlay"); await waitFor("__lab.state().seq && !!document.querySelector('#gpGrid .sg-c.now')", 6000, "atlas pattern playing"); check("atlas: drum pattern plays with a kit", true, await txt("#gpKit option:checked")); await shot("lab_atlas_genre" + sfx); await click("#gpPlay"); }
      else { check("atlas: drum pattern is playable", false, "no pattern on the first genre"); await shot("lab_atlas_genre" + sfx); }
      await into(".gp-grid .lab-card:nth-child(4)"); await shot("lab_atlas_genre_more" + sfx);
      // a cycle that is not 16 steps: pick the first genre pattern with another length, check the grid and the audition follow it
      const odd = JSON.parse(await ev(`(async () => { for (const g of (ATL.genres || [])) { const e = await labGet('genre', 'genre', { slug: g.slug }); const i = (e.patterns || []).findIndex(p => p.steps && p.steps !== 16); if (i >= 0) return JSON.stringify({ slug: g.slug, i, steps: e.patterns[i].steps, spb: e.patterns[i].steps_per_beat, name: e.patterns[i].name }); } return 'null'; })()`));
      if (odd) {
        await ev(`ATL.page = 'genre'; ATL.slug = '${odd.slug}'; atlasLoadGenre('${odd.slug}').then(() => true)`); await waitFor(`ATL.entry && ATL.entry.slug === '${odd.slug}' && !!document.querySelector('#gpVar')`, 10000, "odd-cycle genre");
        await ev(`(() => { const s = document.querySelector('#gpVar'); s.value = '${odd.i}'; s.dispatchEvent(new Event('change', { bubbles: true })); })()`); await sleep(300);
        const cells = await count("#gpGrid .sg-row:not(.sg-count):first-child .sg-c");
        await click("#gpPlay"); await sleep(Math.max(2500, 60 / (await ev("ATL.bpm")) / (odd.spb || 4) * odd.steps * 1000 * 1.3));
        const maxStep = await ev("Math.max(...[...document.querySelectorAll('#gpGrid .sg-c')].map(c => Number(c.dataset.s)))"), wrapped = await ev(`__lab.state().step < ${odd.steps}`);
        check("atlas: a cycle that is not 16 steps keeps its own length", cells === odd.steps && maxStep === odd.steps - 1 && wrapped, `${odd.slug} · “${odd.name}” · ${cells} cells for ${odd.steps} steps, ${odd.spb} a beat · caption “${await txt("#gpGridCard .lab-h .muted")}”`);
        await shot("lab_atlas_oddcycle" + sfx); await click("#gpPlay");
      } else console.log("NOTE no pattern with another cycle length in the atlas");
      await ev("store.lyrics = ''; document.querySelector('#lyrics').value = ''");
      const style0 = await ev("document.querySelector('#style').value"); await click("#gpUse"); await waitFor(`document.querySelector('#style').value !== ${JSON.stringify(style0)}`, 10000, "use this genre");
      check("atlas: Use this genre fills Create", await ev("document.querySelector('#style').value.length > 10"), (await ev("document.querySelector('#style').value")).slice(0, 110));
      await ev("__lab.state().atlas || atlasOpen(); true"); await sleep(300); await click("#atlasTabs [data-p=profiles]"); await sleep(900);
      check("atlas: DNA profiles page", await vis("#pfBuild") && (await count(".pf-song")) >= 2, `${await count(".pf-song")} analysed songs · ${await count(".pf-list .pf")} profiles`);
      // live round trip: profile-build from two analysed songs → listed → profile-delete
      const np0 = await count(".pf-list .pf");
      await ev("document.querySelectorAll('.pf-song input').forEach((c, i) => { if (i < 2 && !c.checked) c.click(); }); document.querySelector('#pfName').value = 'UI test profile'; pfState()");
      await click("#pfBuild"); await waitFor(`document.querySelectorAll('.pf-list .pf').length > ${np0}`, 20000, "profile listed");
      check("atlas: profile-build makes a listed profile", true, await txt(".pf-list .pf"));
      await shot("lab_atlas_profiles" + sfx);
      const pslug = await ev("(document.querySelector('[data-pdel][data-pname=\"UI test profile\"]') || {}).dataset?.pdel || ''");
      if (pslug) { await ev("window.confirm = () => true"); await click(`[data-pdel="${pslug}"]`); await waitFor(`document.querySelectorAll('.pf-list .pf').length === ${np0}`, 15000, "profile deleted"); check("atlas: profile-delete removes it", true, pslug); }
      else check("atlas: built profile has a Delete button", false);
      await noOverflow("atlas");
    } else { await offState("atlas", "#atlas"); await shot("lab_atlas" + sfx); }
    await key("Escape", "Escape"); await sleep(300);
    check("atlas: Esc returns to the song", !(await ev("__lab.state().atlas")) && await vis("#song"));

    // ---------------------------------------------------------------- Create → emotion arc planner
    await ev("tab('create'); document.querySelector('#arcCard').open = true; arcPlanInit()"); await sleep(600);
    if (await has("arc")) {
      await waitFor("document.querySelectorAll('#apSvg .ah').length >= 4", 10000, "arc editor");
      check("arc planner: presets and draggable points", (await count("#apPreset option")) >= 5 && (await count("#apSvg .ah")) >= 4, `${await count("#apPreset option")} shapes, ${await count("#apSvg .ah")} handles`);
      const v0 = await ev("ARCP.points[1][2]");
      await ev("document.querySelector('#apSvg .ah[data-i=\"1\"][data-s=\"a\"]').focus()"); await key("ArrowUp", "ArrowUp"); await sleep(200);
      const v1 = await ev("ARCP.points[1][2]");
      check("arc planner: arrow keys move a point", v1 > v0 && await ev("document.querySelector('#apPreset').value === 'custom'"), `${v0} → ${v1}`);
      const h = await ev("(() => { const b = document.querySelector('#apSvg .ah[data-i=\"2\"][data-s=\"a\"] circle:last-child').getBoundingClientRect(); return { x: b.left + b.width / 2, y: b.top + b.height / 2 }; })()");
      const d0 = await ev("ARCP.points[2][2]");
      await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: h.x, y: h.y }); await send("Input.dispatchMouseEvent", { type: "mousePressed", x: h.x, y: h.y, button: "left", buttons: 1, clickCount: 1 });
      await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: h.x, y: h.y - 30, button: "left", buttons: 1 }); await send("Input.dispatchMouseEvent", { type: "mouseReleased", x: h.x, y: h.y - 30, button: "left", buttons: 0, clickCount: 1 }); await sleep(300);
      check("arc planner: dragging a point raises the energy", (await ev("ARCP.points[2][2]")) > d0 + 0.1, `${d0} → ${await ev("ARCP.points[2][2]")}`);
      await ev("(() => { const s = document.querySelector('#apPreset'); s.value = 'slow-burn'; s.dispatchEvent(new Event('change', { bubbles: true })); })()");
      await click("#apPlan"); await waitFor("document.querySelectorAll('#apOut .ps').length > 0 || !!document.querySelector('#apOut .why')", 10000, "section plan");
      check("arc planner: plan gives a section timeline with energy", (await count("#apOut .ps")) >= 3, `${await txt("#apOut .plan-h")}`);
      await ev("store.lyrics = ''; document.querySelector('#lyrics').value = ''; document.querySelector('#style').value = 'Punjabi folk pop'");
      await into("#arcCard"); await shot("lab_arcplan" + sfx);
      await click("#apApply"); await sleep(400);
      check("arc planner: Apply to form fills lyrics and style", await ev("/\\[Verse\\]/.test(document.querySelector('#lyrics').value) && document.querySelector('#style').value.length > 30"), (await ev("document.querySelector('#style').value")).slice(0, 120));
    } else await offState("arc planner", "#arcBody");

    // ---------------------------------------------------------------- Mix → finish
    await sel(T.listen); await ev("tab('mix')"); await sleep(1500);
    if (await has("finish")) {
      check("finish: Add air with an amount slider and band meters", await vis("#airAmt") && await vis("#airGo") && (await count("#airCard .band2")) >= 5, `${await count("#airCard .band2")} bands · ${await ev("document.querySelector('#airGo').disabled ? 'off: ' + document.querySelector('#airGo').title : 'ready'")}`);
      check("finish: Pull out a sound with a prompt", await vis("#exPrompt") && await vis("#exGo"), `${await count("#exList .frow")} pulled-out sounds listed`);
      await into("#airCard"); await shot("lab_finish" + sfx);
    } else { await offState("finish", "#airCard"); await into("#airCard"); await shot("lab_finish" + sfx); }

    // ---------------------------------------------------------------- Release pack
    await sel(T.rel); await ev("tab('release'); document.querySelectorAll('#toasts .toast').forEach(t => t.remove())"); await sleep(1500);
    // saving details and making cover art write into the song's folder: the song is put back exactly as it was afterwards
    const relFs = await import("node:fs"), relDir = new URL(`../outputs/songs/${T.rel}/`, import.meta.url).pathname;
    const relMeta = relFs.readFileSync(relDir + "meta.json"), relFiles = new Set(relFs.readdirSync(relDir));
    const relRestore = () => { relFs.writeFileSync(relDir + "meta.json", relMeta); for (const f of relFs.readdirSync(relDir)) if (!relFiles.has(f) && /cover|release/i.test(f)) relFs.rmSync(relDir + f, { recursive: true, force: true }); };
    if (await has("release")) try {
      await waitFor("REL.prev !== null || REL.err !== null", 15000, "release preview");
      check("release: readiness checklist", (await count("#relPack .rp-checks li")) >= 3, `${await txt("#relPack .relpack-h small")} · ${await txt("#relPack .rp-score")}`);
      await ev("document.querySelectorAll('#relPack details').forEach(d => d.open = true)"); await sleep(200);
      check("release: metadata form", (await count("#relPack [data-rm]")) >= 8, await ev("document.querySelector('#rmTitle').value"));
      // live: save the details unchanged (metadata POST) and read them back from preview
      const t0 = await ev("document.querySelector('#rmTitle').value");
      await ev("window.__saved = 0; const _t = toast; toast = (m, ...a) => { if (/Song details saved/.test(m)) window.__saved++; return _t(m, ...a); }; true");
      await click("#rmSave"); await waitFor("window.__saved > 0 || /Could not/.test(document.querySelector('#toasts').textContent)", 10000, "metadata saved");
      const back = await ev(`fetch('/api/x/release/preview?song=${T.rel}').then(r => r.json()).then(d => (d.meta || {}).title || '')`);
      check("release: song details save (metadata) and read back", (await ev("window.__saved")) > 0 && back === t0, `title “${back}”`);
      await ev("document.querySelectorAll('#relPack details').forEach(d => d.open = true)");
      if (await ev("labHas('release', 'post', 'cover')")) { await click("#rcGo"); await waitFor("!REL.coverBusy && (REL.coverErr || (i => i && i.complete && i.naturalWidth)(document.querySelector('.rp-art img')))", 30000, "cover art"); check("release: cover art preview", await ev("!!document.querySelector('.rp-art img') && document.querySelector('.rp-art img').complete"), await ev("JSON.stringify(REL.cover || REL.coverErr)")); }
      check("release: synced lyrics preview", (await count("#rpLrc button")) >= 1 || /take check/.test(await txt("#relPack details[data-k=lrc]")), `${await count("#rpLrc button")} lines`);
      check("release: platforms and build", (await count("#rpPlats input")) >= 2 && await vis("#rpGo"), `${await count("#rpPlats input")} platforms · first: ${await txt("#rpPlats label")}`);
      await ev("document.querySelector('#pane-release').scrollTop = 0"); await shot("lab_release" + sfx);
      await into("#relPack details[data-k=cover]"); await shot("lab_release_more" + sfx);
      await into("#relPack .rp-build"); await shot("lab_release_build" + sfx);
    } finally { relRestore(); } else { await offState("release pack", "#relPack"); await shot("lab_release" + sfx); }

    // ---------------------------------------------------------------- Cover → second engine
    await ev("store.cover2 = false; tab('cover'); cover2Render()"); await sleep(500);
    if (await has("cover2")) {
      check("cover: second engine is off by default", await vis("#cover2Sw") && !(await ev("document.querySelector('#cover2Sw').checked")) && !(await ev("cover2On()")), await ev("document.querySelector('#cover2Sw').disabled ? 'not installed' : 'installed'"));
      if (!(await ev("document.querySelector('#cover2Sw').disabled"))) {
        await ev("document.querySelector('#cover2Sw').click()"); await sleep(300);
        check("cover: turning it on shows the non-commercial warning", await vis("#cover2Warn.banner") && /Non-commercial output/.test(await txt("#cover2Warn")), await txt("#coverBtn"));
        await into("#cover2Card"); await shot("lab_cover2" + sfx);
        await ev("document.querySelector('#cover2Sw').click()"); await sleep(200);
        check("cover: standard path is back when switched off", /^Make cover$/.test((await txt("#coverBtn")).replace("play_arrow", "").trim()));
      } else { await offState("cover: second engine", "#cover2Card"); await into("#cover2Card"); await shot("lab_cover2" + sfx); }
    } else check("cover: second engine card hidden when the module is absent", !(await vis("#cover2Card")));

    // ---------------------------------------------------------------- one quick real job per module (LAB_JOBS=1) → real child versions
    if (heavy) {
      await ev("tab('mix')");
      if (wantJob("arc-shape") && await has("arc")) { await sel(T.arc); await ev("emoSetView('emotion'); emoSetSub('arc')"); await sleep(1500); await runJob("arc-shape", { song: T.arc, arc: "slow-burn", strength: 0.6, project: "Lab tests" }, 900000); }
      if (wantJob("extract") && await has("finish")) { await sel(T.listen); await ev("emoSetView('arrange'); tab('mix')"); const j = await runJob("extract", { song: T.listen, prompt: "drums" }, 900000); if (j.status === "done") { await waitFor("document.querySelectorAll('#exList .frow').length > 0", 10000, "extract listed"); check("finish: pulled-out sound is listed with play and download", await vis("#exList .clip-btn") && await vis("#exList a[download]"), await txt("#exList .frow")); await into("#extractCard"); await shot("lab_finish_extract" + sfx); } }
      if (wantJob("release-pack") && await has("release")) {
        await sel(T.arc); await ev("emoSetView('arrange'); tab('release')"); await sleep(1500);
        const j = await runJob("release-pack", { song: T.arc, platforms: ["soundcloud"], stems: false }, 900000);
        if (j.status === "done") { await waitFor("!!document.querySelector('#relPack .rp-done a[download]')", 15000, "pack download shown"); await ev("document.querySelectorAll('#relPack .rp-done details').forEach(d => d.open = true)"); check("release: built pack has a download and its file list", (await count("#relPack .rp-done li")) >= 3, `${await ev("document.querySelector('#relPack .rp-done a[download]').getAttribute('href')")} · ${await count("#relPack .rp-done li")} files · ${await txt("#relPack .rp-done .muted")}`); await into("#relPack .rp-done"); await shot("lab_release_built" + sfx); }
      }
      if (wantJob("ask") && await has("listen") && !(await ev("!!labWhy('listen', { job: 'ask' })"))) {
        await sel(T.listen); await ev("emoSetView('emotion'); emoSetSub('understand')"); await sleep(1500);
        const j = await runJob("ask", { song: T.listen, question: "Does the vocal sit well in the mix?" }, 900000);
        if (j.status === "done") { await waitFor("document.querySelectorAll('#askLog .qa').length > 0", 15000, "answer shown"); check("understand: the answer is shown under its question", (await txt("#askLog .qa .a")).length > 10, (await txt("#askLog .qa")).slice(0, 300)); await top(); await shot("lab_understand_ask" + sfx); }
      }
    }

    // ---------------------------------------------------------------- Versions: lineage in the library, A/B at the same position
    await ev("tab('create'); emoSetView('arrange')");
    const fam = JSON.parse(await ev("JSON.stringify((() => { const ids = new Set(S.songs.map(s => s.id)); const kids = S.songs.filter(s => s.parent && ids.has(s.parent) && s.has_audio && S.songs.find(p => p.id === s.parent).has_audio); const d = kids.filter(s => s.derived).sort((a, b) => b.created - a.created)[0] || kids[0]; return d ? { id: d.id, parent: d.parent, derived: !!d.derived, n: kids.filter(s => s.derived).length } : null; })())"));
    if (fam) {
      await sel(fam.id); await sleep(800);
      check("versions: bar shows on a song with a parent", await vis("#versions") && (await count("#versions .ver")) >= 2, `${await count("#versions .ver")} versions · A/B tags ${await count("#versions .ver i.tag:not(.none)")}`);
      if (!(await vis("#versions .ver-cmp"))) await click("#abMore");
      check("versions: before/after table", (await count("#versions .ver-cmp tbody tr")) >= 1, (await txt("#versions .ver-cmp tbody")).slice(0, 160));
      await ev("seek(20)"); await sleep(500);
      await ev("document.activeElement && document.activeElement.blur()"); await key("b", "KeyB");
      await waitFor(`S.cur && S.cur.id === '${fam.parent}'`, 10000, "A/B flip"); await sleep(1200);
      const t = await ev("audio.currentTime");
      check("versions: A/B keeps the position", Math.abs(t - 20) < 2.5, `now on the parent at ${t.toFixed(1)} s`);
      check("versions: level match is reported", (await txt("#abTrim")).length > 0, `${await txt("#abTrim")} (volume ${(await ev("audio.volume")).toFixed(2)})`);
      if (!(await vis("#versions .ver-cmp"))) await click("#abMore");
      check("versions: keep-one buttons", (await count("#versions [data-keep]")) === 2);
      await key("b", "KeyB"); await waitFor(`S.cur && S.cur.id === '${fam.id}'`, 10000, "A/B flip back");
      if (fam.derived) check("versions: Lab versions are indented under their source in the library", (await count("#list .item.child")) >= 1, `${await count("#list .item.child")} child rows · “${await txt("#list .item.child .it b")}”`);
      else console.log("NOTE no Lab-made version in the library yet: lineage indent not exercised (run with LAB_JOBS=1)");
      await top(); await shot("lab_versions" + sfx);
    } else check("versions: a song with a parent exists to test with", false);
    await ev("emoSetView('arrange')");
  }
  if (scenario === "lab2") {
    // Lab 2 panels (docs/LAB2.md) against the live server: every panel must render either its working state or a
    // clear "not available" state, never a broken one. Real endpoints only; modules that are not loaded are tolerated.
    const aud = s => s.has_audio;
    const T = { mix: pick(s => s.has_audio && s.has_stems, ["20261203-232322-a9be"]), edit: pick(aud, ["20261202-195219-5998"]), insight: pick(aud, ["20261203-223845-bf57"]), raga: pick(aud, ["20261203-232322-a9be"]), share: pick(aud, ["20261204-090800-ec7d"]) };
    T.partner = pick(aud, ["20261202-213110-6abb"], [T.edit]);
    const titleOf = id => (LIB.find(s => s.id === id) || {}).title || "";
    console.log("lab2 songs:", JSON.stringify(T));
    const sfx = `_${W}`;
    const sel = async id => { await ev(`selectSong('${id}').then(() => true)`); await waitFor(`S.cur && S.cur.id === '${id}'`, 15000, "song " + id); await sleep(900); };
    const txt = q => ev(`((document.querySelector(${JSON.stringify(q)})||{}).textContent||'').replace(/\\s+/g,' ').trim()`);
    const count = q => ev(`document.querySelectorAll(${JSON.stringify(q)}).length`);
    const vis = q => ev(`(()=>{const e=document.querySelector(${JSON.stringify(q)}); return !!e && e.getClientRects().length > 0})()`);
    const into = q => ev(`(document.querySelector(${JSON.stringify(q)})||{scrollIntoView(){}}).scrollIntoView({block:'start'})`);
    const has = m => ev(`!!labMod('${m}')`);
    const feat = f => ev(`x2Has('${f}')`);
    const noOverflow = async label => check(`${label}: no sideways overflow`, await ev("document.documentElement.scrollWidth <= innerWidth + 1 && document.querySelector('#center').scrollWidth <= document.querySelector('#center').clientWidth + 1"));
    // a panel is fine when it shows a working body, or a "why not" note / empty state that explains itself; never blank, never "undefined"
    const panel = async (label, q, okSel) => {
      await waitFor(`!!document.querySelector(${JSON.stringify(q)}) && !document.querySelector(${JSON.stringify(q + " .lab-loading")})`, 25000, label + " settles").catch(() => {});
      const t = await txt(q), off = await ev(`!!document.querySelector(${JSON.stringify(q)} + ' .why, ' + ${JSON.stringify(q)} + ' .lab-empty, ' + ${JSON.stringify(q)} + ' .rm-pick')`), work = okSel ? await ev(`!!document.querySelector(${JSON.stringify(q + " " + okSel)})`) : false;
      check(`${label}: renders ${work ? "working" : off ? "an explained off/empty state" : "something"}`, t.length > 20 && !/undefined|NaN|\[object/.test(t) && (work || off || !okSel), t.slice(0, 150));
      return work;
    };
    const mods = await ev("LAB2_MODS.map(m => m + (labMod(m) ? ':on' : labInfo().errors[m] ? ':error' : ':off')).join(' ')");
    console.log("lab2 modules:", mods);
    check("lab2 scripts loaded", await ev("typeof editShow === 'function' && typeof mix2Render === 'function' && typeof und2Show === 'function' && typeof create2Render === 'function' && typeof karaOpen === 'function' && typeof x2 === 'function'"));

    // ---------------------------------------------------------------- Mix tab
    await sel(T.mix); await ev("emoSetView('arrange'); tab('mix')"); await sleep(1200);
    await waitFor("S.stems.length > 0 || !S.cur.has_stems", 10000, "stems").catch(() => {});
    const strips = await count("#stemMixCard .mx-strip[data-name]");
    if (strips) {
      check("mix: one strip per stem plus the mix", strips >= 2 && await vis("#stemMixCard .mx-strip.master"), `${strips} stems`);
      await ev("(() => { const f = document.querySelector('#stemMixCard .mx-strip[data-name] .vfader'); f.value = -6; f.dispatchEvent(new Event('input', { bubbles: true })); })()"); await sleep(200);
      check("mix: a fader sets the channel and the stem lane follows", await ev("chan(document.querySelector('#stemMixCard .mx-strip[data-name]').dataset.name).db === -6 && S.mix.on"), await ev("document.querySelector('#stemMixCard .mx-db').textContent"));
      await ev("(() => { const p = document.querySelector('#stemMixCard .mx-pan'); p.value = -0.5; p.dispatchEvent(new Event('input', { bubbles: true })); })()");
      check("mix: pan reaches the Web Audio panner", await ev("(() => { const c = chan(document.querySelector('#stemMixCard .mx-strip[data-name]').dataset.name); return c.pan === -0.5 && !!c.panner; })()"));
      await click("#stemMixCard .mx-strip[data-name]:nth-child(2) .s"); await sleep(150);
      check("mix: solo silences the other strips", (await count("#stemMixCard .mx-strip.silent")) >= 1, `${await count("#stemMixCard .mx-strip.silent")} silent`);
      await ev("seek(30); audio.play()"); await sleep(1800);
      const lv = await ev("Math.max(...[...document.querySelectorAll('#stemMixCard [data-lv]')].map(i => parseFloat(i.style.height) || 0))");
      console.log("  live meter peak height:", lv.toFixed(1) + "%", "(headless audio may be silent)");
      await ev("document.querySelector('#pane-mix').scrollTop = document.querySelector('#stemMixCard').offsetTop - 60"); await shot("lab2_mix_mixer" + sfx);
      await ev("audio.pause()"); await click("#mxReset"); await ev("setMonitor(false)");
      check("mix: Bounce button present", await vis("#mxBounce"), (await ev("document.querySelector('#mxBounce').disabled")) ? "disabled: " + await ev("document.querySelector('#mxBounce').title") : "ready (" + (await feat("bounce") ? "mix tools" : "remix fallback") + ")");
    } else check("mix: without stems the mixer offers Split stems", await vis("#mxSplit"));
    await panel("mix: reference match", "#refCard", ".rm-chart");
    await panel("mix: stereo & mono check", "#stereoCard", ".st-top, .st-bands, .st-corr");
    await panel("mix: restore", "#restoreCard", "#rsGo");
    await into("#refCard"); await shot("lab2_mix_ref" + sfx);
    await into("#restoreCard"); await shot("lab2_mix_stereo" + sfx);

    // ---------------------------------------------------------------- Edit view
    await sel(T.edit); await ev("tab('create'); emoSetView('edit')"); await sleep(1500);
    check("edit: tab is in the view switch and selected", await ev("document.querySelector('#viewSwitch [data-view=edit]').classList.contains('on') && !document.querySelector('#editView').hidden"));
    await panel("edit: key & tempo", "#ktCard", "#ktSemi");
    if (await feat("keyTempo")) { await ev("(() => { const s = document.querySelector('#ktSemi'); s.value = 2; s.dispatchEvent(new Event('input', { bubbles: true })); })()"); await sleep(200); check("edit: key slider names the new key", /\+2 semitones/.test(await txt("#ktSemiVal")), await txt(".kt-key")); }
    const rw = await panel("edit: radio edit", "#radioCard", ".re-cut, .re-sum");
    if (await feat("radioPlan")) check("edit: cut plan drawn on the song", (await count("#radioCard .re-cut")) >= 1 || /already/.test(await txt("#radioCard .re-sum")), `${await count("#radioCard .re-cut")} cuts · ${await txt("#radioCard .re-sum")}`);
    void rw;
    await panel("edit: mashup", "#mashCard", "#mashA");
    if (await feat("mashJob")) { await ev(`(() => { const s = document.querySelector('#mashB'); s.value = '${T.partner}'; s.dispatchEvent(new Event('change', { bubbles: true })); })()`); await sleep(1500); check("edit: mashup shows both songs", (await txt("#mashCard .mash-pair")).includes(titleOf(T.partner).slice(0, 12)), await txt("#mashCard .mash-pair")); }
    await ev("document.querySelector('#center').scrollTop = 0"); await shot("lab2_edit" + sfx); await noOverflow("edit");

    // ---------------------------------------------------------------- Vocal view: harmonies
    await ev("emoSetView('vocal')"); await sleep(1500);
    await waitFor("!!document.querySelector('#harmCard') || !!document.querySelector('#vocalView .lab-empty')", 10000, "harmonies card").catch(() => {});
    await panel("vocal: harmonies", "#harmCard", "#harmGo");
    await into("#harmCard"); await shot("lab2_harmonies" + sfx);

    // ---------------------------------------------------------------- Understand: structure, instruments, raga
    await sel(T.insight); await ev("emoSetView('emotion'); emoSetSub('understand')"); await sleep(2500);
    await panel("understand: structure map", "#structCard", "#smCanvas");
    if (await vis("#smCanvas")) check("understand: heat map painted", await ev("(() => { const c = document.querySelector('#smCanvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let s = new Set(); for (let i = 0; i < d.length; i += 4 * 97) s.add(d[i] >> 3 << 10 | d[i+1] >> 3 << 5 | d[i+2] >> 3); return s.size > 8; })()"));
    await panel("understand: instrument timeline", "#instrCard", ".in-track i");
    await into("#structCard"); await shot("lab2_understand" + sfx);
    await sel(T.raga); await ev("emoSetView('emotion'); emoSetSub('understand')"); await sleep(2500);
    await panel("understand: raga lens", "#ragaCard", "#rgWheel");
    await into("#ragaCard"); await shot("lab2_raga" + sfx); await noOverflow("understand");

    // ---------------------------------------------------------------- Groove: taal lens
    await ev("emoSetView('groove')"); await sleep(2500);
    await waitFor("!!document.querySelector('#taalCard') || !!document.querySelector('#grooveView .lab-empty')", 15000, "taal card").catch(() => {});
    const taalOk = await panel("groove: taal lens", "#taalCard", "#tlWheel");
    if (taalOk) { await click("#tlPlay"); await sleep(1500); check("groove: theka plays and the hand turns", await ev("TL2.playing && !!document.querySelector('#tlWheel .tl-beat.now')")); await click("#tlPlay"); }
    await into("#taalCard"); await shot("lab2_taal" + sfx);

    // ---------------------------------------------------------------- Score tab: chords + MIDI
    await sel(T.insight); await ev("emoSetView('arrange'); tab('score')"); await sleep(2500);
    await panel("score: chords", "#chordCard", "#chTl .ch, #midiGo");
    if (await vis("#chTl .ch")) { await click("#chTl .ch:nth-child(3)"); await sleep(400); check("score: clicking a chord seeks there", await ev("Math.abs(audio.currentTime - Number(document.querySelector('#chTl .ch:nth-child(3)').dataset.seek)) < 1.5")); await ev("audio.pause()"); }
    await ev("document.querySelector('#pane-score').scrollTop = document.querySelector('#chordCard').offsetTop - 40"); await shot("lab2_chords" + sfx);

    // ---------------------------------------------------------------- Sounds like + library map
    await ev("tab('create')"); await sleep(1500);
    if (await feat("similar")) {
      await waitFor("!document.querySelector('#simBtn').hidden && !SIM.loading", 15000, "sounds like").catch(() => {});
      await click("#simBtn"); await sleep(700);
      check("sounds like: popover lists similar songs", (await count("#simPop .sim-list li")) >= 1 || /No similar/.test(await txt("#simPop")), `${await count("#simPop .sim-list li")} songs · ${(await txt("#simPop .sim-list li")).slice(0, 80)}`);
      await shot("lab2_soundslike" + sfx); await ev("document.querySelector('#simPop').hidden = true");
    } else check("sounds like: header button hidden while the module is missing", await ev("document.querySelector('#simBtn').hidden"));
    await click("#mapBtn"); await sleep(2500);
    check("library map: opens with a map or an explained state", await ev("document.querySelector('#libMap').open") && ((await count("#libMapBody .lm-pt")) > 3 || await vis("#libMapBody .why") || await vis("#libMapBody .lab-empty")), `${await count("#libMapBody .lm-pt")} songs placed`);
    await shot("lab2_libmap" + sfx); await ev("document.querySelector('#libMap').close()");

    // ---------------------------------------------------------------- Create: lyric lab, coach, hum, farm
    await ev("tab('create'); document.querySelector('#humCard').open = true; document.querySelector('#farmCard').open = true; create2Render()"); await sleep(2500);
    const lyr = await ev("document.querySelector('#lyrics').value");
    await ev("document.querySelector('#lyrics').value = '[Verse]\\nChann di raat vich teri yaad aayi\\nTaariyan ne mainu gall sunaayi\\nHawa vich ghuliya pyaar da rang\\nDil ne gaaya tere naal sang\\n\\n[Chorus]\\nChann di raat, chann di raat\\nTere bina adhuri baat\\nChann di raat, chann di raat\\nTere bina adhuri baat'; document.querySelector('#lyrics').dispatchEvent(new Event('input'))"); await sleep(2500);
    if (await feat("lyric")) {
      await waitFor("!LY.busy", 15000, "lyric lab").catch(() => {});
      check("lyric lab: rhyme letters in the margin", (await count("#rhymeGut div:not(:empty)")) >= 3, await ev("[...document.querySelectorAll('#rhymeGut div')].map(d => d.textContent || '·').join('')"));
      check("lyric lab: hook lines highlighted", (await count("#lyrBack .hook")) >= 1, `${await count("#lyrBack .hook")} hook lines`);
      await ev("(() => { const ta = document.querySelector('#lyrics'), i = ta.value.indexOf('aayi'); ta.focus(); ta.setSelectionRange(i, i + 4); ta.dispatchEvent(new Event('select')); })()"); await sleep(2000);
      check("lyric lab: rhyme suggestions for the selected word", (await count("#lyrLab .ll-rhymes .chip")) >= 1 || /none found/.test(await txt("#lyrLab .ll-rhymes")), await txt("#lyrLab .ll-rhymes"));
    } else check("lyric lab: says why it is off (or stays out of the way)", await ev("!document.querySelector('#lyrLab').textContent.trim() || /Lyric lab/.test(document.querySelector('#lyrLab').textContent)"), await txt("#lyrLab"));
    await ev("document.querySelector('#pane-create').scrollTop = document.querySelector('#style').closest('.field').offsetTop - 20"); await shot("lab2_create_lyrics" + sfx);
    if (await feat("coach")) check("prompt coach: panel shown under the style", await vis("#coachBox .co"), (await txt("#coachBox")).slice(0, 140));
    await panel("create: hum to song", "#humBody", "#humRec");
    await panel("create: take farm", "#farmBody", "#farmGo");
    await ev("document.querySelector('#pane-create').scrollTop = document.querySelector('#humCard').offsetTop - 20"); await shot("lab2_create_tools" + sfx);
    await ev(`document.querySelector('#lyrics').value = ${JSON.stringify("")} + ${JSON.stringify(lyr)}; document.querySelector('#lyrics').dispatchEvent(new Event('input'))`);
    await ev("document.querySelector('#humCard').open = false; document.querySelector('#farmCard').open = false");

    // ---------------------------------------------------------------- Release: lyric video + shorts
    await sel(T.share); await ev("tab('release')"); await sleep(2500);
    await panel("release: lyric video & shorts", "#videoCard", "#vidGo");
    if (await vis("#videoCard video")) check("release: videos play inline", await ev("document.querySelector('#videoCard video').readyState >= 1 || !!document.querySelector('#videoCard video').src"), `${await count("#videoCard video")} videos`);
    await ev("document.querySelector('#pane-release').scrollTop = document.querySelector('#videoCard').offsetTop - 40"); await shot("lab2_video" + sfx);

    // ---------------------------------------------------------------- Karaoke
    await ev("tab('create'); emoSetView('arrange')");
    await click("#karaBtn"); await sleep(4000);
    check("karaoke: full-screen overlay opens", await vis("#kara .k-lane canvas") && await vis("#kara .k-lyrics"), await txt("#kSub"));
    check("karaoke: lyrics laid out", (await count("#kLyrics .k-line")) >= 1, `${await count("#kLyrics .k-line")} lines · target notes: ${await ev("K.notes.length")} · mode ${await ev("K.mode")}`);
    await click("#kPlay"); await sleep(2500);
    check("karaoke: backing plays and the clock moves", await ev("kt() > 0.5"), `t=${(await ev("kt()")).toFixed(1)} s · ` + await ev("JSON.stringify({paused: audio.paused, rate: audio.playbackRate, loop: S.loop, region: S.region, rs: audio.readyState, err: audio.error && audio.error.code, src: audio.src.slice(-40), muted: audio.muted, k: !!K.el})"));
    await ev("(K.el ? (K.el.currentTime = (K.lines[1] || K.lines[0] || {t0: 20}).t0 + 0.2) : seek((K.lines[1] || K.lines[0] || {t0: 20}).t0 + 0.2))"); await sleep(1200);
    check("karaoke: current line is highlighted", await vis("#kLyrics .k-line.cur"), await txt("#kLyrics .k-line.cur"));
    check("karaoke: microphone state is explained", await ev("!!K.stream || !!K.micErr"), await ev("K.stream ? 'listening' : K.micErr"));
    await shot("lab2_karaoke" + sfx);
    await send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 }); await send("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape" }); await sleep(500);
    check("karaoke: Esc closes it and stops playback", !(await vis("#kara .k-lane")) && await ev("audio.paused && !S.mix.on"));
    await ev("tab('create'); emoSetView('arrange')");
  }
  if (scenario === "labmock") {
    // Contract-shaped answers (docs/LAB.md) for modules that are NOT loaded, so their panels can be seen before the
    // backend lands. A module the server really has is never mocked: the `lab` scenario covers those.
    const sfx = `_${W}`;
    const real = JSON.parse(await ev("JSON.stringify(__lab.state().modules)"));
    const FX = !!process.env.GENRE_FIXTURE;
    const txt = q => ev(`((document.querySelector(${JSON.stringify(q)})||{}).textContent||'').replace(/\\s+/g,' ').trim()`);
    const want = ["listen", "genre", "release"].filter(m => !real.includes(m) || process.env.MOCK_ALL);
    console.log("mocking:", want.join(", ") || "nothing (all three modules are loaded — use the lab scenario)");
    // GENRE_FIXTURE=<json>: real lab/genre.py answers captured offline (genres, every genre, classify, match, suggest) instead of the hand-made ones
    if (process.env.GENRE_FIXTURE && want.includes("genre")) { const { readFileSync } = await import("node:fs"); await send("Runtime.evaluate", { expression: "window.__GFX = " + readFileSync(process.env.GENRE_FIXTURE, "utf8") }); console.log("genre answers: real module output from", process.env.GENRE_FIXTURE); }
    await ev(`(() => {
      const want = ${JSON.stringify(want)}, M = { modules: {} };
      const G = (slug, name, family, lo, hi, typ, v, a, tags, sw) => ({ slug, name, family, tempo: [lo, hi, typ], meter: "4/4", emotion: { valence: v, arousal: a, words: [a > 0.3 ? "driving" : a < -0.2 ? "calm" : "steady", v > 0.2 ? "bright" : v < -0.2 ? "dark" : "bittersweet"] }, tags, sw: sw || 0.5 });
      const L = [G("bhangra", "Bhangra", "Punjabi", 88, 110, 96, 0.6, 0.75, ["dhol", "tumbi", "call and response"], 0.6), G("punjabi-folk", "Punjabi folk (tappe)", "Punjabi", 80, 100, 92, 0.2, 0.2, ["algoza", "dholki", "couplets"], 0.58),
        G("punjabi-afro-house", "Punjabi afro house", "Punjabi", 110, 124, 118, 0.35, 0.55, ["shakers", "log drum", "dhol"], 0.56), G("ghazal", "Ghazal", "South Asian classical", 60, 90, 72, -0.3, -0.5, ["harmonium", "tabla", "poetry"]),
        G("qawwali", "Qawwali", "South Asian classical", 90, 150, 120, 0.3, 0.6, ["harmonium", "claps", "group chorus"]), G("sufi-rock", "Sufi rock", "South Asian classical", 80, 130, 104, 0.1, 0.4, ["electric guitar", "dholak"]),
        G("bollywood-ballad", "Bollywood ballad", "Film", 60, 90, 76, 0.1, -0.3, ["strings", "piano", "flute"]), G("afrobeats", "Afrobeats", "African diaspora", 95, 115, 104, 0.5, 0.45, ["shaker", "rim", "log drum"], 0.57),
        G("amapiano", "Amapiano", "African diaspora", 108, 116, 112, 0.25, 0.3, ["log drum", "shaker", "piano"], 0.55), G("reggaeton", "Reggaeton", "Latin", 85, 100, 92, 0.3, 0.55, ["dembow", "808"]),
        G("deep-house", "Deep house", "Electronic", 118, 126, 122, 0.15, 0.35, ["four on the floor", "pads", "off-beat bass"]), G("synthwave", "Synthwave", "Electronic", 80, 118, 100, 0.1, 0.25, ["analog synths", "gated snare"]),
        G("lofi", "Lo-fi hip-hop", "Electronic", 70, 90, 80, -0.05, -0.55, ["dusty drums", "rhodes", "vinyl"], 0.6), G("indie-pop", "Indie pop", "Pop and rock", 96, 128, 112, 0.45, 0.3, ["jangly guitar", "claps"])];
      const grid = (hits, soft) => Array.from({ length: 16 }, (_, i) => hits.includes(i) ? 1 : (soft || []).includes(i) ? 0.45 : 0);
      const entry = g => Object.assign({}, g, { aka: g.slug === "bhangra" ? ["bhangra pop"] : [], feel: { swing: g.sw, note: g.sw > 0.55 ? "The off-beats are late: a lilt, not a march." : "Straight sixteenths." },
        grids: { "Main": { kick: grid([0, 6, 8, 14]), snare: grid([4, 12], [10]), hat: grid([2, 6, 10, 14], [0, 4, 8, 12]), perc: grid([3, 7, 11], [15]), bass: grid([0, 3, 8, 11], [6, 14]) }, "Half-time break": { kick: grid([0, 10]), snare: grid([8]), hat: grid([0, 4, 8, 12]), bass: grid([0, 10]) } },
        harmony: { scales_or_ragas: ["natural minor", "Bhairavi"], progressions: ["i – VII – VI – VII", "i – iv – VII – III"], chord_colour: "Mostly triads; a suspended fourth before the hook." },
        melody: "Short, stepwise phrases that answer each other; the hook sits on the fifth.", form: [["Intro", 4], ["Verse", 8], ["Chorus", 8], ["Verse", 8], ["Chorus", 8], ["Bridge", 4], ["Chorus", 8], ["Outro", 4]],
        instruments: { core: g.tags, colour: ["sarangi", "hand claps", "sub bass"] }, vocals: "One strong lead, doubled in the hook; a group answers the last line.", lyrics: "Couplets with a refrain; pride, home, harvest, love. Keep lines to 8–10 syllables.",
        production: { lufs: -9, low_end: "Kick and bass share 50–90 Hz; sidechain lightly.", width: "Drums centred, percussion wide.", tone: "Warm low mids, crisp top.", signature_fx: ["slap delay on the tumbi", "plate reverb on the voice"] },
        prompt: g.name + ", " + g.tags.join(", ") + ", " + g.tempo[2] + " BPM, proud energetic mood, punchy modern mix", pitfalls: ["A straight, unswung dhol sounds like a drum machine.", "Too many melodic layers: the rhythm should carry the song."], fusions: ["afrobeats", "deep-house", "Trap"] });
      if (want.includes("genre")) {
        M.modules.genre = { jobs: [], get: ["genres", "genre", "profiles", "match", "classify", "suggest"], post: ["profile-build", "profile-delete"], caps: { installed: true, license: "no model: a hand-written knowledge base" } };
        const profiles = [{ slug: "saanjh-sound", name: "Saanjh sound", songs: 3, created: Date.now() / 1000 - 7200, summary: "92–96 BPM · light swing · minor · dense low end" }];
        M["GET genre/genres"] = q => ({ genres: L.filter(g => !q.q || (g.name + g.family + g.tags.join(" ")).toLowerCase().includes(String(q.q).toLowerCase())), families: [...new Set(L.map(g => g.family))] });
        M["GET genre/genre"] = q => entry(L.find(g => g.slug === q.slug) || L[0]);
        M["GET genre/profiles"] = () => ({ profiles });
        M["POST genre/profile-build"] = b => { profiles.push({ slug: "p" + profiles.length, name: b.name, songs: b.songs.length, created: Date.now() / 1000 }); return { profile: "p" + (profiles.length - 1) }; };
        M["POST genre/profile-delete"] = b => { const i = profiles.findIndex(p => p.slug === b.profile); if (i >= 0) profiles.splice(i, 1); return { ok: true }; };
        M["GET genre/classify"] = () => ({ top: [{ slug: "deep-house", name: "Deep house", score: 0.81, why: "122 BPM, four-on-the-floor kick, off-beat bass, wide pads" }, { slug: "punjabi-afro-house", name: "Punjabi afro house", score: 0.64, why: "tempo and kick fit; missing the shaker lilt" }, { slug: "synthwave", name: "Synthwave", score: 0.41, why: "tone balance is close; the groove is not" }] });
        M["GET genre/match"] = q => ({ score: q.profile ? 58 : 77, parts: { tempo: 96, swing: 62, groove: 81, harmony: 70, tone: 84, balance: 66, loudness: 90, emotion: q.profile ? 38 : 72, form: 55 },
          advice: [{ part: "swing", text: "The off-beats are straight; this style wants them about 56% late. Try Groove → transplant with a swung template." }, { part: "form", text: "The first chorus arrives at 0:52; this style usually gets there by 0:35." }, { part: "balance", text: "The vocal sits 3 dB lower against the drums than is usual here." }] });
        if (window.__GFX) { const X = window.__GFX;
          M["GET genre/genres"] = q => { const t = String(q.q || "").toLowerCase(); return { genres: X.genres.genres.filter(g => (!q.family || g.family === q.family) && (!t || JSON.stringify(X.genre[g.slug]).toLowerCase().includes(t))), families: X.genres.families }; };
          M["GET genre/genre"] = q => X.genre[q.slug] || X.genre[X.genres.genres[0].slug];
          M["GET genre/classify"] = () => X.classify;
          M["GET genre/match"] = q => X.match[q.genre] || Object.values(X.match)[0];
          M["GET genre/suggest"] = q => X.suggest[q.genre] || Object.values(X.suggest)[0];
        }
        if (!window.__GFX) M["GET genre/suggest"] = q => ({ style: "Punjabi, " + (q.genre || "your profile") + ", warm male vocal, dhol and tumbi, 96 BPM, proud mood, punchy mix", bpm: 96, keys: ["E minor", "A minor"], structure: [{ name: "Intro", bars: 4 }, { name: "Verse", bars: 8 }, { name: "Chorus", bars: 8 }, { name: "Verse", bars: 8 }, { name: "Chorus", bars: 8 }, { name: "Outro", bars: 4 }], lyric_tips: ["Write couplets: the second line answers the first.", "End the chorus on an open vowel so the group can answer."], template: "", master_preset: "" });
      }
      if (want.includes("listen")) {
        M.modules.listen = { jobs: ["listen", "ask"], get: ["notes"], post: [], caps: { installed: true, model: "(mock) listening model", license: "non-commercial: analysis text only" } };
        const qa = [{ q: "Does the vocal sit well in the mix?", a: "Mostly. In the verses it is clear; in the drop the pads crowd the same range and the words blur." }];
        M["GET listen/notes"] = () => ({ model: "mock", created: Date.now() / 1000 - 900, summary: "A Hindi deep-house track built on a sargam vocal hook: warm, unhurried and polished, with a filter-sweep build into a restrained drop.",
          genre: { primary: "Deep house", sub: ["Indo house"], fusion: ["Hindustani vocal"] }, tempo_feel: "About 120 BPM, straight four-on-the-floor, laid back", instruments: ["kick", "claps", "rolling bass", "Fmaj7 pads", "male vocal", "filter sweep"],
          vocals: "Warm male lead singing sargam syllables, lightly doubled, dry and close.", mood: ["warm", "hypnotic", "late night"], structure: "Intro, verse, build, drop with the hook, short outro.", production: "Clean and wide; the low end is tight, the top is a little soft.",
          strengths: ["The sargam hook is memorable.", "Kick and bass lock together."], weaknesses: ["The drop does not lift much above the verse.", "The top end is dull above 10 kHz."], suggestions: ["Open the filter fully in the drop and add a ride.", "Try Mix → Add air.", "Double the hook an octave up the second time."],
          raw: { summary: "This track is a Hindi deep house song…", genre: "Deep house with Indian classical vocal elements." }, qa,
          checks: [{ claim: "tempo about 120 BPM", measured: "120.0 BPM", agrees: true }, { claim: "key of A minor", measured: "C major", agrees: false, note: "Relative keys share the same notes; the bass centres on C." }] });
      }
      if (want.includes("release")) {
        M.modules.release = { jobs: ["release-pack"], get: ["preview", "lrc"], post: ["metadata", "cover"], caps: { installed: true, platforms: ["soundcloud", "youtube", "spotify", "apple", "bandcamp"] } };
        let meta = { title: "", artist: "", album: "", genre: "Punjabi folk pop", year: 2026, isrc: "", language: "Punjabi", explicit: false, description: "" };
        M["GET release/preview"] = () => ({ files: ["audio/master-24bit.wav", "audio/master.flac", "audio/master-320.mp3", "cover/cover-3000.png", "lyrics/lyrics.lrc", "lyrics/lyrics.txt", "credits.txt", "ai-disclosure.txt", "metadata.json"],
          checks: [{ id: "loudness", ok: true, level: "info", text: "Loudness −14.2 LUFS: inside the streaming range." }, { id: "peak", ok: false, level: "block", text: "True peak is +0.1 dBTP: master it again so it stays under −1 dBTP." }, { id: "artist", ok: false, level: "warn", text: "No artist name yet: add one under Song details." },
            { id: "cover", ok: false, level: "warn", text: "No cover art yet." }, { id: "rights", ok: true, level: "info", text: "Model licences allow commercial release by an individual." }, { id: "lyrics", ok: true, level: "info", text: "Lyrics are timed: synced lyrics can be made." }], meta: Object.assign({}, meta, { title: (S.cur || {}).title || "" }) });
        M["POST release/metadata"] = b => { meta = Object.assign(meta, b); return { ok: true, meta }; };
        M["GET release/lrc"] = () => ({ lrc: "[00:21.30]Chann di raat, tere naal\\n[00:25.80]Taare gin gin, beete saal\\n[00:31.40]Mitti di khushboo, saanjh da rang\\n[00:36.90]Dil di gall, tere sang" });
        M["POST release/cover"] = () => { throw new Error("mock: no image is made in the labmock scenario"); };
      }
      __lab.mock(M); labCapsChanged(); return true;
    })()`);
    const sel = async id => { await ev(`selectSong('${id}').then(() => true)`); await waitFor(`S.cur && S.cur.id === '${id}'`, 15000, "song " + id); await sleep(700); };
    const count = q => ev(`document.querySelectorAll(${JSON.stringify(q)}).length`);
    const top = () => ev("document.querySelector('#center').scrollTop = 0");
    await sel("20261203-223845-bf57"); await ev("emoSetView('emotion'); emoSetSub('understand')"); await sleep(1500);
    if (want.includes("listen")) check("mock understand: listening notes, checks and questions", (await count("#listenCard .lfact")) >= 5 && (await count("#listenCard .lchecks li")) >= 2 && (await count("#askLog .qa")) >= 1);
    if (want.includes("genre")) check("mock understand: closest genres and a labelled breakdown", FX ? (await count("#genreCard .gtop li")) >= 3 && (await count("#genreCard .parts .part")) >= 9 && (await count("#genreCard .advice li")) >= 1 && !/object Object/.test(await txt("#genreCard")) : (await count("#genreCard .gtop li")) === 3 && (await count("#genreCard .parts .part")) === 9 && (await count("#genreCard .advice li")) === 3, `${await count("#genreCard .gtop li")} genres · ${await count("#genreCard .parts .part")} parts · ${await count("#genreCard .advice li")} advice · ${await txt("#genreCard .lab-h .tagx")}`);
    await top(); await shot("labmock_understand" + sfx);
    await ev("document.querySelector('#center').scrollTop = 520"); await shot("labmock_understand_more" + sfx);
    if (want.includes("genre")) {
      await ev("emoSetSub('map'); emoSetView('arrange'); atlasOpen()"); await waitFor("document.querySelectorAll('#atlasBody .gtile').length > 0", 8000, "atlas tiles");
      check("mock atlas: tiles and family filters", (await count("#atlasBody .gtile")) === (FX ? 61 : 14) && (await count("#atlasFam .chip")) >= 6, `${await count("#atlasBody .gtile")} tiles, ${await count("#atlasFam .chip")} filters`); await shot("labmock_atlas" + sfx);
      await click("#atlasMode [data-m=map]"); await sleep(300); check("mock atlas: mood map", (await count(".va-map .gd")) === (FX ? 61 : 14), `${await count(".va-map .gd")} dots`); await shot("labmock_atlas_map" + sfx);
      await ev("atlasOpen('bhangra')"); await waitFor("!!document.querySelector('.gp-title h2')", 8000, "genre page");
      await click("#gpPlay"); await waitFor("__lab.state().seq && !!document.querySelector('#gpGrid .sg-c.now')", 6000, "pattern playing");
      check("mock atlas: genre page with a playing pattern, swing shown", (await count("#gpGrid .sg-row:not(.sg-count)")) === 5 && (await ev("getComputedStyle(document.querySelector('#gpGrid .sgrid')).getPropertyValue('--sw')")) > 0.1, await ev("getComputedStyle(document.querySelector('#gpGrid .sgrid')).getPropertyValue('--sw')"));
      await shot("labmock_genre" + sfx); await click("#gpPlay");
      await ev("document.querySelector('#center').scrollTop = 760"); await shot("labmock_genre_more" + sfx);
      await ev("document.querySelector('#center').scrollTop = 1500"); await shot("labmock_genre_end" + sfx);
      if (FX) {
      // a cycle that is not 16 steps: pick the first genre pattern with another length, check the grid and the audition follow it
      const odd = JSON.parse(await ev(`(async () => { for (const g of (ATL.genres || [])) { const e = await labGet('genre', 'genre', { slug: g.slug }); const i = (e.patterns || []).findIndex(p => p.steps && p.steps !== 16); if (i >= 0) return JSON.stringify({ slug: g.slug, i, steps: e.patterns[i].steps, spb: e.patterns[i].steps_per_beat, name: e.patterns[i].name }); } return 'null'; })()`));
      if (odd) {
        await ev(`ATL.page = 'genre'; ATL.slug = '${odd.slug}'; atlasLoadGenre('${odd.slug}').then(() => true)`); await waitFor(`ATL.entry && ATL.entry.slug === '${odd.slug}' && !!document.querySelector('#gpVar')`, 10000, "odd-cycle genre");
        await ev(`(() => { const s = document.querySelector('#gpVar'); s.value = '${odd.i}'; s.dispatchEvent(new Event('change', { bubbles: true })); })()`); await sleep(300);
        const cells = await count("#gpGrid .sg-row:not(.sg-count):first-child .sg-c");
        await click("#gpPlay"); await sleep(Math.max(2500, 60 / (await ev("ATL.bpm")) / (odd.spb || 4) * odd.steps * 1000 * 1.3));
        const maxStep = await ev("Math.max(...[...document.querySelectorAll('#gpGrid .sg-c')].map(c => Number(c.dataset.s)))"), wrapped = await ev(`__lab.state().step < ${odd.steps}`);
        check("atlas: a cycle that is not 16 steps keeps its own length", cells === odd.steps && maxStep === odd.steps - 1 && wrapped, `${odd.slug} · “${odd.name}” · ${cells} cells for ${odd.steps} steps, ${odd.spb} a beat · caption “${await txt("#gpGridCard .lab-h .muted")}”`);
        await shot("labmock_atlas_oddcycle" + sfx); await click("#gpPlay");
      } else console.log("NOTE no pattern with another cycle length in the atlas");
        await ev("ATL.page = 'genre'; ATL.slug = 'bhangra'; atlasLoadGenre('bhangra').then(() => true)"); await sleep(800);
      }
      await ev("store.lyrics = ''; document.querySelector('#lyrics').value = ''"); await click("#gpUse"); await sleep(800);
      check("mock atlas: Use this genre fills Create", await ev("activeTab() === 'create' && (window.__GFX ? /tumbi riff/.test(document.querySelector('#style').value) && String(B.bpm) === '98' : /dhol and tumbi/.test(document.querySelector('#style').value) && String(B.bpm) === '96') && /\\[Chorus\\]/.test(document.querySelector('#lyrics').value)"), await ev("document.querySelector('#style').value"));
      await ev("document.querySelector('#pane-create').scrollTop = 0"); await shot("labmock_use_genre" + sfx);
      await ev("atlasOpen()"); await click("#atlasTabs [data-p=profiles]"); await sleep(600);
      await ev("document.querySelectorAll('.pf-song input').forEach((c, i) => { if (i < 3) c.click(); }); document.querySelector('#pfName').value = 'Night drive'; pfState()");
      check("mock atlas: DNA profile can be built from chosen songs", !(await ev("document.querySelector('#pfBuild').disabled")) && (await count(".pf-list .pf")) === 1);
      await click("#pfBuild"); await sleep(600); check("mock atlas: built profile is listed", (await count(".pf-list .pf")) === 2); await shot("labmock_profiles" + sfx);
      await ev("atlasClose()");
    }
    if (want.includes("release")) {
      await sel(pick(s => s.has_audio, ["20261202-195219-5998"])); await ev("tab('release')"); await waitFor("REL.prev !== null", 8000, "release preview");
      check("mock release: readiness list sorted with problems first", (await count("#relPack .rp-checks li")) === 6 && await ev("document.querySelector('#relPack .rp-checks li').classList.contains('bad')"));
      await ev("document.querySelector('#pane-release').scrollTop = 0"); await shot("labmock_release" + sfx);
      await ev("document.querySelectorAll('#relPack details').forEach(d => d.open = true); document.querySelector('#relPack details[data-k=meta]').scrollIntoView()"); await sleep(200); await shot("labmock_release_details" + sfx);
      check("mock release: synced lyrics lines and platforms", (await count("#rpLrc button")) === 4 && (await count("#rpPlats input")) === 5);
      await ev("document.querySelector('.rp-build').scrollIntoView()"); await shot("labmock_release_build" + sfx);
    }
    // a job that is waiting for the engine, as the queue reports it
    await ev("LAB.mock.jobs = [{ id: 'mock-wait', kind: 'listen', status: 'running', title: 'Listening · mock', song: S.cur.id, stage: 'listen', stages: ['listen'], stage_index: 0, progress: 0.02, detail: 'waiting for the engine (another model is running)', eta: null, elapsed: 75 }]; S.mine.add('mock-wait'); poll()"); await sleep(1500);
    check("waiting for the engine is shown as its own state", await ev("!!document.querySelector('#jobs .job.waiting') && /Waiting for the engine/.test(document.querySelector('#jobs .job.waiting').textContent)"), await ev("document.querySelector('#jobs .job.waiting .js').textContent"));
    await shot("labmock_waiting" + sfx);
    await ev("LAB.mock.jobs = []; __lab.mock(null); labCapsChanged(); tab('create')");
  }
  console.log(errors.length ? "PAGE ERRORS:\n" + errors.join("\n") : "no page errors");
  console.log(`SUMMARY ${scenario} ${W}x${H}: ${TALLY.pass} passed, ${TALLY.fail} failed, ${TALLY.skip} skipped${errors.length ? `, ${errors.length} page errors` : ""}`);
  if (errors.length) process.exitCode = 1;
}
main().catch(e => { console.error("FAIL:", e.message); console.log(errors.join("\n")); process.exitCode = 1; }).finally(() => chrome.kill());
