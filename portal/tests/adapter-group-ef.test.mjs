// The adapter's answers for groups (e) and (f) of issue 133: the route the page asks for that would otherwise be the stand-in's empty default (the Help
// tab; the Customizations tab is dropped from the page, issue 206), the skills' tags taken from the editor's own picture table, and the item names of the containers and vehicle holds. Each answer is checked against the shape of the editor's own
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
const HELP = "/api/help", SKILLS = "/api/player/skills", CAT = "/api/catalog/items";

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

const DATASETS = { sample, "no data": {}, "no player": { player: {} }, "no specializations": { player: { specializations: null } } };

test("the shape in the fixture accepts the editor's example answer, and the checker finds a wrong one", () => {
  assert.deepEqual(errorsOf(HELP, fx.routes[HELP].example), [], HELP);
  const e = errorsOf(HELP, { pages: [{ id: 1, unlisted: true }] });
  assert.ok(e.some((x) => /id: expected string/.test(x)) && e.some((x) => /unlisted: the editor's answer has no such field/.test(x)) && e.some((x) => /title: missing/.test(x)));
});

test("the Help route answers in the editor's shape from the sample, from nothing and from a dataset that is not what it should be", () => {
  for (const [what, data] of Object.entries(DATASETS)) {
    const routes = build(data);
    assert.ok(HELP in routes, what);
    assert.deepEqual(errorsOf(HELP, routes[HELP]), [], what);
  }
});

test("help: one page about the portal, in the page's own format, with no link and nothing that is not about the portal", () => {
  const h = build(sample)[HELP];
  assert.equal(h.pages.length, 1);
  assert.deepEqual([h.pages[0].id, h.pages[0].file], ["index", "index.md"]);
  assert.ok(/read-only/i.test(h.pages[0].body) && h.pages[0].body.startsWith("# "));
  assert.ok(!/https?:|\]\(|<|\|[A-Z]:\//.test(h.pages[0].body), "no link, no markup, no path");
  assert.ok(!("repo" in h), "no repository link: the page draws one only for the editor's own repository");
  assert.ok(!/building sets|journey|customization/i.test(h.pages[0].body), "the page names no tab the portal does not have (issue 206)");
});

test("the Help answer holds no number that could be an account or a database id, and no coordinate", () => {
  assert.ok(!/\d{6,}|"x"|"y"|"z"|coord/i.test(JSON.stringify(build(sample)[HELP])));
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

test("skill tags (issue 205): the console's word for a type finds the game's kind (Technique is Perk, Spice effect is Spice, Passive is Attribute or Science), punctuation in a name does not matter, a different family still does", () => {
  const ids = ["Skills.Perk.BodyShots", "Skills.Spice.SpiceVision", "Skills.Attribute.IronGrip", "Skills.Ability.PranaBinduStrikes", "Skills.Ability.Blindspot"];
  const row = (name, type) => ({ name, type, rank: 1, maxRank: 2, school: "Trooper" });
  const at = (rows) => build({ player: { specializations: { skills: rows } } }, { skillIds: ids })[SKILLS].modules.map((m) => m.id);
  assert.deepEqual(at([row("Body Shots", "Technique"), row("Spice Vision", "Spice effect"), row("Iron Grip", "Passive"), row("Prana-Bindu Strikes", "Ability")]),
    ["Skills.Perk.BodyShots", "Skills.Spice.SpiceVision", "Skills.Attribute.IronGrip", "Skills.Ability.PranaBinduStrikes"]);
  assert.deepEqual(at([row("Body Shots", "Ability"), row("Blindspot", "Technique"), row("Blindspot", "")]), ["skill-1", "skill-2", "skill-3"], "a name under another family, or under no type, is not guessed");
  assert.deepEqual(at([row("Body Shots", "Perk"), row("body  shots", "technique")]), ["skill-1", "skill-2"], "two skills for one id: neither takes it");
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

test("the routes: Help is in the answer, the page's header and start-up routes are all there, and the chrome says read-only", () => {
  const routes = build(sample);
  for (const path of [HELP, "/api/save/state", "/api/autopass/launch", "/api/about", "/api/portal/notes"]) assert.ok(path in routes, path);
  assert.equal(routes["/api/save/state"].readOnly, "", "the editor's read-only banner is not shown in the portal");
  assert.equal(routes["/api/save/state"].saveBlocked, false);
  assert.equal(routes["/api/autopass/launch"].running, false);
  assert.equal(routes["/api/about"].label, "Read-only");
  assert.equal(build({})["/api/about"].channel, "hosted");
});

// Issue 336: a hosted player reads the notes above the tabs and the Help page; they never speak of the editor or of a save (the portal reads a snapshot).
test("the notes and the Help page say nothing of an editor or a save", () => {
  const IDS = Object.keys(picMap.skills).slice(0, 50);
  for (const extras of [undefined, { skillIds: IDS }]) {
    const routes = build(sample, extras);
    const said = JSON.stringify([routes["/api/portal/notes"], routes[HELP]]);
    assert.ok(!/\b(editor|saves?)\b|the editor's/i.test(said), `a word a hosted player should not see: ${said.match(/.{30}\b(editor|saves?)\b.{30}/i)}`);
  }
});
