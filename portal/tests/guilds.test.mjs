import test from "node:test";
import assert from "node:assert/strict";
import { guilds } from "../js/guilds.js";

const ds = (id, character, server, guild, overviewGuild) => ({ id, feed: { server: { name: server }, player: { overview: { characterName: character, guild: overviewGuild }, guild } } });
const roster = [{ name: "Ann", role: "Leader", level: 60, status: "Online" }, { name: "Cy", role: "Member", level: 20, status: "Offline" }, { name: "Di", role: "Member", status: "Online" }];

test("two characters in one guild on one server share a card; the same name on another server is another guild", () => {
  const g = guilds([
    ds("d1", "Ann", "North", { name: "Walkers", role: "Leader", membershipCount: 3, members: roster }),
    ds("d2", "Ann Alt", "North", { name: "walkers", role: "Member", membershipCount: 3, members: roster }),
    ds("d3", "Ann", "South", { name: "Walkers", role: "Member", membershipCount: 9, onlineMembers: ["X", "Y"] }),
  ]);
  assert.equal(g.cards.length, 2);
  const north = g.cards.find((c) => c.server === "North");
  assert.deepEqual(north.mine, [{ character: "Ann", role: "Leader" }, { character: "Ann Alt", role: "Member" }]);
  assert.equal(north.total, 3);
  assert.equal(north.online, 2);
  assert.deepEqual(north.roles, [["Member", 2], ["Leader", 1]]);
  const south = g.cards.find((c) => c.server === "South");
  assert.equal(south.total, 9);
  assert.equal(south.online, 2);
  assert.deepEqual(south.onlineNames, ["X", "Y"]);
  assert.deepEqual(south.roster, []);
});

test("the roster marks the owner's own characters and keeps level missing as null", () => {
  const north = guilds([ds("d1", "Ann", "North", { name: "W", role: "Leader", members: roster })]).cards[0];
  assert.deepEqual(north.roster.map((m) => [m.name, m.you, m.level]), [["Ann", true, 60], ["Cy", false, 20], ["Di", false, null]]);
  assert.equal(north.total, 3); // no count given: the roster length
});

test("a character with no guild is listed, a guild known only by the overview still gets a card", () => {
  const g = guilds([ds("d1", "Ann", "North", undefined, "Walkers"), ds("d2", "Bo", "North", undefined, undefined)]);
  assert.equal(g.cards.length, 1);
  assert.equal(g.cards[0].name, "Walkers");
  assert.equal(g.cards[0].total, null);
  assert.equal(g.cards[0].online, null);
  assert.deepEqual(g.unguilded, [{ character: "Bo", server: "North" }]);
});

test("nothing missing breaks it: no data at all gives no cards", () => {
  assert.deepEqual(guilds([]), { cards: [], unguilded: [] });
  assert.equal(guilds([ds("d1", "Ann", "N", { name: "" }, "")]).cards.length, 0);
});
