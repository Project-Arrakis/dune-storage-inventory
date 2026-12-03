// Tau's Skills tab: the skill point figures, the school rail (icon, name, how many are learned), the chosen school's heading, the
// filter row (search, All / Learned / Not learned, Expand all / Collapse all) and the skill list with a type chip, rank pips and the rank.
// Read-only: Tau's pay-for-changes switch, Restore starter skills, the Max and Reset buttons, the Set points box and the clickable rank
// pips are not here. A figure the dataset does not carry is Not reported, never 0 (docs/PORTAL-TAU-PARITY.md, Skills).
// Without a school in the data the rail is the skill types and the page says so.
import { h } from "./dom.js";
import { number, NOT_REPORTED } from "./format.js";
import { skills } from "./character.js";
import { picture } from "./art.js";
import { missing } from "./views.js";

const PIP_MAX = 50; // the dots only repeat the numbers beside them, so a huge or bad number is cut short (never negative: repeat() would throw)
const pips = (k) => {
  if (k.rank === null || !(k.rank >= 0)) return "";
  const have = Math.min(k.rank, PIP_MAX), max = k.maxRank === null || !(k.maxRank >= 0) ? have : Math.min(k.maxRank, PIP_MAX);
  return `${"●".repeat(Math.min(have, max))}${"○".repeat(Math.max(0, max - have))}`;
};
const plural = (n, one, many) => `${number(n)} ${n === 1 ? one : many}`;
// the type chip's colour class: a closed table, the type itself never becomes a class name
const TYPE_CLASS = { ability: "t-ability", technique: "t-technique", passive: "t-passive", "spice effect": "t-spice", attribute: "t-passive", key: "t-key" };
const typeClass = (t) => (Object.hasOwn(TYPE_CLASS, String(t).trim().toLowerCase()) ? TYPE_CLASS[String(t).trim().toLowerCase()] : "t-other");
const learned = (k) => k.rank !== null && k.rank > 0;
const notLearned = (k) => k.rank !== null && k.rank === 0;
const MODES = [["all", "All", () => true], ["learned", "Learned", learned], ["not", "Not learned", notLearned]];

// "5 of 5 learned"; a count that needs ranks says so when ranks are missing
const learnedWords = (g) => (g.known === 0 ? "learned: not reported" : g.known < g.skills.length ? `${number(g.learned)} learned of ${number(g.known)} with a rank` : `${number(g.learned)} learned`);

export function renderSkills(feed) {
  const s = skills(feed.player);
  if (!s) return missing("Skills", "This copy has no skill list for this character.");
  if (!s.groups.length) return missing("Skills", "This copy lists no skills for this character.");
  const stat = (label, v, cls) => h("span", { class: `sk-stat${cls ? ` ${cls}` : ""}` }, h("b", { class: v === null ? "dim" : "" }, v === null ? NOT_REPORTED : number(v)), h("span", null, label));

  // ---- the school rail and the chosen school ---------------------------------------------------------------------------------------------
  const rail = h("div", { class: "sk-tabs", role: "group", "aria-label": "School" });
  const head = h("div", { class: "sk-shead" });
  const status = h("p", { class: "sr", role: "status" });
  const hint = h("p", { class: "note" });
  const count = h("span", { class: "sk-count" });
  const out = h("div", { class: "skill-out" });
  const modeButtons = new Map(), tabs = new Map();
  let group = s.groups[0], mode = "all", query = "", folded = false;

  const matches = (k) => {
    const q = query.trim().toLowerCase();
    return (!q || k.name.toLowerCase().includes(q) || String(k.type).toLowerCase().includes(q)) && MODES.find((m) => m[0] === mode)[2](k);
  };
  const rowOf = (k) => h("li", { class: "sk-row" },
    h("div", { class: "sk-main" }, h("span", { class: "sk-nm" }, k.name), k.type ? h("span", { class: `chip cut sk-chip ${typeClass(k.type)}` }, k.type) : null),
    k.rank === null ? h("span", { class: "sk-ctl dim" }, "Rank not reported")
      : h("span", { class: "sk-ctl", role: "img", "aria-label": k.maxRank === null ? `Rank ${number(k.rank)}` : `Rank ${number(k.rank)} of ${number(k.maxRank)}` },
        h("span", { class: "rankbar", "aria-hidden": "true" }, pips(k)), h("span", { class: `sk-rk${k.maxRank !== null && k.rank === k.maxRank ? " full" : ""}`, "aria-hidden": "true" }, k.maxRank === null ? number(k.rank) : `${number(k.rank)}/${number(k.maxRank)}`)));

  function drawHead() {
    const g = group, pic = g.school ? picture("school", g.school, g.type, { optional: true }) : null;
    head.replaceChildren(pic ? h("span", { class: "sk-pic" }, pic) : null,
      h("div", { class: "sk-stxt" }, h("h3", { class: "heading sk-sname" }, g.type)),
      h("div", { class: "sk-stats" },
        h("span", { class: "sk-stat" }, h("b", { class: g.known === 0 ? "dim" : "" }, g.known === 0 ? NOT_REPORTED : number(g.learned), g.known === 0 ? null : h("small", { class: "dim" }, ` / ${number(g.known)}`)), h("span", null, "Skills learned")),
        stat("Points spent", g.spent)));
  }
  function drawList() {
    const g = group, shown = g.skills.filter(matches), filtered = query.trim() !== "" || mode !== "all";
    for (const [m, [, , test]] of modeButtons) { const n = g.skills.filter((k) => test(k) && (!query.trim() || k.name.toLowerCase().includes(query.trim().toLowerCase()) || String(k.type).toLowerCase().includes(query.trim().toLowerCase()))).length; m.querySelector("em").textContent = String(n); }
    count.textContent = filtered ? `${shown.length} of ${plural(g.skills.length, "skill", "skills")} shown` : plural(g.skills.length, "skill", "skills");
    if (!shown.length) {
      const clear = h("button", { type: "button", class: "btn cut" }, "Clear filter");
      clear.addEventListener("click", () => { query = ""; mode = "all"; search.value = ""; drawFilter(); drawList(); search.focus(); });
      out.replaceChildren(h("div", { class: "empty-filter" }, h("p", { class: "dim" }, `No skills match${query.trim() ? ` “${query.trim()}”` : " this view"}.`), clear));
      return;
    }
    const open = !folded;
    const tog = h("button", { type: "button", class: "sk-tog", "aria-expanded": String(open), "aria-controls": "sk-list" }, h("span", { class: "chev", "aria-hidden": "true" }, "▾"), h("span", null, "Skills"));
    tog.addEventListener("click", () => { folded = open; drawList(); document.querySelector("#panel-skills .sk-tog")?.focus(); });
    const pct = g.points && g.points.max > 0 ? Math.round((100 * g.points.have) / g.points.max) : null;
    const sub = [g.known < g.skills.length ? learnedWords(g) : `${number(g.learned)} of ${number(g.skills.length)} learned`, g.spent === null ? null : `${number(g.spent)} pts spent`, filtered ? `${number(shown.length)} match` : null].filter(Boolean).join(" · ");
    out.replaceChildren(h("article", { class: "sk-card cut" },
      h("div", { class: "sk-chead" }, h("h4", { class: "sk-th" }, tog), h("span", { class: "sk-sub" }, g.known === 0 ? "Learned: not reported" : sub)),
      pct === null ? null : h("progress", { class: "meter", value: pct, max: 100, "aria-label": `${pct} percent of the ranks in ${g.type}` }),
      h("ul", { class: "sk-list", id: "sk-list", hidden: !open }, shown.map(rowOf))));
  }
  function drawFilter() { for (const [b, [k]] of modeButtons) b.setAttribute("aria-pressed", String(k === mode)); }
  function choose(g, byUser) {
    group = g;
    for (const [grp, b] of tabs) b.setAttribute("aria-pressed", String(grp === g));
    hint.textContent = `${plural(g.skills.length, "skill", "skills")}, ${g.known === 0 ? "learned not reported" : `${number(g.learned)} learned`}.${g.known < g.skills.length ? ` ${plural(g.skills.length - g.known, "skill has", "skills have")} no rank in this copy.` : ""}`;
    drawHead(); drawList();
    if (byUser) status.textContent = `${g.type}, ${plural(g.skills.length, "skill", "skills")}, ${learnedWords(g)}`;
  }
  for (const g of s.groups) {
    const pic = g.school ? picture("school", g.school, g.type, { optional: true }) : null;
    const b = h("button", { class: `btn cut sk-tab${pic ? " has-pic" : ""}`, type: "button", "aria-pressed": "false", "aria-label": `${g.type} (${learnedWords(g)})` },
      pic ? h("span", { class: "sk-ic", "aria-hidden": "true" }, pic) : null,
      h("span", { class: "sk-tabtext" }, h("b", null, g.type), h("span", { class: "dim" }, g.known === 0 ? "Not reported" : `${number(g.learned)} learned`)));
    b.addEventListener("click", () => choose(g, true));
    tabs.set(g, b);
    rail.append(b);
  }

  // ---- the filter row -------------------------------------------------------------------------------------------------------------------------
  const search = h("input", { type: "search", class: "find", id: "sk-q", name: "skill-filter", "aria-label": "Filter skills by name or type" });
  // a filter opens the card it found something in, like Tau's; after that the toggle and Collapse all work as pressed
  const opened = () => { if (query.trim() !== "" || mode !== "all") folded = false; };
  search.addEventListener("input", () => { query = search.value; opened(); drawList(); });
  const modes = h("div", { class: "seg", role: "group", "aria-label": "Show" }, MODES.map((m) => {
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": "false" }, `${m[1]} `, h("em", null, "0"));
    b.addEventListener("click", () => { mode = m[0]; opened(); drawFilter(); drawList(); });
    modeButtons.set(b, m);
    return b;
  }));
  const fold = (to) => { folded = to; drawList(); };
  const expand = h("button", { type: "button", class: "btn cut" }, "Expand all"), collapse = h("button", { type: "button", class: "btn cut" }, "Collapse all");
  expand.addEventListener("click", () => fold(false)); collapse.addEventListener("click", () => fold(true));
  drawFilter();
  choose(s.groups[0], false);

  const points = s.earned !== null && s.spent !== null && s.unspent !== null
    ? "The game does not keep spent plus unspent equal to the total (some skills are granted free), so the three numbers are shown as stored and not worked out from each other."
    : "A figure marked Not reported is not in this copy. The ones shown are as stored, and none is worked out from the others.";
  return h("div", { class: "stack" },
    h("section", { class: "panel cut", "aria-labelledby": "sk-points-h" },
      h("h2", { class: "eyebrow rule", id: "sk-points-h" }, "Skill points"),
      h("p", { class: "sk-stats big" }, stat("Earned in total", s.earned), stat("Spent in skills", s.spent), stat("Unspent", s.unspent, "sk-hot")),
      h("p", { class: "note" }, points)),
    h("section", { class: "panel cut", "aria-labelledby": "sk-browser-h" },
      h("h2", { class: "sr", id: "sk-browser-h" }, "Skill browser"),
      rail, head,
      h("div", { class: "sk-filters", role: "search" }, h("label", { class: "find-wrap" }, h("span", { class: "tile-label" }, "Filter skills"), search), modes, h("div", { class: "seg", role: "group", "aria-label": "Groups" }, expand, collapse), count),
      hint, status, out,
      s.unknown ? h("p", { class: "note" }, `${plural(s.unknown, "skill has", "skills have")} no rank in this copy and ${s.unknown === 1 ? "is" : "are"} not counted.`) : null,
      s.bySchool ? null : h("p", { class: "note" }, "This copy does not say which school a skill belongs to, so the skills are grouped by their type. The skill list is also not split into trees, which this copy does not carry.")));
}
