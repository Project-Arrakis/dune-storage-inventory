import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parseFeed, MAX_BYTES } from "../js/feed.js";
import { tilesFor } from "../js/summary.js";

const sample = readFileSync(new URL("../sample/d1.json", import.meta.url), "utf8");

test("the sample feed is accepted and normalised", () => {
  const r = parseFeed(sample);
  assert.equal(r.ok, true);
  assert.equal(r.feed.server.name, "Example Sietch Server");
  assert.equal(r.feed.player.overview.characterName, "Test Wanderer");
  assert.equal(r.feed.mapEnabled, true);
});

test("a bare player object is accepted too", () => {
  const bare = JSON.stringify({ overview: { characterName: "Solo" } });
  const r = parseFeed(bare);
  assert.equal(r.ok, true);
  assert.equal(r.feed.player.overview.characterName, "Solo");
});

test("bad input is refused with a plain sentence", () => {
  for (const [input, part] of [
    ["", "empty"], ["   ", "empty"], ["{not json", "valid JSON"], ["[1,2]", "JSON object"], ["{}", "no `player`"],
    [JSON.stringify({ player: {} }), "player.overview"], [JSON.stringify({ player: { overview: [] } }), "player.overview"],
  ]) {
    const r = parseFeed(input);
    assert.equal(r.ok, false, input);
    assert.ok(r.error.includes(part), `${input} -> ${r.error}`);
  }
  assert.equal(parseFeed("x".repeat(MAX_BYTES + 1)).ok, false);
  assert.equal(parseFeed(null).ok, false);
});

test("markup in a feed stays text: the summary tiles carry it as plain strings", () => {
  const evil = JSON.parse(sample);
  evil.player.overview.characterName = "<img src=x onerror=alert(1)>";
  const r = parseFeed(JSON.stringify(evil));
  const { main } = tilesFor(r.feed);
  assert.equal(main[0][1], "<img src=x onerror=alert(1)>"); // returned as a string; dom.js only ever makes text nodes
});

test("a tile with nothing to say is left out and named, never shown as a made-up value", () => {
  const sparse = tilesFor(parseFeed(JSON.stringify({ player: { overview: { characterName: "Sparse", online: false } } })).feed);
  const labels = (rows) => rows.map(([l]) => l);
  assert.deepEqual(labels(sparse.main), ["Character", "Status"]);
  assert.equal(sparse.main[1][1], "Offline");
  assert.deepEqual(labels(sparse.more), []);
  assert.ok(["Map", "Faction", "Level", "Skill points", "Solaris in wallet", "Playtime"].every((l) => sparse.missing.includes(l)));
  // an unknown online state is not "Offline", and a missing faction is not "Unassigned"
  const bare = tilesFor(parseFeed(JSON.stringify({ player: { overview: { characterName: "Bare" } } })).feed);
  assert.ok(bare.missing.includes("Status") && bare.missing.includes("Faction"));
  assert.ok(!labels(bare.main).includes("Status"));
  // a faction the portal reports as empty is the portal's own "Unassigned"
  const unassigned = tilesFor(parseFeed(JSON.stringify({ player: { overview: { characterName: "U", faction: "" } } })).feed);
  assert.equal(unassigned.main.find(([l]) => l === "Faction")[1], "Unassigned");
});

test("the numbers from the console fill Tau's tiles, with the maximum shown the way Tau shows it", () => {
  const feed = parseFeed(JSON.stringify({ player: { overview: { characterName: "C" }, console: {
    xp: 229266, level: 189, unspentSkillPoints: 6, totalSkillPoints: 194, health: 260, maxHealth: 260, maxHealthEstimated: true,
    hydration: 100, maxHydration: 100, spiceAddiction: 0, maxSpiceAddiction: 10, intel: 2125, maxIntel: 2779,
    solarisWallet: 100097031961, solarisBackpack: 0, houseCredit: 100063230 } } })).feed;
  const tiles = Object.fromEntries(tilesFor(feed).all);
  assert.equal(tiles.Level, "189");
  assert.equal(tiles.XP, "229,266");
  assert.equal(tiles["Skill points"], "6 unspent, 194 earned");
  assert.equal(tiles.Intel, "2,125 of 2,779");
  assert.equal(tiles.Health, "260.0 (max 260 or more)");
  assert.equal(tiles.Hydration, "100.0 of 100");
  assert.equal(tiles["Spice addiction"], "0.0 of 10");
  assert.equal(tiles["Solaris in wallet"], "100,097,031,961");
  assert.equal(tiles["Solaris in backpack"], "0"); // a real zero is shown; only a missing number is "not reported"
  assert.equal(tiles["House credit in wallet"], "100,063,230");
});

test("a missing playtime is not reported, never 0 m", () => {
  for (const playtimeSeconds of [null, undefined, ""]) {
    const feed = parseFeed(JSON.stringify({ playtimeSeconds, player: { overview: { characterName: "C" } } })).feed;
    assert.equal(feed.playtimeSeconds, null);
    assert.ok(tilesFor(feed).missing.includes("Playtime"));
  }
  assert.equal(parseFeed(JSON.stringify({ playtimeSeconds: 3600, player: { overview: { characterName: "C" } } })).feed.playtimeSeconds, 3600);
});

test("a portal feed fills every tile it carries and names the ones it does not, never as 0", () => {
  const feed = parseFeed(JSON.stringify({ playtimeSeconds: 7200, player: {
    overview: { characterName: "P", level: 200, online: true, map: "M", faction: "Atreides", guild: "G", lastSeen: "2026-11-29T13:13:00Z", x: 1, y: 2, homeSietch: { name: "H" } },
    wallet: { intel: 191, solaris: 100015959405 }, specializations: { unspentSkillPoints: 0 },
    journeys: { completed: new Array(1489).fill({}), current: [], remaining: 1110 } } })).feed;
  const tiles = Object.fromEntries(tilesFor(feed).all);
  assert.equal(tiles.Level, "200");
  assert.equal(tiles.Intel, "191"); // a feed has no maximum, so no "of"
  assert.equal(tiles["Solaris in wallet"], "100,015,959,405");
  assert.equal(tiles["Skill points"], "0 unspent"); // a real zero is shown as zero
  assert.equal(tiles.Journeys, "1,489 done, 1,110 left");
  for (const label of ["XP", "Health", "Hydration", "Spice addiction", "Solaris in backpack", "House credit in wallet"]) {
    assert.equal(tiles[label], undefined, label); // left out, not shown as a value
    assert.ok(tilesFor(feed).missing.includes(label), label);
  }
});
