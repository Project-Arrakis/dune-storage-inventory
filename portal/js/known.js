// What the character knows or owns, as two lists: the recipes they have unlocked (Tau's Crafting page) and the building sets they own or have
// waiting (Tau's Building sets page). Pure functions, no DOM. Only the rows the character has are in the data, with the size of the whole catalog,
// so "N of M known" can be said; a section the console could not answer is null and the tab says so, never "none". A count the data does not
// carry is null (Not reported); nothing is recounted from the rows, which may be a cut list.
import { words } from "./carried.js";

const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const count = (v) => { const n = num(v); return n !== null && n >= 0 && Number.isInteger(n) ? n : null; };
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");

// The rows as the pages list them, in the console's order. `name` is the console's; without one the key in words, which the row says.
// A row with no usable name or key is not listed and is counted in `dropped`, so the page can say so.
function shape(list, keyField, fields, strip) {
  const rows = [];
  let dropped = 0;
  for (const r of list) {
    const key = r && typeof r === "object" && !Array.isArray(r) ? text(r[keyField]) : "";
    const name = r && typeof r === "object" && !Array.isArray(r) ? text(r.name) || words(key.replace(strip, "")) : "";
    if (!name) { dropped += 1; continue; }
    rows.push({ key, name, fromKey: !text(r.name), ...fields(r) });
  }
  return { rows, dropped };
}

// { total, known, truncated, dropped, rows: [{ key, name, fromKey, category, source, quality }], groups } or null
export function crafting(player) {
  const c = player && player.crafting;
  if (!c || typeof c !== "object" || !Array.isArray(c.rows)) return null;
  const { rows, dropped } = shape(c.rows, "recipe", (r) => ({ category: text(r.category) || null, source: text(r.source), quality: count(r.quality) }), /^Recipe_/i); // "Recipe_Sandbike" is the recipe of a Sandbike
  return { total: count(c.total), known: count(c.unlocked), truncated: c.truncated === true, dropped, rows, groups: groupsOf(rows, (r) => r.category) };
}

// { total, owned, pending, truncated, dropped, rows: [{ key, name, fromKey, group, status }], groups } or null
export function buildingSets(player) {
  const b = player && player.buildingSets;
  if (!b || typeof b !== "object" || !Array.isArray(b.rows)) return null;
  const { rows: all, dropped } = shape(b.rows, "item", (r) => ({ group: text(r.group) || null, status: r.status === "Owned" || r.status === "Pending" ? r.status : "" }), /^BuildingSet_/i);
  const rows = all.filter((r) => r.status);
  return { total: count(b.total), owned: count(b.owned), pending: count(b.pending), truncated: b.truncated === true, dropped: dropped + (all.length - rows.length), rows, groups: groupsOf(rows, (r) => r.group) };
}

// The rail's key of a group: a real group is "g:<label>", a row with no group is "none", and "all" is the All button, so a group that is
// literally called "all" or "Other" never collides with either.
export const groupKey = (label) => (label ? `g:${label}` : "none");

// The groups present in the rows, in order of first appearance, with their counts. A row with no group is its own entry (label "No group reported").
function groupsOf(rows, of) {
  const seen = new Map();
  for (const r of rows) { const k = groupKey(of(r)); seen.set(k, (seen.get(k) || 0) + 1); }
  return [...seen].map(([key, n]) => ({ key, label: key === "none" ? "No group reported" : key.slice(2), count: n }));
}

// Rows matching a filter (the name, or the group's own text) in one rail entry ("all", "none" or a group's key).
export function filterKnown(rows, query, key, of) {
  const q = String(query || "").trim().toLowerCase();
  return rows.filter((r) => (key === "all" || groupKey(of(r)) === key) && (!q || r.name.toLowerCase().includes(q) || (of(r) || "").toLowerCase().includes(q)));
}
