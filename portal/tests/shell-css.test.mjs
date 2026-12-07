// The shell's own style sheet (portal/shell/shell.css, issues 190 and 192): the phone layout, and a short list of rules that hold at every width. It is loaded after the editor page's sheets and must change
// nothing above 720 px except what that list names, so every other rule that styles a part has to sit inside a `max-width: 720px` media block (the editor page's own phone breakpoint). Only registered
// values and keyframes (they style nothing until a rule uses them) may stand outside one.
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

// What breaks the rule that nothing changes above 720 px: a style rule outside a media block that is not one of `allowed` (the selectors of the rules that hold at every width), or a media block that
// is not exactly the phone one (also inside `@supports`). A container block is allowed only when it is the plaque's wide layout (`wideBlock`) and every rule inside it is in `allowedWide`.
export function outsidePhone(source, allowed = [], allowedWide = []) {
  const bad = [];
  const phone = /^@media\s*\(\s*max-width\s*:\s*720px\s*\)$/;
  const wideBlock = /^@container\s*\(\s*min-width\s*:\s*940px\s*\)$/;
  for (const s of statements(source)) {
    if (/^@(property|keyframes)\b/.test(s.head)) continue;
    if (phone.test(s.head)) continue;
    if (wideBlock.test(s.head)) { for (const inner of statements(s.body)) if (!allowedWide.includes(inner.head)) bad.push(`inside ${s.head}: ${inner.head}`); continue; }
    if (/^@supports\b/.test(s.head)) { for (const inner of statements(s.body)) if (!phone.test(inner.head)) bad.push(`inside ${s.head}: ${inner.head}`); continue; }
    if (allowed.includes(s.head)) continue;
    bad.push(s.head);
  }
  return bad;
}

// The rules that hold at every width (issue 192), by selector. Anything else outside the phone block fails the check below, so a new rule here is a change to this list in the same pull request.
export const AT_EVERY_WIDTH = [
  "#verlabel:not([hidden]) ~ span.d-pill",
  "#sumcard .kv span",
  ".lcc-plaque .lcc-standard-none",
  ".lcc-plaque .lcc-standard-none::after",
  ".lcc-bd-headlines::after",
  "#synced[hidden]",
  "#chrome",
  "#chrome .d-alert",
  "#chrome .d-seg",
  "#chrome .d-seg button",
  "td > .boxpic",
  "tr:has(> td > .boxpic) > td",
];
export const IN_THE_WIDE_PLAQUE = [
  ".lcc-plaque .lcc-pl-nameplate",
  ".lcc-plaque .lcc-standard-none::before",
  ".lcc-plaque .lcc-standard-none::after",
];

test("the shell style sheet is the last sheet of the page, after the editor page's own", { skip }, () => {
  const sheets = resources(dom.parseHTML(read("shell/index.html")).document).filter((r) => r.kind === "style").map((r) => r.path);
  assert.equal(sheets.at(-1), "/shell/shell.css");
  assert.ok(sheets.indexOf("/shell/shell.css") > sheets.indexOf("/app.css"));
  assert.equal(sheets.filter((p) => p === "/shell/shell.css").length, 1);
});

test("nothing in the shell style sheet reaches a window wider than 720 px except the rules listed for every width", () => {
  assert.deepEqual(outsidePhone(css, AT_EVERY_WIDTH, IN_THE_WIDE_PLAQUE), []);
  assert.equal(outsidePhone(css).length, AT_EVERY_WIDTH.length + IN_THE_WIDE_PLAQUE.length, "without the lists, those rules and the rules of the wide plaque block are what the check reports");
  assert.ok(statements(css).some((s) => /^@media\s*\(\s*max-width\s*:\s*720px\s*\)$/.test(s.head)), "no phone block at all");
});

test("the check is shown to fire: a rule outside the phone block, another width, a rule in an @supports block outside it", () => {
  assert.deepEqual(outsidePhone("body { margin: 0 }"), ["body"]);
  assert.deepEqual(outsidePhone("@media (max-width: 900px) { a { b: c } }"), ["@media (max-width: 900px)"]);
  assert.deepEqual(outsidePhone("@media (min-width: 721px) { a { b: c } }"), ["@media (min-width: 721px)"]);
  assert.equal(outsidePhone("@supports not (x: y) { a { b: c } }").length, 1);
  assert.deepEqual(outsidePhone("a { b: c }", ["a"]), [], "a listed selector is let through");
  assert.deepEqual(outsidePhone("a { b: c } d { e: f }", ["a"]), ["d"], "an unlisted one is not");
  assert.deepEqual(outsidePhone("@container (min-width: 940px) { a { b: c } }", [], ["a"]), []);
  assert.deepEqual(outsidePhone("@container (min-width: 940px) { d { e: f } }", [], ["a"]), ["inside @container (min-width: 940px): d"]);
  assert.deepEqual(outsidePhone("@container (min-width: 500px) { a { b: c } }", [], ["a"]), ["@container (min-width: 500px)"], "another container width is not the wide plaque");
  assert.deepEqual(outsidePhone("@property --x { syntax: '<length>'; inherits: false; initial-value: 0px; } @media (max-width: 720px) { a { b: c } }"), []);
});

test("the shell style sheet holds the four things issue 190 asks for, and what issue 192 asks for at every width", () => {
  const wide = statements(css).filter((s) => !/^@/.test(s.head));
  const rule = (sel) => (wide.find((s) => s.head === sel) ?? assert.fail(sel + " is not a rule at every width")).body;
  assert.match(rule("#verlabel:not([hidden]) ~ span.d-pill"), /display:\s*none/, "one Read-only pill at every width, not two");
  assert.match(rule("#sumcard .kv span"), /word-break:\s*normal/, "a summary tile does not break a word in two");
  assert.match(rule(".lcc-plaque .lcc-standard-none"), /font-size:\s*0/, "the dash of an empty Top contributors banner is hidden");
  assert.match(rule(".lcc-plaque .lcc-standard-none::after"), /content:\s*"Names not shown"/, "and says what is missing");
  assert.match(rule(".lcc-bd-headlines::after"), /content:\s*"\? = tier earned, delivery not recorded"/, "the key to the board names the ? box");
  const plaque = statements(css).find((s) => /^@container\s*\(\s*min-width\s*:\s*940px\s*\)$/.test(s.head));
  assert.ok(plaque, "the wide plaque block");
  assert.match(plaque.body, /\.lcc-plaque \.lcc-pl-nameplate\s*\{[^}]*font-size:\s*clamp\(11px,\s*1\.1cqw,\s*24px\)/, "the house nameplates are smaller than the page's own 1.28cqw");
  const phone = statements(css).find((s) => /720px/.test(s.head)).body;
  assert.match(phone, /--hit:\s*44px/, "a 44 px hit size");
  assert.doesNotMatch(phone, /span\.d-pill/, "the one Read-only pill is a rule at every width now, not a phone rule");
  assert.match(phone, /#sumcard \.grid\s*\{[^}]*grid-template-rows:\s*repeat\(2,\s*auto\)[^}]*overflow-x:\s*auto/, "the summary is two rows that scroll sideways");
  assert.match(phone, /#nav, \.sub, \.scroll, #sumcard \.grid, #chrome \.d-seg\s*\{[^}]*mask-image:[^}]*var\(--fl\)[^}]*var\(--fr\)/, "a fade at the edge of every row and table that scrolls sideways");
  assert.match(phone, /position:\s*sticky;\s*right:\s*0/, "the action column of a table stays at the right edge");
});

test("issue 199: the Open button of the pinned column keeps its word, and the Top contributors cards close when the point's picture is hidden, both inside the phone block", () => {
  const phone = statements(css).find((s) => /720px/.test(s.head)).body;
  assert.match(phone, /\.scroll:has\(th:last-child:empty\) td:last-child \.d-btn\s*\{[^}]*white-space:\s*nowrap[^}]*overflow-wrap:\s*normal/, "the button in the pinned column does not break inside its word");
  assert.match(phone, /\.lcc-standard-foot:has\(> img\[hidden\]\)\s*\{[^}]*display:\s*none/, "the empty foot of a banner whose picture is hidden is not drawn");
  assert.match(phone, /\.lcc-standard:has\(\.lcc-standard-tip\[hidden\]\) > \.lcc-standard-cloth\s*\{[^}]*border-bottom-width:\s*5px/, "and the cloth closes with its gold edge");
  assert.equal(outsidePhone(css, AT_EVERY_WIDTH, IN_THE_WIDE_PLAQUE).length, 0, "neither rule reaches a window wider than 720 px");
});

test("the player's chrome (issue 185) has the rules it needs and nothing that hides what must show", () => {
  const wide = statements(css).filter((s) => !/^@/.test(s.head));
  const rule = (sel) => (wide.find((s) => s.head === sel) ?? assert.fail(sel + " is not a rule at every width")).body;
  assert.match(rule("#synced[hidden]"), /display:\s*none/, "the pill's hidden attribute must win over the design module's display");
  assert.match(rule("#chrome .d-seg"), /flex-wrap:\s*wrap/, "a switch of several characters wraps instead of cutting a name");
  assert.match(rule("#chrome .d-seg button"), /white-space:\s*normal/);
  const phone = statements(css).find((s) => /720px/.test(s.head)).body;
  assert.match(phone, /#chrome \.d-btn, #chrome \.d-seg button\s*\{[^}]*min-height:\s*var\(--hit\)/, "the bar's buttons and links are 44 px on a phone (the editor's button.d-btn.sm rule is more specific than the page-wide one)");
  assert.match(phone, /#chrome\s*\{[^}]*padding/);
  assert.match(phone, /#chrome \.row\s*\{[^}]*margin/, "the bar's rows are close together on a phone");
  assert.match(phone, /#chrome \.d-seg\s*\{[^}]*flex-wrap:\s*nowrap[^}]*overflow-x:\s*auto/, "the switch is one row that scrolls sideways on a phone");
});

test("the shell style sheet is small: it stays a few kilobytes and loads nothing", () => {
  assert.ok(Buffer.byteLength(css) < 8500, `${Buffer.byteLength(css)} bytes`);
  assert.ok(!/@import|url\(/.test(css.replace(/\/\*[\s\S]*?\*\//g, "")));
});
