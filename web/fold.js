/* OffBeat — foldable cards in the side panel. Every card with an id and a header row in Create / Score / Cover /
   Mix / Release folds by clicking its header (or Enter/Space on it); the state is remembered per card. <details>
   cards remember open/closed the same way. Card bodies are often re-rendered by their panels, so headers are
   (re)decorated whenever a pane's content changes. */
"use strict";
store.fold = store.fold || {};
const FOLD_HEAD = ".label-row, .lab-h, .card-h";
function foldHead(card) {
  const h = card.firstElementChild;
  return h && h.matches(FOLD_HEAD) && h.querySelector("b") ? h : null;
}
function foldDecorate(root) {
  $$(".tabpane > .card[id]:not(details)", root).forEach(card => {
    const h = foldHead(card); if (!h) return;
    const folded = !!store.fold[card.id];
    card.classList.toggle("folded", folded);
    card.classList.add("foldable");
    if (!h.classList.contains("fold-h")) {
      h.classList.add("fold-h"); h.tabIndex = 0; h.setAttribute("role", "button");
      if (!h.querySelector(".fold-ic")) h.insertAdjacentHTML("beforeend", `<span class="ms fold-ic" aria-hidden="true">expand_more</span>`);
    }
    const name = (h.querySelector("b") || h).textContent.trim();
    h.setAttribute("aria-expanded", !folded);
    h.setAttribute("aria-label", `${name}: ${folded ? "show" : "hide"} this card`);
  });
}
function foldToggle(card) {
  store.fold[card.id] = !store.fold[card.id]; save();
  foldDecorate(card.parentElement.closest(".tabpane").parentElement);
}
const insp = $("#inspector");
insp.addEventListener("click", e => {
  const h = e.target.closest(".fold-h"); if (!h) return;
  if (e.target !== h && e.target.closest("button, a, input, select, textarea, label, summary")) return;     // controls inside a header keep working
  foldToggle(h.parentElement);
});
insp.addEventListener("keydown", e => {
  const h = e.target.closest(".fold-h"); if (!h || e.target !== h || (e.key !== "Enter" && e.key !== " ")) return;
  e.preventDefault(); foldToggle(h.parentElement);
});
// details cards: remember open / closed
$$(".tabpane details.card[id]").forEach(d => {
  if (d.id in store.fold) d.open = !store.fold[d.id];
  d.addEventListener("toggle", () => { store.fold[d.id] = !d.open; save(); });
});
let foldRaf = 0;
new MutationObserver(() => { cancelAnimationFrame(foldRaf); foldRaf = requestAnimationFrame(() => foldDecorate(insp)); })
  .observe(insp, { childList: true, subtree: true });
foldDecorate(insp);
