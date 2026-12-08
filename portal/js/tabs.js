// The tab list: Tau's order, a real ARIA tab pattern (one tab stop, arrow keys, Home and End), one panel per tab.
import { h } from "./dom.js";

// `slice` says when the tab's contents arrive (docs/PORTAL.md); until then its panel says so. A tab with `render()` shows what it returns.
// One character's tabs (Tau's order, with the Guild after the map); the All view also lists every guild in Guilds.
export const CHARACTER_TABS = [
  { id: "landsraad", label: "Landsraad", slice: 5 },
  { id: "inventory", label: "Inventory", slice: 4 },
  { id: "reputation", label: "Reputation", slice: 4 },
  { id: "appearance", label: "Appearance", slice: 8 },
  { id: "crafting", label: "Crafting", slice: 4 },
  { id: "research", label: "Research", slice: 4 },
  { id: "sets", label: "Building sets", slice: 4 },
  { id: "skills", label: "Skills", slice: 4 },
  { id: "specializations", label: "Specializations", slice: 4 },
  { id: "journey", label: "Journey", slice: 4 },
  { id: "bases", label: "Bases", slice: 3 },
  { id: "vehicles", label: "Vehicles", slice: 3 },
  { id: "storage", label: "Storage", slice: 3 },
  { id: "map", label: "Live Map", slice: 7 },
  { id: "guild", label: "Guild", slice: 2 },
  { id: "market", label: "Market", slice: 6 },
  { id: "server", label: "Server", slice: 7 },
  { id: "activity", label: "Activity", slice: 7 },
];
// All characters on all servers.
export const ALL_TABS = [
  { id: "currency", label: "Currency", slice: 2 },
  { id: "guilds", label: "Guilds", slice: 2 },
];

const cues = new WeakMap(); // the size watcher of each tab row, so building the row again does not stack them

// Builds the tab row and its panels for `list`; call again to replace them (the view changed).
export function buildTabs(tablist, panels, list) {
  tablist.replaceChildren(...list.map((t, i) =>
    h("button", { class: "tab", type: "button", role: "tab", id: `tab-${t.id}`, "aria-controls": `panel-${t.id}`, "aria-selected": i === 0 ? "true" : "false", tabindex: i === 0 ? "0" : "-1", "data-tab": t.id }, t.label)));
  // A panel is built the first time its tab is opened, not at page load: a character with a big dataset (a thousand research rows, thousands of
  // journey nodes and storage lines) would otherwise build every list before the first tab could be read. The first tab is built at once.
  const built = new Set();
  const fill = (id) => {
    if (built.has(id)) return;
    const t = list.find((x) => x.id === id), panel = panels.querySelector(`#panel-${id}`);
    if (!t || !panel) return;
    let content;
    try {
      content = t.render ? t.render() : h("div", { class: "panel cut" },
        h("p", { class: "eyebrow" }, "Coming soon"),
        h("h2", { class: "heading" }, t.label),
        h("p", { class: "dim" }, "This section is not built yet. The summary above shows what is available now."));
      built.add(id);
    } catch (e) {
      // one tab that cannot be drawn from this copy must not leave the row half switched; it says so and is tried again the next time it is opened
      console.error(e);
      content = h("div", { class: "panel cut" }, h("h2", { class: "heading" }, t.label), h("p", { class: "dim" }, "This tab could not be drawn from this copy of the data."));
    }
    panel.replaceChildren(content);
  };
  panels.replaceChildren(...list.map((t, i) =>
    h("section", { class: "tab-panel stack", role: "tabpanel", id: `panel-${t.id}`, "aria-labelledby": `tab-${t.id}`, tabindex: "0", hidden: i !== 0 })));
  if (list.length) fill(list[0].id);
  const buttons = [...tablist.querySelectorAll("[role=tab]")];
  buttons.forEach((b, i) => {
    b.addEventListener("click", () => select(b.dataset.tab, false));
    b.addEventListener("keydown", (e) => {
      const to = { ArrowRight: (i + 1) % buttons.length, ArrowLeft: (i + buttons.length - 1) % buttons.length, Home: 0, End: buttons.length - 1 }[e.key];
      if (to === undefined) return;
      e.preventDefault();
      select(buttons[to].dataset.tab, true);
    });
  });
  // Scrolls the tab row sideways only; scrollIntoView would also move the page up or down.
  function reveal(b) {
    if (b.offsetLeft < tablist.scrollLeft) tablist.scrollLeft = b.offsetLeft;
    else if (b.offsetLeft + b.offsetWidth > tablist.scrollLeft + tablist.clientWidth) tablist.scrollLeft = b.offsetLeft + b.offsetWidth - tablist.clientWidth;
  }
  // Says which side of the tab row has more tabs out of sight (a fade on a phone), so a cut-off row is not read as complete.
  function cue() {
    const max = tablist.scrollWidth - tablist.clientWidth;
    tablist.dataset.moreLeft = String(tablist.scrollLeft > 2);
    tablist.dataset.moreRight = String(max > 2 && tablist.scrollLeft < max - 2);
  }
  tablist.onscroll = cue;
  cues.get(tablist)?.disconnect();
  if (typeof ResizeObserver === "function") {
    const watch = new ResizeObserver(cue);
    watch.observe(tablist);
    buttons.forEach((b) => watch.observe(b)); // a tab that grows (a late font) changes what is out of sight
    cues.set(tablist, watch);
  }
  cue();
  function select(id, focus) {
    for (const b of buttons) {
      const on = b.dataset.tab === id;
      b.setAttribute("aria-selected", String(on));
      b.tabIndex = on ? 0 : -1;
      if (on && focus) b.focus();
      if (on) reveal(b);
    }
    fill(id);
    for (const p of panels.children) p.hidden = p.id !== `panel-${id}`;
  }
  return { select };
}
