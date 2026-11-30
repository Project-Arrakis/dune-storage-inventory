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
