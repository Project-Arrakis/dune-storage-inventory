// The All-characters tabs: Currency and Guilds. Everything is text; nothing here changes anything.
import { h } from "./dom.js";
import { ago, number, stamp, NOT_REPORTED } from "./format.js";
import { currency } from "./currency.js";
import { guilds } from "./guilds.js";

// The one empty state of the panels: a title and the reason in words ("Not reported", never an empty box or a zero).
export const missing = (title, why) => h("section", { class: "panel cut" }, h("h2", { class: "eyebrow" }, title), h("p", { class: "dim" }, why));

export const tile = (label, value, cls) => h("div", { class: `tile cut${cls ? ` ${cls}` : ""}` }, h("span", { class: "tile-label" }, label), h(typeof value === "object" && value ? "div" : "span", { class: "tile-value" }, value));
const amount = (v) => (v === null ? NOT_REPORTED : number(v));

// A table in a scroll region that is a tab stop only while it really scrolls, so it never forces the page sideways on a
// phone and never adds a tab stop on a wide screen. A column or cell is [text, numeric?, extra class?, colspan?].
export function table(caption, head, rows, foot) {
  const cell = (c, i, tag, scopeRow) => h(tag, { scope: scopeRow && i === 0 ? "row" : null, class: [c[1] ? "num" : "", c[2] || ""].join(" ").trim() || null, colspan: c[3] || null }, c[0]);
  const region = h("div", { class: "scroll-x", role: "region", "aria-label": `${caption}, scroll area` },
    h("table", null,
      h("caption", { class: "cap" }, caption),
      h("thead", null, h("tr", null, head.map((c, i) => h("th", { scope: "col", class: [c[1] ? "num" : "", c[2] || ""].join(" ").trim() || null }, c[0])))),
      h("tbody", null, rows.map((cells) => h("tr", null, cells.map((c, i) => cell(c, i, i === 0 ? "th" : "td", true))))),
      foot ? h("tfoot", null, h("tr", null, foot.map((c, i) => cell(c, i, i === 0 ? "th" : "td", true)))) : null));
  const hint = h("p", { class: "note scroll-hint" }, "Scroll sideways for more columns.");
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(() => {
      const scrolls = region.scrollWidth > region.clientWidth;
      if (scrolls) region.setAttribute("tabindex", "0");
      else region.removeAttribute("tabindex");
      hint.classList.toggle("on", scrolls);
    }).observe(region);
  }
  return h("div", null, region, hint);
}

export function renderCurrency(datasets) {
  const c = currency(datasets);
  const servers = c.byServer.length;
  return h("div", { class: "stack" },
    h("section", { class: "panel cut" },
      h("h2", { class: "eyebrow" }, "Currency"),
      h("div", { class: "tiles" },
        tile("Solaris, all servers", amount(c.combined.solaris), "big"),
        tile("Intel, all servers", amount(c.combined.intel), "big")),
      h("p", { class: "note" }, `${number(c.rows.length)} ${c.rows.length === 1 ? "character" : "characters"} on ${number(servers)} ${servers === 1 ? "server" : "servers"}. Solaris and Intel are two different currencies and are never added together.`),
      h("p", { class: "note" }, "Each server is its own economy, so these totals only say how much you hold in all. They mix snapshots taken at different times (see As of), and a character is counted for each currency it reports."),
      h("p", { class: "note" }, "Items are not valued: that needs market prices, and none are used here."),
      c.unreported ? h("p", { class: "note" }, `${c.unreported} ${c.unreported === 1 ? "character has" : "characters have"} no wallet in this copy and ${c.unreported === 1 ? "is" : "are"} left out of the totals.`) : null),
    h("section", { class: "panel cut" },
      table("By character", [["Character"], ["Server", false, "phone-hide"], ["Solaris", true], ["Intel", true], ["As of"]],
        c.rows.map((r) => [[r.character], [r.server, false, "phone-hide"], [amount(r.solaris), true], [amount(r.intel), true], [r.observedAt ? `${stamp(r.observedAt)}, ${ago(r.observedAt)}` : NOT_REPORTED]]),
        [[`All characters, ${servers} ${servers === 1 ? "server" : "servers"}`, false, "", 2], [amount(c.combined.solaris), true], [amount(c.combined.intel), true], ["Mixed times"]])),
    h("section", { class: "panel cut" },
      table("By server", [["Server"], ["Characters", true], ["Solaris", true], ["Intel", true]],
        c.byServer.map((g) => [[g.label], [number(g.characters), true], [amount(g.solaris), true], [amount(g.intel), true]]))),
    c.showPeople ? h("section", { class: "panel cut" },
      table("By person, the same character on several servers", [["Person"], ["Servers"], ["Solaris", true], ["Intel", true]],
        c.byPerson.map((g) => [[g.byName && g.characters > 1 ? `${g.label} (same name on ${g.characters} servers)` : g.label], [g.servers.join(", ")], [amount(g.solaris), true], [amount(g.intel), true]])),
      h("p", { class: "note" }, "A person is the key you wrote in server.json as \"person\"; without one, characters with the same name are taken to be one person. Add \"person\" if two different characters share a name.")) : null);
}

// `single` is the one character's own Guild tab; the All characters view lists every guild of every character.
export function renderGuilds(datasets, single = false) {
  const { cards, unguilded } = guilds(datasets);
  const cardNodes = cards.map((g, i) => {
    const facts = [
      g.total === null ? null : tile("Members", number(g.total)),
      g.online === null ? null : tile("Online at snapshot", number(g.online)),
    ].filter(Boolean);
    return h("article", { class: "panel cut guild", "aria-labelledby": `guild-${i}` },
      h("p", { class: "eyebrow", "aria-hidden": "true" }, g.server),
      h("h2", { class: "heading", id: `guild-${i}` }, g.name, h("span", { class: "sr" }, ` on ${g.server}`)),
      h("div", { class: "tiles" },
        ...facts,
        tile(g.mine.length === 1 ? "Your character" : "Your characters",
          h("ul", { class: "plain flat" }, g.mine.map((m) => h("li", null, `${m.character}${m.role ? ` (${m.role})` : ""}`))), "wide")),
      facts.length ? null : h("p", { class: "note" }, "Member count and online members are not in this copy."),
      g.roles.length
        ? h("div", { role: "group", "aria-label": "Role breakdown" }, h("div", { class: "tiles" }, g.roles.map(([role, n]) => tile(role, number(n)))))
        : h("p", { class: "note" }, "Role breakdown is not available in this copy."),
      g.roster.length ? h("details", { class: "disclosure" },
        h("summary", null, `Member list (${g.roster.length}): names of other players`),
        h("p", { class: "note" }, "These are other real players. The list is closed by default so a screenshot does not show them."),
        table(`Members of ${g.name}`, [["Member"], ["Role"], ["Level", true], ["Status at snapshot"]],
          g.roster.map((m) => [[m.you ? `${m.name} (you)` : m.name], [m.role], [m.level === null ? NOT_REPORTED : number(m.level), true], [m.status]]))) : null,
      !g.roster.length && g.onlineNames.length ? h("details", { class: "disclosure" },
        h("summary", null, `Online at snapshot (${g.onlineNames.length}): names of other players`),
        h("p", { class: "note" }, "These are other real players. The list is closed by default so a screenshot does not show them."),
        h("ul", { class: "plain" }, g.onlineNames.map((n) => h("li", null, n)))) : null);
  });
  return h("div", { class: "stack" },
    cards.length ? cardNodes : single ? missing("Guild", "This character is not in a guild, or this copy has no guild data.")
      : missing("Guilds", "None of your characters is in a guild, or this copy has no guild data."),
    cards.length && unguilded.length ? h("p", { class: "note" }, `Not in a guild: ${unguilded.map((u) => `${u.character} (${u.server})`).join(", ")}.`) : null);
}
