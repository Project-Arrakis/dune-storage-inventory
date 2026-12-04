// The Storage tab's rules, no DOM. Tau's Bases > Inventory (boxes and what is in them) and the cargo hold of a vehicle, from the
// dataset's `player.storage` and `player.vehicles[].cargo`. Nothing is guessed: a section the dataset does not carry gives null (the
// page says "Not reported"), a figure it does not carry is null, and a count of nothing is never shown as 0 unless the dataset says so.
import { kind, baseLabel, vehicleLabel, vehicleKind } from "./rules.js";
import { itemName } from "./catalog.js";

const num = (v) => (v == null || v === "" || typeof v === "boolean" || !Number.isFinite(Number(v)) ? null : Number(v));
const count = (v) => { const n = num(v); return n !== null && n >= 0 ? n : null; }; // a negative count is a bad number, not a value
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");
const rows = (v) => (Array.isArray(v) ? v.filter((x) => x && typeof x === "object" && !Array.isArray(x)) : null);

// Tau's four groups of a base's containers, with the names the build menu shows. A closed table: a type it does not hold is put in
// Other (Tau lists only the types it knows; here a box the page cannot place is still shown, under the group that says so).
export const GROUPS = [["storage", "Storage"], ["refining", "Refining"], ["crafting", "Crafting"], ["other", "Other"]];
const TYPE_GROUP = {};
const add = (group, names) => { for (const n of names) TYPE_GROUP[typeKey(n)] = group; };
function typeKey(v) {
  return String(v ?? "").toLowerCase().replace(/^da_bld_/, "").replace(/^bp_/, "").replace(/_?placeable$/, "").replace(/[^a-z0-9]/g, "").replace(/^c4(?=[a-z])/, "");
}
add("storage", ["Storage Container", "Medium Storage Container", "Developer Storage Container", "Chest", "Small Storage Container", "SpiceSilo", "GenericContainer",
  "Ammunition Chest", "AmmoContainer", "Salvage Locker", "ComponentsContainer", "Medical Storage Bin", "MedicalContainer", "Mineral Vault", "OreContainer",
  "Sand Silo", "SandContainer", "Schematic Archive", "SchematicContainer"]);
add("refining", ["Small Ore Refinery", "Medium Ore Refinery", "Large Ore Refinery", "Small Chemical Refinery", "Medium Chemical Refinery", "Spice Refinery",
  "Medium Spice Refinery", "Large Spice Refinery"]);
add("crafting", ["Fabricator", "Survival Fabricator", "Vehicles Fabricator", "Weapons Fabricator", "Garment Fabricator", "WearablesFabricator", "Advanced Survival Fabricator",
  "Advanced Vehicles Fabricator", "Advanced Weapons Fabricator", "Advanced Garment Fabricator", "AdvancedWearablesFabricator"]);
add("other", ["Recycler", "Repair Station", "Sub-Fief Console", "Advanced Sub-Fief", "Totem Small", "Totem"]);
export const groupOf = (type) => (Object.hasOwn(TYPE_GROUP, typeKey(type)) ? TYPE_GROUP[typeKey(type)] : "other");

// One item row. The id is the game's template id text (SpiceMelange); the name is the game's own (portal/js/catalog.js), or the id as words when
// the catalog has none. Durability is a percent: a value outside 0 to 100 is not read.
export function itemRow(r) {
  const id = text(r.item ?? r.templateId); // the hosted contract says `item`; the local build keeps the console's `templateId`, `qualityLevel`, `stackCount`
  const durability = num(r.lowestDurabilityPercent);
  return { id, name: itemName(id) || "Unnamed item", quality: count(r.quality ?? r.qualityLevel), quantity: count(r.quantity), stacks: count(r.stacks ?? r.stackCount),
    durability: durability !== null && durability >= 0 && durability <= 100 ? durability : null, augments: count(r.augmentCount) };
}
const items = (v) => { const list = rows(v); return list ? list.map(itemRow) : null; };

// What a list of item rows holds: the rows (one item at one grade), and the stacks and the total quantity only when every row gives its own.
export function holds(list) {
  if (!list) return { lines: null, quantity: null, stacks: null };
  const sum = (key) => (list.every((x) => x[key] !== null) ? list.reduce((n, x) => n + x[key], 0) : null);
  return { lines: list.length, quantity: sum("quantity"), stacks: sum("stacks") };
}
// The same three figures over a list of boxes: each is null unless every box gives it.
export function sumBoxes(boxes) {
  const sum = (key) => (boxes.every((c) => c[key] !== null) ? boxes.reduce((n, c) => n + c[key], 0) : null);
  return { lines: sum("lines"), quantity: sum("quantity"), stacks: sum("stacks") };
}

// The bases and their containers, or null when the dataset has no storage section (the build could not read it): never an empty list
// in its place. `truncated` says the build cut the list.
export function storage(player) {
  const s = player && player.storage;
  if (!s || typeof s !== "object" || Array.isArray(s)) return null;
  const list = rows(s.bases);
  if (!list) return null;
  const out = list.map((b) => {
    const containers = rows(b.containers);
    const boxes = containers ? containers.map((c, i) => {
      const type = text(c.type), list2 = items(c.items);
      const shown = (s) => (/^BP_/i.test(s) ? kind(s) : s); // a blueprint key is never shown (see vehicleKind in rules.js)
      return { index: i, name: shown(text(c.name)) || shown(type), type: shown(type), group: groupOf(type), items: list2, ...holds(list2) };
    }) : null;
    const known = boxes && boxes.every((c) => c.items !== null);
    const all = known ? sumBoxes(boxes) : { lines: null, quantity: null, stacks: null };
    return { name: baseLabel(b), map: text(b.map), sietch: text(b.sietch), containers: boxes, lines: all.lines, quantity: all.quantity, stacks: all.stacks };
  });
  return { bases: out, truncated: s.truncated === true };
}

// The vehicles that carry a cargo hold section, with its room. A vehicle with no `cargo` is not listed; `without` counts them.
export function cargo(player) {
  const list = rows(player && player.vehicles);
  if (!list) return null;
  const withCargo = [];
  for (const [index, v] of list.entries()) {
    const c = v.cargo && typeof v.cargo === "object" && !Array.isArray(v.cargo) ? v.cargo : null;
    if (!c) continue;
    const its = items(c.items);
    withCargo.push({ index, name: vehicleLabel(v), type: vehicleKind(v.type) || "Vehicle", map: text(v.map), maxSlots: count(c.maxSlots), usedSlots: count(c.usedSlots), items: its, ...holds(its) });
  }
  // `known` is false when no vehicle carries a cargo section at all: the copy then does not say, which is not the same as no hold
  return { vehicles: withCargo, without: list.length - withCargo.length, known: withCargo.length > 0 };
}

// Tau's hold line: "N of M slots used", (full) at the limit, and "nearly full" from 80%. No hold when the vehicle has no slots.
export function room(c) {
  const stored = (c.usedSlots !== null && c.usedSlots > 0) || (c.lines !== null && c.lines > 0);
  if (c.maxSlots === 0 && !stored) return { state: "none", words: "This vehicle has no cargo hold (no storage part)." };
  const used = c.usedSlots;
  // a hold with no slots that still lists items, or a hold without both figures, is given by its lines, not by a room that cannot be worked out
  if (c.maxSlots === null || c.maxSlots === 0 || used === null) return { state: "plain", words: c.lines === null ? "Slots: Not reported" : `${c.lines} ${c.lines === 1 ? "item row" : "item rows"}` };
  if (used >= c.maxSlots) return { state: "full", words: `${used} of ${c.maxSlots} slots (full)` };
  return { state: used >= c.maxSlots * 0.8 ? "near" : "ok", words: `${used} of ${c.maxSlots} slots used` };
}

// ---- big lists: what a base with a hundred boxes and hundreds of item lines needs -------------------------------------------------------
// Pure helpers for the Storage tab: the most stored items of a base, a search over container and item names, the sorts, and paging. A
// quantity the dataset does not carry is never counted as 0: it is left out of a total, and sorts last.
const fold = (s) => String(s ?? "").trim().toLowerCase();

// The items a base holds most of, by total quantity over every container and grade. A line without a quantity adds nothing and marks the
// item `partial` (its total is at least the figure); an item with no quantity at all is not a row.
export function topContents(containers, n = 5) {
  const totals = new Map();
  for (const c of containers || []) for (const x of c.items || []) {
    const key = x.id || x.name, row = totals.get(key) || { name: x.name, quantity: 0, known: 0, partial: false };
    if (x.quantity === null) row.partial = true; // the total of this item is then at least what is shown
    else { row.quantity += x.quantity; row.known += 1; }
    totals.set(key, row);
  }
  return [...totals.values()].filter((r) => r.known > 0).sort((a, b) => b.quantity - a.quantity || a.name.localeCompare(b.name, "en")).slice(0, n);
}

// Does an item line match what was typed (its name, or the game's id)?
export const itemMatches = (x, q) => { const t = fold(q); return !t || fold(x.name).includes(t) || fold(x.id).includes(t); };
export const filterItems = (list, q) => (list || []).filter((x) => itemMatches(x, q));
// A container matches when its name or type does, or any item in it does; `lines` counts the item lines that match.
export function boxMatch(c, q) {
  const t = fold(q);
  if (!t) return { box: true, lines: c.lines };
  const lines = filterItems(c.items, t).length;
  return { box: fold(c.name).includes(t) || fold(c.type).includes(t) || lines > 0, lines };
}
export const filterBoxes = (list, q) => list.filter((c) => boxMatch(c, q).box);

export const SORTS = [["items", "Most rows"], ["quantity", "Most stored"], ["name", "Name"]];
// A new array. A figure the box does not carry goes last in either sort; the tie is the name, then the place in the list.
export function sortBoxes(list, mode) {
  const by = (c) => (mode === "quantity" ? c.quantity : mode === "name" ? null : c.lines);
  return list.slice().sort((a, b) => {
    if (mode !== "name") {
      const x = by(a), y = by(b);
      if ((x === null) !== (y === null)) return x === null ? 1 : -1;
      if (x !== null && x !== y) return y - x;
    }
    const x = a.name ? String(a.name) : null, y = b.name ? String(b.name) : null; // a box with no name goes last
    if ((x === null) !== (y === null)) return x === null ? 1 : -1;
    return (x === null ? 0 : x.localeCompare(y, "en")) || a.index - b.index;
  });
}

// The first `shown` of a list, and how many are left.
export const pageOf = (list, shown) => ({ rows: list.slice(0, shown), left: Math.max(0, list.length - shown) });
