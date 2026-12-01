// One character's tabs: Bases, Vehicles, Skills and Specializations. Everything is text; nothing here changes anything.
// What a dataset does not carry is said so, never shown as zero.
import { h } from "./dom.js";
import { number, runtime, stamp, coordinates, NOT_REPORTED } from "./format.js";
import { table, tile } from "./views.js";
import { bases, vehicles, skills, tracks, kind } from "./character.js";
import { landsraad } from "./landsraad.js";
import { market } from "./market.js";
import { server } from "./server.js";
import { activity } from "./activity.js";
import { livemap, frame } from "./livemap.js";
import { s } from "./svg.js";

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

export function renderServer(feed) {
  const v = server(feed.player, feed.server && feed.server.name);
  if (!v) return missing("Server", "This copy has no server information for this server.");
  const players = v.players === null ? NOT_REPORTED : v.capacity === null ? number(v.players) : `${number(v.players)} of ${number(v.capacity)}`;
  const r = v.restart, t = v.transfers;
  const restartText = !r || r.enabled === null ? NOT_REPORTED : r.enabled ? `Daily at ${r.at}${r.notify !== null ? `, warns ${number(r.notify)} min before` : ""}` : "Not scheduled";
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Server, at a glance"),
      h("div", { class: "tiles" }, tile("Server", v.name || NOT_REPORTED, "wide"), tile("State", v.state || NOT_REPORTED), tile("Players online", players),
        v.region ? tile("Region", v.region) : null, v.mode ? tile("Mode", v.mode) : null, v.version ? tile("Version", v.version) : null,
        v.sietches !== null ? tile("Sietches", number(v.sietches)) : null)),
    v.maps.length ? h("section", { class: "panel cut" },
      table("Maps", [["Map"], ["Status"], ["Up for", true]], v.maps.map((m) => [[m.name], [m.status || NOT_REPORTED], [m.uptime || NOT_REPORTED, true]]))) : null,
    v.motd ? h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, v.motd.title || "Message of the day"),
      h("p", { class: "motd" }, v.motd.message || NOT_REPORTED),
      v.motd.cut ? h("p", { class: "note" }, "This copy keeps the first 200 characters of the message.") : null) : null,
    r || t ? h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Restarts and transfers"),
      h("div", { class: "tiles" }, tile("Scheduled restart", restartText, "wide"),
        t ? tile("Transfers out", yesNo(t.outgoing, "Allowed", "Not allowed")) : null, t ? tile("Transfers in", t.incoming || NOT_REPORTED, "wide") : null,
        t ? tile("Free to transfer from", yesNo(t.freeFrom, "Yes", "No")) : null, t ? tile("Free to transfer to", yesNo(t.freeTo, "Yes", "No")) : null,
        t ? tile("World", t.world || NOT_REPORTED) : null),
      v.motdOff ? h("p", { class: "note" }, "The server has no message of the day set.") : null)
      : missing("Restarts and transfers", "Not available from this server: the message of the day, the restart schedule and the transfer rules come from a portal feed."));
}

export function renderActivity(feed) {
  const a = activity(feed.player);
  const care = a.care;
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Activity, at a glance"),
      h("div", { class: "tiles" }, tile("At the snapshot", yesNo(a.online, "Online", "Offline")), tile("Last seen", when(a.lastSeen), "wide"))),
    care === null ? missing("Care packages", "Not available from this server: the care package history comes from a portal feed.")
      : h("section", { class: "panel cut" },
        care.history.length
          ? table("Care packages", [["When"], ["Kit"], ["Status"], ["Summary", false, "phone-hide"]],
            care.history.map((r) => [[when(r.at)], [r.kit], [r.status ? kind(r.status) : NOT_REPORTED], [r.summary || "", false, "phone-hide"]]))
          : h("div", null, h("h2", { class: "eyebrow" }, "Care packages"),
            h("p", { class: "dim" }, care.enabled === false ? "Care packages are off on this server." : "You have not received a care package."))));
}

const SHAPES = {
  You: (p) => s("circle", { cx: p.x, cy: p.y, r: 7, class: "pt you" }),
  Base: (p) => s("rect", { x: p.x - 6, y: p.y - 6, width: 12, height: 12, class: "pt base" }),
  Vehicle: (p) => s("polygon", { points: `${p.x},${p.y - 8} ${p.x + 8},${p.y} ${p.x},${p.y + 8} ${p.x - 8},${p.y}`, class: "pt vehicle" }),
};

function plot(name, points) {
  const f = frame(points), inner = { w: f.width - 2 * f.pad, h: f.height - 2 * f.pad };
  const lines = [0, 1, 2, 3].flatMap((i) => [
    s("line", { x1: f.pad + (inner.w * i) / 3, y1: f.pad, x2: f.pad + (inner.w * i) / 3, y2: f.height - f.pad, class: "plot-grid" }),
    s("line", { x1: f.pad, y1: f.pad + (inner.h * i) / 3, x2: f.width - f.pad, y2: f.pad + (inner.h * i) / 3, class: "plot-grid" }),
    s("text", { x: f.pad + (inner.w * i) / 3, y: f.height - f.pad + 16, class: "plot-axis", "text-anchor": i === 0 ? "start" : i === 3 ? "end" : "middle" }, number(f.gridX[i])),
    s("text", { x: f.pad - 6, y: f.height - f.pad - (inner.h * i) / 3 + 4, class: "plot-axis", "text-anchor": "end" }, number(f.gridY[i])),
  ]);
  const marks = points.map((p) => {
    const shape = SHAPES[p.kind](f.at(p));
    shape.append(s("title", null, `${p.kind}: ${p.name}, ${coordinates(p.x, p.y)}`));
    return shape;
  });
  return s("svg", { viewBox: `0 0 ${f.width} ${f.height}`, class: "plot", role: "img", focusable: "false",
    "aria-label": `Plot of ${points.length} ${points.length === 1 ? "position" : "positions"} on ${name}. The table below lists them.` },
    s("rect", { x: f.pad, y: f.pad, width: inner.w, height: inner.h, class: "plot-frame" }), ...lines, ...marks);
}

export function renderLiveMap(feed) {
  const m = livemap(feed.player);
  if (!m) return missing("Live Map", "This copy has no positions for this character.");
  const notes = [m.youUnplaced ? "Your character's position is not reported." : "",
    m.unplaced.bases ? `${number(m.unplaced.bases)} ${m.unplaced.bases === 1 ? "base has" : "bases have"} no position in this copy.` : "",
    m.unplaced.vehicles ? `${number(m.unplaced.vehicles)} ${m.unplaced.vehicles === 1 ? "vehicle has" : "vehicles have"} no position in this copy.` : ""].filter(Boolean);
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Live Map, last known positions"),
      h("p", { class: "dim" }, "Positions as of the snapshot, in game units, drawn on a plain grid with the Y axis up. This is not a picture of the map and it is not turned to match the in-game map."),
      h("p", { class: "legend" }, h("span", { class: "key you" }, "● You"), h("span", { class: "key base" }, "■ Base"), h("span", { class: "key vehicle" }, "◆ Vehicle")),
      ...notes.map((n) => h("p", { class: "note" }, n)),
      m.maps.length ? null : h("p", { class: "dim" }, "No position can be shown.")),
    ...m.maps.map((g) => h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, g.name),
      plot(g.name, g.points),
      table(`Positions on ${g.name}`, [["Kind"], ["Name"], ["X / Y", true]], g.points.map((p) => [[p.kind], [p.name], [coordinates(p.x, p.y), true]])))));
}
