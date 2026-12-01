import test from "node:test";
import assert from "node:assert/strict";
import { currency } from "../js/currency.js";

const ds = (id, character, server, wallet, person = "") => ({ id, feed: { server: { name: server }, person, observedAt: "2026-11-30T10:00:00Z", player: { overview: { characterName: character }, wallet } } });

test("per character, per server, per person and combined; Solaris and Intel stay apart", () => {
  const c = currency([
    ds("d1", "Ann", "North", { solaris: 100, intel: 5 }, "Ann family"),
    ds("d2", "Ann Two", "South", { solaris: 40, intel: 1 }, "Ann family"),
    ds("d3", "Bo", "North", { solaris: 10, intel: 2 }),
  ]);
  assert.deepEqual(c.combined, { solaris: 150, intel: 8 });
  assert.deepEqual(c.byServer.map((g) => [g.label, g.characters, g.solaris, g.intel]), [["North", 2, 110, 7], ["South", 1, 40, 1]]);
  assert.deepEqual(c.byPerson.map((g) => [g.label, g.characters, g.solaris, g.byName]), [["Ann family", 2, 140, false], ["Bo", 1, 10, true]]);
  assert.equal(c.showPeople, true);
});

test("a missing wallet is not zero: it is left out of the sums and counted", () => {
  const c = currency([ds("d1", "Ann", "North", { solaris: 100 }), ds("d2", "Bo", "North", undefined), ds("d3", "Cy", "South", { solaris: null, intel: "" })]);
  assert.deepEqual(c.combined, { solaris: 100, intel: null });
  assert.equal(c.unreported, 2);
  assert.equal(c.byServer.find((g) => g.label === "South").solaris, null);
});

test("characters with the same name on two servers are one person unless a person key splits them", () => {
  const same = currency([ds("d1", "Ann", "North", { solaris: 1 }), ds("d2", "ann", "South", { solaris: 2 })]);
  assert.equal(same.byPerson.length, 1);
  assert.equal(same.byPerson[0].byName, true);
  const split = currency([ds("d1", "Ann", "North", { solaris: 1 }, "First"), ds("d2", "Ann", "South", { solaris: 2 }, "Second")]);
  assert.equal(split.byPerson.length, 2);
  assert.equal(split.showPeople, false);
});

test("servers are told apart by name ignoring case, and the same server twice is one row", () => {
  const c = currency([ds("d1", "A", "North", { solaris: 1 }), ds("d2", "B", "NORTH", { solaris: 2 })]);
  assert.equal(c.byServer.length, 1);
  assert.equal(c.byServer[0].solaris, 3);
});

test("text where a number should be does not reach the sums", () => {
  const c = currency([ds("d1", "A", "N", { solaris: "12abc", intel: "7" })]);
  assert.deepEqual(c.combined, { solaris: null, intel: 7 });
});
