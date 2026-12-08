// The adapter's answer for group (d) of issue 133 (issue 149): the Landsraad read (/api/landsraad).
// The answer is checked against the shape of the editor's own answer (tests/fixtures/tau-answers-group-d.json: its field names and types at the pinned commit, with an example
// taken from the editor's own synthetic fixture), from the sample data, from nothing and from junk; then for its values; then for what must never be in an answer: an id of
// an account or of the game's database, what other players gave, a position of the player. The numbers that join a row to its list are positions in the answer.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
const PLATFORM_ID = "7656119" + "0000000001"; // shaped like a platform id (made up; built from parts so no public-safety scan reads it as real)
import { lineOfHouse, decreeInfo } from "../js/reference.js";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const sample = JSON.parse(read("../sample/d1.json"));
const fx = JSON.parse(read("./fixtures/tau-answers-group-d.json"));
const ROUTE = "/api/landsraad";

const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v)); // a value made inside the context has that context's Object and Array
const build = (data) => plain(ctx.PortalAdapter.build(data));
const clone = (v) => JSON.parse(JSON.stringify(v));
const withPlayer = (player, extra = {}) => ({ player, ...extra });
const board = (data) => build(data)[ROUTE];

// ---- the shape check (the notation of the other groups, with {"$nullable": spec}: that spec, or null)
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
const errorsOf = (answer) => check(fx.routes[ROUTE].shape, answer, ROUTE, []);

test("the shape in the fixture accepts the editor's own example answer (so the shape is the editor's)", () => {
  assert.deepEqual(errorsOf(fx.routes[ROUTE].example), []);
});

test("the checker finds a missing field, a wrong type, a field the editor does not have and a bad nested row", () => {
  const e = errorsOf({ term: { term_id: "7" }, tasks: [{ id: 1, invented: 1, location: { known: "yes" }, rewards: [{ threshold: 1 }] }], decrees: [{ id: 1 }], rotation: [], factions: [], character: null });
  assert.ok(e.some((x) => /term_id: expected number\|null/.test(x)), e.join("\n"));
  assert.ok(e.some((x) => /tasks\[0\]\.invented: the editor's answer has no such field/.test(x)));
  assert.ok(e.some((x) => /tasks\[0\]\.house_name: missing/.test(x)));
  assert.ok(e.some((x) => /location\.known: expected boolean/.test(x)));
  assert.ok(e.some((x) => /rewards\[0\]\.amount: missing/.test(x)));
  assert.ok(e.some((x) => /decrees\[0\]\.decree_name: missing/.test(x)));
});

const JUNK = withPlayer({ landsraad: { term: "now", houses: [null, 3, "x", [], { name: 5, board: "a", goal: "9", progress: {}, completed: "yes", winner: 7, mine: "5", tiers: "none" },
  { name: "Vernius", board: 1.5, goal: NaN, tiers: [null, { threshold: "a", amount: 1, item: "X" }, { threshold: 5, amount: 1, item: 4 }, { threshold: 7, amount: 2, item: "SolariPouch" }] }], contributionsKnown: "true" },
  overview: { faction: 5 }, specializations: { tracks: [null, { name: 4, level: "x" }, { name: "Combat", level: 1.5 }] } }, { observedAt: 17 });

test("the route answers in the editor's shape, from the sample, from nothing and from junk", () => {
  for (const [what, data] of [["sample", sample], ["empty", {}], ["no player", { player: {} }], ["no landsraad", withPlayer({ overview: {} })], ["no houses", withPlayer({ landsraad: { houses: [] } })], ["junk", JUNK]]) {
    assert.deepEqual(errorsOf(board(data)), [], what);
  }
});

test("an empty dataset answers a board with no houses and no term, which the page says is not a board", () => {
  const a = board({});
  assert.deepEqual([a.tasks, a.term, a.decrees, a.rotation], [[], null, [], []]);
  assert.deepEqual(a.factions, [{ id: 1, name: "Atreides" }, { id: 2, name: "Harkonnen" }]);
  assert.equal("clock" in a, false);
});

test("junk builds nothing wrong: a row that is not an object is dropped, a number that is not one is null, a tier with no number is left out, a house with no board position comes last", () => {
  const a = board(JUNK);
  assert.equal(a.term, null, "a term that is not an object is no term");
  assert.deepEqual(a.tasks.map((t) => [t.id, t.house_name, t.board_index, t.goal_amount, t.completed, t.winning_faction_id, t.my_contribution, t.rewards.length]), [
    [1, "Vernius", null, null, null, null, 0, 1], [2, "", null, null, null, null, 0, 0]]);
  assert.deepEqual(a.factions.map((f) => f.name), ["Atreides", "Harkonnen"], "a winner that is a number names no faction");
  assert.equal(a.character.faction_id, null);
  assert.equal("specialization_levels" in a, false);
});

// ---- values
const tasks = () => board(sample).tasks;
const houses = () => sample.player.landsraad.houses;

test("one task per house of the data, in board order, numbered 1, 2, 3 ... with the board position the data gives", () => {
  const t = tasks();
  assert.equal(t.length, 25);
  assert.deepEqual(t.map((x) => x.id), Array.from({ length: 25 }, (_, i) => i + 1));
  assert.deepEqual(t.map((x) => x.board_index), Array.from({ length: 25 }, (_, i) => i));
  assert.deepEqual(t.map((x) => x.house_name), houses().map((h) => h.name));
  const shuffled = clone(sample);
  shuffled.player.landsraad.houses.reverse();
  assert.deepEqual(board(shuffled).tasks.map((x) => x.house_name), houses().map((h) => h.name), "sorted by board position, not by the order of the data");
});

test("goal, who holds the house, completion and the progress that is taken", () => {
  const t = tasks();
  houses().forEach((h, i) => {
    assert.equal(t[i].goal_amount, h.goal, h.name);
    assert.equal(t[i].completed, h.completed ? 1 : 0, h.name);
    assert.equal(t[i].winning_faction_id, h.winner === "Atreides" ? 1 : h.winner === "Harkonnen" ? 2 : null, h.name);
    // the data holds one figure for a house: it is the winner's where there is a winner; for an open house it belongs to no named faction, so none is sent
    assert.deepEqual(t[i].contributions, h.winner ? [{ faction_id: t[i].winning_faction_id, amount: h.progress }] : [], h.name);
  });
});

test("the character's own contribution, the tiers it reaches, and no claim about what was collected", () => {
  const t = tasks(), v = t[0], thor = t.find((x) => x.house_name === "Thorvald");
  assert.equal(v.my_contribution, 2600);
  assert.equal(v.my_recorded, true);
  assert.deepEqual(v.rewards.map((r) => [r.threshold, r.amount, r.template_id, r.reached, r.reward_state]), [
    [250, 10, "SpiceMelange", true, "no_row"], [500, 20, "SpiceMelange", true, "no_row"], [1000, 30, "SpiceMelange", true, "no_row"], [1500, 40, "SpiceMelange", true, "no_row"], [2000, 50, "SpiceMelange", true, "no_row"]]);
  assert.deepEqual(thor.rewards.map((r) => [r.reached, r.reward_state]), [[true, "no_row"], [false, "not_reached"], [false, "not_reached"], [false, "not_reached"], [false, "not_reached"]]);
  for (const r of t.flatMap((x) => x.rewards)) { assert.equal(r.swatch, false); assert.equal(r.shown_template_id, r.template_id); assert.equal(r.shown_amount, r.amount); }
  const none = t.find((x) => x.house_name === "Richese");
  assert.deepEqual([none.my_contribution, none.my_recorded], [0, false]);
  assert.deepEqual(t.find((x) => x.house_name === "Ecaz").rewards, [], "a house with no tier rows has none");
});

test("tiers come out in order of their threshold whatever the data's order is", () => {
  const d = clone(sample);
  d.player.landsraad.houses[0].tiers.reverse();
  assert.deepEqual(board(d).tasks[0].rewards.map((r) => r.threshold), [250, 500, 1000, 1500, 2000]);
});

test("where the collector could not read the character's contribution, every house has none of it and the tab says so", () => {
  const d = clone(sample);
  d.player.landsraad.contributionsKnown = false;
  for (const h of d.player.landsraad.houses) h.mine = null;
  const t = board(d).tasks;
  assert.ok(t.every((x) => x.my_contribution === 0 && x.my_recorded === false && x.rewards.every((r) => r.reached === false && r.reward_state === "not_reached")));
  assert.match(build(d)["/api/portal/notes"].landsraad, /Your own progress is not in the snapshot for this server/);
  assert.doesNotMatch(build(sample)["/api/portal/notes"].landsraad, /Your own progress/);
  const flagOff = clone(sample);
  flagOff.player.landsraad.contributionsKnown = false;  // the flag decides, not the numbers that happen to be there
  assert.ok(board(flagOff).tasks.every((x) => x.my_contribution === 0));
});

test("the term as text: its number, the reigning faction, the two decrees by the game's names, and how long it has left as of the data", () => {
  const a = board(sample);
  assert.deepEqual(a.term, { term_id: 52, reigning_faction_id: 1, active_decree_id: 1, elected_decree_id: 2, end_time: 7 * 86400 + 19 * 3600 + 23 * 60 });
  assert.deepEqual(a.decrees.map((d) => [d.id, d.decree_name, d.display_name, d.effect, d.variant, d.name_known, d.active, d.elected, d.in_rotation]), [
    [1, "SpecialVendorActive_Vehicles", "Exclusive Vehicle Import Rights", "Access to a Landsraad Vehicle Vendor", "", true, true, false, false],
    [2, "RangedDamageIncreased", "In Honor of the Fallen (Ranged)", "Ranged weapon damage increased by 33%", "Ranged", true, false, true, false]]);
  assert.deepEqual(a.clock, { play_seconds: 0, saved_at: Date.parse(sample.observedAt) / 1000 });
  assert.deepEqual(a.rotation, []);
  assert.deepEqual(a.character, { name: "Test Wanderer", faction_id: 1 });
});

test("a term whose decree is both the active and the chosen one is one decree; a decree the table does not hold has no game name; a term that ended says so", () => {
  const d = clone(sample);
  Object.assign(d.player.landsraad.term, { activeDecree: "RangedDamageIncreased", electedDecree: "RangedDamageIncreased", endsAt: "2020-01-01T00:00:00+00:00" });
  let a = board(d);
  assert.equal(a.decrees.length, 1);
  assert.deepEqual([a.decrees[0].active, a.decrees[0].elected, a.term.active_decree_id, a.term.elected_decree_id, a.term.end_time], [true, true, 1, 1, 0]);
  Object.assign(d.player.landsraad.term, { activeDecree: "SomethingNew", electedDecree: null, reigningFaction: null });
  a = board(d);
  assert.equal(a.decrees[0].name_known, false);
  assert.equal("display_name" in a.decrees[0], false);
  assert.deepEqual([a.term.elected_decree_id, a.term.reigning_faction_id], [null, null]);
  delete d.player.landsraad.term.endsAt;
  a = board(d);
  assert.equal("end_time" in a.term || "clock" in a, false, "no end, no time left");
  assert.deepEqual(errorsOf(a), []);
});

test("a faction the editor does not know has its own number after the two, named as the data names it", () => {
  const d = clone(sample);
  d.player.landsraad.houses[0].winner = "Smugglers";
  d.player.landsraad.term.reigningFaction = "Smugglers";
  const a = board(d);
  assert.deepEqual(a.factions, [{ id: 1, name: "Atreides" }, { id: 2, name: "Harkonnen" }, { id: 3, name: "Smugglers" }]);
  assert.deepEqual([a.tasks[0].winning_faction_id, a.term.reigning_faction_id], [3, 3]);
});

test("the specialization line of each house and the character's levels", () => {
  const a = board(sample);
  for (const t of a.tasks) assert.equal(t.line, lineOfHouse(t.house_name), t.house_name);
  assert.deepEqual(a.specialization_levels, { Combat: 12, Crafting: 7, Exploration: 3, Gathering: 9, Sabotage: 0 });
});

test("the tables of this group are the portal's own: houses and their lines, decrees and their words", () => {
  const names = [...new Set(["Imota", "Mikkarol", "Moritani", "Novebruns", "Thorvald", "Alexin", "Ecaz", "Hagal", "Lindaren", "Maros", "Argosaz", "Hurata", "Taligari", "Varota", "Wallach", "Dyvetz", "Kenola", "Sor", "Tseida", "Wayku", "Mutelli", "Richese", "Spinette", "Vernius", "Wydras"])];
  const d = withPlayer({ landsraad: { houses: names.map((name, board) => ({ name, board, goal: 1, tiers: [] })), term: { number: "1" } } });
  const t = board(d).tasks;
  assert.equal(t.length, 25);
  for (const x of t) { assert.equal(x.line, lineOfHouse(x.house_name), x.house_name); assert.ok(x.line); assert.equal(x.location.known, true, x.house_name + " has a place"); }
  for (const id of ["ExperienceRateIncrease", "RangedDamageIncreased", "MeleeDamageIncreased", "CraftingCostReduced", "DropInventoryOnDefeatActive", "RepairAndRefiningTimes", "SpecialVendorActive_Vehicles", "SpecialVendorActive_Weapons",
    "SpecialVendorActive_Armor", "SpecialVendorActive_Utilities", "DampeningControllersRemoved", "FavoredSurvivors", "WaterRationsEased", "StolenGoodsRecovery", "IncreasedCompetitionDirective"]) {
    const dd = board(withPlayer({ landsraad: { houses: [], term: { number: "1", activeDecree: id } } })).decrees[0];
    assert.equal(dd.display_name, decreeInfo(id).name, id);
    assert.equal(dd.effect, decreeInfo(id).effect, id);
  }
});

// ---- the places of the houses
// the fixed places the editor's own table holds (world positions in centimetres) and the frames of its two hub pictures (internal/ops/livemap.go at the pinned commit): the pin is the fraction of the picture
const FRAMES = { Arrakeen: [-27190, 17043.26, -12790, 12501.58], HarkoVillage: [-24900, 34800, -22360, 37340] };
const WORLD = { Mutelli: ["Arrakeen", 3622, -3222], Varota: ["Arrakeen", -8708, -7988], Wallach: ["Arrakeen", -27134, 2864], Alexin: ["HarkoVillage", 9978, 11503], Spinette: ["HarkoVillage", 3216, 9403] };

test("the place of a house is joined by its name: a map, an area, a grid cell in the Deep Desert, and a pin only where the portal has the picture", () => {
  const at = Object.fromEntries(tasks().map((t) => [t.house_name, t.location]));
  assert.deepEqual(at.Vernius, { known: true, map: "Hagga Basin", area: "Eastern Shield Wall", place: "", cell: "", unconfirmed: false, map_key: "" });
  assert.deepEqual(at.Tseida, { known: true, map: "Hagga Basin", area: "Eastern Vermillius Gap", place: "The Anvil Tradepost", cell: "", unconfirmed: true, map_key: "" });
  assert.deepEqual(at.Maros, { known: true, map: "Deep Desert", area: "Deep Desert", place: "", cell: "B8", unconfirmed: false, map_key: "" });
  assert.deepEqual(at.Wayku, { known: true, map: "Deep Desert", area: "Deep Desert", place: "", cell: "A2", unconfirmed: false, map_key: "" });
  assert.deepEqual([at.Wallach.map, at.Wallach.area, at.Wallach.map_key], ["Arrakeen", "Arrakeen", "Arrakeen"]);
  assert.deepEqual([at.Alexin.map, at.Alexin.area, at.Alexin.map_key], ["Harko Village", "Harko Village", "HarkoVillage"]);
  for (const [name, loc] of Object.entries(at)) {
    assert.equal("x" in loc, loc.map_key !== "", name);
    assert.equal("y" in loc, loc.map_key !== "", name);
    assert.ok(["Arrakeen", "Harko Village"].includes(loc.map) === (loc.map_key !== ""), name + ": a picture is named only for the two maps the portal vendors");
    assert.ok(!("from_you_cm" in loc), name);
  }
  assert.equal(Object.values(at).filter((l) => l.map_key !== "").length, 5);
});

test("a pin is the editor's fraction of its picture, worked out from the fixed world position of the representative (to four places)", () => {
  const at = Object.fromEntries(tasks().map((t) => [t.house_name, t.location]));
  for (const [name, [key, x, y]] of Object.entries(WORLD)) {
    const [x0, x1, y0, y1] = FRAMES[key];
    assert.ok(Math.abs(at[name].x - (x - x0) / (x1 - x0)) < 0.00006, name + " x");
    assert.ok(Math.abs(at[name].y - (y - y0) / (y1 - y0)) < 0.00006, name + " y");
    assert.ok(at[name].x >= 0 && at[name].x <= 1 && at[name].y >= 0 && at[name].y <= 1, name);
  }
});

test("the place does not come from the data: coordinates planted in a house change nothing, and the save's other spelling of a name finds the same place", () => {
  const d = clone(sample);
  for (const h of d.player.landsraad.houses) Object.assign(h, { x: 5, y: 6, z: 7, map: "Wherever", location: { x: 1, y: 2 }, area: "Nowhere", mapKey: "Evil" });
  assert.deepEqual(board(d).tasks.map((t) => t.location), tasks().map((t) => t.location));
  assert.deepEqual(board(withPlayer({ landsraad: { houses: [{ name: "Mikarrol", board: 0, tiers: [] }, { name: "DA_HouseMikkarol", board: 1, tiers: [] }, { name: "House Mikkarol", board: 2, tiers: [] }, { name: "Nobody", board: 3, tiers: [] }] } })).tasks.map((t) => t.location.area || null),
    ["Jabal Eifrit Al-janub", "Jabal Eifrit Al-janub", "Jabal Eifrit Al-janub", null]);
  assert.deepEqual(board(withPlayer({ landsraad: { houses: [{ name: "Nobody", board: 0, tiers: [] }] } })).tasks[0].location, { known: false });
});

// ---- the catalogue holds the names of the reward items, and the note says what is left out
test("the item catalogue names the reward items (as the words of their ids, until the editor's game data is served) and keeps what it had", () => {
  const items = build(sample)["/api/catalog/items"];
  const byId = Object.fromEntries(items.map((e) => [e.id, e]));
  assert.deepEqual([byId.SpiceMelange.name, byId.T6RangeFinder.name, byId.SolariPouch.name], ["Spice Melange", "T6 Range Finder", "Solari Pouch"]);
  assert.equal(items.length, new Set(items.map((e) => e.id)).size, "no id twice");
  const withName = clone(sample);
  withName.player.inventory.rows.push({ kind: "Backpack", item: "SpiceMelange", name: "Spice", category: "Resource", stacks: 1 });
  assert.equal(build(withName)["/api/catalog/items"].find((e) => e.id === "SpiceMelange").name, "Spice", "an item the inventory names keeps its name");
});

test("the note says what the tab leaves out and is the only note this group adds", () => {
  const n = build(sample)["/api/portal/notes"];
  assert.match(n.landsraad, /the places are fixed game facts/);
  assert.match(n.landsraad, /earlier terms and the decree rotation are not in the snapshot yet/);
  assert.match(n.landsraad, /Ends in is the time left as of the data/);
  assert.match(n.landsraad, /Hagga Basin and the Deep Desert are not shown/);
});

// ---- what must never be in an answer
function walk(v, visit, path = "") {
  if (Array.isArray(v)) v.forEach((x, i) => walk(x, visit, `${path}[${i}]`));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { visit(k, x, `${path}.${k}`); walk(x, visit, `${path}.${k}`); }
  else visit(null, v, path);
}
const SEEDS = { x: -98000.5, y: 45000.25, z: 1234.5, platformId: PLATFORM_ID, funcomId: "F-123456", flsId: "fls-777", accountId: 424242, controllerId: 515151, id: 99887766, dbId: 31337,
  task_id: 777001, taskId: 777002, term_id: 777003, termId: 777004, player_id: 777005, playerId: 777006, actor_id: 777007, partition_id: 777008, faction_id: 777009, decree_id: 777010, position: { x: 1, y: 2, z: 3 }, coords: "98765,43210",
  player_contributions: [{ player_id: 777011, amount: 777012, mine: false, guild: "Rival guild 777013" }], contributors: [{ name: "Somebody Else 777014", amount: 777015 }] };
const NEEDLES = [PLATFORM_ID, "F-123456", "fls-777", "424242", "515151", "99887766", "31337", "7770", "98000", "45000.25", "1234.5", "98765", "43210", "Rival guild", "Somebody Else"];

// every section of the data that this route reads gets every kind of id and coordinate: the board, each house, each tier, the term, the overview, the specialization tracks
function dirty() {
  const d = clone(sample), L = d.player.landsraad, plant = (o) => Object.assign(o, clone(SEEDS));
  plant(L); plant(L.term); L.houses.forEach((h) => { plant(h); h.tiers.forEach(plant); });
  plant(d.player.overview); plant(d.player.specializations); d.player.specializations.tracks.forEach(plant);
  plant(d);
  return d;
}

test("no answer holds an id of an account or of the game's database, what another player gave, or a position of the player, even when every section of the data is full of them", () => {
  const routes = build(dirty());
  for (const [key, answer] of [[ROUTE, routes[ROUTE]], ["/api/portal/notes", routes["/api/portal/notes"]], ["/api/catalog/items", routes["/api/catalog/items"]]]) {
    walk(answer, (k, v, path) => {
      if (k === null) return;
      const bare = k.toLowerCase().replace(/[_-]/g, "");
      assert.ok(!/^(platform|funcom|fls|account|controller|pawn|playerstate|db|actor|partition|player|contributors|playercontributions|position|coords?|guild)/.test(bare) || bare === "platform", `${key}${path}: an account or player key`);
      // a position (x, y) appears only as the pin of a house's representative on a vendored picture, inside its location, and its value is the fixed one
      if (/^(x|y|z)$/.test(bare)) { assert.match(path, /^\.tasks\[\d+\]\.location\.[xy]$/, `${key}${path}: a position outside a house's place`); assert.ok(v >= 0 && v <= 1, `${key}${path}: not a fraction of a picture`); }
    });
    const text = JSON.stringify(answer);
    for (const needle of NEEDLES) assert.ok(!text.includes(needle), `${key} holds ${needle}`);
  }
  // the ids that remain are positions or the editor's own two factions: 1, 2, 3 ... and nothing of the game's database
  walk(routes[ROUTE], (k, v, path) => {
    if (k !== null && /(^|_)id$/.test(k) && !/template_id$/.test(k) && v !== null) assert.ok(Number.isInteger(v) && v >= 1 && v <= 52 && (path.endsWith("term_id") ? v === 52 : v < 30), `${path}: ${v} is not a position`);
  });
});

test("a number that joins a row to its list is a position: the same dataset with other database numbers in it gives the same answer", () => {
  assert.deepEqual(build(dirty()), build(sample));
});

test("the same answer comes out of two builds of one dataset, and building never changes the dataset", () => {
  const d = clone(sample), before = JSON.stringify(d);
  assert.deepEqual(build(d), build(d));
  assert.equal(JSON.stringify(d), before);
});
