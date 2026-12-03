// The rules and names the alert lines and the cards share, one place for them. Pure: no DOM.
// A figure the feed does not report (null or an empty string) is never read as zero.

const SIX_HOURS = 6 * 3600;
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");
const given = (v) => v != null && v !== ""; // Number("") would be 0

export const lowPower = (base) => Number(base.generatorCount) > 0 && given(base.generatorRuntimeSeconds) && Number(base.generatorRuntimeSeconds) < SIX_HOURS;
// every tank must report a percent, and every tank must be low
export const lowWater = (base) => { const water = Array.isArray(base.waterContainers) ? base.waterContainers : []; return water.length > 0 && water.every((w) => given(w.percent) && Number(w.percent) < 25); };
export const poorCondition = (v) => { const c = v.condition_percent ?? v.conditionPercent; return given(c) && Number(c) < 25; };
export const lowFuel = (v) => { const f = v.fuel_percent ?? v.fuelPercent; return given(f) && Number(f) < 15; };

// The console names some vehicles by their blueprint ("BP_ContainerVehicle"); drop the prefix and split the words.
export const kind = (t) => text(t).replace(/^BP_/i, "").replace(/_/g, " ").replace(/([a-z0-9])([A-Z])/g, "$1 $2").trim();

// The game's own names for the blueprint keys the console gives a vehicle container (Tau's item catalog: ContainerVehicle is "Carrier
// Ornithopter Cargo Container", WaterContainerVehicle "Carrier Ornithopter Water Container"). Keys are the blueprint name without
// "BP_", without a trailing "_C" or "_C_<n>", lower case, without separators. A key this table does not hold falls back to kind().
const VEHICLE_NAMES = Object.freeze({
  containervehicle: "Carrier Ornithopter Cargo Container",
  watercontainervehicle: "Carrier Ornithopter Water Container",
});
const stripClass = (t) => text(t).replace(/_C(_\d+)?$/i, "");
const nameKey = (t) => stripClass(t).replace(/^BP_/i, "").replace(/[\s_]/g, "").toLowerCase();
// Is this string a blueprint key rather than a name somebody gave the vehicle?
export const isBlueprint = (t) => /^BP_/i.test(text(t)) || Object.hasOwn(VEHICLE_NAMES, nameKey(t));
// What a vehicle type reads as: the game's name when the table has one, else the words of the blueprint, else the text as it is.
// This is the one place a vehicle's type or a blueprint-named vehicle becomes display text; no BP_ string is ever shown.
export const vehicleKind = (t) => {
  const s = text(t);
  if (!s) return "";
  const k = nameKey(s);
  return Object.hasOwn(VEHICLE_NAMES, k) ? VEHICLE_NAMES[k] : kind(stripClass(s));
};

// The keys a vehicle's picture is looked up by, most exact first (the art table holds a few blueprint keys and the console's type labels).
// The page takes the first one the closed table knows; none of them is ever shown.
export const vehicleKeys = (t) => { const s = text(t); return s ? [...new Set([s, stripClass(s), kind(stripClass(s)), vehicleKind(s)])] : []; };

// What a base or a vehicle is called, the same in the alert line and on its card. A vehicle with no name of its own comes from the
// console named by its blueprint ("BP_ContainerVehicle"), which reads as its type. A name somebody gave it stays as typed; a name
// is taken for a blueprint only when it starts with BP_ or is the vehicle's own type key.
const GENERIC = "vehicle"; // the collector's stand-in when the console sent no type
export const baseLabel = (b) => text(b.name) || "Unnamed base";
export const vehicleLabel = (v) => {
  const type = text(v.type), sameType = (n) => type !== "" && nameKey(n) === nameKey(type);
  const own = [text(v.name), text(v.custom_name)].find((n) => n && !/^BP_/i.test(n) && !sameType(n));
  if (own) return own;
  const source = [type, text(v.name), text(v.custom_name)].find((n) => n && n.toLowerCase() !== GENERIC);
  return vehicleKind(source) || "Vehicle";
};
