// The Notices page of the new page (portal/shell/notices.html, served at /new/notices, issue 186): static text, no data, no write, no request of its own.
// Three kinds of check, on the page parsed with the DOM library (a development dependency of the tests only):
//   1. the same markup rules the shell page is held to (strict policy, nothing inline, no control, no outside address), with planted failures shown to be found;
//   2. the wording is held to its sources, so the text cannot drift from them: the art notice of the editor at the pinned commit (portal/vendor/notices/tau-art-notice.md, section
//      "Read-only hosted use") and the pictures the vendor manifest really holds; the notice the hosted server already shows (tools/hosted_pilot.py, NOTICE) and the operator's answers
//      (docs/HOSTED-PORTAL-DECISIONS.md);
//   3. the page carries no player data: no id-shaped text, no number but the ones the notice states.
import test from "node:test";
import assert from "node:assert/strict";
import { SKIP_NO_DOM, loadDom, read, resources, routes, sizeOf } from "./helpers/shell-page.mjs";

const dom = await loadDom();
const skip = dom ? false : SKIP_NO_DOM;
const html = read("shell/notices.html");
const table = routes();
const parse = (markup) => dom.parseHTML(markup).document;
const doc = () => parse(html);
const text = () => doc().querySelector("main").textContent.replace(/\s+/g, " ").trim();

// The rules of the markup, as sentences (an empty list is a page that keeps them). Used on the real page and, to show each rule fires, on planted copies of it.
function findings(markup) {
  const found = [];
  const d = parse(markup);
  const metas = [...d.querySelectorAll('meta[http-equiv="Content-Security-Policy"]')];
  if (metas.length !== 1) found.push("the page does not carry exactly one policy");
  else {
    const csp = metas[0].getAttribute("content");
    const directives = Object.fromEntries(csp.split(";").map((x) => x.trim().split(/\s+/)).map(([name, ...v]) => [name, v.join(" ")]));
    const want = { "default-src": "'none'", "script-src": "'self'", "style-src": "'self'", "img-src": "'self' data:", "connect-src": "'self'", "font-src": "'self'", "base-uri": "'none'", "form-action": "'none'" };
    if (JSON.stringify(directives) !== JSON.stringify(want) || /unsafe-|\*|https?:/.test(csp)) found.push("the policy is not the strict one");
  }
  if (d.querySelector('meta[name="referrer"]')?.getAttribute("content") !== "no-referrer") found.push("no no-referrer policy");
  if (!/noindex/.test(d.querySelector('meta[name="robots"]')?.getAttribute("content") ?? "")) found.push("the page may be indexed");
  for (const el of d.querySelectorAll("*")) {
    for (const a of el.attributes) {
      if (/^on/i.test(a.name)) found.push(`<${el.localName}> has the event handler ${a.name}`);
      if (a.name === "style") found.push(`<${el.localName}> has an inline style`);
      if (/^\s*(javascript|data|vbscript):/i.test(a.value) && !(el.localName === "link" && a.name === "href")) found.push(`<${el.localName} ${a.name}> holds a script or data address`);
    }
  }
  if ([...d.querySelectorAll("script:not([src])")].length) found.push("an inline script");
  if (d.querySelectorAll("style").length) found.push("an inline style element");
  for (const sel of ["form", "input", "select", "textarea", "button", "iframe", "frame", "object", "embed", "base", "applet", "audio", "video", "img", "meta[http-equiv=refresh]"]) {
    if (d.querySelectorAll(sel).length) found.push(`the page holds ${sel}`);
  }
  for (const el of d.querySelectorAll("[src], [href], [action], [formaction], [poster], [data], [srcset]")) {
    for (const name of ["src", "href", "action", "formaction", "poster", "data", "srcset"]) {
      const v = el.getAttribute(name);
      if (v !== null && !/^\/(?!\/)/.test(v)) found.push(`<${el.localName} ${name}="${v}"> is not a path on this server`);
    }
  }
  if (/https?:\/\//.test(markup.replace(/<meta[^>]*>/g, "").replace(/<!--[\s\S]*?-->/g, ""))) found.push("the page holds an external address");
  const scripts = [...d.querySelectorAll("script[src]")].map((s) => s.getAttribute("src"));
  if (JSON.stringify(scripts) !== JSON.stringify(["/look-boot.js"])) found.push("the scripts are not exactly /look-boot.js: " + scripts.join(", "));
  const links = [...d.querySelectorAll("a")].map((a) => a.getAttribute("href")).sort();
  if (JSON.stringify(links) !== JSON.stringify(["/", "/new/", "/notices/tau-HOSTED-NOTICES.txt"])) found.push("the links are not exactly the portal, the start page and the licence texts: " + links.join(", "));
  return found;
}

test("the page keeps the shell page's markup rules: strict policy, nothing inline, no control, one script, three links, nothing outside this server", { skip }, () => {
  assert.deepEqual(findings(html), []);
  assert.equal(doc().documentElement.getAttribute("lang"), "en");
  assert.ok(doc().querySelector('meta[name="viewport"]'));
  assert.deepEqual([...doc().querySelectorAll("body > *")].map((e) => e.localName), ["header", "main"]);
  assert.match(doc().querySelector("title").textContent, /^Notices/);
});

test("every style sheet and script it names is a file the server can give, the stylesheets are the shell page's own in the same order, and the sheets reach no other host", { skip }, () => {
  const mine = resources(doc());
  for (const r of mine) assert.ok(table.has(r.path), `${r.path} is not in the shell or vendor manifest`);
  const shell = resources(parse(read("shell/index.html")));
  const sheets = (list) => list.filter((r) => r.kind === "style").map((r) => r.path);
  const wanted = ["/design/tokens-fremen.css", "/design/components-fremen.css", "/design/components.css", "/design/motion.css", "/design/palettes.css", "/app.css"];
  assert.deepEqual(sheets(mine), [...wanted, "/shell/shell.css"]); // then the shell's own sheet (issue 337): the 12 px floor of a card's heading and the line length
  assert.ok(sheets(shell).includes("/shell/shell.css"));
  for (const p of wanted) assert.ok(sheets(shell).includes(p), `${p} is not one the shell page loads`);
  assert.ok(!mine.some((r) => r.kind !== "style" && r.path.startsWith("/shell/")), "the page loads none of the shell's scripts");
  const order = mine.map((r) => r.path);
  assert.ok(order.indexOf("/look-boot.js") > order.indexOf("/design/components-fremen.css"), "look-boot.js comes after the two look sheets it swaps");
  for (const p of wanted) {
    const css = read(table.get(p)).replace(/\/\*[\s\S]*?\*\//g, "");
    assert.ok(!/@import/.test(css), `${p} imports another file`);
    for (const m of css.matchAll(/url\(\s*(["']?)([^)"']*)\1\s*\)/g)) assert.ok(!/^(https?:)?\/\//i.test(m[2]), `${p} names the outside address ${m[2]}`);
  }
  assert.ok(sizeOf("shell/notices.html") <= 8500, "the page is static text and stays small");
});

// ---- the art notice: the page says what the editor's own notice says, about the pictures the manifest really holds

const artNotice = read("vendor/notices/tau-art-notice.md");
const hosted = artNotice.slice(artNotice.indexOf("## Read-only hosted use"));
const entry = (folder) => hosted.split("\n").find((l) => l.startsWith("- `internal/web/static/" + folder));
const vendored = JSON.parse(read("vendor/MANIFEST.json")).files.map((f) => f.path);
const holds = (prefix) => vendored.some((p) => p.startsWith("tau/" + prefix));

// [the editor's folder, the vendored path prefix, what the page says]
const SHOWN = [
  ["item-pictures/", "item-pictures/", /Item pictures, beside the items in your inventories and lists, the picture of a reward in the tooltip of a Landsraad tier, and one picture for each kind of base container/],
  ["row-pictures/", "row-pictures/", /Research and crafting entry pictures/],
  ["skill-pictures/", "skill-pictures/", /Skill, school and school banner pictures/],
  ["research/", "research/", /Water Discipline research cards/],
  ["category-glyphs/", "category-glyphs/", /tab picture/],
  ["houses/", "houses/", /25 House symbols/],
  ["lcc/art/", "lcc/art/", /Landsraad and Specialization pictures/],
  ["maps/", "maps/arrakeen.png", /Arrakeen and Harko Village/],
  ["maps/", "maps/harko-village.png", /Arrakeen and Harko Village/],
];
const HELD = [
  ["categories/", "categories/", /category pictures of the Research and Crafting lists/],
  ["lcc/art/items/", "lcc/art/items/", /separate Landsraad reward picture files/],
  ["lcc/art/standards/", "lcc/art/standards/", /cloth-standard pictures/],
  ["maps/", "maps/hagga-basin.png", /Hagga Basin and Deep Desert map pictures/],
  ["maps/", "maps/deep-desert.png", /Hagga Basin and Deep Desert map pictures/],
  ["maps/", "maps/sink-basin.png", /map of the far north/],
  ["maps/", "maps/icons/", /map marker icons/],
];

test("every picture the page says is shown is offered by the editor's notice and is a file the manifest holds", { skip }, () => {
  const said = text();
  assert.ok(hosted.startsWith("## Read-only hosted use"), "the vendored notice has its read-only hosted use section");
  for (const [folder, prefix, words] of SHOWN) {
    const line = entry(folder);
    assert.ok(line, `the notice has an entry for ${folder}`);
    assert.match(line, /\*\*Offered/, `${folder} is offered by the notice`);
    assert.ok(holds(prefix), `the manifest holds ${prefix}`);
    assert.match(said, words);
  }
});

test("every picture the page says is not shown is not offered by the editor's notice and is not in the manifest", { skip }, () => {
  const said = text();
  for (const [folder, prefix, words] of HELD) {
    const line = entry(folder);
    assert.ok(line, `the notice has an entry for ${folder}`);
    assert.match(line, /Not offered/, `${folder} is not offered by the notice`);
    if (folder === "maps/") assert.ok(line.includes(prefix.slice("maps/".length).replace(/\/$/, "")), `the maps entry names ${prefix}`);
    assert.ok(!holds(prefix), `the manifest holds ${prefix}, which the page says is not shown`);
    assert.match(said, words);
  }
  // the two hub maps are the only maps of the folder the manifest holds
  assert.deepEqual(vendored.filter((p) => p.startsWith("tau/maps/")).sort(), ["tau/maps/arrakeen.png", "tau/maps/harko-village.png"]);
});

test("the art notice says the same terms as the editor's notice: Funcom's artwork, not licensed here, signed-in players only, own address, no other site, taken out on request, unofficial", { skip }, () => {
  const said = text();
  for (const words of [/belongs to Funcom/, /not licensed by this project/, /MIT licence/, /only to players who are signed in/, /which item, skill, house, category or place a row of your own data means/,
    /served unchanged from this site's own address, with no request to any other site/, /No picture from a companion app or from any other third party/, /taken out/,
    /unofficial fan project/, /not affiliated with or endorsed by Funcom/]) assert.match(said, words);
  for (const words of [/belongs to Funcom/, /not covered by this repository's MIT licence/, /shown only to players who are signed in/, /served unchanged/, /no request to any other site/,
    /No picture from a companion app or from any other third party/, /not affiliated with or endorsed by Funcom/, /removed on request/]) assert.match(hosted, words);
  const hostedNotices = read("vendor/notices/tau-HOSTED-NOTICES.txt");
  assert.match(hostedNotices, /The artwork belongs to\s+Funcom/);
  assert.match(hostedNotices, /is not licensed by this project/);
  assert.match(hostedNotices, /unofficial\s+fan project/);
});

// ---- the data lines: the notice the hosted server shows, and the operator's answers

const pilot = read("../tools/hosted_pilot.py").replace(/\\"/g, '"').replace(/"\s*\n\s*"/g, "");
const decisions = read("../docs/HOSTED-PORTAL-DECISIONS.md");

test("the data lines say what the notice of the hosted server says (read, who sees it, how long, cookies, unlink and delete)", { skip }, () => {
  const said = text();
  for (const sentence of [
    "Your own character's data, read from the game server's admin console by the operator, or by a read-only helper the operator runs. To find your character the helper lists the players on the server and reads each one's profile to compare the Steam id, so players who have never signed in here are read in passing too: it keeps only a scrambled copy (a keyed hash) of each id, in memory, and writes nothing down about anyone who has not signed in. It never touches your game or your Steam account.",
    "When you sign in and have no data yet; when you open your page (it asks for fresh data at most every five minutes); and in the background every few hours, at the operator's setting.",
    "You, after you sign in with Steam, and the operator. Steam tells this site that you are you, and nothing else. The traffic to this site passes through a third-party service that ends the secure connection for the operator, so that service can technically see what is sent, including your pages and the return address of your Steam sign-in.",
    "Until you delete it or the operator removes it. Nothing is sold or shared.",
    "Nightly copies of the operator's link list and deletion markers are kept for up to 30 days.",
    "Only what signing in needs: one short-lived cookie while you sign in and one while you are signed in. No tracking, no ads, nothing loaded from other sites.",
    "The pages also keep your display choices (theme, look, motion, open tab, scroll position) in your browser's local and session storage; no player data is stored there.",
    "Sign in and press \"Unlink and delete my data\"",
    "Your character data is deleted from this site at once and is never shown again. Your Steam id and the operator's note are taken out of the operator's link list when the unlink finishes; if that step fails the operator is alerted and removes them, and you are still not shown meanwhile. One thing is kept so that you are not shown again: a scrambled copy of your Steam id (a salted hash). The salt is kept in the same file and Steam ids are easy to enumerate, so whoever holds that file can work your id out from it; it is readable only by the operator's own accounts. Nightly copies made before you deleted can still hold your link row until they expire, within 30 days, and the operator may hold copies of their own, which they delete by hand.",
  ]) {
    assert.ok(said.includes(sentence), `the page lacks: ${sentence}`);
    assert.ok(pilot.includes(sentence.replace(/^Sign in and press "Unlink and delete my data"$/, "Unlink and delete my data")), `the hosted server's notice no longer says: ${sentence}`);
  }
  assert.match(decisions, /Logs 14 days/);
  assert.match(decisions, /backups at most 30 days/);
  assert.match(said, /logs are kept for 14 days/);
  assert.match(said, /kept for up to 30 days/);
  assert.ok(!/Cloudflare/i.test(said), "the page names no third-party service");
  assert.ok(!/Cloudflare/i.test(pilot.slice(pilot.indexOf("NOTICE = "), pilot.indexOf("SIGN_IN = "))), "nor does the hosted server's notice");
});

test("what the page says it shows is what the decisions and the threat model say: own data only, a guild's member count and no role, a region name and no coordinates", { skip }, () => {
  const said = text();
  assert.match(decisions, /A count and the viewer's own role only/);
  assert.match(said, /Of the other members of your guild only the number of members is shown\. A base/);
  assert.ok(!/own role|your role/i.test(said), "no role is collected or shown, so the page does not say one is");
  const threat = read("../docs/HOSTED-PORTAL-THREAT-MODEL.md");
  assert.match(threat, /Region names, not places/);
  assert.match(said, /by the name of a region \(for example Hagga Rift or Deep Desert\), never by coordinates/);
  assert.match(said, /Nothing you do here changes your game, your character or your data/);
});

// ---- how a removal is asked for, and the licence texts

test("a removal of a picture is asked for by an issue on the portal's public repository or by telling the operator in the game's community, with no address for mail and no other repository", { skip }, () => {
  const said = text();
  assert.match(said, /open an issue on this portal's public GitHub repository \(Project-Arrakis\/dune-storage-inventory\), or tell the operator in the game's community, and it will be taken out/);
  assert.ok(!/tabr-tau|[A-Za-z0-9._-]+@[A-Za-z0-9.-]+|mailto:/i.test(html), "another repository or an address for mail");
  assert.deepEqual([...said.matchAll(/Project-Arrakis\/[A-Za-z0-9._-]+/g)].map((m) => m[0]), ["Project-Arrakis/dune-storage-inventory"]);
});

test("the page links to the licence texts, a plain text file the server can give, and the file is the vendored one the manifest pins", { skip }, () => {
  const link = doc().querySelector("#licences-link");
  assert.equal(link.getAttribute("href"), "/notices/tau-HOSTED-NOTICES.txt");
  assert.ok(!link.hasAttribute("target"));
  assert.ok(table.has("/notices/tau-HOSTED-NOTICES.txt"), "the licence texts are not a file the server can give");
  assert.ok(vendored.includes("notices/tau-HOSTED-NOTICES.txt"));
  assert.ok(!table.has("/notices/tau-art-notice.md") && !table.has("/notices/tau-LICENSE"), "no other notices file is served");
  const licences = read("vendor/notices/tau-HOSTED-NOTICES.txt");
  assert.match(licences, /MIT License/);
  assert.match(licences, /reproduces each\s+licence in full/);
});

// ---- no player data

test("the page holds no data of a player: no id-shaped text, no address, and no number but the ones the notice states", { skip }, () => {
  const said = text();
  const numbers = (said.match(/\d+/g) ?? []).sort();
  assert.deepEqual(numbers, ["14", "14", "25", "30", "30"], "the numbers on the page are the 25 House symbols, 14 days of logs (twice) and 30 days of backups (twice)");
  assert.ok(!/\d{6,}/.test(html), "a long number");
  assert.ok(!/[0-9a-f]{20,}/i.test(html.replace(/<path d="[^"]*"/g, "")), "a hex or token-like run");
  assert.ok(!/@|\bsteamcommunity\b|\b76561\d*/i.test(html), "an address or a Steam id");
  assert.ok(!/{{|<%|\$\{|%s|%\(/.test(html), "a placeholder that a server could fill with a name");
  assert.ok(!/[A-Za-z]:\\|\/Users\/|projrects|dune-prod/.test(html), "a path or a private name");
});

// Planted failures: each rule above is shown to fire on a copy of the page with the fault in it.
test("planted markup is found: a handler, an inline script, an outside script, a form, an outside link, a picture, a looser policy, an inline style, a second script", { skip }, () => {
  const bad = (from, to) => {
    assert.ok(html.includes(from), `the planting point ${from} is in the page`);
    return findings(html.replace(from, to));
  };
  const expect = (list, pattern, what) => assert.ok(list.some((s) => pattern.test(s)), `${what} not found: ${list.join("; ")}`);
  expect(bad("<h1>", '<h1 onclick="x()">'), /event handler/, "an inline handler");
  expect(bad("</head>", "<script>alert(1)</script></head>"), /inline script/, "an inline script");
  expect(bad('<script src="/look-boot.js">', '<script src="https://elsewhere.test/x.js"></script><script src="/look-boot.js">'), /not a path on this server|scripts are not exactly/, "an outside script");
  expect(bad("</main>", "<form method=post action=/unlink><input name=a></form></main>"), /holds form|holds input/, "a form");
  expect(bad('href="/new/"', 'href="https://elsewhere.test/"'), /not a path on this server|external address/, "an outside link");
  expect(bad("</main>", '<img src="/item-pictures/x.png"></main>'), /holds img/, "a picture");
  expect(bad("script-src 'self'", "script-src 'self' 'unsafe-inline'"), /strict one/, "a looser policy");
  expect(bad("<h2>", '<h2 style="color:red">'), /inline style/, "an inline style");
  expect(bad('<script src="/look-boot.js"></script>', '<script src="/look-boot.js"></script><script src="/shell/adapter.js"></script>'), /scripts are not exactly/, "a second script");
  expect(bad('<a class="d-btn" id="start-link" href="/">', '<a class="d-btn" id="start-link" href="/">x</a><a href="/unlink">'), /links are not exactly/, "a fourth link");
  expect(bad("</main>", "<button type=button>Delete</button></main>"), /holds button/, "a button");
});
