// The Live Map tab for one character. Pure functions, no DOM. There is no map picture: the tab plots the positions the
// data holds (the character, its bases and its vehicles) as points on a plain grid, one plot per map, plus the same
// points as a table. A thing without a position is counted, never put at 0, 0.
import { kind } from "./character.js";

const num = (v) => ((typeof v === "number" || (typeof v === "string" && v.trim() !== "")) && Number.isFinite(Number(v)) ? Number(v) : null);
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");
const list = (v) => (Array.isArray(v) ? v.filter((x) => x && typeof x === "object") : []);

export const NO_MAP = "Map not reported";

// The plot box: padding around the points, equal scale on both axes, the Y axis up. Returns the SVG size and a function
// from a point to its place in the box, plus four grid values on each axis.
export function frame(points, width = 640, height = 360, pad = 40) {
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  let minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const spanX = Math.max(maxX - minX, 1), spanY = Math.max(maxY - minY, 1);
  const lone = (maxX - minX < 1 && maxY - minY < 1);
  const scale = lone ? 1 : Math.min((width - 2 * pad) / spanX, (height - 2 * pad) / spanY);
  const midX = (minX + maxX) / 2, midY = (minY + maxY) / 2;
  const at = (p) => ({ x: Math.round((width / 2 + (p.x - midX) * scale) * 10) / 10, y: Math.round((height / 2 - (p.y - midY) * scale) * 10) / 10 });
  const grid = (lo, hi) => [0, 1, 2, 3].map((i) => Math.round(lo + ((hi - lo) * i) / 3));
  return { width, height, pad, at, gridX: grid(midX - (width / 2 - pad) / scale, midX + (width / 2 - pad) / scale), gridY: grid(midY - (height / 2 - pad) / scale, midY + (height / 2 - pad) / scale), scale };
}

export function livemap(player) {
  const o = player.overview && typeof player.overview === "object" ? player.overview : {};
  const bases = list(player.bases), vehicles = list(player.vehicles);
  const things = [
    ...(o.characterName || num(o.x) !== null ? [{ kind: "You", name: text(o.characterName) || "Your character", map: text(o.map), x: num(o.x), y: num(o.y) }] : []),
    ...bases.map((b) => ({ kind: "Base", name: text(b.name) || "Unnamed base", map: text(b.map), x: num(b.x), y: num(b.y) })),
    ...vehicles.map((v) => ({ kind: "Vehicle", name: text(v.name) || kind(v.type) || "Vehicle", map: text(v.map), x: num(v.x), y: num(v.y) })),
  ];
  if (!things.length || (!Array.isArray(player.bases) && !Array.isArray(player.vehicles) && num(o.x) === null)) return null;
  const placed = things.filter((t) => t.x !== null && t.y !== null);
  const groups = new Map();
  for (const t of placed) {
    const key = t.map ? kind(t.map) : NO_MAP;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(t);
  }
  const rank = (m) => (m[1].some((t) => t.kind === "You") ? 0 : 1);
  return {
    maps: [...groups.entries()].sort((a, b) => rank(a) - rank(b) || a[0].localeCompare(b[0])).map(([name, points]) => ({ name, points })),
    unplaced: { bases: bases.length - placed.filter((t) => t.kind === "Base").length, vehicles: vehicles.length - placed.filter((t) => t.kind === "Vehicle").length },
    youUnplaced: things.some((t) => t.kind === "You") && !placed.some((t) => t.kind === "You"),
  };
}
