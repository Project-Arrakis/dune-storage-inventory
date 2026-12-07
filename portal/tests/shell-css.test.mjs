// The shell's own style sheet (portal/shell/shell.css, issue 190): the phone layout. It is loaded after the editor page's sheets and must change nothing above 720 px, so every rule that styles a part
// has to sit inside a `max-width: 720px` media block (the editor page's own phone breakpoint). Only registered values and keyframes (they style nothing until a rule uses them) may stand outside one.
// Read as text with a DOM parser for the page; no browser here (the layout itself is held by tests/test_portal_shell.py).
import test from "node:test";
import assert from "node:assert/strict";
import { SKIP_NO_DOM, loadDom, read, resources } from "./helpers/shell-page.mjs";

const dom = await loadDom();
const skip = dom ? false : SKIP_NO_DOM;
const css = read("shell/shell.css");

// The top-level statements of a style sheet, comments removed: { head, body } where body is null for a statement with no block.
export function statements(source) {
  const text = source.replace(/\/\*[\s\S]*?\*\//g, "");
  const out = [];
  let depth = 0, start = 0, headEnd = -1;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === "{") { if (depth === 0) headEnd = i; depth++; }
    else if (ch === "}") { depth--; if (depth === 0) { out.push({ head: text.slice(start, headEnd).trim(), body: text.slice(headEnd + 1, i) }); start = i + 1; } }
    else if (ch === ";" && depth === 0) { out.push({ head: text.slice(start, i).trim(), body: null }); start = i + 1; }
  }
  assert.equal(depth, 0, "unbalanced braces");
  return out;
}

// What breaks the rule that nothing changes above 720 px: a style rule outside a media block, or a media block that is not exactly the phone one (also inside `@supports`).
export function outsidePhone(source) {
  const bad = [];
  const phone = /^@media\s*\(\s*max-width\s*:\s*720px\s*\)$/;
  for (const s of statements(source)) {
    if (/^@(property|keyframes)\b/.test(s.head)) continue;
    if (phone.test(s.head)) continue;
    if (/^@supports\b/.test(s.head)) { for (const inner of statements(s.body)) if (!phone.test(inner.head)) bad.push(`inside ${s.head}: ${inner.head}`); continue; }
    bad.push(s.head);
  }
  return bad;
}

test("the shell style sheet is the last sheet of the page, after the editor page's own", { skip }, () => {
  const sheets = resources(dom.parseHTML(read("shell/index.html")).document).filter((r) => r.kind === "style").map((r) => r.path);
  assert.equal(sheets.at(-1), "/shell/shell.css");
  assert.ok(sheets.indexOf("/shell/shell.css") > sheets.indexOf("/app.css"));
  assert.equal(sheets.filter((p) => p === "/shell/shell.css").length, 1);
});

test("nothing in the shell style sheet reaches a window wider than 720 px", () => {
  assert.deepEqual(outsidePhone(css), []);
  assert.ok(statements(css).some((s) => /^@media\s*\(\s*max-width\s*:\s*720px\s*\)$/.test(s.head)), "no phone block at all");
});

test("the check is shown to fire: a rule outside the phone block, another width, a rule in an @supports block outside it", () => {
  assert.deepEqual(outsidePhone("body { margin: 0 }"), ["body"]);
  assert.deepEqual(outsidePhone("@media (max-width: 900px) { a { b: c } }"), ["@media (max-width: 900px)"]);
  assert.deepEqual(outsidePhone("@media (min-width: 721px) { a { b: c } }"), ["@media (min-width: 721px)"]);
  assert.equal(outsidePhone("@supports not (x: y) { a { b: c } }").length, 1);
  assert.deepEqual(outsidePhone("@property --x { syntax: '<length>'; inherits: false; initial-value: 0px; } @media (max-width: 720px) { a { b: c } }"), []);
});

test("the shell style sheet holds the four things issue 190 asks for", () => {
  const phone = statements(css).find((s) => /720px/.test(s.head)).body;
  assert.match(phone, /--hit:\s*44px/, "a 44 px hit size");
  assert.match(phone, /#verlabel:not\(\[hidden\]\)\s*~\s*span\.d-pill\s*\{\s*display:\s*none/, "one Read-only pill, not two");
  assert.match(phone, /#sumcard \.grid\s*\{[^}]*grid-template-rows:\s*repeat\(2,\s*auto\)[^}]*overflow-x:\s*auto/, "the summary is two rows that scroll sideways");
  assert.match(phone, /#nav, \.sub, \.scroll, #sumcard \.grid\s*\{[^}]*mask-image:[^}]*var\(--fl\)[^}]*var\(--fr\)/, "a fade at the edge of every row and table that scrolls sideways");
  assert.match(phone, /position:\s*sticky;\s*right:\s*0/, "the action column of a table stays at the right edge");
});

test("the shell style sheet is small: it stays a few kilobytes and loads nothing", () => {
  assert.ok(Buffer.byteLength(css) < 6000, `${Buffer.byteLength(css)} bytes`);
  assert.ok(!/@import|url\(/.test(css.replace(/\/\*[\s\S]*?\*\//g, "")));
});
