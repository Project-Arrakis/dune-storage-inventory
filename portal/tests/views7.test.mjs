import test from "node:test";
import assert from "node:assert/strict";
import { server } from "../js/server.js";
import { activity } from "../js/activity.js";
import { livemap, frame, NO_MAP, ZOOMS, FIT } from "../js/livemap.js";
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
  assert.equal(server({ serverInfo: { messageOfTheDay: { enabled: true, message: "x".repeat(200) } } }, "").motd.cut, false); // 200 long is not proof of a cut
  assert.equal(server({ serverInfo: { messageOfTheDay: { enabled: true, message: "x", messageCut: true } } }, "").motd.cut, true);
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
  assert.equal(activity({ carePackages: "no" }).care, null);
  assert.deepEqual(activity({ carePackages: { enabled: false } }).care, { enabled: false, history: [] }); // a feed with no history says none, not "not available"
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

test("livemap frame: equal scale, centred, Y up, round grid lines, and a lone point does not look precise", () => {
  const f = frame([{ x: 0, y: 0 }, { x: 100000, y: 100000 }]);
  const a = f.at({ x: 0, y: 0 }), b = f.at({ x: 100000, y: 100000 });
  assert.ok(Math.abs((b.x - a.x) - (a.y - b.y)) < 0.2); // same scale on both axes, and higher Y is higher up the page
  assert.ok(b.y < a.y);
  assert.ok(a.x >= f.left && b.x <= f.width - f.right && b.y >= f.top && a.y <= f.height - f.bottom);
  assert.ok(f.ticksX.length >= 2 && f.ticksX.every((t) => t.v % f.step === 0)); // grid lines on round numbers
  const one = frame([{ x: 5000, y: -5000 }]);
  assert.deepEqual(one.at({ x: 5000, y: -5000 }), { x: one.left + (one.width - one.left - one.right) / 2, y: one.top + (one.height - one.top - one.bottom) / 2 });
  assert.ok(one.step >= 2500); // never zoomed in as if the position were exact to the metre
  assert.ok(one.ticksX.every((t) => Number.isFinite(t.v) && Number.isFinite(t.at)));
  const huge = frame([{ x: -9999999, y: 0 }, { x: 9999999, y: 0 }]);
  assert.ok(Number.isFinite(huge.scale) && huge.scale > 0 && huge.ticksX.length > 0);
});

test("livemap: a coordinate beyond any real map is not a position", () => {
  const m = livemap({ overview: { characterName: "A", x: 1e308, y: 0 }, bases: [], vehicles: [] });
  assert.equal(m.youUnplaced, true);
  assert.deepEqual(m.maps, []);
});

test("names: characters first, then the rest; whole words only; case ignored; longest name wins", () => {
  const datasets = [
    { feed: { person: "Pat", server: { name: "Realm One" }, player: { overview: { characterName: "Mara", guild: "The Dust Walkers", homeSietch: { name: "Abbir" } },
      guild: { name: "The Dust Walkers", members: [{ name: "Rhea" }, { name: "Mara" }], onlineMembers: ["Rhea"] },
      bases: [{ name: "Windtrap" }, { name: "Windtrap Ridge" }], vehicles: [{ name: "Hopper", type: "BP_Buggy" }, { name: "Buggy", type: "BP_Buggy" }, {}] } } },
    { feed: { player: { overview: { characterName: "Rhea" } } } },
  ];
  const aliases = collect(datasets);
  assert.equal(aliases.get("mara"), "Character #1");
  assert.equal(aliases.get("rhea"), "Character #2"); // a character, though first seen in a roster
  assert.equal(aliases.get("the dust walkers"), "Guild #1");
  assert.equal(aliases.get("abbir"), "Sietch #1");
  assert.equal(aliases.get("pat"), "Person #1");
  assert.equal(aliases.get("realm one"), "Server #1");
  assert.equal(aliases.has("buggy"), false); // a vehicle named like its own type is just the type
  const mask = masker(aliases);
  assert.equal(mask("Windtrap Ridge has low power; windtrap too"), "Base #2 has low power; Base #1 too");
  assert.equal(mask("Marathon and Mara's camp"), "Marathon and Character #1's camp");
  assert.equal(mask("Sietch Abbir, THE DUST WALKERS"), "Sietch Sietch #1, Guild #1");
  assert.equal(masker(new Map())("nothing to hide"), "nothing to hide");
});

test("names: hiding twice gives the same text, so the page's observer can never loop", () => {
  const aliases = collect([{ feed: { player: { overview: { characterName: "Base #1" }, bases: [{ name: "Base" }, { name: "Base #1" }, { name: "Fort" }], vehicles: [{ name: "Vehicle" }] } } }]);
  const mask = masker(aliases);
  for (const text of ["Base #1 and Base and Fort", "◆ Vehicle", "Character #1 Base #2 fort FORT"]) {
    const once = mask(text);
    assert.equal(mask(once), once, text);
  }
  assert.equal(aliases.has("base"), false); // a name that is one of the page's own words is not hidden
});

test("names: names that do not fold back to themselves, one-letter names and odd characters", () => {
  const aliases = collect([{ feed: { player: { overview: { characterName: "A" }, bases: [{ name: "İpek" }, { name: "Fort (North) [2]" }, { name: "x.y*z" }] } } }]);
  const mask = masker(aliases);
  assert.ok(!mask("İpek | Player Portal").includes("İpek")); // a capital dotted I does not leak
  assert.equal(mask("at Fort (North) [2] and x.y*z, not xyyz"), "at Base #2 and Base #3, not xyyz");
  assert.equal(mask("A and ABC"), "Character #1 and ABC"); // one-letter names are hidden too, as whole words
});

test("names: a thousand names are matched quickly, longest first, and a sigma at the end of a word still matches", () => {
  const datasets = [{ feed: { player: { overview: { characterName: "Ada" }, bases: [{ name: "ΑΣ" }, { name: "Fort Alpha" }, { name: "Fort" }, ...Array.from({ length: 1000 }, (_, i) => ({ name: `Invented base ${i}` }))] } } }];
  const mask = masker(collect(datasets));
  assert.equal(mask("Visit Fort Alpha and Fort and ας and Invented base 999 and Invented base 99x"), mask(mask("Visit Fort Alpha and Fort and ας and Invented base 999 and Invented base 99x")));
  const out = mask("Fort Alpha, Fort, Invented base 5, ας");
  for (const name of ["Fort", "Alpha", "ας", "Invented"]) assert.ok(!out.includes(name), out);
  // letters outside the basic plane have a case too: the second spelling is not a stored key, the tree must still find it
  const astral = masker(collect([{ feed: { player: { overview: { characterName: "𐐨da" }, bases: [{ name: "𐐀𐐀x" }] } } }]));
  assert.ok(!astral("see 𐐀da here").includes("da"), astral("see 𐐀da here"));
  assert.ok(!astral("𐐀𐐨x").includes("x"), astral("𐐀𐐨x"));
  const started = Date.now();
  for (let i = 0; i < 2000; i++) mask(`Row ${i}: Invented base ${i % 1000}, Fort Alpha`);
  assert.ok(Date.now() - started < 1500, `took ${Date.now() - started} ms`);
});

test("livemap frame: zoom scales about the centre, a shared scale makes maps comparable, and inView says what is drawn", () => {
  const pts = [{ x: 0, y: 0 }, { x: 100000, y: 100000 }];
  assert.equal(ZOOMS[FIT], 1);
  const fit = frame(pts), two = frame(pts, undefined, undefined, undefined, { zoom: 2 });
  assert.ok(Math.abs(two.scale - fit.scale * 2) < 1e-12 && two.fit === fit.fit);
  assert.ok(pts.every(fit.inView)); // Fit shows every point
  assert.ok(!frame(pts, undefined, undefined, undefined, { zoom: 8 }).inView({ x: 0, y: 0 })); // a point off the middle leaves a close view
  const on = frame(pts, undefined, undefined, undefined, { zoom: 8, centre: { x: 0, y: 0 } });
  assert.ok(on.inView({ x: 0, y: 0 }) && !on.inView(pts[1]));
  assert.deepEqual(on.at({ x: 0, y: 0 }), { x: on.left + (on.width - on.left - on.right) / 2, y: on.top + (on.height - on.top - on.bottom) / 2 }); // the centre is in the middle
  const small = [{ x: 0, y: 0 }, { x: 10000, y: 10000 }], shared = Math.min(frame(pts).fit, frame(small).fit);
  assert.equal(frame(small, undefined, undefined, undefined, { scale: shared }).scale, frame(pts, undefined, undefined, undefined, { scale: shared }).scale);
  assert.ok(frame(small).scale > shared); // on its own the small map is drawn larger
  for (const bad of [0, -1, NaN, Infinity, "2"]) assert.equal(frame(pts, undefined, undefined, undefined, { zoom: bad, scale: bad }).scale, fit.scale); // junk falls back to Fit
  assert.ok(Number.isFinite(frame([]).scale) && frame([]).ticksX.length > 0); // no points: an empty box, not a crash
});
