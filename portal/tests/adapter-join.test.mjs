// The adapter's own join of a base on the Bases tab to its containers in the storage section (issue 304). The join is by a number both rows carry, else by the base's name (and its map
// where both give one) when that name picks out one base on each side. Two bases that share a name are never paired by their place in the two lists (the lists can differ in order
// or in what they hold): each is left with no containers and the Bases note says so. A number used for the join is never in an answer.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v));
const build = (player) => plain(ctx.PortalAdapter.build({ player }));
const box = (name) => ({ name, items: [{ item: "Thing", quality: 0, quantity: 1, stacks: 1 }] });
const names = (answers, n) => answers[`/api/bases/inventory?base=${n}`].containers.map((c) => c.name);
const NOTE = /Bases that share a name cannot be told apart in the storage data/;

test("two bases of one name are never paired by position: listed in the opposite order, neither takes the other's containers", () => {
  const player = {
    bases: [{ name: "Camp", map: "Hagga Basin" }, { name: "Camp", map: "Hagga Basin" }],
    storage: { bases: [{ name: "Camp", map: "Hagga Basin", containers: [box("Second")] }, { name: "Camp", map: "Hagga Basin", containers: [box("First")] }] },
  };
  const a = build(player);
  assert.deepEqual(names(a, 1), []);
  assert.deepEqual(names(a, 2), []);
  assert.match(a["/api/portal/notes"].bases, NOTE);
  assert.match(a["/api/portal/notes"].bases, /they are not empty/);
  assert.equal(JSON.stringify(a).includes("First"), false, "no container of a base whose name is shared is shown under either");
});

test("two bases of one name and one stored row of that name: none is paired", () => {
  const a = build({ bases: [{ name: "Camp" }, { name: "Camp" }], storage: { bases: [{ name: "Camp", containers: [box("Only")] }] } });
  assert.deepEqual([names(a, 1), names(a, 2)], [[], []]);
  assert.match(a["/api/portal/notes"].bases, NOTE);
  const b = build({ bases: [{ name: "Camp" }], storage: { bases: [{ name: "Camp", containers: [box("One")] }, { name: "Camp", containers: [box("Two")] }] } });
  assert.deepEqual(names(b, 1), [], "one base and two stored rows of its name: which of them is its own cannot be told");
  assert.match(b["/api/portal/notes"].bases, NOTE);
});

test("a number that both rows carry pairs each base with its own containers, in any order, and the number is in no answer", () => {
  const player = {
    bases: [{ id: "base-alpha", name: "Camp" }, { id: "base-beta", name: "Camp" }],
    storage: { bases: [{ id: "base-beta", name: "Camp", containers: [box("Beta box")] }, { id: "base-alpha", name: "Camp", containers: [box("Alpha box")] }] },
  };
  const a = build(player);
  assert.deepEqual(names(a, 1), ["Alpha box"]);
  assert.deepEqual(names(a, 2), ["Beta box"]);
  assert.doesNotMatch(a["/api/portal/notes"].bases, NOTE);
  assert.equal(/base-alpha|base-beta/.test(JSON.stringify(a)), false);
  const numeric = build({ bases: [{ id: 7, name: "Camp" }, { id: 8, name: "Camp" }], storage: { bases: [{ id: 8, name: "Camp", containers: [box("Eight")] }, { id: 7, name: "Camp", containers: [box("Seven")] }] } });
  assert.deepEqual([names(numeric, 1), names(numeric, 2)], [["Seven"], ["Eight"]]);
});

test("a number on one side only does not make a shared name safe, and two different numbers are two different bases", () => {
  const oneSide = build({ bases: [{ id: "a", name: "Camp" }, { id: "b", name: "Camp" }], storage: { bases: [{ name: "Camp", containers: [box("x")] }, { name: "Camp", containers: [box("y")] }] } });
  assert.deepEqual([names(oneSide, 1), names(oneSide, 2)], [[], []]);
  assert.match(oneSide["/api/portal/notes"].bases, NOTE);
  const apart = build({ bases: [{ id: "a", name: "Camp" }], storage: { bases: [{ id: "z", name: "Camp", containers: [box("z box")] }] } });
  assert.deepEqual(names(apart, 1), [], "a stored row with another number is not this base's");
  assert.doesNotMatch(apart["/api/portal/notes"].bases, NOTE, "no name is shared by two bases: nothing is ambiguous, there is just no storage for it");
  const mixed = build({ bases: [{ id: "a", name: "Camp" }, { name: "Camp" }], storage: { bases: [{ id: "a", name: "Camp", containers: [box("Mine")] }, { name: "Camp", containers: [box("Other")] }] } });
  assert.deepEqual([names(mixed, 1), names(mixed, 2)], [["Mine"], ["Other"]], "the number settles the first; the name has one base left on each side for the second");
});

test("the same name on two different maps is told apart by the map; a unique name pairs as before and says nothing", () => {
  const a = build({
    bases: [{ name: "Camp", map: "Hagga Basin" }, { name: "Camp", map: "Deep Desert" }, { name: "Solo", map: "Hagga Basin" }],
    storage: { bases: [{ name: "Solo", map: "Hagga Basin", containers: [box("S1")] }, { name: "Camp", map: "Deep Desert", containers: [box("D1")] }, { name: "Camp", map: "Hagga Basin", containers: [box("H1"), box("H2")] }] },
  });
  assert.deepEqual([names(a, 1), names(a, 2), names(a, 3)], [["H1", "H2"], ["D1"], ["S1"]]);
  assert.deepEqual(a["/api/bases/inventory?base=3"].containers.map((c) => c.inventory_id), [4], "the containers are numbered in the order of the bases' containers, as before");
  assert.doesNotMatch(a["/api/portal/notes"].bases, NOTE);
});

test("a shared name leaves the other bases alone: they pair and are numbered as before", () => {
  const a = build({
    bases: [{ name: "Camp" }, { name: "Solo" }, { name: "Camp" }],
    storage: { bases: [{ name: "Camp", containers: [box("c1")] }, { name: "Solo", containers: [box("s1"), box("s2")] }, { name: "Camp", containers: [box("c2")] }] },
  });
  assert.deepEqual([names(a, 1), names(a, 2), names(a, 3)], [[], ["s1", "s2"], []]);
  assert.deepEqual(a["/api/bases/inventory?base=2"].containers.map((c) => c.inventory_id), [1, 2]);
  assert.match(a["/api/portal/notes"].bases, NOTE);
});

test("the answer does not depend on the order the stored bases come in when the names are shared", () => {
  const rows = [{ name: "Camp", map: "M", containers: [box("one")] }, { name: "Camp", map: "M", containers: [box("two")] }, { name: "Other", map: "M", containers: [box("o")] }];
  const player = (stored) => ({ bases: [{ name: "Camp", map: "M" }, { name: "Camp", map: "M" }, { name: "Other", map: "M" }], storage: { bases: stored } });
  const a = build(player(rows)), b = build(player([rows[1], rows[0], rows[2]]));
  assert.deepEqual([names(a, 1), names(a, 2), names(a, 3)], [[], [], ["o"]]);
  assert.deepEqual([names(b, 1), names(b, 2), names(b, 3)], [[], [], ["o"]]);
});

test("a dataset with no storage section says so as before, and no note about names", () => {
  const a = build({ bases: [{ name: "Camp" }, { name: "Camp" }] });
  assert.match(a["/api/portal/notes"].bases, /The portal has no storage data, so no container is listed\./);
  assert.doesNotMatch(a["/api/portal/notes"].bases, NOTE);
});
