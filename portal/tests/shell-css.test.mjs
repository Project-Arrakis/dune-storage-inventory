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
// is not exactly the phone one (also inside `@supports`). A container block is allowed only when it is one of the plaque's own (`containers`: its condition, as written, to the selectors of the rules
// it may hold), and every rule inside it is in that list.
export function outsidePhone(source, allowed = [], containers = {}) {
  const bad = [];
  const phone = /^@media\s*\(\s*max-width\s*:\s*720px\s*\)$/;
  for (const s of statements(source)) {
    if (/^@(property|keyframes)\b/.test(s.head)) continue;
    if (phone.test(s.head)) continue;
    if (/^@container\b/.test(s.head)) {
      if (!Object.prototype.hasOwnProperty.call(containers, s.head)) { bad.push(s.head); continue; }
      for (const inner of statements(s.body)) if (!containers[s.head].includes(inner.head)) bad.push(`inside ${s.head}: ${inner.head}`);
      continue;
    }
    if (/^@supports\b/.test(s.head)) { for (const inner of statements(s.body)) if (!phone.test(inner.head)) bad.push(`inside ${s.head}: ${inner.head}`); continue; }
    if (allowed.includes(s.head)) continue;
    bad.push(s.head);
  }
  return bad;
}

// The rules that hold at every width (issues 192 and 208), by selector. Anything else outside the phone block fails the check below, so a new rule here is a change to this list in the same pull request.
export const AT_EVERY_WIDTH = [
  "#verlabel",
  ".skip",
  ".skip:focus",
  "#sumcard .kv span",
  "#main > #portal-note",
  "#main > #portal-note > p",
  "#main > #portal-note > p:first-child",
  "#main > #portal-note > button",
  "#main > #portal-note > p:last-child:not(:first-child)",
  ".lcc-plaque .lcc-standard-none",
  ".lcc-hc-t.uncertain",
  ".lcc-bd-headlines .tier-key",
  ".card h3, h2.d-head",
  "details > summary",
  "main.notices",
  "#synced[hidden]",
  "#chrome",
  "#chrome .d-alert",
  "#chrome .d-seg",
  "#chrome .d-seg a",
  "#chrome .d-seg a:last-child",
  "#chrome .d-seg a:hover",
  "#chrome .d-seg a:focus-visible",
  '#chrome .d-seg a[aria-current="true"]',
  "td > .boxpic",
  "tr:has(> td > .boxpic) > td",
  "tr.boxrow",
  "tr.boxrow-on > td:first-child",
  ".sk-ic.sk-ph",
  ".sk-s72.sk-ph",
];
const EMPTY_BANNERS = ".lcc-plaque:has(.lcc-pl-std-a .lcc-standard-none):has(.lcc-pl-std-h .lcc-standard-none)";
// The plaque's own container blocks: the wide one (from 940 px, the artwork), the narrow one (under 940 px), a phone-width one (up to 520 px) and the middle one (600 to 939 px).
export const PLAQUE_BLOCKS = {
  "@container (min-width: 940px)": [
    ".lcc-plaque .lcc-pl-nameplate",
    ".lcc-plaque .lcc-pl-effect",
    ".lcc-plaque .lcc-pl-std-a, .lcc-plaque .lcc-pl-std-h",
    ".lcc-plaque .lcc-pl-std-a .lcc-standard-h, .lcc-plaque .lcc-pl-std-h .lcc-standard-h",
    ".lcc-plaque .lcc-pl-std-a .lcc-standard-none, .lcc-plaque .lcc-pl-std-h .lcc-standard-none",
  ],
  "@container not (min-width: 940px)": [
    EMPTY_BANNERS + " :is(.lcc-pl-std-a, .lcc-pl-std-h)",
    EMPTY_BANNERS + " .lcc-pl-standing::after",
    ".lcc-plaque .lcc-pl-nameplate",
    ".lcc-plaque .lcc-pl-faction",
  ],
  "@container (max-width: 520px)": [".lcc-plaque .lcc-pl-held"],
  "@container (min-width: 600px) and (max-width: 939px)": [EMPTY_BANNERS, ".lcc-plaque .lcc-track"],
};

test("the shell style sheet is the last sheet of the page, after the editor page's own", { skip }, () => {
  const sheets = resources(dom.parseHTML(read("shell/index.html")).document).filter((r) => r.kind === "style").map((r) => r.path);
  assert.equal(sheets.at(-1), "/shell/shell.css");
  assert.ok(sheets.indexOf("/shell/shell.css") > sheets.indexOf("/app.css"));
  assert.equal(sheets.filter((p) => p === "/shell/shell.css").length, 1);
});

test("nothing in the shell style sheet reaches a window wider than 720 px except the rules listed for every width", () => {
  assert.deepEqual(outsidePhone(css, AT_EVERY_WIDTH, PLAQUE_BLOCKS), []);
  assert.equal(outsidePhone(css).length, AT_EVERY_WIDTH.length + Object.keys(PLAQUE_BLOCKS).length, "without the lists, those rules and the plaque's container blocks are what the check reports");
  assert.equal(outsidePhone(css, AT_EVERY_WIDTH).length, Object.keys(PLAQUE_BLOCKS).length);
  assert.ok(statements(css).some((s) => /^@media\s*\(\s*max-width\s*:\s*720px\s*\)$/.test(s.head)), "no phone block at all");
});

test("the check is shown to fire: a rule outside the phone block, another width, a rule in an @supports block outside it", () => {
  assert.deepEqual(outsidePhone("body { margin: 0 }"), ["body"]);
  assert.deepEqual(outsidePhone("@media (max-width: 900px) { a { b: c } }"), ["@media (max-width: 900px)"]);
  assert.deepEqual(outsidePhone("@media (min-width: 721px) { a { b: c } }"), ["@media (min-width: 721px)"]);
  assert.equal(outsidePhone("@supports not (x: y) { a { b: c } }").length, 1);
  assert.deepEqual(outsidePhone("a { b: c }", ["a"]), [], "a listed selector is let through");
  assert.deepEqual(outsidePhone("a { b: c } d { e: f }", ["a"]), ["d"], "an unlisted one is not");
  const wide = { "@container (min-width: 940px)": ["a"] };
  assert.deepEqual(outsidePhone("@container (min-width: 940px) { a { b: c } }", [], wide), []);
  assert.deepEqual(outsidePhone("@container (min-width: 940px) { d { e: f } }", [], wide), ["inside @container (min-width: 940px): d"]);
  assert.deepEqual(outsidePhone("@container (min-width: 500px) { a { b: c } }", [], wide), ["@container (min-width: 500px)"], "another container condition is not one of the plaque's");
  assert.deepEqual(outsidePhone("@property --x { syntax: '<length>'; inherits: false; initial-value: 0px; } @media (max-width: 720px) { a { b: c } }"), []);
});

test("the shell style sheet holds the four things issue 190 asks for, and what issue 192 asks for at every width", () => {
  const wide = statements(css).filter((s) => !/^@/.test(s.head));
  const rule = (sel) => (wide.find((s) => s.head === sel) ?? assert.fail(sel + " is not a rule at every width")).body;
  assert.match(rule("#verlabel"), /display:\s*none/, "the editor's version button is never drawn: one Read-only pill at every width, and it is plain text");
  assert.match(rule("#sumcard .kv span"), /word-break:\s*normal/, "a summary tile does not break a word in two");
  assert.match(rule(".skip"), /position:\s*fixed[^}]*top:\s*-\d+px/, "the skip link is above the page until it has the focus");
  assert.match(rule(".skip:focus"), /top:\s*\d+px/, "and in view with it");
  assert.match(rule(".lcc-plaque .lcc-standard-none"), /font:\s*italic 500 12px/, "an empty Top contributors banner says Names not shown in real text (source.js), at 12 px, not as generated words over a hidden dash (issue 261)");
  assert.doesNotMatch(css, /font-size:\s*0\s*[;}]|content:\s*"(?!Top contributors)/, "no text is hidden with a zero font size or generated: the words are in the page (issue 261)");
  assert.match(rule(".lcc-bd-headlines .tier-key"), /font:\s*700 12px/, "the key to the board is a real element, at 12 px");
  assert.match(rule(".lcc-hc-t.uncertain"), /font:\s*800 12px/, "the number of an earned tier with no delivery record is real text, at 12 px");
  assert.match(rule(".card h3, h2.d-head"), /font-size:\s*var\(--t-sm\)/, "a card's heading is 12 px, not the editor's 11");
  assert.match(rule("details > summary"), /padding-block:\s*4px/, "an About row is a target of at least 24 px");
  assert.match(rule("main.notices"), /max-width:\s*75ch/, "the Notices page is one column of about 80 characters to a line, not the width of the window (issue 337)");
  assert.match(rule("#main > #portal-note"), /display:\s*flex/, "the lead and the More button of the Landsraad stand on one row");
  const plaque = statements(css).find((s) => s.head === "@container (min-width: 940px)");
  assert.ok(plaque, "the wide plaque block");
  assert.match(plaque.body, /\.lcc-plaque \.lcc-pl-nameplate\s*\{[^}]*font-size:\s*clamp\(12px,\s*1\.1cqw,\s*24px\)/, "the house nameplates are smaller than the page's own 1.28cqw, and not under 12 px");
  assert.doesNotMatch(plaque.body.replace(/\/\*[\s\S]*?\*\//g, ""), /clamp\(1[01]px|font-size:\s*(\d|10|11)px/, "no word of the wide plaque is under 12 px");
  const phone = statements(css).find((s) => /720px/.test(s.head)).body;
  assert.match(phone, /--hit:\s*44px/, "a 44 px hit size");
  assert.doesNotMatch(phone, /span\.d-pill/, "the one Read-only pill is a rule at every width now, not a phone rule");
  assert.match(phone, /#sumcard \.grid\s*\{[^}]*grid-template-rows:\s*repeat\(2,\s*auto\)[^}]*overflow-x:\s*auto/, "the summary is two rows that scroll sideways");
  assert.match(phone, /#nav, \.sub, \.scroll, #sumcard \.grid\s*\{[^}]*mask-image:[^}]*var\(--fl\)[^}]*var\(--fr\)/, "a fade at the edge of every row and table that scrolls sideways");
  assert.match(phone, /position:\s*sticky;\s*right:\s*0/, "the action column of a table stays at the right edge");
  assert.match(phone, /th\[aria-sort\]\s*\{[^}]*height:\s*var\(--hit\)/, "a sortable header is a finger size (issue 261)");
  assert.match(phone, /\.lcc-bd-layout button, \.lcc-k-tab\s*\{[^}]*min-width:\s*var\(--hit\)/, "so are the Landsraad's Grid, List and All");
  assert.match(phone, /html\[data-motion="off"\] :is\(#nav, \.sub, \.scroll, #sumcard \.grid\)\s*\{[^}]*animation:[^}]*shell-cue-l[^}]*!important/, "the scroll fade is kept when Motion is Off");
});

test("issue 199: the Open button of the pinned column keeps its word, and the Top contributors cards close when the point's picture is hidden, both inside the phone block", () => {
  const phone = statements(css).find((s) => /720px/.test(s.head)).body;
  assert.match(phone, /\.scroll:has\(th:last-child:empty\) td:last-child \.d-btn\s*\{[^}]*white-space:\s*nowrap[^}]*overflow-wrap:\s*normal/, "the button in the pinned column does not break inside its word");
  assert.match(phone, /\.lcc-standard-foot:has\(> img\[hidden\]\)\s*\{[^}]*display:\s*none/, "the empty foot of a banner whose picture is hidden is not drawn");
  assert.match(phone, /\.lcc-standard:has\(\.lcc-standard-tip\[hidden\]\) > \.lcc-standard-cloth\s*\{[^}]*border-bottom-width:\s*5px/, "and the cloth closes with its gold edge");
  assert.equal(outsidePhone(css, AT_EVERY_WIDTH, PLAQUE_BLOCKS).length, 0, "neither rule reaches a window wider than 720 px");
});

test("the player's chrome (issue 185) has the rules it needs and nothing that hides what must show", () => {
  const wide = statements(css).filter((s) => !/^@/.test(s.head));
  const rule = (sel) => (wide.find((s) => s.head === sel) ?? assert.fail(sel + " is not a rule at every width")).body;
  assert.match(rule("#synced[hidden]"), /display:\s*none/, "the pill's hidden attribute must win over the design module's display");
  assert.match(rule("#chrome .d-seg"), /flex-wrap:\s*wrap/, "a switch of several characters wraps instead of cutting a name");
  assert.match(rule("#chrome .d-seg a"), /white-space:\s*normal/, "a long character label wraps inside its link (issue 259)");
  assert.match(rule("#chrome .d-seg a"), /overflow-wrap:\s*anywhere/, "and a word with no break is broken rather than pushed out of the bar");
  assert.match(rule("#chrome .d-seg a"), /text-decoration:\s*none/, "a link in the switch has the look of the design module's segmented button, not an underlined link");
  assert.match(rule("#chrome .d-seg a"), /font:\s*600 var\(--t-sm\)/, "its text is the design module's small size, 12 px (the text floor)");
  assert.match(rule('#chrome .d-seg a[aria-current="true"]'), /box-shadow:\s*inset 0 -2px 0 var\(--c-spice\)/, "the character shown is marked, from aria-current, with the design module's own mark for a pressed segment");
  assert.doesNotMatch(css, /#chrome \.d-seg button/, "the switch holds no button any more");
  const phone = statements(css).find((s) => /720px/.test(s.head)).body;
  assert.match(phone, /#chrome \.d-btn, #chrome \.d-seg a\s*\{[^}]*min-height:\s*var\(--hit\)/, "the bar's buttons and links are 44 px on a phone (the editor's button.d-btn.sm rule is more specific than the page-wide one)");
  assert.match(phone, /#portal-empty \.d-btn\s*\{[^}]*min-height:\s*var\(--hit\)/, "the two buttons of the message for a first read that failed are 44 px on a phone");
  assert.match(phone, /#home-link\s*\{[^}]*flex:\s*1 1 0[^}]*min-width:\s*0/, "the link home shares the row with Hide names and wraps its words, so the bar is not a row taller (issue 262)");
  assert.match(phone, /#chrome\s*\{[^}]*padding/);
  assert.match(phone, /#chrome \.row\s*\{[^}]*margin/, "the bar's rows are close together on a phone");
  const bare = css.replace(/\/\*[\s\S]*?\*\//g, "");
  assert.doesNotMatch(bare, /#chrome \.d-seg\s*\{[^}]*(nowrap|overflow-x)/, "the switch does not scroll sideways behind a fade on a phone: its labels wrap (issue 259)");
  assert.doesNotMatch(bare, /#chrome \.d-seg a\s*\{[^}]*(flex:\s*none|nowrap)/, "and no link of it keeps its label on one line");
  assert.match(phone, /#chrome \.d-seg a\s*\{[^}]*flex:\s*1 1 auto/, "each link takes the room its words need and a long one goes on to the next line");
  assert.match(phone, /#chrome \.d-seg\s*\{[^}]*display:\s*flex[^}]*width:\s*100%/, "the switch is the width of the bar, and wraps (the rule at every width)");
});

test("the shell style sheet is small: it stays a few kilobytes and loads nothing", () => {
  assert.ok(Buffer.byteLength(css) < 13500, `${Buffer.byteLength(css)} bytes`);
  assert.ok(!/@import|url\(/.test(css.replace(/\/\*[\s\S]*?\*\//g, "")));
});

test("issue 337: the Notices page loads the shell style sheet after the design files, for the 12 px floor of a card's heading and its line length", { skip }, () => {
  const page = dom.parseHTML(read("shell/notices.html")).document;
  const sheets = resources(page).filter((r) => r.kind === "style").map((r) => r.path);
  assert.equal(sheets.at(-1), "/shell/shell.css");
  assert.ok(sheets.indexOf("/shell/shell.css") > sheets.indexOf("/app.css"));
  assert.ok(page.querySelector("main#main").classList.contains("notices"), "the column rule has a main to hold");
  assert.ok(page.querySelectorAll("section.card h3").length >= 3, "the section headings the 12 px rule is for");
});
