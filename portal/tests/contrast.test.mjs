// The colours are defined once, in tokens.css; this checks the contrast the stylesheet promises, so a later colour change cannot quietly break it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const css = readFileSync(fileURLToPath(new URL("../css/tokens.css", import.meta.url)), "utf8");
// The file holds two blocks of the same names: the dark theme in :root, the light one under :root[data-theme="light"].
const LIGHT = css.lastIndexOf(':root[data-theme="light"]');
assert.ok(LIGHT > 0, "tokens.css has a light theme block");
const THEMES = { dark: css.slice(0, LIGHT), light: css.slice(LIGHT) };
let block = THEMES.dark;
const token = (name) => {
  const at = block.indexOf(`${name}:`);
  const m = at < 0 ? null : block.slice(at + name.length + 1).match(/^ *(#[0-9a-fA-F]{6})/);
  assert.ok(m, `${name} is a six-digit hex colour in the ${block === THEMES.dark ? "dark" : "light"} theme of tokens.css`);
  return m[1];
};
const both = (name, body) => {
  for (const [theme, text] of Object.entries(THEMES)) test(`${name} (${theme} theme)`, () => { block = text; body(); });
};
const lum = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
const GROUNDS = ["--c-ground", "--c-panel", "--c-raised", "--c-sunken"];

both("the focus ring reaches 3:1 on every ground, and the panel's own lift and hover shades keep text readable", () => {
  for (const g of GROUNDS) assert.ok(ratio(token("--c-focus"), token(g)) >= 3, `--c-focus on ${g}`);
  for (const g of ["--c-lift", "--c-hover"]) for (const t of ["--c-text", "--c-dim", "--c-gold"]) assert.ok(ratio(token(t), token(g)) >= 4.5, `${t} on ${g} is ${ratio(token(t), token(g)).toFixed(2)}:1`);
});

test("the light theme defines every colour the dark one does, with its own value, so no name falls back to a dark one", () => {
  const values = (text) => new Map([...text.matchAll(/(--(?:c|w|bar)-[a-z0-9-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
  const dark = values(THEMES.dark), light = values(THEMES.light);
  for (const [n, v] of dark) {
    assert.ok(light.has(n), `${n} is missing from the light theme`);
    assert.notEqual(light.get(n), v, `${n} has the dark value in the light theme`);
  }
});

// A wash is a colour at some opacity laid over a panel; text drawn on it must still be readable.
const over = (rgba, groundHex) => {
  const [r, g, b, a] = rgba.match(/[\d.]+/g).map(Number);
  const base = [1, 3, 5].map((i) => parseInt(groundHex.slice(i, i + 2), 16));
  return "#" + [r, g, b].map((c, i) => Math.round(c * a + base[i] * (1 - a)).toString(16).padStart(2, "0")).join("");
};
both("text on every wash reaches 4.5:1 over the panel", () => {
  for (const name of ["--w-spice-soft", "--w-spice", "--w-spice-strong", "--w-warn", "--w-bad", "--w-gold"]) {
    const at = block.indexOf(`${name}:`);
    const m = block.slice(at).match(/rgba\([^)]*\)/);
    assert.ok(m, `${name} is an rgba colour`);
    const on = over(m[0], token("--c-panel"));
    for (const t of ["--c-text", "--c-dim", "--c-gold"]) assert.ok(ratio(token(t), on) >= 4.5, `${t} on ${name} is ${ratio(token(t), on).toFixed(2)}:1`);
  }
});

both("text colours reach 4.5:1 on every ground", () => {
  for (const t of ["--c-text", "--c-dim", "--c-gold", "--c-ok", "--c-warn", "--c-bad", "--c-spice"]) {
    for (const g of GROUNDS) assert.ok(ratio(token(t), token(g)) >= 4.5, `${t} on ${g} is ${ratio(token(t), token(g)).toFixed(2)}:1`);
  }
});

both("the edge of a control and the lines of a plot reach 3:1 on every ground", () => {
  for (const t of ["--c-rule", "--c-grid"]) {
    for (const g of GROUNDS) assert.ok(ratio(token(t), token(g)) >= 3, `${t} on ${g} is ${ratio(token(t), token(g)).toFixed(2)}:1`);
  }
});

test("the smallest text sizes are not below 12px", () => {
  assert.ok(Number(css.match(/--t-xs:\s*(\d+)px/)[1]) >= 12);
  assert.ok(Number(css.match(/--t-sm:\s*(\d+)px/)[1]) >= 12);
});
