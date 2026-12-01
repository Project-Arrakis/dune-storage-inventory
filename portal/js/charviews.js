// One character's tabs: Bases, Vehicles, Skills and Specializations. Everything is text; nothing here changes anything.
// What a dataset does not carry is said so, never shown as zero.
import { h } from "./dom.js";
import { number, runtime, NOT_REPORTED } from "./format.js";
import { table, tile } from "./views.js";
import { bases, vehicles, skills, tracks } from "./character.js";

const count = (v) => (v === null || v === undefined ? NOT_REPORTED : number(v));
const percent = (v) => (v === null ? NOT_REPORTED : `${Math.round(v)}%`);
// A sum is only given when every row has its number: a missing one is not 0.
const total = (list, key) => (list.every((x) => x[key] !== null) ? list.reduce((sum, x) => sum + x[key], 0) : null);
const missing = (title, why) => h("section", { class: "panel cut" }, h("h2", { class: "eyebrow" }, title), h("p", { class: "dim" }, why));

export function renderBases(feed) {
  const list = bases(feed.player);
  if (!list) return missing("Bases", "This copy has no bases for this character.");
  if (!list.length) return missing("Bases", "This character owns no base in a Sietch.");
  const noWater = list.filter((b) => b.water === null).length;
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Bases"),
      h("div", { class: "tiles" },
        tile("Bases", number(list.length)),
        tile("Buildings", count(total(list, "buildings"))),
        tile("Generators", count(total(list, "generators"))))),
    h("section", { class: "panel cut" },
      table("Your bases", [["Base"], ["Generator runtime", true], ["Water", true], ["Buildings", true], ["Generators", true], ["Type", false, "phone-hide"], ["Map", false, "phone-hide"]],
        list.map((b) => [[b.name], [b.runtime === null ? NOT_REPORTED : runtime(b.runtime), true],
          [b.water ? `${number(Math.round(b.water.stored))} of ${number(Math.round(b.water.capacity))} (${percent(b.water.percent)})` : NOT_REPORTED, true],
          [count(b.buildings), true], [count(b.generators), true], [b.type || NOT_REPORTED, false, "phone-hide"], [b.map || NOT_REPORTED, false, "phone-hide"]])),
      noWater ? h("p", { class: "note" }, `Water is not in this copy for ${noWater === list.length ? "any base" : `${noWater} of ${list.length} bases`}: only the Player Portal reports it, and this server's console does not.`) : null));
}

export function renderVehicles(feed) {
  const list = vehicles(feed.player);
  if (!list) return missing("Vehicles", "This copy has no vehicles for this character.");
  if (!list.length) return missing("Vehicles", "This character owns no vehicle.");
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" }, h("h2", { class: "eyebrow" }, "Vehicles"), h("div", { class: "tiles" }, tile("Vehicles", number(list.length)))),
    h("section", { class: "panel cut" },
      table("Your vehicles", [["Vehicle"], ["Type", false, "phone-hide"], ["Condition", true], ["Fuel", true], ["Map", false, "phone-hide"]],
        list.map((v) => [[v.name || "Unnamed"], [v.type, false, "phone-hide"], [v.condition === null ? NOT_REPORTED : `${percent(v.condition)}${v.estimated ? " est." : ""}`, true], [percent(v.fuel), true], [v.map || NOT_REPORTED, false, "phone-hide"]])),
      list.some((v) => v.estimated) ? h("p", { class: "note" }, "Condition marked est. is the console's own estimate.") : null,
      list.some((v) => v.fuel === null) ? h("p", { class: "note" }, "Fuel not reported means the source gave no fuel figure for that vehicle (some, such as a container, have no fuel tank).") : null));
}

export function renderSkills(feed) {
  const s = skills(feed.player);
  if (!s) return missing("Skills", "This copy has no skill list for this character.");
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Skills"),
      h("div", { class: "tiles" }, tile("Skills with a rank", `${number(s.learned)} of ${number(s.total)}`), tile("Unspent skill points", count(s.unspent)))),
    s.unknown ? h("p", { class: "note" }, `${number(s.unknown)} ${s.unknown === 1 ? "skill has" : "skills have"} no rank in this copy and ${s.unknown === 1 ? "is" : "are"} not counted above.`) : null,
    s.groups.map((g) => h("section", { class: "panel cut" },
      table(`${g.type} skills`, [["Skill"], ["Rank", true]],
        g.skills.map((k) => [[k.name], [k.rank === null ? NOT_REPORTED : k.maxRank === null ? number(k.rank) : `${number(k.rank)} of ${number(k.maxRank)}`, true, k.rank === 0 ? "dim" : ""]])))));
}

export function renderSpecializations(feed) {
  const t = tracks(feed.player);
  if (!t) return missing("Specializations", "This copy has no specialization tracks for this character.");
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Specializations"),
      h("div", { class: "tiles" }, tile("Tracks", number(t.tracks.length)), tile("Unspent skill points", count(t.unspent)))),
    h("section", { class: "panel cut" },
      table("Specialization tracks", [["Track"], ["Level", true], ["Keystones", true], ["XP", true]],
        t.tracks.map((k) => [[k.name], [count(k.level), true], [k.keystones === null ? NOT_REPORTED : k.keystoneTotal === null ? number(k.keystones) : `${number(k.keystones)} of ${number(k.keystoneTotal)}`, true], [count(k.xp), true]]))));
}
