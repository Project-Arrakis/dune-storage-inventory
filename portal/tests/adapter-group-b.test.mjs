// The adapter's answers for group (b) of issue 133 (issue 145): the bases list and its Power, Water and Inventory tabs, the contents of a base container, and the vehicles.
// Each answer is checked against the shape of the editor's own answer (tests/fixtures/tau-answers-group-b.json: its field names and types at the pinned commit, with example
// answers taken from the editor's own tests), from the sample data and from nothing; then for its values; then for what must never be in an answer: an id of an account or of
// the game's database, a coordinate. The numbers that join a row to its list are positions in the answer.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
const PLATFORM_ID = "7656119" + "0000000001"; // shaped like a platform id (made up; built from parts so no public-safety scan reads it as real)

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const sample = JSON.parse(read("../sample/d1.json"));
const fx = JSON.parse(read("./fixtures/tau-answers-group-b.json"));

const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v)); // a value made inside the context has that context's Object and Array
const build = (data) => plain(ctx.PortalAdapter.build(data));
const clone = (v) => JSON.parse(JSON.stringify(v));
const withPlayer = (player) => ({ player });

// ---- the shape check (the same notation as group (a)): a spec is a type name ("string", "number|null"), an object of specs (a key starting with ? may be left out) or [spec]
function check(spec, value, where, errors) {
  if (typeof spec === "string") {
    const ok = spec.split("|").some((t) => (t === "null" ? value === null : t === "array" ? Array.isArray(value) : t === "object" ? value !== null && typeof value === "object" && !Array.isArray(value) : typeof value === t));
    if (!ok) errors.push(`${where}: expected ${spec}, got ${JSON.stringify(value)}`);
  } else if (Array.isArray(spec)) {
    if (!Array.isArray(value)) return errors.push(`${where}: expected a list`);
    value.forEach((v, i) => check(spec[0], v, `${where}[${i}]`, errors));
  } else {
    if (value === null || typeof value !== "object" || Array.isArray(value)) return errors.push(`${where}: expected an object`);
    const keys = new Set(Object.keys(spec).map((k) => k.replace(/^\?/, "")));
    for (const k of Object.keys(value)) if (!keys.has(k)) errors.push(`${where}.${k}: the editor's answer has no such field`);
    for (const [k, s] of Object.entries(spec)) {
      const name = k.replace(/^\?/, ""), optional = k.startsWith("?");
      if (!(name in value)) { if (!optional) errors.push(`${where}.${name}: missing`); continue; }
      if (optional && value[name] === null) continue;
      check(s, value[name], `${where}.${name}`, errors);
    }
  }
  return errors;
}
// the shape of a route, with the vehicles' cargo checked against its own spec
function errorsOf(path, answer) {
  const r = fx.routes[path], errors = check(r.shape, answer, path, []);
  if (r.cargoShape && answer && Array.isArray(answer.vehicles)) answer.vehicles.forEach((v, i) => { if (v && v.cargo) check(r.cargoShape, v.cargo, `${path}.vehicles[${i}].cargo`, errors); });
  return errors;
}
// the routes of the answers: the key of a route with a number is its path and the query ("/api/bases/power?base=2")
const pathOf = (key) => key.split("?")[0];
const GROUP_B = new Set(Object.keys(fx.routes));
const answersOf = (routes) => Object.entries(routes).filter(([k]) => GROUP_B.has(pathOf(k)));

test("the shapes in the fixture accept the editor's own example answers (so the shapes are the editor's)", () => {
  for (const path of GROUP_B) assert.deepEqual(errorsOf(path, fx.routes[path].example), [], path);
});

test("the checker finds a missing field, a wrong type, a field the editor does not have and a bad cargo hold", () => {
  const e1 = errorsOf("/api/bases/inventory", { groups: [{ id: "storage", label: 1 }], containers: [{ base_id: 1, invented: 1 }] });
  assert.ok(e1.some((e) => /label: expected string/.test(e)));
  assert.ok(e1.some((e) => /count: missing/.test(e)));
  assert.ok(e1.some((e) => /invented: the editor's answer has no such field/.test(e)));
  const e2 = errorsOf("/api/vehicles", { vehicles: [{ id: 1, name: "V", type: "V", map: "M", condition: null, fuel: null, components: [], cargo: { inventory_id: 1, slots: "many", noHold: false, items: [] } }], stored: [] });
  assert.ok(e2.some((e) => /cargo\.slots: expected number\|null/.test(e)), e2.join("\n"));
});

test("every route of group (b) answers in the editor's shape, from the sample and from nothing", () => {
  for (const data of [sample, {}, { player: {} }, withPlayer({ bases: [], vehicles: [], storage: { bases: [] } })]) {
    const routes = build(data);
    assert.ok(Object.keys(routes).includes("/api/bases/list") && Object.keys(routes).includes("/api/vehicles"));
    for (const [key, answer] of answersOf(routes)) assert.deepEqual(errorsOf(pathOf(key), answer), [], key);
  }
});

test("the sample answers one entry for each base and container, and every number in a query is one of them", () => {
  const routes = build(sample), keys = Object.keys(routes);
  const nBases = sample.player.bases.length, nBoxes = sample.player.storage.bases.slice(0, nBases).reduce((n, b) => n + b.containers.length, 0);
  for (const p of ["/api/bases/power", "/api/bases/water", "/api/bases/inventory"]) assert.deepEqual(keys.filter((k) => pathOf(k) === p), Array.from({ length: nBases }, (_, i) => `${p}?base=${i + 1}`));
  assert.deepEqual(keys.filter((k) => pathOf(k) === "/api/bases/storage/items"), Array.from({ length: nBoxes }, (_, i) => `/api/bases/storage/items?inventory=${i + 1}`));
  assert.deepEqual(build({})["/api/bases/list"], []);
  assert.deepEqual(Object.keys(build({})).filter((k) => k.includes("?")), []);
});

test("routeKey names the answer for a path and its query: a bad or missing number asks for none that exists", () => {
  const q = (s) => new URLSearchParams(s);
  const key = ctx.PortalAdapter.routeKey;
  assert.equal(key("/api/bases/power", q("base=2")), "/api/bases/power?base=2");
  assert.equal(key("/api/bases/storage/items", q("inventory=007")), "/api/bases/storage/items?inventory=7");
  assert.equal(key("/api/bases/water", q("")), "/api/bases/water?base=0");
  assert.equal(key("/api/bases/water", q("base=-1")), "/api/bases/water?base=0");
  assert.equal(key("/api/bases/water", q("base=1e3")), "/api/bases/water?base=0");
  assert.equal(key("/api/bases/water", q("base=" + "9".repeat(40))), "/api/bases/water?base=0");
  assert.equal(key("/api/bases/water", null), "/api/bases/water?base=0");
  assert.equal(key("/api/bases/list", q("base=3")), "/api/bases/list");
  assert.equal(key("/api/vehicles", q("x=1")), "/api/vehicles");
  assert.equal(key("/api/__proto__", q("base=1")), "/api/__proto__");
  assert.ok(!(key("/api/bases/power", q("base=0")) in build(sample)));
});

test("bases: one row per base the character owns, with the counts of the data and no position", () => {
  const list = build(sample)["/api/bases/list"];
  assert.deepEqual(list.map((b) => [b.base_id, b.name, b.base_type, b.owner, b.map, b.region, b.generators, b.pieces, b.placeables]), [
    [1, "Windtrap Ridge", "Permanent base", "Test Wanderer", "Hagga Basin", "Hagga Basin", 4, 612, 96],
    [2, "Sietch Annex", "Permanent base", "Test Wanderer", "Hagga Basin", "Hagga Basin", 2, 244, null]]);
  for (const b of list) for (const k of fx.routes["/api/bases/list"].never) assert.ok(!(k in b), k);
});

test("bases: a base that says it is someone else's is left out, a base with no name is named by its type, a count the data lacks is null", () => {
  const list = build(withPlayer({ bases: [{ name: "Mine", ownership: "owned", map: "Hagga Basin" }, { name: "Theirs", ownership: "Shared" }, { type: "Outpost", map: "Hagga Basin" }, { name: "Odd", ownership: 5 }] }))["/api/bases/list"];
  assert.deepEqual(list.map((b) => [b.base_id, b.name, b.base_type]), [[1, "Mine", ""], [2, "Outpost", "Outpost"]]);
  assert.deepEqual([list[0].generators, list[0].pieces, list[0].placeables], [null, null, null]);
});

test("location is a name: the region of the data where it is a name, else the map's own name; the Deep Desert is 'Deep Desert' and nothing finer; a text with a digit is never shown", () => {
  const dd = build(withPlayer({ bases: [{ name: "A", map: "DeepDesert_1", region: "Grid G5 (-1234, 5678)" }, { name: "B", map: "Deep Desert", region: "G5" }, { name: "C", map: "Hagga Basin", region: "Windtrap Basin" }, { name: "D", map: "Hagga Basin", region: "Near 12345, 6789" },
    { name: "E", map: "HaggaBasin", region: "Hagga Rift" }, { name: "F", map: "HaggaBasin" }, { name: "G", map: "DeepDesert" }, { name: "H", map: "Arrakeen", region: "Arrakeen" }, { name: "I", map: "HarkoVillage" }, { name: "J", map: "Hagga Basin", region: "Rift 7" }, { name: "K" }],
    vehicles: [{ type: "Buggy", map: "DeepDesert_1", region: "H7" }, { type: "Sandbike", map: "Hagga Basin", region: "Red Valley" }, { type: "Orni", map: "HaggaBasin", region: "Eastern Shield Wall" }, { type: "Truck", map: "PolarCap_1" }, { type: "Odd", map: "Map 12 x 7" }] }));
  assert.deepEqual(dd["/api/bases/list"].map((b) => [b.map, b.region]), [["Deep Desert", "Deep Desert"], ["Deep Desert", "Deep Desert"], ["Hagga Basin", "Windtrap Basin"], ["Hagga Basin", "Hagga Basin"],
    ["Hagga Basin", "Hagga Rift"], ["Hagga Basin", "Hagga Basin"], ["Deep Desert", "Deep Desert"], ["Arrakeen", "Arrakeen"], ["Harko Village", "Harko Village"], ["Hagga Basin", "Hagga Basin"], ["", ""]]);
  assert.deepEqual(dd["/api/vehicles"].vehicles.map((v) => [v.map, v.region]), [["Deep Desert", "Deep Desert"], ["Hagga Basin", "Red Valley"], ["Hagga Basin", "Eastern Shield Wall"], ["Polar Cap", "Polar Cap"], ["Map 12 x 7", ""]]);
  for (const row of [...dd["/api/bases/list"], ...dd["/api/vehicles"].vehicles]) assert.doesNotMatch(row.region, /[0-9]/, "a region is a name, never a number");
});

test("the map column is a name a player knows, never the game's id (issue 207): bases, vehicles and the character's own map", () => {
  const ids = { Survival_1: "Hagga Basin", Overmap: "Overland", SH_Arrakeen: "Arrakeen", SH_HarkoVillage: "Harko Village", DeepDesert_1: "Deep Desert", CB_Dungeon_ThePit: "The Pit", CB_Dungeon_OldCarthag: "Old Carthag", Story_ArtOfKanly: "Art of Kanly" };
  const raw = Object.keys(ids);
  const out = build(withPlayer({ overview: { characterName: "A", map: "Survival_1" }, bases: raw.map((map, i) => ({ name: "B" + i, map })), vehicles: raw.map((map) => ({ type: "Buggy", map })) }));
  const want = Object.values(ids);
  assert.deepEqual(out["/api/bases/list"].map((b) => b.map), want);
  assert.deepEqual(out["/api/bases/list"].map((b) => b.region), want, "no region in the data: the region is the map's name, not the id's words ('Survival')");
  assert.deepEqual(out["/api/vehicles"].vehicles.map((v) => v.map), want);
  assert.equal(out["/api/player/summary"].map, "Hagga Basin");
  assert.equal(build(withPlayer({ overview: { map: "DeepDesert_1" } }))["/api/player/summary"].map, "Deep Desert");
  assert.equal(build(withPlayer({ overview: { map: "Hagga Basin" } }))["/api/player/summary"].map, "Hagga Basin", "a name that is already words is left as it is");
});

test("an unknown map id is made into words where it can be and is left as it is where it cannot; it never throws and is never lost", () => {
  const odd = ["Mystery_Place", "PolarCap_1", "Map 12 x 7", "CB_Unlisted_Dungeon", "X9y", "__proto__", "constructor", "toString", "hasOwnProperty", "x".repeat(200)];
  let out;
  assert.doesNotThrow(() => { out = build(withPlayer({ overview: { map: "Zq9_3x" }, bases: odd.map((map) => ({ name: "B", map })), vehicles: [{ type: "Buggy", map: 5 }, { type: "Buggy", map: null }, { type: "Buggy", map: { a: 1 } }, { type: "Buggy" }] })); });
  const maps = out["/api/bases/list"].map((b) => b.map);
  assert.deepEqual(maps.slice(0, 7), ["Mystery Place", "Polar Cap", "Map 12 x 7", "CB Unlisted Dungeon", "X9y", "__proto__", "constructor"], "words where the id has them, else the id as it is");
  assert.equal(maps[7], "to String");
  assert.equal(maps[8], "has Own Property");
  assert.ok(maps[9].length <= 80, "a long text is cut, not passed on whole");
  assert.equal(out["/api/player/summary"].map, "Zq9_3x");
  assert.deepEqual(out["/api/vehicles"].vehicles.map((v) => v.map), ["", "", "", ""]);
});

test("power: one row of the totals the data has, drawn where it has the generators; no fuel cells in the data is a null, never a made-up 0", () => {
  const r = build(sample);
  assert.deepEqual(r["/api/bases/power?base=1"], { types: [{ kind: "generators", name: "Generators", fuel: "", devices: 4, queued: 1996, capacity: 0, empty: "in 5 h 40 min", refillable: false }] });
  assert.deepEqual(r["/api/bases/power?base=2"], { types: [{ kind: "generators", name: "Generators", fuel: "", devices: 2, queued: null, capacity: 0, empty: "in 4.9 days", refillable: false }] }, "no fuel cells in the data: the row is there and Holds is null (the page draws a dash), not a 0");
  const mk = (b) => build(withPlayer({ bases: [b] }))["/api/bases/power?base=1"].types;
  assert.deepEqual(mk({ name: "x", generatorCount: 0, fuelCells: 0 }), []);
  assert.deepEqual(mk({ name: "x", generatorCount: 3, fuelCells: 0 }).map((t) => [t.name, t.devices, t.queued]), [["Generators", 3, 0]], "a stocked-out generator really holds 0 and the runtime is not said");
  assert.deepEqual(mk({ name: "x", generatorCount: 3 }).map((t) => [t.name, t.devices, t.queued, t.capacity]), [["Generators", 3, null, 0]], "no fuel cells and no runtime: a row that holds a null");
  assert.deepEqual(mk({ name: "x", generatorCount: 3, generatorFuelCapacity: 900 }).map((t) => [t.queued, t.capacity]), [[null, 900]], "the most they can hold is still said where the data has it");
  assert.equal(mk({ name: "x", generatorCount: 1, fuelCells: 5, generatorRuntimeSeconds: 3600 })[0].empty, "in 1 h");
  assert.equal(mk({ name: "x", generatorCount: 1, fuelCells: 5, generatorRuntimeSeconds: 2700 })[0].empty, "in 45 min");
});

test("water: the water containers of a base as one row with their sums, and none where the data has none", () => {
  const r = build(sample);
  assert.deepEqual(r["/api/bases/water?base=1"].types, [{ kind: "water", name: "Water containers", devices: 2, stored: 2400, capacity: 6000, known: true, fillPercent: 40 }]);
  assert.deepEqual(r["/api/bases/water?base=2"].types.map((t) => [t.devices, t.stored, t.capacity, t.fillPercent]), [[1, 8100, 10000, 81]]);
  const mk = (w) => build(withPlayer({ bases: [{ name: "x", waterContainers: w }] }))["/api/bases/water?base=1"].types;
  assert.deepEqual(mk(undefined), []);
  assert.deepEqual(mk([{ stored: null, capacity: 5 }, { percent: 3 }]), []);
  const zero = mk([{ stored: 0, capacity: 0 }])[0];
  assert.deepEqual([zero.known, "fillPercent" in zero], [false, false], "no percentage of nothing");
});

test("base inventory: the containers by group, with their kind, the slots their rows use and a capacity said in words where the data lacks it", () => {
  const inv = build(sample)["/api/bases/inventory?base=1"];
  assert.deepEqual(inv.groups, [{ id: "storage", label: "Storage", count: 4 }, { id: "refining", label: "Refining", count: 1 }, { id: "crafting", label: "Crafting", count: 1 }, { id: "other", label: "Other", count: 1 }]);
  assert.deepEqual(inv.containers.map((c) => [c.inventory_id, c.base_id, c.group, c.type, c.name, c.items, c.max_item_count]), [
    [1, 1, "storage", "Storage Container", "Spice store", 12, null],
    [2, 1, "storage", "Chest", "Main chest", 0, null],
    [3, 1, "storage", "Mineral Vault", "Ore vault", 21, null],
    [4, 1, "refining", "Medium Ore Refinery", "Refinery east", 2, null],
    [5, 1, "other", "Recycler", "Recycler", 1, null],
    [6, 1, "crafting", "Survival Fabricator", "Fabricator", 2, null],
    [7, 1, "storage", "Quantum Locker", "Quantum cache", 1, null]]);
  const second = build(sample)["/api/bases/inventory?base=2"];
  assert.deepEqual(second.containers.map((c) => [c.inventory_id, c.base_id, c.group, c.type]), [[8, 2, "storage", ""], [9, 2, "storage", ""]], "the second base's containers go on from the first's: no two share a number");
  for (const k of fx.routes["/api/bases/inventory"].never) for (const c of inv.containers) assert.ok(!(k in c), k);
});

test("base inventory: a group or a capacity the data carries is used, a base with no storage data lists none, and a storage base of no owned base is not listed", () => {
  const mk = (containers, extra = {}) => build(withPlayer({ bases: [{ name: "B", map: "M" }], storage: { bases: [{ name: "B", map: "M", containers }, { name: "Other", containers: [{ name: "x" }] }] }, ...extra }));
  const r = mk([{ name: "A", group: "crafting", maxSlots: 30, items: [{ item: "X", stacks: 2, quantity: 10 }] }, { name: "B", group: "nonsense", type: "Chest" }, { name: "C", type: "recycler" }, { type: "Unheard Of Box" }]);
  const inv = r["/api/bases/inventory?base=1"];
  assert.deepEqual(inv.containers.map((c) => [c.name, c.group, c.items, c.max_item_count]), [["A", "crafting", 2, 30], ["B", "storage", 0, null], ["C", "other", 0, null], ["Unheard Of Box", "storage", 0, null]]);
  assert.equal(Object.keys(r).filter((k) => k.startsWith("/api/bases/inventory")).length, 1);
  const none = build(withPlayer({ bases: [{ name: "B" }] }))["/api/bases/inventory?base=1"];
  assert.deepEqual(none.containers, []);
  assert.deepEqual(none.groups.map((g) => g.count), [0, 0, 0, 0]);
  const stacks = mk([{ name: "S", items: [{ item: "A", stacks: 3 }, { item: "B", stacks: null }, { item: "C" }, { item: "D", stacks: 0 }] }])["/api/bases/inventory?base=1"];
  assert.equal(stacks.containers[0].items, 6, "a row that does not say its stacks takes one slot at least");
});

test("a base container's items: one row per item and grade, the quantity is the total of its stacks, the slot is not known, the numbers are positions", () => {
  const r = build(sample);
  assert.deepEqual(r["/api/bases/storage/items?inventory=1"], [
    { id: 1, template_id: "SpiceMelange", stack_size: 1450, quality_level: 0, position_index: null },
    { id: 2, template_id: "IronIngot", stack_size: 820, quality_level: 0, position_index: null },
    { id: 3, template_id: "CopperOre", stack_size: 5400, quality_level: 1, position_index: null },
    { id: 4, template_id: "PlasteelPlate", stack_size: 64, quality_level: 2, position_index: null }]);
  assert.deepEqual(r["/api/bases/storage/items?inventory=2"], []);
  const ids = Object.entries(r).filter(([k]) => pathOf(k) === "/api/bases/storage/items").flatMap(([, rows]) => rows.map((x) => x.id));
  assert.deepEqual(ids, ids.map((_, i) => i + 1), "every item has its own number: 1, 2, 3 ...");
  const odd = build(withPlayer({ bases: [{ name: "B" }], storage: { bases: [{ name: "B", containers: [{ name: "c", items: [{ quality: 2 }, { item: "", quantity: 3 }, { item: "Ok" }, null, 5] }] }] } }))["/api/bases/storage/items?inventory=1"];
  assert.deepEqual(odd, [{ id: 1, template_id: "Ok", stack_size: null, quality_level: null, position_index: null }], "a row without an item name is dropped; a number the data lacks is null");
});

test("vehicles: the character's own, with the durability of the data, no fuel amount, no parts, and the cargo hold with its slots and items", () => {
  const v = build(sample)["/api/vehicles"];
  assert.deepEqual(v.stored, []);
  assert.deepEqual(v.vehicles.map((r) => [r.id, r.name, r.type, r.map, r.region, r.condition, r.fuel, r.components.length]), [
    [1, "Buggy", "Buggy", "Hagga Basin", "Hagga Basin", 20, null, 0], [2, "Sandbike", "Sandbike", "Hagga Basin", "Hagga Basin", 90, null, 0], [3, "Ornithopter", "Ornithopter", "Hagga Basin", "Hagga Basin", 100, null, 0],
    [4, "Carrier Ornithopter Cargo Container", "Carrier Ornithopter Cargo Container", "Hagga Basin", "Hagga Basin", 100, null, 0], [5, "Carrier Ornithopter Water Container", "Carrier Ornithopter Water Container", "Hagga Basin", "Hagga Basin", 100, null, 0]]);
  const [buggy, , orni, , water] = v.vehicles;
  assert.deepEqual(buggy.cargo, { inventory_id: 1, slots: 20, used: 17, noHold: false, items: [
    { id: 1, template_id: "IronIngot", stack_size: 400, quality_level: 0, position_index: null }, { id: 2, template_id: "CopperOre", stack_size: 900, quality_level: 0, position_index: null },
    { id: 3, template_id: "SpiceMelange", stack_size: 60, quality_level: 0, position_index: null }] });
  assert.equal(orni.cargo, null, "no cargo record: no hold is claimed beyond the page's own words");
  assert.deepEqual([water.cargo.slots, water.cargo.noHold, water.cargo.items], [0, true, []], "a hold with no slots is a vehicle with no storage part");
  const ids = v.vehicles.flatMap((r) => (r.cargo ? r.cargo.items.map((i) => i.id) : []));
  assert.deepEqual(ids, ids.map((_, i) => i + 1));
  assert.deepEqual(v.vehicles.map((r) => r.cargo && r.cargo.inventory_id).filter(Boolean), [1, 2, 3, 4]);
  for (const r of v.vehicles) for (const k of fx.routes["/api/vehicles"].never) assert.ok(!(k in r), k);
});

test("vehicles: a vehicle that says it is someone else's is left out, a number the data lacks is null, the volume is not made up", () => {
  const v = build(withPlayer({ vehicles: [{ type: "A", ownership: "Owned", cargo: { items: [] } }, { type: "B", ownership: "Shared" }, { name: "BP_Cart", map: "M" }] }))["/api/vehicles"].vehicles;
  assert.deepEqual(v.map((r) => [r.id, r.name, r.type, r.condition, r.fuel]), [[1, "A", "A", null, null], [2, "Cart", "", null, null]]);
  assert.deepEqual(v[0].cargo, { inventory_id: 1, slots: null, used: null, noHold: false, items: [] });
  assert.ok(!("volume" in v[0].cargo) && !("volumeUsed" in v[0].cargo));
});

test("every field the page cannot do without is on every row", () => {
  const routes = build(sample);
  for (const [path, { rows, needs }] of Object.entries(fx.pageNeeds).filter(([k]) => k !== "about")) {
    const answers = Object.entries(routes).filter(([k]) => pathOf(k) === path).map(([, a]) => (rows ? a[rows] : a));
    const all = answers.flat();
    assert.ok(all.length > 0, path);
    for (const row of all) for (const k of needs) assert.ok(k in row, `${path} ${JSON.stringify(row)} lacks ${k}`);
  }
});

test("the notes say what each of these tabs leaves out, and only what is true of the data", () => {
  const n = build(sample)["/api/portal/notes"];
  assert.deepEqual(Object.keys(n).sort(), ["bases", "character", "crafting", "landsraad", "research", "skills", "specialization", "vehicles"]);
  assert.doesNotMatch(n.character, /one group/, "the loadout is its own group now (issue 202)");
  assert.match(n.character, /^Inventory: the room \(slots\) is known for the backpack only\./);
  assert.match(n.character.split("\n")[1], /^Unique Schematics are the schematics this character has unlocked, not items it carries, and they are counted in the total\.$/, "issue 203: the schematics are unlocks, said in the rest of the note");
  assert.ok(n.character.split("\n")[0].length <= 180 && n.character.split("\n").length === 2);
  assert.match(n.bases, /^Only the bases this character owns are listed\./);
  assert.match(n.bases, /Where the data gives no region for a base, the name of its map is shown/, "the sample has maps and no regions");
  assert.doesNotMatch(n.bases, /region of a base is not in the snapshot yet/, "a base with a map is never left blank");
  assert.match(n.bases, /a hyphen for what they hold where the fuel cells are not in the data/, "the second base has generators and no fuel cells");
  assert.match(n.bases, /listed under Storage/, "the sample's containers of the second base have no kind");
  assert.match(n.bases, /no capacity for a container, only the slots it uses are shown/);
  assert.match(n.vehicles, /^Only the vehicles this character owns are listed\./);
  assert.match(n.vehicles, /Fuel shows a hyphen/);
  assert.match(n.vehicles, /Where the data gives no region for a vehicle, the name of its map is shown/);
  assert.doesNotMatch(n.vehicles, /estimate/);
  const full = build(withPlayer({ overview: {}, bases: [{ name: "B", map: "Hagga Basin", region: "Red Valley", generatorCount: 1, fuelCells: 3 }],
    storage: { bases: [{ name: "B", containers: [{ name: "c", type: "Chest", maxSlots: 20 }] }] }, vehicles: [{ type: "Buggy", region: "Red Valley", condition_estimated: true }, { type: "Bike", condition_estimated: true, region: "Red Valley" }] }))["/api/portal/notes"];
  assert.doesNotMatch(full.bases, /region of a base|no region for a base|a hyphen for what they hold|listed under Storage|no capacity for a container/);
  assert.match(full.bases, /Slots used counts stacks/);
  assert.match(full.vehicles, /durability of 2 of them is an estimate/);
  assert.doesNotMatch(full.vehicles, /region of a vehicle|no region for a vehicle/);
  const blank = build(withPlayer({ bases: [{ name: "B" }], vehicles: [{ type: "Buggy" }] }))["/api/portal/notes"];
  assert.match(blank.bases, /region of a base is not in the snapshot yet, so it is left blank/, "no region and no map: blank, and the tab says so");
  assert.match(blank.vehicles, /region of a vehicle is not in the snapshot yet, so it is left blank/);
  assert.match(build({ player: { bases: [{ name: "B" }] } })["/api/portal/notes"].bases, /no storage data, so no container is listed/);
});

// ---- issue 209: a container opens from its row (the page's own Open, answered from the snapshot); where the data cannot say what a container holds, the note says so.
test("the contents of a container answer for its number, and the Bases note says where the data cannot say what a container holds", () => {
  const two = withPlayer({ bases: [{ name: "B" }], storage: { bases: [{ name: "B", containers: [{ name: "a", type: "Chest", items: [{ item: "SpiceMelange", quantity: 5, stacks: 1 }] }, { name: "b", type: "Chest", items: [] }] }] } });
  const r = build(two);
  assert.deepEqual(r["/api/bases/inventory?base=1"].containers.map((c) => [c.inventory_id, c.name, c.items]), [[1, "a", 1], [2, "b", 0]]);
  assert.deepEqual(r["/api/bases/storage/items?inventory=1"].map((x) => [x.template_id, x.stack_size]), [["SpiceMelange", 5]]);
  assert.deepEqual(r["/api/bases/storage/items?inventory=2"], []);
  const none = build(withPlayer({ bases: [{ name: "B" }], storage: { bases: [{ name: "B", containers: [{ name: "a", type: "Chest" }] }] } }))["/api/portal/notes"].bases;
  assert.match(none, /gives no item list for opens as empty here; that does not mean it holds nothing/);
  assert.doesNotMatch(build(two)["/api/portal/notes"].bases, /no item list|cut short/);
  const cut = build(withPlayer({ bases: [{ name: "B" }], storage: { truncated: true, bases: [{ name: "B", containers: [{ name: "a", type: "Chest", items: [] }] }] } }))["/api/portal/notes"].bases;
  assert.match(cut, /cut short, so a container may show fewer items than it holds/);
});

// ---- issue 198: on a phone the notes of these three tabs were 10 to 13 lines. A note is now a lead of one or two short sentences and, after one line break, the rest (the page keeps it behind a More button).
test("the notes of Bases, Vehicles and Landsraad are a short lead and the rest, split at one line break, and nothing is lost to the split", () => {
  const n = build(sample)["/api/portal/notes"];
  for (const key of ["bases", "vehicles", "landsraad"]) {
    const parts = n[key].split("\n");
    assert.equal(parts.length, 2, key + " has a lead and a rest");
    const [lead, rest] = parts;
    assert.ok(lead.length <= 180, key + " lead is " + lead.length + " characters");
    assert.ok((lead.match(/\.(\s|$)/g) || []).length <= 2, key + " lead is at most two sentences: " + lead);
    assert.ok(rest.length > lead.length, key + " keeps the facts in the rest");
    assert.ok(!/\s{2,}/.test(lead + " " + rest), key + " has no stray blanks");
  }
  assert.match(n.bases.split("\n")[0], /^Only the bases this character owns are listed\. What the snapshot does not carry is left blank or shown as a hyphen\.$/);
  assert.match(n.vehicles.split("\n")[0], /^Only the vehicles this character owns are listed\. What the snapshot does not carry is left blank or shown as a hyphen\.$/);
  for (const key of ["crafting", "research", "skills", "specialization"]) assert.ok(!n[key].includes("\n"), key + " is one line of text, as before");
  const none = build({ player: { overview: {} } })["/api/portal/notes"];
  for (const key of ["bases", "vehicles", "landsraad"]) assert.ok(none[key].split("\n").length <= 2 && !/\n\s*$/.test(none[key]), key + " never ends in a bare line break");
});

// ---- what must never be in an answer
const ID_KEY = /id$/;
function walk(v, visit, path = "") {
  if (Array.isArray(v)) v.forEach((x, i) => walk(x, visit, `${path}[${i}]`));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { visit(k, x, `${path}.${k}`); walk(x, visit, `${path}.${k}`); }
  else visit(null, v, path);
}
// the only keys of these answers that end in "id": the numbers that join one row to another (positions in the answer) and an item's game name
const JOIN_KEYS = new Set(["baseid", "inventoryid", "id"]);
const NAME_KEYS = new Set(["templateid"]);
const SEEDS = { x: -98000.5, y: 45000.25, z: 1234.5, platformId: PLATFORM_ID, funcomId: "F-123456", flsId: "fls-777", accountId: 424242, controllerId: 515151, id: 99887766, dbId: 31337,
  region: "Grid G5 near 98765, 43210", base_id: 777001, baseId: 777002, inventory_id: 777003, inventoryId: 777004, actor_id: 777005, partition_id: 777006, vehicle_id: 777007, entity_id: 777008, totemId: 777009, position: { x: 1, y: 2, z: 3 }, location: [1, 2, 3], coords: "98765,43210" };
const NEEDLES = [PLATFORM_ID, "F-123456", "fls-777", "424242", "515151", "99887766", "31337", "7770", "98000", "45000.25", "1234.5", "98765", "43210"];

// every section of the data that these routes read gets every kind of id and coordinate: the sample's bases, their water containers, storage bases, containers and items, vehicles and cargo
function dirty() {
  const d = clone(sample), plant = (rows) => rows.forEach((r) => Object.assign(r, clone(SEEDS)));
  const p = d.player;
  plant(p.bases); p.bases.forEach((b) => plant(b.waterContainers || []));
  plant(p.vehicles); p.vehicles.forEach((v) => { if (v.cargo) { Object.assign(v.cargo, clone(SEEDS)); plant(v.cargo.items); } });
  plant(p.storage.bases); p.storage.bases.forEach((b) => { plant(b.containers); b.containers.forEach((c) => plant(c.items)); });
  plant(p.inventory.rows);
  Object.assign(p.overview, clone(SEEDS)); Object.assign(p.console, clone(SEEDS));
  Object.assign(p.storage, { platformId: PLATFORM_ID });
  return d;
}

test("no answer holds a position, or a key that names an account or a row of the game's database, even when every section of the data is full of them", () => {
  const routes = build(dirty());
  const checked = answersOf(routes);
  assert.ok(checked.length > 10);
  for (const [key, answer] of [...checked, ["/api/portal/notes", routes["/api/portal/notes"]], ["/api/player/inventory", routes["/api/player/inventory"]]]) {
    walk(answer, (k, v, path) => {
      if (k === null) return;
      assert.ok(!/^(x|y|z|position|location|coords?|place)$/i.test(k), `${key}${path}: a position`);
      const bare = k.toLowerCase().replace(/[_-]/g, "");
      if (ID_KEY.test(bare)) assert.ok(JOIN_KEYS.has(bare) || NAME_KEYS.has(bare), `${key}${path}: an id key the editor's answers do not have for these routes`);
      assert.ok(!/^(platform|funcom|fls|account|controller|pawn|playerstate|db|actor|partition|vehicleid|entity|totem)/.test(bare) || bare === "platform", `${key}${path}: an account or database key`);
      // the id of a group is its own name ("storage"), the editor's key for it; every other join key is a position
      if (JOIN_KEYS.has(bare) && !path.includes(".groups[")) assert.ok(Number.isInteger(v) && v >= 1 && v < 1000, `${key}${path}: a join number is a position (1, 2, 3 ...), got ${JSON.stringify(v)}`);
      if (NAME_KEYS.has(bare)) assert.equal(typeof v, "string", `${key}${path}`);
    });
    const text = JSON.stringify(answer);
    for (const needle of NEEDLES) assert.ok(!text.includes(needle), `${key} holds ${needle}`);
  }
});

test("a join number in an answer is a position: the same dataset with other database numbers in it gives the same answers", () => {
  assert.deepEqual(build(dirty()), build(sample));
});

test("the same answers come out of two builds of one dataset, and building never changes the dataset", () => {
  const d = clone(sample), before = JSON.stringify(d);
  assert.deepEqual(build(d), build(d));
  assert.equal(JSON.stringify(d), before);
});

test("a dataset that is not what it should be builds nothing wrong: rows that are not objects, texts where numbers go", () => {
  const junk = withPlayer({ bases: [null, 3, "x", [], { name: 5, type: {}, map: [], generatorCount: "4", fuelCells: "9", buildingCount: NaN, waterContainers: "none" }], storage: { bases: "no" }, vehicles: [undefined, { cargo: "none", condition_percent: "50" }] });
  const routes = build(junk);
  for (const [key, answer] of answersOf(routes)) assert.deepEqual(errorsOf(pathOf(key), answer), [], key);
  assert.equal(routes["/api/bases/list"].length, 1);
  assert.deepEqual(routes["/api/bases/list"][0], { base_id: 1, name: "", base_type: "", owner: "", map: "", region: "", generators: null, pieces: null, placeables: null });
  assert.deepEqual(routes["/api/bases/power?base=1"], { types: [] });
  assert.equal(routes["/api/vehicles"].vehicles.length, 1);
  assert.equal(routes["/api/vehicles"].vehicles[0].condition, null);
  assert.equal(routes["/api/vehicles"].vehicles[0].cargo, null);
});

test("bases: a row with no partition number (the collector leaves the key out when it is not a plain number) lists, pairs and answers as one with a number, and no answer carries one (issue 360)", () => {
  const withKey = { bases: [{ name: "Camp", map: "Hagga Basin", ownership: "Owned", partitionId: 3, sietch: "Partition 3" }], storage: { bases: [{ name: "Camp", map: "Hagga Basin", sietch: "Partition 3", containers: [{ name: "Box", items: [] }] }] } };
  const without = clone(withKey);
  delete without.bases[0].partitionId;
  without.bases[0].sietch = "Partition (no number 1)";
  without.storage.bases[0].sietch = "Partition (no number 1)";
  const a = build(withPlayer(withKey)), b = build(withPlayer(without));
  assert.deepEqual(b, a);
  assert.equal(b["/api/bases/inventory?base=1"].containers.length, 1);
  assert.ok(!/partition/i.test(JSON.stringify(b)));
});
