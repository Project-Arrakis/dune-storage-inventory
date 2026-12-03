// What one character's tabs show: Bases, Vehicles, Skills and Specializations. Pure functions, no DOM. Each returns null
// when the dataset has no such section (the tab then says so) and never turns a missing value into zero.

import { lowPower, lowWater, poorCondition, lowFuel, kind, baseLabel, vehicleLabel, vehicleKind, vehicleKeys } from "./rules.js";

export { kind, vehicleKind, vehicleLabel }; // other pages import them from here

const num = (v) => (v == null || v === "" || typeof v === "boolean" || !Number.isFinite(Number(v)) ? null : Number(v));
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");
const rows = (v) => (Array.isArray(v) ? v.filter((x) => x && typeof x === "object" && !Array.isArray(x)) : null);

export function bases(player) {
  const list = rows(player.bases);
  if (!list) return null;
  return list.map((b) => {
    const tanks = rows(b.waterContainers);
    const stored = tanks ? tanks.map((t) => num(t.stored)) : [];
    const capacity = tanks ? tanks.map((t) => num(t.capacity)) : [];
    const known = tanks && tanks.length && stored.every((n) => n !== null) && capacity.every((n) => n !== null);
    const sum = (a) => a.reduce((x, y) => x + y, 0);
    return {
      name: baseLabel(b),
      type: text(b.type), map: text(b.map), ownership: text(b.ownership),
      buildings: num(b.buildingCount), generators: num(b.generatorCount), runtime: num(b.generatorRuntimeSeconds),
      water: known && sum(capacity) > 0 ? { stored: sum(stored), capacity: sum(capacity), percent: (sum(stored) / sum(capacity)) * 100 } : null,
      lowPower: lowPower(b), lowWater: lowWater(b), // the same rules as the alert lines
    };
  });
}

export function vehicles(player) {
  const list = rows(player.vehicles);
  if (!list) return null;
  return list.map((v) => ({
    name: vehicleLabel(v), type: vehicleKind(v.type) || "Vehicle", art: vehicleKeys(v.type), map: text(v.map),
    condition: num(v.condition_percent), estimated: v.condition_estimated === true, fuel: num(v.fuel_percent),
    poor: poorCondition(v), lowFuel: lowFuel(v),
  }));
}

// Tau's skill schools in its order. The dataset names the school of a skill only when the console's skill catalog was joined in; a
// skill with no school (or a school this list does not hold) goes to Other. Without any school in the dataset the skills are grouped
// by their type (Ability, Passive, ...) as before, so the tab never invents a school.
export const SCHOOLS = [["Trooper", "Trooper"], ["Mentat", "Mentat"], ["Planetologist", "Planetologist"], ["BeneGesserit", "Bene Gesserit"], ["Swordmaster", "Swordmaster"]];
// a rank is a count: a negative one is a bad number, not a value, so it is not reported (as tracks() does)
const count = (v) => { const n = num(v); return n !== null && n >= 0 ? n : null; };
const schoolKey = (v) => SCHOOLS.find(([k]) => k.toLowerCase() === String(v ?? "").replace(/[^A-Za-z]/g, "").toLowerCase()) || null;

// Skills grouped by school (or by type), each group sorted by name, so a skill stays where you look for it.
export function skills(player) {
  const s = player.specializations;
  const list = s && typeof s === "object" ? rows(s.skills) : null;
  if (!list) return null;
  const bySchool = list.some((k) => schoolKey(k.school));
  const groups = new Map();
  for (const k of list) {
    const type = text(k.type);
    const own = bySchool ? (schoolKey(k.school) || ["Other", "Other"]) : [text(k.type) || text(k.specialization) || "Other", text(k.type) || text(k.specialization) || "Other"];
    if (!groups.has(own[0])) groups.set(own[0], { label: own[1], items: [] });
    groups.get(own[0]).items.push({ name: text(k.name) || "Unnamed skill", type, rank: count(k.rank), maxRank: count(k.maxRank), spent: count(k.pointsSpent) });
  }
  // each group with its own counts; rank points are only added up when every skill in it gives both numbers
  const group = (key, { label, items }) => {
    const known = items.filter((k) => k.rank !== null);
    const full = items.every((k) => k.rank !== null && k.maxRank !== null);
    const given = items.every((k) => k.spent !== null); // points spent in a group are only added up when every skill gives its own
    return { key, type: label, school: bySchool && key !== "Other" ? key : "", skills: items.sort((a, b) => a.name.localeCompare(b.name)), known: known.length, learned: known.filter((k) => k.rank > 0).length,
      spent: given && items.length ? items.reduce((n, k) => n + k.spent, 0) : null,
      points: full && items.length ? { have: items.reduce((n, k) => n + k.rank, 0), max: items.reduce((n, k) => n + k.maxRank, 0) } : null };
  };
  const order = (key) => (bySchool ? (key === "Other" ? 99 : SCHOOLS.findIndex(([k]) => k === key)) : 0);
  const sorted = [...groups.entries()].sort((a, b) => order(a[0]) - order(b[0]) || a[0].localeCompare(b[0])).map(([key, g]) => group(key, g));
  const all = sorted.flatMap((g) => g.skills);
  const known = all.filter((k) => k.rank !== null);
  const c = player.console && typeof player.console === "object" ? player.console : {};
  return { groups: sorted, bySchool, total: known.length, unknown: all.length - known.length, learned: known.filter((k) => k.rank > 0).length, unspent: num(s.unspentSkillPoints ?? s.unspentPoints ?? c.unspentSkillPoints),
    earned: num(c.totalSkillPoints), spent: num(s.spentSkillPoints) };
}

// The game's top specialization level. It is a fact about the game, not a field the server sends, so the page says it is a
// reference when it shows "of 100".
export const TOP_LEVEL = 100;

export function tracks(player) {
  const s = player.specializations;
  const list = s && typeof s === "object" ? rows(s.tracks) : null;
  if (!list) return null;
  const count = (v) => { const n = num(v); return n !== null && n >= 0 ? n : null; }; // a negative count is a bad number, not a value
  const all = list.map((t) => ({ name: text(t.name) || "Track", level: count(t.level), xp: count(t.xp), keystones: count(t.keystones), keystoneTotal: count(t.keystoneTotal) }));
  // A total is only given when every track has its number: a missing one is not 0.
  const levels = all.every((t) => t.level !== null);
  const stones = all.every((t) => t.keystones !== null && t.keystoneTotal !== null);
  return {
    unspent: num(s.unspentSkillPoints ?? s.unspentPoints),
    tracks: all,
    top: TOP_LEVEL,
    atTop: levels ? all.filter((t) => t.level >= TOP_LEVEL).length : null,
    keystones: stones ? { have: all.reduce((n, t) => n + t.keystones, 0), total: all.reduce((n, t) => n + t.keystoneTotal, 0) } : null,
  };
}
