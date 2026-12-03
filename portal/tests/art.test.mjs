import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, readdirSync } from "node:fs";
import { pictureFile, SET_NAMES, knownFiles } from "../js/art.js";

const img = new URL("../img/", import.meta.url);

test("a key is looked up in a closed table; nothing from the feed becomes part of an address", () => {
  assert.equal(pictureFile("specialization", "Combat"), "img/specialization/combat.png");
  assert.equal(pictureFile("specialization", "combat"), "img/specialization/combat.png");
  for (const bad of ["constructor", "__proto__", "toString", "../combat", "combat.png", "combat/", "", "Combat%2f", "scoutornithopter", "scout-ornithopter", undefined, null, 5])
    assert.equal(pictureFile("specialization", bad), null, String(bad));
  assert.equal(pictureFile("specialization", " Combat "), "img/specialization/combat.png");
  assert.equal(pictureFile("vehicle", "Scout Ornithopter"), "img/vehicle/scoutornithopter.png");
  assert.equal(pictureFile("vehicle", "BP_TreadWheel"), "img/vehicle/bptreadwheel.png");
  assert.equal(pictureFile("house", "Alexin"), "img/house/alexin.png"); // a house is keyed by the name the board gives it
  assert.equal(pictureFile("house", "Example Atrea"), null);
  assert.equal(pictureFile("house", "DA_HouseAlexin"), null);
  assert.equal(pictureFile("decree", "SpecialVendorActive_Armor"), "img/decree/specialvendoractivearmor.png");
  assert.equal(pictureFile("decree", "ExperienceRateIncrease"), "img/decree/experiencerateincrease.png");
  assert.equal(pictureFile("decree", "Special Vendor Active Armor"), null); // the readable name is not the id
  assert.equal(pictureFile("vehicle", "Ornithopter"), null); // a type the table does not hold gets a letter, not a guess
  assert.equal(pictureFile("vehicle", "combat"), null); // sets do not mix
  for (const bad of ["constructor", "__proto__", "toString", "hasOwnProperty"]) for (const set of ["house", "decree", "vehicle"]) assert.equal(pictureFile(set, bad), null, `${set} ${bad}`);
  for (const set of ["constructor", "__proto__", "nosuchset", "../specialization", "Specialization", "", undefined])
    assert.equal(pictureFile(set, "combat"), null, String(set));
});

test("every address the table can give is a letters-and-digits png the servers serve, and the file exists", () => {
  for (const [set, name] of knownFiles()) {
    assert.match(set, /^[a-z]+$/);
    assert.match(name, /^[a-z0-9]+\.png$/);
    assert.ok(existsSync(new URL(`${set}/${name}`, img)), `${set}/${name} is missing`);
  }
  assert.equal(knownFiles().length, 5 + 10 + 25 + 15 + 5);
});

test("no file sits in portal/img that the table does not list", () => {
  const listed = new Set(knownFiles().map(([s, n]) => `${s}/${n}`));
  const dirs = readdirSync(img, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name);
  assert.deepEqual(dirs.sort(), [...SET_NAMES].sort());
  for (const d of dirs) for (const f of readdirSync(new URL(`${d}/`, img))) assert.ok(listed.has(`${d}/${f}`), `${d}/${f} is not in art.js`);
});
