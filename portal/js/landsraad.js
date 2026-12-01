// The Landsraad board for one character. Pure functions, no DOM. A feed gives the board and your contribution to each house;
// a console gives the board only, so `mine` is null there and nothing about your contribution is guessed or shown as 0.
import { kind } from "./character.js";

const num = (v) => (v == null || v === "" || typeof v === "boolean" || !Number.isFinite(Number(v)) ? null : Number(v));
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");

export function landsraad(player) {
  const l = player.landsraad;
  if (!l || typeof l !== "object" || !Array.isArray(l.houses) || !l.houses.length) return null;
  const known = l.contributionsKnown === true;
  const houses = l.houses.filter((h) => h && typeof h === "object").map((h) => {
    const tiers = (Array.isArray(h.tiers) ? h.tiers : []).map((t) => ({ threshold: num(t?.threshold), amount: num(t?.amount), item: kind(t?.item) })).filter((t) => t.threshold !== null).sort((a, b) => a.threshold - b.threshold);
    const mine = known ? num(h.mine) : null;
    const reached = mine === null ? null : tiers.filter((t) => mine >= t.threshold).length;
    const next = mine === null ? null : tiers.find((t) => mine < t.threshold) || null;
    const state = mine === null ? null : tiers.length && reached === tiers.length ? "Top tier" : mine > 0 ? "In progress" : "Not started";
    return { name: text(h.name) || "Unnamed house", goal: num(h.goal), progress: num(h.progress), mine, tiers, reached, next, state, winner: text(h.winner), completed: h.completed === true, special: h.special === true };
  });
  const count = (s) => houses.filter((h) => h.state === s).length;
  const taken = new Map();
  for (const h of houses) if (h.winner) taken.set(h.winner, (taken.get(h.winner) || 0) + 1);
  const t = l.term && typeof l.term === "object" ? l.term : {};
  return {
    known, houses,
    term: { number: text(String(t.number ?? "")), startsAt: text(t.startsAt), endsAt: text(t.endsAt), reigning: text(t.reigningFaction), active: kind(t.activeDecree), elected: kind(t.electedDecree) },
    top: known ? count("Top tier") : null, inProgress: known ? count("In progress") : null, notStarted: known ? count("Not started") : null,
    taken: [...taken.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])), open: houses.filter((h) => !h.winner).length,
    tiersReached: known ? houses.reduce((s, h) => s + (h.reached || 0), 0) : null, tiersTotal: houses.reduce((s, h) => s + h.tiers.length, 0),
    contributed: known ? houses.reduce((s, h) => s + (h.mine || 0), 0) : null,
  };
}
