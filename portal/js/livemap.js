// The Live Map tab for one character. Pure functions, no DOM. There is no map picture: the tab plots the positions the
// data holds (the character, its bases and its vehicles) as points on a plain grid, one plot per map, plus the same
// points as a table. A thing without a position is counted, never put at 0, 0.
import { kind } from "./character.js";

const num = (v) => ((typeof v === "number" || (typeof v === "string" && v.trim() !== "")) && Number.isFinite(Number(v)) && Math.abs(Number(v)) <= LIMIT ? Number(v) : null);
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");
const list = (v) => (Array.isArray(v) ? v.filter((x) => x && typeof x === "object") : []);

export const NO_MAP = "Map not reported";
const LIMIT = 1e7; // a coordinate beyond this is not a position, and would break the arithmetic below
const MIN_SPAN = 20000; // the plot never zooms in closer than this many units across, so one point does not look precise

const niceStep = (span) => {
  const raw = span / 4, p = 10 ** Math.floor(Math.log10(raw)), f = raw / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
};

// The plot box: padding around the points, equal scale on both axes, the Y axis up, grid lines on round numbers.
// Returns the SVG size, a function from a point to its place in the box, the grid step and the lines with their values.
// `view` is optional: { zoom } multiplies the fitted scale (1 is Fit), { scale } replaces the fitted scale (so several
// maps can share one), { centre } is the point the box is centred on (the middle of the points when it is not given).
// `fit` is the scale that shows all the points, before zoom, and `inView` says whether a point falls inside the box.
export function frame(points, width = 480, height = 300, box = { left: 70, right: 24, top: 34, bottom: 44 }, view = {}) {
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const minX = xs.length ? Math.min(...xs) : 0, maxX = xs.length ? Math.max(...xs) : 0, minY = ys.length ? Math.min(...ys) : 0, maxY = ys.length ? Math.max(...ys) : 0;
  const innerW = width - box.left - box.right, innerH = height - box.top - box.bottom;
  const fit = Math.min(innerW / Math.max((maxX - minX) * 1.15, MIN_SPAN), innerH / Math.max((maxY - minY) * 1.15, MIN_SPAN));
  const zoom = Number.isFinite(view.zoom) && view.zoom > 0 ? view.zoom : 1;
  const scale = (Number.isFinite(view.scale) && view.scale > 0 ? view.scale : fit) * zoom;
  const midX = view.centre ? view.centre.x : (minX + maxX) / 2, midY = view.centre ? view.centre.y : (minY + maxY) / 2;
  const cx = box.left + innerW / 2, cy = box.top + innerH / 2;
  const halfX = innerW / 2 / scale, halfY = innerH / 2 / scale;
  const step = niceStep(Math.max(halfX, halfY) * 2);
  const px = (x) => Math.round((cx + (x - midX) * scale) * 10) / 10, py = (y) => Math.round((cy - (y - midY) * scale) * 10) / 10;
  const lines = (lo, hi, place) => {
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push({ v: Math.round(v), at: place(v) });
    return out;
  };
  return { width, height, ...box, step, scale, fit, at: (p) => ({ x: px(p.x), y: py(p.y) }),
    inView: (p) => Math.abs(p.x - midX) <= halfX && Math.abs(p.y - midY) <= halfY,
    ticksX: lines(midX - halfX, midX + halfX, px), ticksY: lines(midY - halfY, midY + halfY, py) };
}

// The zoom steps of the Live Map: 1 is Fit (all the points of the map in view), smaller shows more of the surroundings.
export const ZOOMS = [0.5, 0.75, 1, 1.5, 2, 3, 4, 8];
export const FIT = ZOOMS.indexOf(1);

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
