// The shell's stand-in fetch and adapter, run in a plain context with a fake window (no browser): the answers, the refusals, what is counted, what is never touched.
// The real-browser run of the same page is tests/test_portal_shell.py.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const sample = JSON.parse(read("../sample/d1.json"));

// A window with a fake fetch that records what reaches the browser's own fetch, and traps for cookies and storage.
function make() {
  const reached = [], trapped = [];
  const win = { location: { href: "https://portal.test/", origin: "https://portal.test" }, Response, Request, URL };
  win.fetch = async (input) => { reached.push(String(input)); return new Response("static", { status: 200 }); };
  const trap = (name) => new Proxy({}, { get: () => { trapped.push(name); return undefined; }, set: () => { trapped.push(name); return true; } });
  win.localStorage = trap("localStorage"); win.sessionStorage = trap("sessionStorage"); win.indexedDB = trap("indexedDB");
  win.document = { get cookie() { trapped.push("cookie read"); return ""; }, set cookie(v) { trapped.push("cookie write"); } };
  win.window = win;
  const ctx = vm.createContext(win);
  for (const f of ["../shell/standin.js", "../shell/adapter.js"]) vm.runInContext(read(f), ctx, { filename: f });
  return { win, reached, trapped };
}
const plain = (v) => JSON.parse(JSON.stringify(v)); // a value made inside the fake window has that window's Object and Array: copy it before a deep comparison
const json = async (r) => JSON.parse(await r.text());

test("a GET of /api is answered from the data source, with the query given to it", async () => {
  const { win, reached } = make();
  const seen = [];
  win.PortalStandin.install({ get: async (p, q) => { seen.push([p, q.get("notes")]); return p === "/api/about" ? { label: "x" } : undefined; } });
  const r = await win.fetch("/api/about?notes=1", { credentials: "same-origin" });
  assert.equal(r.status, 200);
  assert.equal(r.headers.get("content-type"), "application/json");
  assert.deepEqual(await json(r), { label: "x" });
  assert.deepEqual(seen, [["/api/about", "1"]]);
  assert.deepEqual(reached, []);
});

test("an unknown path answers 200 with an empty object and is listed", async () => {
  const { win } = make();
  win.PortalStandin.install({ get: async () => undefined });
  const r = await win.fetch("/api/startup");
  assert.equal(r.status, 200);
  assert.deepEqual(await json(r), {});
  assert.deepEqual(plain(win.PortalStandin.stats().unknown), ["/api/startup"]);
});

test("every request that is not a GET is refused as read_only (409), counted, and never reaches the browser's fetch", async () => {
  const { win, reached } = make();
  let asked = 0;
  win.PortalStandin.install({ get: async () => { asked++; return {}; } });
  for (const [path, init] of [["/api/player/factions", { method: "POST", body: "{}" }], ["/api/x", { method: "put" }], ["/api/x", { method: "DELETE" }], ["/other", { method: "PATCH" }],
    ["https://elsewhere.test/", { method: "POST" }], [new Request("https://portal.test/api/y", { method: "POST", body: "{}" }), undefined]]) {
    const r = await win.fetch(path, init);
    assert.equal(r.status, 409);
    assert.equal((await json(r)).code, "read_only");
  }
  assert.equal(win.PortalStandin.stats().refused, 6);
  assert.deepEqual(reached, []);
  assert.equal(asked, 0);
});

test("a request to another origin is refused and never reaches the browser", async () => {
  const { win, reached } = make();
  win.PortalStandin.install({ get: async () => ({}) });
  await assert.rejects(win.fetch("https://elsewhere.test/api/x"), { name: "TypeError" });
  await assert.rejects(win.fetch("//elsewhere.test/a.js"), { name: "TypeError" });
  assert.deepEqual(reached, []);
  assert.equal(win.PortalStandin.stats().blocked.length, 2);
});

test("a same-origin GET that is not /api goes to the browser's own fetch", async () => {
  const { win, reached } = make();
  win.PortalStandin.install({ get: async () => ({}) });
  const r = await win.fetch("/item-pictures/map.json", { credentials: "same-origin" });
  assert.equal(await r.text(), "static");
  assert.deepEqual(reached, ["/item-pictures/map.json"]);
});

test("a data source that fails answers 503 unavailable, not a crash", async () => {
  const { win } = make();
  win.PortalStandin.install({ get: async () => { throw new Error("no data"); } });
  const r = await win.fetch("/api/player/summary");
  assert.equal(r.status, 503);
  assert.equal((await json(r)).code, "unavailable");
});

test("the identity ids are removed from every answer, at every depth, in every spelling", async () => {
  const { win } = make();
  const dirty = { name: "A", identity: { platformId: "1", funcomId: "2", flsId: "3", platform: "Steam" }, ids: { actor: 4 }, list: [{ platform_id: "5", ok: 1, nested: { FLS_ID: "6", accountId: 7, controller_id: 8, pawnId: 9, playerStateId: 10, keep: "yes" } }] };
  win.PortalStandin.install({ get: async () => dirty });
  const body = await json(await win.fetch("/api/player/summary"));
  assert.deepEqual(body, { name: "A", list: [{ ok: 1, nested: { keep: "yes" } }] });
  assert.ok(dirty.identity, "the source's own object is not changed");
});

test("the stand-in is installed once, and needs a source", () => {
  const { win } = make();
  assert.throws(() => win.PortalStandin.install({}), { name: "TypeError" });
  win.PortalStandin.install({ get: async () => ({}) });
  assert.throws(() => win.PortalStandin.install({ get: async () => ({}) }), /already/);
});

test("nothing is written to or read from cookies or browser storage", async () => {
  const { win, trapped } = make();
  win.PortalStandin.install({ get: async () => ({ a: 1 }) });
  await win.fetch("/api/a", { credentials: "include" });
  await win.fetch("/api/a", { method: "POST" });
  await win.fetch("/api/nothing");
  assert.deepEqual(trapped, []);
  for (const f of ["../shell/standin.js", "../shell/adapter.js", "../shell/source.js", "../shell/livemap-stub.js", "../shell/readonly.js"]) {
    const src = read(f).replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
    assert.ok(!/localStorage|sessionStorage|indexedDB|document\.cookie|\.cookie\b|sendBeacon|XMLHttpRequest|WebSocket|eval\(|new Function|innerHTML/.test(src), f);
  }
});

test("the adapter answers the start-up reads and the tabs it has so far from the portal's data, with no position and no id", () => {
  const { win } = make();
  const routes = plain(win.PortalAdapter.build(sample));
  // the routes with no number in their query, and then the answers per base and per container (group (b): /api/bases/power?base=1 ...)
  assert.deepEqual(Object.keys(routes).filter((k) => !k.includes("?")).sort(), ["/api/about", "/api/autopass/launch", "/api/bases/list", "/api/catalog/items", "/api/help", "/api/landsraad", "/api/player", "/api/player/blood-sacks", "/api/player/crafting", "/api/player/factions",
    "/api/player/inventory", "/api/player/liquids", "/api/player/research", "/api/player/skills", "/api/player/specs", "/api/player/summary", "/api/portal/notes", "/api/save/state", "/api/vehicles"]);
  for (const gone of ["/api/player/building-sets", "/api/player/journey/browse", "/api/player/tags", "/api/player/customizations"]) assert.ok(!(gone in routes), `${gone}: that tab is dropped from the page (issue 206), so nothing answers for it`);
  assert.ok(["/api/bases/power?base=1", "/api/bases/water?base=2", "/api/bases/inventory?base=1", "/api/bases/storage/items?inventory=9"].every((k) => k in routes));
  assert.deepEqual(routes["/api/player/factions"], [
    { name: "Atreides", reputation: 8450 }, { name: "Harkonnen", reputation: 120 }, { name: "Smugglers", reputation: null }, { name: "Fremen", reputation: 0 }]);
  const s = routes["/api/player/summary"];
  assert.equal(s.name, "Test Wanderer");
  assert.equal(s.level, 62);
  assert.deepEqual(s.skillPoints, { total: 65, unspent: 3 });
  assert.deepEqual(s.currency.map((c) => [c.label, c.balance]), [["Solari in wallet", 1284300], ["Solari in backpack", 5200], ["Ice in backpack", 4210], ["House credit in wallet", 74000]]);
  assert.equal(s.vitals.cold, 41.5);
  assert.equal(routes["/api/player"].solari, 5200);
  assert.deepEqual(routes["/api/player"].journey, { done: 10, total: 27 });
  const { "/api/landsraad": board, ...others } = routes; // the Landsraad answer holds the pin of a house's representative on a map picture (fixed game facts, adapter-group-d.test.mjs checks it)
  const text = JSON.stringify(others);
  assert.ok(!/"(x|y|z)":/.test(text), "no position");
  assert.ok(!/"(x|y|z)":/.test(JSON.stringify(board.tasks.map((t) => ({ ...t, location: undefined })))), "no position outside a house's place");
  assert.ok(!text.includes(String(sample.player.overview.x)) && !text.includes(String(sample.player.overview.y)));
  assert.ok(!/platform|funcom|fls|identity|"ids"|accountId|controllerId/i.test(text), "no identity");
  assert.equal(routes["/api/save/state"].path, "", "no file path of anyone's machine");
});

test("a dataset that holds little still builds: a value the snapshot lacks is absent or null, never zero", () => {
  const { win } = make();
  const routes = plain(win.PortalAdapter.build({ player: { overview: { characterName: "N" }, reputation: [{ faction: "F" }] } }));
  assert.deepEqual(routes["/api/player/factions"], [{ name: "F", reputation: null }]);
  const s = routes["/api/player/summary"];
  assert.equal(s.xp, null);
  assert.equal(s.skillPoints, undefined);
  assert.equal(s.intel, undefined);
  assert.deepEqual(s.currency, []);
  assert.equal(s.vitals.health, null);
  assert.equal(win.PortalAdapter.build({})["/api/player/factions"].length, 0);
});

test("the adapter files each inventory row under the editor's type, names an item from the snapshot, and uses no database number", () => {
  const { win } = make();
  const routes = plain(win.PortalAdapter.build(sample));
  const inv = routes["/api/player/inventory"];
  assert.deepEqual(inv.inventories, [{ id: 1, inventory_type: 0, max_item_count: 40 }]);
  assert.deepEqual(inv.items.map((r) => [r.template_id, r.inventory_type, r.stack_size, r.position_index]), [
    ["Literjon", 0, 3, 0], ["ProcessedIce", 0, 4210, 1], ["SandbikeEngine", 0, 1, 2], ["StillsuitBody", 1, 1, 0], ["Maula", 15, 1, 1], ["JourneyUniqueSchematic", 30, 1, 0]]);
  assert.deepEqual(inv.items[3], { id: 4, template_id: "StillsuitBody", inventory_id: 2, inventory_type: 1, stack_size: 1, position_index: 0, quality_level: 3, durability: 410, max_durability: 500 });
  assert.equal(inv.items[0].quality_level, undefined, "a grade the snapshot lacks is absent");
  const names = Object.fromEntries(routes["/api/catalog/items"].map((e) => [e.id, [e.name, e.category]]));
  assert.deepEqual(names.ProcessedIce, ["Processed Ice", "resources"]);
  assert.deepEqual(names.SandbikeEngine, ["SandbikeEngine", "vehicle parts"], "a row with no name is named by its id");
  assert.equal(names.JourneyUniqueSchematic[1], "schematics");
  assert.equal(routes["/api/catalog/items"].length, 16, "the six items of the inventory, the eight of the containers and the vehicle hold (one of them also a Landsraad reward) and the other two reward items of the Landsraad (groups (d) and (f))");
});

test("a Loadout row is filed as type 15 and a Gear row as type 1, so the page lists the loadout apart; a dataset made before the loadout had its own kind still draws (issue 202)", () => {
  const { win } = make();
  const inv = plain(win.PortalAdapter.build({ player: { inventory: { rows: [{ item: "Suit", kind: "Gear" }, { item: "Pistol", kind: "Loadout" }, { item: "Bag", kind: "Backpack" }, { item: "Plan", kind: "Schematics" }] } } }))["/api/player/inventory"];
  assert.deepEqual(inv.items.map((r) => [r.template_id, r.inventory_type]), [["Suit", 1], ["Pistol", 15], ["Bag", 0], ["Plan", 30]]);
  assert.equal(new Set(inv.items.map((r) => r.inventory_id)).size, 4, "each kind is its own inventory");
  const old = plain(win.PortalAdapter.build({ player: { inventory: { rows: [{ item: "Suit", kind: "Gear" }, { item: "Pistol", kind: "Gear" }] } } }))["/api/player/inventory"];
  assert.deepEqual(old.items.map((r) => r.inventory_type), [1, 1], "an old dataset keeps everything worn and carried as Gear under Character");
});

test("an inventory row of a kind the page has no group for is left out, not guessed", () => {
  const { win } = make();
  const inv = plain(win.PortalAdapter.build({ player: { inventory: { rows: [{ item: "A", kind: "Other" }, { item: "B", kind: "Backpack" }, { kind: "Backpack" }] } } }))["/api/player/inventory"];
  assert.deepEqual(inv.items.map((r) => r.template_id), ["B"]);
  assert.deepEqual(inv.inventories, []);
});
