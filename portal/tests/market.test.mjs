import test from "node:test";
import assert from "node:assert/strict";
import { market } from "../js/market.js";

test("a dataset without a Market section gives null, so the tab can say so", () => {
  assert.equal(market({}), null);
  assert.equal(market({ market: "no" }), null);
  assert.equal(market({ market: { items: [], exchange: null, bot: null } }), null);
});

test("missing numbers stay null and are never 0", () => {
  const m = market({ market: { exchange: { listings: null }, items: [{ name: "A", listings: null, units: "", lowest: false }, { name: "" }, null],
    bot: { percent: null } } });
  assert.deepEqual(m.items, [{ name: "A", quality: null, listings: null, units: null, lowest: null }]);
  assert.equal(m.exchange.listings, null);
  assert.equal(m.bot.percent, null);
  assert.equal(m.bot.enabled, null); // not said: not "off"
  assert.equal(market({ market: { bot: { enabled: false } } }).bot.enabled, false);
});

test("your listings exist only when the source sent a list, and an empty list means none", () => {
  const base = { items: [{ name: "A" }] };
  assert.equal(market({ market: base }).yours, null);
  assert.equal(market({ market: { ...base, yours: {} } }).yours, null);
  const none = market({ market: { ...base, yours: { listings: [] } } }).yours;
  assert.deepEqual(none, { listings: [], history: [], truncated: false });
  const some = market({ market: { ...base, yours: { listings: [{ name: "Mine", price: "9", quantity: 2 }, 3], history: [{ name: "Old", at: "x" }] } } }).yours;
  assert.equal(some.listings.length, 1);
  assert.equal(some.listings[0].price, 9);
  assert.equal(some.history[0].name, "Old");
});

test("the item total is never smaller than the items shown", () => {
  assert.equal(market({ market: { items: [{ name: "A" }, { name: "B" }], itemsTotal: 1 } }).itemsTotal, 2);
  assert.equal(market({ market: { items: [{ name: "A" }] } }).itemsTotal, 1);
  assert.equal(market({ market: { items: [{ name: "A" }], itemsTotal: 300 } }).itemsTotal, 300);
});
