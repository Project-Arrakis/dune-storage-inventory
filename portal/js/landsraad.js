// The Landsraad board for one character. Pure functions, no DOM. A feed gives the board and your contribution to each house;
// a console gives the board only, so `mine` is null there and nothing about your contribution is guessed or shown as 0.
import { kind } from "./character.js";
import { itemName } from "./catalog.js";
import { lineOfHouse, decreeInfo } from "./reference.js";

const num = (v) => (v == null || v === "" || typeof v === "boolean" || !Number.isFinite(Number(v)) ? null : Number(v));
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");

export function landsraad(player) {
  const l = player.landsraad;
  if (!l || typeof l !== "object" || !Array.isArray(l.houses) || !l.houses.length) return null;
  const known = l.contributionsKnown === true;
  const houses = l.houses.filter((h) => h && typeof h === "object").map((h, index) => {
    const tiers = (Array.isArray(h.tiers) ? h.tiers : []).map((t) => ({ threshold: num(t?.threshold), amount: num(t?.amount), item: itemName(t?.item) })).filter((t) => t.threshold !== null).sort((a, b) => a.threshold - b.threshold);
    const mine = known ? num(h.mine) : null;
    const reached = mine === null ? null : tiers.filter((t) => mine >= t.threshold).length;
    const next = mine === null ? null : tiers.find((t) => mine < t.threshold) || null;
    const state = mine === null ? null : tiers.length && reached === tiers.length ? "Top tier" : mine > 0 ? "In progress" : "Not started";
    const board = num(h.board);
    return { name: text(h.name) || "Unnamed house", board, id: index, no: (board !== null && board >= 0 ? Math.floor(board) : index) + 1, goal: num(h.goal), progress: num(h.progress), mine, tiers, reached, next, state, winner: text(h.winner), completed: h.completed === true, special: h.special === true, line: lineOfHouse(h.name) };
  });
  const count = (s) => houses.filter((h) => h.state === s).length;
  const taken = new Map();
  for (const h of houses) if (h.winner) taken.set(h.winner, (taken.get(h.winner) || 0) + 1);
  const t = l.term && typeof l.term === "object" ? l.term : {};
  return {
    known, houses,
    term: { number: text(String(t.number ?? "")), startsAt: text(t.startsAt), endsAt: text(t.endsAt), reigning: text(t.reigningFaction), active: kind(t.activeDecree), elected: kind(t.electedDecree),
      activeId: text(t.activeDecree), electedId: text(t.electedDecree), activeInfo: decreeInfo(t.activeDecree), electedInfo: decreeInfo(t.electedDecree) },
    top: known ? count("Top tier") : null, inProgress: known ? count("In progress") : null, notStarted: known ? count("Not started") : null,
    taken: [...taken.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])), open: houses.filter((h) => !h.winner).length,
    tiersReached: known ? houses.reduce((s, h) => s + (h.reached || 0), 0) : null, tiersTotal: houses.reduce((s, h) => s + h.tiers.length, 0),
    contributed: known ? houses.reduce((s, h) => s + (h.mine || 0), 0) : null,
  };
}

// What a house is: taken (a winner is named), completed with no winner reported, or still open. Never guessed from the bar.
export const houseStatus = (x) => (x.winner ? { word: x.winner, long: `Taken by ${x.winner}` }
  : x.completed ? { word: "Completed", long: "Completed, winner not reported" } : { word: "Open", long: "Still open" });
export const isOpen = (x) => !x.winner && !x.completed;
export const isKnown = (x) => x.mine !== null;
// Tau's House filter: Undecided is a house no faction has taken (and that is not completed), Pledged a house a faction took.
export const PLEDGE_FILTERS = [["any", "All"], ["open", "Undecided"], ["taken", "Pledged"]];
export const inPledge = (x, f) => f === "any" || (f === "taken" ? !!x.winner : !x.winner && !x.completed);
// Tau's list sorts: Square, House, Pledged to, Your progress, Tiers, Next tier. A house with no figure (null) always goes last, in either
// direction, and is never treated as 0 earned. A house with no next tier (taken, or all tiers earned) sorts after one that has one.
// The tie is always the name, so the order is stable.
export const SORTS = ["position", "house", "status", "state", "tiers", "next"];
const STATE_RANK = { "Not started": 0, "In progress": 1, "Top tier": 2 };
const sortKey = (x, col) => {
  switch (col) {
    case "position": return x.no;
    case "status": return x.winner ? (x.winner === "Atreides" ? 0 : x.winner === "Harkonnen" ? 1 : 2) : x.completed ? 3 : 4;
    case "state": return x.state === null ? null : STATE_RANK[x.state];
    case "tiers": return x.reached === null ? null : x.reached;
    case "next": return x.mine === null ? null : x.next && !x.winner ? x.next.threshold - x.mine : 1e9;
    default: return x.name;
  }
};
export const GROUPS = [["none", "None"], ["spec", "By specialization"]];
export const groupOf = (x, g) => (g === "spec" ? x.line || "" : "");
// A new array. With a group the group heading comes first (alphabetical, houses with no line last), then the chosen sort inside it.
export function sortHouses(houses, o) {
  const col = SORTS.includes(o && o.sort) ? o.sort : "position", desc = !!o && o.dir === "desc", g = o && o.group === "spec" ? "spec" : "none";
  return houses.slice().sort((x, y) => {
    if (g !== "none") { const d = (groupOf(x, g) || "\uffff").localeCompare(groupOf(y, g) || "\uffff", "en"); if (d) return d; }
    const a = sortKey(x, col), b = sortKey(y, col);
    if ((a === null) !== (b === null)) return a === null ? 1 : -1;
    let c = a === null ? 0 : typeof a === "string" ? a.localeCompare(b, "en") : a - b;
    if (desc) c = -c;
    return c || x.name.localeCompare(y.name, "en") || x.id - y.id;
  });
}
// "You gave N" is shown only for a figure that is known and above zero: a missing figure is never drawn as 0.
export const gave = (x) => x.mine !== null && x.mine > 0;
export const hasGoal = (x) => Number.isFinite(x.goal) && x.goal > 0;
export const hasProgress = (x) => hasGoal(x) && x.progress !== null;

// Tau's Show keys: All, What is left (every house not at its top tier), Not started, In progress, Top tier. They need your contribution
// figure, so a house with none is in All only.
export const FILTERS = [["all", "All"], ["left", "What is left"], ["new", "Not started"], ["part", "In progress"], ["done", "Top tier"]];
const STATE_KEY = { "Not started": "new", "In progress": "part", "Top tier": "done" };
export const inFilter = (x, filter) => filter === "all" || (x.state !== null && (filter === "left" ? x.state !== "Top tier" : STATE_KEY[x.state] === filter));
export const countIn = (houses, filter) => houses.filter((x) => inFilter(x, filter)).length;

// The reward tiers of one house with where the player stands on each: done, next (the first one not yet met, on a house nobody
// has taken), locked, or unknown (the source does not say what the player gave). Worked out here, not read from the feed.
export function tierRows(x) {
  const next = x.mine !== null && !x.winner ? x.tiers.find((t) => x.mine < t.threshold) || null : null;
  return { next, rows: x.tiers.map((t) => ({ tier: t, state: x.mine === null ? "unknown" : x.mine >= t.threshold ? "done" : t === next ? "next" : "locked" })) };
}

// Houses taken by each faction. Atreides and Harkonnen are the two the page has a colour for; any other winner is listed apart,
// as are houses completed with no winner named, so the totals always add up to the board.
export function scores(houses) {
  const by = (f) => houses.filter((x) => x.winner === f).length;
  const others = new Map();
  for (const x of houses) if (x.winner && x.winner !== "Atreides" && x.winner !== "Harkonnen") others.set(x.winner, (others.get(x.winner) || 0) + 1);
  return { atreides: by("Atreides"), harkonnen: by("Harkonnen"), others: [...others.entries()], doneOnly: houses.filter((x) => x.completed && !x.winner).length };
}

// ---- Tau's Imperial banner: who holds the Sysselraad, worked out from the 25 houses --------------------------------------------------
// The game gives the Sysselraad to a faction with a line of five houses (any row, column or diagonal of the 5 by 5 board) or with 13 or
// more of the 25. Neither the save nor the feed records a vote, so this is the same rule worked out from the owners, and the page says
// so. A count is only ever called a count. The board must be complete (25 houses at 25 different positions) or nothing is worked out.
export const SIZE = 25;
const FACTIONS = { Atreides: "a", Harkonnen: "h" };
export const FACTION_OF = { a: "Atreides", h: "Harkonnen" };
const LINES_OF_FIVE = (() => {
  const out = [];
  for (let i = 0; i < 5; i++) { out.push([0, 1, 2, 3, 4].map((j) => i * 5 + j), [0, 1, 2, 3, 4].map((j) => j * 5 + i)); }
  out.push([0, 6, 12, 18, 24], [4, 8, 12, 16, 20]);
  return out;
})();

// How many of the twelve lines each faction can still make, as Tau counts them: every line that is neither held, nor blocked (houses of both
// factions on it), nor unreadable. A line nothing is claimed on counts for both factions. With a house that cannot be read no number is given.
export function linesLeft(owners) {
  let a = 0, h = 0, exact = true;
  for (const line of LINES_OF_FIVE) {
    const own = line.map((i) => owners[i]);
    if (own.some((o) => o !== "a" && o !== "h" && o !== "open")) { exact = false; continue; }
    const na = own.filter((o) => o === "a").length, nh = own.filter((o) => o === "h").length;
    if (na > 0 && nh > 0) continue;               // blocked
    if (na === 5 || nh === 5) continue;           // held
    if (nh === 0) a++;
    if (na === 0) h++;
  }
  return { a, h, exact };
}

export function sysselraad(houses) {
  const seats = new Array(SIZE).fill(null);
  let placed = 0;
  for (const x of houses) {
    const at = x.board;
    if (Number.isInteger(at) && at >= 0 && at < SIZE && seats[at] === null) { seats[at] = x; placed++; }
  }
  if (houses.length !== SIZE || placed !== SIZE) return { state: "unavailable", why: `Board incomplete: ${placed} of ${SIZE} houses readable`, counts: null, seats: null };
  // an owner is read strictly: a winner that is one of the two factions, none and not completed (open); anything else cannot be read
  const owner = (x) => (Object.hasOwn(FACTIONS, x.winner) ? FACTIONS[x.winner] : !x.winner && !x.completed ? "open" : "unknown");
  const owners = seats.map(owner);
  const counts = { a: owners.filter((o) => o === "a").length, h: owners.filter((o) => o === "h").length, open: owners.filter((o) => o === "open").length, unknown: owners.filter((o) => o === "unknown").length };
  const qualifies = (f) => {
    const routes = [];
    if (LINES_OF_FIVE.some((line) => line.every((i) => owners[i] === f))) routes.push("five in a line");
    if (counts[f] >= 13) routes.push("13 houses");
    return routes;
  };
  const q = ["a", "h"].map((f) => ({ faction: f, routes: qualifies(f) })).filter((x) => x.routes.length);
  const base = { counts, seats: owners, lines: linesLeft(owners) };
  if (q.length === 2) return { ...base, state: "undecidable", why: "Both factions qualify, so it cannot be decided from this data" };
  if (q.length === 1) return { ...base, state: "secured", winner: q[0].faction, how: q[0].routes.join(" and "), maybe: counts.unknown > 0 };
  if (counts.unknown) return { ...base, state: "undecidable", why: `${counts.unknown} ${counts.unknown === 1 ? "house" : "houses"} could not be read` };
  return { ...base, state: "contested" };
}

// "Harkonnen lead 11 to 4 · 10 houses open", the count line of a contested board.
export function standing(c) {
  const tail = `${c.open} ${c.open === 1 ? "house" : "houses"} open`;
  if (c.a === c.h) return `House count even at ${c.a} · ${tail}`;
  return `${c.a > c.h ? "Atreides" : "Harkonnen"} lead ${Math.max(c.a, c.h)} to ${Math.min(c.a, c.h)} · ${tail}`;
}

// What the "Next term's decree" row says: a decree that was elected, or in words why there is none yet. The feed has the elected decree
// (a decree id) and the reigning faction; neither is simply not reported; a faction with none elected has swayed it.
export function nextTerm(term) {
  if (term.elected) return { kind: "decree", id: term.electedId, info: term.electedInfo, label: term.elected };
  if (!term.reigning) return { kind: "unknown", text: "Not reported" }; // the feed gives no word for "still divided", so nothing is said that it did not say
  return { kind: "swayed", text: `${term.reigning} have swayed the Landsraad; their decree is yet to be chosen` };
}
