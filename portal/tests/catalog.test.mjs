import test from "node:test";
import assert from "node:assert/strict";
import { catalogName, itemName, catalogEntries } from "../js/catalog.js";
import { ITEM_IDS, ITEM_LABELS } from "../js/itemnames.js";
import { itemRow } from "../js/storage.js";

test("an item id the game's table holds shows the game's name, whatever its letter case", () => {
  assert.equal(catalogName("T6_Augment_Armor1"), "Concussive Dampening");
  assert.equal(catalogName("t6_augment_armor1"), "Concussive Dampening");
  assert.equal(itemName("T6_Augment_Armor1"), "Concussive Dampening");
});

test("Processed Ice, the item behind the Ice in backpack tile, has its game name", () => {
  assert.equal(catalogName("ProcessedIce"), "Processed Ice");
  assert.equal(itemName("ProcessedIce"), "Processed Ice");
});

test("a blueprint key finds the same name as its plain id: BP_ and _C do not matter", () => {
  const plain = catalogName("ContainerVehicle");
  assert.equal(plain, "Carrier Ornithopter Cargo Container");
  for (const k of ["BP_ContainerVehicle", "bp_containervehicle", "ContainerVehicle_C", "BP_ContainerVehicle_C_2147482419"]) assert.equal(catalogName(k), plain, k);
});

test("an id the table does not hold is shown as its words, never an invented name", () => {
  assert.equal(catalogName("NotAnItemAtAll"), null);
  assert.equal(itemName("NotAnItemAtAll"), "Not An Item At All");
  assert.equal(itemName(""), "");
  assert.equal(itemName(null), "");
  assert.equal(catalogName("__proto__"), null); // a table lookup never reads a prototype property
  assert.equal(catalogName("constructor"), null);
});

test("no name in the table is empty, a placeholder, or just its id", () => {
  const names = catalogEntries();
  assert.equal(ITEM_IDS.split("~").length, ITEM_LABELS.split("~").length, "one name for each id");
  assert.equal(names.length, ITEM_IDS.split("~").length, "no id is listed twice");
  assert.ok(names.length > 2500, "the table is not empty");
  for (const [k, n] of names) {
    assert.ok(typeof n === "string" && n.trim() === n && n !== "", k);
    assert.ok(!/(^|[\s_])(XX|PH)(_|\b)/i.test(n), `${k}: ${n}`);
    assert.notEqual(n.toLowerCase(), k, k);
    assert.equal(k, k.toLowerCase());
  }
});

test("an item row of a storage line uses the catalog name and keeps the id for the hover title", () => {
  const r = itemRow({ item: "T6_Augment_Armor1", quantity: 2 });
  assert.equal(r.name, "Concussive Dampening");
  assert.equal(r.id, "T6_Augment_Armor1");
  assert.equal(itemRow({ item: "SpiceMelange" }).name, "Spice Melange"); // not in the table: the id as words
  assert.equal(itemRow({}).name, "Unnamed item");
});
