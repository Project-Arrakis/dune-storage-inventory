// The game's name for an item template id, from the generated table in itemnames.js (tools/build_portal_item_names.py). An id the table does
// not hold is shown as its words (kind() in rules.js): a name is never made up, and one that is not known says so by looking like its id.
import { ITEM_NAMES } from "./itemnames.js";
import { kind } from "./rules.js";

// "BP_ContainerVehicle" and "ContainerVehicle_C" are the same blueprint as "ContainerVehicle": the key the table uses has no BP_ prefix, no _C
// or _C_<n> suffix, and no letter case.
const key = (id) => String(id ?? "").trim().replace(/^BP_/i, "").replace(/_C(_\d+)?$/i, "").toLowerCase();

// The game's display name, or null when the table has none for this id.
export function catalogName(id) {
  const k = key(id);
  return k && Object.hasOwn(ITEM_NAMES, k) ? ITEM_NAMES[k] : null;
}

// What to show for an item: the game's name, else the id as words ("" when there is no id).
export const itemName = (id) => catalogName(id) ?? kind(id);
