// The colours are defined once, in tokens.css; this checks the contrast the stylesheet promises, so a later colour change cannot quietly break it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const css = readFileSync(fileURLToPath(new URL("../css/tokens.css", import.meta.url)), "utf8");
const token = (name) => {
  const at = css.indexOf(`${name}:`);
  const m = at < 0 ? null : css.slice(at + name.length + 1).match(/^ *(#[0-9a-fA-F]{6})/);
  assert.ok(m, `${name} is a six-digit hex colour in tokens.css`);
  return m[1];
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

test("text colours reach 4.5:1 on every ground", () => {
  for (const t of ["--c-text", "--c-dim", "--c-gold", "--c-ok", "--c-warn", "--c-bad", "--c-spice"]) {
    for (const g of GROUNDS) assert.ok(ratio(token(t), token(g)) >= 4.5, `${t} on ${g} is ${ratio(token(t), token(g)).toFixed(2)}:1`);
  }
});

test("the edge of a control and the lines of a plot reach 3:1 on every ground", () => {
  for (const t of ["--c-rule", "--c-grid"]) {
    for (const g of GROUNDS) assert.ok(ratio(token(t), token(g)) >= 3, `${t} on ${g} is ${ratio(token(t), token(g)).toFixed(2)}:1`);
  }
});

test("the smallest text sizes are not below 12px", () => {
  assert.ok(Number(css.match(/--t-xs:\s*(\d+)px/)[1]) >= 12);
  assert.ok(Number(css.match(/--t-sm:\s*(\d+)px/)[1]) >= 12);
});
