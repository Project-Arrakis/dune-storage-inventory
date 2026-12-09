// The Market tab for one character. Pure functions, no DOM. A feed gives the exchange items, the buyback bot and your own
// listings; a console gives the exchange and the bot's settings only, so `yours` is null there: nothing says which listings
// are yours, and an empty list would claim you have none.
import { NOT_REPORTED } from "./format.js";

const num = (v) => ((typeof v === "number" || (typeof v === "string" && v.trim() !== "")) && Number.isFinite(Number(v)) && Number(v) >= 0 ? Number(v) : null);
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");

const entry = (e) => ({ name: text(e?.name) || "Unnamed item", quality: num(e?.quality), price: num(e?.price), quantity: num(e?.quantity), result: text(e?.result), at: text(e?.at) });

export function market(player) {
  const m = player.market;
  if (!m || typeof m !== "object") return null;
  const items = (Array.isArray(m.items) ? m.items : []).filter((i) => i && typeof i === "object" && text(i.name))
    .map((i) => ({ name: text(i.name), quality: num(i.quality), listings: num(i.listings), units: num(i.units), lowest: num(i.lowest) }));
  const x = m.exchange && typeof m.exchange === "object" ? m.exchange : null;
  const exchange = x ? { listings: num(x.listings), player: num(x.playerListings), bot: num(x.botListings), items: num(x.uniqueItems) } : null;
  const b = m.bot && typeof m.bot === "object" ? m.bot : null;
  const bot = b ? { enabled: typeof b.enabled === "boolean" ? b.enabled : null, percent: num(b.percent), basis: text(b.basis), maxBuys: num(b.maxBuys), lastRun: text(b.lastRun), status: text(b.status) } : null;
  const y = m.yours && typeof m.yours === "object" && Array.isArray(m.yours.listings) ? m.yours : null;
  const yours = y ? { listings: y.listings.filter((e) => e && typeof e === "object").map(entry),
    history: (Array.isArray(y.history) ? y.history : []).filter((e) => e && typeof e === "object").map(entry), truncated: y.truncated === true } : null;
  if (!exchange && !items.length && !bot) return null;
  // The total of the exchange's items. A collector writes the key itself: a number, or null for "not reported" (a list cut at its feed cap whose total is
  // missing), and then the number of items held is NOT the total, so it stays null. Only a dataset with no such key at all (a hand-made or older one) takes the
  // number held, as it always did.
  const total = num(m.itemsTotal);
  const reported = total !== null ? Math.max(total, items.length) : Object.prototype.hasOwnProperty.call(m, "itemsTotal") ? null : items.length;
  return { exchange, items, itemsTotal: reported, itemsAsOf: text(m.itemsAsOf), bot, yours };
}

// What the exchange's item list says about itself: the words over the table, or null when the list is the whole exchange (then the summary alone says how many).
// A total that is not reported never reads as the number held: the list may be cut, and the page says it does not know.
export function itemListWords(shown, total, number = String) {
  if (total === null) return { summary: `Items on the exchange: showing ${number(shown)}, total ${NOT_REPORTED.toLowerCase()}`, note: `These are the first ${number(shown)} items in the console's order. The total is ${NOT_REPORTED.toLowerCase()}, so the list may be cut. Some items have stock but no live listing.` };
  if (shown < total) return { summary: `Items on the exchange: showing ${number(shown)} of ${number(total)}`, note: `Not the full list: the first ${number(shown)} items in the console's order, out of ${number(total)}. Some items have stock but no live listing.` };
  return { summary: `Items on the exchange: ${number(shown)}`, note: null };
}
