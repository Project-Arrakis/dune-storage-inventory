import test from "node:test";
import assert from "node:assert/strict";
import { storage, cargo, room, groupOf, itemRow, holds } from "../js/storage.js";

const it = (item, extra = {}) => ({ item, quality: 0, quantity: 5, stacks: 1, ...extra });

test("no storage section is null, never an empty list", () => {
  assert.equal(storage({}), null);
  assert.equal(storage({ storage: null }), null);
  assert.equal(storage({ storage: { bases: "x" } }), null);
  assert.equal(storage({ storage: [] }), null);
  assert.deepEqual(storage({ storage: { bases: [] } }), { bases: [], truncated: false });
});

test("containers are grouped like Tau's four groups, by label or building type; an unknown type is Other", () => {
  assert.equal(groupOf("Storage Container"), "storage");
  assert.equal(groupOf("storagecontainer_placeable"), "storage");
  assert.equal(groupOf("C4OreContainer_Placeable"), "storage");
  assert.equal(groupOf("Mineral Vault"), "storage");
  assert.equal(groupOf("Medium Ore Refinery"), "refining");
  assert.equal(groupOf("advanced_vehiclesfabricator_placeable"), "crafting");
  assert.equal(groupOf("Recycler"), "other");
  assert.equal(groupOf("Quantum Locker"), "other");
  assert.equal(groupOf(null), "other");
  assert.equal(groupOf("constructor"), "other"); // an own-key lookup: no property of Object is a type
  assert.equal(groupOf("__proto__"), "other");
});

test("an item row reads strictly: names from the id, bad numbers are not values, durability is a percent", () => {
  const r = itemRow({ item: "SpiceMelange", quality: -1, quantity: "12", stacks: null, lowestDurabilityPercent: 140, augmentCount: 2 });
  assert.deepEqual([r.id, r.name, r.quality, r.quantity, r.stacks, r.durability, r.augments], ["SpiceMelange", "Spice Melange", null, 12, null, null, 2]);
  assert.equal(itemRow({}).name, "Unnamed item");
  assert.equal(itemRow({ item: "X", lowestDurabilityPercent: 0 }).durability, 0); // zero is a value
  assert.equal(itemRow({ item: "X", quantity: true }).quantity, null);
});

test("the local build's own key names read too: templateId, qualityLevel, stackCount", () => {
  const r = itemRow({ templateId: "IronIngot", qualityLevel: 2, quantity: 5, stackCount: 3 });
  assert.deepEqual([r.id, r.name, r.quality, r.stacks], ["IronIngot", "Iron Ingot", 2, 3]);
});

test("a total quantity is only given when every line gives its own", () => {
  assert.deepEqual(holds([itemRow(it("A")), itemRow(it("B", { quantity: 7 }))]), { lines: 2, quantity: 12 });
  assert.deepEqual(holds([itemRow(it("A")), itemRow(it("B", { quantity: null }))]), { lines: 2, quantity: null });
  assert.deepEqual(holds(null), { lines: null, quantity: null });
  assert.deepEqual(holds([]), { lines: 0, quantity: 0 });
});

test("bases keep their own containers; a base with no container list says so, a base with none is empty", () => {
  const s = storage({ storage: { truncated: true, bases: [
    { name: "A", map: "Hagga Basin", sietch: null, containers: [{ name: "Box", type: "Chest", items: [it("IronIngot"), it("CopperOre", { quantity: 3 })] }, { type: "Recycler", items: "bad" }] },
    { name: "B", containers: "bad" }, { name: "C", containers: [] }] } });
  assert.equal(s.truncated, true);
  const [a, b, c] = s.bases;
  assert.deepEqual([a.containers[0].lines, a.containers[0].quantity, a.containers[0].group], [2, 8, "storage"]);
  assert.equal(a.containers[1].name, "Recycler"); // a container with no name is called by its type
  assert.equal(a.containers[1].items, null);
  assert.equal(a.lines, null); // one container did not give its items: no total
  assert.equal(b.containers, null);
  assert.equal(b.lines, null);
  assert.deepEqual([c.containers.length, c.lines], [0, 0]);
});

test("cargo lists only vehicles that carry a hold, and counts the rest", () => {
  const c = cargo({ vehicles: [{ type: "Buggy", cargo: { maxSlots: 10, usedSlots: 8, items: [it("IronIngot")] } }, { type: "Sandbike" }, { name: "Mine", type: "Sandbike", cargo: { maxSlots: 0, usedSlots: 0, items: [] } }] });
  assert.deepEqual(c.vehicles.map((v) => v.name), ["Buggy", "Mine"]);
  assert.equal(c.without, 1);
  assert.deepEqual(c.vehicles.map((v) => v.index), [0, 2]); // the place in the list, for a link
  assert.equal(c.known, true);
  const none = cargo({ vehicles: [{ type: "Buggy" }, { type: "Sandbike" }] });
  assert.deepEqual([none.vehicles.length, none.without, none.known], [0, 2, false]); // no hold section anywhere is not "no holds"
  assert.equal(cargo({}), null);
  assert.equal(cargo({ vehicles: [{ cargo: [] }] }).vehicles.length, 0); // an array is not a hold
});

test("the hold line: of, nearly full from 80 percent, full at the limit, none without slots, plain without figures", () => {
  const v = (extra) => ({ maxSlots: 10, usedSlots: 5, lines: 2, ...extra });
  assert.deepEqual(room(v()), { state: "ok", words: "5 of 10 slots used" });
  assert.equal(room(v({ usedSlots: 8 })).state, "near");
  assert.deepEqual(room(v({ usedSlots: 10 })), { state: "full", words: "10 of 10 slots (full)" });
  assert.equal(room(v({ usedSlots: 12 })).state, "full"); // over the limit is still full, not a negative room
  assert.equal(room(v({ maxSlots: 0, usedSlots: 0, lines: 0 })).state, "none");
  assert.deepEqual(room(v({ maxSlots: 0, usedSlots: 2, lines: 1 })), { state: "plain", words: "1 item line" }); // no slots but items: no contradiction
  assert.deepEqual(room(v({ usedSlots: null })), { state: "plain", words: "2 item lines" });
  assert.deepEqual(room(v({ maxSlots: null, usedSlots: null, lines: null })), { state: "plain", words: "Slots: Not reported" });
});

test("a vehicle container and a container named by a blueprint key are never shown as the key", () => {
  const c = cargo({ vehicles: [{ name: "BP_ContainerVehicle", type: "BP_ContainerVehicle", cargo: { maxSlots: 40, usedSlots: 1, items: [] } }, { type: "BP_WaterContainerVehicle", cargo: { maxSlots: 4, usedSlots: 0, items: [] } }] });
  assert.deepEqual(c.vehicles.map((v) => [v.name, v.type]), [["Carrier Ornithopter Cargo Container", "Carrier Ornithopter Cargo Container"], ["Carrier Ornithopter Water Container", "Carrier Ornithopter Water Container"]]);
  const s = storage({ storage: { bases: [{ name: "B", containers: [{ name: "BP_StorageBox_T2", type: "BP_StorageBox_T2", items: [] }] }] } });
  assert.ok(!/BP_/.test(JSON.stringify(s.bases[0].containers.map((x) => [x.name, x.type]))));
});
