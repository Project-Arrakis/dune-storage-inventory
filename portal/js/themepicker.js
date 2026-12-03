// The theme picker: the Dune Docker Console's theme manager in the portal (issue 87). A dialog with the themes in groups (the built-in pair,
// then the Console's palettes, factions, Houses and outfits), a swatch of four colours on each card, a filter box and a mark on the theme in
// use. Colours only: choosing a theme changes the page's data-theme attribute and nothing else. The theme list and storage belong to
// js/themetable.js and js/theme.js (this file never touches storage and never sets a style); the page's colours are in css/themes.css.
//
// Keyboard: Tab reaches the filter and then the cards as one stop; the arrow keys, Home and End move between the visible cards without
// choosing (Up and Down move by one card, like Left and Right, not by row); Enter or Space chooses the focused card; Escape closes the dialog
// and returns focus to the Themes button. Alt, Ctrl and Meta combinations are left to the browser.
import { h } from "./dom.js";

const GROUPS = ["Imperium", "Default", "Console palettes", "Dune factions", "Houses", "Outfits and dyes"];
const CREDIT = "Colour themes and styling from Dune Docker Console, \u00a9 2026 RedBlink, MIT licence.";
const SYSTEM = "system";

function start() {
  const api = window.ImperiumTheme;
  const opener = document.getElementById("theme-open");
  if (!api || !opener || typeof HTMLDialogElement !== "function" || typeof HTMLDialogElement.prototype.showModal !== "function") return;   // no modal dialog: the button stays hidden

  const themes = api.list();
  const byId = new Map(themes.map((t) => [t.id, t]));
  const groups = [...GROUPS, ...themes.map((t) => t.group).filter((g) => !GROUPS.includes(g))].filter((g, i, all) => all.indexOf(g) === i);
  const cards = [];   // every card, in page order
  const sections = []; // [group heading section, its cards]

  const card = (id, name, swatches, group) => {
    const button = h("button", { type: "button", class: "btn cut quiet theme-card", "data-id": id, "aria-pressed": "false", tabindex: "-1" },
      h("span", { class: "theme-name" }, name),
      swatches ? h("span", { class: "swatches", "aria-hidden": "true" }, h("i"), h("i"), h("i"), h("i")) : null,
      h("span", { class: "theme-use", hidden: true }, "in use"));
    cards.push({ id, name, group, button, use: button.querySelector(".theme-use"), text: `${name} ${group}`.toLowerCase() });
    return button;
  };

  const groupNodes = groups.map((group) => {
    const inGroup = themes.filter((t) => t.group === group);
    if (group === GROUPS[0]) inGroup.unshift({ id: SYSTEM, name: "Follow the system", group });
    if (!inGroup.length) return null;
    const grid = h("div", { class: "theme-grid" }, inGroup.map((t) => card(t.id, t.name, t.id !== SYSTEM, group)));
    const section = h("section", { class: "theme-group", "aria-labelledby": `theme-group-${sections.length}` },
      h("h3", { id: `theme-group-${sections.length}` }, group), grid);
    sections.push({ section, group });
    return section;
  }).filter(Boolean);

  const filter = h("input", { type: "search", id: "theme-filter", class: "theme-filter", name: "theme-filter" });
  filter.placeholder = "Filter themes";
  filter.autocomplete = "off";
  const inUse = h("p", { class: "note theme-inuse" });   // not a live region: it would be read out again on every key typed in the filter
  const status = h("p", { class: "note theme-status", role: "status" });
  const closeButton = h("button", { class: "btn cut quiet", type: "button" }, "Close");
  const dialog = h("dialog", { class: "theme-dialog", "aria-labelledby": "theme-dialog-title" },
    h("div", { class: "theme-head" },
      h("div", { class: "dialog-bar" }, h("h2", { class: "eyebrow", id: "theme-dialog-title" }, "Themes"), closeButton),
      h("div", { class: "theme-tools" }, h("label", { class: "sr", for: "theme-filter" }, "Filter themes"), filter, inUse, status)),
    h("div", { class: "dialog-body" },
      h("p", { class: "dim" }, "Colours only: nothing in your data changes. The theme you choose stays in this browser if it allows storage, and is never sent anywhere."),
      h("div", { class: "theme-groups" }, groupNodes),
      h("p", { class: "note" }, CREDIT)));
  document.body.append(dialog);

  let announced = null;
  const visible = () => cards.filter((c) => !c.button.hidden);

  // The one card that is a tab stop: the one chosen, or the first on show.
  function roving() {
    const shown = visible();
    const stop = shown.find((c) => c.button.getAttribute("aria-pressed") === "true") || shown[0];
    for (const c of cards) c.button.tabIndex = c === stop ? 0 : -1;
  }

  function mark() {
    const now = api.current(), following = api.following();
    for (const c of cards) c.button.setAttribute("aria-pressed", String(c.id === SYSTEM ? following : !following && c.id === now));
    const theme = byId.get(now);
    inUse.textContent = theme ? `In use: ${theme.name} (${following ? "follows the system" : "your choice"}).` : "";
    for (const c of cards) c.use.hidden = !(following && c.id === now);   // while following the system, the card of the theme showing says so
    const shown = count();
    if (shown !== announced) status.textContent = shown;   // a live region: only a change of the count is announced, not a change of theme
    announced = shown;
    roving();
  }

  function count() {
    const n = visible().length;
    return n === 0 ? "No theme by that name." : `${n} ${n === 1 ? "choice" : "choices"} shown.`;
  }

  function refilter() {
    const q = filter.value.trim().toLowerCase();
    for (const c of cards) c.button.hidden = q !== "" && !c.text.includes(q);
    for (const s of sections) s.section.hidden = !cards.some((c) => c.group === s.group && !c.button.hidden);
    mark();
  }

  for (const c of cards) {
    c.button.addEventListener("click", () => {
      if (c.id === SYSTEM) api.follow(); else api.choose(c.id);
      mark();
    });
  }

  dialog.querySelector(".theme-groups").addEventListener("keydown", (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey) return;   // Alt+Left (Back), Ctrl+Home and the like belong to the browser
    const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
    const shown = visible();
    const at = shown.findIndex((c) => c.button === document.activeElement);
    if (at < 0 || !(e.key in keys || e.key === "Home" || e.key === "End")) return;
    e.preventDefault();
    const to = e.key === "Home" ? 0 : e.key === "End" ? shown.length - 1 : Math.min(shown.length - 1, Math.max(0, at + keys[e.key]));
    for (const c of cards) c.button.tabIndex = c === shown[to] ? 0 : -1;
    shown[to].button.focus();
  });

  filter.addEventListener("input", refilter);
  filter.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); dialog.close(); } });   // a search box would only clear itself first
  closeButton.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => opener.focus());
  document.addEventListener("imperium-theme", mark);
  opener.addEventListener("click", () => {
    filter.value = "";
    refilter();
    dialog.showModal();
    const stop = cards.find((c) => c.button.tabIndex === 0);
    if (stop) stop.button.focus();
  });
  opener.hidden = false;
  refilter();
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
