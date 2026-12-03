// Tau's Crafting and Building sets pages, read-only: one shared list view (a group rail with counts, a filter, paging, a table) fed the rows
// the character has, with "N of M" over the whole catalog. A figure the data lacks is Not reported, never 0.
import { h } from "./dom.js";
import { number, NOT_REPORTED } from "./format.js";
import { crafting, buildingSets, research, researchState, journey, filterKnown } from "./known.js";
import { missing, table, tile } from "./views.js";

const PAGE = 100; // rows shown at a time; "Show more" adds the next page
const n = (v) => (v === null ? NOT_REPORTED : number(v));
const rowName = (r) => (r.fromKey ? `${r.name} (name from the game's key)` : r.name);

// cfg: { id, title, caption, nameHeader?, nameCell?(row), groupName (the rail's label), of(row) -> group, columns: [[header, cell(row), numeric?]], tiles: [[label, value]], notes: [text], noun: [one, many], verb, truncated, dropped, empty }
function listView(cfg, rows, groups) {
  const labelOf = new Map([["all", "All"], ...groups.map((g) => [g.key, g.label])]);
  let group = "all", query = "", shown = PAGE, timer = null;
  const status = h("p", { class: "sr", role: "status" });
  const count = h("span", { class: "sk-count", tabindex: "-1" });
  const out = h("div", null);
  const more = h("button", { type: "button", class: "btn cut" }, "Show more");
  const rail = new Map();
  const say = () => { status.textContent = `${count.textContent}${group === "all" ? "" : ` in ${labelOf.get(group)}`}${query.trim() ? `, matching "${query.trim()}"` : ""}`; }; // what a screen reader hears: the count, the group and the filter
  const draw = () => {
    const found = filterKnown(rows, query, group, cfg.of), list = found.slice(0, shown);
    for (const [b, g] of rail) { b.setAttribute("aria-pressed", String(g === group)); b.querySelector("em").textContent = String(filterKnown(rows, query, g, cfg.of).length); }
    count.textContent = !found.length ? `No ${cfg.noun[1]}` : found.length > list.length ? `${number(list.length)} of ${number(found.length)} shown` : `${number(found.length)} ${found.length === 1 ? cfg.noun[0] : cfg.noun[1]}`;
    if (!found.length) {
      const clear = h("button", { type: "button", class: "btn cut" }, "Clear filter");
      clear.addEventListener("click", () => { query = ""; group = "all"; search.value = ""; draw(); say(); search.focus(); });
      out.replaceChildren(h("div", { class: "empty-filter" }, h("p", { class: "dim" }, rows.length ? "Nothing matches this filter." : cfg.empty), rows.length ? clear : null));
      more.hidden = true;
      return;
    }
    out.replaceChildren(table(cfg.caption, [[cfg.nameHeader || "Name"], ...cfg.columns.map((c) => [c[0], c[2]])],
      list.map((r) => [[cfg.nameCell ? cfg.nameCell(r) : rowName(r)], ...cfg.columns.map((c) => [c[1](r), c[2]])])));
    more.hidden = found.length <= list.length;
    more.textContent = `Show more (${number(found.length - list.length)} left)`;
  };
  more.addEventListener("click", () => { shown += PAGE; draw(); say(); if (more.hidden) count.focus(); }); // the button that had focus is gone: focus moves to the count
  const search = h("input", { type: "search", class: "find", id: `${cfg.id}-q`, name: `${cfg.id}-filter` });
  search.addEventListener("input", () => { query = search.value; shown = PAGE; draw(); clearTimeout(timer); timer = setTimeout(say, 400); });
  const seg = h("div", { class: "seg", role: "group", "aria-label": cfg.groupName }, [["all", "All"], ...groups.map((g) => [g.key, g.label])].map(([g, label]) => {
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": "false" }, `${label} `, h("em", null, "0"));
    b.addEventListener("click", () => { group = g; shown = PAGE; draw(); say(); });
    rail.set(b, g);
    return b;
  }));
  draw();
  return h("div", { class: "stack" },
    h("section", { class: "panel cut", "aria-labelledby": `${cfg.id}-h` },
      h("h2", { class: "eyebrow rule", id: `${cfg.id}-h` }, cfg.title),
      cfg.truncated ? h("p", { class: "note" }, cfg.cutNote || `The list was cut at its limit, so more is ${cfg.verb} than is shown.`) : null,
      cfg.dropped ? h("p", { class: "note" }, `${number(cfg.dropped)} ${cfg.dropped === 1 ? "entry" : "entries"} in this copy had no name or key and ${cfg.dropped === 1 ? "is" : "are"} not listed.`) : null,
      h("div", { class: "tiles" }, cfg.tiles.map(([l, v]) => tile(l, v))),
      h("div", { class: "sk-filters", role: "search" }, h("label", { class: "find-wrap" }, h("span", { class: "tile-label" }, "Filter by name or " + cfg.groupName.toLowerCase()), search), seg, count),
      status, out, h("div", null, more),
      cfg.notes.map((t) => h("p", { class: "note" }, t))));
}

const of = (key) => (r) => r[key];
// a count the data does not carry is Not reported: it is never recounted from the listed rows, which may be a cut list

export function renderCrafting(feed) {
  const c = crafting(feed.player);
  if (!c) return missing("Crafting", "This copy does not list which recipes this character has unlocked.");
  return listView({
    id: "craft", title: "Crafting", caption: "Known recipes", groupName: "Category", of: of("category"), noun: ["recipe", "recipes"], verb: "known", truncated: c.truncated, dropped: c.dropped,
    empty: "No recipe is unlocked in this copy.",
    columns: [["Category", (r) => r.category || NOT_REPORTED], ["Source", (r) => r.source || NOT_REPORTED], ["Quality", (r) => n(r.quality), true]],
    tiles: [["Recipes known", c.known === null ? NOT_REPORTED : c.total === null ? number(c.known) : `${number(c.known)} of ${number(c.total)}`]],
    notes: ["Only the recipes this character has unlocked are listed; the rest of the game's recipes are counted, not named. A recipe the console gave no name shows the game's key in words and says so. Nothing here crafts or unlocks anything."],
  }, c.rows, c.groups);
}

export function renderBuildingSets(feed) {
  const b = buildingSets(feed.player);
  if (!b) return missing("Building sets", "This copy does not say which building sets this character owns.");
  return listView({
    id: "sets", title: "Building sets", caption: "Building sets owned or pending", groupName: "Group", of: of("group"), noun: ["set", "sets"], verb: "owned or pending", truncated: b.truncated, dropped: b.dropped,
    empty: "No building set is owned or pending in this copy.",
    columns: [["Group", (r) => r.group || NOT_REPORTED], ["Status", (r) => (r.status === "Owned" ? "Learned" : "Pending")]],
    tiles: [["Sets learned", b.owned === null ? NOT_REPORTED : b.total === null ? number(b.owned) : `${number(b.owned)} of ${number(b.total)}`], ["Sets pending", n(b.pending)]],
    notes: ["Only the sets this character owns or has waiting are listed; the rest are counted, not named. Learned is a set the console reports as owned, Pending one it reports as waiting. Nothing here grants or removes a set."],
  }, b.rows, b.groups);
}

export function renderResearch(feed) {
  const r = research(feed.player);
  if (!r) return missing("Research", "This copy does not list this character's research.");
  return listView({
    id: "research", title: "Research", caption: "Research the character has an entry for", nameHeader: "Research", groupName: "Category", of: of("category"), noun: ["item", "items"], verb: "listed", cutNote: "The list was cut at its limit, so more research has an entry than is shown.", truncated: r.truncated, dropped: r.dropped,
    empty: "No research entry is listed in this copy.",
    columns: [["Type", (x) => x.type || NOT_REPORTED], ["Product group", (x) => x.group || NOT_REPORTED], ["State", (x) => `${researchState(x) || NOT_REPORTED}${x.isNew ? " (new)" : ""}`]],
    tiles: [["Research purchased", r.purchased === null ? NOT_REPORTED : r.total === null ? number(r.purchased) : `${number(r.purchased)} of ${number(r.total)}`], ["Purchased, unlock missing", n(r.missingUnlock)]],
    notes: ["Only the research this character has an entry for is listed; items it has nothing for are counted, not named. Unlocked means purchased and the unlock it pays for is in place; Purchased, unlock missing means the console reports the purchase without its unlock. A name the console did not give shows the game's key in words and says so. Nothing here buys or repairs research."],
  }, r.rows, r.groups);
}

export function renderJourney(feed) {
  const j = journey(feed.player);
  if (!j) return missing("Journey", "This copy does not list this character's journey.");
  // the indent is the node's depth; a screen reader hears the level too (a node with no depth is shown unindented)
  const depth = (x) => h("span", { class: `depth-${Math.min(x.depth, 6)}` }, x.depth > 0 ? h("span", { class: "sr" }, `Level ${x.depth + 1}: `) : null, rowName(x));
  const cut = j.groups.filter((g) => g.truncated).map((g) => g.label);
  const listed = j.rows.length > 0;
  return listView({
    id: "journey", title: "Journey", caption: "Journey nodes the character has progressed", nameHeader: "Node", nameCell: depth, groupName: "Journey", of: of("group"), noun: ["node", "nodes"], verb: "progressed", cutNote: `${cut.join(" and ")} ${cut.length === 1 ? "was" : "were"} cut at its limit, so more nodes have progressed there than are shown.`, truncated: j.truncated, dropped: j.dropped,
    empty: j.groups.some((g) => (g.complete ?? 0) > 0 || g.truncated) ? "Nodes are counted but not listed in this copy." : "No journey node has been progressed in this copy.",
    columns: [["Status", (x) => `${x.status || NOT_REPORTED}${x.pendingReward ? ", reward pending" : ""}`]],
    tiles: j.groups.map((g) => [`${g.label} complete`, !g.present || g.complete === null ? NOT_REPORTED : g.total === null ? number(g.complete) : `${number(g.complete)} of ${number(g.total)}`]),
    notes: ["Only the nodes this character has progressed are listed, in the console's order and indented by depth; nodes not started are counted, not named. Names are the console's own wording (the one Tau shows); a node the console's data file does not know is worded from its key. Nothing here completes or claims anything."],
  }, j.rows, j.rail);
}
