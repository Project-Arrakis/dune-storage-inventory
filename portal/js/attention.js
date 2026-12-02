// What needs the player's attention, worked out from the numbers the feed reports. Pure: no DOM.
// Each item has a word (`label`) as well as a level, so colour is never the only signal.

import { lowPower, lowWater, poorCondition, lowFuel, baseLabel, vehicleLabel } from "./rules.js";

const MAX_ITEMS = 8;

export function attention(player) {
  const items = [];
  for (const base of player.bases || []) {
    const name = baseLabel(base);
    if (lowPower(base)) items.push({ level: "warn", label: "Low power", text: `${name} has less than six hours of generator run time.`, tab: "bases" });
    if (lowWater(base)) items.push({ level: "warn", label: "Low water", text: `${name} is low on stored water.`, tab: "bases" });
  }
  for (const v of player.vehicles || []) {
    const name = vehicleLabel(v);
    if (poorCondition(v)) items.push({ level: "bad", label: "Poor condition", text: `${name} is in poor condition.`, tab: "vehicles" });
    if (lowFuel(v)) items.push({ level: "warn", label: "Low fuel", text: `${name} is low on fuel.`, tab: "vehicles" });
  }
  if (player.serverInfo?.transfers?.worldClosingSoon) {
    items.push({ level: "warn", label: "World closing", text: "The server reports that the world is closing soon.", tab: "server" });
  }
  // At most eight lines; the last one says how many more there are, so a long list is never read as a short one.
  if (items.length <= MAX_ITEMS) return items;
  const rank = (i) => (i.label === "World closing" ? 0 : i.level === "bad" ? 1 : 2); // what is cut last: the server, then the worst
  const ordered = items.map((item, n) => ({ item, n })).sort((a, b) => rank(a.item) - rank(b.item) || a.n - b.n).map((x) => x.item);
  const shown = ordered.slice(0, MAX_ITEMS - 1), rest = ordered.slice(MAX_ITEMS - 1);
  return [...shown, { level: rest.some((i) => i.level === "bad") ? "bad" : "warn", label: "More", text: `${rest.length} more ${rest.length === 1 ? "thing needs" : "things need"} attention.`, tab: rest[0].tab }];
}
