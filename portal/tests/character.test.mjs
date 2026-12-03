import test from "node:test";
import assert from "node:assert/strict";
import { bases, vehicles, skills, tracks } from "../js/character.js";
import { guilds } from "../js/guilds.js";

test("a dataset without a section gives null, so the tab can say so", () => {
  assert.equal(bases({}), null);
  assert.equal(vehicles({ vehicles: "no" }), null);
  assert.equal(skills({ specializations: { unspentSkillPoints: 1 } }), null);
  assert.equal(tracks({}), null);
});

test("bases add the water of every tank, and say nothing when a tank or the capacity is not reported", () => {
  const [a, b, c, d] = bases({ bases: [
    { name: "A", buildingCount: 10, generatorCount: 2, generatorRuntimeSeconds: 0, waterContainers: [{ stored: 100, capacity: 400 }, { stored: 300, capacity: 400 }] },
    { name: "B", waterContainers: [{ stored: 100, capacity: 400 }, { stored: null, capacity: 400 }] },
    { name: "C" },
    { waterContainers: [{ stored: 0, capacity: 0 }] },
  ] });
  assert.deepEqual(a.water, { stored: 400, capacity: 800, percent: 50 });
  assert.equal(a.runtime, 0); // zero stays zero ...
  assert.equal(b.water, null); // ... and a missing tank is not zero
  assert.equal(b.buildings, null);
  assert.equal(c.water, null);
  assert.equal(d.name, "Unnamed base");
  assert.equal(d.water, null); // no capacity at all: no percentage
});

test("vehicles keep fuel and condition as not reported when the feed does not say", () => {
  const [v, w] = vehicles({ vehicles: [{ type: "Buggy", name: "Hopper", condition_percent: 90, condition_estimated: true, fuel_percent: null }, { fuel_percent: 0, condition_percent: "" }, 5, null] });
  assert.deepEqual(v, { name: "Hopper", type: "Buggy", art: ["Buggy"], map: "", condition: 90, estimated: true, fuel: null, poor: false, lowFuel: false });
  assert.equal(w.fuel, 0);
  assert.equal(w.poor, false); // an empty condition is not reported, so it is not poor
  assert.equal(w.lowFuel, true); // a fuel of zero is reported, and low
  assert.equal(w.condition, null);
  assert.equal(w.type, "Vehicle");
});

test("a blueprint name becomes words, and a plain name is left alone", () => {
  const t = vehicles({ vehicles: [{ type: "BP_ContainerVehicle" }, { type: "Scout Ornithopter" }, { type: "BP_Sand_Bike2" }] }).map((v) => v.type);
  assert.deepEqual(t, ["Carrier Ornithopter Cargo Container", "Scout Ornithopter", "Sand Bike2"]);
});

test("vehicle containers read as the game's names, never as a blueprint key", async () => {
  const { vehicleKind, vehicleLabel, isBlueprint } = await import("../js/rules.js");
  assert.equal(vehicleKind("BP_ContainerVehicle"), "Carrier Ornithopter Cargo Container");
  assert.equal(vehicleKind("BP_WaterContainerVehicle"), "Carrier Ornithopter Water Container");
  assert.equal(vehicleKind("BP_WaterContainerVehicle_C_2147483"), "Carrier Ornithopter Water Container"); // an instance class name
  assert.equal(vehicleKind("ContainerVehicle"), "Carrier Ornithopter Cargo Container"); // the item key without the prefix
  assert.equal(vehicleKind("BP_Buggy"), "Buggy"); // no table entry: the words of the blueprint
  assert.equal(vehicleKind("Scout Ornithopter"), "Scout Ornithopter");
  assert.equal(vehicleKind(null), "");
  assert.equal(isBlueprint("BP_Anything"), true);
  assert.equal(isBlueprint("Hopper"), false);
  // a vehicle the console names by its blueprint is called by its type; a name somebody gave it stays
  assert.equal(vehicleLabel({ name: "BP_ContainerVehicle", type: "BP_ContainerVehicle" }), "Carrier Ornithopter Cargo Container");
  assert.equal(vehicleLabel({ name: "", type: "BP_WaterContainerVehicle" }), "Carrier Ornithopter Water Container");
  assert.equal(vehicleLabel({ name: "Hopper", type: "BP_ContainerVehicle" }), "Hopper");
  assert.equal(vehicleLabel({ name: "BP_Buggy", custom_name: "Dusty" }), "Dusty");
  assert.equal(vehicleLabel({}), "Vehicle");
  for (const v of vehicles({ vehicles: [{ name: "BP_ContainerVehicle", type: "BP_ContainerVehicle" }, { type: "BP_WaterContainerVehicle" }] })) {
    assert.ok(!/BP_/i.test(`${v.name} ${v.type}`), v.name);
    assert.ok(v.art.some((k) => /^BP_/.test(k))); // the picture is looked up by the raw key too, which is never shown
  }
  // the picture key: the raw blueprint, without its class suffix, as the console's label, as the game's name
  assert.deepEqual(vehicles({ vehicles: [{ type: "BP_Buggy" }] })[0].art, ["BP_Buggy", "Buggy"]);
  assert.ok(vehicles({ vehicles: [{ type: "BP_ContainerVehicle_C_1" }] })[0].art.includes("BP_ContainerVehicle"));
  // a lower-case prefix is dropped as well, and a readable type beats a blueprint name
  assert.equal(vehicleKind("bp_buggy"), "buggy");
  assert.equal(vehicleLabel({ name: "BP_Ornithopter_Scout", type: "Scout Ornithopter" }), "Scout Ornithopter");
  assert.equal(vehicleLabel({ name: "Container Vehicle", type: "Buggy" }), "Container Vehicle"); // a name somebody typed stays
  assert.equal(vehicleLabel({ name: "BP_ContainerVehicle", type: "Vehicle" }), "Carrier Ornithopter Cargo Container"); // the collector's stand-in type does not win
  const { attention } = await import("../js/attention.js");
  assert.match(attention({ vehicles: [{ name: "BP_ContainerVehicle", type: "BP_ContainerVehicle", condition_percent: 5 }] }).map((a) => a.text).join("|"), /^Carrier Ornithopter Cargo Container is in poor condition/);
});

test("skills are grouped by type and sorted, counting only a rank above zero as learned", () => {
  const s = skills({ specializations: { unspentSkillPoints: "3", skills: [
    { name: "Zed", type: "Passive", rank: 2, maxRank: 5 }, { name: "Alpha", type: "Ability", rank: 0, maxRank: 3 },
    { name: "Beta", type: "Ability", rank: 1, maxRank: 1 }, { name: "Loose", rank: null }, { name: "Spec", specialization: "Combat", rank: 1 },
  ] } });
  assert.deepEqual(s.groups.map((g) => [g.type, g.skills.map((k) => k.name)]), [["Ability", ["Alpha", "Beta"]], ["Combat", ["Spec"]], ["Other", ["Loose"]], ["Passive", ["Zed"]]]);
  assert.deepEqual([s.total, s.unknown, s.learned, s.unspent], [4, 1, 3, 3]); // a skill with no rank is neither learned nor unlearned
  assert.equal(s.groups[2].skills[0].rank, null);
});

test("tracks and unspent points, from either name the feeds use", () => {
  const t = tracks({ specializations: { unspentPoints: 4, tracks: [{ name: "Combat", level: 12, xp: 5, keystones: 4, keystoneTotal: 41 }, { name: "Sabotage" }] } });
  assert.equal(t.unspent, 4);
  assert.deepEqual(t.tracks[0], { name: "Combat", level: 12, xp: 5, keystones: 4, keystoneTotal: 41 });
  assert.deepEqual(t.tracks[1], { name: "Sabotage", level: null, xp: null, keystones: null, keystoneTotal: null });
  // one track without its numbers means no total, never a total that leaves it out as zero
  assert.deepEqual([t.top, t.atTop, t.keystones], [100, null, null]);
});

test("tracks at the top level and keystone totals are counted only when every track reports them", () => {
  const t = tracks({ specializations: { tracks: [
    { name: "A", level: 100, xp: 1, keystones: 41, keystoneTotal: 41 }, { name: "B", level: 99, xp: 1, keystones: 20, keystoneTotal: 41 }, { name: "C", level: 130, xp: 1, keystones: 1, keystoneTotal: 41 },
  ] } });
  assert.equal(t.atTop, 2); // a level above the top still counts as at the top
  assert.deepEqual(t.keystones, { have: 62, total: 123 });
  assert.equal(tracks({ specializations: { tracks: [] } }).atTop, 0);
});

test("a negative level, XP or keystone count is not reported, and so leaves no total", () => {
  const t = tracks({ specializations: { tracks: [{ name: "A", level: -5, xp: -1, keystones: -2, keystoneTotal: 41 }, { name: "B", level: 3, xp: 1, keystones: 1, keystoneTotal: 41 }] } });
  assert.deepEqual([t.tracks[0].level, t.tracks[0].xp, t.tracks[0].keystones, t.atTop, t.keystones], [null, null, null, null, null]);
});

test("a guild with member names only does not invent roles, levels or an offline status", () => {
  const ds = { id: "d1", feed: { server: { name: "S" }, player: { overview: { characterName: "Ann" }, guild: { name: "G", membershipCount: 2, members: [{ name: "Ann" }, { name: "Bo" }] } } } };
  const g = guilds([ds]).cards[0];
  assert.deepEqual(g.roles, []);
  assert.equal(g.online, null);
  assert.deepEqual(g.roster.map((m) => [m.name, m.role, m.status, m.level, m.you]), [["Ann", "Not reported", "Not reported", null, true], ["Bo", "Not reported", "Not reported", null, false]]);
});

import { landsraad } from "../js/landsraad.js";

test("landsraad: tiers and state come from your contribution; without it nothing is guessed or zero", () => {
  const tiers = [250, 500, 1000].map((threshold, i) => ({ threshold, amount: i + 1, item: "T6RangeFinder" }));
  const known = landsraad({ landsraad: { contributionsKnown: true, term: { number: "5", activeDecree: "Big_Decree" }, houses: [
    { name: "A", mine: 1200, tiers, winner: "Atreides" }, { name: "B", mine: 300, tiers }, { name: "C", mine: 0, tiers }] } });
  assert.deepEqual(known.houses.map((h) => [h.state, h.reached, h.next?.threshold ?? null]), [["Top tier", 3, null], ["In progress", 1, 500], ["Not started", 0, 250]]);
  assert.deepEqual([known.top, known.inProgress, known.notStarted, known.tiersReached, known.tiersTotal, known.contributed], [1, 1, 1, 4, 9, 1500]);
  assert.deepEqual(known.taken, [["Atreides", 1]]);
  assert.equal(known.open, 2);
  assert.equal(known.term.active, "Big Decree");
  assert.equal(known.houses[0].next, null);
  assert.equal(known.houses[1].tiers[0].item, "Precision Range Finder"); // the game's name (the catalog), not the id as words
  const unknown = landsraad({ landsraad: { contributionsKnown: false, houses: [{ name: "A", mine: 999, tiers }] } }); // a stray value is not trusted without the flag
  assert.deepEqual([unknown.houses[0].mine, unknown.houses[0].state, unknown.houses[0].reached, unknown.top, unknown.contributed], [null, null, null, null, null]);
  assert.equal(landsraad({}), null);
  assert.equal(landsraad({ landsraad: { houses: [] } }), null);
});

test("the card flags follow the same rules as the alert lines, and never read a missing figure as zero", () => {
  const [a, b, c] = bases({ bases: [
    { name: "A", generatorCount: 2, generatorRuntimeSeconds: 3600, waterContainers: [{ stored: 1, capacity: 10, percent: 10 }, { stored: 2, capacity: 10, percent: 20 }] },
    { name: "B", generatorCount: 2, generatorRuntimeSeconds: "", waterContainers: [{ stored: 9, capacity: 10, percent: 90 }, { stored: 1, capacity: 10, percent: 10 }] },
    { name: "C", generatorCount: 0, generatorRuntimeSeconds: 0 },
  ] });
  assert.deepEqual([a.lowPower, a.lowWater], [true, true]);
  assert.deepEqual([b.lowPower, b.lowWater], [false, false]); // no runtime reported; one full tank
  assert.deepEqual([c.lowPower, c.lowWater], [false, false]); // no generators, no tanks
  const [v] = vehicles({ vehicles: [{ name: "V", condition_percent: 10, fuel_percent: 14 }] });
  assert.deepEqual([v.poor, v.lowFuel], [true, true]);
});

test("a card and its alert line call a base or a vehicle by the same name", async () => {
  const { attention } = await import("../js/attention.js");
  const player = { bases: [{ name: "", generatorCount: 1, generatorRuntimeSeconds: 60 }], vehicles: [{ custom_name: "Hopper", type: "BP_Buggy", condition_percent: 5 }, { type: "BP_Sand_Bike2", fuel_percent: 1 }] };
  const text = attention(player).map((a) => a.text).join(" | ");
  assert.match(text, /Unnamed base has less than six hours/);
  assert.match(text, /Hopper is in poor condition/);
  assert.match(text, /Sand Bike2 is low on fuel/);
  assert.deepEqual([bases(player)[0].name, vehicles(player)[0].name, vehicles(player)[1].name], ["Unnamed base", "Hopper", "Sand Bike2"]);
});

test("a tank with no reported percent is not a low tank", () => {
  const [a] = bases({ bases: [{ name: "A", waterContainers: [{ stored: 1, capacity: 10, percent: null }, { stored: 1, capacity: 10, percent: "" }] }] });
  assert.equal(a.lowWater, false);
});

test("a school counts the skills with a rank, and adds rank points only when every skill gives both numbers", () => {
  const s = skills({ specializations: { skills: [
    { name: "A", type: "Ability", rank: 2, maxRank: 3 }, { name: "B", type: "Ability", rank: 0, maxRank: 3 },
    { name: "C", type: "Passive", rank: 1, maxRank: 5 }, { name: "D", type: "Passive" },
  ] } });
  const [ability, passive] = s.groups;
  assert.deepEqual([ability.known, ability.learned, ability.points], [2, 1, { have: 2, max: 6 }]);
  assert.deepEqual([passive.known, passive.learned, passive.points], [1, 1, null]); // one skill with no numbers: no total, not a total of the rest
});

test("a school with no ranks known has no counts, and one with ranks but none learned counts zero", () => {
  const s = skills({ specializations: { skills: [{ name: "A", type: "X" }, { name: "B", type: "Y", rank: 0, maxRank: 3 }] } });
  const [x, y] = s.groups;
  assert.deepEqual([x.known, x.learned, x.points], [0, 0, null]);
  assert.deepEqual([y.known, y.learned, y.points], [1, 0, { have: 0, max: 3 }]);
  assert.deepEqual(skills({ specializations: { skills: [] } }).groups, []);
});
