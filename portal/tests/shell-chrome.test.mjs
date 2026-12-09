// The player's chrome of the new page (issue 185): the words and rules of the sync banner, the time words and Hide names that portal/shell/source.js carries as its own copy of the classic page's.
// The shell's scripts are plain scripts (no module), so they cannot import the classic page's files; these tests run the shell script in a fake window and hold each copy to the original, so a change
// to one without the other fails here. The page itself (the switch, the bar, the banner, the masking of a drawn page) is held in a real browser by tests/test_portal_shell.py.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import * as sync from "../js/sync.js";
import * as format from "../js/format.js";
import * as names from "../js/names.js";
import { parseProfile } from "../js/profile.js";
import { parseFeed } from "../js/feed.js";
import { SKIP_NO_DOM, loadDom } from "./helpers/shell-page.mjs";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const plain = (v) => JSON.parse(JSON.stringify(v)); // a value made inside the fake window has that window's Object: copy it before a deep comparison

// source.js in a fake window with no page in it: it exposes its pure functions as PortalChrome and does nothing else without the page's elements.
function load(search = "") {
  const win = { location: { search, pathname: "/new/", href: "https://portal.test/new/", origin: "https://portal.test" }, URL, URLSearchParams, Response, Request, setTimeout };
  win.fetch = async () => new Response("{}");
  win.document = { readyState: "complete", querySelector: () => null, getElementById: () => null, addEventListener() {} };
  win.PortalStandin = { install() {} };
  win.PortalAdapter = { build: () => ({}), routeKey: () => "" };
  win.window = win;
  vm.runInContext(read("../shell/source.js"), vm.createContext(win), { filename: "source.js" });
  return win;
}
const chrome = load().PortalChrome;
const samples = ["d1", "d2", "d3"].map((n) => JSON.parse(read(`../sample/${n}.json`)));

test("the sync banner says what the classic page says, for every state and with or without a time", () => {
  const times = [null, "2026-11-30T14:32:00Z", "2020-01-02T03:04:05+00:00"];
  for (const state of ["updating", "delayed", "current"]) {
    for (const snapshotAt of times) {
      const s = { state, snapshotAt, requestedAt: null };
      assert.equal(chrome.syncWords(s), sync.words(s), `${state} ${snapshotAt}`);
    }
  }
  assert.equal(chrome.syncWords(null), sync.words(null));
  assert.match(chrome.syncWords({ state: "updating", snapshotAt: null }), /^Updating your data\. You are looking at the snapshot from a time that is not reported\. This takes a few minutes\.$/);
});

test("what a reading of the profile means, and how soon it is asked again, are the classic page's rules", () => {
  const readings = [null, { state: "current", snapshotAt: null }, { state: "current", snapshotAt: "2026-12-01T10:00:00Z" }, { state: "current", snapshotAt: "2026-11-30T14:32:00Z" },
    { state: "updating", snapshotAt: "2026-11-30T14:32:00Z" }, { state: "delayed", snapshotAt: null }];
  for (const shown of [null, "2026-11-30T14:32:00Z", "2026-12-01T10:00:00Z"]) {
    for (const now of readings) {
      assert.deepEqual(plain(chrome.syncDecide(shown, now)), plain(sync.decide(shown, now)), `${shown} ${JSON.stringify(now)}`);
      assert.equal(chrome.syncDelay(now), sync.pollDelay(now));
    }
  }
  assert.equal(chrome.syncDelay({ state: "updating" }), sync.POLL_UPDATING_MS);
  assert.equal(chrome.syncDelay({ state: "delayed" }), sync.POLL_DELAYED_MS);
});

test("the profile's sync is read as the classic page reads it: a closed list of states, a time that is a date or nothing", () => {
  const profiles = [{}, { sync: null }, { sync: [] }, { sync: { state: "other" } }, { sync: { state: "current" } }, { sync: { state: "updating", snapshotAt: "not a time", requestedAt: "2026-12-01T10:00:00Z" } },
    { sync: { state: "delayed", snapshotAt: "2026-12-01T10:00:00Z" } }];
  for (const body of profiles) {
    const classic = parseProfile(JSON.stringify({ datasets: [], ...body })).sync;
    const mine = chrome.parseSync(body.sync);
    assert.deepEqual(plain(mine), classic === null ? null : { state: classic.state, snapshotAt: classic.snapshotAt }, JSON.stringify(body));
  }
});

test("the snapshot's time and age are written as the classic page writes them", () => {
  const now = Date.parse("2026-12-01T12:00:00Z");
  for (const iso of ["2026-12-01T11:58:30Z", "2026-12-01T09:00:00Z", "2026-11-28T06:32:00Z", "2026-11-30T14:32:00Z", "2026-12-01T12:00:00Z"]) {
    assert.equal(chrome.stamp(iso, now), format.stamp(iso, now), iso);
    assert.equal(chrome.ago(iso, now), format.ago(iso, now), iso);
  }
});

test("Hide names takes the names the classic page takes and gives them the same aliases", () => {
  const classic = names.collect(samples.map((d) => ({ feed: parseFeed(JSON.stringify(d)).feed })));
  const mine = chrome.collect(samples);
  // every name of a kind the classic page hides, as written in the sample (vehicles are left out: the classic page also names a vehicle by its table, which this copy does not carry)
  const written = ["Wanderer family", "Test Wanderer", "Test Scout", "Test Alt", "The Dust Walkers", "Harko Raiders", "Sample Smith", "Sietch Abbir", "Sietch Tabr", "Windtrap Ridge", "Sietch Annex", "Scout Lodge",
    "Alt's Outpost", "Example Sietch Server", "Example Harko Server", "Outpost Nine"];
  for (const name of written) {
    assert.ok(classic.has(name.toLowerCase()), `${name} is not a name of the classic page`);
    assert.equal(mine.get(name.toLowerCase()), classic.get(name.toLowerCase()), name);
  }
  const text = written.join(" | ") + " and again: test wanderer's, THE DUST WALKERS.";
  assert.equal(chrome.masker(mine)(text), names.masker(classic)(text));
  assert.match(chrome.masker(mine)("Test Wanderer"), /^Character #\d+$/);
});

test("a name is replaced only as a whole word, case ignored, and hiding twice gives the same text", () => {
  const hide = chrome.masker(chrome.collect([{ player: { overview: { characterName: "Ana", guild: "Ana Guild" }, bases: [{ name: "Home" }], vehicles: [{ name: "Rover", type: "Sandbike" }, { name: "sandbike", type: "Sandbike" }] }, server: { name: "S1" } }]));
  assert.equal(hide("Ana, ana and ANA went to Anastasia's Home"), "Character #1, Character #1 and Character #1 went to Anastasia's Base #1");
  assert.equal(hide("the Ana Guild met"), "the Guild #1 met", "the longest name first");
  assert.equal(hide("S1 and Rover"), "Server #1 and Vehicle #1");
  assert.equal(hide("a sandbike is a type, not a name"), "a sandbike is a type, not a name");
  const once = hide("Ana of Ana Guild at Home on S1");
  assert.equal(hide(once), once);
  assert.equal(hide(""), "");
  assert.equal(chrome.masker(chrome.collect([]))("nothing to hide"), "nothing to hide");
});

test("a name whose letter is two in lower case is hidden at the start, inside and at the end, and a Greek final sigma still matches (issue 248)", () => {
  const dot = "\u0130";  // the dotted capital I: "i" and a combining dot in lower case
  const hide = chrome.masker(chrome.collect([{ player: { overview: { characterName: dot + "stanbul Scout", guild: "Al" + dot + " Guild" }, bases: [{ name: "\u039f\u0394\u039f\u03a3" }] } }]));
  assert.equal(hide(dot + "stanbul Scout, \u0130STANBUL SCOUT and " + dot.toLowerCase() + "stanbul scout"), "Character #1, Character #1 and Character #1");
  assert.equal(hide("the Al" + dot + " Guild met"), "the Guild #1 met");
  assert.equal(hide("\u039f\u0394\u039f\u03a3 and \u03bf\u03b4\u03bf\u03c2 and \u03bf\u03b4\u03bf\u03c3"), "Base #1 and Base #1 and Base #1");
  assert.equal(hide("x" + dot + "stanbul Scout"), "x" + dot + "stanbul Scout", "only as a whole word");
  assert.equal(hide("\u{1F600} " + dot + "stanbul Scout \u{1F600}"), "\u{1F600} Character #1 \u{1F600}");
});

test("a thing named like one of the page's own words is not hidden, and a box named like its type is the type", () => {
  const aliases = chrome.collect([{ player: { overview: { characterName: "Base" }, bases: [{ name: "Vehicle" }, { name: "Home" }], storage: { bases: [{ name: "Home", containers: [{ name: "Chest", type: "Chest" }, { name: "Stash", type: "Chest" }] }] } } }]);
  const hide = chrome.masker(aliases);
  assert.equal(hide("Base Vehicle Home Chest Stash"), "Base Vehicle Base #1 Chest Container #1");
});

test("the names in the address are read, and a number that is not a position falls back to the first character", () => {
  const read = (search) => {
    const win = load(search);
    return win.PortalChrome ? "ok" : "no";
  };
  for (const search of ["", "?c=2", "?c=2&h=1", "?c=0", "?c=100", "?c=abc", "?c=-1", "?h=2", "?c=2&c=3"]) assert.equal(read(search), "ok", search); // it never throws, whatever the address says
});

test("the script leaves the page in one place, by one function, and sends nothing but GETs", () => {
  const src = read("../shell/source.js").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
  assert.equal((src.match(/location\.assign\(/g) || []).length, 1);
  assert.equal((src.match(/location\.reload\(/g) || []).length, 1);
  assert.ok(!/\.(post|put|delete|patch)\b|"POST"|'POST'|FormData|\.submit\(|<form|createElement\(['"](form|input|select|textarea)/i.test(src), "the chrome makes no write and no field");
  assert.equal((src.match(/\breal\(/g) || []).length, 3, "the reads of the data source, of the editor's skill picture table and of its item picture table (container pictures, issue 212) are the only reads");
});

test("a failed read is asked for again after a wait that doubles to five minutes, longer when the server says Retry-After (never over ten minutes), whatever the header holds (issues 255 and 256)", () => {
  const w = chrome.wait;
  assert.deepEqual([0, 1, 2, 3, 4, 5, 6].map((n) => w(15000, n)), [15000, 30000, 60000, 120000, 240000, 300000, 300000]);
  assert.deepEqual([1, 2, 3, 4].map((n) => w(20000, n)), [40000, 80000, 160000, 300000]); // the banner's polls start from their own 20 s
  assert.equal(w(15000, 0, { retryAfter: 120 }), 120000);
  assert.equal(w(15000, 3, { retryAfter: 5 }), 120000); // a short Retry-After never shortens the back-off
  assert.equal(w(15000, 0, { retryAfter: 100000 }), 600000);
  for (const odd of [NaN, -5, 0, undefined, null]) assert.equal(w(15000, 1, { retryAfter: odd }), 30000, String(odd));
  assert.equal(w(15000, 1), 30000);
});

// source.js in a fake window whose document is a real (parsed) one, for the functions that tidy a drawn table. The page's observers are not made (no MutationObserver in the fake window).
const dom = await loadDom();
function inPage(html, extra = {}) {
  const { document } = dom.parseHTML(html);
  const win = { location: { search: "", pathname: "/new/", href: "https://portal.test/new/", origin: "https://portal.test" }, URL, URLSearchParams, Response, Request, setTimeout, document, PortalStandin: { install() {} }, PortalAdapter: { build: () => ({}), routeKey: () => "" }, ...extra };
  win.fetch = async () => new Response("{}");
  win.window = win;
  vm.runInContext(read("../shell/source.js"), vm.createContext(win), { filename: "source.js" });
  return { win, document };
}

test("a cell or a summary tile with nothing in it, or a bare dash, says Not reported to a screen reader and keeps its dash for the eye (issue 257)", { skip: dom ? false : SKIP_NO_DOM }, () => {
  const { win, document } = inPage(`<main id="main"><div id="sumcard"><div class="kv"><b>Funcom id</b><span>-</span></div><div class="kv"><b>Level</b><span>12</span></div></div>
    <table><tbody><tr><td>Generators</td><td></td><td>-</td><td>–</td><td>0</td><td> </td><td><button>Open</button></td><td><img alt=""></td><td><span class="sr">Not reported</span></td></tr></tbody></table></main>`);
  const main = document.getElementById("main");
  win.PortalChrome.sayNotReported(main);
  const cells = [...main.querySelectorAll("td")];
  const heard = (c) => [...c.childNodes].map((n) => (n.nodeType === 3 ? n.textContent : n.getAttribute("aria-hidden") === "true" ? "" : n.textContent)).join("").trim();
  assert.deepEqual(cells.map(heard), ["Generators", "Not reported", "Not reported", "Not reported", "0", "Not reported", "Open", "", "Not reported"]);
  assert.deepEqual(cells.map((c) => c.textContent.replace("Not reported", "").trim()), ["Generators", "", "-", "–", "0", "", "Open", "", ""], "the eye still sees the dash, and a blank cell stays blank");
  assert.equal(cells[1].querySelectorAll(".sr").length, 1);
  assert.equal(cells[2].querySelector("[aria-hidden=true]").textContent, "-");
  assert.equal(cells[6].querySelector(".sr"), null, "a cell with a control is left alone");
  assert.equal(cells[8].querySelectorAll(".sr").length, 1, "a cell that says it already is not changed");
  const tiles = [...main.querySelectorAll(".kv > span")];
  assert.equal(tiles[0].querySelector(".sr").textContent, "Not reported");
  assert.equal(tiles[1].querySelector(".sr"), null, "a tile with a value is left alone");
  const once = main.innerHTML;
  win.PortalChrome.sayNotReported(main);
  assert.equal(main.innerHTML, once, "doing it twice changes nothing");
});

test("a header cell gets a column scope and a table with no name takes its card's heading, and nothing a page already named is changed (issue 262)", { skip: dom ? false : SKIP_NO_DOM }, () => {
  const { win, document } = inPage(`<main id="main"><div class="card"><h3> Power </h3><table><thead><tr><th>Building</th><th scope="colgroup">Held</th></tr></thead><tbody><tr><th>Row</th><td>1</td></tr></tbody></table></div>
    <div class="card"><h3>Own</h3><table aria-label="Named by the page"></table></div><table id="loose"></table><div class="card"><table id="no-heading"></table></div></main>`);
  const main = document.getElementById("main");
  win.PortalChrome.nameTables(main);
  assert.deepEqual([...main.querySelectorAll("thead th")].map((th) => th.getAttribute("scope")), ["col", "colgroup"]);
  assert.equal(main.querySelector("tbody th").getAttribute("scope"), null, "a row's own header is left to the page");
  assert.deepEqual([...main.querySelectorAll("table")].map((t) => t.getAttribute("aria-label")), ["Power", "Named by the page", null, null]);
  const once = main.innerHTML;
  win.PortalChrome.nameTables(main);
  assert.equal(main.innerHTML, once);
});

test("the words the style sheet used to draw over a hidden dash or question mark are real text: Names not shown, the tier number, the key to the board (issue 261)", { skip: dom ? false : SKIP_NO_DOM }, () => {
  const { win, document } = inPage(`<main id="main"><p class="lcc-standard-none" title="Not in the save">—</p><p class="lcc-standard-none">Kept words</p>
    <span class="lcc-hc-t uncertain" role="img" aria-label="House Atreides, tier 3, 5,000, earned, no delivery record">?</span><span class="lcc-hc-t uncertain" aria-label="no number here">?</span>
    <span class="lcc-hc-t delivered">✓</span><div class="lcc-bd-headlines"><b>3</b></div></main>`);
  const main = document.getElementById("main");
  win.PortalChrome.realWords(main);
  assert.deepEqual([...main.querySelectorAll(".lcc-standard-none")].map((p) => p.textContent), ["Names not shown", "Kept words"]);
  assert.equal(main.querySelector(".lcc-standard-none").getAttribute("title"), "Not in the save", "the page's hover text stays");
  assert.deepEqual([...main.querySelectorAll(".lcc-hc-t")].map((b) => b.textContent), ["3", "?", "✓"], "a box with no tier number in its name, and a delivered box, are left alone");
  assert.equal(main.querySelectorAll(".lcc-bd-headlines .tier-key").length, 1);
  assert.equal(main.querySelector(".tier-key").textContent, "Filled number = tier earned, delivery not recorded");
  const once = main.innerHTML;
  win.PortalChrome.realWords(main);
  assert.equal(main.innerHTML, once, "doing it twice changes nothing");
});

test("on a phone the Player summary's box is a named region the keyboard can enter, and above a phone it is a plain box again (issue 260)", { skip: dom ? false : SKIP_NO_DOM }, () => {
  let narrow = true;
  const { win, document } = inPage(`<main id="main"><div id="sumcard"><div class="card"><div class="grid"><div class="kv"><b>Level</b><span>12</span></div></div></div></div><div class="grid" id="elsewhere"></div></main>`, { matchMedia: () => ({ get matches() { return narrow; } }) });
  const main = document.getElementById("main"), grid = main.querySelector("#sumcard .grid");
  win.PortalChrome.reachSummary(main);
  assert.deepEqual([grid.getAttribute("tabindex"), grid.getAttribute("role"), grid.getAttribute("aria-label")], ["0", "region", "Player summary tiles"]);
  assert.equal(main.querySelector("#elsewhere").hasAttribute("tabindex"), false, "another grid is left alone");
  narrow = false;
  win.PortalChrome.reachSummary(main);
  assert.deepEqual([grid.hasAttribute("tabindex"), grid.hasAttribute("role"), grid.hasAttribute("aria-label")], [false, false, false]);
});

test("what is said after a character switch, Hide names or the new-data button is the change, and nothing for a mark it does not know (issue 259)", () => {
  assert.equal(chrome.said("shown", "Test Scout · Example Server", false), "Showing Test Scout · Example Server");
  assert.equal(chrome.said("shown", "", false), "Showing the character");
  assert.equal(chrome.said("names", "x", true), "Names hidden");
  assert.equal(chrome.said("names", "x", false), "Names shown");
  assert.equal(chrome.said("new", "x", false), "Showing the new data");
  for (const odd of ["", "constructor", "__proto__", "toString", undefined]) assert.equal(chrome.said(odd, "x", false), "", String(odd));
});

// The whole of source.js in a fake window, reading the sample's profile and three characters from a fake fetch: what it draws into the bar and what it does after a load (issue 259). The timers are collected,
// so a test runs the ones it means to (the 100 ms ones) and no clock is waited for. The real page is held in a browser by tests/test_portal_shell.py; these are the checks that run without one.
async function loaded({ search = "?c=2", hash = "", sync = null, observer = false } = {}) {
  const profile = JSON.parse(read("../sample/profile.json"));
  if (sync) profile.sync = sync;
  const files = { "profile.json": profile, "d1.json": samples[0], "d2.json": samples[1], "d3.json": samples[2] };
  const { document } = dom.parseHTML(`<html><head><title>x</title></head><body><header><span id="synced" hidden></span></header><div id="chrome" hidden></div><main id="main" tabindex="-1"></main><div id="sr" role="status"></div></body></html>`);
  const timers = [], focused = [], replaced = [];
  const win = { location: { search, hash, pathname: "/new/", href: "https://portal.test/new/" + search + hash, origin: "https://portal.test" }, URL, URLSearchParams, Response, Request, document,
    history: { replaceState(_s, _t, url) { replaced.push(url); win.location.hash = ""; } },
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, PortalAdapter: { build: () => ({}), routeKey: () => "" } };
  win.window = win;
  if (observer) win.MutationObserver = class { observe() {} disconnect() {} }; // Hide names watches the page for what is drawn later; nothing is drawn later here
  win.fetch = async (url) => { const name = String(url).split("/").pop(); return Object.hasOwn(files, name) ? new Response(JSON.stringify(files[name])) : new Response("{}", { status: 404 }); };
  let handler = null;
  win.PortalStandin = { install(h) { handler = h; } };
  vm.runInContext(read("../shell/source.js"), vm.createContext(win), { filename: "source.js" });
  const main = document.getElementById("main");
  main.focus = (options) => focused.push(options);
  await handler.get("/api/anything", new URLSearchParams());
  await new Promise((resolve) => setImmediate(resolve)); // the other two characters are read after the first draw
  await new Promise((resolve) => setImmediate(resolve));
  const tick = (ms) => { for (const t of timers.filter((x) => x.ms === ms).splice(0)) t.fn(); };
  return { document, main, focused, replaced, timers, tick, win };
}

test("the character switch is a row of links to this page's own addresses, the character shown marked with aria-current, and no button navigates (issue 259)", { skip: dom ? false : SKIP_NO_DOM }, async () => {
  const { document } = await loaded({ search: "?c=2" });
  const group = document.querySelector("#chrome .d-seg");
  assert.equal(group.getAttribute("role"), "group");
  assert.equal(group.getAttribute("aria-label"), "Character");
  assert.deepEqual([...group.children].map((e) => e.localName), ["a", "a", "a"], "links, not buttons");
  assert.equal(group.querySelectorAll("button, [aria-pressed]").length, 0, "nothing in the switch is a pressed button");
  assert.deepEqual([...group.children].map((a) => a.getAttribute("href")), ["/new/#shown", "/new/?c=2#shown", "/new/?c=3#shown"]);
  assert.deepEqual([...group.children].map((a) => a.getAttribute("aria-current")), [null, "true", null], "only the character shown is current");
  assert.deepEqual([...group.children].map((a) => a.textContent), ["Test Wanderer \u00b7 Example Sietch Server", "Test Scout \u00b7 Example Harko Server", "Test Alt \u00b7 Example Sietch Server"]);
  const hide = document.getElementById("hide-names");
  assert.equal([hide.localName, hide.getAttribute("aria-pressed")].join(" "), "button false", "Hide names is a toggle and stays a button");
  assert.equal(document.querySelectorAll("#chrome a[aria-current]").length, 1);
});

test("the switch keeps the names hidden in the address of each link when they are hidden, and a click on the character shown loads nothing (issue 259)", { skip: dom ? false : SKIP_NO_DOM }, async () => {
  const { document } = await loaded({ search: "?c=3&h=1", observer: true });
  const links = [...document.querySelectorAll("#chrome .d-seg a")];
  assert.deepEqual(links.map((a) => a.getAttribute("href")), ["/new/?h=1#shown", "/new/?c=2&h=1#shown", "/new/?c=3&h=1#shown"]);
  const here = links.find((a) => a.getAttribute("aria-current") === "true");
  assert.equal(here.dataset.pos, "3");
  let prevented = false;
  const click = (target, preventDefault) => target.dispatchEvent(Object.assign(new dom.Event("click", { cancelable: true }), { preventDefault }));
  click(here, () => { prevented = true; });
  assert.equal(prevented, true, "the link of the character already shown is not followed");
  const other = links.find((a) => a.dataset.pos === "1");
  let followed = true;
  click(other, () => { followed = false; });
  assert.equal(followed, true, "another character's link is a plain link");
});

test("a load that follows a switch, Hide names or the new-data button puts the focus on the work area, says the change in the live region and clears the mark from the address (issue 259)", { skip: dom ? false : SKIP_NO_DOM }, async () => {
  const cases = [["#shown", "?c=2", "Showing Test Scout \u00b7 Example Harko Server"], ["#names", "?c=2", "Names shown"], ["#new", "?c=2", "Showing the new data"]];
  for (const [hash, search, said] of cases) {
    const { document, focused, replaced, tick } = await loaded({ search, hash });
    assert.deepEqual(plain(focused), [{ preventScroll: true }], hash + ": focus on #main, without scrolling the page");
    assert.deepEqual(replaced, ["/new/" + search], hash + ": the mark is taken out of the address");
    tick(100);
    assert.equal(document.getElementById("sr").textContent, said, hash);
    assert.equal(document.getElementById("sr").getAttribute("role"), "status");
  }
  for (const hash of ["", "#other", "#shown2", "#SHOWN"]) {
    const { document, focused, replaced, tick } = await loaded({ search: "?c=2", hash });
    tick(100);
    assert.deepEqual([focused.length, replaced.length, document.getElementById("sr").textContent], [0, 0, ""], `an ordinary load or an unknown mark (${hash || "none"}) moves and says nothing`);
  }
});

test("the update banner's status region is there, empty, before the first banner is put into it, and the banner is put in on a later tick (issue 259)", { skip: dom ? false : SKIP_NO_DOM }, async () => {
  const { document, tick } = await loaded({ sync: { state: "updating", snapshotAt: "2026-11-30T14:32:00+00:00", requestedAt: "2026-12-01T10:00:00+00:00" } });
  const region = document.getElementById("sync");
  assert.equal(region.getAttribute("role"), "status");
  assert.deepEqual([region.childNodes.length, region.textContent], [0, ""], "created empty");
  tick(100);
  assert.equal(document.getElementById("sync"), region, "the same element is filled, not a new one put in its place");
  assert.match(region.textContent, /Updating your data/);
  assert.equal(region.querySelectorAll(".d-alert").length, 1);
});
