// The pages around the portal (sign in, signed-in home, errors) have their own small stylesheet, but no colour of their own: it points at the
// portal's colour names (css/tokens.css, css/themes.css), so these pages follow the portal's theme. This holds the pairs those pages use to the
// same contrast the portal keeps, for the built-in pair and for EVERY Console theme, and holds the theme switch's script to the page rules.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (p) => readFileSync(fileURLToPath(new URL(p, import.meta.url)), "utf8");
const css = read("../hosted/imperium.css");
const tokens = read("../css/tokens.css");
const themesCss = read("../css/themes.css");
const code = (src) => src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");

test("the Imperium pages write no colour of their own: every colour is a portal name", () => {
  const src = code(css);
  assert.ok(!/#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/.test(src), "imperium.css writes a colour value");
  assert.ok(!/prefers-color-scheme/.test(src), "the theme script decides light or dark, not a media query here");
  const names = new Set([...tokens.matchAll(/(--c-[a-z0-9-]+):/g)].map((m) => m[1]));
  const used = [...src.matchAll(/var\((--c-[a-z0-9-]+)\)/g)].map((m) => m[1]);
  assert.ok(used.length >= 10, "the page names are mapped to portal names");
  for (const n of used) assert.ok(names.has(n), `${n} is a portal colour name`);
});

// Map each page name to its portal name, read from the file.
const alias = Object.fromEntries([...css.matchAll(/--([a-z]+): var\(--c-([a-z]+)\)/g)].map((m) => [m[1], `--c-${m[2]}`]));
const LIGHT = tokens.lastIndexOf(':root[data-theme="light"]');
assert.ok(LIGHT > 0, "tokens.css has a light theme block");
const THEMES = { dark: tokens.slice(0, LIGHT), light: tokens.slice(LIGHT) };
for (const m of themesCss.matchAll(/:root\[data-theme="([a-z0-9-]+)"\]\s*\{([^}]*)\}/g)) THEMES[m[1]] = m[2];
assert.ok(Object.keys(THEMES).length >= 60, "every theme is checked");
const lum = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };

test("the Imperium pages keep their text readable in every theme", () => {
  for (const [id, block] of Object.entries(THEMES)) {
    const v = (name) => {
      const portal = alias[name];
      assert.ok(portal, `${name} is mapped`);
      const at = block.indexOf(`${portal}:`);
      const m = at < 0 ? null : block.slice(at + portal.length + 1).match(/^ *(#[0-9a-fA-F]{6})/);
      assert.ok(m, `${portal} is a six-digit colour in theme ${id}`);
      return m[1];
    };
    const check = (a, b, floor) => assert.ok(ratio(v(a), v(b)) >= floor, `theme ${id}: ${a} on ${b} is ${ratio(v(a), v(b)).toFixed(2)}:1`);
    for (const t of ["text", "dim", "gold", "danger"]) for (const g of ["ground", "panel", "raised"]) check(t, g, 4.5);
    for (const g of ["ground", "panel", "raised"]) check("rule", g, 3);   // a control's edge, the theme list's border included
    // (the small heading words in the facts list are gold, held to 4.5:1 above; bronze is only a border here and fell short in some themes)
    for (const fill of ["spice", "gold"]) check("ground", fill, 4.5);   // the main button and its hover
  }
});

test("the theme switch's script (hosted/landing.js) only uses what js/theme.js offers and never stores, styles or requests anything", () => {
  const src = code(read("../hosted/landing.js"));
  assert.match(src, /window\.ImperiumTheme/);
  for (const bad of [/localStorage|sessionStorage|document\.cookie|indexedDB/, /fetch\s*\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource/,
                     /innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\s*\(|new Function/, /\.style\b|setProperty|cssText|setAttribute\(["']data-theme/,
                     /https?:\/\//]) assert.ok(!bad.test(src), `landing.js uses ${bad}`);
});
