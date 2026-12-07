import test from "node:test";
import assert from "node:assert/strict";
import { inventory, reputation, filterRows, durabilityPercent, words } from "../js/carried.js";

test("a dataset without the sections gives null, so the tab says so instead of showing zero", () => {
  for (const p of [{}, { inventory: null }, { inventory: {} }, { inventory: { rows: "x" } }, { inventory: [] }]) assert.equal(inventory(p), null, JSON.stringify(p));
  for (const p of [{}, { reputation: null }, { reputation: {} }, { reputation: "x" }]) assert.equal(reputation(p), null, JSON.stringify(p));
});

test("inventory rows: the console's name wins, else the key in words and marked as such; figures that are absent stay null", () => {
  const inv = inventory({ inventory: { maxSlots: 40, maxVolume: 300, rows: [
    { item: "BP_ProcessedIce", stacks: 5, slot: 2, kind: "Backpack" },
    { item: "Literjon", name: "Literjon", stacks: 1, slot: 0, kind: "Backpack", quality: 2 },
    { item: "X", name: "Shield", kind: "Gear", durability: 5, maxDurability: 10 },
    { name: "", item: "" }, null, "x",
  ] } });
  assert.deepEqual(inv.rows.map((r) => r.name), ["Literjon", "Processed Ice", "Shield"]); // by group, then slot, no-slot last; the nameless and bad rows are dropped
  assert.equal(inv.rows[1].fromKey, true);
  assert.equal(inv.rows[0].fromKey, false);
  assert.equal(inv.rows[0].grade, 2);
  assert.equal(inv.rows[2].grade, null);
  assert.equal(inv.rows[2].stacks, null); // never 0 by default
  assert.equal(inv.maxSlots, 40);
  assert.deepEqual(inv.groups.map((g) => [g.kind, g.count]), [["Backpack", 2], ["Gear", 1], ["Loadout", 0], ["Schematics", 0]]);
});

test("a Loadout row is its own group on the classic page, apart from the worn gear", () => {
  const inv = inventory({ inventory: { rows: [{ item: "A", name: "Suit", kind: "Gear" }, { item: "B", name: "Pistol", kind: "Loadout" }] } });
  assert.deepEqual(inv.groups.map((g) => [g.label, g.count]), [["Backpack", 0], ["Character", 1], ["Loadout", 1], ["Unique schematics", 0]]);
  assert.deepEqual(inv.rows.map((r) => [r.name, r.kind]), [["Suit", "Gear"], ["Pistol", "Loadout"]]);
  assert.equal(inv.groups.some((g) => g.kind === "Other"), false, "a Loadout row is not Other");
});

test("figures must be real non-negative numbers; text, booleans and negatives are not figures; an unknown kind is Other", () => {
  const inv = inventory({ inventory: { maxSlots: "40", maxVolume: -1, truncated: "yes", rows: [{ item: "A", stacks: "3", quality: true, slot: -1, kind: "Wat", durability: 1, maxDurability: 0 }] } });
  const r = inv.rows[0];
  assert.deepEqual([inv.maxSlots, inv.maxVolume, inv.truncated], [null, null, false]);
  assert.deepEqual([r.stacks, r.grade, r.slot, r.kind], [null, null, null, "Other"]);
  assert.equal(durabilityPercent(r), null); // a maximum of 0 gives no percent
  assert.deepEqual(inv.groups.at(-1), { kind: "Other", label: "Other", count: 1 });
});

test("durability is a percent of its maximum, never rounded to 100 or 0 by mistake, and absent when it cannot be said", () => {
  assert.equal(durabilityPercent({ durability: 410, maxDurability: 500 }), "82%");
  assert.equal(durabilityPercent({ durability: 499, maxDurability: 500 }), "99%"); // not 100
  assert.equal(durabilityPercent({ durability: 500, maxDurability: 500 }), "100%");
  assert.equal(durabilityPercent({ durability: 1, maxDurability: 500 }), "<1%"); // not 0
  assert.equal(durabilityPercent({ durability: 0, maxDurability: 500 }), "0%");
  assert.equal(durabilityPercent({ durability: 600, maxDurability: 500 }), null); // over its maximum: the numbers stand alone
  assert.equal(durabilityPercent({ durability: null, maxDurability: 500 }), null);
});

test("the filter matches the name or category shown, within a group", () => {
  const rows = inventory({ inventory: { rows: [
    { item: "ProcessedIce", name: "Processed Ice", category: "Resources", kind: "Backpack" },
    { item: "Maula", name: "Maula Pistol", category: "Weapons", kind: "Gear" },
  ] } }).rows;
  assert.equal(filterRows(rows, "", "all").length, 2);
  assert.equal(filterRows(rows, "ICE", "all").length, 1);
  assert.equal(filterRows(rows, "weapons", "all").length, 1);
  assert.equal(filterRows(rows, "ProcessedIce", "all").length, 0); // the key is not on the row, so it is not searched
  assert.equal(filterRows(rows, "maula", "Backpack").length, 0);
  assert.equal(filterRows(rows, "  ", "Gear").length, 1);
});

test("the key in words", () => {
  assert.equal(words("BP_ProcessedIce"), "Processed Ice");
  assert.equal(words("Water_Literjon"), "Water Literjon");
  assert.equal(words("HTTPServer"), "HTTP Server");
  assert.equal(words(""), "");
  assert.equal(words(null), "");
});

test("reputation: highest first, the summary's faction is marked, rank and limit stay null when absent", () => {
  const rows = reputation({ overview: { faction: "atreides" }, reputation: [
    { faction: "Harkonnen", reputation: 120, rank: 1, rankLimit: 1000 },
    { faction: "Atreides", reputation: 8450, rank: 4 },
    { faction: "Smugglers", rank: 0 },
    { faction: "" }, null,
  ] });
  assert.deepEqual(rows.map((r) => r.faction), ["Atreides", "Harkonnen", "Smugglers"]);
  assert.deepEqual(rows.map((r) => r.mine), [true, false, false]);
  assert.equal(rows[0].rankLimit, null);
  assert.equal(rows[2].reputation, null);
  assert.equal(rows[2].rank, 0); // 0 is a rank when the data says so
  assert.deepEqual(reputation({ reputation: [] }), []);
  assert.equal(reputation({ reputation: [{ faction: "A", reputation: 1 }] })[0].mine, false); // no faction on the summary: none is marked
});
