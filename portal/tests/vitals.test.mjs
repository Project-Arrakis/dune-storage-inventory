import test from "node:test";
import assert from "node:assert/strict";
import { coldTile, sunstrokeTile, iceTile, FIELDS, COLD_NOTE, SUNSTROKE_NOTE, coldNoteFor } from "../js/vitals.js";
import { tilesFor } from "../js/summary.js";
import { parseFeed } from "../js/feed.js";

const feedOf = (console_) => parseFeed(JSON.stringify({ player: { overview: { characterName: "T" }, console: console_ } })).feed;
const tileOf = (feed, label) => tilesFor(feed).all.find((t) => t[0] === label);

test("Cold is one decimal, the stage word follows in brackets with Tau's note, and the stacks only when there are some", () => {
  assert.deepEqual(coldTile({ coldLevel: 17.5 }), { value: "17.5", note: null });
  assert.deepEqual(coldTile({ coldLevel: 0 }), { value: "0.0", note: null }); // 0 is a value, not a missing one
  assert.deepEqual(coldTile({ coldLevel: 41.5, frostbiteStageName: "Cold" }), { value: "41.5 (Cold)", note: COLD_NOTE });
  assert.equal(coldTile({ coldLevel: 72, frostbiteStageName: "Deep Cold", frostbiteStacks: 1 }).value, "72.0 (Deep Cold), 1 frostbite stack");
  assert.equal(coldTile({ coldLevel: 72, frostbiteStageName: "Deep Cold", frostbiteStacks: 3 }).value, "72.0 (Deep Cold), 3 frostbite stacks");
  assert.equal(coldTile({ coldLevel: 5, frostbiteStacks: 0 }).value, "5.0"); // no suffix at 0
  assert.equal(coldTile({ coldLevel: 5, frostbiteStageName: "   " }).value, "5.0");
  assert.deepEqual(coldTile({ coldLevel: 17.5, frostbiteStageName: "None" }), { value: "17.5", note: null }); // stage 0 has no bracket and no note, as in Tau
  assert.equal(coldTile({ coldLevel: 5, frostbiteStacks: 0.4 }).value, "5.0"); // a stack count is whole or not a figure
  assert.equal(coldTile({ coldLevel: 5, frostbiteStacks: 2 }).value, "5.0, 2 frostbite stacks");
  assert.match(COLD_NOTE, /^Estimate: the stage is guessed .*Cold from 33, Deep Cold from 70, Frostbite from 100/);
});

test("the cold note is Tau's estimate note unless the console gives a maximum and says it is not a guess", () => {
  const base = { coldLevel: 41.5, frostbiteStageName: "Cold", maxColdLevel: 120 };
  assert.equal(coldTile({ ...base, maxColdLevelEstimated: true }).note, COLD_NOTE);
  assert.equal(coldTile(base).note, COLD_NOTE); // no word on it: treated as a guess
  assert.equal(coldTile({ ...base, maxColdLevelEstimated: false }).note, "The stage is the console’s, worked out from the level and a maximum of 120.");
  assert.equal(coldNoteFor(120), coldTile({ ...base, maxColdLevelEstimated: false }).note);
  assert.equal(coldTile({ coldLevel: 41.5, frostbiteStageName: "Cold", maxColdLevelEstimated: false }).note, COLD_NOTE); // no maximum to name
});

test("no cold level means no tile, never 0; a stage or stacks alone do not make one", () => {
  for (const c of [{}, { coldLevel: null }, { coldLevel: "" }, { coldLevel: true }, { coldLevel: "x" }, { coldLevel: -3 }, { coldLevel: "0x1A" }, { frostbiteStageName: "Cold", frostbiteStacks: 2 }, { maxColdLevel: 100 }]) assert.equal(coldTile(c), null, JSON.stringify(c));
});

test("Sunstroke reads 'x of 100' and active or not active, with no flag text when there is no flag, and the game's 100 when the data gives no end", () => {
  assert.equal(sunstrokeTile({ heatExhaustion: 0, maxHeatExhaustion: 100, sunstroke: false }).value, "0.0 of 100, not active");
  assert.equal(sunstrokeTile({ heatExhaustion: 100, maxHeatExhaustion: 100, sunstroke: true }).value, "100.0 of 100, active");
  assert.equal(sunstrokeTile({ heatExhaustion: 12.25, maxHeatExhaustion: 100 }).value, "12.3 of 100"); // no flag: no flag text, never "not active"
  assert.equal(sunstrokeTile({ heatExhaustion: 3 }).value, "3.0 of 100");
  assert.equal(sunstrokeTile({ heatExhaustion: 3, sunstroke: "yes" }).value, "3.0 of 100"); // only a real boolean is a flag
  assert.equal(sunstrokeTile({ heatExhaustion: 3 }).note, SUNSTROKE_NOTE);
  // no bar value: the flag stands alone, as in Tau, with no note; neither means no tile
  assert.deepEqual(sunstrokeTile({ sunstroke: true }), { value: "active", note: null });
  assert.deepEqual(sunstrokeTile({ sunstroke: false }), { value: "not active", note: null });
  assert.equal(sunstrokeTile({ heatExhaustion: 5, maxHeatExhaustion: 0 }).value, "5.0 of 100"); // an end of 0 or less is no end
  assert.equal(sunstrokeTile({ heatExhaustion: 5, maxHeatExhaustion: -5 }).value, "5.0 of 100");
  for (const c of [{}, { heatExhaustion: null }, { heatExhaustion: "" }, { heatExhaustion: -2 }, { sunstroke: "yes" }]) assert.equal(sunstrokeTile(c), null, JSON.stringify(c));
});

test("Ice in backpack is a whole number with thousands separators, 0 when none, and absent when the data has none", () => {
  assert.equal(iceTile({ iceBackpack: 4210 }).value, "4,210");
  assert.equal(iceTile({ iceBackpack: 0 }).value, "0");
  assert.equal(iceTile({ iceBackpack: 1234567 }).value, "1,234,567");
  for (const c of [{}, { iceBackpack: null }, { iceBackpack: -3 }, { iceBackpack: "" }, { iceBackpack: false }, { iceBackpack: 4210.7 }, { iceBackpack: "0x1A" }, { iceBackpack: " 12 " }, { iceBackpack: "1e3" }]) assert.equal(iceTile(c), null, JSON.stringify(c));
  assert.equal(iceTile({ iceBackpack: "12" }).value, "12"); // plain decimal text from an older save
});

test("the summary puts Cold and Sunstroke after Hydration, Ice right after Solaris in backpack, and names what is missing", () => {
  const full = feedOf({ hydration: 90, maxHydration: 100, spiceAddiction: 1, maxSpiceAddiction: 10, solarisBackpack: 5, iceBackpack: 9, coldLevel: 20, heatExhaustion: 1, sunstroke: false });
  const labels = tilesFor(full).all.map((t) => t[0]);
  assert.equal(labels[labels.indexOf("Hydration") + 1], "Cold");
  assert.equal(labels[labels.indexOf("Hydration") + 2], "Sunstroke");
  assert.equal(labels[labels.indexOf("Solaris in backpack") + 1], "Ice in backpack");
  const bare = feedOf({ solarisBackpack: 5 });
  assert.equal(tileOf(bare, "Cold"), undefined);
  for (const l of ["Cold", "Sunstroke", "Ice in backpack"]) assert.ok(tilesFor(bare).missing.includes(l), l);
  assert.equal(tileOf(full, "Cold")[3], null); // no stage word, so no note
  const staged = feedOf({ coldLevel: 41.5, frostbiteStageName: "Cold" });
  assert.equal(tileOf(staged, "Cold")[3], COLD_NOTE);
});

test("the field names are in one table", () => {
  assert.deepEqual(FIELDS, { cold: "coldLevel", maxCold: "maxColdLevel", maxColdEstimated: "maxColdLevelEstimated", stageName: "frostbiteStageName", stacks: "frostbiteStacks", heat: "heatExhaustion", maxHeat: "maxHeatExhaustion", sunstroke: "sunstroke", ice: "iceBackpack" }); // the collector's literal names
  assert.equal(coldTile({ coldLevel: 3.5 }).value, "3.5");
  assert.equal(iceTile({ iceBackpack: 9 }).value, "9");
});
