import test from "node:test";
import assert from "node:assert/strict";
import { crafting, buildingSets, filterKnown, groupKey } from "../js/known.js";

test("a dataset without the sections gives null: unknown is never shown as none", () => {
  for (const p of [{}, { crafting: null }, { crafting: {} }, { crafting: { rows: "x" } }, { crafting: [] }]) assert.equal(crafting(p), null, JSON.stringify(p));
  for (const p of [{}, { buildingSets: null }, { buildingSets: {} }, { buildingSets: { rows: 1 } }, { buildingSets: [] }]) assert.equal(buildingSets(p), null, JSON.stringify(p));
});

test("crafting: the console's name, else the key in words and marked; the catalog size and known count are figures or null", () => {
  const c = crafting({ crafting: { total: 412, unlocked: 3, rows: [
    { recipe: "Recipe_StillsuitBody", name: "Stillsuit Body", category: "Essentials", source: "Schematics", quality: 1 },
    { recipe: "Water_Literjon", category: "Essentials" },
    { recipe: "Recipe_FoundationBasic" },
    { recipe: "", name: "" }, null, "x",
  ] } });
  assert.deepEqual(c.rows.map((r) => r.name), ["Stillsuit Body", "Water Literjon", "Foundation Basic"]);
  assert.deepEqual(c.rows.map((r) => r.fromKey), [false, true, true]);
  assert.equal(c.rows[1].quality, null); // never 0 by default
  assert.deepEqual([c.total, c.known, c.truncated], [412, 3, false]);
  assert.deepEqual(c.groups, [{ key: "g:Essentials", label: "Essentials", count: 2 }, { key: "none", label: "No group reported", count: 1 }]);
  assert.equal(c.dropped, 3); // the nameless row, null and "x" are counted, not silently lost
  const bad = crafting({ crafting: { total: "412", unlocked: -1, truncated: "yes", rows: [] } });
  assert.deepEqual([bad.total, bad.known, bad.truncated], [null, null, false]);
});

test("building sets: only Owned and Pending rows, a row with another status is dropped, counts are figures or null", () => {
  const b = buildingSets({ buildingSets: { total: 38, owned: 1, pending: 1, rows: [
    { item: "A", name: "Basic", group: "Starter", status: "Owned" },
    { item: "B", name: "Fremen", group: "Faction", status: "Pending" },
    { item: "C", name: "Nope", status: "Locked" },
    { item: "D", name: "NoGroup", status: "Owned" },
  ] } });
  assert.deepEqual(b.rows.map((r) => r.name), ["Basic", "Fremen", "NoGroup"]);
  assert.deepEqual(b.groups.map((g) => [g.key, g.count]), [["g:Starter", 1], ["g:Faction", 1], ["none", 1]]);
  assert.equal(b.dropped, 1); // the Locked row
  assert.deepEqual([b.total, b.owned, b.pending], [38, 1, 1]);
});

test("a count the data does not carry stays null: nothing is recounted from the rows, which may be a cut list", () => {
  const c = crafting({ crafting: { truncated: true, rows: [{ recipe: "A", name: "A" }] } });
  assert.deepEqual([c.total, c.known, c.truncated], [null, null, true]);
  const b = buildingSets({ buildingSets: { rows: [{ item: "X", name: "X", status: "Owned" }] } });
  assert.deepEqual([b.total, b.owned, b.pending], [null, null, null]);
});

test("a group called All or Other, and a row with no group, are three different rail entries", () => {
  const rows = crafting({ crafting: { rows: [{ recipe: "A", name: "A", category: "all" }, { recipe: "B", name: "B", category: "Other" }, { recipe: "C", name: "C" }] } });
  assert.deepEqual(rows.groups.map((g) => g.key), ["g:all", "g:Other", "none"]);
  const of = (r) => r.category;
  assert.deepEqual(filterKnown(rows.rows, "", "g:all", of).map((r) => r.name), ["A"]);
  assert.deepEqual(filterKnown(rows.rows, "", "none", of).map((r) => r.name), ["C"]);
  assert.equal(filterKnown(rows.rows, "", "all", of).length, 3);
  assert.equal(filterKnown(rows.rows, "other", "all", of).length, 1); // only a real group's text is searched, not the "no group" label
  assert.equal(groupKey(""), "none");
});

test("building set keys lose their prefix, and a key that is only the prefix is dropped and counted", () => {
  const b = buildingSets({ buildingSets: { rows: [{ item: "BuildingSet_Fremen", status: "Owned" }, { item: "BuildingSet_", status: "Owned" }] } });
  assert.deepEqual(b.rows.map((r) => r.name), ["Fremen"]);
  assert.equal(b.dropped, 1);
});

test("an empty list is a real answer (the console said so), not a missing section", () => {
  assert.deepEqual(crafting({ crafting: { total: 10, unlocked: 0, rows: [] } }).rows, []);
  assert.deepEqual(buildingSets({ buildingSets: { total: 10, owned: 0, pending: 0, rows: [] } }).rows, []);
});

test("the filter matches the name or the group shown, within a group", () => {
  const rows = crafting({ crafting: { rows: [
    { recipe: "A", name: "Stillsuit Body", category: "Essentials" }, { recipe: "B", name: "Maula Pistol", category: "Combat" } ] } }).rows;
  const of = (r) => r.category;
  assert.equal(filterKnown(rows, "", "all", of).length, 2);
  assert.equal(filterKnown(rows, "PISTOL", "all", of).length, 1);
  assert.equal(filterKnown(rows, "combat", "all", of).length, 1);
  assert.equal(filterKnown(rows, "pistol", "g:Essentials", of).length, 0);
  assert.equal(filterKnown(rows, "  ", "g:Combat", of).length, 1);
});
