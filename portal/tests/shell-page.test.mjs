// Rules for the new shell page's markup (portal/shell/index.html, served at /new/), checked on the parsed page with a DOM library (a development dependency of the tests only):
// the same rules hygiene.test.mjs holds the classic page to (strict policy, nothing inline, no control that writes, no outside address), plus the ones that only this page has: its five
// scripts come first and in order, every address it names is a file the server can give, and the style sheets it loads reach no other host.
import test from "node:test";
import assert from "node:assert/strict";
import { SKIP_NO_DOM, loadDom, read, resources, routes } from "./helpers/shell-page.mjs";

const dom = await loadDom();
const skip = dom ? false : SKIP_NO_DOM;
const html = read("shell/index.html");
const doc = () => dom.parseHTML(html).document;
const table = routes();

test("the policy in the page is strict: only this server, no inline script or style, nothing evaluated, no framing form or base", { skip }, () => {
  const metas = [...doc().querySelectorAll('meta[http-equiv="Content-Security-Policy"]')];
  assert.equal(metas.length, 1);
  const csp = metas[0].getAttribute("content");
  const directives = Object.fromEntries(csp.split(";").map((d) => d.trim().split(/\s+/)).map(([name, ...v]) => [name, v.join(" ")]));
  assert.deepEqual(directives, {
    "default-src": "'none'", "script-src": "'self'", "style-src": "'self'", "img-src": "'self' data:", "connect-src": "'self'", "font-src": "'self'", "base-uri": "'none'", "form-action": "'none'",
  });
  assert.ok(!/unsafe-|\*|https?:/.test(csp), "the policy is too loose");
  assert.equal(doc().querySelector('meta[name="referrer"]').getAttribute("content"), "no-referrer");
  assert.match(doc().querySelector('meta[name="robots"]').getAttribute("content"), /noindex/);
});

test("no inline script, style or event handler, no form, field, frame or embedded content, no base, anywhere in the page", { skip }, () => {
  const d = doc();
  for (const el of d.querySelectorAll("*")) {
    for (const a of el.attributes) {
      assert.ok(!/^on/i.test(a.name), `<${el.localName}> has the event handler ${a.name}`);
      assert.ok(a.name !== "style", `<${el.localName}> has an inline style`);
      assert.ok(!/^\s*(javascript|data|vbscript):/i.test(a.value) || (el.localName === "link" && a.name === "href" && /^data:image\//.test(a.value)), `<${el.localName} ${a.name}> holds a script or data address`);
    }
  }
  assert.deepEqual([...d.querySelectorAll("script:not([src])")].map((s) => s.textContent.slice(0, 40)), [], "an inline script");
  assert.equal(d.querySelectorAll("style").length, 0, "an inline style element");
  for (const sel of ["form", "input", "select", "textarea", "iframe", "frame", "object", "embed", "base", "applet", "meta[http-equiv=refresh]"]) assert.equal(d.querySelectorAll(sel).length, 0, `the page holds ${sel}`);
  for (const b of d.querySelectorAll("button")) assert.equal(b.getAttribute("type"), "button", "a button that could submit");
});

test("the page names no outside address: every script, style sheet, icon and link is a path on this server", { skip }, () => {
  const d = doc();
  for (const el of d.querySelectorAll("[src], [href], [action], [formaction], [poster], [data], [srcset]")) {
    for (const name of ["src", "href", "action", "formaction", "poster", "data", "srcset"]) {
      const v = el.getAttribute(name);
      if (v === null) continue;
      assert.ok(/^\/(?!\/)/.test(v) || (el.localName === "a" && v === "#main"), `<${el.localName} ${name}="${v}"> is not a path on this server (the skip link's own #main is the one place on the page)`);
    }
  }
  const markup = html.replace(/<meta[^>]*>/g, "").replace(/<!--[\s\S]*?-->/g, "");
  assert.ok(!/https?:\/\//.test(markup), "the page holds an external address");
});

test("the shell's five scripts come first, in the documented order, before any editor file", { skip }, () => {
  const list = resources(doc()).filter((r) => r.kind === "script");
  assert.deepEqual(list.slice(0, 5).map((r) => r.path), ["/shell/readonly.js", "/shell/standin.js", "/shell/adapter.js", "/shell/source.js", "/shell/livemap-stub.js"]);
  assert.deepEqual(list.filter((r) => r.path.startsWith("/shell/")).length, 5);
  assert.ok(list.slice(0, 5).every((r) => r.where === "head" && r.blocking), "the shell scripts must run before the page's own, in the head, not deferred");
  assert.equal(new Set(list.map((r) => r.path)).size, list.length, "a script is loaded twice");
});

test("every script and style sheet the page names is a file the server can give, and every file of the shell's manifest is used", { skip }, () => {
  const names = resources(doc()).map((r) => r.path);
  for (const p of names) assert.ok(table.has(p), `${p} is not in the shell or vendor manifest`);
  const shell = JSON.parse(read("shell/MANIFEST.json")).files.map((f) => f.path).filter((p) => !p.endsWith(".html")).sort();
  assert.deepEqual(names.filter((p) => p.startsWith("/shell/")).map((p) => p.slice(7)).sort(), shell);
});

test("the style sheets the page loads reach no other host: no import and no outside address in a url()", { skip }, () => {
  for (const r of resources(doc()).filter((x) => x.kind === "style")) {
    const css = read(table.get(r.path)).replace(/\/\*[\s\S]*?\*\//g, "");
    assert.ok(!/@import/.test(css), `${r.path} imports another file`);
    for (const m of css.matchAll(/url\(\s*(["']?)([^)"']*)\1\s*\)/g)) assert.ok(!/^(https?:)?\/\//i.test(m[2]), `${r.path} names the outside address ${m[2]}`);
  }
});

test("the page draws no control that writes of its own: the only things in it are the header, bars, tab rail, work area, dialog, toast and the screen-reader line", { skip }, () => {
  const d = doc();
  assert.deepEqual([...d.querySelectorAll("body > *")].filter((e) => e.localName !== "script").map((e) => e.localName + (e.id ? "#" + e.id : "")),
    ["a", "header", "div#chrome", "div#gamewarn", "nav#nav", "main#main", "div#ask", "div#toast", "div#sr"]);
  // the player's chrome (issue 185) starts empty and hidden, and the snapshot's time in the header too: the shell's script draws both from the data it reads
  assert.equal(d.querySelector("div#chrome").hasAttribute("hidden"), true);
  assert.equal(d.querySelector("div#chrome").children.length, 0);
  const synced = d.querySelector("header time#synced");
  assert.ok(synced && synced.hasAttribute("hidden") && synced.textContent === "", "the snapshot's time is an empty hidden element of the header");
  assert.equal(d.documentElement.getAttribute("lang"), "en");
  assert.ok(d.querySelector('meta[name="viewport"]'));
  assert.ok(d.querySelector('meta[name="portal-data"][content="/portal/data/"]'), "the one data folder");
});

// Planted failures: the rules above are shown to fire on the markup they guard.
test("planted markup is found: an inline handler, an inline script, an outside script, a form, a looser policy", { skip }, () => {
  const bad = (from, to) => dom.parseHTML(html.replace(from, to)).document;
  const handler = bad("<h1>", '<h1 onclick="x()">');
  assert.ok([...handler.querySelectorAll("*")].some((el) => [...el.attributes].some((a) => /^on/i.test(a.name))));
  const inline = bad("</head>", "<script>alert(1)</script></head>");
  assert.equal(inline.querySelectorAll("script:not([src])").length, 1);
  const outside = bad('<script src="/shell/readonly.js">', '<script src="https://elsewhere.test/x.js"></script><script src="/shell/readonly.js">');
  assert.ok(resources(outside).some((r) => !table.has(r.path)));
  const form = bad("</main>", "<form><input name=a></form></main>");
  assert.equal(form.querySelectorAll("form, input").length, 2);
  const loose = bad("script-src 'self'", "script-src 'self' 'unsafe-inline'");
  assert.match(loose.querySelector('meta[http-equiv="Content-Security-Policy"]').getAttribute("content"), /unsafe-/);
});

test("the page starts with a skip link to the work area, and its navigation, control bar and work area are named (issue 262)", { skip }, () => {
  const d = doc();
  const first = d.body.firstElementChild;
  assert.equal(first.localName, "a");
  assert.equal(first.getAttribute("href"), "#main");
  assert.match(first.textContent.trim(), /^Skip to the content$/);
  assert.equal(d.getElementById("main").getAttribute("tabindex"), "-1", "the skip link's target can take the focus");
  assert.match(d.getElementById("nav").getAttribute("aria-label") ?? "", /\S/);
  assert.equal(d.getElementById("chrome").getAttribute("role"), "region");
  assert.match(d.getElementById("chrome").getAttribute("aria-label") ?? "", /\S/);
  assert.equal(d.querySelectorAll("main").length, 1);
});

// The Notices page (issue 186) is reached from the page's header, by a plain link to a file the server can give; the link is the shell's own, so no editor file changes.
test("the header links to the Notices page, a file the server can give, and the page draws no other link but the skip link", { skip }, () => {
  const links = [...doc().querySelectorAll("a")].filter((a) => a.getAttribute("href") !== "#main"); // the skip link (issue 262) goes to the work area on the same page
  assert.deepEqual(links.map((a) => [a.id, a.getAttribute("href")]), [["notices-link", "/new/notices"]]);
  assert.ok(links[0].closest("header"), "the link is in the header");
  assert.ok(table.has("/new/notices"), "/new/notices is not a file the server can give");
  assert.equal(links[0].textContent.trim(), "Notices");
  assert.ok(!links[0].hasAttribute("target"), "the link opens in the same tab");
});

// Issue 336: what a player reads before the page has drawn anything, and with scripts off, is in the portal's words (no "save", no "editor") and holds no link or control of its own.
test("the line shown while the page loads says nothing of a save or an editor, and a no-script sentence says the page needs scripts", { skip }, () => {
  const main = doc().querySelector("main#main");
  assert.equal(main.querySelector("#loading").textContent.trim(), "Loading your data...");
  assert.match(html, /<noscript><p>This page needs JavaScript to show your data\. Turn it on for this site, then reload the page\.<\/p><\/noscript>/);
  const words = html.replace(/<!--[\s\S]*?-->/g, "").replace(/<[^>]*>/g, " ");
  assert.ok(!/\b(editor|save)\b/i.test(words), "a word the hosted player should not see");
});
