// The Appearance tab (js/appearance.js, js/appearanceview.js): reading the server's answer, choosing the picture, and the page it draws, run in a plain context with linkedom's
// document and no browser (the real-browser run is tests/test_portal_page.py). The server's side is tests/test_appearance.py and tests/test_hosted_appearance.py; the choice of
// picture is held to the same cases there (tests/fixtures/appearance-pick.json).
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { SKIP_NO_DOM, loadDom } from "./helpers/shell-page.mjs";
import { parse, pick } from "../js/appearance.js";

const fixture = JSON.parse(readFileSync(new URL("fixtures/appearance-pick.json", import.meta.url), "utf8"));
const dom = await loadDom();
const skip = dom ? false : SKIP_NO_DOM;

const T0 = "2026-12-04T20:00:00+00:00", T1 = "2026-12-07T05:00:00+00:00";
const img = (n, view, variant, extra = {}) => ({ src: `appearance/i${n}.webp`, view, variant, eyes: "default", weapon: null, capturedAt: T0, width: 512, height: view === "avatar" ? 512 : 900,
  state: "current", added: [], removed: [], ...extra });
const gear = (extra = {}) => ({ observedAt: T1, readAtLatestUpdate: true, truncated: false,
  equipped: [{ item: "Light_Helmet", name: "Hood of the Wanderer", slot: "Helmet" }, { item: "Light_Top", slot: "Top" }],
  weapons: [{ item: "Maula_Pistol", name: "Maula Pistol" }, { item: "Sword_A", name: "Sword A" }], tools: [{ item: "Scanner_Tool", name: "Scanner" }], ...extra });
const answer = (over = {}) => ({ schema: 1, images: [], gear: gear(), displayWeapon: { item: "Maula_Pistol", name: "Maula Pistol", source: "default" },
  weaponNote: "The Console lists the weapons in your hotbar. It does not say which one is drawn.", defaults: { variant: "hooded", eyes: "default" },
  applied: { armorVariant: { status: "unknown" }, transmog: { status: "unknown" }, swatch: { status: "unknown" }, helmetVisibility: { status: "unknown" }, eyesOfIbad: { status: "unknown" } }, ...over });

test("the page's choice of picture follows the shared cases, the same ones the server is held to", () => {
  assert.ok(fixture.cases.length >= 10);
  for (const c of fixture.cases) {
    const got = pick(fixture.images.filter((i) => !c.without.includes(i.n)), c.view, c.variant, c.eyes, c.weapon);
    if (c.expect === null) assert.equal(got, null, c.name);
    else assert.deepEqual({ n: got.image.n, eyesMatched: got.eyesMatched, weaponMatched: got.weaponMatched }, c.expect, c.name);
  }
});

test("parse keeps a good answer and drops what is not of this version, never guessing", () => {
  const good = parse(JSON.stringify(answer({ images: [img(1, "avatar", "hooded"), img(2, "card", "hooded"), img(3, "card", "unhooded", { eyes: "ibad" })] })));
  assert.deepEqual(good.images.map((i) => i.src), ["appearance/i1.webp", "appearance/i2.webp", "appearance/i3.webp"]);
  assert.deepEqual(good.variants, { avatar: ["hooded"], card: ["hooded", "unhooded"] });
  assert.equal(good.defaults.variant, "hooded");
  assert.equal(good.eyesPicture, true);
  assert.equal(good.applied.transmog, "unknown");
  for (const bad of [null, "", "{", "[]", JSON.stringify({ schema: 2, images: [] }), JSON.stringify({ schema: 1 }), JSON.stringify({ schema: 1, images: "x" })]) assert.equal(parse(bad), null, String(bad));
  const hostile = parse(JSON.stringify(answer({ images: [
    img(1, "avatar", "hooded", { src: "https://example.test/x.webp" }), img(2, "avatar", "hooded", { src: "../d2.json" }), img(3, "avatar", "hooded", { src: "appearance/i03.webp" }),
    img(4, "side", "hooded"), img(5, "avatar", "masked"), img(6, "avatar", "hooded", { eyes: "green" }), img(7, "avatar", "hooded", { capturedAt: "soon" }), img(8, "avatar", "hooded", { width: 99999 }),
    img(9, "avatar", "hooded", { state: "<b>x</b>" })] })));
  assert.deepEqual(hostile.images.map((i) => i.src), ["appearance/i9.webp"]);
  assert.equal(hostile.images[0].state, "unknown");
});

test("the default variant is the server's when it has a picture, else the one that exists", () => {
  assert.equal(parse(answer({ images: [img(1, "avatar", "unhooded")], defaults: { variant: "hooded" } })).defaults.variant, "unhooded"); // no hooded picture: not offered
  assert.equal(parse(answer({ images: [img(1, "avatar", "unhooded"), img(2, "avatar", "hooded")], defaults: { variant: "unhooded" } })).defaults.variant, "unhooded");
  assert.equal(parse(answer({ images: [] })).defaults.variant, null);
});

// ---- the page ------------------------------------------------------------------------------------------------------------------------------------------------------------------
async function open(model, { available = true, status = 200 } = {}) {
  const { parseHTML } = dom;
  const { document, window } = parseHTML("<!doctype html><html><body></body></html>");
  globalThis.document = document;
  globalThis.Node = window.Node;
  const calls = [];
  globalThis.fetch = async (url) => { calls.push(String(url)); return new Response(JSON.stringify(model), { status }); };  // a real Response: the page's read looks at Retry-After on a failed answer
  const { renderAppearance } = await import("../js/appearanceview.js");
  const panel = renderAppearance({ player: { overview: { characterName: "CharAaa" } } }, "d1", available, "data/");
  document.body.append(panel);
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0));
  return { document, panel, calls, text: () => panel.textContent.replace(/\s+/g, " ") };
}
const click = (el) => el.dispatchEvent(new (el.ownerDocument.defaultView.Event)("click", { bubbles: true }));
const sources = (t) => [...t.panel.querySelectorAll("img")].map((i) => i.getAttribute("src").replace("data/d1/", ""));  // the page puts the data folder and the position in front

test("with no picture the tab says so, shows the gear and offers no toggle", { skip }, async () => {
  const t = await open(answer());
  assert.match(t.text(), /No picture of this character yet\./);
  assert.match(t.text(), /Hood of the Wanderer/);
  assert.match(t.text(), /Gear last read/);
  assert.equal(t.panel.querySelectorAll("img").length, 0);
  assert.equal(t.panel.querySelectorAll(".ap-controls button").length, 0);
  assert.deepEqual(t.calls, ["data/d1/appearance.json"]);
});

test("the hooded pictures are shown first, from the server's own addresses, with a name, a size and no inline style", { skip }, async () => {
  const t = await open(answer({ images: [img(1, "avatar", "hooded"), img(2, "card", "hooded"), img(3, "avatar", "unhooded"), img(4, "card", "unhooded")] }));
  assert.deepEqual(sources(t), ["appearance/i1.webp", "appearance/i2.webp"]);
  for (const i of t.panel.querySelectorAll("img")) {
    assert.match(i.getAttribute("alt"), /^CharAaa, hooded, /);
    assert.ok(Number(i.getAttribute("width")) > 0 && Number(i.getAttribute("height")) > 0);
    assert.equal(i.getAttribute("loading"), "lazy");
    assert.ok(i.getAttribute("sizes"));
  }
  assert.equal(t.panel.querySelectorAll("[style]").length, 0);
  const pressed = [...t.panel.querySelectorAll(".ap-controls [aria-label=Hood] button")].map((b) => `${b.textContent}:${b.getAttribute("aria-pressed")}`);
  assert.deepEqual(pressed, ["Hooded:true", "Unhooded:false"]);
});

test("choosing Unhooded switches both pictures, and Eyes of Ibad shows only there and says the Console does not report it", { skip }, async () => {
  const t = await open(answer({ images: [img(1, "avatar", "hooded"), img(2, "avatar", "unhooded"), img(3, "avatar", "unhooded", { eyes: "ibad" }), img(4, "card", "hooded"), img(5, "card", "unhooded")] }));
  assert.doesNotMatch(t.text(), /The Console does not say whether you have them on/);
  click(t.panel.querySelectorAll(".ap-controls [aria-label=Hood] button")[1]);
  assert.deepEqual(sources(t), ["appearance/i2.webp", "appearance/i5.webp"]);
  assert.match(t.text(), /The Console does not say whether you have them on/);
  const eyes = () => [...t.panel.querySelectorAll("button")].find((b) => b.textContent === "Eyes of Ibad");
  assert.equal(eyes().getAttribute("aria-pressed"), "false");
  click(eyes());
  assert.equal(eyes().getAttribute("aria-pressed"), "true");
  assert.deepEqual(sources(t), ["appearance/i3.webp", "appearance/i5.webp"]); // the card has no Eyes of Ibad picture: the standard eyes
  assert.match(t.text(), /No capture shows Eyes of Ibad here, so the standard eyes are shown\./);
  click(t.panel.querySelectorAll(".ap-controls [aria-label=Hood] button")[0]);
  assert.deepEqual(sources(t), ["appearance/i1.webp", "appearance/i4.webp"]); // the hooded lenses stay as they are
  assert.doesNotMatch(t.text(), /No capture shows Eyes of Ibad here/);
  assert.equal(eyes(), undefined);
});

test("only one variant: no hood switch, and it says which pictures there are", { skip }, async () => {
  const t = await open(answer({ images: [img(1, "avatar", "unhooded")], defaults: { variant: "unhooded" } }));
  assert.match(t.text(), /Unhooded pictures only\./);
  assert.equal(t.panel.querySelector("[aria-label=Hood]"), null);
  assert.deepEqual(sources(t), ["appearance/i1.webp"]);
});

test("the display weapon is a choice among the hotbar weapons, the gear panel marks it, and nothing says it is drawn", { skip }, async () => {
  const armed = img(2, "card", "hooded", { weapon: "Sword_A", weaponInLoadout: true });
  const t = await open(answer({ images: [img(1, "card", "hooded"), armed] }));
  const select = t.panel.querySelector("select");
  assert.ok(select && t.panel.querySelector(`label[for="${select.getAttribute("id")}"]`), "the choice has a label");
  assert.deepEqual([...select.querySelectorAll("option")].map((o) => o.textContent), ["Maula Pistol", "Sword A"]);
  assert.deepEqual(sources(t), ["appearance/i1.webp"]);
  assert.match(t.text(), /No full-body picture shows Maula Pistol, so the hands are empty here\./);
  assert.equal(t.panel.querySelector(".chip.ok").textContent, "Display weapon");
  for (const o of select.querySelectorAll("option")) { if (o.getAttribute("value") === "Sword_A") o.setAttribute("selected", ""); else o.removeAttribute("selected"); }  // linkedom's select.value has only a getter
  select.dispatchEvent(new (t.document.defaultView.Event)("change", { bubbles: true }));
  assert.deepEqual(sources(t), ["appearance/i2.webp"]);
  assert.doesNotMatch(t.text(), /No full-body picture shows/);
  const shown = t.text().replace(/The Console lists the weapons in your hotbar\. It does not say which one is drawn\./, "");
  assert.doesNotMatch(shown, /\bdrawn\b/i);
  assert.match(t.text(), /Hotbar weapons \(loadout options\)/);
});

test("a picture that may be out of date says what changed and when it was taken, and the gear's own age is separate", { skip }, async () => {
  const stale = img(1, "avatar", "hooded", { state: "out-of-date", added: [{ item: "New_Cloak", name: "Cloak of Dunes" }], removed: [{ item: "StillsuitBody" }] });
  const t = await open(answer({ images: [stale], gear: gear({ readAtLatestUpdate: false }) }));
  assert.match(t.text(), /Your gear has changed since this picture was taken \(now worn: Cloak of Dunes; no longer worn: .*\)\. The picture may be out of date\./);
  assert.match(t.text(), /May be out of date/);
  assert.match(t.text(), /Captured /);
  assert.match(t.text(), /Gear last read/);
  assert.match(t.text(), /The latest update could not read your gear\. This is the last gear that was read\./);
  const unknown = await open(answer({ images: [img(1, "avatar", "hooded", { state: "unknown" })] }));
  assert.match(unknown.text(), /cannot be checked against your gear/);
  const none = await open(answer({ images: [img(1, "avatar", "hooded", { state: "unknown" })], gear: null }));
  assert.match(none.text(), /Gear: Not reported/);
  assert.match(none.text(), /Your gear has not been read/);
});

test("what the Console does not report is listed as not reported, never as a value", { skip }, async () => {
  const t = await open(answer());
  const list = [...t.panel.querySelectorAll(".ap-unknown li")].map((li) => li.textContent.replace(/\s+/g, " ").trim());
  assert.deepEqual(list, ["Armor variantNot reported", "Transmog (appearance override)Not reported", "SwatchNot reported", "Helmet shown or hiddenNot reported", "Eyes of IbadNot reported"]);
});

test("a copy with no hosted server, a missing answer and a failing read each say so and show nothing else", { skip }, async () => {
  const sample = await open(answer(), { available: false });
  assert.match(sample.text(), /Appearance is shown on the hosted portal/);
  assert.deepEqual(sample.calls, []);
  const gone = await open(answer(), { status: 404 });
  assert.match(gone.text(), /No appearance is served for this character here\./);
  const failed = await open(answer(), { status: 500 });
  assert.match(failed.text(), /Appearance could not be read right now/);
  const odd = await open({ schema: 7 });
  assert.match(odd.text(), /Appearance could not be read right now/);
});

test("every item name reaches the page as text, never as markup", { skip }, async () => {
  const t = await open(answer({ gear: gear({ equipped: [{ item: "Evil_Item", name: "<img src=x onerror=alert(1)>", slot: "Helmet" }] }) }));
  assert.equal(t.panel.querySelectorAll("img").length, 0);
  assert.match(t.text(), /<img src=x onerror=alert\(1\)>/);
});

test("parse keeps the saved variant, swatch, applied values and the time they were read, and drops what is not text", () => {
  const rows = [{ item: "Light_Top", slot: "Top", variant: "MTX Atre Top", swatch: "StillSCharDyepackWydras" }, { item: "Light_Boots", slot: "Boots", variant: 5, swatch: "x".repeat(101) }];
  const m = parse(JSON.stringify(answer({
    gear: gear({ equipped: rows }), look: { observedAt: T1, ageSeconds: 5 },
    applied: { armorVariant: { status: "verified", value: "1 of 2 worn pieces carry an applied look" }, transmog: { status: "unknown" }, swatch: { status: "verified", value: 7 },
      helmetVisibility: { status: "verified", value: "Hidden" }, eyesOfIbad: { status: "verified", value: "On" } } })));
  assert.deepEqual(m.gear.equipped.map((e) => [e.variant, e.swatch]), [["MTX Atre Top", "StillSCharDyepackWydras"], [null, null]]);
  assert.equal(m.lookAt, T1);
  assert.equal(m.appliedValue.helmetVisibility, "Hidden");
  assert.equal(m.appliedValue.eyesOfIbad, "On");
  assert.equal(m.appliedValue.swatch, null);   // a verified key whose value is not text shows as plain "Verified", never as a made-up value
  assert.equal(m.appliedValue.transmog, null);
  assert.equal(m.applied.transmog, "unknown");
  assert.equal(parse(JSON.stringify(answer())).lookAt, null);
});
