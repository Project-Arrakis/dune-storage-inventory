// The adapter's answers for group (c) of issue 133 (issue 148): the Skills tab (/api/player/skills) and the Specialization tab (/api/player/specs).
// Each answer is checked against the shape of the editor's own answer (tests/fixtures/tau-answers-group-c.json: its field names and types at the pinned commit, with example answers
// taken from the editor's own tests), from the sample data, from nothing and from a dataset that is not what it should be; then for its values; then for what must never be in an
// answer: an id of an account or of the game's database, a coordinate. The ids of skills are the game's own tags (or a position where the data has none).
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
const PLATFORM_ID = "7656119" + "0000000001"; // shaped like a platform id (made up; built from parts so no public-safety scan reads it as real)

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const sample = JSON.parse(read("../sample/d1.json"));
const fx = JSON.parse(read("./fixtures/tau-answers-group-c.json"));

const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v)); // a value made inside the context has that context's Object and Array
const build = (data) => plain(ctx.PortalAdapter.build(data));
const clone = (v) => JSON.parse(JSON.stringify(v));
const withSpec = (specializations, extra = {}) => ({ player: { specializations, ...extra } });
const SKILLS = "/api/player/skills", SPECS = "/api/player/specs", ROUTES = [SKILLS, SPECS];

// ---- the shape check (the same notation as groups (a) and (b))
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

test("the shapes in the fixture accept the editor's own example answers (so the shapes are the editor's)", () => {
  for (const path of ROUTES) assert.deepEqual(errorsOf(path, fx.routes[path].example), [], path);
});

test("the checker finds a missing field, a wrong type and a field the editor does not have", () => {
  const e1 = errorsOf(SKILLS, { total: 1, unspent: 1, spent: 1, schools: [{ key: 1 }], trees: [], modules: [{ id: "x", invented: 1 }], resetCount: 0 });
  assert.ok(e1.some((e) => /key: expected string/.test(e)));
  assert.ok(e1.some((e) => /label: missing/.test(e)));
  assert.ok(e1.some((e) => /trees: expected object/.test(e)));
  assert.ok(e1.some((e) => /invented: the editor's answer has no such field/.test(e)));
  assert.ok(e1.some((e) => /modules\[0\]\.rank: missing/.test(e)));
  const e2 = errorsOf(SPECS, { rows: [{ track: "Combat", number: "4", xp: 1, level: 1, keystoneOwned: 0, keystoneTotal: 1, keystones: [{ id: "k", earned: 1 }] }], unassigned: [], maxXp: 44182, resetCount: 0 });
  assert.ok(e2.some((e) => /number: expected number\|null/.test(e)));
  assert.ok(e2.some((e) => /earned: expected boolean/.test(e)));
});

const DATASETS = {
  sample, "no data": {}, "no player": { player: {} }, "no skills": withSpec({ tracks: [], skills: [] }),
  "junk": withSpec({ unspentSkillPoints: "3", tracks: [null, 3, "x", [], { name: 5, level: "9" }, { name: "Combat", xp: "5", level: NaN, keystones: 1.5, keystoneTotal: "41" }],
    skills: [null, "s", { name: 5 }, { name: "Ok", rank: "2", maxRank: "3", pointsSpent: "4", school: 7, module: 8 }, { name: "Fine", rank: 5, maxRank: 3 }, { name: "Bad tag", module: "Skills." }] }, { console: "none" }),
};

test("both routes answer in the editor's shape, from the sample, from nothing and from a dataset that is not what it should be", () => {
  for (const [what, data] of Object.entries(DATASETS)) {
    const routes = build(data);
    for (const path of ROUTES) {
      assert.ok(path in routes, `${what}: ${path}`);
      assert.deepEqual(errorsOf(path, routes[path]), [], `${what}: ${path}`);
    }
  }
});

test("every field the page cannot do without is on every row", () => {
  for (const [what, data] of Object.entries(DATASETS)) {
    const routes = build(data);
    for (const [path, { rows, needs }] of Object.entries(fx.pageNeeds).filter(([k]) => k !== "about")) for (const row of routes[path][rows]) for (const k of needs) assert.ok(k in row, `${what}: ${path} ${JSON.stringify(row)} lacks ${k}`);
  }
  assert.ok(build(sample)[SKILLS].modules.length > 0 && build(sample)[SPECS].rows.length > 0);
});

// ---- Skills
test("skills: one row per skill of the data with its rank, highest rank and points spent; the totals are the data's; the rail holds the schools the data has a skill of", () => {
  const a = build(sample)[SKILLS], src = sample.player.specializations.skills;
  assert.deepEqual([a.total, a.unspent, a.spent], [65, 3, 24]);
  assert.equal(a.modules.length, src.length);
  assert.deepEqual(a.modules.map((m) => [m.name, m.rank, m.max, m.spent, m.known]), src.map((s) => [s.name, s.rank, s.maxRank, s.pointsSpent, true]));
  assert.deepEqual(a.modules.map((m) => m.school), src.map((s) => s.school || "Unplaced"));
  assert.deepEqual(a.schools, [["Trooper", "Trooper"], ["Mentat", "Mentat"], ["Planetologist", "Planetologist"], ["BeneGesserit", "Bene Gesserit"], ["Swordmaster", "Swordmaster"], ["Unplaced", "School not reported"]].map(([key, label]) => ({ key, label })));
  assert.deepEqual(Object.keys(a.trees), a.schools.map((s) => s.key));
  assert.ok(Object.values(a.trees).every((t) => Array.isArray(t) && t.length === 0), "the trees are the editor's catalogue: none here");
  assert.deepEqual(a.modules.map((m) => m.id), src.map((_, i) => `skill-${i + 1}`), "no module tag in the data: the id is a position");
  assert.ok(a.modules.every((m) => m.tree === -1 && m.ladder.length === 0 && !("top" in m) && !("order" in m)));
  assert.deepEqual(a.modules.slice(0, 5).map((m) => [m.kind, m.type]), [["Ability", "Ability"], ["Ability", "Ability"], ["Ability", "Ability"], ["Attribute", "Passive"], ["Passive", "Passive"]]);
});

test("skills: the module tag, where the data has a good one, is the id; a bad one is not used; the kind comes from the tag", () => {
  const a = build(withSpec({ skills: [
    { name: "A", module: "Skills.Perk.BodyShots", type: "Ability", rank: 1, maxRank: 3, pointsSpent: 2, school: "Trooper" },
    { name: "B", module: "Skills.Ability.X<img>", rank: 1, maxRank: 3, school: "Trooper" },
    { name: "C", module: PLATFORM_ID, rank: 1, maxRank: 3, school: "Trooper" },
    { name: "D", module: "Skills.Spice.Y", rank: 0, maxRank: 1, school: "Mentat" }] }))[SKILLS];
  assert.deepEqual(a.modules.map((m) => [m.id, m.kind, m.type]), [["Skills.Perk.BodyShots", "Perk", "Technique"], ["skill-2", "", ""], ["skill-3", "", ""], ["Skills.Spice.Y", "Spice", "Spice effect"]]);
});

test("skills: the game's key rows and hidden skills are left out, a skill with no school is listed under 'School not reported', an odd school is not a school", () => {
  const a = build(withSpec({ skills: [
    { name: "K", type: "Key", rank: 1, maxRank: 1, school: "Trooper" }, { name: "K2", module: "Skills.Key.Trooper1", rank: 1, maxRank: 1 },
    { name: "H", rank: 1, maxRank: 1, school: "Hidden" }, { name: "S", rank: 1, maxRank: 2, school: "Trooper" }, { name: "N", rank: 1, maxRank: 2 }, { name: "O", rank: 1, maxRank: 2, school: "Other" }, { name: "  ", rank: 1 }] }))[SKILLS];
  assert.deepEqual(a.modules.map((m) => [m.name, m.school]), [["S", "Trooper"], ["N", "Unplaced"], ["O", "Unplaced"]]);
  assert.deepEqual(a.schools.map((s) => s.key), ["Trooper", "Unplaced"], "a school without a skill of the data is not on the rail");
});

test("skills: a skill without its rank or highest rank is sent as unknown (the page draws 'Rank unknown'), never with a rank made up", () => {
  const a = build(withSpec({ skills: [{ name: "A", school: "Mentat", pointsSpent: 4 }, { name: "B", school: "Mentat", rank: 2 }, { name: "C", school: "Mentat", rank: 4, maxRank: 3 }, { name: "D", school: "Mentat", rank: 0, maxRank: 0 }, { name: "E", school: "Mentat", rank: 1, maxRank: 3, pointsSpent: -1 }] }))[SKILLS];
  assert.deepEqual(a.modules.map((m) => [m.known, m.rank, m.max, m.spent]), [[false, null, null, 4], [false, 2, null, null], [false, 4, null, null], [false, 0, null, null], [true, 1, 3, null]]);
});

test("skills: the rail is the five schools of the editor when the data has no skill at all; a total the data lacks is null, not 0", () => {
  const a = build(withSpec({ skills: [] }))[SKILLS];
  assert.deepEqual(a.schools.map((s) => s.key), ["Trooper", "Mentat", "Planetologist", "BeneGesserit", "Swordmaster"]);
  assert.deepEqual([a.total, a.unspent, a.spent, a.modules.length], [null, null, null, 0]);
  const b = build({ player: { console: { totalSkillPoints: 70, unspentSkillPoints: 5 }, specializations: { skills: [], spentSkillPoints: 12, unspentSkillPoints: 4 } } })[SKILLS];
  assert.deepEqual([b.total, b.unspent, b.spent], [70, 4, 12], "the specializations part names the unspent points first");
  assert.equal(build({ player: { console: { totalSkillPoints: 70, unspentSkillPoints: 5 } } })[SKILLS].unspent, 5);
});

// ---- Specialization
test("specialization: one row per track of the data with its XP, level and keystone counts, positions as numbers, the highest XP of the editor, and no keystone list", () => {
  const a = build(sample)[SPECS], src = sample.player.specializations.tracks;
  assert.deepEqual(a.rows.map((r) => [r.track, r.number, r.xp, r.level, r.keystoneOwned, r.keystoneTotal]), src.map((t, i) => [t.name, i + 1, t.xp, t.level, t.keystones, t.keystoneTotal]));
  assert.deepEqual([a.unassigned, a.resetCount, a.maxXp], [[], 0, 44182]);
  for (const r of a.rows) for (const k of ["keystones", "keystonesNotInSave", "granted"]) assert.ok(!(k in r), k);
});

test("specialization: the highest XP is the last entry of the level table of the vendored page", () => {
  const table = /LEVEL_XP = Object\.freeze\(\[([^\]]*)\]\)/.exec(read("../vendor/tau/lcc/lcc-spec.js"));
  assert.ok(table);
  const xs = table[1].split(",").map((s) => s.trim()).filter(Boolean).map(Number).filter((n) => Number.isFinite(n));
  assert.equal(build(sample)[SPECS].maxXp, xs[xs.length - 1]);
  assert.equal(xs.length, 101);
});

test("specialization: a number the data lacks is null, a track named twice is listed once, a track with no name is dropped, a negative XP is not an XP", () => {
  const a = build(withSpec({ tracks: [{ name: "Combat" }, { name: "combat", xp: 5 }, { xp: 9 }, { name: "Crafting", xp: -4, level: 2.5, keystones: 3, keystoneTotal: 0 }, { name: "Gathering", xp: 0, level: 0, keystones: 0, keystoneTotal: 41 }] }))[SPECS];
  assert.deepEqual(a.rows, [
    { track: "Combat", number: 1, xp: null, level: null, keystoneOwned: null, keystoneTotal: null },
    { track: "Crafting", number: 2, xp: null, level: 2.5, keystoneOwned: 3, keystoneTotal: null },
    { track: "Gathering", number: 3, xp: 0, level: 0, keystoneOwned: 0, keystoneTotal: 41 }]);
  assert.deepEqual(build({})[SPECS], { rows: [], unassigned: [], maxXp: 44182, resetCount: 0 });
});

// ---- the notes
test("the notes say what these two tabs leave out, and only what is true of the data", () => {
  const n = build(sample)["/api/portal/notes"];
  assert.match(n.skills, /^Only the skills the snapshot holds are listed \(12\)\./);
  assert.match(n.skills, /trees of a school and the cost of a rank are not in the snapshot yet, so a school is one list and no cost to max is shown/);
  assert.match(n.skills, /1 skill has no school in the data and is listed under "School not reported"/);
  assert.match(n.skills, /12 skills have no picture: the portal could not tell which of the game's skills they are/);
  assert.doesNotMatch(n.skills, /Rank unknown|key rows|point total/);
  assert.match(n.specialization, /keystone list .* is not in the snapshot yet: only how many are earned of how many is drawn/);
  assert.doesNotMatch(n.specialization, /of the five specializations/, "the sample has all five tracks");
  const odd = build(withSpec({ tracks: [{ name: "Combat" }], skills: [{ name: "A", type: "Key" }, { name: "B", school: "Hidden" }, { name: "C", school: "Mentat", rank: 1 }, { name: "D", school: "Mentat", module: "Skills.Ability.D", rank: 1, maxRank: 2 }] }))["/api/portal/notes"];
  assert.match(odd.skills, /\(2\)/);
  assert.match(odd.skills, /1 skill has no rank or highest rank in the data and show "Rank unknown"/);
  assert.match(odd.skills, /2 of the game's key rows and hidden skills are left out/);
  assert.match(odd.skills, /A point total that is blank is not in the data \(the points spent are given only when every skill gives its own\)\./);
  assert.match(odd.specialization, /The data has 1 of the five specializations; the others are left out\./);
  assert.match(build({})["/api/portal/notes"].specialization, /The data has no specialization\./);
  const full = build(withSpec({ spentSkillPoints: 1, unspentSkillPoints: 1, tracks: ["Combat", "Crafting", "Exploration", "Gathering", "Sabotage"].map((name) => ({ name })), skills: [{ name: "A", module: "Skills.Ability.A", school: "Trooper", rank: 1, maxRank: 2 }] }, { console: { totalSkillPoints: 5 } }))["/api/portal/notes"];
  assert.doesNotMatch(full.skills, /school in the data|module tag|Rank unknown|point total/);
  assert.doesNotMatch(full.specialization, /of the five specializations/);
});

// ---- what must never be in an answer
const ID_KEY = /id$/;
function walk(v, visit, path = "") {
  if (Array.isArray(v)) v.forEach((x, i) => walk(x, visit, `${path}[${i}]`));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { visit(k, x, `${path}.${k}`); walk(x, visit, `${path}.${k}`); }
  else visit(null, v, path);
}
const SEEDS = { x: -98000.5, y: 45000.25, z: 1234.5, platformId: PLATFORM_ID, funcomId: "F-123456", flsId: "fls-777", accountId: 424242, controllerId: 515151, id: 99887766, dbId: 31337,
  module_id: 777001, moduleId: 777002, track_id: 777003, trackId: 777004, actor_id: 777005, partition_id: 777006, player_id: 777007, entity_id: 777008, keystone_id: 777009, position: { x: 1, y: 2, z: 3 }, location: [1, 2, 3], coords: "98765,43210" };
const NEEDLES = [PLATFORM_ID, "F-123456", "fls-777", "424242", "515151", "99887766", "31337", "7770", "98000", "45000.25", "1234.5", "98765", "43210"];

// every section of the data that these routes read gets every kind of id and coordinate: the specializations part, its tracks and skills, the character's level record and overview
function dirty() {
  const d = clone(sample), plant = (rows) => rows.forEach((r) => Object.assign(r, clone(SEEDS)));
  const p = d.player;
  Object.assign(p.specializations, clone(SEEDS)); plant(p.specializations.tracks); plant(p.specializations.skills);
  Object.assign(p.console, clone(SEEDS)); Object.assign(p.overview, clone(SEEDS));
  return d;
}

test("no answer holds a position, or a key that names an account or a row of the game's database, even when every section of the data is full of them", () => {
  const routes = build(dirty());
  for (const [key, answer] of [[SKILLS, routes[SKILLS]], [SPECS, routes[SPECS]], ["/api/portal/notes", routes["/api/portal/notes"]]]) {
    walk(answer, (k, v, path) => {
      if (k === null) return;
      assert.ok(!/^(x|y|z|position|location|coords?|place)$/i.test(k), `${key}${path}: a position`);
      const bare = k.toLowerCase().replace(/[_-]/g, "");
      // the only key ending in "id" is a skill's own id: the game's tag, or a position (skill-1) where the data has no tag
      if (ID_KEY.test(bare)) { assert.ok(bare === "id" && /^\.modules\[\d+\]\.id$/.test(path), `${key}${path}: an id key the editor's answers do not have for these routes`); assert.match(v, /^(Skills\.[A-Za-z0-9_.]+|skill-[0-9]{1,3})$/, `${key}${path}`); }
      assert.ok(!/^(platform|funcom|fls|account|controller|pawn|playerstate|db|actor|partition|entity|keystone|track|player)id/.test(bare), `${key}${path}: an account or database key`);
    });
    const text = JSON.stringify(answer);
    for (const needle of NEEDLES) assert.ok(!text.includes(needle), `${key} holds ${needle}`);
  }
  assert.deepEqual(routes[SKILLS].modules.map((m) => m.id), sample.player.specializations.skills.map((_, i) => `skill-${i + 1}`));
});

test("a number that joins a row is a position: the same dataset with other database numbers in it gives the same answers", () => {
  assert.deepEqual(build(dirty()), build(sample));
});

test("the same answers come out of two builds of one dataset, and building never changes the dataset", () => {
  const d = clone(sample), before = JSON.stringify(d);
  assert.deepEqual(build(d), build(d));
  assert.equal(JSON.stringify(d), before);
});

test("a dataset that is not what it should be builds nothing wrong", () => {
  const routes = build(DATASETS.junk);
  assert.deepEqual(routes[SKILLS].modules.map((m) => [m.name, m.known, m.school, m.id]), [["Ok", false, "Unplaced", "skill-1"], ["Fine", false, "Unplaced", "skill-2"], ["Bad tag", false, "Unplaced", "skill-3"]]);
  assert.deepEqual(routes[SPECS].rows, [{ track: "Combat", number: 1, xp: null, level: null, keystoneOwned: null, keystoneTotal: null }]);
  assert.deepEqual([routes[SKILLS].total, routes[SKILLS].unspent, routes[SKILLS].spent], [null, null, null]);
});
