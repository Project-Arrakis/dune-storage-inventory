// The identifier and secret scan over every answer the shell's adapter gives (issue 134), by key and by value, and the proof that the scan fires.
// The rules are portal/tests/fixtures/scan-rules.json (the Python scan over the served files reads the same file). Each guard is shown to fire on a planted failure, so a clean run is not silence.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { livemap } from "../js/livemap.js";
import { RULES, keyRule, scanAnswer, valueFindings, positionFindings, plantPosition, POSITION_SENTINELS } from "./helpers/scan.mjs";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const ctx = vm.createContext({});
vm.runInContext(read("../shell/adapter.js"), ctx, { filename: "adapter.js" });
const plain = (v) => JSON.parse(JSON.stringify(v)); // a value made inside the context has that context's Object and Array
const build = (data) => plain(ctx.PortalAdapter.build(data));
const sample = (n) => JSON.parse(read(`../sample/d${n}.json`));

// What is planted, made at run time from pieces so that no file of the repository holds a real-looking value.
const PLANT = {
  steam: "7656" + "1190" + "0000" + "00001",
  handle: "Plant" + "#" + "12345",
  uuid: ["0a1b2c3d", "4e5f", "6789", "abcd", "ef0123456789"].join("-"),
  hex: "ab12".repeat(10),
  token: "ghp_" + "a1B2".repeat(9),
  dak: "dak_" + "0123abcd" + "_" + "Z9y8".repeat(6),
  winPath: "C:" + "\\" + "Users" + "\\" + "someone" + "\\" + "game.db",
  unixPath: "/" + "home" + "/someone/saves",
  host: "box-1." + "internal",
  lan: "10." + "1." + "2." + "3",
  mail: "someone" + "@" + "example.org",
};

test("the rules file is well formed and every value rule compiles", () => {
  assert.equal(RULES.schema, 1);
  for (const r of RULES.values) assert.doesNotThrow(() => new RegExp(r.pattern, r.flags || ""), r.name);
  assert.ok(RULES.values.length >= 15);
});

test("PLANTED: each kind of value is found, by its own rule, so a clean run means something", () => {
  const cases = {
    "Steam id": PLANT.steam, "17 digits": "86561190000000001", "handle": PLANT.handle, "UUID": PLANT.uuid, "hex": PLANT.hex, "service token": PLANT.token,
    "console API key": PLANT.dak, "Windows path": PLANT.winPath, "Unix home": PLANT.unixPath, "internal host": PLANT.host, "private IPv4": PLANT.lan,
    "mail": PLANT.mail, "bearer": "Bearer " + "abcdEFGH0123".repeat(2), "private key": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "assigned secret": 'token: "' + "q".repeat(20) + '"', "session cookie": "sid=" + "x".repeat(20), "file URL": "file" + ":///x",
    "loopback": "http://127.0.0.1:1/", "token run": "Ab1" + "Cd2Ef3Gh4".repeat(5),
  };
  for (const [what, text] of Object.entries(cases)) assert.ok(valueFindings(text).length > 0, `${what} is not found: ${text}`);
});

test("PLANTED: each spelling of an identity or secret key is found, and the keys the answers really use are not", () => {
  for (const k of ["platformId", "platform_id", "Platform-ID", "PLATFORM ID", "funcomId", "FuncomID", "flsId", "fls_id", "accountId", "account_id", "controller_id", "controllerId",
    "playerStateId", "pawnId", "actor_id", "partition_id", "dbId", "db_id", "row_id", "player_id", "ids", "identity", "steamId", "steam_id", "userId", "email",
    "token", "accessToken", "access_token", "csrfToken", "secret", "clientSecret", "password", "apiKey", "api_key", "Authorization", "cookie", "sessionId", "session_id", "sid"]) {
    assert.ok(keyRule(k), `${k} is not found`);
  }
  for (const k of ["id", "base_id", "inventory_id", "term_id", "reigning_faction_id", "active_decree_id", "elected_decree_id", "house_name", "location", "x", "name", "rows", "items", "maxSlots", "faction", "stacks"]) {
    assert.equal(keyRule(k), null, k);
  }
});

test("PLANTED: the walk finds a key and a value at any depth, in a key, and in a number", () => {
  const found = scanAnswer({ a: [{ b: { platform_id: 1 } }], c: { name: "x " + PLANT.token }, [PLANT.steam]: 1, n: Number(PLANT.steam) });
  const where = found.map((f) => f.where).sort();
  assert.ok(where.includes("$.a[0].b.platform_id"), where.join("\n"));
  assert.ok(where.includes("$.c.name"));
  assert.ok(where.some((w) => w.includes("(the key)")));
  assert.ok(where.includes("$.n"));
  for (const f of found) assert.ok(f.sample.length <= 24); // a failure message never prints a whole secret
});

test("nothing that the answers legitimately carry is a finding (timestamps, counts, game names, positions in a list)", () => {
  assert.deepEqual(scanAnswer({ observedAt: 1764900000, quantity: 4000, name: "Stillsuit Body (grade 3)", id: 12, base_id: 2, text: "Only the recipes this character knows are listed (40 of 40).", version: "1.6.0.1", ratio: 0.5, big: 4294967296 }), []);
});

// ---- the datasets: the three samples, none, junk, and the sample with an identity or a secret planted in every object

const plant = (v) => {
  if (Array.isArray(v)) return v.map(plant);
  if (v && typeof v === "object") {
    const o = {};
    for (const k of Object.keys(v)) o[k] = plant(v[k]);
    Object.assign(o, { platformId: PLANT.steam, funcom_id: PLANT.handle, FlsId: PLANT.uuid, account_id: 987654321, db_id: 424242, session: PLANT.hex, token: PLANT.token,
      consoleKey: PLANT.dak, savePath: PLANT.winPath, homePath: PLANT.unixPath, hostName: PLANT.host, address: PLANT.lan, contact: PLANT.mail });
    return o;
  }
  return v;
};
const datasets = { "sample 1": sample(1), "sample 2": sample(2), "sample 3": sample(3), "no data": {}, "no player": { player: {} } };

for (const [name, data] of Object.entries(datasets)) {
  test(`every answer built from ${name} passes the scan, by key and by value`, () => {
    const answers = build(data);
    const routes = Object.keys(answers);
    assert.ok(routes.length > 0);
    for (const route of routes) assert.deepEqual(scanAnswer(answers[route], route), [], route);
  });
}

test("the routes the scan covers are the ones the adapter builds: nothing is built that the scan does not see", () => {
  const routes = Object.keys(build(sample(1)));
  for (const r of ["/api/player/summary", "/api/player/crafting", "/api/player/research", "/api/player/building-sets", "/api/player/journey/browse", "/api/bases/list",
    "/api/vehicles", "/api/landsraad", "/api/player/skills", "/api/player/specs", "/api/portal/notes"]) assert.ok(routes.includes(r), r);
  assert.ok(routes.length >= 30, `only ${routes.length} routes`);
});

test("PLANTED: an identity or a secret planted in every object of the data never reaches an answer", () => {
  for (const [name, data] of Object.entries(datasets)) {
    const answers = build(plant(data));
    const text = JSON.stringify(answers);
    for (const [what, value] of Object.entries(PLANT)) assert.ok(!text.includes(value), `${name}: the planted ${what} is in an answer`);
    for (const route of Object.keys(answers)) assert.deepEqual(scanAnswer(answers[route], route), [], `${name} ${route}`);
  }
});

test("PLANTED: the scan fires when an adapter answer carries an id, a secret, a path or a host (so a clean run is not a blind spot)", () => {
  const answers = build(sample(1));
  const routes = Object.keys(answers);
  for (const [what, mutate] of Object.entries({
    "an id key": (a) => ({ ...a, platform_id: PLANT.steam }),
    "a Funcom handle in a text": (a) => ({ ...a, text: "owner " + PLANT.handle }),
    "a token in an error text": (a) => ({ ...a, error: "denied for " + PLANT.token }),
    "a path": (a) => ({ ...a, where: PLANT.winPath }),
    "a host": (a) => ({ ...a, from: "http://" + PLANT.host + "/x" }),
  })) {
    const bad = scanAnswer(mutate(answers["/api/player/summary"]), "/api/player/summary");
    assert.ok(bad.length > 0, what);
  }
  // and at the level of the whole set: one planted answer among all of them is the only one reported
  const tampered = { ...answers, [routes[routes.length - 1]]: { ...answers[routes[routes.length - 1]], steamId: 1 } };
  const bad = Object.entries(tampered).filter(([r, a]) => scanAnswer(a, r).length > 0).map(([r]) => r);
  assert.deepEqual(bad, [routes[routes.length - 1]]);
});

// ---- the position rule: no position of any kind reaches an answer (decision 2026-12-03). The rules are the same file (positionKeys, positionValues).

test("PLANTED: the position rule finds a position key and a coordinate-shaped text at any depth, and nothing a clean answer carries", () => {
  for (const rule of RULES.positionValues) assert.doesNotThrow(() => new RegExp(rule.pattern, rule.flags || ""), rule.name);
  for (const k of ["x", "Y", "z", "position", "Pos_X", "coordinates", "lat", "Longitude", "location", "yaw"]) assert.equal(positionFindings({ a: [{ b: { [k]: 1 } }] }).length, 1, k);
  for (const t of ["-98000, 45000", "98,000 / 45,000", "1000.5;-2000", "x=12", "Y: -5", "at (987654, -876543)"]) assert.ok(positionFindings({ a: { name: t } }).length > 0, t);
  assert.deepEqual(positionFindings({ a: { name: "Hagga Rift", map: "Hagga Basin", region: "Deep Desert", quantity: 4000, ratio: 0.5, version: "1.6.0.1", observedAt: "2026-12-02T10:00:00Z", text: "40 of 40, 12 of 30" } }), []);
});

test("PLANTED: a position planted in every object of the data never reaches an answer, by key, by shape or by value", () => {
  for (const [name, data] of Object.entries(datasets)) {
    const planted = plantPosition(data);
    assert.ok(positionFindings(planted).length > 0 || name.startsWith("no "), `${name}: the plant is found in the data`);
    const answers = build(planted);
    const text = JSON.stringify(answers);
    for (const sentinel of POSITION_SENTINELS) assert.ok(!text.includes(sentinel), `${name}: the planted position ${sentinel} is in an answer`);
  }
});

test("a dataset the collector builds now (no x, no y, a region name) draws no Live Map on the classic page, and the shell's Help text about the position is true of it", () => {
  const player = { overview: { characterName: "A", map: "HaggaBasin" },
    bases: [{ name: "B", map: "HaggaBasin", region: "Hagga Rift" }], vehicles: [{ type: "Buggy", name: "V", map: "DeepDesert_1", region: "Deep Desert" }] };
  assert.deepEqual(positionFindings({ mapEnabled: false, player }), []);
  const m = livemap(player);
  assert.ok(m === null || (m.maps.length === 0 && m.unplaced.bases === 1 && m.unplaced.vehicles === 1), "the page plots nothing: no position, no point");
  assert.match(read("../shell/adapter.js"), /its position on the map, is not in the snapshot and so is not here/); // the sentence the Help tab says
});
