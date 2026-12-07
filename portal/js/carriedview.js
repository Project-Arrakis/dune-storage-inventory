// Tau's Inventory and Reputation pages: what the character carries, in the console's groups with a filter, and the standing with each faction.
// Read-only: Tau's Repair, Give item and Add augments, and its liquid fill and augment columns, are not here (the data has none of them, and
// the portal changes nothing). A figure the dataset does not carry is Not reported, never 0.
import { h } from "./dom.js";
import { number, NOT_REPORTED } from "./format.js";
import { inventory, filterRows, durabilityPercent, reputation, GROUPS } from "./carried.js";
import { missing, table, tile } from "./views.js";

const PAGE = 100; // rows shown at a time; "Show more" adds the next page
const n = (v) => (v === null ? NOT_REPORTED : number(v));

export function renderInventory(feed) {
  const inv = inventory(feed.player);
  if (!inv) return missing("Inventory", "This copy has no list of what this character carries.");
  const backpack = inv.rows.filter((r) => r.kind === "Backpack").length;
  // a list cut at its limit gives only a lower bound, so the counts say "at least" instead of passing for the whole
  const least = inv.truncated ? "at least " : "";
  const slots = inv.maxSlots === null ? `${least}${number(backpack)} used` : `${least}${number(backpack)} of ${number(inv.maxSlots)}`;
  let kind = "all", query = "", shown = PAGE, timer = null;
  const status = h("p", { class: "sr", role: "status" });
  const count = h("span", { class: "sk-count", tabindex: "-1" });
  const out = h("div", null);
  const more = h("button", { type: "button", class: "btn cut" }, "Show more");
  const kinds = new Map();

  const say = () => { status.textContent = count.textContent; }; // the result count, spoken once a filter or group has been chosen
  const draw = () => {
    const found = filterRows(inv.rows, query, kind), list = found.slice(0, shown);
    for (const [b, k] of kinds) { b.setAttribute("aria-pressed", String(k === kind)); b.querySelector("em").textContent = String(filterRows(inv.rows, query, k).length); }
    count.textContent = !found.length ? "No items" : found.length > list.length ? `${number(list.length)} of ${number(found.length)} shown` : `${number(found.length)} ${found.length === 1 ? "item" : "items"}`;
    if (!found.length) {
      const clear = h("button", { type: "button", class: "btn cut" }, "Clear filter");
      clear.addEventListener("click", () => { query = ""; kind = "all"; search.value = ""; draw(); say(); search.focus(); });
      out.replaceChildren(h("div", { class: "empty-filter" }, h("p", { class: "dim" }, inv.rows.length ? "Nothing matches this filter." : "This character carries nothing in this copy."), inv.rows.length ? clear : null));
      more.hidden = true;
      return;
    }
    out.replaceChildren(table("Carried items", [["Item"], ["Group", false, "phone-hide"], ["Stack", true], ["Grade", true], ["Durability", true]],
      list.map((r) => {
        const pct = durabilityPercent(r);
        const dur = r.durability === null ? NOT_REPORTED : r.maxDurability === null ? number(r.durability) : `${number(r.durability)} of ${number(r.maxDurability)}${pct === null ? "" : ` (${pct})`}`;
        return [[r.fromKey ? `${r.name} (name from the game's key)` : r.name], [GROUPS.find((g) => g.kind === r.kind)?.label || "Other", false, "phone-hide"],
          [n(r.stacks), true], [r.grade === null ? "" : number(r.grade), true], [r.durability === null ? "" : dur, true]];
      })));
    more.hidden = found.length <= list.length;
    more.textContent = `Show more (${number(found.length - list.length)} left)`;
  };
  more.addEventListener("click", () => { shown += PAGE; draw(); say(); if (more.hidden) count.focus(); }); // the button that had focus is gone: focus moves to the count
  const search = h("input", { type: "search", class: "find", id: "inv-q", name: "inventory-filter" });
  search.addEventListener("input", () => { query = search.value; shown = PAGE; draw(); clearTimeout(timer); timer = setTimeout(say, 400); });
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Group" }, [["all", "All"], ...inv.groups.map((g) => [g.kind, g.label])].map(([k, label]) => {
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": "false" }, `${label} `, h("em", null, "0"));
    b.addEventListener("click", () => { kind = k; shown = PAGE; draw(); say(); });
    kinds.set(b, k);
    return b;
  }));
  draw();
  return h("div", { class: "stack" },
    h("section", { class: "panel cut", "aria-labelledby": "inv-h" },
      h("h2", { class: "eyebrow rule", id: "inv-h" }, "Inventory"),
      inv.truncated ? h("p", { class: "note" }, "The list was cut at its limit, so more is carried than is shown and the counts below are lower bounds.") : null,
      h("div", { class: "tiles" }, tile("Backpack slots", slots), tile("Backpack volume capacity", n(inv.maxVolume)), tile("Carried items", `${inv.truncated ? "at least " : ""}${number(inv.rows.length)}`)),
      h("div", { class: "sk-filters", role: "search" }, h("label", { class: "find-wrap" }, h("span", { class: "tile-label" }, "Filter by name or category"), search), seg, count),
      status, out, h("div", null, more),
      h("p", { class: "note" }, "Unique schematics are the ones this character has unlocked, not items it carries, and they are counted in the total. Liquid fill and augments are not in this copy, and nothing here repairs, gives or changes an item. A grade or durability a row does not carry is left empty.")));
}

export function renderReputation(feed) {
  const rows = reputation(feed.player);
  if (!rows) return missing("Reputation", "This copy has no faction reputation for this character.");
  const mine = rows.find((r) => r.mine);
  return h("section", { class: "panel cut", "aria-labelledby": "rep-h" },
    h("h2", { class: "eyebrow rule", id: "rep-h" }, "Reputation"),
    rows.length
      ? table("Standing with each faction", [["Faction"], ["Reputation", true], ["Rank", true], ["Rank limit", true, "phone-hide"]],
        rows.map((r) => [[r.mine ? `${r.faction} (your faction)` : r.faction], [n(r.reputation), true], [r.rank === null ? NOT_REPORTED : `${number(r.rank)} (estimated)`, true], [n(r.rankLimit), true, "phone-hide"]]))
      : h("p", { class: "dim" }, "The console lists no faction standing for this character."),
    h("p", { class: "note" }, `${mine ? `Your faction is ${mine.faction}, as on the summary.` : "The summary's faction is not one of these, so none is marked."} The console does not say which faction the character stands with, so the summary's faction is the one marked. The rank is the console's estimate.`));
}
