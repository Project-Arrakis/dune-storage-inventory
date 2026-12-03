import test from "node:test";
import assert from "node:assert/strict";
import { landsraad, sysselraad, standing, nextTerm, linesLeft, inPledge, PLEDGE_FILTERS, sortHouses, groupOf } from "../js/landsraad.js";
import { skills, tracks } from "../js/character.js";
import { lineOfHouse, housesOfLine, decreeInfo, LINES, XP_CAP } from "../js/reference.js";

// A complete 5 by 5 board: `owners` is a string of 25 letters by board position (a Atreides, h Harkonnen, . open, x completed with no winner).
const full = (owners) => landsraad({ landsraad: { contributionsKnown: true, term: { number: "7" }, houses: [...owners].map((o, i) => ({
  name: `H${i}`, board: i, goal: 100, progress: o === "." ? 10 : 100, completed: o !== ".", winner: o === "a" ? "Atreides" : o === "h" ? "Harkonnen" : null, mine: 0, tiers: [] })) } });
const decide = (owners) => sysselraad(full(owners.padEnd(25, ".")).houses); // a short string is open from there on

test("the Sysselraad is worked out from the houses with Tau's rule: a line of five or 13 houses", () => {
  const count = decide("aaaa.h....h.......h");
  assert.equal(count.state, "contested");
  assert.deepEqual([count.counts.a, count.counts.h, count.counts.open], [4, 3, 18]);
  assert.equal(standing(count.counts), "Atreides lead 4 to 3 · 18 houses open");
  const row = decide("aaaaa"); // the whole first row
  assert.deepEqual([row.state, row.winner, row.how], ["secured", "a", "five in a line"]);
  const column = decide("h....h....h....h....h"); // 0, 5, 10, 15, 20
  assert.deepEqual([column.state, column.winner, column.how], ["secured", "h", "five in a line"]);
  const diag = decide("h.....h.....h.....h.....h");
  assert.deepEqual([diag.state, diag.winner], ["secured", "h"]);
  const anti = decide("....h...h...h...h...h");
  assert.deepEqual([anti.state, anti.winner], ["secured", "h"]);
  const twelve = decide("aaaa.aaaa.aaaa."); // 12 houses and no line of five
  assert.deepEqual([twelve.state, twelve.counts.a], ["contested", 12]);
  const thirteen = decide("aaaa.aaaa.aaaa.a"); // 13, and still no line
  assert.deepEqual([thirteen.state, thirteen.how, thirteen.counts.a], ["secured", "13 houses", 13]);
  assert.equal(decide("aaaaahhhhh").state, "undecidable"); // both hold a line
  assert.equal(decide("aaaaahhhhh").why, "Both factions qualify, so it cannot be decided from this data");
  const maybe = decide("aaaaa" + ".".repeat(19) + "x");
  assert.deepEqual([maybe.state, maybe.maybe], ["secured", true]); // an unreadable house may change the outcome
  const unread = decide("aaaa" + ".".repeat(20) + "x");
  assert.deepEqual([unread.state, unread.why], ["undecidable", "1 house could not be read"]);
});

test("a board that is not complete gets no count and no verdict", () => {
  const short = landsraad({ landsraad: { houses: [{ name: "Alexin", board: 0 }, { name: "Ecaz", board: 1 }] } });
  const r = sysselraad(short.houses);
  assert.equal(r.state, "unavailable");
  assert.equal(r.why, "Board incomplete: 2 of 25 houses readable");
  const dup = landsraad({ landsraad: { houses: [...Array(25)].map((_, i) => ({ name: `H${i}`, board: i === 24 ? 0 : i })) } });
  assert.equal(sysselraad(dup.houses).state, "unavailable"); // two houses at one position
});

test("the count line says even, a lead, and one house or many", () => {
  assert.equal(standing({ a: 3, h: 3, open: 19 }), "House count even at 3 · 19 houses open");
  assert.equal(standing({ a: 12, h: 12, open: 1 }), "House count even at 12 · 1 house open");
  assert.equal(standing({ a: 1, h: 4, open: 20 }), "Harkonnen lead 4 to 1 · 20 houses open");
});

test("next term's decree is the elected one, or says why there is none", () => {
  const t = (term) => landsraad({ landsraad: { houses: [{ name: "A" }], term } }).term;
  assert.equal(nextTerm(t({ electedDecree: "RangedDamageIncreased", reigningFaction: "Atreides" })).info.name, "In Honor of the Fallen (Ranged)");
  assert.equal(nextTerm(t({})).text, "Not reported"); // the feed gives no word for "still divided"
  assert.equal(nextTerm(t({ reigningFaction: "Harkonnen" })).text, "Harkonnen have swayed the Landsraad; their decree is yet to be chosen");
});

test("reference tables: five houses to a line, decree names from the game's table, nothing looked up by an unlisted key", () => {
  assert.deepEqual(LINES, ["Crafting", "Gathering", "Exploration", "Combat", "Sabotage"]);
  for (const line of LINES) assert.equal(housesOfLine(line).length, 5, line);
  assert.equal(lineOfHouse("Alexin"), "Crafting");
  assert.equal(lineOfHouse("House Mikkarol"), "Combat");
  assert.equal(lineOfHouse("DA_HouseSpinette"), "Sabotage");
  for (const bad of ["constructor", "__proto__", "Example Atrea", "", undefined]) assert.equal(lineOfHouse(bad), "", String(bad));
  assert.deepEqual(decreeInfo("SpecialVendorActive_Vehicles"), { name: "Exclusive Vehicle Import Rights", effect: "Access to a Landsraad Vehicle Vendor" });
  assert.equal(decreeInfo("MeleeDamageIncreased").name, "In Honor of the Fallen (Melee)");
  for (const bad of ["constructor", "__proto__", "Special Vendor Active Armor", "SpecialVendorActive", "", null]) assert.equal(decreeInfo(bad), null, String(bad));
  assert.equal(XP_CAP, 44182);
});

test("skills are grouped by school only when the dataset names the school; otherwise by type as before", () => {
  const rows = [{ name: "A", type: "Ability", rank: 1, maxRank: 3, school: "Trooper" }, { name: "B", type: "Passive", rank: 0, maxRank: 1, school: "BeneGesserit" },
    { name: "C", type: "Ability", rank: 2, maxRank: 2 }, { name: "D", type: "Ability", rank: 1, maxRank: 1, school: "Mentat" }, { name: "E", rank: null, school: "Nope" }];
  const s = skills({ specializations: { skills: rows, unspentSkillPoints: 3 }, console: { totalSkillPoints: 65 } });
  assert.equal(s.bySchool, true);
  assert.deepEqual(s.groups.map((g) => g.key), ["Trooper", "Mentat", "BeneGesserit", "Other"]); // Tau's order, unknown last
  assert.deepEqual(s.groups.map((g) => g.type), ["Trooper", "Mentat", "Bene Gesserit", "Other"]);
  assert.deepEqual(s.groups.map((g) => g.school), ["Trooper", "Mentat", "BeneGesserit", ""]);
  assert.deepEqual([s.earned, s.spent, s.unspent], [65, null, 3]); // spent is never worked out
  assert.deepEqual(s.groups[3].skills.map((k) => k.name), ["C", "E"]);
  const typed = skills({ specializations: { skills: rows.map(({ school, ...k }) => k) } });
  assert.equal(typed.bySchool, false);
  assert.deepEqual(typed.groups.map((g) => g.key), ["Ability", "Other", "Passive"]);
  assert.deepEqual(typed.groups.map((g) => g.school), ["", "", ""]);
});

test("a track order and the lane words do not depend on the order the dataset gives", () => {
  const t = tracks({ specializations: { tracks: [{ name: "Combat", level: 100, xp: 44182, keystones: 41, keystoneTotal: 41 }, { name: "Crafting", level: 3, xp: 5, keystones: 0, keystoneTotal: 41 }] } });
  assert.equal(t.atTop, 1);
  assert.deepEqual(t.keystones, { have: 41, total: 82 });
});

test("a negative rank or max rank is not a value, and houses with colliding numbers keep their own index", () => {
  const s = skills({ specializations: { skills: [{ name: "A", type: "Ability", rank: -1, maxRank: 3 }, { name: "B", type: "Ability", rank: 2, maxRank: -5 }, { name: "C", type: "Ability", rank: 1, maxRank: 3 }] } });
  const byName = Object.fromEntries(s.groups[0].skills.map((k) => [k.name, k]));
  assert.equal(byName.A.rank, null);
  assert.equal(byName.B.maxRank, null);
  assert.equal(s.groups[0].known, 2);
  assert.equal(s.unknown, 1);
  const l = landsraad({ landsraad: { contributionsKnown: true, term: {}, houses: [{ name: "A" }, { name: "B", board: 0 }, { name: "C", board: 1.5 }] } });
  assert.equal(new Set(l.houses.map((x) => x.no)).size < 3, true); // the shown numbers do collide
  assert.deepEqual(l.houses.map((x) => x.id), [0, 1, 2]); // the key does not
});

test("lines of five still possible: neither held, nor blocked, nor unreadable; an empty line counts for both; unreadable houses give no number", () => {
  const open = Array(25).fill("open");
  assert.deepEqual(linesLeft(open), { a: 12, h: 12, exact: true });
  const split = open.slice(); split[0] = "a"; split[1] = "h"; // row 0 is blocked; column 1 is Harkonnen's only
  assert.deepEqual(linesLeft(split), { a: 10, h: 9, exact: true });
  const held = open.slice(); for (let i = 0; i < 5; i++) held[i] = "a"; // a held line is not "still possible"
  assert.deepEqual(linesLeft(held), { a: 11, h: 4, exact: true });
  const bad = open.slice(); bad[3] = "x";
  assert.equal(linesLeft(bad).exact, false);
  assert.equal(decide("aaaa.h....h.......h").lines.exact, true); // the board's own reading carries it
  assert.equal(sysselraad([]).lines, undefined); // no complete board, no count
});

test("the House filter: Undecided is a house nobody took and that is not completed, Pledged one a faction took", () => {
  assert.deepEqual(PLEDGE_FILTERS.map((f) => f[1]), ["All", "Undecided", "Pledged"]);
  const open = { winner: "", completed: false }, taken = { winner: "Atreides", completed: true }, unreadable = { winner: "", completed: true };
  assert.deepEqual([open, taken, unreadable].map((x) => inPledge(x, "any")), [true, true, true]);
  assert.deepEqual([open, taken, unreadable].map((x) => inPledge(x, "open")), [true, false, false]);
  assert.deepEqual([open, taken, unreadable].map((x) => inPledge(x, "taken")), [false, true, false]);
});

test("points spent: added up per school only when every skill gives its own, never as 0 when one is missing", () => {
  const give = (list) => skills({ specializations: { skills: list } });
  const a = give([{ name: "A", type: "Ability", rank: 1, maxRank: 3, pointsSpent: 2, school: "Trooper" }, { name: "B", type: "Passive", rank: 0, maxRank: 3, pointsSpent: 0, school: "Trooper" }]);
  assert.equal(a.groups[0].spent, 2);
  const b = give([{ name: "A", type: "Ability", rank: 1, maxRank: 3, pointsSpent: 2, school: "Trooper" }, { name: "B", type: "Passive", rank: 0, maxRank: 3, school: "Trooper" }]);
  assert.equal(b.groups[0].spent, null);
  const c = give([{ name: "A", type: "Ability", rank: 1, maxRank: 3, pointsSpent: -4, school: "Trooper" }]);
  assert.equal(c.groups[0].spent, null); // a negative number is a bad number, not a value
  assert.equal(skills({ specializations: { spentSkillPoints: 24, skills: [{ name: "A" }] } }).spent, 24);
  assert.equal(skills({ specializations: { skills: [{ name: "A" }] } }).spent, null);
});

test("sortHouses: Tau's list sorts, ties by name, a house with no figure never sorts as 0 earned, groups come first with no line last", () => {
  const mk = (name, no, o = {}) => ({ id: no, name, no, winner: "", completed: false, state: null, reached: null, next: null, mine: null, line: "", ...o });
  const hs = [mk("Zed", 1, { line: "Crafting", state: "Top tier", reached: 5, mine: 9 }), mk("Abe", 2, { line: "", state: "Not started", reached: 0, mine: 0, next: { threshold: 100 } }),
    mk("Moe", 3, { line: "Combat", winner: "Harkonnen" }), mk("Kay", 4, { line: "Combat", winner: "Atreides", state: "In progress", reached: 2, mine: 50, next: { threshold: 80 } })];
  const names = (o) => sortHouses(hs, o).map((x) => x.name);
  assert.deepEqual(names({}), ["Zed", "Abe", "Moe", "Kay"]);
  assert.deepEqual(names({ sort: "house" }), ["Abe", "Kay", "Moe", "Zed"]);
  assert.deepEqual(names({ sort: "house", dir: "desc" }), ["Zed", "Moe", "Kay", "Abe"]);
  assert.deepEqual(names({ sort: "tiers" }), ["Abe", "Kay", "Zed", "Moe"]); // no figure (Moe) is not 0 earned: it goes last
  assert.deepEqual(names({ sort: "tiers", dir: "desc" }), ["Zed", "Kay", "Abe", "Moe"]); // and last again when reversed
  assert.deepEqual(names({ sort: "state", dir: "desc" }), ["Zed", "Kay", "Abe", "Moe"]);
  assert.deepEqual(names({ sort: "status" }), ["Kay", "Moe", "Abe", "Zed"]);
  assert.deepEqual(names({ sort: "next" }), ["Abe", "Kay", "Zed", "Moe"]); // 100 more; a taken house (Kay) and a finished one (Zed) have no next tier; no figure last
  assert.deepEqual(names({ sort: "next", dir: "desc" }), ["Kay", "Zed", "Abe", "Moe"]);
  assert.deepEqual(names({ sort: "nonsense" }), names({}));
  assert.deepEqual(names({ sort: "house", group: "spec" }), ["Kay", "Moe", "Zed", "Abe"]);
  assert.equal(groupOf(hs[0], "none"), "");
});
