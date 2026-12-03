import test from "node:test";
import assert from "node:assert/strict";
import { landsraad, houseStatus, gave, hasGoal, hasProgress, inFilter, countIn, tierRows, scores, FILTERS } from "../js/landsraad.js";

const tiers = [250, 500, 1000].map((threshold, i) => ({ threshold, amount: (i + 1) * 10, item: "SpiceMelange" }));
const board = (houses, known = true) => landsraad({ landsraad: { contributionsKnown: known, term: { number: "52", activeDecree: "SpecialVendorActive_Armor", electedDecree: "" }, houses } });
const sample = () => board([
  { name: "Alexin", board: 0, goal: 7000, progress: 7000, completed: true, winner: "Atreides", mine: 1200, tiers },
  { name: "Ecaz", board: 1, goal: 7000, progress: 7000, completed: true, winner: "Harkonnen", mine: 0, tiers },
  { name: "Hagal", board: 2, goal: 7000, progress: 3500, mine: 300, tiers },
  { name: "Sor", board: 3, goal: 7000, progress: 100, mine: 0, tiers },
  { name: "Wayku", board: 4, goal: 7000, progress: 7000, completed: true, mine: 50, tiers },
  { name: "Imota", board: 5, goal: 7000, progress: 10, completed: true, winner: "Fremen", mine: 0, tiers },
  { name: "Maros", goal: null, progress: null, tiers: [] },
]);

test("a house is taken, completed with no winner, or open, and 'You gave' needs a known figure above zero", () => {
  const { houses } = sample();
  assert.deepEqual(houses.map((x) => houseStatus(x).word), ["Atreides", "Harkonnen", "Open", "Open", "Completed", "Fremen", "Open"]);
  assert.equal(houseStatus(houses[4]).long, "Completed, winner not reported");
  assert.deepEqual(houses.map(gave), [true, false, true, false, true, false, false]);
  const unknown = board([{ name: "A", mine: 999, tiers }], false).houses[0];
  assert.equal(gave(unknown), false); // a stray value is not trusted without the flag, and a missing figure is not 0
});

test("the board number is the board index plus one, or the position when the feed gives none", () => {
  assert.deepEqual(sample().houses.map((x) => x.no), [1, 2, 3, 4, 5, 6, 7]);
  assert.equal(board([{ name: "A" }, { name: "B", board: 5 }, { name: "C" }]).houses.map((x) => x.no).join(), "1,6,3");
});

test("the filters are Tau's Show keys and need your contribution figure", () => {
  const { houses } = sample();
  // Alexin 1200 of 3 tiers: top tier; Ecaz 0: not started; Hagal 300 and Wayku 50: in progress; Sor 0: not started; Imota 0: not started; Maros: no figure
  assert.deepEqual(FILTERS.map(([k]) => k), ["all", "left", "new", "part", "done"]);
  assert.deepEqual(FILTERS.map(([, label]) => label), ["All", "What is left", "Not started", "In progress", "Top tier"]);
  assert.deepEqual(FILTERS.map(([k]) => countIn(houses, k)), [7, 5, 3, 2, 1]);
  assert.deepEqual(houses.filter((x) => inFilter(x, "done")).map((x) => x.name), ["Alexin"]);
  assert.deepEqual(houses.filter((x) => inFilter(x, "left")).map((x) => x.name), ["Ecaz", "Hagal", "Sor", "Wayku", "Imota"]);
  assert.equal(houses[6].state, null); // a house with no figure is in All only, never in a group
  assert.equal(inFilter(houses[6], "new"), false);
});

test("a bar needs a goal and a progress figure; a missing one is not drawn as zero", () => {
  const { houses } = sample();
  assert.equal(hasGoal(houses[2]), true);
  assert.equal(hasProgress(houses[2]), true);
  assert.equal(hasGoal(houses[6]), false);
  assert.equal(hasProgress(houses[6]), false);
  assert.equal(hasProgress({ goal: 100, progress: null }), false);
  assert.equal(hasGoal({ goal: 0, progress: 0 }), false);
});

test("tiers are done, next (not on a taken house), locked or unknown", () => {
  const { houses } = sample();
  const states = (x) => tierRows(x).rows.map((r) => r.state);
  assert.deepEqual(states(houses[2]), ["done", "next", "locked"]); // 300 given on an open house
  assert.equal(tierRows(houses[2]).next.threshold, 500);
  assert.deepEqual(states(houses[0]), ["done", "done", "done"]);
  assert.equal(tierRows(houses[0]).next, null);
  assert.deepEqual(states(houses[1]), ["locked", "locked", "locked"]); // taken by someone else with 0 given: no 'next' on a taken house
  assert.equal(tierRows(houses[1]).next, null);
  const unknown = board([{ name: "A", tiers }], false).houses[0];
  assert.deepEqual(states(unknown), ["unknown", "unknown", "unknown"]);
});

test("every board is accounted for: two factions, any other winner apart, completed with no winner apart", () => {
  const s = scores(sample().houses);
  assert.deepEqual([s.atreides, s.harkonnen, s.others, s.doneOnly], [1, 1, [["Fremen", 1]], 1]);
});

test("the term keeps the decree's id for its picture and the readable name for the words", () => {
  const t = sample().term;
  assert.equal(t.activeId, "SpecialVendorActive_Armor");
  assert.equal(t.active, "Special Vendor Active Armor");
  assert.equal(t.electedId, "");
});
