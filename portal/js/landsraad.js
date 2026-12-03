// The Landsraad board for one character. Pure functions, no DOM. A feed gives the board and your contribution to each house;
// a console gives the board only, so `mine` is null there and nothing about your contribution is guessed or shown as 0.
import { kind } from "./character.js";

const num = (v) => (v == null || v === "" || typeof v === "boolean" || !Number.isFinite(Number(v)) ? null : Number(v));
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");

export function landsraad(player) {
  const l = player.landsraad;
  if (!l || typeof l !== "object" || !Array.isArray(l.houses) || !l.houses.length) return null;
  const known = l.contributionsKnown === true;
  const houses = l.houses.filter((h) => h && typeof h === "object").map((h, index) => {
    const tiers = (Array.isArray(h.tiers) ? h.tiers : []).map((t) => ({ threshold: num(t?.threshold), amount: num(t?.amount), item: kind(t?.item) })).filter((t) => t.threshold !== null).sort((a, b) => a.threshold - b.threshold);
    const mine = known ? num(h.mine) : null;
    const reached = mine === null ? null : tiers.filter((t) => mine >= t.threshold).length;
    const next = mine === null ? null : tiers.find((t) => mine < t.threshold) || null;
    const state = mine === null ? null : tiers.length && reached === tiers.length ? "Top tier" : mine > 0 ? "In progress" : "Not started";
    const board = num(h.board);
    return { name: text(h.name) || "Unnamed house", board, no: (board !== null && board >= 0 ? Math.floor(board) : index) + 1, goal: num(h.goal), progress: num(h.progress), mine, tiers, reached, next, state, winner: text(h.winner), completed: h.completed === true, special: h.special === true };
  });
  const count = (s) => houses.filter((h) => h.state === s).length;
  const taken = new Map();
  for (const h of houses) if (h.winner) taken.set(h.winner, (taken.get(h.winner) || 0) + 1);
  const t = l.term && typeof l.term === "object" ? l.term : {};
  return {
    known, houses,
    term: { number: text(String(t.number ?? "")), startsAt: text(t.startsAt), endsAt: text(t.endsAt), reigning: text(t.reigningFaction), active: kind(t.activeDecree), elected: kind(t.electedDecree),
      activeId: text(t.activeDecree), electedId: text(t.electedDecree) },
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
// "You gave N" is shown only for a figure that is known and above zero: a missing figure is never drawn as 0.
export const gave = (x) => x.mine !== null && x.mine > 0;
export const hasGoal = (x) => Number.isFinite(x.goal) && x.goal > 0;
export const hasProgress = (x) => hasGoal(x) && x.progress !== null;

export const FILTERS = ["all", "gave", "open"];
export const inFilter = (x, filter) => filter === "all" || (filter === "gave" ? gave(x) : isOpen(x));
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
