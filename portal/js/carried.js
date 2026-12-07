// What the character carries and how they stand with each faction: Tau's Inventory and Reputation pages, read-only. Pure functions, no DOM.
// A section the dataset does not hold is null (the tab says so); a figure it does not carry is null, never 0 (docs/PORTAL-TAU-GAPS.md).
// The console groups the carried items as Backpack, Gear (the character's worn items and the loadout, reported together) and Schematics.

const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const count = (v) => { const n = num(v); return n !== null && n >= 0 ? n : null; };
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");

// The game's own item key in words, for an item the console gave no name: "BP_ProcessedIce" -> "Processed Ice". Only used as given words, never
// a guess at the game's wording; the row says the name comes from the key.
export function words(key) {
  const k = text(key).replace(/^BP_/i, "").replace(/_+/g, " ").replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/([A-Z]+)([A-Z][a-z])/g, "$1 $2").trim();
  return k ? k.replace(/\s+/g, " ") : "";
}

export const GROUPS = [
  { kind: "Backpack", label: "Backpack" },
  { kind: "Gear", label: "Character" },
  { kind: "Loadout", label: "Loadout" },
  { kind: "Schematics", label: "Unique schematics" },
];
const KIND = new Map(GROUPS.map((g) => [g.kind, g]));

// { maxSlots, maxVolume, truncated, rows: [{ key, name, fromKey, category, stacks, grade, slot, kind, durability, maxDurability }], groups: [{ kind, label, count }] }
export function inventory(player) {
  const inv = player && player.inventory;
  if (!inv || typeof inv !== "object" || !Array.isArray(inv.rows)) return null;
  const rows = [];
  for (const r of inv.rows) {
    if (!r || typeof r !== "object" || Array.isArray(r)) continue;
    const key = text(r.item);
    const name = text(r.name) || words(key);
    if (!name) continue;
    rows.push({
      key, name, fromKey: !text(r.name), category: text(r.category), stacks: count(r.stacks), grade: count(r.quality), slot: count(r.slot),
      kind: KIND.has(r.kind) ? r.kind : "Other", durability: count(r.durability), maxDurability: count(r.maxDurability),
    });
  }
  const order = (r) => { const i = GROUPS.findIndex((g) => g.kind === r.kind); return i < 0 ? GROUPS.length : i; }; // the console's groups in order, then by slot
  rows.sort((a, b) => order(a) - order(b) || (a.slot === null) - (b.slot === null) || (a.slot ?? 0) - (b.slot ?? 0) || a.name.localeCompare(b.name));
  const groups = GROUPS.map((g) => ({ ...g, count: rows.filter((r) => r.kind === g.kind).length }));
  const other = rows.filter((r) => r.kind === "Other").length;
  if (other) groups.push({ kind: "Other", label: "Other", count: other });
  return { maxSlots: count(inv.maxSlots), maxVolume: count(inv.maxVolume), truncated: inv.truncated === true, rows, groups };
}

// Rows that match a filter (the name or category shown on the row) and a group ("all" or a kind).
export function filterRows(rows, query, kind) {
  const q = String(query || "").trim().toLowerCase();
  return rows.filter((r) => (kind === "all" || r.kind === kind) && (!q || r.name.toLowerCase().includes(q) || r.category.toLowerCase().includes(q)));
}

// Durability as words for the percent of its maximum: "82%", never rounded up to 100% unless it is at its maximum, "<1%" for a sliver, and null when either figure
// is missing, the maximum is not above 0, or the figure is over its maximum (the page then shows the two numbers alone).
export function durabilityPercent(r) {
  if (r.durability === null || r.maxDurability === null || !(r.maxDurability > 0) || r.durability > r.maxDurability) return null;
  if (r.durability >= r.maxDurability) return "100%";
  const p = (100 * r.durability) / r.maxDurability;
  return p > 0 && p < 1 ? "<1%" : `${Math.floor(p)}%`;
}

// [{ faction, reputation, rank, rankLimit, mine }]: the highest standing first. `mine` is the faction the summary names (the console does not say).
export function reputation(player) {
  const list = player && player.reputation;
  if (!Array.isArray(list)) return null;
  const mine = text(player.overview && player.overview.faction).toLowerCase();
  return list.filter((r) => r && typeof r === "object" && text(r.faction)).map((r) => ({
    faction: text(r.faction), reputation: num(r.reputation), rank: count(r.rank), rankLimit: count(r.rankLimit), mine: mine !== "" && text(r.faction).toLowerCase() === mine,
  })).sort((a, b) => (b.reputation ?? -Infinity) - (a.reputation ?? -Infinity) || a.faction.localeCompare(b.faction));
}
