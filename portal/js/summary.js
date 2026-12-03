// The Player Summary: tiles, the attention alerts, and the folded rest. Everything is text.
import { h } from "./dom.js";
import { ago, coordinates, number, playtime, stamp, NOT_REPORTED } from "./format.js";
import { attention } from "./attention.js";
import { coldTile, sunstrokeTile, iceTile } from "./vitals.js";

// A tile may carry a note (Tau's hover note, for an estimate): it is the value's hover title, and the summary also prints it as text under the
// tiles, so a phone, which has no hover, reads it too.
const tile = (label, value, wide, note) => h("div", { class: `tile cut${wide ? " wide" : ""}` }, h("span", { class: "tile-label" }, label),
  h("span", { class: "tile-value", title: note || null }, value));

const text = (v, fallback = NOT_REPORTED) => (typeof v === "string" && v.trim() ? v : fallback);

// Were bases or vehicles in the data at all? Without them "nothing needs attention" would be a claim nobody checked.
const checked = (player) => Array.isArray(player.bases) || Array.isArray(player.vehicles);
const NOT_CHECKED = "No base or vehicle data in this copy, so nothing was checked.";

// A number, or null when the feed does not carry it (never zero by default).
const one = (v) => { const n = v == null || v === "" ? NaN : Number(v); return Number.isFinite(n) ? n : null; };
const decimal = (v) => new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(v);
// "100.0 of 100", or just "100.0" when no maximum is known.
const ofMax = (v, max) => (v === null ? NOT_REPORTED : max === null ? decimal(v) : `${decimal(v)} of ${number(max)}`);

export function tilesFor(feed) {
  const p = feed.player, o = p.overview || {}, w = p.wallet || {}, j = p.journeys || {}, c = p.console || {};
  const unspent = one(p.specializations?.unspentSkillPoints ?? p.specializations?.unspentPoints ?? c.unspentSkillPoints);
  const earned = one(c.totalSkillPoints);
  const intel = one(w.intel ?? c.intel), maxIntel = one(c.maxIntel);
  const health = one(c.health), maxHealth = one(c.maxHealth);
  const solaris = one(w.solaris ?? c.solarisWallet);
  const count = (v) => (v === null ? NOT_REPORTED : number(v));
  const cold = coldTile(c), sun = sunstrokeTile(c), ice = iceTile(c); // the 1.6 vitals, worded as Tau words them (vitals.js)
  const all = [
    ["Character", text(o.characterName, "Unknown player"), "main"],
    ["Status", typeof o.online === "boolean" ? (o.online ? "Online" : "Offline") : NOT_REPORTED, "main"],
    ["Map", text(o.map), "main"],
    ["Faction", "faction" in o ? text(o.faction, "Unassigned") : NOT_REPORTED, "main"],
    ["Level", number(o.level ?? c.level), "main"],
    ["XP", count(one(c.xp)), "main"],
    ["Skill points", unspent === null ? NOT_REPORTED : `${number(unspent)} unspent${earned === null ? "" : `, ${number(earned)} earned`}`, "main"],
    ["Intel", intel === null ? NOT_REPORTED : maxIntel === null ? number(intel) : `${number(intel)} of ${number(maxIntel)}`, "main"],
    // the maximum health is worked out by the console from the character's Vitality, not read from the game
    ["Health", health === null ? NOT_REPORTED : maxHealth === null ? decimal(health) : c.maxHealthEstimated ? `${decimal(health)} (max ${number(maxHealth)} or more)` : `${decimal(health)} of ${number(maxHealth)}`, "main"],
    ["Hydration", ofMax(one(c.hydration), one(c.maxHydration)), "main"],
    ["Cold", cold ? cold.value : NOT_REPORTED, "main", cold?.note],
    ["Sunstroke", sun ? sun.value : NOT_REPORTED, "main", sun?.note],
    ["Spice addiction", ofMax(one(c.spiceAddiction), one(c.maxSpiceAddiction)), "main"],
    ["Solaris in wallet", count(solaris), "main"],
    ["Solaris in backpack", count(one(c.solarisBackpack)), "main"],
    ["Ice in backpack", ice ? ice.value : NOT_REPORTED, "main"],
    ["House credit in wallet", count(one(c.houseCredit)), "main"],
    ["Journeys", Array.isArray(j.completed) ? `${number(j.completed.length)} done, ${number(j.remaining)} left` : NOT_REPORTED, "more"],
    ["Guild", text(typeof o.guild === "string" ? o.guild : p.guild?.name), "more"],
    ["Home", text(o.homeSietch?.name), "more"],
    ["Position", coordinates(o.x, o.y), "more"],
    ["Last seen", o.lastSeen ? stamp(o.lastSeen) : NOT_REPORTED, "more"],
    ["Playtime", feed.playtimeSeconds == null ? NOT_REPORTED : playtime(feed.playtimeSeconds), "more"],
  ];
  // A tile with nothing to say is left out and named in one line instead of repeating "Not reported".
  const shown = all.filter(([, value]) => value !== NOT_REPORTED);
  return {
    all: shown, // in Tau's order, every tile visible
    main: shown.filter((t) => t[2] === "main"),
    more: shown.filter((t) => t[2] === "more"),
    missing: all.filter(([, value]) => value === NOT_REPORTED).map(([label]) => label),
  };
}

// `onGo(tabId)` is called when an alert's button is chosen; the alert only moves between tabs.
export function renderSummary(feed, onGo) {
  const { all, missing } = tilesFor(feed);
  const alerts = attention(feed.player);
  const read = feed.player.console?.observedAt;
  const consoleAge = Number.isFinite(Date.parse(read)) ? `${stamp(read)}, ${ago(read)}` : "";
  const snap = Number.isFinite(Date.parse(feed.observedAt)) ? `${stamp(feed.observedAt)}, ${ago(feed.observedAt)}` : NOT_REPORTED;
  return h("section", { class: "panel cut", "aria-labelledby": "summary-h" },
    h("h2", { class: "eyebrow rule", id: "summary-h" }, "Player summary"),
    h("div", { class: "tiles summary-grid" }, all.map(([l, v, , n]) => tile(l, v, false, n))),
    all.some((t) => t[3]) ? h("ul", { class: "note tile-notes" }, all.filter((t) => t[3]).map(([l, , , n]) => h("li", null, h("b", null, `${l}: `), n))) : null,
    h("p", { class: "note" }, `Status and balances are as of the snapshot: ${snap}. Skill points are spent in the game.`),
    consoleAge ? h("p", { class: "note" }, `Level, XP, vitals and the wallet tiles from the console were read ${consoleAge}.`) : null,
    missing.length ? h("p", { class: "note" }, `Not reported in this copy: ${missing.join(", ")}.`) : null,
    alertList(alerts.map((a) => ({ a, go: () => onGo(a.tab) })), checked(feed.player) ? "Nothing needs attention." : NOT_CHECKED));
}

// A list, so a screen reader hears how many there are. `who` is a character's name in the All view.
function alertList(entries, none) {
  if (!entries.length) return h("p", { class: "dim" }, none);
  return h("ul", { class: "alerts", role: "list", "aria-label": `Needs attention, ${entries.length} ${entries.length === 1 ? "item" : "items"}` },
    entries.map(({ a, go, who }) => {
      const link = h("button", { type: "button", class: "link", "data-go": a.tab, "aria-label": `See ${a.tab}${who ? ` for ${who}` : ""}` }, `See ${a.tab}`);
      link.addEventListener("click", go);
      return h("li", { class: `alert${a.level === "bad" ? " bad" : ""}` },
        h("b", { class: `chip cut ${a.level}` }, a.label), h("span", null, who ? `${who}: ` : "", a.text, " ", link));
    }));
}

// The summary of every character: how many, on how many servers, and what needs attention anywhere.
// `onGo(datasetId, tabId)` opens that character's tab.
export function renderAllSummary(datasets, onGo) {
  const servers = new Set(datasets.map((d) => d.feed.server.name || "?"));
  const times = datasets.map((d) => Date.parse(d.feed.observedAt)).filter(Number.isFinite);
  const oldest = times.length ? new Date(Math.min(...times)).toISOString() : "";
  const entries = datasets.flatMap((d) => attention(d.feed.player).map((a) => ({
    a, who: d.feed.player.overview.characterName, go: () => onGo(d.id, a.tab),
  })));
  const unchecked = datasets.filter((d) => !checked(d.feed.player)).length;
  const none = unchecked === datasets.length ? NOT_CHECKED
    : `Nothing needs attention.${unchecked ? ` ${unchecked} of ${datasets.length} characters have no base or vehicle data, so nothing was checked for them.` : ""}`;
  return h("section", { class: "panel cut", "aria-labelledby": "summary-h" },
    h("h2", { class: "eyebrow", id: "summary-h" }, "All characters"),
    h("div", { class: "tiles" },
      tile("Characters", number(datasets.length)),
      tile("Servers", number(servers.size)),
      tile("Oldest snapshot", oldest ? `${stamp(oldest)}, ${ago(oldest)}` : NOT_REPORTED, true)),
    h("p", { class: "note" }, "Choose a character above for their summary, tabs and details."),
    alertList(entries.slice(0, 12), none));
}
