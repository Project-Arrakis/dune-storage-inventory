import test from "node:test";
import assert from "node:assert/strict";
import { server } from "../js/server.js";
import { activity } from "../js/activity.js";
import { livemap, frame, NO_MAP } from "../js/livemap.js";
import { collect, masker } from "../js/names.js";

test("server: nothing without a serverInfo, and what a source does not say stays null or empty", () => {
  assert.equal(server({}, "S"), null);
  assert.equal(server({ serverInfo: "x" }, "S"), null);
  const v = server({ serverInfo: { status: { running: true } } }, "Realm");
  assert.equal(v.name, "Realm");
  assert.equal(v.players, null); // not 0
  assert.equal(v.state, ""); // running but ready is not said: no guess
  assert.equal(v.motd, null);
  assert.equal(v.restart, null);
  assert.equal(v.transfers, null);
});

test("server: state from running and ready, or the console's own word; counts never negative or blank", () => {
  assert.equal(server({ serverInfo: { status: { running: true, ready: true } } }, "").state, "Ready");
  assert.equal(server({ serverInfo: { status: { running: true, ready: false } } }, "").state, "Starting");
  assert.equal(server({ serverInfo: { status: { running: false } } }, "").state, "Stopped");
  assert.equal(server({ serverInfo: { status: { overall: "Degraded", running: true, ready: true } } }, "").state, "Degraded");
  const v = server({ serverInfo: { status: { playersOnline: " ", capacity: -4, sietches: "3" } } }, "");
  assert.deepEqual([v.players, v.capacity, v.sietches], [null, null, 3]);
});

test("server: a message of the day shows only when it is on, restart and transfers keep unknown as null", () => {
  const on = server({ serverInfo: { messageOfTheDay: { enabled: true, title: "T", message: "M" } } }, "");
  assert.deepEqual(on.motd, { title: "T", message: "M", cut: false });
  assert.equal(server({ serverInfo: { messageOfTheDay: { enabled: false, message: "M" } } }, "").motd, null);
  assert.equal(server({ serverInfo: { messageOfTheDay: { enabled: false } } }, "").motdOff, true);
  assert.equal(server({ serverInfo: { messageOfTheDay: { enabled: true, message: "x".repeat(200) } } }, "").motd.cut, true);
  const t = server({ serverInfo: { transfers: { worldClosingSoon: true }, restart: { enabled: true } } }, "");
  assert.equal(t.transfers.world, "Closing soon");
  assert.equal(t.transfers.outgoing, null); // not said: not "not allowed"
  assert.equal(t.restart.enabled, true);
  assert.equal(t.restart.notify, null);
  assert.equal(server({ serverInfo: { transfers: {} } }, "").transfers.world, "");
});

test("activity: online is only true or false when the source said so; care packages only from a feed", () => {
  assert.deepEqual(activity({}), { online: null, lastSeen: "", care: null });
  const a = activity({ overview: { online: false, lastSeen: "2026-11-30T10:00:00Z" }, carePackages: { enabled: true, history: [
    { timestamp: "2026-11-01T00:00:00Z", kitName: "Old", status: "ok" }, { timestamp: "2026-11-20T00:00:00Z", status: "failed" }, 4] } });
  assert.equal(a.online, false);
  assert.deepEqual(a.care.history.map((r) => r.kit), ["Care Package", "Old"]); // newest first, a missing kit name has a default
  assert.equal(activity({ carePackages: { history: "no" } }).care, null);
  assert.deepEqual(activity({ carePackages: { enabled: false, history: [] } }).care, { enabled: false, history: [] });
});

test("livemap: groups points by map, counts what has no position and never puts it at 0, 0", () => {
  assert.equal(livemap({}), null);
  const m = livemap({ overview: { characterName: "A", map: "HaggaBasin", x: "10", y: 20 },
    bases: [{ name: "B1", map: "HaggaBasin", x: 5, y: 5 }, { name: "B2", map: "HaggaBasin" }, { name: "B3", x: 1, y: 1 }],
    vehicles: [{ type: "BP_Buggy", map: "DeepDesert", x: null, y: 3 }, { name: "V", map: "DeepDesert", x: 9, y: 9 }] });
  assert.deepEqual(m.maps.map((g) => g.name), ["Hagga Basin", "Deep Desert", NO_MAP]); // the map you are on first
  assert.deepEqual(m.maps[0].points.map((p) => p.kind), ["You", "Base"]);
  assert.deepEqual(m.unplaced, { bases: 1, vehicles: 1 });
  assert.equal(m.youUnplaced, false);
  assert.equal(livemap({ overview: { characterName: "A" }, bases: [] }).youUnplaced, true);
  assert.equal(livemap({ overview: { characterName: "A" } }), null); // no bases or vehicles section and no position: nothing to say
});

test("livemap frame: equal scale, centred, Y up, and a lone point does not divide by zero", () => {
  const f = frame([{ x: 0, y: 0 }, { x: 100, y: 100 }]);
  const a = f.at({ x: 0, y: 0 }), b = f.at({ x: 100, y: 100 });
  assert.equal(b.x - a.x, a.y - b.y); // same scale on both axes, and higher Y is higher up the page
  assert.ok(b.y < a.y);
  assert.ok(a.x >= f.pad && b.x <= f.width - f.pad);
  const one = frame([{ x: 5000, y: -5000 }]);
  assert.deepEqual(one.at({ x: 5000, y: -5000 }), { x: one.width / 2, y: one.height / 2 });
  assert.ok(one.gridX.every(Number.isFinite));
});

test("names: characters first, then the rest; whole words only; case ignored; longest name wins", () => {
  const datasets = [
    { feed: { person: "Pat", player: { overview: { characterName: "Mara", guild: "The Dust Walkers", homeSietch: { name: "Abbir" } },
      guild: { name: "The Dust Walkers", members: [{ name: "Rhea" }, { name: "Mara" }], onlineMembers: ["Rhea"] },
      bases: [{ name: "Windtrap" }, { name: "Windtrap Ridge" }], vehicles: [{ name: "Hopper" }, {}] } } },
    { feed: { player: { overview: { characterName: "Rhea" } } } },
  ];
  const aliases = collect(datasets);
  assert.equal(aliases.get("mara"), "Character 1");
  assert.equal(aliases.get("rhea"), "Character 2"); // a character, though first seen in a roster
  assert.equal(aliases.get("the dust walkers"), "Guild 1");
  assert.equal(aliases.get("abbir"), "Sietch 1");
  assert.equal(aliases.get("pat"), "Person 1");
  const mask = masker(aliases);
  assert.equal(mask("Windtrap Ridge has low power; windtrap too"), "Base 2 has low power; Base 1 too");
  assert.equal(mask("Marathon and Mara's camp"), "Marathon and Character 1's camp");
  assert.equal(mask("Sietch Abbir, THE DUST WALKERS"), "Sietch Sietch 1, Guild 1");
  assert.equal(masker(new Map())("nothing to hide"), "nothing to hide");
});

test("names: one-letter names and odd characters are handled", () => {
  const aliases = collect([{ feed: { player: { overview: { characterName: "A" }, bases: [{ name: "Fort (North) [2]" }, { name: "x.y*z" }] } } }]);
  assert.equal(aliases.has("a"), false); // too short to mask safely
  const mask = masker(aliases);
  assert.equal(mask("at Fort (North) [2] and x.y*z, not xyyz"), "at Base 1 and Base 2, not xyyz");
});
