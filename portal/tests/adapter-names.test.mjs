// The names the adapter gives the rows of the new page (issue 191): no row is named by a raw game id. A row has the data's own name where there is one; else the words of its id
// ("Recipe_FoundationBasic" -> "Foundation Basic", the kind of the id left off); else "Name not reported". A vehicle is named by the classic portal's own rule (portal/js/rules.js), which the
// adapter carries a copy of because it is one plain script with no imports: this test holds the two the same.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { vehicleKind, vehicleLabel } from "../js/rules.js";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const sample = JSON.parse(read("../sample/d1.json"));
const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v));
const build = (player) => plain(ctx.PortalAdapter.build({ player }));
const RAW = /^(?:BP_|Recipe_|Research_|RCP_|BLD_|Customization_|BuildingSet_|Story_|Contract_|Codex_|Tutorial_)|_/;

test("crafting: a recipe with no name is named by the words of its id, a recipe with a name keeps it", () => {
  const rows = build({ crafting: { rows: [{ recipe: "Recipe_FoundationBasic" }, { recipe: "Recipe_Maula", name: "Maula Pistol" }, { recipe: "RCP_StillsuitBody" }, { recipe: "Recipe_Wind_Trap_Large" }] } })["/api/player/crafting"].rows;
  assert.deepEqual(rows.map((r) => [r.recipeId, r.name]), [["Recipe_FoundationBasic", "Foundation Basic"], ["Recipe_Maula", "Maula Pistol"], ["RCP_StillsuitBody", "Stillsuit Body"], ["Recipe_Wind_Trap_Large", "Wind Trap Large"]]);
});

test("research: an entry with no name is named by the words of its key, the key stays in its own field", () => {
  const rows = build({ research: { rows: [{ key: "Research_WaterSealing", state: "Unlocked" }, { key: "BLD_FremenWall", state: "Purchased" }, { key: "RCP_X", name: "Stillsuit Mk1", state: "Purchased" }] } })["/api/player/research"].rows;
  assert.deepEqual(rows.map((r) => [r.itemKey, r.name]), [["BLD_FremenWall", "Fremen Wall"], ["RCP_X", "Stillsuit Mk1"], ["Research_WaterSealing", "Water Sealing"]]);
});

test("a name that is itself a raw id is read as words too, and an id with no words is said to have no name", () => {
  const crafting = build({ crafting: { rows: [{ recipe: "Recipe_A", name: "Recipe_StillsuitBody" }, { recipe: "_", name: "" }, { recipe: "Recipe_" }, { recipe: "Recipe_lower_case_thing" }] } })["/api/player/crafting"].rows;
  assert.deepEqual(crafting.map((r) => r.name).sort(), ["Lower Case Thing", "Name not reported", "Name not reported", "Stillsuit Body"]);
  // a name somebody typed with an underscore in a sentence is not an id
  assert.equal(build({ crafting: { rows: [{ recipe: "Recipe_A", name: "My_Recipe 2" }] } })["/api/player/crafting"].rows[0].name, "My_Recipe 2");
});

test("building sets, cosmetics and journey steps with no name are named by the words of their ids", () => {
  const p = build({
    buildingSets: { rows: [{ item: "BuildingSet_Fremen", status: "Owned" }, { item: "BuildingSet_Atreides", name: "Atreides Building Set", status: "Pending" }] },
    customizations: { rows: [{ item: "Customization_SmugglerDyeSand", group: "Smuggler", status: "Unlocked" }] },
    journey: { story: { rows: [{ key: "Story_FirstWater", status: "Complete" }] }, tutorial: { rows: [{ key: "Tutorial_Move", status: "Complete" }] } },
  });
  assert.deepEqual(p["/api/player/building-sets"].rows.map((r) => r.name), ["Atreides Building Set", "Fremen"]);
  assert.deepEqual(p["/api/player/customizations"].rows.map((r) => r.name), ["Smuggler Dye Sand"]);
  assert.deepEqual([...p["/api/player/journey/browse"].story, ...p["/api/player/journey/browse"].tutorial].map((r) => r.name), ["First Water", "Move"]);
});

test("the sample data: no row of any list the page names rows from is named by a raw id", () => {
  const out = plain(ctx.PortalAdapter.build(sample));
  const names = [
    ...out["/api/player/crafting"].rows.map((r) => r.name), ...out["/api/player/research"].rows.map((r) => r.name), ...out["/api/player/building-sets"].rows.map((r) => r.name),
    ...out["/api/player/customizations"].rows.map((r) => r.name), ...Object.values(out["/api/player/journey/browse"]).flat().map((r) => r.name),
    ...out["/api/vehicles"].vehicles.flatMap((r) => [r.name, r.type]),
  ];
  assert.ok(names.length >= 15);
  for (const n of names) assert.ok(n && !RAW.test(n), `"${n}" reads as a raw id`);
});

test("the line above a tab says how many rows have no name of the data's own, and says nothing when every row has one", () => {
  const n = plain(ctx.PortalAdapter.build(sample))["/api/portal/notes"];
  assert.match(n.crafting, / 1 recipe has no name in the portal's data yet and is shown by the words of its id\./);
  assert.match(n.research, / 1 entry has no name in the portal's data yet and is shown by the words of its id\./);
  assert.match(n.journey, / 1 step has no name in the portal's data yet and is shown by the words of its id\./);
  const named = plain(ctx.PortalAdapter.build({ player: { crafting: { rows: [{ recipe: "Recipe_A", name: "A" }] }, research: { rows: [{ key: "RCP_B", name: "B", state: "Purchased" }] } } }))["/api/portal/notes"];
  assert.ok(!/no name in the portal/.test(named.crafting + named.research));
  const two = plain(ctx.PortalAdapter.build({ player: { crafting: { rows: [{ recipe: "Recipe_A" }, { recipe: "Recipe_B" }] } } }))["/api/portal/notes"];
  assert.match(two.crafting, / 2 recipes have no name in the portal's data yet and are shown by the words of their id\./);
});

// ---- vehicles: the classic portal's rule
const vehicles = (list) => build({ vehicles: list })["/api/vehicles"];

test("a vehicle the console names by its blueprint shows the game's name, in the name and in the type: no BP_ string is shown", () => {
  const v = vehicles([{ name: "BP_ContainerVehicle", type: "BP_ContainerVehicle" }, { type: "BP_WaterContainerVehicle_C_2147483" }, { type: "BP_Buggy" }, { name: "Hopper", type: "BP_ContainerVehicle" }, { name: "BP_Buggy", custom_name: "Dusty" }]).vehicles;
  assert.deepEqual(v.map((r) => [r.name, r.type]), [
    ["Carrier Ornithopter Cargo Container", "Carrier Ornithopter Cargo Container"], ["Carrier Ornithopter Water Container", "Carrier Ornithopter Water Container"],
    ["Buggy", "Buggy"], ["Hopper", "Carrier Ornithopter Cargo Container"], ["Dusty", ""]]);
  for (const r of v) assert.ok(!/BP_/i.test(r.name + " " + r.type), r.name);
});

test("a stored or waiting vehicle is named by its type the same way", () => {
  const s = vehicles([{ type: "BP_WaterContainerVehicle", lifecycle_state: "VehicleBackup" }, { name: "BP_Buggy", lifecycle_state: "VehicleRecovery" }]).stored;
  assert.deepEqual(s.map((r) => r.type), ["Carrier Ornithopter Water Container", "Buggy"]);
});

test("the adapter's vehicle names are the classic portal's: the same table and the same answer for every kind of input", () => {
  const table = (src) => Object.fromEntries([...src.matchAll(/\b(\w+): ["']([^"']+)["']/g)].filter((m) => /vehicle$/.test(m[1])).map((m) => [m[1], m[2]]));
  const adapterSrc = read("../shell/adapter.js"), rulesSrc = read("../js/rules.js");
  const mine = table(adapterSrc.slice(adapterSrc.indexOf("const VEHICLE_NAMES"), adapterSrc.indexOf("const vtext")));
  const classic = table(rulesSrc.slice(rulesSrc.indexOf("const VEHICLE_NAMES"), rulesSrc.indexOf("const stripClass")));
  assert.ok(Object.keys(classic).length >= 2);
  assert.deepEqual(mine, classic);
  const inputs = [
    { type: "Buggy" }, { type: "Scout Ornithopter" }, { name: "Buggy", type: "Buggy" }, { type: "BP_ContainerVehicle" }, { type: "bp_containervehicle_C_5" }, { type: "ContainerVehicle_C" },
    { name: "BP_WaterContainerVehicle", type: "BP_WaterContainerVehicle" }, { name: "Hopper", type: "BP_ContainerVehicle" }, { name: "BP_Buggy", custom_name: "Dusty" }, { name: "BP_Ornithopter_Scout", type: "Scout Ornithopter" },
    { type: "BP_Sand_Bike2" }, { type: "BP_TreadWheel" }, { name: "vehicle", type: "BP_Buggy" }, { type: "vehicle" }, { type: "  " }, { name: "My Rig", type: "BP_Sandbike_C_3" }, {},
  ];
  for (const i of inputs) {
    const got = vehicles([i]).vehicles[0];
    assert.equal(got.name, vehicleLabel(i), JSON.stringify(i));
    assert.equal(got.type, vehicleKind(i.type), JSON.stringify(i));
  }
});
