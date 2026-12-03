// Reference tables the Landsraad, Skills and Specializations tabs share. Pure data and lookups, no DOM, nothing from the feed
// is ever used as a key without Object.hasOwn. Each table says where it comes from; none of them is a field of the feed.

// The five specialization lines in the order Tau draws them (Specializations lanes and the lane marks of the board).
export const LINES = ["Crafting", "Gathering", "Exploration", "Combat", "Sabotage"];

// The line each house raises, five houses per line. A reference mapping, not a save value: the save holds no link between a house
// and a line. Source: the public community Landsraad tracker, the same table Tau uses (tabr-tau internal/ops/landsraad_grant.go,
// houseLine). The save spells two names differently from the tracker (Mikkarol, Spinette); this table uses the save's spelling.
const HOUSE_LINE = {
  imota: "Combat", mikkarol: "Combat", moritani: "Combat", novebruns: "Combat", thorvald: "Combat",
  alexin: "Crafting", ecaz: "Crafting", hagal: "Crafting", lindaren: "Crafting", maros: "Crafting",
  argosaz: "Exploration", hurata: "Exploration", taligari: "Exploration", varota: "Exploration", wallach: "Exploration",
  dyvetz: "Gathering", kenola: "Gathering", sor: "Gathering", tseida: "Gathering", wayku: "Gathering",
  mutelli: "Sabotage", richese: "Sabotage", spinette: "Sabotage", vernius: "Sabotage", wydras: "Sabotage",
};
const key = (v) => String(v ?? "").trim().toLowerCase();
export const houseKey = (name) => key(name).replace(/^house\s+/, "").replace(/^da_house/, "");

// The line of a house by the name the board gives it, or "" for a house the table does not hold.
export const lineOfHouse = (name) => (Object.hasOwn(HOUSE_LINE, houseKey(name)) ? HOUSE_LINE[houseKey(name)] : "");
// The houses of a line, in the table's own order, as the names the board uses (capitalised).
export const housesOfLine = (line) => Object.keys(HOUSE_LINE).filter((k) => HOUSE_LINE[k] === line).map((k) => k[0].toUpperCase() + k.slice(1)).sort();
export const isLine = (name) => LINES.some((l) => key(l) === key(name));
export const lineName = (name) => LINES.find((l) => key(l) === key(name)) || "";

// The names and effect lines the game shows for each Landsraad decree. Source: the game's own table DT_LandsraadDecrees (the Name and
// EffectText columns), as copied into Tau's decree-names.json (build 26983797). The feed carries only the decree's id.
// The two In Honor of the Fallen decrees share one name; the variant is added in brackets so they can be told apart.
const DECREE_TABLE = {
  experiencerateincrease: ["Scholarly Collaboration", "", "Experience gain is increased by 50%"],
  rangeddamageincreased: ["In Honor of the Fallen", "Ranged", "Ranged weapon damage increased by 33%"],
  meleedamageincreased: ["In Honor of the Fallen", "Melee", "Melee weapon damage increased by 33%"],
  craftingcostreduced: ["CHOAM Production Contract", "", "Crafting costs are reduced by 25%"],
  dropinventoryondefeatactive: ["The Right of Salvage", "", "All items are dropped and can be looted by anyone when defeated in PVP zones in the Deep Desert"],
  repairandrefiningtimes: ["CHOAM Refining Contract", "", "Repair costs and refining times are reduced by 75%"],
  specialvendoractive_vehicles: ["Exclusive Vehicle Import Rights", "", "Access to a Landsraad Vehicle Vendor"],
  specialvendoractive_weapons: ["Exclusive Weapon Import Rights", "", "Access to a Landsraad Weapon Vendor"],
  specialvendoractive_armor: ["Exclusive Armor Import Rights", "", "Access to a Landsraad Armor Vendor"],
  specialvendoractive_utilities: ["Exclusive Tool Import Rights", "", "Access to a Landsraad Tool Vendor"],
  dampeningcontrollersremoved: ["Dampening Controllers Removed", "", "Double Sandcrawler Spice Yield, but 50% more Sandcrawler Worm Threat."],
  favoredsurvivors: ["Favored Survivors", "", "+2 Heat Protection and +50 Cold Protection"],
  waterrationseased: ["Water Rations Eased", "", "Water costs in fabrication and refining are reduced by 70%"],
  stolengoodsrecovery: ["Notice: Stolen Goods Recovery", "", "Increased chances for higher grade equipment"],
  increasedcompetitiondirective: ["CHOAM Increased Competition Directive", "", "Increases the chance for better stats by 15% when crafting augments"],
};
// { name, effect } for a decree id, or null for an id the table does not hold (the page then shows the id as words).
export function decreeInfo(id) {
  const k = key(id);
  if (!Object.hasOwn(DECREE_TABLE, k)) return null;
  const [name, variant, effect] = DECREE_TABLE[k];
  return { name: variant ? `${name} (${variant})` : name, effect };
}

// The XP at which a specialization reaches its top level (100): the end of the game's level table in the current build, the same
// number Tau reads from the server as its XP ceiling. The feed does not carry it, so the page treats it as a reference value (like
// the top level itself) and only draws the XP bar with it.
export const XP_CAP = 44182;
