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
  return { total: count(c.total), known: count(c.unlocked), truncated: c.truncated === true, dropped, rows, groups: groupsOf(rows, (r) => r.category, CRAFTING_CATEGORIES) };
}

// { total, owned, pending, truncated, dropped, rows: [{ key, name, fromKey, group, status }], groups } or null
export function buildingSets(player) {
  const b = player && player.buildingSets;
  if (!b || typeof b !== "object" || !Array.isArray(b.rows)) return null;
  const { rows: all, dropped } = shape(b.rows, "item", (r) => ({ group: text(r.group) || null, status: r.status === "Owned" || r.status === "Pending" ? r.status : "" }), /^BuildingSet_/i);
  const rows = all.filter((r) => r.status);
  return { total: count(b.total), owned: count(b.owned), pending: count(b.pending), truncated: b.truncated === true, dropped: dropped + (all.length - rows.length), rows, groups: groupsOf(rows, (r) => r.group) };
}

// { total, purchased, missingUnlock, truncated, dropped, rows: [{ key, name, fromKey, category, group, type, state, isNew, unlocked }], groups } or null.
// The rows are the items the character has an entry for; "Missing" ones are only counted in `total`. `unlocked` is the console's own flag (purchased AND
// the unlock it pays for is in place); the state word the page shows is worked out in `researchState`.
export function research(player) {
  const r0 = player && player.research;
  if (!r0 || typeof r0 !== "object" || !Array.isArray(r0.rows)) return null;
  const { rows, dropped } = shape(r0.rows, "key", (r) => ({
    category: text(r.category) || null, group: text(r.group), type: text(r.type), state: text(r.state),
    isNew: r.isNew === true, unlocked: typeof r.unlocked === "boolean" ? r.unlocked : null,
  }), /^Research_/i);
  return { total: count(r0.total), purchased: count(r0.purchased), missingUnlock: count(r0.missingUnlock), truncated: r0.truncated === true, dropped, rows, groups: groupsOf(rows, (r) => r.category, RESEARCH_CATEGORIES) };
}

// The state as Tau words it: Unlocked, Purchased with the unlock missing, or the console's own word; null when the row has neither a flag nor a word.
export function researchState(r) {
  if (r.unlocked === true) return "Unlocked";
  if (r.unlocked === false && r.state === "Purchased") return "Purchased, unlock missing";
  return r.state || null;
}

export const JOURNEY_GROUPS = [["story", "Story"], ["contract", "Contract"], ["codex", "Codex"], ["tutorial", "Tutorial"]];

// { groups: [{ key, label, present, total, complete, truncated }], truncated, dropped, rows: [{ key, name, fromKey, group (the label), depth, status, pendingReward }], rail } or null.
// Only the nodes the character has progressed are rows, in the console's order within each group. Every group is in `groups`: one the data lacks has present: false
// (its figures are Not reported), and a group with figures but no rows array still keeps its figures. Null only when no group is there at all.
export function journey(player) {
  const j = player && player.journey;
  if (!j || typeof j !== "object" || Array.isArray(j)) return null;
  const groups = [], rows = [];
  let dropped = 0;
  for (const [id, label] of JOURNEY_GROUPS) {
    const g = j[id];
    if (!g || typeof g !== "object" || Array.isArray(g)) { groups.push({ key: groupKey(label), label, present: false, total: null, complete: null, truncated: false }); continue; }
    const shaped = shape(Array.isArray(g.rows) ? g.rows : [], "key", (r) => ({ group: label, depth: count(r.depth) ?? 0, status: text(r.status), pendingReward: r.pendingReward === true }), /^$/);
    dropped += shaped.dropped;
    rows.push(...shaped.rows);
    groups.push({ key: groupKey(label), label, present: true, total: count(g.total), complete: count(g.complete), truncated: g.truncated === true });
  }
  if (!groups.some((g) => g.present)) return null;
  return { groups, truncated: groups.some((g) => g.truncated), dropped, rows, rail: groupsOf(rows, (r) => r.group) };
}

// The rail's key of a group: a real group is "g:<label>", a row with no group is "none", and "all" is the All button, so a group that is
// literally called "all" or "Other" never collides with either.
export const groupKey = (label) => (label ? `g:${label}` : "none");

// The groups present in the rows, in order of first appearance, with their counts. A row with no group is its own entry (label "No group reported").
function groupsOf(rows, of, order = null) {
  const seen = new Map();
  for (const r of rows) { const k = groupKey(of(r)); seen.set(k, (seen.get(k) || 0) + 1); }
  const list = [...seen].map(([key, n]) => ({ key, label: key === "none" ? "No group reported" : key.slice(2), count: n }));
  if (!order) return list;
  // Tau's own order for the categories it knows; one it does not know follows, in the order it first appeared; "No group reported" is last.
  const at = (g) => (g.key === "none" ? order.length + 2 : order.findIndex((o) => o.toLowerCase() === g.label.toLowerCase()) + 1 || order.length + 1);
  return list.map((g, i) => ({ g, i })).sort((x, y) => at(x.g) - at(y.g) || x.i - y.i).map((x) => x.g);
}

// The categories of Tau's Research page, in its order (the game's Water Discipline first); its Crafting page lists the same without Augmentations and Uniques.
export const RESEARCH_CATEGORIES = ["Water Discipline", "Combat", "Construction", "Exploration", "Vehicles", "Augmentations", "Uniques", "Essentials"];
export const CRAFTING_CATEGORIES = RESEARCH_CATEGORIES.filter((c) => c !== "Augmentations" && c !== "Uniques");

// Rows matching a filter (the name, or the group's own text) in one rail entry ("all", "none" or a group's key).
export function filterKnown(rows, query, key, of) {
  const q = String(query || "").trim().toLowerCase();
  return rows.filter((r) => (key === "all" || groupKey(of(r)) === key) && (!q || r.name.toLowerCase().includes(q) || (of(r) || "").toLowerCase().includes(q)));
}
