// The pictures the portal shows: fixed files under portal/img/, each a picture of a game thing (see portal/img/manifest.json).
// A picture is chosen by a key looked up in the closed table below. Nothing from the feed ever becomes part of a file name or an
// address: a key the table does not hold gets no picture (own keys only, so a name like "constructor" is just unknown).
// The pictures are served from this same host (the page policy allows img-src 'self'), and a picture that cannot be loaded is
// replaced by the first letter of its name in a box, so the page never shows a broken image.
// A picture is decoration: the name is always beside it, so it has empty alt text.

// set -> { size, files: key (lower case) -> file name }. The size is also set in portal.css (.art-<set>), so the box never moves.
// A vehicle key is the label the console gives its type ("Scout Ornithopter"); a type this table does not hold shows a letter.
const SETS = {
  specialization: { size: 36, files: { combat: "combat.png", crafting: "crafting.png", exploration: "exploration.png", gathering: "gathering.png", sabotage: "sabotage.png" } },
  // A house is keyed by the name the board gives it ("Alexin"); a decree by the id the term gives it ("SpecialVendorActive_Armor").
  house: { size: 48, files: {
    alexin: "alexin.png", argosaz: "argosaz.png", dyvetz: "dyvetz.png", ecaz: "ecaz.png", hagal: "hagal.png",
    hurata: "hurata.png", imota: "imota.png", kenola: "kenola.png", lindaren: "lindaren.png", maros: "maros.png",
    mikkarol: "mikkarol.png", moritani: "moritani.png", mutelli: "mutelli.png", novebruns: "novebruns.png", richese: "richese.png",
    sor: "sor.png", spinette: "spinette.png", taligari: "taligari.png", thorvald: "thorvald.png", tseida: "tseida.png",
    varota: "varota.png", vernius: "vernius.png", wallach: "wallach.png", wayku: "wayku.png", wydras: "wydras.png" } },
  decree: { size: 40, files: {
    craftingcostreduced: "craftingcostreduced.png", dampeningcontrollersremoved: "dampeningcontrollersremoved.png", dropinventoryondefeatactive: "dropinventoryondefeatactive.png",
    experiencerateincrease: "experiencerateincrease.png", favoredsurvivors: "favoredsurvivors.png", increasedcompetitiondirective: "increasedcompetitiondirective.png",
    meleedamageincreased: "meleedamageincreased.png", rangeddamageincreased: "rangeddamageincreased.png", repairandrefiningtimes: "repairandrefiningtimes.png",
    specialvendoractive_armor: "specialvendoractivearmor.png", specialvendoractive_utilities: "specialvendoractiveutilities.png",
    specialvendoractive_vehicles: "specialvendoractivevehicles.png", specialvendoractive_weapons: "specialvendoractiveweapons.png",
    stolengoodsrecovery: "stolengoodsrecovery.png", waterrationseased: "waterrationseased.png" } },
  // A skill school is keyed by the name the game gives it ("Trooper", "BeneGesserit"); the Skills tab shows these only when the dataset names the school.
  school: { size: 40, files: { trooper: "trooper.png", mentat: "mentat.png", planetologist: "planetologist.png", benegesserit: "benegesserit.png", swordmaster: "swordmaster.png" } },
  vehicle: { size: 56, files: {
    "scout ornithopter": "scoutornithopter.png", "assault ornithopter": "assaultornithopter.png", "carrier ornithopter": "carrierornithopter.png",
    sandcrawler: "sandcrawler.png", sandbike: "sandbike.png", buggy: "buggy.png", "battle tank": "battletank.png", bp_treadwheel: "bptreadwheel.png",
    bp_containervehicle: "bpcontainervehicle.png", bp_watercontainervehicle: "bpwatercontainervehicle.png" } },
};

export const SET_NAMES = Object.keys(SETS);

// Every [set, file name] the table can give: the tests check that each is a served name and that the file exists.
export function knownFiles() {
  return Object.entries(SETS).flatMap(([set, { files }]) => Object.values(files).map((name) => [set, name]));
}

// The address of a picture, or null when there is none for this key. Relative, so it follows the page.
export function pictureFile(set, key) {
  if (!Object.hasOwn(SETS, set)) return null;
  const name = String(key).trim().toLowerCase();
  return Object.hasOwn(SETS[set].files, name) ? `img/${set}/${SETS[set].files[name]}` : null;
}

// A box with `text` (by default the first letter of `label`), for a thing that has no picture or whose file is missing.
function letter(label, set, text) {
  const box = document.createElement("span");
  box.className = `art none art-${set}`; // art-<set>, so a set named like a page class (house) never takes that class's rules
  box.setAttribute("aria-hidden", "true");
  box.textContent = text !== undefined ? String(text) : (String(label).trim()[0] || "?").toUpperCase();
  return box;
}

// options.text: what the box shows instead of the first letter (a house shows its board number). options.optional: a thing with
// no picture, or whose picture cannot be loaded, shows nothing at all (a decree is named in words beside it).
export function picture(set, key, label, options = {}) {
  const src = pictureFile(set, key);
  if (src === null) return options.optional ? null : letter(label, set, options.text);
  const img = document.createElement("img");
  img.className = `art art-${set}`;
  img.setAttribute("loading", "lazy");
  img.setAttribute("src", src);
  img.setAttribute("alt", "");
  img.setAttribute("width", String(SETS[set].size));
  img.setAttribute("height", String(SETS[set].size));
  img.addEventListener("error", () => (options.optional ? img.remove() : img.replaceWith(letter(label, set, options.text))), { once: true });
  return img;
}
