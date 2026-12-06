// Collector group A (children of issue 155): the fields the collector now carries that map one to one onto an answer the page already reads.
// Each answer is checked against the editor's own shapes (tests/fixtures/tau-answers-group-b.json and group-a), then for its values, then for what must never be in it.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const fx = JSON.parse(read("./fixtures/tau-answers-group-b.json"));
const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v));
const build = (player) => plain(ctx.PortalAdapter.build({ player }));
const SID = "7656119" + "0123456789"; // shaped like a platform id (made up)

// the shape check of the other adapter tests: a spec is a type name ("string", "number|null"), an object of specs (a key starting with ? may be left out) or [spec]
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
const vehiclesShape = (answer) => {
  const r = fx.routes["/api/vehicles"], errors = check(r.shape, answer, "/api/vehicles", []);
  answer.vehicles.forEach((v, i) => { if (v.cargo) check(r.cargoShape, v.cargo, `vehicles[${i}].cargo`, errors); });
  return errors;
};

const car = { type: "Buggy", name: "Hopper", ownership: "Owned", condition_percent: 90, fuel_percent: 40, map: "HaggaBasin" };

test("vehicles: the fuel amount, the tank size and the percent are drawn together, and a fuel with no tank size is the amount alone", () => {
  const v = build({ vehicles: [{ ...car, fuel: 123.5, max_fuel: 300 }, { ...car, fuel: 50 }, { ...car }, { ...car, fuel: 5, max_fuel: 0 }] })["/api/vehicles"];
  assert.deepEqual(vehiclesShape(v), []);
  assert.deepEqual(v.vehicles.map((r) => [r.fuel, r.fuelMax, r.fuelPercent]), [[123.5, 300, 40], [50, undefined, undefined], [null, undefined, undefined], [5, undefined, undefined]]);
});

test("vehicles: the parts are the page's components, and a part with no key is not listed", () => {
  const v = build({ vehicles: [{ ...car, modules: [{ item: "Buggy_Engine", name: "Engine", condition: 80, max_condition: 100, condition_percent: 80 }, { item: "Buggy_Cargo" }, { name: "no key" }, "junk"] }] })["/api/vehicles"];
  assert.deepEqual(vehiclesShape(v), []);
  assert.deepEqual(v.vehicles[0].components, [{ template_id: "Buggy_Engine", current: 80, max: 100, percent: 80 }, { template_id: "Buggy_Cargo", current: null, max: null, percent: null }]);
});

test("vehicles: the cargo volume is drawn when both numbers are there, 'at least' when the sum is not complete, and never made up", () => {
  const hold = (more) => build({ vehicles: [{ ...car, cargo: { maxSlots: 30, usedSlots: 1, items: [], ...more } }] })["/api/vehicles"];
  const a = hold({ maxVolume: 100, currentVolume: 12.5, volumeComplete: true });
  assert.deepEqual(vehiclesShape(a), []);
  assert.deepEqual([a.vehicles[0].cargo.volume, a.vehicles[0].cargo.volumeUsed, "volumeUnknown" in a.vehicles[0].cargo], [100, 12.5, false]);
  assert.equal(hold({ maxVolume: 100, currentVolume: 12.5, volumeComplete: false }).vehicles[0].cargo.volumeUnknown, 1);
  for (const more of [{}, { maxVolume: 100 }, { currentVolume: 5 }, { maxVolume: 0, currentVolume: 0 }, { maxVolume: "100", currentVolume: "5" }]) {
    const c = hold(more).vehicles[0].cargo;
    assert.ok(!("volume" in c) && !("volumeUsed" in c), JSON.stringify(more));
  }
});

test("the notes on the vehicles tab say what is still missing, and only that", () => {
  const notes = (vehicles) => build({ vehicles })["/api/portal/notes"].vehicles;
  assert.match(notes([{ ...car }]), /Fuel shows a dash: the portal's data has the fuel percentage/);
  assert.match(notes([{ ...car }]), /The parts of a vehicle are not in the portal's data yet\. The vehicles that are stored or waiting for recovery are not in the portal's data yet\./);
  const full = notes([{ ...car, fuel: 5, max_fuel: 9, modules: [{ item: "P" }], cargo: { maxVolume: 10, currentVolume: 1 } }]);
  assert.doesNotMatch(full, /Fuel shows a dash|parts of a vehicle|volume is not in the data/);
  assert.match(full, /stored or waiting for recovery are not in the portal's data yet/);
  assert.match(notes([{ ...car, fuel: 5 }, { ...car }]), /Fuel shows a dash where the portal's data has no fuel amount/);
});

test("water: a base's own sums (cisterns and towers) are the stored and the capacity, and a windtrap is not counted", () => {
  const water = (base) => build({ bases: [{ name: "B", ownership: "Owned", ...base }] })["/api/bases/water?base=1"].types;
  const tanks = [{ type: "waterCistern", count: 2, stored: 100, capacity: 200 }, { type: "waterTower", count: 1, stored: 500, capacity: 800 }, { type: "windtrap", count: 4, stored: 90, capacity: 120 }];
  const [row] = water({ waterStored: 600, waterCapacity: 1000, waterContainers: tanks });
  assert.deepEqual([row.kind, row.stored, row.capacity, row.devices, row.known, row.fillPercent], ["water", 600, 1000, 3, true, 60]);
  assert.deepEqual(check(fx.routes["/api/bases/water"].shape, { types: [row] }, "water", []), []);
  const [old] = water({ waterContainers: tanks }); // no sums in the data: every container, as before
  assert.deepEqual([old.stored, old.capacity, old.devices], [690, 1120, 7]);
  assert.deepEqual(water({ waterStored: 0, waterCapacity: 0, waterContainers: [] })[0].known, false, "a base with nothing stored and no room: no percentage");
  assert.deepEqual(water({ waterStored: null, waterCapacity: 5 }), []);
  assert.deepEqual(water({ waterStored: -1, waterCapacity: 5 }), []);
});

test("the summary lists every other currency by its label, and the two named wallets are not drawn twice", () => {
  const out = build({ overview: { characterName: "T" }, console: { solarisWallet: 10, currencies: [{ label: "Solari Credit", balance: 10 }, { label: "House Credit", balance: 3 }, { label: "Scrip", balance: 5 }, { label: "Currency 9", balance: 0 }, { label: "No number" }, { label: "x".repeat(41), balance: 1 }] } });
  const rows = JSON.stringify(out);
  assert.ok(rows.includes('"label":"Scrip","balance":5') && rows.includes('"label":"Currency 9","balance":0'), rows.slice(0, 400));
  assert.equal((rows.match(/Solari Credit/g) || []).length, 0);
  assert.equal((rows.match(/House Credit/g) || []).length, 0);
  assert.ok(!rows.includes("No number"));
});

test("no answer holds a marker from a key that names an id, or a value shaped like one, even when the new fields sit beside them", () => {
  const player = {
    overview: { characterName: "T" },
    console: { currencies: [{ label: "Scrip", balance: 5, currency_id: "MARK-CUR" }] },
    vehicles: [{ ...car, fuel: 1, max_fuel: 2, vehicle_id: "MARK-VEH", modules: [{ item: "Part", templateId: "MARK-TPL", partition_id: "MARK-PART" }], cargo: { maxVolume: 5, currentVolume: 1, inventory_id: "MARK-INV", items: [] } }],
    bases: [{ name: "B", ownership: "Owned", waterStored: 1, waterCapacity: 2, base_id: "MARK-BASE", waterContainers: [{ type: "waterCistern", stored: 1, capacity: 2, placeable_id: "MARK-PLACE" }] }],
  };
  const text = JSON.stringify(build(player));
  for (const marker of ["MARK-CUR", "MARK-VEH", "MARK-TPL", "MARK-PART", "MARK-INV", "MARK-BASE", "MARK-PLACE", SID]) assert.ok(!text.includes(marker), marker);
});
