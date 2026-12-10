// Rules for the page itself: it is read-only, offline-capable and runs no feed content. These read the source.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";

const root = new URL("../", import.meta.url);
const read = (p) => readFileSync(new URL(p, root), "utf8");
const jsFiles = readdirSync(new URL("js/", root)).filter((f) => f.endsWith(".js")).map((f) => `js/${f}`);
const cssFiles = readdirSync(new URL("css/", root)).filter((f) => f.endsWith(".css")).map((f) => `css/${f}`);
const code = (p) => read(p).replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1"); // comments out

test("no way to run feed content: no HTML strings, eval or document.write", () => {
  for (const f of jsFiles) {
    const src = code(f);
    for (const bad of [/innerHTML/, /outerHTML/, /insertAdjacentHTML/, /document\.write/, /\beval\s*\(/, /new Function/, /setTimeout\s*\(\s*["'`]/, /srcdoc/]) {
      assert.ok(!bad.test(src), `${f} uses ${bad}`);
    }
  }
});

test("the page's only request is the profile and the datasets it names, from its own server, and it never writes", () => {
  for (const f of jsFiles) {
    const src = code(f);
    for (const bad of [/XMLHttpRequest/, /sendBeacon/, /WebSocket/, /EventSource/, /method\s*:\s*["'](?!GET)/i, /sessionStorage/, /indexedDB/, /document\.cookie/]) {
      assert.ok(!bad.test(src), `${f} uses ${bad}`);
    }
    if (f !== "js/theme.js") assert.ok(!/localStorage/.test(src), `${f} uses localStorage`);
    const fetches = src.match(/fetch\s*\(/g) || [];
    if (f !== "js/load.js") assert.equal(fetches.length, 0, `${f} calls fetch`);
  }
  const load = code("js/load.js");
  assert.equal((load.match(/fetch\s*\(/g) || []).length, 1);
  assert.match(load, /fetch\(base \+ name, \{ cache: "no-store", credentials: "omit" \}\)/);
  assert.match(code("js/main.js"), /const base = sample \? "sample\/" : "data\/"/); // the one folder, at this page's own address
  assert.match(code("js/main.js"), /loadAll\(base\)/);
  assert.match(load, /export async function readSync\(base\)[\s\S]*get\(base, "profile\.json"\)/); // the update banner reads the same profile, a GET, nothing else
});

test("the theme is the only thing the page keeps in the browser: one key, one id from the closed list, read, written and removed in js/theme.js alone", () => {
  const src = code("js/theme.js");
  assert.equal((src.match(/localStorage/g) || []).length, 3);  // one read, one write, one removal
  assert.deepEqual(src.match(/localStorage\.[a-zA-Z]+\(/g).sort(), ["localStorage.getItem(", "localStorage.removeItem(", "localStorage.setItem("]);
  assert.deepEqual(src.match(/var KEY = "[^"]+"/g), ['var KEY = "imperium-theme"']);
  assert.match(src, /getItem\(KEY\)/);
  assert.match(src, /setItem\(KEY, id\)/);
  assert.match(src, /removeItem\(KEY\)/);
  assert.match(src, /return known\(v\) \? v : null/);   // what is read back is checked against the closed list before it is used
  for (const f of jsFiles) if (f !== "js/theme.js") assert.ok(!/localStorage|sessionStorage|document\.cookie/.test(code(f)), `${f} stores something`);
});

test("a theme is applied by one attribute: no style is ever set from script, and the picker only reads and sets what theme.js offers", () => {
  for (const f of jsFiles) {
    const src = code(f);
    assert.ok(!/\.style\b|setProperty|cssText|adoptedStyleSheets|insertRule|createElement\(["']style/.test(src), `${f} sets a style`);
  }
  const picker = code("js/themepicker.js");
  assert.match(picker, /window\.ImperiumTheme/);
  assert.ok(!/setAttribute\(["']data-theme/.test(picker), "the picker sets the theme only through js/theme.js");
});

test("no external address anywhere in the page, scripts or styles", () => {
  for (const f of ["index.html", ...jsFiles, ...cssFiles]) {
    assert.ok(!/https?:\/\//.test(code(f).replace(/<meta[^>]*>/g, "")), `${f} holds an external address`);
  }
});

// The classic page's own policy (a meta tag: it cannot carry frame-ancestors, the hosted server's header does), pinned directive by directive (issue 250). A loosened
// directive (img-src with https:, connect-src with a host, a font-src that was not there) is a change to this map, read by a person. The shell page's is pinned the same way.
const CLASSIC_CSP = {
  "default-src": "'none'", "script-src": "'self'", "style-src": "'self'", "img-src": "'self' data:", "connect-src": "'self'", "base-uri": "'none'", "form-action": "'none'",
};
const directiveMap = (csp) => {
  const map = {};
  for (const part of csp.split(";").map((d) => d.trim()).filter(Boolean)) {
    const [name, ...values] = part.split(/\s+/);
    assert.ok(!(name in map), `the policy names ${name} twice`);
    map[name] = values.join(" ");
  }
  return map;
};

test("index.html: strict content security policy, no inline script, style or event handler", () => {
  const html = read("index.html");
  const metas = [...html.matchAll(/<meta[^>]*http-equiv="Content-Security-Policy"[^>]*>/gi)];
  assert.equal(metas.length, 1, "one policy meta tag");
  const csp = metas[0][0].match(/content="([^"]+)"/)?.[1] || "";
  assert.deepEqual(directiveMap(csp), CLASSIC_CSP);
  assert.ok(!/unsafe-inline|unsafe-eval|\*|https?:/.test(csp), "CSP is too loose");
  assert.ok(!/\sstyle\s*=/i.test(html), "inline style attribute");
  assert.ok(!/\son[a-z]+\s*=/i.test(html), "inline event handler");
  assert.ok(!/<script(?![^>]*\ssrc=)/i.test(html), "inline script");
  assert.ok(!/<form|<input|<iframe|<object|<embed/i.test(html), "a form, input or embedded content");
});

test("the policy check fires on a planted loosening of each directive", () => {
  const base = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'";
  assert.deepEqual(directiveMap(base), CLASSIC_CSP);
  const planted = [
    base.replace("img-src 'self' data:", "img-src 'self' data: https:"), base.replace("img-src 'self' data:", "img-src * data:"), base.replace("connect-src 'self'", "connect-src 'self' https://example.invalid"),
    base.replace("style-src 'self'", "style-src 'self' 'unsafe-inline'"), base.replace("default-src 'none'", "default-src 'self'"), base + "; font-src https:", base + "; frame-ancestors 'self'",
    base.replace("form-action 'none'", "form-action 'self'"), base.replace("; base-uri 'none'", ""), base + "; img-src *",
  ];
  for (const csp of planted) {
    assert.throws(() => assert.deepEqual(directiveMap(csp), CLASSIC_CSP), undefined, csp);
  }
});

test("dom.js accepts no event handler, style or script-carrying attribute", () => {
  const src = read("js/dom.js");
  assert.ok(!/["']style["']/.test(src.split("const ALLOWED")[1].split("]);")[0]));
  assert.ok(!/["']on[a-z]*["']/.test(src));
  assert.match(src, /startsWith\("aria-"\)/);
});

test("the tab list is a real ARIA tab pattern", () => {
  const src = read("js/tabs.js");
  for (const needle of ['role: "tab"', 'role: "tabpanel"', "aria-controls", "aria-selected", "ArrowRight", "ArrowLeft", "Home", "End"]) {
    assert.ok(src.includes(needle), `tabs.js lacks ${needle}`);
  }
  assert.match(read("index.html"), /role="tablist"/);
});

test("the tab ids match the plan: Tau's order for one character, Currency and Guilds for all", async () => {
  const { CHARACTER_TABS, ALL_TABS } = await import("../js/tabs.js");
  assert.deepEqual(CHARACTER_TABS.map((t) => t.id), ["landsraad", "inventory", "reputation", "crafting", "research", "sets", "skills", "specializations", "journey", "appearance", "bases", "vehicles", "storage", "map", "guild", "market", "server", "activity"]);
  assert.deepEqual(ALL_TABS.map((t) => t.id), ["currency", "guilds"]);
});

test("the stylesheets hold no hard-coded colour outside tokens.css", () => {
  for (const f of ["css/components.css", "css/portal.css", "css/board.css"]) {
    const src = code(f);
    // Every shade, washes and gradient stops included, is a token (a light theme needs its own value for each).
    for (const c of src.match(/#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)/g) || []) assert.fail(`${f} hard-codes ${c}`);
  }
});

test("the Landsraad, Skills and Specializations tabs have no write control and name no other player", () => {
  // read-only: the only box that takes text is a search box; no form, button of a form, select, text area, number box, check box, radio or switch
  for (const f of ["js/board.js", "js/skillview.js", "js/charviews.js", "js/carriedview.js", "js/knownview.js"]) {
    const src = code(f);
    for (const bad of [/h\(\s*["'](form|textarea|select|option|fieldset)["']/, /type\s*:\s*["'](submit|number|text|checkbox|radio|password|range|file|email|url|tel)["']/, /contenteditable/i, /role\s*:\s*["'](radio|switch|checkbox|slider|spinbutton|textbox)["']/, /\.requestSubmit|\.submit\(/]) {
      assert.ok(!bad.test(src), `${f} uses ${bad}`);
    }
  }
  // player only: these tabs read their own sections, never a list of players or a contributor
  for (const f of ["js/board.js", "js/landsraad.js", "js/skillview.js", "js/character.js", "js/carried.js", "js/carriedview.js", "js/known.js", "js/knownview.js"]) {
    const src = code(f);
    for (const bad of [/players\s*[\]\).:=,]/, /contributors\s*[\]\).=,]/i, /members/, /player_name/, /playerId/]) {
      assert.ok(!bad.test(src), `${f} reads ${bad}`);
    }
  }
});

// ---- the new shell page's own scripts (portal/shell/, issue 134): the same rules, read from the source. The markup of the shell page is held in shell-page.test.mjs (it needs the DOM library);
// the editor's vendored files are held by the vendor drift check and the script network inventory (tests/test_portal_scan.py), not by these rules.
const shellFiles = readdirSync(new URL("shell/", root)).filter((f) => f.endsWith(".js")).map((f) => `shell/${f}`);

test("the shell's scripts are the five the page loads, and each is held to the rules below", () => {
  assert.deepEqual(shellFiles.sort(), ["shell/adapter.js", "shell/livemap-stub.js", "shell/readonly.js", "shell/source.js", "shell/standin.js"]);
});

test("shell scripts: no way to run feed content (no HTML strings, eval or document.write) and no style set from script", () => {
  for (const f of shellFiles) {
    const src = code(f);
    for (const bad of [/innerHTML/, /outerHTML/, /insertAdjacentHTML/, /document\.write/, /\beval\s*\(/, /new Function/, /setTimeout\s*\(\s*["'`]/, /srcdoc/, /\.style\b|setProperty|cssText|adoptedStyleSheets|insertRule/]) {
      assert.ok(!bad.test(src), `${f} uses ${bad}`);
    }
  }
});

test("shell scripts: the only requests are the stand-in's pass-through and the one data read; no write, socket, beacon, worker, storage or cookie; no outside address", () => {
  for (const f of shellFiles) {
    const src = code(f);
    for (const bad of [/XMLHttpRequest/, /sendBeacon/, /WebSocket/, /EventSource/, /new Worker|SharedWorker|serviceWorker/, /method\s*:\s*["'](?!GET)/i, /localStorage/, /sessionStorage/, /indexedDB/, /document\.cookie/, /import\s*\(/, /window\.open|\.submit\(/, /https?:\/\//]) {
      assert.ok(!bad.test(src), `${f} uses ${bad}`);
    }
  }
  // only the data source and the stand-in touch the browser's fetch (the exact counts are pinned in fixtures/script-network-inventory.json)
  for (const f of shellFiles) if (!["shell/source.js", "shell/standin.js"].includes(f)) assert.ok(!/\bfetch\b/.test(code(f)), `${f} uses fetch`);
  for (const m of code("shell/source.js").matchAll(/real\([^)]*\{[^}]*\}\)/g)) assert.match(m[0], /credentials\s*:\s*["']same-origin["']/); // each read of the data source sends the cookie of this server only
});
