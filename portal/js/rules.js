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
export const kind = (t) => text(t).replace(/^BP_/, "").replace(/_/g, " ").replace(/([a-z0-9])([A-Z])/g, "$1 $2").trim();

// What a base or a vehicle is called, the same in the alert line and on its card.
export const baseLabel = (b) => text(b.name) || "Unnamed base";
export const vehicleLabel = (v) => text(v.name) || text(v.custom_name) || kind(v.type) || "Vehicle";
