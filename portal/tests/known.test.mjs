import test from "node:test";
import assert from "node:assert/strict";
import { crafting, buildingSets, filterKnown, groupKey, research, researchState, journey } from "../js/known.js";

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

test("research: rows keep their category, group, type and flags; the counts are the data's, never recounted", () => {
  assert.equal(research({}), null);
  assert.equal(research({ research: { rows: 1 } }), null);
  const r = research({ research: { total: 150, purchased: 3, missingUnlock: 1, rows: [
    { key: "Research_Stillsuit", name: "Stillsuit Mk1", category: "Essentials", group: "Stillsuits", type: "Item", state: "Purchased", isNew: true, unlocked: true },
    { key: "Research_WaterSealing", category: "Water Discipline", state: "Unlocked" },
    { name: "", key: "" },
  ] } });
  assert.deepEqual(r.rows.map((x) => [x.name, x.fromKey, x.isNew, x.unlocked]), [["Stillsuit Mk1", false, true, true], ["Water Sealing", true, false, null]]);
  assert.deepEqual([r.total, r.purchased, r.missingUnlock, r.dropped], [150, 3, 1, 1]);
  const bare = research({ research: { rows: [{ key: "A", name: "A" }] } });
  assert.deepEqual([bare.total, bare.purchased, bare.missingUnlock], [null, null, null]);
});

test("a journey group with figures but no rows array keeps its figures; odd depths are tamed", () => {
  const j = journey({ journey: { codex: { total: 30, complete: 4 }, story: { total: 1, complete: 1, rows: [
    { key: "A", name: "A", depth: 7, status: "Complete" }, { key: "B", name: "B", depth: "3" }, { key: "C", name: "C", depth: 2.5 }, { key: "D", name: "D", depth: -1 }] } } });
  assert.deepEqual(j.groups.filter((g) => g.present).map((g) => [g.label, g.total, g.complete]), [["Story", 1, 1], ["Codex", 30, 4]]);
  assert.deepEqual(j.rows.map((r) => r.depth), [7, 0, 0, 0]); // a depth that is not a whole non-negative number is 0; the page caps the indent at 6
});

test("the research state is Tau's: Unlocked, Purchased with the unlock missing, or the console's own word", () => {
  assert.equal(researchState({ unlocked: true, state: "Purchased" }), "Unlocked");
  assert.equal(researchState({ unlocked: false, state: "Purchased" }), "Purchased, unlock missing");
  assert.equal(researchState({ unlocked: false, state: "Available" }), "Available");
  assert.equal(researchState({ unlocked: null, state: "Purchased" }), "Purchased");
  assert.equal(researchState({ unlocked: null, state: "" }), null);
  assert.equal(researchState({ unlocked: false, state: "Unlocked" }), "Unlocked"); // only a purchase can be missing its unlock; any other word is the console's own
});

test("journey: only the groups the data holds, rows in order with their group and depth, a pending reward only when true", () => {
  assert.equal(journey({}), null);
  assert.equal(journey({ journey: [] }), null);
  assert.equal(journey({ journey: { story: "x" } }), null);
  assert.equal(journey({ journey: { story: null, codex: [] } }), null); // no group at all
  const j = journey({ journey: {
    story: { total: 40, complete: 2, rows: [{ name: "A", key: "S_A", depth: 0, status: "Complete" }, { name: "B", key: "S_B", depth: 3, status: "Revealed", pendingReward: true }, { name: "", key: "" }] },
    tutorial: { total: 8, complete: 1, rows: [{ key: "Tutorial_Move", depth: -2, status: "Complete", pendingReward: "yes" }] },
    codex: { total: 5, complete: 0, truncated: true, rows: [] },
  } });
  assert.deepEqual(j.groups.map((g) => [g.label, g.present, g.total, g.complete, g.truncated]), [["Story", true, 40, 2, false], ["Contract", false, null, null, false], ["Codex", true, 5, 0, true], ["Tutorial", true, 8, 1, false]]); // an absent group is kept, as not present
  assert.deepEqual(j.rows.map((r) => [r.group, r.name, r.depth, r.pendingReward]), [["Story", "A", 0, false], ["Story", "B", 3, true], ["Tutorial", "Tutorial Move", 0, false]]); // a bad depth is 0, a non-true reward is false
  assert.equal(j.truncated, true);
  assert.equal(j.dropped, 1);
  assert.deepEqual(j.rail.map((g) => g.key), ["g:Story", "g:Tutorial"]); // Codex has no rows, so it is not on the rail
});

test("the rails of Research and Crafting follow Tau's category order; an unknown category follows, no group is last", () => {
  const mk = (cats) => research({ research: { rows: cats.map((c, i) => ({ key: `K${i}`, name: `N${i}`, category: c })) } }).groups.map((g) => g.label);
  assert.deepEqual(mk(["Essentials", "Uniques", "Zebra", "Combat", "Augmentations", "Water Discipline", "Alpha", "Construction", "Vehicles", "Exploration", null]),
    ["Water Discipline", "Combat", "Construction", "Exploration", "Vehicles", "Augmentations", "Uniques", "Essentials", "Zebra", "Alpha", "No group reported"]);
  assert.deepEqual(mk(["combat", "WATER DISCIPLINE"]), ["WATER DISCIPLINE", "combat"]); // letter case does not matter
  const craft = crafting({ crafting: { rows: [{ recipe: "A", category: "Vehicles" }, { recipe: "B", category: "Uniques" }, { recipe: "C", category: "Combat" }, { recipe: "D", category: "Essentials" }] } });
  assert.deepEqual(craft.groups.map((g) => g.label), ["Combat", "Vehicles", "Essentials", "Uniques"]); // Tau's Crafting has no Uniques of its own: one in the data is shown after the known ones
});
