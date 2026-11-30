// The Player Summary: tiles, the attention alerts, and the folded rest. Everything is text.
import { h } from "./dom.js";
import { ago, coordinates, number, playtime, stamp, NOT_REPORTED } from "./format.js";
import { attention } from "./attention.js";

const tile = (label, value, wide) => h("div", { class: `tile cut${wide ? " wide" : ""}` }, h("span", { class: "tile-label" }, label), h("span", { class: "tile-value" }, value));

const text = (v, fallback = NOT_REPORTED) => (typeof v === "string" && v.trim() ? v : fallback);

// Were bases or vehicles in the data at all? Without them "nothing needs attention" would be a claim nobody checked.
const checked = (player) => Array.isArray(player.bases) || Array.isArray(player.vehicles);
const NOT_CHECKED = "No base or vehicle data in this copy, so nothing was checked.";

export function tilesFor(feed) {
  const p = feed.player, o = p.overview || {}, w = p.wallet || {}, j = p.journeys || {};
  const unspent = p.specializations?.unspentSkillPoints ?? p.specializations?.unspentPoints;
  const all = [
    ["Character", text(o.characterName, "Unknown player"), "main"],
    ["Status", typeof o.online === "boolean" ? (o.online ? "Online" : "Offline") : NOT_REPORTED, "main"],
    ["Map", text(o.map), "main"],
    ["Faction", "faction" in o ? text(o.faction, "Unassigned") : NOT_REPORTED, "main"],
    ["Level", number(o.level), "main"],
    ["Skill points", unspent == null ? NOT_REPORTED : `${number(unspent)} unspent`, "main"],
    ["Solaris", number(w.solaris), "more"],
    ["Intel", number(w.intel), "more"],
    ["Journeys", Array.isArray(j.completed) ? `${j.completed.length} done, ${number(j.remaining)} left` : NOT_REPORTED, "more"],
    ["Guild", text(typeof o.guild === "string" ? o.guild : p.guild?.name), "more"],
    ["Home", text(o.homeSietch?.name), "more"],
    ["Position", coordinates(o.x, o.y), "more"],
    ["Last seen", o.lastSeen ? stamp(o.lastSeen) : NOT_REPORTED, "more"],
    ["Playtime", feed.playtimeSeconds == null ? NOT_REPORTED : playtime(feed.playtimeSeconds), "more"],
  ];
  // A tile with nothing to say is left out and named in one line instead of repeating "Not reported".
  const shown = all.filter(([, value]) => value !== NOT_REPORTED);
  return {
    main: shown.filter((t) => t[2] === "main"),
    more: shown.filter((t) => t[2] === "more"),
    missing: all.filter(([, value]) => value === NOT_REPORTED).map(([label]) => label),
  };
}

// `onGo(tabId)` is called when an alert's button is chosen; the alert only moves between tabs.
export function renderSummary(feed, onGo) {
  const { main, more, missing } = tilesFor(feed);
  const alerts = attention(feed.player);
  const snap = Number.isFinite(Date.parse(feed.observedAt)) ? `${stamp(feed.observedAt)}, ${ago(feed.observedAt)}` : NOT_REPORTED;
  return h("section", { class: "panel cut", "aria-labelledby": "summary-h" },
    h("h2", { class: "eyebrow", id: "summary-h" }, "Player summary"),
    h("div", { class: "tiles" }, main.map(([l, v]) => tile(l, v))),
    h("p", { class: "note" }, `Status and balances are as of the snapshot: ${snap}. Skill points are spent in the game.`),
    missing.length ? h("p", { class: "note" }, `Not reported in this copy: ${missing.join(", ")}.`) : null,
    alertList(alerts.map((a) => ({ a, go: () => onGo(a.tab) })), checked(feed.player) ? "Nothing needs attention." : NOT_CHECKED),
    more.length ? h("details", { class: "disclosure" },
      h("summary", null, `More about you: ${more.map((t) => t[0].toLowerCase()).join(", ")}`),
      h("div", { class: "tiles" }, more.map(([l, v]) => tile(l, v)))) : null);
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
