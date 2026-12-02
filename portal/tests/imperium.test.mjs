// The pages around the portal (sign in, signed-in home, errors) have their own small stylesheet with the portal's colours; this holds its dark
// palette and its light one (under prefers-color-scheme) to the same contrast the portal keeps.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const css = readFileSync(fileURLToPath(new URL("../hosted/imperium.css", import.meta.url)), "utf8");
const at = css.indexOf("prefers-color-scheme: light");
assert.ok(at > 0, "imperium.css has a light palette");
const palettes = { dark: css.slice(0, at), light: css.slice(at) };
const lum = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };

for (const [theme, text] of Object.entries(palettes)) {
  const v = (name) => {
    const m = text.match(new RegExp(`${name}: *(#[0-9a-fA-F]{6})`));
    assert.ok(m, `--${name} is set in the ${theme} palette`);
    return m[1];
  };
  test(`the Imperium pages keep their text readable (${theme} palette)`, () => {
    for (const t of ["text", "dim", "gold", "danger"]) for (const g of ["ground", "panel", "raised"]) assert.ok(ratio(v(`--${t}`), v(`--${g}`)) >= 4.5, `--${t} on --${g} is ${ratio(v(`--${t}`), v(`--${g}`)).toFixed(2)}:1`);
    for (const g of ["ground", "panel"]) assert.ok(ratio(v("--rule"), v(`--${g}`)) >= 3, `--rule on --${g}`);
    // the main button: ground-coloured text on spice, and on gold when hovered
    for (const fill of ["spice", "gold"]) assert.ok(ratio(v("--ground"), v(`--${fill}`)) >= 4.5, `--ground on --${fill} is ${ratio(v("--ground"), v(`--${fill}`)).toFixed(2)}:1`);
  });
}
