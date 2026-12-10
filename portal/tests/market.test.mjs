import test from "node:test";
import assert from "node:assert/strict";
import { market, itemListWords } from "../js/market.js";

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

test("an item total the collector wrote as null is not reported: it never becomes the number of items held (issue 360)", () => {
  const items = [{ name: "A" }, { name: "B" }];
  assert.equal(market({ market: { items, itemsTotal: null } }).itemsTotal, null);
  assert.equal(market({ market: { items, itemsTotal: "x" } }).itemsTotal, null);
  assert.equal(market({ market: { items, itemsTotal: -4 } }).itemsTotal, null);
  assert.equal(market({ market: { items, itemsTotal: 0 } }).itemsTotal, 2);
  assert.equal(market({ market: { items, itemsTotal: 9 } }).itemsTotal, 9);
});

test("the words over the item list say the total is not reported, and never show the number held as the total", () => {
  const cut = itemListWords(250, null);
  assert.match(cut.summary, /showing 250, total not reported$/);
  assert.match(cut.note, /total is not reported, so the list may be cut/);
  assert.doesNotMatch(cut.summary + cut.note, /out of|of 250/);
  assert.deepEqual(itemListWords(6, 300), { summary: "Items on the exchange: showing 6 of 300", note: "Not the full list: the first 6 items in the console's order, out of 300. Some items have stock but no live listing." });
  assert.deepEqual(itemListWords(7, 7), { summary: "Items on the exchange: 7", note: null });
});
