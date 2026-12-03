// js/theme.js runs in the head before the first paint. These run it against a small fake page and browser: the saved word wins
// over the system, only "light" or "dark" is ever written, a refused storage does not break the page, and without a choice the
// page follows the system and does not write anything.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const source = readFileSync(new URL("../js/theme.js", import.meta.url), "utf8");

function page({ saved, systemLight = false, storage = "ok" }) {
  const written = [];
  const store = { imperium: saved };
  const root = { attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k] ?? null; } };
  const button = { hidden: true, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, handlers: {}, addEventListener(t, f) { this.handlers[t] = f; } };
  const listeners = {};
  const media = { matches: systemLight, addEventListener(t, f) { listeners[t] = f; } };
  const window = {
    matchMedia: () => media,
    localStorage: {
      getItem(k) { if (storage === "throws") throw new Error("blocked"); return k === "imperium-theme" ? store.imperium ?? null : null; },
      setItem(k, v) { if (storage === "throws") throw new Error("blocked"); written.push([k, v]); store.imperium = v; },
    },
  };
  let ready;
  const document = {
    documentElement: root,
    getElementById: (id) => (id === "theme" ? button : null),
    addEventListener(t, f) { if (t === "DOMContentLoaded") ready = f; },
  };
  vm.runInNewContext(source, { window, document });
  ready();
  return { root, button, written, media, listeners, click: () => button.handlers.click() };
}

test("with nothing saved the page follows the system and writes nothing", () => {
  const dark = page({});
  assert.equal(dark.root.getAttribute("data-theme"), "dark");
  assert.deepEqual(dark.written, []);
  const light = page({ systemLight: true });
  assert.equal(light.root.getAttribute("data-theme"), "light");
  assert.equal(light.button.attrs["aria-pressed"], "true");
  assert.deepEqual(light.written, []);
});

test("the saved word wins over the system, in both directions", () => {
  assert.equal(page({ saved: "dark", systemLight: true }).root.getAttribute("data-theme"), "dark");
  assert.equal(page({ saved: "light", systemLight: false }).root.getAttribute("data-theme"), "light");
});

test("a saved value that is not light or dark is ignored", () => {
  for (const bad of ["", "blue", "LIGHT", "{\"a\":1}", "light "]) {
    assert.equal(page({ saved: bad, systemLight: false }).root.getAttribute("data-theme"), "dark", bad);
  }
});

test("pressing the button switches the theme and keeps only the word under the one key", () => {
  const p = page({ systemLight: false });
  p.click();
  assert.equal(p.root.getAttribute("data-theme"), "light");
  assert.deepEqual(p.written, [["imperium-theme", "light"]]);
  p.click();
  assert.equal(p.root.getAttribute("data-theme"), "dark");
  assert.deepEqual(p.written, [["imperium-theme", "light"], ["imperium-theme", "dark"]]);
});

test("once chosen, a change of the system's setting no longer moves the page", () => {
  const p = page({ systemLight: false });
  p.click();
  p.listeners.change({ matches: false });
  assert.equal(p.root.getAttribute("data-theme"), "light");
  const q = page({ saved: "dark" });
  q.listeners.change({ matches: true });
  assert.equal(q.root.getAttribute("data-theme"), "dark");
});

test("before a choice, a change of the system's setting still moves the page", () => {
  const p = page({ systemLight: false });
  p.listeners.change({ matches: true });
  assert.equal(p.root.getAttribute("data-theme"), "light");
  assert.deepEqual(p.written, []);
});

test("a browser that refuses storage still gets a working button", () => {
  const p = page({ storage: "throws", systemLight: false });
  assert.equal(p.root.getAttribute("data-theme"), "dark");
  assert.doesNotThrow(() => p.click());
  assert.equal(p.root.getAttribute("data-theme"), "light");
});
