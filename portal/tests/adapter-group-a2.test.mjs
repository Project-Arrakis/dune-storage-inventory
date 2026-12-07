// Collector group A2 (children of issue 168): the fields the collector now carries from the Console's new routes, as far as they map one to one onto an answer the page already reads:
// the Landsraad terms, decree pool and rotation, the keystone names, the stored vehicles and the fuel a base's generators hold of what they can hold.
// Each answer is checked against the editor's own shapes (tests/fixtures/tau-answers-group-{b,c,d}.json), then for its values, then for what must never be in it.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const fb = JSON.parse(read("./fixtures/tau-answers-group-b.json"));
const fc = JSON.parse(read("./fixtures/tau-answers-group-c.json"));
const fd = JSON.parse(read("./fixtures/tau-answers-group-d.json"));
const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v));
const build = (player, extra = {}) => plain(ctx.PortalAdapter.build({ player, ...extra }));
const SID = "7656119" + "0123456789"; // shaped like a platform id (made up)

// the shape check of the other adapter tests: a spec is a type name ("string", "number|null"), {"$nullable": spec}, an object of specs (a key starting with ? may be left out) or [spec]
function check(spec, value, where, errors) {
  if (typeof spec === "string") {
    const ok = spec.split("|").some((t) => (t === "null" ? value === null : t === "array" ? Array.isArray(value) : t === "object" ? value !== null && typeof value === "object" && !Array.isArray(value) : typeof value === t));
    if (!ok) errors.push(`${where}: expected ${spec}, got ${JSON.stringify(value)}`);
  } else if (spec && spec.$nullable !== undefined) {
    if (value !== null) check(spec.$nullable, value, where, errors);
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
const shapeOf = (fx, route, answer) => check(fx.routes[route].shape, answer, route, []);

// ---- Landsraad: the terms, the decree pool and the rotation
const L = (more = {}) => ({
  term: { number: 52, startsAt: "2026-11-24T09:55:00+00:00", endsAt: "2026-12-01T09:55:00+00:00", reigningFaction: "Atreides", activeDecree: "SpecialVendorActive_Armor", electedDecree: "MeleeDamageIncreased" },
  houses: [{ name: "Lindaren", board: 1, goal: 7000, progress: 10, completed: false, winner: null, mine: null, tiers: [] }], contributionsKnown: false,
  terms: [{ number: 52, current: true, houseCount: 25 }, { number: 51, current: false, winningFaction: "Harkonnen" }],
  decreePool: [
    { name: "SpecialVendorActive_Armor", weight: 1.5, disabled: false, inRotation: true, active: true, elected: false },
    { name: "MeleeDamageIncreased", weight: 1, disabled: false, inRotation: true, active: false, elected: false },
    { name: "FavoredSurvivors", weight: 2, disabled: true, inRotation: false, active: false, elected: false }],
  rotation: ["SpecialVendorActive_Armor", "MeleeDamageIncreased"], ...more });
const board = (landsraad, extra = {}) => build({ overview: { characterName: "T" }, landsraad, ...extra })["/api/landsraad"];

test("landsraad: the answer with terms, a pool and a rotation is in the editor's shape", () => {
  assert.deepEqual(shapeOf(fd, "/api/landsraad", board(L())), []);
});

test("landsraad: one number to each term the data holds, and never the rows of earlier terms (they are what the character gave in each)", () => {
  const a = board(L());
  assert.deepEqual(a.terms, [{ term_id: 52 }, { term_id: 51 }]);
  assert.ok(!("earlier_terms" in a));
  assert.ok(!("terms" in board(L({ terms: undefined }))));
  assert.ok(!("terms" in board(L({ terms: [] }))));
  assert.deepEqual(board(L({ terms: [{ number: "x" }, { number: -1 }, { number: 1.5 }, null, { number: 7 }] })).terms, [{ term_id: 7 }]);
  assert.equal(board(L({ terms: Array.from({ length: 30 }, (_, i) => ({ number: i })) })).terms.length, 12);
});

test("landsraad: the decree pool is one row to a decree, with its flag, its weight and whether it is in the rotation", () => {
  const a = board(L());
  assert.deepEqual(a.decrees.map((d) => [d.id, d.decree_name, d.active, d.elected, d.in_rotation, d.disabled, d.weight]), [
    [1, "SpecialVendorActive_Armor", true, false, true, 0, 1.5],
    [2, "MeleeDamageIncreased", false, true, true, 0, 1],
    [3, "FavoredSurvivors", false, false, false, 1, 2]]);
  assert.deepEqual([a.term.active_decree_id, a.term.elected_decree_id], [1, 2]);
  assert.deepEqual(a.rotation, [{ decree_id: 1 }, { decree_id: 2 }]);
  assert.equal(a.decrees[0].name_known, true, "the page's own names and effects still go with the game's decree names");
});

test("landsraad: the term's active and elected decree win over the pool's own flags, by name and without case, and one the pool lacks still gets a row", () => {
  const a = board(L({ term: { number: 53, activeDecree: "meleedamageincreased", electedDecree: "BrandNewDecree" } }));
  assert.deepEqual(a.decrees.map((d) => [d.decree_name, d.active, d.elected]), [["SpecialVendorActive_Armor", false, false], ["MeleeDamageIncreased", true, false], ["FavoredSurvivors", false, false], ["BrandNewDecree", false, true]]);
  assert.deepEqual([a.term.active_decree_id, a.term.elected_decree_id], [2, 4]);
  assert.deepEqual(shapeOf(fd, "/api/landsraad", a), []);
  const same = board(L({ term: { number: 53, activeDecree: "Other", electedDecree: "Other" } }));
  assert.deepEqual([same.term.active_decree_id, same.term.elected_decree_id], [4, 4]);
});

test("landsraad: with no pool the decrees are the two the term names, as before, and the rotation is empty", () => {
  const a = board(L({ decreePool: undefined, rotation: undefined, terms: undefined }));
  assert.deepEqual(a.decrees.map((d) => [d.id, d.decree_name, d.active, d.elected, d.in_rotation]), [[1, "SpecialVendorActive_Armor", true, false, false], [2, "MeleeDamageIncreased", false, true, false]]);
  assert.deepEqual([a.rotation, a.term.active_decree_id, a.term.elected_decree_id], [[], 1, 2]);
});

test("landsraad: a pool of junk is cut to its usable rows, a name twice is one row, and a weight or a flag that is not one is left out", () => {
  const a = board(L({ term: undefined, decreePool: [null, 4, { name: 5 }, { name: "" }, { name: "A", weight: -1, disabled: 1 }, { name: "a", weight: 9 }, { name: "B", weight: "3", disabled: false, inRotation: "yes" }, { name: "C", weight: 0.5, disabled: true }], rotation: ["C", 7, null] }));
  assert.deepEqual(a.decrees.map((d) => [d.decree_name, d.weight, d.disabled, d.in_rotation]), [["A", undefined, undefined, false], ["B", undefined, 0, false], ["C", 0.5, 1, true]]);
  assert.deepEqual(shapeOf(fd, "/api/landsraad", a), []);
  assert.equal(board(L({ term: undefined, decreePool: Array.from({ length: 150 }, (_, i) => ({ name: "D" + i })) })).decrees.length, 100);
});

test("landsraad: with no term the pool's own flags say which decree is active", () => {
  const a = board(L({ term: undefined }));
  assert.equal(a.term, null);
  assert.deepEqual(a.decrees.map((d) => [d.active, d.elected]), [[true, false], [false, false], [false, false]]);
});

test("landsraad: the notes say earlier terms and the pool are in the data once they are, and name only what is still missing", () => {
  const n = build({ overview: { characterName: "T" }, landsraad: L() })["/api/portal/notes"].landsraad;
  assert.match(n, /^The houses, goals, tiers/);
  assert.match(n, /Each faction's own progress on a house and whether a reward was collected are not in the portal's data yet: a taken house shows its winner's progress only/);
  assert.doesNotMatch(n, /earlier terms and the decree rotation are not in the portal's data yet|the decree list holds only the decrees the term names/);
  assert.match(n, /The data holds 2 terms \(who reigned and won, the decrees and the houses taken\) but not what you gave in them/);
  assert.match(n, /Earlier terms list is empty/);
  assert.match(n, /The decree list is the server's decree pool, with the pool flag and the rotation marked; the weight of a decree is in the data and not shown\./);
  const old = build({ overview: { characterName: "T" }, landsraad: L({ terms: undefined, decreePool: undefined, rotation: undefined }) })["/api/portal/notes"].landsraad;
  assert.match(old, /Each faction's own progress on a house, whether a reward was collected, earlier terms and the decree rotation are not in the portal's data yet/);
  assert.match(old, /the decree list holds only the decrees the term names/);
  assert.doesNotMatch(old, /The data holds|decree pool/);
  const oneTerm = build({ overview: { characterName: "T" }, landsraad: L({ terms: [{ number: 52 }], decreePool: undefined }) })["/api/portal/notes"].landsraad;
  assert.match(oneTerm, /The data holds 1 term \(/);
  assert.match(oneTerm, /whether a reward was collected and the decree rotation are not in the portal's data yet/);
});

// ---- Specialization: the keystone names
const spec = (tracks) => build({ overview: { characterName: "T" }, specializations: { tracks } })["/api/player/specs"];
const withList = [{ name: "Combat", level: 12, xp: 5000, keystones: 1, keystoneTotal: 2, keystoneList: [{ name: "Keystone One", owned: true }, { name: "Keystone Two", owned: false }] },
  { name: "Crafting", level: 2, xp: 100, keystones: 0, keystoneTotal: 3 }, { name: "Gathering", level: 1, xp: 1, keystones: 0, keystoneTotal: 3, keystoneList: [] }];

test("specialization: a track with keystone names gets the page's list, the name as the one thing shown, and earned only where the data says so", () => {
  const a = spec(withList);
  assert.deepEqual(shapeOf(fc, "/api/player/specs", a), []);
  assert.deepEqual(a.rows[0].keystones, [{ id: "Keystone One", name: "", earned: true }, { id: "Keystone Two", name: "", earned: false }]);
  assert.deepEqual([a.rows[0].keystoneOwned, a.rows[0].keystoneTotal], [1, 2], "the counts are the data's own");
  assert.ok(!("keystones" in a.rows[1]), "no list sent: counts only");
  assert.ok(!("keystones" in a.rows[2]), "an empty list says nothing was read: counts only");
  for (const r of a.rows) assert.ok(!("keystonesNotInSave" in r) && !("granted" in r));
});

test("specialization: a row of the list with no name is dropped, an owned that is not true is not earned, and a list is cut to 100", () => {
  const a = spec([{ name: "Combat", keystoneList: [null, 3, { name: "" }, { name: 7 }, { owned: true }, { name: " Fine ", owned: "yes" }, { name: "Won", owned: true }] },
    { name: "Crafting", keystoneList: Array.from({ length: 150 }, (_, i) => ({ name: "K" + i, owned: true })) }]);
  assert.deepEqual(a.rows[0].keystones, [{ id: "Fine", name: "", earned: false }, { id: "Won", name: "", earned: true }]);
  assert.equal(a.rows[1].keystones.length, 100);
  assert.ok(!("keystones" in spec([{ name: "Combat", keystoneList: [{ name: "" }] }]).rows[0]));
});

test("specialization: the note says the list is shown, for every track or for some, and keeps the old words where there is none", () => {
  const note = (tracks) => build({ overview: { characterName: "T" }, specializations: { tracks } })["/api/portal/notes"].specialization;
  const five = ["Combat", "Crafting", "Exploration", "Gathering", "Sabotage"].map((name) => ({ name, keystoneList: [{ name: "K", owned: true }] }));
  assert.match(note(five), /^Every specialization lists its keystones by name with whether each is earned\./);
  assert.doesNotMatch(note(five), /not in the portal's data yet/);
  const some = note([...five.slice(0, 3), { name: "Gathering" }, { name: "Sabotage" }]);
  assert.match(some, /^3 of the 5 specializations list their keystones by name with whether each is earned\./);
  assert.match(some, /The others show only how many keystones are earned of how many\./);
  assert.match(note([{ name: "Combat" }, ...five.slice(1)]), /The others show only how many/);
  assert.match(note([{ name: "Combat" }]), /^The keystone list \(the name of each keystone and which are earned\) is not in the portal's data yet: only how many are earned of how many is drawn\./);
});

// ---- Vehicles: the stored ones are not standing
const car = { type: "Buggy", name: "Hopper", ownership: "Owned", condition_percent: 90, fuel_percent: 40, map: "HaggaBasin", lifecycle_state: "Travel" };
const kept = { type: "Scout Ornithopter", name: "Scout", ownership: "Owned", map: "HaggaBasin", lifecycle_state: "VehicleRecovery", stored_at: "2026-12-03T10:00:00+00:00", stored_reason: "Abandoned" };
const backup = { type: "Carrier", name: "Haul", ownership: "Owned", lifecycle_state: "VehicleBackup" };
const vehicles = (rows) => build({ overview: { characterName: "T" }, vehicles: rows })["/api/vehicles"];

test("vehicles: a recovery or backup vehicle is in the page's stored list and not in the list of standing vehicles", () => {
  const a = vehicles([kept, car, backup, { ...car, name: "Second" }]);
  assert.deepEqual(a.vehicles.map((r) => [r.id, r.name]), [[1, "Hopper"], [2, "Second"]]);
  assert.deepEqual(a.stored.map((s) => [s.vehicle_id, s.type, s.kind, s.label, s.chassis_durability, s.time_stored]), [
    [3, "Scout Ornithopter", "recovery", "Waiting for recovery", null, Date.parse("2026-12-03T10:00:00+00:00") / 1000],
    [4, "Carrier", "backup", "Backup", null, null]]);
  assert.deepEqual(shapeOf(fb, "/api/vehicles", a), []);
  assert.ok(a.stored.every((s) => !a.vehicles.some((r) => r.id === s.vehicle_id)), "the page draws a stored vehicle only when its number is not in the list");
});

test("vehicles: a stored vehicle is known by the game's word, in any case, and a state that is anything else stands", () => {
  const a = vehicles([{ ...kept, lifecycle_state: " vehiclerecovery " }, { ...car, lifecycle_state: "VehicleStored" }, { ...car, lifecycle_state: undefined }]);
  assert.equal(a.stored.length, 1);
  assert.equal(a.vehicles.length, 2);
});

test("vehicles: a stored vehicle carries no position, no cargo and no reason in the answer, and no vehicle of someone else is listed", () => {
  const a = vehicles([{ ...kept, x: 5, y: 6, cargo: { maxSlots: 3, items: [] } }, { ...kept, ownership: "Co-owner" }]);
  assert.equal(a.stored.length, 1);
  assert.deepEqual(Object.keys(a.stored[0]).sort(), ["chassis_durability", "kind", "label", "time_stored", "type", "vehicle_id"]);
  assert.ok(!JSON.stringify(a).includes("Abandoned"));
});

test("vehicles: a time that is not a date is no time, and a name stands in for a type that is missing", () => {
  const a = vehicles([{ ...kept, stored_at: "soon", type: undefined, name: "Scout" }, { ...kept, stored_at: undefined, type: undefined, name: undefined }]);
  assert.deepEqual(a.stored.map((s) => [s.type, s.time_stored]), [["Scout", null], ["", null]]);
});

test("vehicles: the notes say how many are stored and where, and drop the claim that they are not in the data once the data has states", () => {
  const notes = (rows) => build({ overview: { characterName: "T" }, vehicles: rows })["/api/portal/notes"].vehicles;
  assert.match(notes([car, kept, backup]), /2 vehicles are stored or waiting for recovery and are listed under Waiting for recovery, not here; no chassis durability, cargo or place is in the portal's data for them\./);
  assert.match(notes([car, kept]), /1 vehicle is stored or waiting for recovery and is listed under Waiting for recovery, not here; no chassis durability, cargo or place is in the portal's data for it\./);
  assert.doesNotMatch(notes([car, kept]), /vehicles that are stored or waiting for recovery are not in the portal's data yet/);
  assert.doesNotMatch(notes([car]), /vehicles that are stored or waiting for recovery are not in the portal's data yet/, "the states are in the data, so none is stored");
  assert.match(notes([{ ...car, lifecycle_state: undefined }]), /vehicles that are stored or waiting for recovery are not in the portal's data yet/);
  assert.match(notes([kept]), /Only the vehicles this character owns are listed\./);
});

// ---- Bases: the fuel held of what the generators can hold
const power = (base) => build({ overview: { characterName: "T" }, bases: [{ name: "B", ownership: "Owned", generatorCount: 4, fuelCells: 100, generatorRuntimeSeconds: 86400 * 3, ...base }] })["/api/bases/power?base=1"];

test("power: the fuel held and the most the generators can hold, with the days of fuel left", () => {
  const a = power({ generatorFuelCapacity: 400, generatorFuelCapacityComplete: true });
  assert.deepEqual(shapeOf(fb, "/api/bases/power", a), []);
  assert.deepEqual(a.types, [{ kind: "generators", name: "Generators", fuel: "", devices: 4, queued: 100, capacity: 400, empty: "in 3 days", refillable: false }]);
  const left = (seconds) => power({ generatorFuelCapacity: 400, generatorFuelCapacityComplete: true, generatorRuntimeSeconds: seconds }).types[0];
  assert.equal(left(90000).empty, "in 1 day");
  assert.equal(left(86400 * 3.04).empty, "in 3 days");
  assert.equal(left(86400 * 2.46).empty, "in 2.5 days");
  assert.equal(left(86400 * 2.46).name, "Generators", "the time left is its own cell, never part of the row's name (issue 192)");
  assert.equal(left(7200).empty, "in 2 h");
  assert.equal(left(30).empty, "now");
  assert.equal(left(0).empty, "now");
  for (const none of [null, undefined, "x", -1]) assert.equal(left(none).empty, "-", "no runtime in the data is a dash, never an empty cell: " + String(none));
});

test("power: a capacity that is a floor says so, and one the data does not say is complete is a floor too", () => {
  for (const more of [{ generatorFuelCapacityComplete: false }, {}]) {
    const a = power({ generatorFuelCapacity: 400, ...more });
    assert.equal(a.types[0].capacity, 400);
    assert.equal(a.types[0].name, "Generators (Full is at least this much)");
    assert.equal(a.types[0].empty, "in 3 days");
  }
  assert.equal(power({ generatorFuelCapacity: 400, generatorFuelCapacityComplete: false, generatorRuntimeSeconds: 7200 }).types[0].name, "Generators (Full is at least this much)");
  assert.equal(power({ generatorFuelCapacity: 400, generatorFuelCapacityComplete: false, generatorRuntimeSeconds: null }).types[0].empty, "-");
});

test("power: no capacity, a capacity that is not a number, zero or below what is held draws no Full, as before", () => {
  for (const cap of [undefined, null, "400", 0, -5, 99, NaN]) {
    const a = power({ generatorFuelCapacity: cap, generatorFuelCapacityComplete: true });
    assert.equal(a.types[0].capacity, 0, String(cap));
    assert.equal(a.types[0].name, "Generators", String(cap));
    assert.equal(a.types[0].empty, "in 3 days", String(cap));
  }
  assert.equal(power({ generatorFuelCapacity: 100, generatorFuelCapacityComplete: true }).types[0].capacity, 100, "a full tank is a capacity equal to what is held");
  assert.deepEqual(power({ generatorCount: 0, generatorFuelCapacity: 5 }).types, []);
  const noCells = power({ fuelCells: undefined, generatorFuelCapacity: 5 }).types;
  assert.deepEqual(noCells.map((t) => [t.queued, t.capacity]), [[null, 5]], "no fuel cells in the data: a row with Holds null (the page draws a dash), not a 0; the capacity is still the data's");
});

test("power: the bases note says what Empty is, and that Full is a dash, only where the data has no capacity", () => {
  const notes = (base) => build({ overview: { characterName: "T" }, bases: [{ name: "B", ownership: "Owned", generatorCount: 4, fuelCells: 100, ...base }] })["/api/portal/notes"].bases;
  assert.match(notes({}), /In the Power table, Empty is the time until the first generator that holds fuel runs out, and Full is a dash where the data has no fuel capacity\./);
  assert.match(notes({ generatorFuelCapacity: 400 }), /In the Power table, Empty is the time until the first generator that holds fuel runs out\./);
  assert.doesNotMatch(notes({ generatorFuelCapacity: 400 }), /Full is a dash/);
  assert.doesNotMatch(notes({ generatorCount: 0 }), /In the Power table/, "no generator, no Power row, no line about it");
});

test("power: the bases note names the capacity and the floor only where the data has a capacity", () => {
  const notes = (base) => build({ overview: { characterName: "T" }, bases: [{ name: "B", ownership: "Owned", generatorCount: 4, fuelCells: 100, ...base }] })["/api/portal/notes"].bases;
  assert.match(notes({ generatorFuelCapacity: 400 }), /Power shows the totals the portal has \(the generators and the fuel cells they hold, and the most they can hold where the data says; "at least" where a generator has no stated capacity\), not the table by kind of building/);
  assert.match(notes({}), /Power shows the totals the portal has \(the generators and the fuel cells they hold\), not the table by kind of building/);
});

// ---- nothing that names an id or is shaped like one gets through
test("no answer holds a marker from a key that names an id, or a value shaped like one, even when the new fields sit beside them", () => {
  const player = {
    overview: { characterName: "T" },
    landsraad: L({ terms: [{ number: 52, termId: "MARK-TERM", houses: [{ name: "H", houseId: "MARK-HOUSE" }] }], decreePool: [{ name: "SpecialVendorActive_Armor", decreeId: "MARK-DECREE", weight: 1 }], rotation: ["SpecialVendorActive_Armor"] }),
    specializations: { tracks: [{ name: "Combat", keystoneList: [{ name: "K", owned: true, keystoneId: "MARK-KEY" }] }] },
    vehicles: [{ ...kept, vehicle_id: "MARK-VEH", partition_id: "MARK-PART" }],
    bases: [{ name: "B", ownership: "Owned", generatorCount: 1, fuelCells: 1, generatorFuelCapacity: 5, base_id: "MARK-BASE", generators: [{ placeable_id: "MARK-GEN", fuelCapacity: 3 }] }],
  };
  const text = JSON.stringify(build(player));
  for (const marker of ["MARK-TERM", "MARK-HOUSE", "MARK-DECREE", "MARK-KEY", "MARK-VEH", "MARK-PART", "MARK-BASE", "MARK-GEN", SID]) assert.ok(!text.includes(marker), marker);
});
