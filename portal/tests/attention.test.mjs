import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { attention } from "../js/attention.js";

const sample = JSON.parse(readFileSync(new URL("../sample/d1.json", import.meta.url), "utf8"));

test("a generator runtime that is not reported is not a low-power alert", () => {
  assert.deepEqual(attention({ bases: [{ name: "B", generatorCount: 3, generatorRuntimeSeconds: null }, { name: "C", generatorCount: 3 }] }), []);
  assert.equal(attention({ bases: [{ name: "B", generatorCount: 3, generatorRuntimeSeconds: 0 }] })[0].label, "Low power");
});

test("the sample raises low power and poor condition, each with a word", () => {
  const items = attention(sample.player);
  assert.deepEqual(items.map((i) => i.label).sort(), ["Low power", "Poor condition"]);
  assert.ok(items.every((i) => i.label && i.text && i.tab));
});

test("a healthy player raises nothing", () => {
  const healthy = { bases: [{ name: "B", generatorCount: 1, generatorRuntimeSeconds: 90000, waterContainers: [{ percent: 80 }] }],
    vehicles: [{ type: "Buggy", condition_percent: 90, fuel_percent: 90 }] };
  assert.deepEqual(attention(healthy), []);
});

test("water is low only when every container is under 25 percent", () => {
  const mixed = { bases: [{ name: "B", generatorCount: 0, waterContainers: [{ percent: 10 }, { percent: 60 }] }] };
  assert.deepEqual(attention(mixed), []);
  const low = { bases: [{ name: "B", generatorCount: 0, waterContainers: [{ percent: 10 }, { percent: 20 }] }] };
  assert.equal(attention(low)[0].label, "Low water");
});

test("a missing value is not a warning", () => {
  assert.deepEqual(attention({ vehicles: [{ type: "Buggy" }], bases: [{ name: "B" }] }), []);
});

test("at most eight items", () => {
  const many = { vehicles: Array.from({ length: 20 }, () => ({ type: "Buggy", condition_percent: 1, fuel_percent: 1 })) };
  assert.equal(attention(many).length, 8);
  const last = attention(many)[7];
  assert.equal(last.label, "More");
  assert.equal(last.text, "33 more things need attention."); // 40 found, 7 shown
});

test("when there are more than eight, the server and the worst are cut last and the last line carries the worst level", () => {
  const player = { bases: Array.from({ length: 12 }, () => ({ name: "B", generatorCount: 1, generatorRuntimeSeconds: 100 })),
    vehicles: [{ type: "Buggy", condition_percent: 1 }], serverInfo: { transfers: { worldClosingSoon: true } } };
  const out = attention(player);
  assert.equal(out.length, 8);
  assert.equal(out[0].label, "World closing");
  assert.equal(out[1].label, "Poor condition");
  assert.equal(out[7].label, "More");
  assert.equal(out[7].text, "7 more things need attention.");
  assert.equal(out[7].level, "warn");
});
