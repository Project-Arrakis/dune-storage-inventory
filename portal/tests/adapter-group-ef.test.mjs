// The adapter's answers for groups (e) and (f) of issue 133: the routes the page asks for that would otherwise be the stand-in's empty default (the Customizations tab and the Help
// tab), the skills' tags taken from the editor's own picture table, and the item names of the containers and vehicle holds. Each answer is checked against the shape of the editor's own
// answer (tests/fixtures/tau-answers-group-ef.json), from the sample data, from nothing and from a dataset that is not what it should be; then for its values; then for what must never
// be in an answer (an id of an account or of the game's database, a coordinate).
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const sample = JSON.parse(read("../sample/d1.json"));
const fx = JSON.parse(read("./fixtures/tau-answers-group-ef.json"));
const picMap = JSON.parse(read("../vendor/tau/skill-pictures/map.json"));

const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v));
const build = (data, extras) => plain(ctx.PortalAdapter.build(data, extras));
const CU = "/api/player/customizations", HELP = "/api/help", SKILLS = "/api/player/skills", CAT = "/api/catalog/items";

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
const errorsOf = (path, answer) => check(fx.routes[path].shape, answer, path, []);

const JUNK = { player: { customizations: { rows: [null, 3, "x", { item: 5 }, { status: "Unlocked" }, { item: "A", name: "A", group: 7, status: "Owned" }, { item: "B", name: "Bee", group: "Set", status: "Unlocked" },
  { item: "B", name: "Bee again", group: "Set", status: "Pending" }], groups: [null, { name: 4, total: "9" }, { name: "Set", total: -1 }] } } };
const DATASETS = { sample, "no data": {}, "no player": { player: {} }, "no customizations": { player: { customizations: null } }, "customizations not a record": { player: { customizations: [1] } }, junk: JUNK };

test("the shapes in the fixture accept the editor's example answers, and the checker finds a wrong one", () => {
  for (const path of [CU, HELP]) assert.deepEqual(errorsOf(path, fx.routes[path].example), [], path);
  const e = errorsOf(CU, { rows: [{ id: 1, unlockable: true }], groups: [], libraryAvailable: "yes" });
  assert.ok(e.some((x) => /id: expected string/.test(x)) && e.some((x) => /unlockable: the editor's answer has no such field/.test(x)) && e.some((x) => /libraryCount: missing/.test(x)));
});

test("both routes answer in the editor's shape from the sample, from nothing and from a dataset that is not what it should be", () => {
  for (const [what, data] of Object.entries(DATASETS)) {
    const routes = build(data);
    for (const path of [CU, HELP]) { assert.ok(path in routes, `${what}: ${path}`); assert.deepEqual(errorsOf(path, routes[path]), [], `${what}: ${path}`); }
  }
});

test("customizations: one row per cosmetic the character has, in sets; the set counts are the whole set; pending is 'in inventory', never 'unlocked'", () => {
  const a = build(sample)[CU], src = sample.player.customizations;
  assert.equal(a.libraryAvailable, true);
  assert.equal(a.libraryCount, 2);
  assert.deepEqual(a.rows.map((r) => [r.id, r.name, r.group, r.groupId, r.unlocked, r.inInventory]), [
    ["Customization_AtreidesBannerRed", "Atreides Red Banner", "Atreides", "atreides", true, false],
    ["Customization_DuneManHelmetGrey", "Dune Man Grey Helmet", "Dune Man", "dune-man", false, true],
    ["Customization_SmugglerDyeSand", "Smuggler Sand Dye", "Smuggler", "smuggler", true, false]]);
  assert.deepEqual(a.groups, src.groups.map((g) => ({ id: g.name.toLowerCase().replace(/ /g, "-"), name: g.name, count: g.total, requirement: "" })).sort((x, y) => (x.name < y.name ? -1 : 1)));
  assert.ok(a.rows.every((r) => r.learned === false && r.inCatalog === false && !("unlockable" in r) && !("entitlement" in r)), "nothing can be unlocked or given here");
  assert.ok(a.rows.every((r) => a.groups.some((g) => g.id === r.groupId)), "every row's set is a set of the answer");
});

test("customizations: no record means no library (the page says so), a record with no rows is a library with nothing in it", () => {
  const none = build({ player: {} })[CU];
  assert.deepEqual(none, { rows: [], groups: [], libraryAvailable: false, libraryCount: 0 });
  const empty = build({ player: { customizations: { total: 5, rows: [], groups: [{ name: "Atreides", total: 5, unlocked: 0 }] } } })[CU];
  assert.equal(empty.libraryAvailable, true);
  assert.deepEqual([empty.rows.length, empty.libraryCount, empty.groups.map((g) => [g.name, g.count])], [0, 0, [["Atreides", 5]]]);
});

test("customizations: a row that is not a cosmetic of the character is dropped, a repeated id is listed once, a set the groups lack is added, a count is never below the rows", () => {
  const a = build(JUNK)[CU];
  assert.deepEqual(a.rows.map((r) => [r.id, r.group, r.unlocked]), [["B", "Set", true]]);
  assert.deepEqual(a.groups.map((g) => [g.id, g.count]), [["set", 1]], "a negative or missing total is no total; the rows give at least one");
  const b = build({ player: { customizations: { rows: [{ item: "X", name: "X", group: "Odd One!", status: "Pending" }], groups: [{ name: "Set", total: 3 }, { name: "Set", total: 2 }] } } })[CU];
  assert.deepEqual(b.groups.map((g) => [g.id, g.count]), [["odd-one", 1], ["set", 5]]);
});

test("help: one page about the portal, in the page's own format, with no link and nothing that is not about the portal", () => {
  const h = build(sample)[HELP];
  assert.equal(h.pages.length, 1);
  assert.deepEqual([h.pages[0].id, h.pages[0].file], ["index", "index.md"]);
  assert.ok(/read-only/i.test(h.pages[0].body) && h.pages[0].body.startsWith("# "));
  assert.ok(!/https?:|\]\(|<|\\|[A-Z]:\//.test(h.pages[0].body), "no link, no markup, no path");
  assert.ok(!("repo" in h), "no repository link: the page draws one only for the editor's own repository");
});

test("the answers for the two routes hold no number that could be an account or a database id, and no coordinate", () => {
  const routes = build(sample);
  for (const path of [CU, HELP]) assert.ok(!/\d{6,}|"x"|"y"|"z"|coord/i.test(JSON.stringify(routes[path])), path);
  assert.ok(!/\d{6,}/.test(routes["/api/portal/notes"].customizations));
});

// ---- the notes
test("the notes: the Customizations tab says what it leaves out, whether the data has a library or not", () => {
  const n = build(sample)["/api/portal/notes"].customizations;
  assert.match(n, /Only the cosmetics this character has unlocked or has waiting are listed \(3\)/);
  assert.match(n, /Not owned view is empty/);
  const none = build({ player: {} })["/api/portal/notes"].customizations;
  assert.match(none, /no customization record/);
  const cut = build({ player: { customizations: { truncated: true, rows: [{ item: "X", status: "Unlocked" }] } } })["/api/portal/notes"].customizations;
  assert.match(cut, /cut short/);
});

// ---- the skills' tags from the picture table
const IDS = Object.keys(picMap.skills);
test("skill tags: a skill the data gives by name and type gets the one id of the picture table whose words and kind are the same", () => {
  const rows = build(sample, { skillIds: IDS })[SKILLS].modules, src = sample.player.specializations.skills;
  const tagged = rows.filter((m) => m.id.startsWith("Skills."));
  assert.ok(tagged.length > 0, "the sample's skills are real game skills: some are found");
  assert.equal(rows.find((m) => m.name === "Assault Seeker").id, "Skills.Ability.AssaultSeeker");
  for (const m of tagged) assert.ok(Object.hasOwn(picMap.skills, m.id), m.id);
  assert.equal(new Set(rows.map((m) => m.id)).size, rows.length, "every id is its own");
  assert.equal(rows.length, src.length);
});

test("skill tags: no table, a table of nothing, a bad table, a mismatch of type, an id two names fit or two skills fit: all leave the position id", () => {
  const one = { player: { specializations: { skills: [{ name: "Assault Seeker", type: "Ability", rank: 1, maxRank: 3, school: "Trooper" }] } } };
  for (const extras of [undefined, {}, { skillIds: [] }, { skillIds: "Skills.Ability.AssaultSeeker" }, { skillIds: [null, 5, "Skills.Ability.AssaultSeeker<x>", "Skills."] }, { skillIds: ["Skills.Passive.AssaultSeeker"] }, { skillIds: ["Skills.Ability.AssaultSeeker", "Skills.Ability.Assault_Seeker"] }])
    assert.equal(build(one, extras)[SKILLS].modules[0].id, "skill-1", JSON.stringify(extras));
  assert.equal(build(one, { skillIds: ["Skills.Ability.AssaultSeeker"] })[SKILLS].modules[0].id, "Skills.Ability.AssaultSeeker");
  const two = { player: { specializations: { skills: [{ name: "Assault Seeker", type: "Ability", rank: 1, maxRank: 3, school: "Trooper" }, { name: "assault  seeker", type: "ability", rank: 1, maxRank: 3, school: "Mentat" }] } } };
  assert.deepEqual(build(two, { skillIds: ["Skills.Ability.AssaultSeeker"] })[SKILLS].modules.map((m) => m.id), ["skill-1", "skill-2"], "two skills for one id: neither takes it");
});

test("skill tags: a tag the data itself carries is kept, and the notes say how many skills have no picture", () => {
  const d = { player: { specializations: { skills: [{ name: "A", module: "Skills.Perk.BodyShots", rank: 1, maxRank: 2, school: "Trooper" }, { name: "Unknown skill", type: "Ability", rank: 1, maxRank: 2, school: "Trooper" }] } } };
  const a = build(d, { skillIds: IDS });
  assert.equal(a[SKILLS].modules[0].id, "Skills.Perk.BodyShots");
  assert.match(a["/api/portal/notes"].skills, /A skill has no picture: the portal could not tell which of the game's skills it is/);
  assert.doesNotMatch(build(sample, { skillIds: IDS })["/api/portal/notes"].skills, /module tag/);
});

// ---- the item names
test("item catalogue: an item of a base container or a vehicle hold is named by the words of its id; the inventory's own name wins; an id is listed once", () => {
  const items = build(sample)[CAT], by = Object.fromEntries(items.map((i) => [i.id, i.name]));
  assert.equal(by.SpiceMelange, "Spice Melange");
  assert.equal(by.LiteralWaterBottle, "Literal Water Bottle");
  assert.equal(new Set(items.map((i) => i.id)).size, items.length);
  const d = { player: { inventory: { rows: [{ item: "IronIngot", name: "Plasteel Ingot", kind: "Backpack" }] }, vehicles: [{ type: "Buggy", cargo: { items: [{ item: "IronIngot" }, { item: "BP_CopperOre_C" }, { item: "" }, { item: 5 }, { item: "x".repeat(200) }, null] } }],
    storage: { bases: [{ name: "B", containers: [{ name: "C", items: [{ item: "CopperOre" }, { item: "SandBike_Engine2" }] }] }] } } };
  const m = Object.fromEntries(build(d)[CAT].map((i) => [i.id, i.name]));
  assert.deepEqual(m, { IronIngot: "Plasteel Ingot", BP_CopperOre_C: "Copper Ore", CopperOre: "Copper Ore", SandBike_Engine2: "Sand Bike Engine 2" });
});

test("the routes: the two new ones are in the answer, the page's header and start-up routes are all there, and the chrome says read-only", () => {
  const routes = build(sample);
  for (const path of [CU, HELP, "/api/save/state", "/api/autopass/launch", "/api/about", "/api/portal/notes"]) assert.ok(path in routes, path);
  assert.equal(routes["/api/save/state"].readOnly, "", "the editor's read-only banner is not shown in the portal");
  assert.equal(routes["/api/save/state"].saveBlocked, false);
  assert.equal(routes["/api/autopass/launch"].running, false);
  assert.equal(routes["/api/about"].label, "Read-only");
  assert.equal(build({})["/api/about"].channel, "hosted");
});
