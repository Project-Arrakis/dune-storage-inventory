// The Market tab for one character. Pure functions, no DOM. A feed gives the exchange items, the buyback bot and your own
// listings; a console gives the exchange and the bot's settings only, so `yours` is null there: nothing says which listings
// are yours, and an empty list would claim you have none.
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
  const total = num(m.itemsTotal);
  return { exchange, items, itemsTotal: total === null ? items.length : Math.max(total, items.length), itemsAsOf: text(m.itemsAsOf), bot, yours };
}
