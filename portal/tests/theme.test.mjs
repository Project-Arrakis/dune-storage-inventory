// js/theme.js runs in the head before the first paint, after js/themetable.js (the closed list of themes). These run both against a small fake
// page and browser: a saved theme id wins over the system, only an id from the list is ever written or read back (under the one key), a
// refused storage does not break the page, "Follow the system" removes the key, and without a choice the page follows the system and writes nothing.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const table = read("../js/themetable.js");
const source = read("../js/theme.js");
const IDS = [...table.matchAll(/"id": "([a-z0-9-]+)"/g)].map((m) => m[1]);
const CONSOLE_ID = "house-atreides";

function page({ saved, systemLight = false, storage = "ok", withTable = true }) {
  const written = [], removed = [], keysUsed = new Set(), reads = [];
  const store = { imperium: saved };
  const root = { attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k] ?? null; } };
  const button = { hidden: true, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, handlers: {}, addEventListener(t, f) { this.handlers[t] = f; } };
  const listeners = {}, events = [];
  const media = { matches: systemLight, addEventListener(t, f) { listeners[t] = f; } };
  const window = {
    matchMedia: () => media,
    localStorage: {
      getItem(k) { keysUsed.add(k); reads.push(k); if (storage === "throws") throw new Error("blocked"); return k === "imperium-theme" ? store.imperium ?? null : null; },
      setItem(k, v) { keysUsed.add(k); if (storage === "throws") throw new Error("blocked"); written.push([k, v]); store.imperium = v; },
      removeItem(k) { keysUsed.add(k); if (storage === "throws") throw new Error("blocked"); removed.push(k); delete store.imperium; },
    },
  };
  let ready;
  const document = {
    documentElement: root,
    getElementById: (id) => (id === "theme" ? button : null),
    addEventListener(t, f) { if (t === "DOMContentLoaded") ready = f; },
    dispatchEvent(e) { events.push(e.type); },
  };
  const context = { window, document, Event: class { constructor(type) { this.type = type; } } };
  vm.createContext(context);
  if (withTable) vm.runInContext(table, context);
  vm.runInContext(source, context);
  ready();
  return { root, button, written, removed, keysUsed, reads, media, listeners, events, api: window.ImperiumTheme, store, click: () => button.handlers.click() };
}

test("the table is a closed list that starts with the built-in pair", () => {
  assert.deepEqual(IDS.slice(0, 2), ["dark", "light"]);
  assert.equal(new Set(IDS).size, IDS.length);
  assert.ok(IDS.length > 60);
  assert.ok(IDS.includes(CONSOLE_ID));
});

test("with nothing saved the page follows the system and writes nothing", () => {
  const dark = page({});
  assert.equal(dark.root.getAttribute("data-theme"), "dark");
  assert.deepEqual(dark.written, []);
  assert.equal(dark.api.following(), true);
  const light = page({ systemLight: true });
  assert.equal(light.root.getAttribute("data-theme"), "light");
  assert.equal(light.button.attrs["aria-pressed"], "true");
  assert.deepEqual(light.written, []);
});

test("the saved id wins over the system, for the built-in pair and for a Console theme", () => {
  assert.equal(page({ saved: "dark", systemLight: true }).root.getAttribute("data-theme"), "dark");
  assert.equal(page({ saved: "light", systemLight: false }).root.getAttribute("data-theme"), "light");
  const p = page({ saved: CONSOLE_ID, systemLight: true });
  assert.equal(p.root.getAttribute("data-theme"), CONSOLE_ID);
  assert.equal(p.api.following(), false);
  assert.equal(p.button.attrs["aria-pressed"], "false");
});

test("a saved value that is not an id in the list is ignored", () => {
  for (const bad of ["", "blue", "LIGHT", "{\"a\":1}", "light ", "constructor", "__proto__", "toString", "hasOwnProperty", "system", "house-nobody", "../light"]) {
    const p = page({ saved: bad, systemLight: false });
    assert.equal(p.root.getAttribute("data-theme"), "dark", bad);
    assert.equal(p.api.following(), true, bad);
  }
});

test("pressing the button switches between dark and light and keeps only the id under the one key", () => {
  const p = page({ systemLight: false });
  p.click();
  assert.equal(p.root.getAttribute("data-theme"), "light");
  assert.deepEqual(p.written, [["imperium-theme", "light"]]);
  p.click();
  assert.equal(p.root.getAttribute("data-theme"), "dark");
  assert.deepEqual(p.written, [["imperium-theme", "light"], ["imperium-theme", "dark"]]);
  const q = page({ saved: CONSOLE_ID });
  q.click();   // from a Console theme the button goes to light, and then back to dark
  assert.equal(q.root.getAttribute("data-theme"), "light");
  q.click();
  assert.equal(q.root.getAttribute("data-theme"), "dark");
});

test("choosing a theme applies it, keeps its id, and an id outside the list is refused and writes nothing", () => {
  const p = page({});
  assert.equal(p.api.choose(CONSOLE_ID), true);
  assert.equal(p.root.getAttribute("data-theme"), CONSOLE_ID);
  assert.deepEqual(p.written, [["imperium-theme", CONSOLE_ID]]);
  assert.equal(p.api.current(), CONSOLE_ID);
  for (const bad of ["nope", "", null, undefined, 3, {}, "constructor", "__proto__"]) {
    assert.equal(p.api.choose(bad), false);
  }
  assert.equal(p.root.getAttribute("data-theme"), CONSOLE_ID);
  assert.equal(p.written.length, 1);
  assert.ok(p.events.includes("imperium-theme"));
});

test("the page touches one storage key and nothing else", () => {
  const p = page({ saved: CONSOLE_ID });
  p.api.choose("light");
  p.api.follow();
  p.api.choose("dune-harkonnen");
  assert.deepEqual([...p.keysUsed], ["imperium-theme"]);
});

test("Follow the system removes the key and goes back to the system, which can then move the page again", () => {
  const p = page({ saved: CONSOLE_ID, systemLight: true });
  p.api.follow();
  assert.deepEqual(p.removed, ["imperium-theme"]);
  assert.equal(p.api.following(), true);
  assert.equal(p.root.getAttribute("data-theme"), "light");
  p.media.matches = false;
  p.listeners.change({ matches: false });
  assert.equal(p.root.getAttribute("data-theme"), "dark");
  assert.deepEqual(p.written, []);
});

test("once chosen, a change of the system's setting no longer moves the page", () => {
  const p = page({ systemLight: false });
  p.click();
  p.listeners.change({ matches: false });
  assert.equal(p.root.getAttribute("data-theme"), "light");
  const q = page({ saved: CONSOLE_ID });
  q.listeners.change({ matches: true });
  assert.equal(q.root.getAttribute("data-theme"), CONSOLE_ID);
});

test("before a choice, a change of the system's setting still moves the page", () => {
  const p = page({ systemLight: false });
  p.media.matches = true;
  p.listeners.change({ matches: true });
  assert.equal(p.root.getAttribute("data-theme"), "light");
});

test("a browser that refuses storage still gets a working button, picker and follow", () => {
  const p = page({ storage: "throws", systemLight: false });
  assert.equal(p.root.getAttribute("data-theme"), "dark");
  assert.doesNotThrow(() => p.click());
  assert.equal(p.root.getAttribute("data-theme"), "light");
  assert.equal(p.api.choose(CONSOLE_ID), true);
  assert.equal(p.root.getAttribute("data-theme"), CONSOLE_ID);
  assert.doesNotThrow(() => p.api.follow());
  assert.equal(p.root.getAttribute("data-theme"), "dark");
});

test("the stored choice is read once at load, so the attribute can never be the word null", () => {
  for (const saved of [undefined, "light", CONSOLE_ID, "nope"]) {
    const p = page({ saved });
    assert.deepEqual(p.reads, ["imperium-theme"], String(saved));
    assert.ok(IDS.includes(p.root.getAttribute("data-theme")), String(saved));
  }
});

test("if the theme table does not load, the dark and light pair still works: a stored light is kept and the button switches", () => {
  const p = page({ saved: "light", withTable: false });
  assert.equal(p.root.getAttribute("data-theme"), "light");
  p.click();
  assert.equal(p.root.getAttribute("data-theme"), "dark");
  assert.deepEqual(p.written, [["imperium-theme", "dark"]]);
  assert.equal(p.api.choose(CONSOLE_ID), false);   // a Console theme is not in a table that did not load
  assert.equal(page({ saved: CONSOLE_ID, withTable: false }).root.getAttribute("data-theme"), "dark");
});

test("the Light theme button belongs to the dark and light pair: shown for them, hidden while a Console theme is in use", () => {
  const p = page({});
  assert.equal(p.button.hidden, false);
  p.api.choose(CONSOLE_ID);
  assert.equal(p.button.hidden, true);
  p.api.choose("light");
  assert.equal(p.button.hidden, false);
  assert.equal(p.button.attrs["aria-pressed"], "true");
  p.api.choose("dune-harkonnen");
  p.api.follow();
  assert.equal(p.button.hidden, false);
  assert.equal(page({ saved: CONSOLE_ID }).button.hidden, true);
});
