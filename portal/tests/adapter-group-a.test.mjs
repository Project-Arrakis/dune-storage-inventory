// The adapter's answers for group (a) of issue 133 (issue 139): summary, crafting, research, building sets and journey. Each answer is checked against the shape of the editor's own
// answer (tests/fixtures/tau-answers.json: its field names and types at the pinned commit, with example answers built as the editor's own web tests build them), then for its
// values from the portal's sample data, then for what must never be in an answer: an id of an account or of the game's database, a coordinate.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const sample = JSON.parse(read("../sample/d1.json"));
const fixtures = JSON.parse(read("./fixtures/tau-answers.json"));
const ROUTES = ["/api/player/summary", "/api/player/crafting", "/api/player/research", "/api/player/building-sets", "/api/player/journey/browse", "/api/player/tags"];

const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v)); // a value made inside the context has that context's Object and Array
const build = (data) => plain(ctx.PortalAdapter.build(data));

// ---- the shape check: a spec is a type name ("string", "number|null"), an object of specs (a key starting with ? may be left out) or [spec] (a list whose every element has it)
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
// the shape of one route, with the journey's four lists each holding rows of the story shape
function shapeOf(route) {
  const r = fixtures.routes[route];
  if (!r.rowGroups) return r.shape;
  const shape = { ...r.shape };
  for (const g of r.rowGroups) shape[g] = r.shape.story;
  return shape;
}
const errorsOf = (route, answer) => check(shapeOf(route), answer, route, []);

test("the shapes in the fixture accept the editor's own example answers (so the shapes are the editor's)", () => {
  for (const route of ROUTES) assert.deepEqual(errorsOf(route, fixtures.routes[route].example), [], route);
});

test("the checker finds a missing field, a wrong type and a field the editor does not have", () => {
  const bad = { rows: [{ recipeId: 7, name: "N", category: "C", known: true, invented: 1 }] };
  const errors = errorsOf("/api/player/crafting", bad);
  assert.ok(errors.some((e) => /recipeId: expected string/.test(e)));
  assert.ok(errors.some((e) => /source: missing/.test(e)));
  assert.ok(errors.some((e) => /invented: the editor's answer has no such field/.test(e)));
});

test("every route of group (a) answers in the editor's shape, from the sample and from nothing", () => {
  for (const data of [sample, {}, { player: {} }]) {
    const routes = build(data);
    for (const route of ROUTES) assert.deepEqual(errorsOf(route, routes[route]), [], route);
  }
});

test("every field the page cannot do without is on every row", () => {
  const routes = build(sample);
  const rowsOf = (route) => (fixtures.routes[route].rowGroups ? fixtures.routes[route].rowGroups.flatMap((g) => routes[route][g]) : routes[route].rows);
  for (const [route, needs] of Object.entries(fixtures.pageNeeds)) {
    if (route === "about") continue;
    const rows = rowsOf(route);
    assert.ok(rows.length > 0, route);
    for (const row of rows) for (const k of needs) assert.ok(k in row, `${route} ${JSON.stringify(row)} lacks ${k}`);
  }
});

test("summary: the card above the tabs holds the sample's values and none of the editor's identity block", () => {
  const s = build(sample)["/api/player/summary"];
  assert.equal(s.name, "Test Wanderer");
  assert.equal(s.map, sample.player.overview.map);
  assert.equal(s.faction, sample.player.overview.faction);
  assert.equal(s.status, "Online");
  assert.equal(s.xp, sample.player.console.xp);
  assert.deepEqual(s.intel, { points: sample.player.console.intel, max: sample.player.console.maxIntel });
  assert.equal(s.vitals.hydration, sample.player.console.hydration);
  assert.equal(s.vitals.sunstroke, sample.player.console.sunstroke);
  for (const k of fixtures.routes["/api/player/summary"].never) assert.ok(!(k in s), k);
});

test("research: one row per entry the character has, with what the editor derives from the state and the key", () => {
  const { rows, tabEntries, resetCount } = build(sample)["/api/player/research"];
  assert.deepEqual(rows.map((r) => r.itemKey), ["Research_Sandbike", "Research_Stillsuit", "Research_WaterSealing"], "in the editor's order: by key");
  assert.deepEqual(tabEntries, []);
  assert.equal(resetCount, 0);
  const by = Object.fromEntries(rows.map((r) => [r.itemKey, r]));
  assert.deepEqual(by.Research_Stillsuit, { itemKey: "Research_Stillsuit", name: "Stillsuit Mk1", category: "Essentials", productGroup: "Stillsuits", type: "Item", state: "Purchased", unlockKind: "group",
    purchased: true, unlocked: true, needsRepair: false, locked: false, actionable: false });
  assert.equal(by.Research_WaterSealing.name, "Research_WaterSealing", "an entry with no name is named by its key");
  assert.equal(by.Research_WaterSealing.purchased, false);
  assert.equal(by.Research_Sandbike.unlocked, false, "the console's own flag says the unlock is not in place");
});

test("research: a recipe or building entry is judged by its state, a locked state by the game is locked, and a purchase with no flag is not shown as broken", () => {
  const mk = (rows) => build({ player: { research: { rows } } })["/api/player/research"].rows;
  const by = Object.fromEntries(mk([
    { key: "RCP_A", state: "NotPurchased" }, { key: "RCP_B", state: "Purchased", unlocked: false }, { key: "BLD_C_Patent", state: "ManuallyLocked" },
    { key: "RCP_D", state: "Purchased" }, { key: "DA_GRP_E", state: "NotPurchased", type: "Group" }]).map((r) => [r.itemKey, r]));
  const [a, b, c, d, e] = ["RCP_A", "RCP_B", "BLD_C_Patent", "RCP_D", "DA_GRP_E"].map((k) => by[k]);
  assert.deepEqual([a.unlockKind, a.actionable, a.locked, a.purchased], ["recipe", true, false, false]);
  assert.deepEqual([b.purchased, b.unlocked, b.needsRepair], [true, false, true]);
  assert.deepEqual([c.unlockKind, c.locked, c.actionable], ["building", true, false]);
  assert.deepEqual([d.unlocked, d.needsRepair], [true, false]);
  assert.deepEqual([e.unlockKind, e.actionable, e.locked], ["group", false, false]);
  assert.equal(mk([{ name: "no key" }])[0].itemKey, "no key");
  assert.equal(mk([{}]).length, 0, "a row with neither key nor name is dropped");
});

test("crafting: the recipes the character knows, in the editor's order, with a name for each", () => {
  const { rows } = build(sample)["/api/player/crafting"];
  assert.deepEqual(rows.map((r) => [r.recipeId, r.name, r.category, r.source, r.known]), [
    ["Recipe_Maula", "Maula Pistol", "Combat", "Schematics", true],
    ["Recipe_FoundationBasic", "Recipe_FoundationBasic", "Construction", "Building Patents", true],
    ["Recipe_Sandbike", "Sandbike", "Vehicles", "Schematics", true],
    ["Recipe_StillsuitBody", "Stillsuit Body", "Essentials", "Schematics", true]]);
  for (const r of rows) for (const k of ["limited", "uses", "listed", "outcome"]) assert.ok(!(k in r), `${k} is not in the portal's data, so it is not made up`);
});

test("building sets: owned sets are learned, waiting sets are in an inventory, and none is claimed to be in the editor's catalogue", () => {
  const { rows, newPieces } = build(sample)["/api/player/building-sets"];
  assert.deepEqual(rows.map((r) => [r.id, r.name, r.group, r.learned, r.inInventory, r.inCatalog]), [
    ["BuildingSet_Atreides", "Atreides Building Set", "Faction", false, true, false],
    ["BuildingSet_Fremen", "Fremen Building Set", "Faction", true, false, false],
    ["BuildingSet_Basic", "Basic Building Set", "Starter", true, false, false]]);
  assert.deepEqual(newPieces, []);
  const exp = build({ player: { buildingSets: { rows: [{ item: "X_Patent", status: "Owned", group: "Experimental" }, { item: "Y", status: "Other" }] } } })["/api/player/building-sets"].rows;
  assert.deepEqual(exp.map((r) => [r.id, r.experimental]), [["X_Patent", true]], "a row that is neither owned nor waiting is not listed");
});

test("journey: the four lists hold the steps the character has begun, named by the game's own step name, never a number", () => {
  const j = build(sample)["/api/player/journey/browse"];
  assert.deepEqual(Object.keys(j), ["story", "contract", "codex", "tutorial"]);
  assert.deepEqual(j.story.map((r) => [r.id, r.name, r.depth, r.status, r.complete, r.revealed, r.pendingReward, r.category]), [
    ["Story_Arrival", "Arrival on Arrakis", 0, "Complete", true, false, false, "Story"],
    ["Story_FirstWater", "First Water", 1, "Complete", true, false, true, "Story"],
    ["Story_DeepDesert", "The Deep Desert", 1, "Revealed", false, true, false, "Story"]]);
  assert.deepEqual(j.contract.map((r) => r.id), ["Contract_Spice"]);
  assert.deepEqual(j.codex, []);
  assert.deepEqual(j.tutorial.map((r) => [r.id, r.name, r.depth]), [["Tutorial_Move", "Tutorial_Move", 2]]);
  assert.equal(j.story.every((r) => r.actionable === false), true);
  assert.deepEqual(build(sample)["/api/player/tags"], []);
});

test("the notes say what each tab leaves out, with the snapshot's own counts", () => {
  const n = build(sample)["/api/portal/notes"];
  assert.deepEqual(Object.keys(n).sort(), ["bases", "buildingsets", "character", "crafting", "customizations", "journey", "landsraad", "research", "skills", "specialization", "vehicles"]); // bases, character and vehicles are group (b)'s (adapter-group-b.test.mjs), skills and specialization group (c)'s, landsraad is group (d)'s (adapter-group-d.test.mjs)
  assert.match(n.crafting, /^Only the recipes this character knows are listed \(4 of 412\)\./);
  assert.match(n.research, /\(3 of 150\)/);
  assert.match(n.buildingsets, /\(3 of 38\)/);
  assert.match(n.journey, /steps this character has started or finished are listed \(\d+\)/);
  assert.match(n.journey, /player tags/);
  const cut = build({ player: { crafting: { truncated: true, rows: [{ recipe: "A" }] } } })["/api/portal/notes"];
  assert.match(cut.crafting, /cut short/);
  assert.doesNotMatch(build({})["/api/portal/notes"].crafting, /\(/, "no count where the snapshot has none");
});

// ---- what must never be in an answer
const ID_KEY = /id$/;
function walk(v, visit, path = "") {
  if (Array.isArray(v)) v.forEach((x, i) => walk(x, visit, `${path}[${i}]`));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { visit(k, x, `${path}.${k}`); walk(x, visit, `${path}.${k}`); }
  else visit(null, v, path);
}
// the only keys that end in "id" are the editor's own names for a thing's game name: a recipe's, a set's, a journey step's (a text), and never a number
const NAME_KEYS = new Set(["id", "recipeid"]);

test("no answer holds a position, or a key that names an account or a database row, even when the snapshot is full of them", () => {
  const dirty = JSON.parse(JSON.stringify(sample));
  const seeds = { x: -98000.5, y: 45000.25, z: 1234.5, platformId: "76561198000000001", funcomId: "F-123456", flsId: "fls-777", accountId: 424242, controllerId: 515151, id: 99887766, dbId: 31337, position: { x: 1, y: 2, z: 3 }, location: [1, 2, 3] };
  const plant = (rows) => rows.forEach((r) => Object.assign(r, JSON.parse(JSON.stringify(seeds))));
  plant(dirty.player.crafting.rows); plant(dirty.player.research.rows); plant(dirty.player.buildingSets.rows);
  for (const g of ["story", "contract", "codex", "tutorial"]) plant(dirty.player.journey[g].rows);
  Object.assign(dirty.player.overview, { platformId: "76561198000000001", id: 12345 });
  Object.assign(dirty.player.console, { platformId: "76561198000000001", accountId: 424242 });
  const routes = build(dirty);
  // the answers of this group (the other tabs' answers have their own tests)
  for (const route of [...ROUTES, "/api/portal/notes"]) {
    const answer = routes[route];
    walk(answer, (k, v, path) => {
      if (k !== null) {
        assert.ok(!/^(x|y|z|position|location|coords?)$/i.test(k), `${route}${path}: a position`);
        const bare = k.toLowerCase().replace(/[_-]/g, "");
        if (ID_KEY.test(bare)) assert.ok(NAME_KEYS.has(bare), `${route}${path}: an id key the editor's answers do not have`);
        assert.ok(!/^(platform|funcom|fls|account|controller|pawn|playerstate|db)/.test(bare) || bare === "platform", `${route}${path}: an account key`);
      }
    });
    const text = JSON.stringify(answer);
    for (const needle of ["76561198000000001", "F-123456", "fls-777", "424242", "515151", "99887766", "31337", "98000", "45000.25", "1234.5"]) assert.ok(!text.includes(needle), `${route} holds ${needle}`);
  }
});

test("a value that names a thing is text in every answer of group (a); no number stands where an id would", () => {
  const routes = build(sample);
  for (const route of ["/api/player/crafting", "/api/player/research", "/api/player/building-sets", "/api/player/journey/browse"]) {
    walk(routes[route], (k, v, path) => {
      if (k !== null && ID_KEY.test(k.toLowerCase())) assert.equal(typeof v, "string", `${route}${path}`);
      if (typeof v === "number") assert.ok(Math.abs(v) < 1e6, `${route}${path}: a number this large is not a count`);
    });
  }
});
