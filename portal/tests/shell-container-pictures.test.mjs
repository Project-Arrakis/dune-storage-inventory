// The picture slot of Bases > Inventory (issue 212): portal/shell/source.js puts the editor's own row-picture plate before the name of a container whose Type is one of 23 building names, with the
// picture of the building's item from the editor's item picture table. Run in a plain context with linkedom's document and no browser (the real-browser run is tests/test_portal_shell.py): which
// picture each of the Console's 26 container types gets (pinned by file name, with the item and the game texture it is), that a type with no picture of its own or a wrong one gets nothing, that a
// redraw adds nothing twice and asks for the table once, that hostile text and a bad or missing table give no slot, that nothing is styled, and the budgets of the picture block.
import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import { SKIP_NO_DOM, loadDom, read } from "./helpers/shell-page.mjs";

const dom = await loadDom();
const skip = dom ? false : SKIP_NO_DOM;
const itemMapText = read("vendor/tau/item-pictures/map.json");
const itemMap = JSON.parse(itemMapText);
const vendored = new Set(JSON.parse(read("vendor/MANIFEST.json")).files.map((f) => f.path));
const budgets = JSON.parse(read("tests/fixtures/shell-budgets.json")).pictures;
const source = read("shell/source.js");

// The Console's 26 container type names (BASE_INVENTORY_TYPES of its duneDb.js, "Small Storage Container" listed once), each with: the item (Patent) whose picture the slot shows, the game texture that
// picture is exported from (named as in the item picture build), and the picture's file name in the table. null where the slot shows nothing, with the reason below.
//  - Developer Storage Container: the item has no picture of its own, only the shared cistern.
//  - Recycler: the table's picture is a grey, recoloured small ore refinery (T_UI_IconPlacChoamOreRefinerySmallI_D), not the building.
//  - Repair Station: the table's picture is a ceiling lamp (T_UI_IconPlacNeutGlowglobeCeilingI_D), not the building.
const TYPES = [
  ["Storage Container", "StorageContainer_Patent", "T_UI_IconPlacEnvPropChoamStorageContainerMedium02_D", "c1ea667cf8dd"],
  ["Medium Storage Container", "MediumStorageContainer_Patent", "T_UI_IconPlacChoamStorageContainerMedium_D", "e42c1dadfe34"],
  ["Developer Storage Container", null, null, null],
  ["Chest", "BasicContainer_Patent", "T_UI_IconPlacChoamStorageContainerSmall_D", "7f9f20536cb8"],
  ["Small Storage Container", "SpiceSilo_Patent", "T_UI_IconPlacEnvPropNeutCrateSpice01_D", "a73f1d0d176a"],
  ["Small Ore Refinery", "SmallOreRefinery_Patent", "T_UI_IconPlacChoamOreRefinerySmall_D", "4ce99549aa08"],
  ["Medium Ore Refinery", "MediumOreRefinery_Patent", "T_UI_IconPlacChoamOreRefinery01_D", "91bfbf77436e"],
  ["Large Ore Refinery", "LargeOreRefinery_Patent", "T_UI_IconPlacEnvPropChoamOreRefineryLarge_D", "df0964de1fce"],
  ["Small Chemical Refinery", "SmallChemicalRefinery", "T_UI_IconPlacChoamChemicalRefinerySmall_D", "31843e884c65"],
  ["Medium Chemical Refinery", "MediumChemicalRefinery_Patent", "T_UI_IconPlacChoamChemicalRefineryMedium_D", "37a7a52d1fdf"],
  ["Spice Refinery", "SmallSpiceRefinery", "T_UI_IconPlacChoamSpiceRefiner_D", "27e4805b37bb"],
  ["Medium Spice Refinery", "MediumSpiceRefinery_Patent", "T_UI_IconPlacChoamSpiceRefineryMediumR_D", "c3034db905f5"],
  ["Large Spice Refinery", "LargeSpiceRefinery_Patent", "T_UI_IconPlacEnvPropChoamSpiceRefineryLarge_D", "c6e4b61c4b03"],
  ["Fabricator", "BasicFabricator_Patent", "T_UI_IconPlacChoamFabricatorLarge01R_D", "8ae9ecf4af12"],
  ["Survival Fabricator", "SurvivalFabricator_Patent", "T_UI_IconPlacNeutSpecialtyFabricatorsSurvival_D", "20267d2f2b1b"],
  ["Vehicles Fabricator", "VehicleFabricator_Patent", "T_UI_IconPlacFabricatorVehiclesR_D", "56dc86205e14"],
  ["Weapons Fabricator", "WeaponsFabricator_Patent", "T_UI_IconPlacNeutSpecialtyFabricatorsWeapons_D", "01a5984c9ad2"],
  ["Garment Fabricator", "WearablesFabricator_Patent", "T_UI_IconPlacNeutSpecialtyFabricatorsWearables_D", "142c044d3db0"],
  ["Advanced Survival Fabricator", "AdvancedSurvivalFabricator_Patent", "T_UI_IconPlacEnvPropChoamFabricatorSurvivalAdvancedBase_D", "1b38bca6fd1d"],
  ["Advanced Vehicles Fabricator", "AdvancedVehiclesFabricator_Patent", "T_UI_IconPlacEnvPropChoamFabricatorVehiclesLarge_D", "db0d16c4e7ed"],
  ["Advanced Weapons Fabricator", "AdvancedWeaponsFabricator_Patent", "T_UI_IconPlacEnvPropChoamFabricatorWeaponsAdvanced_D", "ca4a8287214f"],
  ["Advanced Garment Fabricator", "AdvancedWearablesFabricator_Patent", "T_UI_IconPlacChoamFabricatorWearablesAdvandced_D", "2bab1e80e5e0"],
  ["Recycler", null, null, null],
  ["Repair Station", null, null, null],
  ["Sub-Fief Console", "Totem_Small_Patent", "T_UI_IconPlacChoamTotemR_D", "b99f5892d17f"],
  ["Advanced Sub-Fief", "Totem_Patent", "T_UI_IconPlacChoamTotemR_D", "b99f5892d17f"],
];
const PICTURED = TYPES.filter((t) => t[1]);

// Which building each type is, pinned (issue 212 review): the Console's building type of each name, and the Patent whose unlock set holds that building in the game's data (each Patent unlocks exactly
// that one building; the item names of the four specialty fabricators' Patents say "Advanced ...", which is wrong, so the identity is pinned here from the unlock sets, not from the names). The
// picture of an item is its texture's, so the pin type -> building -> Patent -> texture -> file is the whole chain. Refineries and fabricators are all listed; the sizes of a specialty
// fabricator's and an advanced one's placement boxes in the game's data differ (the advanced is the larger), as do the two pictures (the specialty one is the smaller neutral machine).
const BUILDING = { // type: [the building (the Console's building type), the Patent that unlocks exactly that building]
  "Storage Container": ["StorageContainer_Placeable", "StorageContainer_Patent"],
  "Medium Storage Container": ["MediumStorageContainer_Placeable", "MediumStorageContainer_Patent"],
  "Chest": ["GenericContainer_Placeable", "BasicContainer_Patent"],
  "Small Storage Container": ["SpiceSilo_Placeable", "SpiceSilo_Patent"],
  "Small Ore Refinery": ["SmallOreRefinery_Placeable", "SmallOreRefinery_Patent"],
  "Medium Ore Refinery": ["MediumOreRefinery_Placeable", "MediumOreRefinery_Patent"],
  "Large Ore Refinery": ["LargeOreRefinery_Placeable", "LargeOreRefinery_Patent"],
  "Small Chemical Refinery": ["SmallChemicalRefinery_Placeable", "SmallChemicalRefinery"],
  "Medium Chemical Refinery": ["MediumChemicalRefinery_Placeable", "MediumChemicalRefinery_Patent"],
  "Spice Refinery": ["SpiceRefinery_Placeable", "SmallSpiceRefinery"],
  "Medium Spice Refinery": ["MediumSpiceRefinery_Placeable", "MediumSpiceRefinery_Patent"],
  "Large Spice Refinery": ["LargeSpiceRefinery_Placeable", "LargeSpiceRefinery_Patent"],
  "Fabricator": ["Fabricator_Placeable", "BasicFabricator_Patent"],
  "Survival Fabricator": ["SurvivalFabricator_Placeable", "SurvivalFabricator_Patent"],
  "Vehicles Fabricator": ["VehiclesFabricator_Placeable", "VehicleFabricator_Patent"],
  "Weapons Fabricator": ["WeaponsFabricator_Placeable", "WeaponsFabricator_Patent"],
  "Garment Fabricator": ["WearablesFabricator_Placeable", "WearablesFabricator_Patent"],
  "Advanced Survival Fabricator": ["Advanced_SurvivalFabricator_Placeable", "AdvancedSurvivalFabricator_Patent"],
  "Advanced Vehicles Fabricator": ["Advanced_VehiclesFabricator_Placeable", "AdvancedVehiclesFabricator_Patent"],
  "Advanced Weapons Fabricator": ["AdvancedWeaponsFabricator_Placeable", "AdvancedWeaponsFabricator_Patent"],
  "Advanced Garment Fabricator": ["AdvancedWearablesFabricator_Placeable", "AdvancedWearablesFabricator_Patent"],
  "Sub-Fief Console": ["Totem_Small_Placeable", "Totem_Small_Patent"],
  "Advanced Sub-Fief": ["Totem_Placeable", "Totem_Patent"],
};

// source.js in a window made of linkedom's document: a MutationObserver that only records its callbacks (fire() is "the page drew something"), a fetch that answers the item picture table with `mapBody`
// (or a function of the call), and a list of what was asked.
function make({ mapBody = itemMapText, mapStatus = 200, hold = null } = {}) {
  const { document } = dom.parseHTML('<!doctype html><html><body><main id="main"></main></body></html>');
  const asked = [], observers = [];
  class Observer { constructor(cb) { observers.push(cb); } observe() {} }
  const win = { document, location: { search: "", pathname: "/new/", href: "https://portal.test/new/", origin: "https://portal.test" }, URL, URLSearchParams, Response, Request, setTimeout, MutationObserver: Observer };
  win.fetch = async (url, init) => {
    asked.push([String(url), init && init.credentials]);
    if (String(url) === "/item-pictures/map.json") { if (hold) await hold; return new Response(mapBody, { status: mapStatus }); }
    return new Response("{}");
  };
  win.PortalStandin = { install() {} };
  win.PortalAdapter = { build: () => ({}), routeKey: () => "" };
  win.window = win;
  vm.runInContext(source, vm.createContext(win), { filename: "source.js" });
  const main = document.getElementById("main");
  const fire = () => { for (const cb of observers) cb([]); };
  const settle = async () => { for (let i = 0; i < 30; i++) await new Promise((r) => setImmediate(r)); };
  return { document, main, asked, fire, settle };
}

// The editor's Bases > Inventory table, as its tbl() draws it: Container, Type, Items, Slots used and the empty column of the Open button.
const table = (rows, head = ["Container", "Type", "Items", "Slots used", ""]) =>
  `<div class="scroll"><table><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(([name, type]) => `<tr><td class="">${name}</td><td class="">${type}</td><td class="">3</td><td class="">3</td><td><button>Open</button></td></tr>`).join("")}</tbody></table></div>`;
const rowsOf = (main) => [...main.querySelectorAll("tbody tr")].map((tr) => ({ type: tr.children[1].textContent.trim(), slots: [...tr.children[0].querySelectorAll(".boxpic")], first: tr.children[0] }));

test("every type of the Console's 26 gets the picture pinned for it, from the item picture table, and the three with no right picture get nothing", { skip }, async () => {
  assert.equal(TYPES.length, 26);
  assert.equal(PICTURED.length, budgets["container types"]);
  assert.deepEqual(Object.keys(BUILDING).sort(), PICTURED.map((t) => t[0]).sort()); // a building is pinned for every type that shows a picture
  for (const [type, item] of PICTURED) assert.equal(BUILDING[type][1], item, `${type}: its picture is the item of another building`);
  assert.equal(new Set(PICTURED.map((t) => t[1])).size, PICTURED.length); // no two types share an item; the two totems share a picture (one texture for both), not an item
  assert.deepEqual(PICTURED.filter((t) => PICTURED.some((u) => u !== t && u[3] === t[3])).map((t) => t[0]), ["Sub-Fief Console", "Advanced Sub-Fief"]);
  const { main, asked, fire, settle } = make();
  main.innerHTML = table(TYPES.map(([type], i) => ["Box " + (i + 1), type]));
  fire();
  await settle();
  const rows = rowsOf(main);
  assert.equal(rows.length, 26);
  rows.forEach((row, i) => {
    const [type, item, , file] = TYPES[i];
    assert.equal(row.type, type);
    if (!item) { assert.equal(row.slots.length, 0, `${type} shows a picture`); return; }
    assert.equal(row.slots.length, 1, type);
    const slot = row.slots[0], img = slot.querySelectorAll("img");
    assert.equal(img.length, 1, type);
    assert.equal(img[0].getAttribute("src"), `/item-pictures/${file}.png`, type);
    assert.ok(vendored.has(`tau/item-pictures/${file}.png`), `${type}: ${file} is not a vendored picture`);
    assert.equal(itemMap.textures[file] === itemMap.ids[item], true, `${type}: ${item} is not the picture ${file} in the item table`); // the item the type names is the picture shown
    assert.ok(!itemMap.generic.includes(itemMap.ids[item]), `${type}: a shared generic texture`);
    assert.equal(row.first.firstChild, slot, `${type}: the slot is before the name`);
  });
  assert.deepEqual(asked.filter(([u]) => u.startsWith("/item-pictures/")), [["/item-pictures/map.json", "same-origin"]]); // one read of the table, with this server's cookie only
});

test("the slot is the editor's own row-picture plate: classes and attributes only, hidden from a screen reader, an empty alt text, the editor's size and lazy loading, and no style anywhere", { skip }, async () => {
  const { main, fire, settle } = make();
  main.innerHTML = table([["Spice store", "Storage Container"]]);
  fire();
  await settle();
  const [{ slots }] = rowsOf(main);
  const slot = slots[0], img = slot.querySelector("img");
  assert.equal(slot.localName, "span");
  assert.deepEqual([...slot.classList].sort(), ["boxpic", "rowpic"]); // rowpic-wait is gone once the picture is there
  assert.equal(slot.getAttribute("aria-hidden"), "true");
  assert.deepEqual([...img.getAttributeNames()].sort(), ["alt", "class", "decoding", "height", "loading", "src", "width"]);
  assert.deepEqual([img.getAttribute("alt"), img.getAttribute("class"), img.getAttribute("width"), img.getAttribute("height"), img.getAttribute("loading"), img.getAttribute("decoding")], ["", "rowimg", "36", "36", "lazy", "async"]);
  assert.equal(main.querySelectorAll("[style]").length, 0);
  assert.equal(slot.getAttribute("data-box"), "Storage Container");
});

test("the slot is there, hidden, while the table is read (the name does not jump), and gets its picture, or is taken out, when the table has come", { skip }, async () => {
  let release;
  const hold = new Promise((r) => { release = r; });
  const { main, fire, settle } = make({ hold });
  main.innerHTML = table([["A", "Chest"], ["B", "Recycler"], ["C", "Fabricator"]]);
  fire();
  await settle();
  let rows = rowsOf(main);
  assert.deepEqual(rows.map((r) => r.slots.length), [1, 0, 1]);
  assert.ok(rows[0].slots[0].classList.contains("rowpic-wait") && rows[0].slots[0].querySelector("img") === null);
  fire(); // a redraw while the table is on its way adds nothing and asks for nothing more
  assert.equal(rowsOf(main).reduce((n, r) => n + r.slots.length, 0), 2);
  release();
  await settle();
  rows = rowsOf(main);
  assert.deepEqual(rows.map((r) => r.slots.length), [1, 0, 1]);
  assert.ok(rows.every((r) => r.slots.every((s) => !s.classList.contains("rowpic-wait") && s.querySelector("img"))));
});

test("a redraw of the page's table adds no second slot, asks for the table once, and a new table gets slots at once", { skip }, async () => {
  const { main, asked, fire, settle } = make();
  const html = table([["Spice store", "Storage Container"], ["Main chest", "Chest"], ["Ore vault", "Mineral Vault"], ["East", "Medium Ore Refinery"]]);
  main.innerHTML = html;
  for (let i = 0; i < 4; i++) fire();
  await settle();
  for (let i = 0; i < 4; i++) fire();
  assert.deepEqual(rowsOf(main).map((r) => r.slots.length), [1, 1, 0, 1]);
  assert.equal(main.querySelectorAll("img").length, 3);
  main.innerHTML = html; // the page draws the table again (another group, a sort): new elements, no slot yet
  assert.equal(main.querySelectorAll(".boxpic").length, 0);
  fire();
  assert.deepEqual(rowsOf(main).map((r) => r.slots.length), [1, 1, 0, 1]); // filled in the same turn: the table is known
  assert.ok(rowsOf(main).every((r) => r.slots.every((s) => s.querySelector("img"))));
  await settle();
  assert.equal(asked.filter(([u]) => u === "/item-pictures/map.json").length, 1);
});

test("text that is not exactly a listed name gets no slot: another case, a lookalike, markup, a prototype name, an empty type", { skip }, async () => {
  const { main, fire, settle } = make();
  const hostile = ["chest", "CHEST", "Chest​", "Chests", "Medium  Storage Container", "<img src=x onerror=alert(1)>", "__proto__", "constructor", "toString", "hasOwnProperty", "", "Quantum Locker", "Mineral Vault", "Developer Storage Container", "Recycler", "Repair Station"];
  main.innerHTML = table([["Real", "Chest"]]);
  fire();
  await settle();
  main.innerHTML = table(hostile.map((t, i) => ["N" + i, t.replace(/</g, "&lt;")]).concat([["Padded", "  Medium Storage Container \n"]]));
  fire();
  await settle();
  const rows = rowsOf(main);
  assert.equal(rows.length, hostile.length + 1);
  assert.deepEqual(rows.slice(0, -1).map((r) => r.slots.length), hostile.map(() => 0));
  assert.equal(rows.at(-1).slots.length, 1); // surrounding space is not part of the name
  assert.equal(main.querySelectorAll("img").length, 1);
});

test("only the table of Container, Type, Items, Slots used is touched", { skip }, async () => {
  const { main, fire, settle } = make();
  main.innerHTML = table([["A", "Chest"]], ["Item", "Type", "Items", "Slots used", ""])
    + table([["A", "Chest"]], ["Container", "Type", "Items"])
    + table([["A", "Chest"]], ["Container", "Kind", "Items", "Slots used", ""])
    + table([["A", "Chest"]], ["Building", "Type", "Built", "Stored", ""]);
  fire();
  await settle();
  assert.equal(main.querySelectorAll(".boxpic").length, 0);
  main.innerHTML += table([["A", "Chest"]]);
  fire();
  await settle();
  assert.equal(main.querySelectorAll(".boxpic").length, 1);
});

test("a table that cannot be read, or says something wrong, leaves no slot behind and nothing thrown", { skip }, async () => {
  const wrong = JSON.parse(itemMapText);
  const index = wrong.ids["StorageContainer_Patent"];
  const generic = { ...wrong, generic: [...wrong.generic, index] };
  const badName = { ...wrong, textures: Object.fromEntries(Object.entries(wrong.textures).map(([t, n]) => [n === index ? "../../etc/passwd" : t, n])) };
  const noIds = { textures: wrong.textures };
  const cases = [["a 404", itemMapText, 404], ["not JSON", "<html>", 200], ["an empty object", "{}", 200], ["no ids", JSON.stringify(noIds), 200], ["a shared generic texture", JSON.stringify(generic), 200], ["a bad file name", JSON.stringify(badName), 200]];
  for (const [name, mapBody, mapStatus] of cases) {
    const { main, fire, settle } = make({ mapBody, mapStatus });
    main.innerHTML = table([["A", "Storage Container"]]);
    fire();
    await settle();
    assert.equal(main.querySelectorAll(".boxpic").length, 0, name);
    assert.equal(main.querySelectorAll("img").length, 0, name);
    main.innerHTML = table([["A", "Storage Container"]]);
    fire();
    await settle();
    assert.equal(main.querySelectorAll(".boxpic").length, 0, name + " (after a redraw)");
  }
  // the one container whose picture is wrong still leaves the others alone
  const { main, fire, settle } = make({ mapBody: JSON.stringify(generic) });
  main.innerHTML = table([["A", "Storage Container"], ["B", "Chest"]]);
  fire();
  await settle();
  assert.deepEqual(rowsOf(main).map((r) => r.slots.length), [0, 1]);
});

test("the picture code stays in its budget, the stage adds no picture file, and the script still sets no style and makes no write", () => {
  const start = source.indexOf("  // Pictures for the containers of Bases > Inventory (issue 212)."), end = source.indexOf("  function tidy() {");
  assert.ok(start > 0 && end > start);
  const bytes = Buffer.byteLength(source.slice(start, end));
  assert.ok(bytes <= budgets["container code bytes"], `${bytes} bytes of picture code, limit ${budgets["container code bytes"]}`);
  assert.ok(bytes * 1.3 + 200 >= budgets["container code bytes"], "the limit is far over what is measured; lower it");
  assert.equal(budgets["new picture files"], 0);
  assert.equal(budgets["new picture bytes"], 0);
  assert.equal(budgets["extra requests when Bases > Inventory opens"], 1);
  const code = source.slice(start, end).replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
  assert.ok(!/\.style\b|setProperty|cssText|innerHTML|outerHTML|insertAdjacentHTML/.test(code), "the picture code sets a style or writes HTML");
  assert.equal((code.match(/\breal\(/g) || []).length, 1, "one read: the item picture table");
  assert.match(code, /real\('\/item-pictures\/map\.json', \{ credentials: 'same-origin' \}\)/);
});
