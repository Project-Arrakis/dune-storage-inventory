// One character's tabs: Bases, Vehicles, Skills and Specializations. Everything is text; nothing here changes anything.
// What a dataset does not carry is said so, never shown as zero.
import { h, replace } from "./dom.js";
import { number, runtime, stamp, ago, dated, coordinates, NOT_REPORTED } from "./format.js";
import { table, tile } from "./views.js";
import { bases, vehicles, skills, tracks, kind, TOP_LEVEL } from "./character.js";
import { landsraad } from "./landsraad.js";
import { market } from "./market.js";
import { server } from "./server.js";
import { activity } from "./activity.js";
import { livemap, frame, ZOOMS, FIT } from "./livemap.js";
import { s } from "./svg.js";

const count = (v) => (v === null || v === undefined ? NOT_REPORTED : number(v));
const percent = (v) => (v === null ? NOT_REPORTED : `${Math.round(v)}%`);
// A sum is only given when every row has its number: a missing one is not 0.
const total = (list, key) => (list.every((x) => x[key] !== null) ? list.reduce((sum, x) => sum + x[key], 0) : null);
const missing = (title, why) => h("section", { class: "panel cut" }, h("h2", { class: "eyebrow" }, title), h("p", { class: "dim" }, why));

// The bars repeat what the words beside them say, so a reader hears the words once and never a percentage of its own.
// A bar is only drawn for a figure the feed reported, and a value past either end stops at the end.
const meter = (value, max) => h("progress", { class: "meter", value: Math.max(0, Math.min(value, max)), max, "aria-hidden": "true" });
// A label, the figure in words, and a bar when there is a figure.
const gauge = (label, words, value, max) => h("div", { class: "gauge" }, h("div", { class: "gauge-head" }, h("span", { class: "tile-label" }, label), h("span", { class: "gauge-words" }, words)), value === null ? h("span", { class: "meter-gap" }) : meter(value, max));
// Status flags as a list with a name, so a reader hears "Status, list of 2" and not a run of words after the title.
const chips = (list) => list.length ? h("ul", { class: "chips", role: "list", "aria-label": "Status" }, list.map(([cls, word]) => h("li", { class: `chip cut ${cls}` }, word))) : null;
// Flagged cards come first, in the order the feed gave them otherwise, and carry a heavier edge.
const flagged = (list) => [...list.filter((x) => x.flag), ...list.filter((x) => !x.flag)];
// A figure is shown cut down, not rounded up, so "15%" never sits beside a "Low fuel" flag that means below 15.
const floored = (v) => (v === null ? NOT_REPORTED : `${Math.floor(v)}%`);
const metaLine = (parts, none) => h("p", { class: "dim item-meta" }, parts.filter(Boolean).join(" · ") || none);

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
        tile("Generators", count(total(list, "generators"))),
        tile("Need attention", number(list.filter((b) => b.lowPower || b.lowWater).length)))),
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Your bases"),
      h("ul", { class: "items", role: "list", "aria-label": "Your bases" }, flagged(list.map((b) => ({ ...b, flag: b.lowPower || b.lowWater }))).map((b) => h("li", { class: `item cut${b.flag ? " flag-warn" : ""}` },
        h("h3", { class: "item-name" }, b.name),
        chips([...(b.lowPower ? [["warn", "Low power"]] : []), ...(b.lowWater ? [["warn", "Low water"]] : [])]),
        metaLine([b.type, b.map], "Type and map not reported"),
        h("dl", { class: "rows" },
          h("div", null, h("dt", null, "Generator runtime"), h("dd", null, b.generators === 0 ? "No generators" : b.runtime === null ? NOT_REPORTED : runtime(b.runtime))),
          h("div", null, h("dt", null, "Buildings"), h("dd", null, count(b.buildings))),
          h("div", null, h("dt", null, "Generators"), h("dd", null, count(b.generators)))),
        gauge("Water", b.water ? `${number(Math.round(b.water.stored))} of ${number(Math.round(b.water.capacity))} (${percent(b.water.percent)})` : NOT_REPORTED, b.water ? b.water.percent : null, 100)))),
      noWater ? h("p", { class: "note" }, `Water is not in this copy for ${noWater === list.length ? "any base" : `${noWater} of ${list.length} bases`}: the source gave no water figure for it (a console reports it when the key may read bases and the base has water tanks).`) : null));
}

export function renderVehicles(feed) {
  const list = vehicles(feed.player);
  if (!list) return missing("Vehicles", "This copy has no vehicles for this character.");
  if (!list.length) return missing("Vehicles", "This character owns no vehicle.");
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" }, h("h2", { class: "eyebrow" }, "Vehicles"), h("div", { class: "tiles" }, tile("Vehicles", number(list.length)), tile("Need attention", number(list.filter((v) => v.poor || v.lowFuel).length)))),
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Your vehicles"),
      h("ul", { class: "items", role: "list", "aria-label": "Your vehicles" }, flagged(list.map((v) => ({ ...v, flag: v.poor || v.lowFuel }))).map((v) => h("li", { class: `item cut${v.poor ? " flag-bad" : v.lowFuel ? " flag-warn" : ""}` },
        h("h3", { class: "item-name" }, v.name),
        chips([...(v.poor ? [["bad", "Poor condition"]] : []), ...(v.lowFuel ? [["warn", "Low fuel"]] : [])]),
        metaLine([v.type === v.name ? "" : v.type, v.map], "Type and map not reported"),
        gauge("Condition", v.condition === null ? NOT_REPORTED : `${floored(v.condition)}${v.estimated ? " est." : ""}`, v.condition, 100),
        gauge("Fuel", floored(v.fuel), v.fuel, 100)))),
      list.some((v) => v.estimated) ? h("p", { class: "note" }, "Condition marked est. is the console's own estimate.") : null,
      list.some((v) => v.fuel === null) ? h("p", { class: "note" }, "Fuel not reported means the source gave no fuel figure for that vehicle (some, such as a container, have no fuel tank).") : null));
}

const LONG_GROUP = 12; // a skill group longer than this starts closed

export function renderSkills(feed) {
  const s = skills(feed.player);
  if (!s) return missing("Skills", "This copy has no skill list for this character.");
  if (!s.groups.length) return missing("Skills", "This copy lists no skills for this character.");
  const sizeOf = (g) => g.skills.length;
  const totalSkills = s.groups.reduce((n, g) => n + sizeOf(g), 0);
  const groupEls = new Map();
  for (const g of s.groups) {
    const grid = table(`${g.type} skills`, [["Skill"], ["Rank", true]],
      g.skills.map((k) => [[k.name], [k.rank === null ? NOT_REPORTED : k.maxRank === null ? number(k.rank) : `${number(k.rank)} of ${number(k.maxRank)}`, true, k.rank === 0 ? "dim" : ""]]));
    // a long list is shut until asked for, with a count, so the tab does not run to many screens
    groupEls.set(g, g.skills.length <= LONG_GROUP ? h("section", { class: "panel cut" }, grid)
      : h("details", { class: "panel cut disclosure" }, h("summary", null, `${g.type}: ${number(g.skills.length)} skills, ${number(g.learned)} with a rank`), grid));
  }
  // The school cards say how far each school has come; the buttons choose which schools' lists are shown.
  const cards = new Map();
  const schools = h("ul", { class: "items schools", role: "list", "aria-label": "Skill schools" }, s.groups.map((g) => cards.set(g, h("li", { class: "item cut" },
    h("h3", { class: "item-name" }, g.type),
    h("dl", { class: "rows" },
      h("div", null, h("dt", null, "Skills"), h("dd", null, number(sizeOf(g)))),
      h("div", null, h("dt", null, "Rank points"), h("dd", null, g.points ? `${number(g.points.have)} of ${number(g.points.max)}` : NOT_REPORTED))),
    gauge("With a rank", g.known ? `${number(g.learned)} of ${number(g.known)}` : NOT_REPORTED, g.known ? g.learned : null, g.known),
    g.known < sizeOf(g) ? h("p", { class: "note" }, `${number(sizeOf(g) - g.known)} ${sizeOf(g) - g.known === 1 ? "skill has" : "skills have"} no rank in this copy and ${sizeOf(g) - g.known === 1 ? "is" : "are"} left out of these figures.`) : null)).get(g)));
  const status = h("p", { class: "note", role: "status" });
  const filter = h("div", { class: "seg", role: "group", "aria-label": "Show schools" });
  const buttons = new Map();
  function choose(only, byUser) {
    for (const [key, b] of buttons) b.setAttribute("aria-pressed", String(key === only));
    cards.forEach((card, g) => { if (g === only) card.setAttribute("aria-current", "true"); else card.removeAttribute("aria-current"); });
    for (const [g, el] of groupEls) {
      const shown = only === null || g === only;
      el.hidden = !shown;
      // a chosen school's list is open and cannot be closed (its summary is hidden), so the line below never lies about it;
      // the other lists keep whatever the reader had done with them
      if (el.tagName === "DETAILS") { el.classList.toggle("pinned", only !== null && g === only); if (only !== null && g === only) el.open = true; }
    }
    status.textContent = only === null ? `Showing all schools, ${number(totalSkills)} skills` : `Showing ${only.type}, ${number(sizeOf(only))} of ${number(totalSkills)} skills, list below`;
    const el = only === null ? null : groupEls.get(only);
    if (byUser && el && el.getBoundingClientRect().top > innerHeight * 0.6) el.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
  if (s.groups.length > 1) {
    for (const [key, label] of [[null, `All (${number(totalSkills)})`], ...s.groups.map((g) => [g, `${g.type} (${number(sizeOf(g))})`])]) {
      const b = h("button", { class: "btn cut", type: "button", "aria-pressed": "false" }, label);
      b.addEventListener("click", () => { if (b.getAttribute("aria-pressed") !== "true") choose(key, true); });
      buttons.set(key, b);
      filter.append(b);
    }
    choose(null);
  }
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Skills"),
      h("div", { class: "tiles" }, tile("Skills with a rank", `${number(s.learned)} of ${number(s.total)}`), tile("Unspent skill points", count(s.unspent))),
      s.unknown ? h("p", { class: "note" }, `${number(s.unknown)} ${s.unknown === 1 ? "skill has" : "skills have"} no rank in this copy and ${s.unknown === 1 ? "is" : "are"} not counted above.`) : null),
    h("section", { class: "panel cut" }, h("h2", { class: "eyebrow" }, "Skill schools"), schools,
      s.groups.length > 1 ? [h("div", { class: "board-head" }, filter), status] : null),
    h("h2", { class: "sr" }, "Skill lists"),
    s.groups.map((g) => groupEls.get(g)));
}

// Our own plain shapes for the five known paths (the game's pictures are not ours to ship); any other path gets a diamond.
const LANE_GLYPHS = {
  crafting: () => [s("polygon", { points: "15,4 27,25 3,25", class: "line" }), s("polygon", { points: "15,12 21,22 9,22", class: "solid" })],
  gathering: () => [s("polygon", { points: "3,6 27,6 15,26", class: "line" }), s("circle", { cx: 15, cy: 12, r: 3, class: "solid" })],
  exploration: () => [s("line", { x1: 15, y1: 3, x2: 15, y2: 27, class: "line" }), s("line", { x1: 3, y1: 15, x2: 27, y2: 15, class: "line" }), s("circle", { cx: 15, cy: 15, r: 5, class: "solid" })],
  combat: () => [s("polyline", { points: "3,22 15,6 27,22", class: "line" }), s("circle", { cx: 15, cy: 12, r: 3, class: "solid" })],
  sabotage: () => [s("line", { x1: 5, y1: 5, x2: 25, y2: 25, class: "line" }), s("line", { x1: 25, y1: 5, x2: 5, y2: 25, class: "line" })],
};
// Own keys only: a path called "constructor" or "toString" must not reach a function of Object.
const laneGlyph = (name) => { const key = String(name).toLowerCase(); return s("svg", { viewBox: "0 0 30 30", class: "glyph", "aria-hidden": "true", focusable: "false" },
  (Object.hasOwn(LANE_GLYPHS, key) ? LANE_GLYPHS[key] : () => [s("polygon", { points: "15,3 27,15 15,27 3,15", class: "line" })])()); };
const keystoneText = (k) => (k.keystones === null ? NOT_REPORTED : k.keystoneTotal === null ? number(k.keystones) : k.keystoneTotal === 0 ? "None on this path" : `${number(k.keystones)} of ${number(k.keystoneTotal)}`);
const levelText = (k) => (k.level === null ? NOT_REPORTED : `${number(k.level)} of ${TOP_LEVEL}`);
const xpText = (k) => (k.xp === null ? NOT_REPORTED : `${number(k.xp)} XP`);
// One sentence a reader gets when a path is chosen, and the button's name: the same facts in the same order.
const laneSentence = (k) => `${k.name}, level ${levelText(k)}, ${k.xp === null ? "XP not reported" : xpText(k)}, keystones ${keystoneText(k).toLowerCase()}`;

export function renderSpecializations(feed) {
  const t = tracks(feed.player);
  if (!t) return missing("Specializations", "This copy has no specialization tracks for this character.");
  if (!t.tracks.length) return missing("Specializations", "This copy lists no specialization tracks for this character.");
  const dossier = h("section", { class: "panel cut dossier", id: "spec-dossier", "aria-label": "Selected path" });
  const status = h("p", { class: "sr", role: "status" });
  const lanes = h("ul", { class: "lanes", "aria-label": "Specialization paths" });
  const buttons = new Map();
  function show(k, byUser) {
    for (const [track, b] of buttons) {
      const here = track === k;
      if (here) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
      b.setAttribute("aria-label", laneSentence(track) + (here ? ", selected" : ""));
    }
    const known = k.level !== null, top = known && k.level >= TOP_LEVEL;
    replace(dossier,
      h("p", { class: "eyebrow" }, "Selected path"),
      h("h3", { class: "heading" }, k.name),
      h("div", { class: "dossier-grid" },
        h("div", { class: "level-block" },
          h("span", { class: "tile-label" }, "Specialization level"),
          h("p", { class: "big-level" },
            known ? [h("span", { class: "sr" }, `Level ${levelText(k)}`), h("b", { "aria-hidden": "true" }, number(k.level)), h("span", { "aria-hidden": "true" }, ` / ${TOP_LEVEL}`)] : h("b", { class: "unknown" }, NOT_REPORTED)),
          known ? meter(Math.min(k.level, TOP_LEVEL), TOP_LEVEL) : null,
          known ? h("p", { class: "scale", "aria-hidden": "true" }, [0, 25, 50, 75, 100].map((n) => h("span", null, `Lv ${n}`))) : null,
          top ? h("p", { class: "top-chip" }, k.level > TOP_LEVEL ? `Above the reference top level, ${TOP_LEVEL}` : "Top level") : null),
        h("div", { class: "stat-block" },
          h("dl", { class: "rows" },
            h("div", null, h("dt", null, "XP acquired"), h("dd", null, count(k.xp))),
            h("div", null, h("dt", null, "Keystones bought"), h("dd", null, keystoneText(k)))),
          k.keystones !== null && k.keystoneTotal ? meter(Math.min(k.keystones, k.keystoneTotal), k.keystoneTotal) : null)),
      h("p", { class: "note" }, `The level scale uses the game's top level, ${TOP_LEVEL}, as a reference; your server does not send it. Keystone names are not in your server's data, so only the count is shown.`));
    if (byUser) {
      status.textContent = `${laneSentence(k)} selected`;
      // on a phone the dossier is below the path list: bring it into view, and keep still when motion is switched off
      if (dossier.getBoundingClientRect().bottom > innerHeight) dossier.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
  }
  for (const k of t.tracks) {
    const b = h("button", { class: "lane cut", type: "button" },
      laneGlyph(k.name),
      h("span", { class: "lane-name" }, k.name),
      h("span", { class: "lane-level" }, k.level === null ? `Level: ${NOT_REPORTED}` : `Level ${levelText(k)}`),
      k.level === null ? h("span", { class: "meter-gap" }) : meter(Math.min(k.level, TOP_LEVEL), TOP_LEVEL),
      h("span", { class: "lane-sub" }, `${k.xp === null ? `XP: ${NOT_REPORTED}` : xpText(k)} · ${k.keystones === null ? `Keystones: ${NOT_REPORTED}` : `${keystoneText(k)}${k.keystoneTotal === 0 ? "" : " keystones"}`}`),
      h("span", { class: "selmark", "aria-hidden": "true" }, "✓ Selected"));
    b.addEventListener("click", () => show(k, true));
    buttons.set(k, b);
    lanes.append(h("li", null, b));
  }
  show(t.tracks[0], false);
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Specializations"),
      h("p", { class: "dim" }, "One progression record per path. This page only shows what your server reports."),
      h("div", { class: "tiles" },
        tile("Tracks at top level", t.atTop === null ? NOT_REPORTED : `${number(t.atTop)} of ${number(t.tracks.length)}`, "big"),
        tile("Keystones bought", t.keystones === null ? NOT_REPORTED : `${number(t.keystones.have)} of ${number(t.keystones.total)}`, "big"),
        tile("Unspent skill points", count(t.unspent), "big")),
      t.atTop === null || t.keystones === null ? h("p", { class: "note" }, "A total is not shown when any path has no number for it, because it would leave that path out as zero.") : null),
    h("section", { class: "panel cut" }, h("h2", { class: "eyebrow" }, "Choose a path to view"), lanes, status),
    dossier);
}

export function renderLandsraad(feed) {
  const l = landsraad(feed.player);
  if (!l) return missing("Landsraad", "This copy has no Landsraad board for this server.");
  const t = l.term, when = (iso) => (iso && Number.isFinite(Date.parse(iso)) ? stamp(iso) : NOT_REPORTED);
  const glance = l.known
    ? [tile("Top tier", number(l.top)), tile("In progress", number(l.inProgress)), tile("Not started", number(l.notStarted))]
    : [tile("Your contribution", "Not available from this server")];
  const takenText = l.taken.map(([f, n]) => `${f} ${number(n)}`).concat(l.open ? [`${number(l.open)} still open`] : []).join(", ") || NOT_REPORTED;
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, t.number ? `Landsraad, term ${t.number}, at a glance` : "Landsraad, at a glance"),
      h("div", { class: "tiles" }, ...glance, tile("Ends", when(t.endsAt)), tile("Houses taken", takenText, "wide"),
        l.known ? tile("Tiers reached", `${number(l.tiersReached)} of ${number(l.tiersTotal)}`) : null,
        l.known ? tile("Contributed in all", number(l.contributed)) : null),
      l.known ? h("p", { class: "note" }, `Top tier, in progress and not started are counted over all ${number(l.houses.length)} houses, taken or open.`) : h("p", { class: "note" }, "This server's console shows the Landsraad board for the whole world but has no way to say what your character contributed, so your contribution, tiers reached and rewards waiting are not shown.")),
    h("details", { class: "panel cut disclosure" },
      h("summary", null, `Term and decrees${t.reigning ? `: ${t.reigning} reigning` : ""}${t.active ? `, ${t.active}` : ""}`),
      h("div", { class: "tiles" }, tile("Term", t.number || NOT_REPORTED), tile("Starts", when(t.startsAt)), tile("Ends", when(t.endsAt)),
        tile("Reigning faction", t.reigning || NOT_REPORTED), tile("Active decree", t.active || NOT_REPORTED), tile("Elected decree", t.elected || "None"))),
    h("section", { class: "panel cut" },
      table("Task board", [["House"], ...(l.known ? [["Your contribution", true]] : []), ["Tiers", true], ...(l.known ? [["Next reward", false, "phone-hide"]] : []), ["House progress", true, "phone-hide"]],
        l.houses.map((x) => {
          const status = x.winner ? `Taken: ${x.winner}` : x.completed ? "Completed" : "Open";
          const top = x.tiers.length ? number(x.tiers[x.tiers.length - 1].threshold) : null;
          const next = x.next ? `${number(x.next.threshold)}${x.next.amount !== null ? `: ${number(x.next.amount)}` : ""}${x.next.item ? ` ${x.next.item}` : ""} (${number(x.next.threshold - x.mine)} to go)` : "All reached";
          return [[h("div", null, x.name + (x.special ? " (Sysselraad)" : ""), h("div", { class: "dim" }, status))],
            ...(l.known ? [[x.mine === null ? NOT_REPORTED : number(x.mine), true]] : []),
            [x.reached === null ? (x.tiers.length ? `${number(x.tiers.length)} tiers, top ${top}` : NOT_REPORTED) : `${number(x.reached)} of ${number(x.tiers.length)}`, true],
            ...(l.known ? [[x.reached === null ? NOT_REPORTED : next, false, "phone-hide"]] : []),
            [x.progress === null ? NOT_REPORTED : x.goal === null ? number(x.progress) : `${number(x.progress)} of ${number(x.goal)}`, true, "phone-hide"]];
        })),
      h("p", { class: "note" }, `Taken means a faction has won that house.${l.known ? " Tiers and the next reward are counted from your contribution against each tier's threshold." : ""}`)));
}

const quality = (q) => (q === null ? "" : ` (quality ${number(q)})`);
const price = (v) => (v === null ? NOT_REPORTED : number(v));

export function renderMarket(feed) {
  const m = market(feed.player);
  if (!m) return missing("Market", "This copy has no Market data for this server.");
  const x = m.exchange, b = m.bot;
  const listings = x ? (x.listings !== null ? x.listings : m.items.length === m.itemsTotal ? total(m.items, "listings") : null) : null;
  const glance = [tile("Listings on the exchange", count(listings)), tile("Different items listed", count(x ? x.items : null)),
    tile("From players", count(x ? x.player : null)), tile("From the market bot", count(x ? x.bot : null))];
  const entries = (list) => list.map((e) => [[h("div", null, e.name + quality(e.quality), h("div", { class: "dim" }, [e.result || NOT_REPORTED, e.at && Number.isFinite(Date.parse(e.at)) ? stamp(e.at) : ""].filter(Boolean).join(" · ")))],
    [e.quantity === null ? NOT_REPORTED : number(e.quantity), true], [price(e.price), true]]);
  const shown = m.items.length;
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Exchange, at a glance"),
      h("div", { class: "tiles" }, ...glance, m.itemsAsOf ? tile("Exchange read", stamp(m.itemsAsOf)) : null)),
    b ? h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Buyback bot"),
      h("div", { class: "tiles" }, tile("Status", b.enabled === null ? NOT_REPORTED : b.enabled ? "On" : "Off"),
        tile("Buys at", b.percent === null ? NOT_REPORTED : `${number(b.percent)}% of ${b.basis ? kind(b.basis) : "the price"}`, "wide"),
        tile("Most buys per run", count(b.maxBuys)), tile("Last run", b.lastRun && Number.isFinite(Date.parse(b.lastRun)) ? stamp(b.lastRun) : NOT_REPORTED),
        tile("Last result", b.status ? kind(b.status) : NOT_REPORTED))) : null,
    h("section", { class: "panel cut" },
      m.yours === null
        ? h("div", null, h("h2", { class: "eyebrow" }, "Your listings"), h("div", { class: "tiles" }, tile("Your listings", "Not available from this server")),
          h("p", { class: "note" }, "This server does not say which listings are yours: its exchange is listed by item, not by seller."))
        : m.yours.listings.length
          ? h("div", null, table("Your listings", [["Item"], ["Quantity", true], ["Price each", true]], entries(m.yours.listings)),
            m.yours.truncated ? h("p", { class: "note" }, "Only the first listings are shown.") : null)
          : h("div", null, h("h2", { class: "eyebrow" }, "Your listings"), h("p", { class: "dim" }, "You have nothing for sale right now."))),
    m.yours && m.yours.history.length ? h("section", { class: "panel cut" },
      table("Recent results", [["Item"], ["Quantity", true], ["Price each", true]], entries(m.yours.history))) : null,
    shown ? h("details", { class: "panel cut disclosure" },
      h("summary", null, shown < m.itemsTotal ? `Items on the exchange: showing ${number(shown)} of ${number(m.itemsTotal)}` : `Items on the exchange: ${number(shown)}`),
      shown < m.itemsTotal ? h("p", { class: "note" }, `Not the full list: the first ${number(shown)} items in the console's order, out of ${number(m.itemsTotal)}. Some items have stock but no live listing.`) : null,
      table("Items on the exchange", [["Item"], ["Listings", true], ["Units", true], ["Lowest price", true]],
        m.items.map((i) => [[i.name + quality(i.quality)], [count(i.listings), true], [count(i.units), true], [price(i.lowest), true]]))) : null);
}


const yesNo = (b, yes, no) => (b === null ? NOT_REPORTED : b ? yes : no);
const when = (iso) => (iso && Number.isFinite(Date.parse(iso)) ? stamp(iso) : NOT_REPORTED);
const sentence = (t) => (t ? t.charAt(0).toUpperCase() + t.slice(1) : "");

export function renderServer(feed) {
  const v = server(feed.player, feed.server && feed.server.name);
  if (!v) return missing("Server", "This copy has no server information for this server.");
  // A server that is starting or stopped does not report who is on it: 0 would be a guess.
  const counted = v.state === "Starting" || v.state === "Stopped" ? false : v.players !== null;
  const players = !counted ? NOT_REPORTED : v.capacity === null ? number(v.players) : `${number(v.players)} of ${number(v.capacity)}`;
  const r = v.restart, t = v.transfers;
  const restartText = !r || r.enabled === null ? NOT_REPORTED
    : r.enabled ? `${r.at ? `Daily at ${r.at}` : "Daily, time not reported"}${r.notify !== null ? `, warns ${number(r.notify)} min before` : ""}` : "Not scheduled";
  const observed = Number.isFinite(Date.parse(feed.observedAt)) ? `As of the snapshot: ${stamp(feed.observedAt)}, ${ago(feed.observedAt)}.` : "Snapshot time not reported.";
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Server, at a glance"),
      h("div", { class: "tiles" }, tile("Server", v.name || NOT_REPORTED, "wide"), tile("State", v.state || NOT_REPORTED), tile("Players online", players),
        tile("Region", v.region || NOT_REPORTED), tile("Mode", v.mode || NOT_REPORTED), tile("Version", v.version || NOT_REPORTED),
        tile("Sietches", v.sietches !== null ? number(v.sietches) : NOT_REPORTED)),
      h("p", { class: "note" }, observed)),
    v.maps.length ? h("section", { class: "panel cut" },
      table("Maps", [["Map"], ["Status"], ["Up for", true]], v.maps.map((m) => [[m.name], [m.status || NOT_REPORTED], [m.uptime || NOT_REPORTED, true]]))) : null,
    v.motd ? h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Message of the day"),
      v.motd.title ? h("p", { class: "motd-title", "data-private": "" }, v.motd.title) : null,
      h("p", { class: "motd", "data-private": "" }, v.motd.message || NOT_REPORTED),
      v.motd.cut ? h("p", { class: "note" }, "This copy keeps the first 200 characters of the message.") : null) : null,
    r || t ? h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Restarts and transfers"),
      h("div", { class: "tiles" }, tile("Scheduled restart", restartText, "wide"),
        t ? tile("Transfers out", yesNo(t.outgoing, "Allowed", "Not allowed")) : null, t ? tile("Transfers in", t.incoming || NOT_REPORTED, "wide") : null,
        t ? tile("Leaving here is free", yesNo(t.freeFrom, "Yes", "No")) : null, t ? tile("Arriving here is free", yesNo(t.freeTo, "Yes", "No")) : null,
        t ? tile("World", t.world || NOT_REPORTED) : null),
      v.motdOff ? h("p", { class: "note" }, "The server has no message of the day set.") : null)
      : missing("Restarts and transfers", "Not available from this server: the message of the day, the restart schedule and the transfer rules come from the server's portal data, which this one does not have."));
}

export function renderActivity(feed) {
  const a = activity(feed.player);
  const care = a.care;
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Activity, at a glance"),
      h("div", { class: "tiles" }, tile("At the snapshot", yesNo(a.online, "Online", "Offline")), tile("Last seen", dated(a.lastSeen), "wide"))),
    care === null ? missing("Care packages", "Not available from this server: the care package history comes from the server's portal data, which this one does not have.")
      : h("section", { class: "panel cut" },
        care.history.length
          ? table("Care packages", [["When"], ["Kit"], ["Status"]],
            care.history.map((r) => [[dated(r.at)], [h("div", null, r.kit, r.summary ? h("div", { class: "dim" }, r.summary) : null)], [r.status ? sentence(kind(r.status)) : NOT_REPORTED]]))
          : h("div", null, h("h2", { class: "eyebrow" }, "Care packages"),
            h("p", { class: "dim" }, care.enabled === false ? "Care packages are off on this server." : "You have not received a care package."))));
}

const DENSE = 25; // more points than this on one plot and the numbers are shown for the selected marker only
const GLYPH = { You: "●", Base: "■", Vehicle: "◆" };
const KINDS = ["You", "Base", "Vehicle"];
const SHAPES = {
  You: (p) => s("circle", { cx: p.x, cy: p.y, r: 8, class: "pt you" }),
  Base: (p) => s("rect", { x: p.x - 7, y: p.y - 7, width: 14, height: 14, class: "pt base" }),
  Vehicle: (p) => s("polygon", { points: `${p.x},${p.y - 9} ${p.x + 9},${p.y} ${p.x},${p.y + 9} ${p.x - 9},${p.y}`, class: "pt vehicle" }),
};
const key = (kindName) => h("span", { class: `key ${kindName.toLowerCase()}` }, `${GLYPH[kindName]} ${kindName}`);
const markLabel = (p) => `${p.no}. ${p.kind}: ${p.name}, ${coordinates(p.x, p.y)}`;
const plural = (n, one, many) => `${number(n)} ${n === 1 ? one : many}`;

// One plot. `f` is the frame (scale and centre), `shown` the points to draw; a point outside the box is left out of the
// plot (the table keeps it). Each point carries `no`, its number in the map's own list, so a number never changes.
function plot(name, shown, f, selectedNo, onSelect) {
  const marked = shown.filter(f.inView), dense = shown.length > DENSE, right = f.width - f.right, bottom = f.height - f.bottom;
  const grid = [
    ...f.ticksX.flatMap((t) => [s("line", { x1: t.at, y1: f.top, x2: t.at, y2: bottom, class: "plot-grid" }),
      s("text", { x: t.at, y: bottom + 16, class: "plot-axis", "text-anchor": "middle" }, number(t.v))]),
    ...f.ticksY.flatMap((t) => [s("line", { x1: f.left, y1: t.at, x2: right, y2: t.at, class: "plot-grid" }),
      s("text", { x: f.left - 6, y: t.at + 4, class: "plot-axis", "text-anchor": "end" }, number(t.v))]),
  ];
  const shapes = [], hits = [], labels = [], tag = dense ? s("text", { x: -50, y: -50, class: "plot-num" }) : null;
  const stop = marked.some((p) => p.no === selectedNo) ? selectedNo : (marked[0] || {}).no; // the one Tab stop of the plot
  marked.forEach((p, i) => {
    const at = f.at(p), shape = SHAPES[p.kind](at), label = markLabel(p);
    // a larger invisible area under each marker, so a finger can hit it; it also carries the ring of the selected marker
    const hit = s("circle", { cx: at.x, cy: at.y, r: 14, class: p.no === selectedNo ? "hit ring" : "hit", "aria-hidden": "true" });
    hits.push(hit);
    shape.setAttribute("tabindex", p.no === stop ? "0" : "-1"); // one Tab stop for the whole plot; the arrow keys move between the markers
    shape.setAttribute("role", "img");
    shape.setAttribute("aria-label", label);
    if (p.no === selectedNo) shape.classList.add("sel");
    const place = () => { if (tag) { tag.setAttribute("x", at.x + 11); tag.setAttribute("y", at.y - 8); tag.textContent = String(p.no); } };
    if (p.no === selectedNo) place();
    shape.addEventListener("focus", () => { shapes.forEach((m, j) => { m.setAttribute("tabindex", m === shape ? "0" : "-1"); m.classList.toggle("sel", m === shape); hits[j].classList.toggle("ring", m === shape); }); place(); onSelect(p); });
    shape.addEventListener("keydown", (e) => {
      const to = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: shapes.length - 1 }[e.key];
      if (to === undefined || !shapes[to]) return;
      e.preventDefault();
      shapes[to].focus();
    });
    shapes.push(shape);
    shape.addEventListener("click", () => shape.focus());
    hit.addEventListener("click", () => shape.focus());
    shape.append(s("title", null, label));
    // on a crowded plot the numbers would pile into one smudge, so only the selected marker is numbered (the table has them all)
    if (!dense) labels.push(s("text", { x: at.x + 11, y: at.y - 8, class: "plot-num" }, p.no));
  });
  return s("svg", { viewBox: `0 0 ${f.width} ${f.height}`, class: "plot", role: "group",
    "aria-label": `Plot of ${plural(marked.length, "position", "positions")} on ${name}. Tab enters the plot and the arrow keys move between its markers. The table below lists them with the same numbers.` },
    s("rect", { x: f.left, y: f.top, width: right - f.left, height: bottom - f.top, class: "plot-frame" }), ...grid, ...hits, ...shapes, ...labels, tag, // numbers last, so no marker paints over a number
    s("text", { x: right, y: bottom + 34, class: "plot-axis", "text-anchor": "end" }, "X"),
    s("text", { x: 4, y: 14, class: "plot-axis", "text-anchor": "start" }, "Y (up)"));
}

export function renderLiveMap(feed) {
  const m = livemap(feed.player);
  if (!m) return missing("Live Map", "This copy has no positions for this character.");
  const notes = [m.youUnplaced ? "Your character's position is not reported." : "",
    m.unplaced.bases ? `${number(m.unplaced.bases)} ${m.unplaced.bases === 1 ? "base has" : "bases have"} no position in this copy.` : "",
    m.unplaced.vehicles ? `${number(m.unplaced.vehicles)} ${m.unplaced.vehicles === 1 ? "vehicle has" : "vehicles have"} no position in this copy.` : ""].filter(Boolean);
  const intro = h("section", { class: "panel cut" },
    h("h2", { class: "eyebrow" }, "Live Map, last known positions"),
    h("p", { class: "dim" }, "Positions as of the snapshot, in game units, drawn on a plain grid with the Y axis up. This is not a picture of the map and it is not turned to match the in-game map. Each plot starts zoomed to its own points, so compare the grid steps, not the sizes, or turn on the same scale."),
    ...notes.map((n) => h("p", { class: "note" }, n)),
    m.maps.length ? null : h("p", { class: "dim" }, "No position can be shown."));
  if (!m.maps.length) return h("div", { class: "stack" }, intro);

  // What the reader has chosen. Nothing is stored: a reload starts again at the first map, every kind shown, Fit.
  const maps = m.maps.map((g) => ({ name: g.name, points: g.points.map((p, i) => ({ ...p, no: i + 1 })) }));
  const shared = Math.min(...maps.map((g) => frame(g.points).fit)); // the scale that shows the widest map whole, for "same scale"
  const state = { map: 0, hidden: new Set(), zoom: FIT, same: false, selected: null };

  const title = h("h2", { class: "eyebrow" });
  const status = h("p", { class: "note", role: "status" });
  const figure = h("div", { class: "figure" });
  const kindsBox = h("div", { class: "tool" });
  const stops = []; // the Zoom out and Zoom in buttons, which can reach an end
  const stop = (b) => (stops.push(b), b);
  const tool = (label, node) => (node ? h("div", { class: "tool" }, h("span", { class: "tile-label" }, label), node) : null);
  const mapButtons = [];
  const kindOf = () => KINDS.filter((k) => maps[state.map].points.some((p) => p.kind === k));
  // Kinds can be turned off only on a map with two or more of them, so a kind turned off on one map never hides the only kind of another.
  const off = (k) => kindOf().length >= 2 && state.hidden.has(k);

  function draw(byUser) {
    const g = maps[state.map];
    const shown = g.points.filter((p) => !off(p.kind));
    const sel = shown.find((p) => p.no === state.selected) || null, zoom = ZOOMS[state.zoom];
    const f = frame(g.points, undefined, undefined, undefined, { zoom, scale: state.same ? shared : undefined, centre: sel && zoom > 1 ? { x: sel.x, y: sel.y } : undefined });
    const out = shown.filter((p) => !f.inView(p)).length;
    const selected = h("p", { class: "note plot-selected" }, sel ? `Selected: ${markLabel(sel)}` : "Press Tab to enter the plot and the arrow keys to move between the markers, or click one, to see its details here.");
    const hiddenNow = kindOf().filter(off);
    stops.forEach((b, i) => { if ((i === 0 && state.zoom === 0) || (i === 1 && state.zoom === ZOOMS.length - 1)) b.setAttribute("aria-disabled", "true"); else b.removeAttribute("aria-disabled"); });
    title.textContent = g.name;
    replace(figure,
      plot(g.name, shown, f, sel ? sel.no : null, (p) => { state.selected = p.no; selected.textContent = `Selected: ${markLabel(p)}`; }),
      selected,
      h("p", { class: "note plot-note" }, `Grid lines every ${number(f.step)} units. Zoom ${zoom}×${zoom === 1 ? " (Fit)" : ""}${state.same ? ", same scale on every map" : ""}.`),
      shown.length ? null : h("p", { class: "note" }, "Every kind is turned off. Turn one back on above."),
      out ? h("p", { class: "note" }, `${plural(out, "position is", "positions are")} outside this view and not drawn. Zoom out or press Fit; the table lists ${out === 1 ? "it" : "them"}.`) : null,
      shown.length ? table(`Positions on ${g.name}${hiddenNow.length ? ` (${hiddenNow.join(", ")} hidden)` : ""}`, [["#", true], ["Kind"], ["Name"], ["X / Y", true]],
        shown.map((p) => [[number(p.no), true], [key(p.kind)], [p.name], [coordinates(p.x, p.y), true]])) : null);
    if (!byUser) return;
    status.textContent = `${g.name}: ${number(shown.length)} of ${plural(g.points.length, "position", "positions")} shown${hiddenNow.length ? `. Hidden: ${hiddenNow.join(", ")}` : ""}. Zoom ${zoom}×${zoom === 1 ? " (Fit)" : ""}${state.same ? ", same scale on every map" : ""}.${out ? ` ${plural(out, "position is", "positions are")} outside the view.` : ""}`;
  }

  function drawKinds() {
    const present = kindOf(), g = maps[state.map];
    const count = (k) => g.points.filter((p) => p.kind === k).length;
    replace(kindsBox, present.length < 2
      ? h("p", { class: "legend" }, present.map((k) => key(k)))
      : [h("span", { class: "tile-label" }, "Show on the plot"), h("div", { class: "seg", role: "group", "aria-label": "Show on the plot" }, present.map((k) => {
        const b = h("button", { class: "btn cut", type: "button", "aria-pressed": String(!off(k)) },
          h("span", { class: `key ${k.toLowerCase()}`, "aria-hidden": "true" }, GLYPH[k]), ` ${k} (${number(count(k))})`);
        b.addEventListener("click", () => { if (state.hidden.has(k)) state.hidden.delete(k); else state.hidden.add(k); b.setAttribute("aria-pressed", String(!off(k))); draw(true); });
        return b;
      }))]);
  }

  // A button that cannot go further says so (aria-disabled, not disabled, so the focus stays on it).
  const act = (label, run, atLimit) => {
    const b = h("button", { class: "btn cut", type: "button" }, label);
    b.addEventListener("click", () => {
      const limit = atLimit();
      if (limit) { status.textContent = limit; return; }
      run(); draw(true);
    });
    return b;
  };
  const sameBtn = maps.length > 1 ? h("button", { class: "btn cut", type: "button", "aria-pressed": "false" }, "Same scale on every map") : null;
  if (sameBtn) sameBtn.addEventListener("click", () => { state.same = !state.same; sameBtn.setAttribute("aria-pressed", String(state.same)); draw(true); });
  const mapPick = maps.length > 1 ? h("div", { class: "seg", role: "group", "aria-label": "Map" }, maps.map((g, i) => {
    const b = h("button", { class: "btn cut", type: "button", "aria-pressed": String(i === 0) }, `${g.name} (${number(g.points.length)})`);
    b.addEventListener("click", () => {
      if (state.map === i) return;
      state.map = i; state.selected = null; state.zoom = FIT; // another map starts at Fit, so no point is left outside the view
      mapButtons.forEach((x, j) => x.setAttribute("aria-pressed", String(j === i)));
      drawKinds(); draw(true);
    });
    mapButtons.push(b);
    return b;
  })) : null;
  const zoomer = h("div", { class: "seg", role: "group", "aria-label": "Zoom" },
    stop(act("Zoom out", () => { state.zoom -= 1; }, () => (state.zoom === 0 ? `Already at the widest view, ${ZOOMS[0]}×.` : ""))),
    act("Fit", () => { state.zoom = FIT; }, () => (state.zoom === FIT ? "Already at Fit." : "")),
    stop(act("Zoom in", () => { state.zoom += 1; }, () => (state.zoom === ZOOMS.length - 1 ? `Already at the closest view, ${ZOOMS[ZOOMS.length - 1]}×.` : ""))));
  drawKinds();
  draw(false);
  return h("div", { class: "stack" }, intro,
    h("section", { class: "panel cut" }, title,
      h("div", { class: "map-tools" }, tool("Map", mapPick), kindsBox, tool("Zoom", zoomer), tool("Scale", sameBtn)),
      h("p", { class: "note" }, "Zooming in centres on the selected marker, or on the middle of the points when none is selected. Fit shows every point of the map. With the same scale on, the grid steps match from map to map, and each map stays centred on its own points."),
      status, figure));
}
