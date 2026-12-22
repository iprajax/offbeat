/* OffBeat — keyboard shortcuts and boot. */
"use strict";
const SUBMIT = { create: "#createBtn", score: "#renderScoreBtn", cover: "#coverBtn", agent: "#agentRender", mix: "#masterBtn", release: "#bundleBtn" };
// Esc closes the topmost open thing first (a menu or popover), wherever the focus is, and puts the focus back
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || document.querySelector("dialog[open]")) return;
  if (closeMenus(true)) { e.preventDefault(); e.stopImmediatePropagation(); return; }
  const sp = $("#simPop"); if (sp && !sp.hidden) { sp.hidden = true; $("#simBtn").setAttribute("aria-expanded", "false"); $("#simBtn").focus(); e.preventDefault(); e.stopImmediatePropagation(); return; }
  if (document.body.classList.contains("lib-open")) { document.body.classList.remove("lib-open"); $("#libToggle").focus(); e.preventDefault(); e.stopImmediatePropagation(); }
}, true);
// tab lists: ←/→ (and Home/End) move between tabs and open them; only the open tab is in the Tab order
document.addEventListener("keydown", e => {
  const list = document.activeElement.closest("[role=tablist]"); if (!list) return;
  const tabs = $$("[role=tab]", list).filter(t => !t.disabled && t.offsetParent !== null), i = tabs.indexOf(document.activeElement);
  if (i < 0) return;
  const j = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : null;
  if (j == null) return;
  e.preventDefault(); e.stopImmediatePropagation();
  const t = tabs[(j + tabs.length) % tabs.length]; t.focus(); t.click();
});
function syncTabStops() {
  $$("[role=tablist]").forEach(list => {
    const tabs = $$("[role=tab]", list), on = tabs.find(t => t.classList.contains("active") || t.classList.contains("on")) || tabs.find(t => t.getAttribute("aria-selected") === "true") || tabs[0];
    // only write what changed: these attributes are observed, so a blind write would loop
    tabs.forEach(t => { const want = t === on ? "true" : "false"; if (t.tabIndex !== (t === on ? 0 : -1)) t.tabIndex = t === on ? 0 : -1; if (t.getAttribute("aria-selected") !== want) t.setAttribute("aria-selected", want); });
  });
}
const tabObs = new MutationObserver(() => { cancelAnimationFrame(syncTabStops.r); syncTabStops.r = requestAnimationFrame(syncTabStops); });
$$("[role=tablist]").forEach(l => tabObs.observe(l, { subtree: true, attributes: true, attributeFilter: ["aria-selected", "class"] }));
let byMouse = false;      // a control reached with Tab keeps its own keys; after a mouse click the keys still drive the player
document.addEventListener("pointerdown", () => { byMouse = true; }, true);
document.addEventListener("keydown", e => { if (e.key === "Tab") byMouse = false; }, true);
// a panel that redraws replaces the control in use: focus its twin (same id, or same data-* in the same box), so the keyboard does not start over at the top
let focused = null;
document.addEventListener("focusin", e => {
  const el = e.target, box = el.parentElement && el.parentElement.closest("[id]"), data = [...el.attributes].filter(a => /^data-(?!title0|off|why)/.test(a.name) || (a.name === "value" && el.type === "checkbox"));
  focused = { el, lost: 0, sel: el.id ? "#" + CSS.escape(el.id) : box && data.length ? `#${CSS.escape(box.id)} ${el.localName}` + data.map(a => `[${a.name}="${CSS.escape(a.value)}"]`).join("") : "" };
});
document.addEventListener("focusout", e => queueMicrotask(() => { if (focused && focused.el === e.target && e.target.isConnected && document.activeElement === document.body) focused = null; }));
new MutationObserver(() => {
  if (!focused || focused.el.isConnected) return;
  const { el, sel } = focused, now = performance.now(), twins = sel && document.activeElement === document.body ? $$(sel) : [];
  focused.lost = focused.lost || now;
  if (twins.length === 1) twins[0].focus({ preventScroll: true });      // becomes the new `focused`
  else if (!sel || document.activeElement !== document.body || now - focused.lost > 3000) focused = null;
  if (el.selectionStart != null && twins[0] && document.activeElement === twins[0]) twins[0].setSelectionRange(el.selectionStart, el.selectionEnd);
}).observe(document.body, { childList: true, subtree: true });
document.addEventListener("keydown", e => {
  const el = document.activeElement, dlg = document.querySelector("dialog[open]");
  if (e.defaultPrevented || !$("#kara").hidden || (dlg && !(dlg.id === "help" && e.key === "?"))) return;      // handled already, or something is open on top
  const typing = /INPUT|TEXTAREA|SELECT/.test(el.tagName) && !["range", "checkbox", "radio"].includes(el.type);
  if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); const b = $(SUBMIT[activeTab()]); if (b && !b.disabled) b.click(); return; }
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (!byMouse && (e.key === " " ? el.matches("button, summary, [type=checkbox], [type=radio], [role=button]") : /^(Arrow|Home$|End$|Page)/.test(e.key) && el.matches("[type=range], [type=radio]"))) return;
  if (typeof labKey === "function" && labKey(e)) return;
  const k = e.key;
  if (k === " ") { e.preventDefault(); togglePlay(); }
  else if (k === "ArrowLeft") { e.preventDefault(); seek((audio.currentTime || 0) - (e.shiftKey ? 1 : 5)); }
  else if (k === "ArrowRight") { e.preventDefault(); seek((audio.currentTime || 0) + (e.shiftKey ? 1 : 5)); }
  else if (k === "Home") { e.preventDefault(); seek(S.region ? S.region[0] : 0); }
  else if (k === "l" || k === "L") toggleLoop();
  else if (k === "e" || k === "E") emoToggle();
  else if (k === "f" || k === "F") emoFullscreen();
  else if (k === "Escape" && EMO.full) emoFullscreen(false);
  else if (k === "Escape" && typeof LAB !== "undefined" && LAB.atlasOpen) atlasClose();
  else if (k === "Escape") { if (!$("#inlineForm").hidden) { $("#inlineForm").hidden = true; } else clearRegion(); }
  else if (k === "m" || k === "M" || k === "s" || k === "S") {
    if (!S.stems.length) return toast("No stems — split them in Mix & Master");
    const name = S.mix.focus || S.stems[0].name; S.mix.focus = name;
    const c = chan(name); if (k.toLowerCase() === "m") c.mute = !c.mute; else c.solo = !c.solo;
    autoMonitor(); applyGains(); toast(`${name}: ${k.toLowerCase() === "m" ? (c.mute ? "muted" : "unmuted") : (c.solo ? "solo" : "solo off")}`, null, null, { ms: 1400 });
  }
  else if (/^[1-4]$/.test(k) && isTake(S.cur)) { const s = S.songs.find(x => x.group === S.cur.group && isTake(x) && x.take === Number(k)); if (s && s.id !== S.cur.id) switchTake(s.id); }
  else if (k === "+" || k === "=") zoomBy(2);
  else if (k === "-" || k === "_") zoomBy(.5);
  else if (k === "0") zoomFit();
  else if (k === "?") { e.preventDefault(); const h = $("#help"); h.open ? h.close() : h.showModal(); }
  else if ((k === "ArrowUp" || k === "ArrowDown") && S.stems.length && S.mix.focus) {
    e.preventDefault(); const i = S.stems.findIndex(s => s.name === S.mix.focus);
    S.mix.focus = S.stems[Math.max(0, Math.min(S.stems.length - 1, i + (k === "ArrowUp" ? -1 : 1)))].name; applyGains();
  }
});

(async function boot() {
  applyTheme(); syncTabStops(); syncBuilderUI(); renderInstr(); applyEngine(store.engine); renderSyll(); syncToggles();
  await loadCaps();
  await refreshSongs();
  try { const d = await api("/api/status"); S.jobs = d.jobs; d.jobs.filter(j => j.status === "done").forEach(j => S.seen.add(j.id)); } catch { }
  renderJobs(); renderEngine(); updateEstimate();
  if (store.tab && store.tab !== "create" && $(`.tab[data-tab=${store.tab}]`)) tab(store.tab);
  const m = location.hash.match(/song=([\w-]+)/);
  if (m) await selectSong(m[1]);
  else if (S.songs.length) await selectSong(S.songs[0].id);
  poll(false);
})();
