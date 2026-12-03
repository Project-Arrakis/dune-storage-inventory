import test from "node:test";
import assert from "node:assert/strict";
import { parseProfile, MAX_DATASETS } from "../js/profile.js";

test("a profile gives plain dataset file names, in order", () => {
  const r = parseProfile(JSON.stringify({ datasets: [{ id: "d1", file: "d1.json" }, { id: "d2", file: "d2.json" }] }));
  assert.deepEqual(r, { ok: true, files: ["d1.json", "d2.json"], sync: null });
});

test("names with a path, a scheme, a traversal or an odd character are dropped, as are repeats and the profile itself", () => {
  const bad = ["../d1.json", "/d1.json", "https://x.example/d1.json", "d1.json?x=1", "a/b.json", "d 1.json", "d1.txt", "", 7, null, "profile.json"];
  const r = parseProfile(JSON.stringify({ datasets: [...bad.map((file) => ({ file })), { file: "d3.json" }, { file: "d3.json" }, "d4.json", null] }));
  assert.deepEqual(r, { ok: true, files: ["d3.json"], sync: null });
});

test("a bad profile is an error, and the list is capped", () => {
  assert.equal(parseProfile("not json").ok, false);
  assert.equal(parseProfile("[]").ok, false);
  assert.equal(parseProfile("{}").ok, false);
  const many = Array.from({ length: MAX_DATASETS + 20 }, (_, i) => ({ file: `d${i}.json` }));
  assert.equal(parseProfile(JSON.stringify({ datasets: many })).files.length, MAX_DATASETS);
});
