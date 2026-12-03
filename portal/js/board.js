// The Landsraad tab, laid out like Tau's: the Houses banner (decree, who holds the Sysselraad, the seat track), Term and decrees,
// and the board of houses (Show, Find house, Grid or List, a legend) with House intelligence beside it.
// Read-only: nothing here sets a decree, fills a house or changes a contribution. A figure the data does not carry is "Not reported",
// never 0, and where Tau shows something this data cannot give, the row says so instead of making it up (docs/PORTAL.md, item 19).
// Cards are built once; a filter hides them and a pick moves aria-current, so focus and hover are never destroyed.
import { h } from "./dom.js";
import { number, stamp, until, NOT_REPORTED } from "./format.js";
import { picture } from "./art.js";
import { landsraad, isKnown, hasGoal, hasProgress, inFilter, tierRows, scores, FILTERS, PLEDGE_FILTERS, inPledge, sortHouses, groupOf, GROUPS, FACTION_OF, sysselraad, standing, nextTerm } from "./landsraad.js";
import { onGoto, goto } from "./nav.js";
import { houseKey, LINES } from "./reference.js";
import { missing } from "./views.js";

const TONE = { Atreides: "f-ok", Harkonnen: "f-bad" }; // the edge colour of a card pledged to a faction
const pad = (n) => String(n).padStart(2, "0");
const itemText = (t) => `${t.amount !== null ? `${number(t.amount)} × ` : ""}${t.item || "reward"}`;
// Tau lists the top contributors of each faction by name. They are other players, so this page leaves them out on purpose.
const TOP_NOTE = "Top contributors per faction are other players, so this page does not show them.";
const plural = (n, one, many) => `${number(n)} ${n === 1 ? one : many}`;

const meter = (value, max, valueText, labelledby) => h("progress", { class: "meter", value: Math.max(0, Math.min(value, max)), max, "aria-valuetext": valueText, "aria-labelledby": labelledby });

// Tau's one wording for where a house stands: pledged to the faction that took it, or undecided. "Wavering" (progress by both factions)
// needs the split by faction, which the data does not carry, so an open house is only ever Undecided here.
function pledge(x) {
  if (x.winner) return { word: x.winner, line: `Pledged to ${x.winner}`, tone: Object.hasOwn(TONE, x.winner) ? TONE[x.winner] : "f-warn" };
  if (x.completed) return { word: "Unreadable", line: "Favor unreadable", tone: "f-warn" };
  return { word: "Undecided", line: "Undecided", tone: "" };
}
const earnedLine = (x) => (x.tiers.length === 0 ? "No tiers" : x.mine === null ? "Not reported" : `${x.reached}/${x.tiers.length} earned`);

// One sentence per card for a screen reader: the card's own text is split over several small spans.
const cardLabel = (x, selected, win) => {
  const st = pledge(x);
  return `House ${x.name}, number ${pad(x.no)}, ${selected ? "selected, " : ""}${x.line ? `${x.line}, ` : ""}${st.line.toLowerCase()}${win ? ", part of the Sysselraad win" : ""}, ${x.mine === null ? "your tiers are not reported" : x.tiers.length ? `${x.reached} of ${x.tiers.length} tiers earned` : "no tiers"}`;
};

export function renderLandsraad(feed) {
  const l = landsraad(feed.player);
  if (!l) return missing("Landsraad", "This copy has no Landsraad board for this server.");
  const houses = l.houses, byNo = new Map(houses.map((x) => [x.id, x])); // keyed by the house's own index: two houses can show the same number
  const t = l.term, sc = scores(houses), sys = sysselraad(houses);
  const winning = new Set(); // the board numbers of the houses that make up a win (a line of five, or all 13 or more of the winner's houses)
  if (sys.state === "secured") for (const x of houses) if (sys.seats[x.board] === sys.winner) winning.add(x.id);
  const live = document.getElementById("live");
  const say = (text) => { if (!live) return; live.textContent = ""; setTimeout(() => { live.textContent = text; }, 40); };
  const wide = matchMedia("(min-width: 1001px)");
  let filter = "all", layout = "grid", query = "", chosen = null, pledgeF = "any", sort = "position", dir = "asc", group = "none";
  const lineF = new Set(); // the specialization lines chosen in the Filter menu; none chosen shows every house
  const cards = new Map(), rowsByNo = new Map();

  // ---- the Houses banner -------------------------------------------------------------------------------------------------------------
  const decreeBlock = (id, label, info) => h("span", { class: "decree" }, picture("decree", id, label, { optional: true }),
    h("span", { class: "decree-text" }, h("span", { class: "decree-name" }, info ? info.name : label), info && info.effect ? h("span", { class: "decree-effect" }, info.effect) : null));
  const seatsLine = () => {
    // Tau's track: the first faction's seats from the left, the second's from the right, open ones between; the 13th seat is the gold one
    const order = [...Array(sys.counts.a).fill("a"), ...Array(sys.counts.unknown).fill("unknown"), ...Array(sys.counts.open).fill("open"), ...Array(sys.counts.h).fill("h")];
    return h("ol", { class: "seats", role: "img", "aria-label": `The 25 seats of the Landsraad: ${sys.counts.a} Atreides, ${sys.counts.open} open, ${sys.counts.h} Harkonnen${sys.counts.unknown ? `, ${sys.counts.unknown} not readable` : ""}; the 13th seat is gold` }, order.map((o, i) =>
      h("li", { class: `seat ${o}${i === 12 ? " mid" : ""}`, "aria-hidden": "true" })));
  };
  const verdict = () => {
    if (sys.state === "unavailable") return { head: "House count unavailable", tally: "Board not complete", said: `${sys.why}, so no count is shown.` };
    if (sys.state === "secured") return { head: `Sysselraad secured · ${FACTION_OF[sys.winner]}`, tally: `${FACTION_OF[sys.winner]} · by ${sys.how} · ${sys.counts[sys.winner]} to ${sys.counts[sys.winner === "a" ? "h" : "a"]} · ${plural(sys.counts.open, "house", "houses")} open${sys.maybe ? " · may not be final" : ""}`,
      said: `Sysselraad secured by ${FACTION_OF[sys.winner]}, by ${sys.how}.` };
    if (sys.state === "contested") return { head: "Sysselraad contested", tally: standing(sys.counts), said: "Sysselraad contested: no faction holds a line of five or 13 houses." };
    return { head: "Sysselraad undecidable", tally: sys.why, said: `Sysselraad undecidable: ${sys.why.toLowerCase()}.` };
  };
  const v = verdict();
  const faction = (f, name) => h("div", { class: `fac ${TONE[name]}`, role: "group", "aria-label": `House ${name}: ${plural(sc[f], "house", "houses")}${sys.state === "unavailable" ? " readable; the board is not complete" : ""}` },
    h("span", { class: "eyebrow", "aria-hidden": "true" }, `House ${name}`), h("b", { "aria-hidden": "true" }, number(sc[f])), h("span", { "aria-hidden": "true" }, sys.state === "unavailable" ? "Houses readable" : sc[f] === 1 ? "House" : "Houses"));
  const extra = [sc.others.length ? `${number(sc.others.reduce((s, [, n]) => s + n, 0))} taken by another faction (${sc.others.map(([f, n]) => `${f} ${number(n)}`).join(", ")})` : "",
    sc.doneOnly ? `${number(sc.doneOnly)} completed, winner not reported` : ""].filter(Boolean);
  const banner = h("section", { class: "panel cut houses-panel", "aria-labelledby": "houses-h" },
    h("h2", { class: "eyebrow rule", id: "houses-h" }, "Houses ", h("span", { class: "cnt" }, plural(houses.length, "house", "houses"))),
    h("div", { class: "imperial cut" },
      faction("atreides", "Atreides"),
      h("div", { class: "imperial-mid" },
        h("p", { class: "eyebrow" }, "Active decree"),
        t.active ? decreeBlock(t.activeId, t.active, t.activeInfo) : h("p", { class: "dim" }, NOT_REPORTED),
        h("p", { class: "held" }, h("span", { class: "eyebrow" }, "Held by"), " ", t.reigning ? `House ${t.reigning}` : NOT_REPORTED),
        sys.state === "unavailable" ? null : seatsLine(),
        h("p", { class: "verdict", role: "status" }, v.head),
        h("p", { class: "tally" }, v.tally)),
      faction("harkonnen", "Harkonnen")),
    extra.length ? h("p", { class: "note" }, `Also: ${extra.join("; ")}.`) : null,
    h("p", { class: "note" }, sys.state === "unavailable"
      ? `${sys.why}. A win is only worked out from a complete board. ${TOP_NOTE}`
      : `This data does not record the vote; the game works the winner out from the houses (a line of five, or 13 or more of the 25). ${TOP_NOTE}`));

  // ---- Term and decrees ----------------------------------------------------------------------------------------------------------------
  const when = (iso) => (iso && Number.isFinite(Date.parse(iso)) ? stamp(iso) : NOT_REPORTED);
  const ends = t.endsAt && Number.isFinite(Date.parse(t.endsAt)) ? until(t.endsAt).replace(/^in /, "").replace(/^ended$/, "Ended") : NOT_REPORTED;
  const nt = nextTerm(t);
  const termTile = (label, ...body) => h("div", { class: "tile cut" }, h("span", { class: "tile-label" }, label), h("div", { class: "tile-value" }, ...body));
  // On a phone Tau puts this panel after the board and folds it to one line (Term, reigning faction, decree) with a Show button; here too.
  const narrow = matchMedia("(max-width: 700px)");
  const oneLine = `Term ${t.number || NOT_REPORTED} · ${t.reigning || NOT_REPORTED}${t.active ? ` · ${t.activeInfo ? t.activeInfo.name : t.active}` : ""}`;
  const termToggle = h("button", { type: "button", class: "btn cut term-toggle", "aria-expanded": "false", "aria-controls": "term-body" }, "Show");
  const termSum = h("p", { class: "note term-sum" }, oneLine);
  const termPanel = h("section", { class: "panel cut term-panel", "aria-labelledby": "term-h" },
    h("div", { class: "term-head" }, h("div", null, h("p", { class: "eyebrow" }, "The reigning court"), h("h2", { class: "heading", id: "term-h" }, "Term and decrees")), termToggle),
    termSum,
    h("div", { class: "term-body", id: "term-body" },
    h("p", { class: "note" }, `Term ${t.number || NOT_REPORTED} · started ${when(t.startsAt)} · ends ${when(t.endsAt)} (your time)`),
    h("div", { class: "tiles term-tiles" },
      termTile("Ends in", h("span", { class: "big-num" }, ends)),
      termTile("Reigning faction", t.reigning || NOT_REPORTED),
      termTile("Active decree", t.active ? decreeBlock(t.activeId, t.active, t.activeInfo) : NOT_REPORTED),
      termTile("Next term's decree", nt.kind === "decree" ? decreeBlock(nt.id, nt.label, nt.info) : nt.text)),
    h("p", { class: "row-quiet" }, h("b", null, "Decree pool"), " ", h("span", { class: "dim" }, "Not in this copy: the data carries only the active and the elected decree.")),
    h("p", { class: "row-quiet" }, h("b", null, "Earlier terms"), " ", h("span", { class: "dim" }, "Not in this copy: the data holds the current term only."))));
  const termBody = termPanel.querySelector(".term-body");
  const foldTerm = (shut) => { termBody.hidden = shut; termSum.hidden = !shut; termToggle.setAttribute("aria-expanded", String(!shut)); termToggle.textContent = shut ? "Show" : "Hide"; };
  termToggle.addEventListener("click", () => foldTerm(!termBody.hidden));
  foldTerm(narrow.matches);
  const unfold = () => { if (!termPanel.isConnected) narrow.removeEventListener("change", unfold); else foldTerm(narrow.matches); };
  narrow.addEventListener("change", unfold);

  // ---- the board ----------------------------------------------------------------------------------------------------------------------
  const tierBoxes = (x) => {
    const { rows } = tierRows(x);
    return rows.map(({ tier, state }, i) => h("li", { class: `tb ${state}`, "aria-label": `Tier ${i + 1}, needs ${number(tier.threshold)}: ${state === "done" ? "earned" : state === "next" ? "next, not earned" : state === "locked" ? "not earned" : "not known"}` },
      h("span", { "aria-hidden": "true" }, state === "done" ? "✓" : state === "unknown" ? "?" : String(i + 1))));
  };

  const card = (x) => {
    const st = pledge(x), win = winning.has(x.id);
    const b = h("button", { type: "button", class: `house cut ${st.tone}${win ? " win" : ""}`, "data-house": x.id, "aria-label": cardLabel(x, false, win) },
      h("span", { class: "house-no" }, h("span", null, pad(x.no)), h("span", { class: "marks" }, h("span", { class: "selmark" }, "✓ Selected"))),
      x.line ? h("span", { class: "lane-mark" }, picture("specialization", x.line, x.line, { optional: true })) : null,
      picture("house", x.name, x.name, { text: pad(x.no) }),
      h("span", { class: "house-name" }, "House ", x.name),
      x.line ? h("span", { class: "house-line" }, x.line) : null,
      h("span", { class: "house-state" }, st.line),
      x.tiers.length ? h("ul", { class: "tier-boxes", "aria-hidden": "true" }, tierBoxes(x)) : null,
      h("span", { class: "house-earned" }, earnedLine(x)));
    b.addEventListener("click", () => select(x.id));
    const li = h("li", null, b);
    cards.set(x.id, { li, b });
    return li;
  };

  // The same houses as a table, for the List view: the house is a button that does what its card does.
  // Tau's columns: Square, House, Pledged to, Specialization, Your progress, Tiers, Next tier. Its Location and Not collected columns, and the
  // Choose and Actions ones, are not here: no place or collected-state in this data, and nothing on this page writes.
  const nextWords = (x) => (x.mine === null ? NOT_REPORTED : x.tiers.length === 0 ? "No tiers" : x.state === "Top tier" ? "Top tier earned" : x.winner ? "House taken" : x.next ? `${number(x.next.threshold)} · ${number(x.next.threshold - x.mine)} more` : "None");
  const listRow = (x) => {
    const st = pledge(x);
    const b = h("button", { type: "button", class: "linkish", "data-house": x.id }, `House ${x.name}`);
    b.addEventListener("click", () => select(x.id));
    const tr = h("tr", { "data-house": x.id }, h("td", { class: "num" }, pad(x.no)), h("th", { scope: "row" }, b),
      h("td", null, h("span", { class: `chip cut ${st.tone === "f-ok" ? "ok" : st.tone === "f-bad" ? "bad" : st.tone ? "warn" : ""}`.trim() }, st.word)),
      h("td", { class: "phone-hide" }, x.line ? h("span", { class: "lane-cell" }, picture("specialization", x.line, x.line, { optional: true }), x.line) : h("span", { class: "dim" }, NOT_REPORTED)),
      h("td", { class: "phone-hide" }, x.state === null ? h("span", { class: "dim" }, NOT_REPORTED) : x.state),
      h("td", { class: "num" }, x.mine === null ? h("span", { class: "dim" }, NOT_REPORTED) : x.tiers.length ? `${x.reached} of ${x.tiers.length}` : "No tiers"),
      h("td", { class: "num phone-hide" }, x.mine === null ? h("span", { class: "dim" }, NOT_REPORTED) : nextWords(x)));
    rowsByNo.set(x.id, tr);
    return tr;
  };

  // The detail of one house (House intelligence); `p` makes the ids unique when it is drawn in the panel and in the phone dialog.
  const detail = (x, p) => {
    const st = pledge(x), { next, rows } = tierRows(x);
    const met = isKnown(x) ? rows.filter((r) => r.state === "done").length : null;
    const words = { done: "Earned", next: "Next tier", locked: "Not earned", unknown: "Not known" };
    return h("div", { class: "detail-body" },
      h("div", { class: "detail-head" }, picture("house", x.name, x.name, { text: pad(x.no) }),
        h("div", null, h("p", { class: "eyebrow" }, `House ${pad(x.no)}`), h("h2", { class: "heading", id: `${p}-h`, tabindex: "-1" }, "House ", x.name))),
      h("p", { class: "state-line" }, h("strong", { class: `chip cut ${x.winner ? (x.winner === "Atreides" ? "ok" : x.winner === "Harkonnen" ? "bad" : "warn") : x.completed ? "warn" : ""}`.trim() }, st.line),
        x.line ? h("span", { class: "dim" }, "Raises ", h("button", { type: "button", class: "linkish", "data-go": "specializations" }, x.line)) : null),
      x.line ? h("p", { class: "note" }, "The line is a reference mapping from a public community tracker; the data holds no link between a house and a line.") : null,
      hasGoal(x) ? h("div", null,
        h("div", { class: "bar-label" }, h("span", { id: `${p}-pl` }, "Server progress"), h("span", null, x.progress === null ? NOT_REPORTED : `${number(x.progress)} of ${number(x.goal)}`)),
        x.progress === null ? null : meter(x.progress, x.goal, `${number(x.progress)} of ${number(x.goal)}`, `${p}-pl`),
        h("p", { class: "note" }, "Everyone's contributions combined. This page cannot split it by faction."))
        : h("p", { class: "dim" }, "Goal not reported for this house."),
      h("dl", { class: "rows" },
        h("div", null, h("dt", null, "Your contribution"), h("dd", null, isKnown(x) ? number(x.mine) : NOT_REPORTED)),
        h("div", null, h("dt", null, "Tiers earned"), h("dd", null, met === null ? NOT_REPORTED : `${met} of ${x.tiers.length}`)),
        next ? h("div", null, h("dt", null, "Next"), h("dd", null, `${itemText(next)} at ${number(next.threshold)} (${number(next.threshold - x.mine)} more needed)`)) : null),
      h("h3", { class: "eyebrow", id: `${p}-t` }, "Reward tiers"),
      rows.length ? h("ol", { class: "tiers", "aria-labelledby": `${p}-t` }, rows.map(({ tier, state }) =>
        h("li", { "data-s": state }, h("span", { class: "mark", "aria-hidden": "true" }, state === "done" ? "✓" : state === "next" ? "›" : "·"),
          h("span", null, `At ${number(tier.threshold)}: ${itemText(tier)}`), h("span", { class: "when" }, words[state]))))
        : h("p", { class: "dim" }, "No reward tiers reported for this house."),
      h("p", { class: "note" }, "Earned is worked out by this page from your number and each threshold. Pledged is a faction, earned is your tier; this page cannot see whether a reward was collected."));
  };

  const slot = h("section", { class: "panel cut detail", "aria-label": "House intelligence", id: "board-detail" });
  const dialogBody = h("div", { class: "dialog-body" });
  const closeBtn = h("button", { type: "button", class: "btn cut" }, "Close");
  const dialog = h("dialog", { "aria-labelledby": "board-dialog-title" },
    h("div", { class: "dialog-bar" }, h("h2", { class: "eyebrow", id: "board-dialog-title" }, "House intelligence"), closeBtn), dialogBody);
  let opener = null; // the card that opened the dialog: focus goes back to it whatever the browser does by itself
  closeBtn.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { if (opener && opener.isConnected) opener.focus(); opener = null; });
  const widen = () => { if (!dialog.isConnected) wide.removeEventListener("change", widen); else if (wide.matches && dialog.open) dialog.close(); };
  wide.addEventListener("change", widen);

  // a line link inside a detail opens that line on the Specializations tab (a move between tabs, nothing is written)
  const wire = (root) => { for (const b of root.querySelectorAll("[data-go]")) b.addEventListener("click", () => { if (dialog.open) dialog.close(); goto("specializations", byNo.get(chosen)?.line); }); };

  function select(no, quiet = false) {
    chosen = no;
    for (const [n, c] of cards) {
      const on = n === no;
      if (on) c.b.setAttribute("aria-current", "true"); else c.b.removeAttribute("aria-current");
      c.b.setAttribute("aria-label", cardLabel(byNo.get(n), on, winning.has(n))); // the visible "Selected" is part of the name (WCAG 2.5.3)
    }
    for (const [n, tr] of rowsByNo) { const rb = tr.querySelector("button"); if (n === no) { tr.setAttribute("aria-current", "true"); rb.setAttribute("aria-current", "true"); } else { tr.removeAttribute("aria-current"); rb.removeAttribute("aria-current"); } }
    goDetail.hidden = no === null || !wide.matches;
    const x = no === null ? null : byNo.get(no);
    slot.replaceChildren(h("p", { class: "eyebrow" }, "House intelligence"), x ? detail(x, "d") : h("p", { class: "empty-pick" }, "Choose a House on the board to see its tiers and progress."));
    wire(slot);
    if (!x) { if (!quiet) say("Selection cleared"); return; }
    if (wide.matches) { say(`Details for ${x.name} are shown beside the board`); return; }
    dialogBody.replaceChildren(detail(x, "m"));
    wire(dialogBody);
    dialog.setAttribute("aria-labelledby", "board-dialog-title m-h"); // "House intelligence" and the house's name
    opener = (layout === "grid" ? cards.get(no).b : rowsByNo.get(no).querySelector("button"));
    dialog.showModal();
  }

  const goDetail = h("button", { type: "button", class: "btn cut quiet", hidden: true }, "Go to house intelligence");
  goDetail.addEventListener("click", () => { const heading = slot.querySelector("[tabindex='-1']"); if (heading) heading.focus(); });
  const count = h("span", { class: "shown", role: "status" }), unknownNote = h("p", { class: "note" }), empty = h("div", { class: "empty-filter", hidden: true });
  const filterButtons = new Map();
  const unknownCount = houses.filter((x) => !isKnown(x)).length;
  const list = h("ul", { class: "houses", "aria-label": "Houses" }, houses.map(card));
  const listBody = h("tbody", null, houses.map(listRow));
  // the sortable headers: a button in the header cell sets aria-sort; a second press on the same column reverses it
  const sortHeads = new Map();
  const COLS = [["position", "Square", "num"], ["house", "House"], ["status", "Pledged to"], [null, "Specialization", "phone-hide"], ["state", "Your progress", "phone-hide"], ["tiers", "Tiers", "num"], ["next", "Next tier", "num phone-hide"]];
  const headCell = ([k, text, cls]) => {
    if (!k) return h("th", { scope: "col", class: cls || "" }, text);
    const b = h("button", { type: "button", class: "sort-btn" }, text, h("span", { class: "sort-arrow", "aria-hidden": "true" }));
    const th = h("th", { scope: "col", class: cls || "", "aria-sort": "none" }, b);
    b.addEventListener("click", () => { if (sort === k) dir = dir === "asc" ? "desc" : "asc"; else { sort = k; dir = "asc"; } place(); show(true); say(`Sorted by ${text}, ${dir === "asc" ? "ascending" : "descending"}`); });
    sortHeads.set(k, th);
    return th;
  };
  const listWrap = h("div", { class: "scroll-x", role: "region", tabindex: "0", "aria-label": "Houses as a list, scroll area", hidden: true },
    h("table", null, h("caption", { class: "cap" }, "Houses"), h("thead", null, h("tr", null, COLS.map(headCell))), listBody));
  const groupRows = new Map(); // one heading row per specialization line, built once, re-counted by show()
  const groupRow = (g) => {
    if (!groupRows.has(g)) {
      const cell = h("td", { colspan: String(COLS.length) }); // a plain cell: it names a run of rows, which a header scope cannot say
      groupRows.set(g, { tr: h("tr", { class: "group-row" }, cell), cell });
    }
    return groupRows.get(g);
  };
  // Put the rows in the chosen order, with a heading row before each specialization when the list is grouped. Only the order of the
  // existing rows changes, so a focused or chosen row keeps its state.
  function place() {
    for (const [k, th] of sortHeads) th.setAttribute("aria-sort", k === sort ? (dir === "asc" ? "ascending" : "descending") : "none");
    for (const [k, th] of sortHeads) th.querySelector(".sort-arrow").textContent = k === sort ? (dir === "asc" ? "▲" : "▼") : "";
    const out = [];
    let last = null;
    for (const x of sortHouses(houses, { sort, dir, group })) {
      const g = groupOf(x, group);
      if (group !== "none" && g !== last) { out.push(groupRow(g).tr); last = g; }
      out.push(rowsByNo.get(x.id));
    }
    listBody.replaceChildren(...out);
  }

  function show(quiet = false) {
    const q = query.trim().toLowerCase();
    let n = 0;
    for (const x of houses) {
      const ok = inFilter(x, filter) && inPledge(x, pledgeF) && (!lineF.size || lineF.has(x.line)) && (!q || x.name.toLowerCase().includes(q));
      cards.get(x.id).li.hidden = !ok; rowsByNo.get(x.id).hidden = !ok;
      if (ok) n++;
    }
    if (group !== "none") {
      const per = new Map();
      for (const x of houses) if (!rowsByNo.get(x.id).hidden) per.set(groupOf(x, group), (per.get(groupOf(x, group)) || 0) + 1);
      for (const [g, { tr, cell }] of groupRows) { const c = per.get(g) || 0; tr.hidden = c === 0; cell.textContent = `${g || "No specialization"} · ${c}`; }
    }
    for (const [k, b] of groupButtons) b.setAttribute("aria-pressed", String(k === group));
    groupBlock.hidden = layout !== "list";
    for (const [f, b] of filterButtons) b.setAttribute("aria-pressed", String(f === filter));
    for (const [f, b] of pledgeButtons) b.setAttribute("aria-pressed", String(f === pledgeF));
    lineAll.setAttribute("aria-pressed", String(lineF.size === 0));
    for (const [ln, b] of lineButtons) b.setAttribute("aria-pressed", String(lineF.has(ln)));
    const active = (pledgeF !== "any" ? 1 : 0) + lineF.size;
    filterCount.textContent = active ? ` (${active})` : "";
    clearFilters.hidden = active === 0;
    list.hidden = layout !== "grid"; listWrap.hidden = layout !== "list";
    for (const [k, b] of layoutButtons) b.setAttribute("aria-pressed", String(k === layout));
    count.textContent = `${n} / ${houses.length} shown`;
    unknownNote.textContent = unknownCount ? `${unknownCount} ${unknownCount === 1 ? "house has" : "houses have"} no contribution figure in this copy, so ${unknownCount === 1 ? "it is" : "they are"} only in All.` : "";
    empty.hidden = n > 0;
    empty.replaceChildren();
    if (!n) {
      const all = h("button", { type: "button", class: "btn cut" }, "Show all houses");
      all.addEventListener("click", () => { filter = "all"; pledgeF = "any"; lineF.clear(); query = ""; search.value = ""; show(); filterButtons.get("all").focus(); });
      empty.append(h("p", { class: "dim" }, q ? "No house matches that name." : "No house is in this group."), all);
    }
    if (chosen !== null && cards.get(chosen).li.hidden) { select(null); say(`The chosen house is hidden by this filter. ${n} of ${houses.length} houses shown`); return; }
    if (!quiet) say(`${n} of ${houses.length} houses shown`);
  }

  const filterButton = ([f, text]) => {
    const off = f !== "all" && !l.known;
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": "false", disabled: off, title: off ? "Needs your contribution figure, which this copy does not carry." : null }, text);
    b.addEventListener("click", () => { filter = f; show(); });
    filterButtons.set(f, b);
    return b;
  };
  // Tau's Filter menu: House (All, Undecided, Pledged) and Specialization (one or more lines). A choice shows fewer houses; it changes nothing in the game.
  const pledgeButtons = new Map(), lineButtons = new Map();
  const filterCount = h("span");
  const pledgeSeg = h("div", { class: "seg", role: "group", "aria-label": "House" }, PLEDGE_FILTERS.map(([k, text]) => {
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": "false" }, text);
    b.addEventListener("click", () => { pledgeF = k; show(); });
    pledgeButtons.set(k, b);
    return b;
  }));
  const lineAll = h("button", { type: "button", class: "btn cut", "aria-pressed": "true" }, "All");
  lineAll.addEventListener("click", () => { lineF.clear(); show(); });
  const lineSeg = h("div", { class: "seg", role: "group", "aria-label": "Specialization" }, lineAll, LINES.map((ln) => {
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": "false" }, ln);
    b.addEventListener("click", () => { if (lineF.has(ln)) lineF.delete(ln); else lineF.add(ln); show(); });
    lineButtons.set(ln, b);
    return b;
  }));
  const groupButtons = new Map();
  const groupSeg = h("div", { class: "seg", role: "group", "aria-label": "Group" }, GROUPS.map(([k, text]) => {
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": "false" }, text);
    b.addEventListener("click", () => { group = k; place(); show(true); say(k === "none" ? "Not grouped" : "Grouped by specialization"); });
    groupButtons.set(k, b);
    return b;
  }));
  // Tau groups the List by region or by specialization. There is no region in this data, so only the specialization is offered.
  const groupBlock = h("div", { hidden: true }, h("p", { class: "tile-label" }, "Group (List view)"), groupSeg,
    h("p", { class: "note" }, "Grouping by region needs a map position for each house, which this data does not carry."));
  const clearFilters = h("button", { type: "button", class: "btn cut quiet", hidden: true }, "Clear filters");
  clearFilters.addEventListener("click", () => { pledgeF = "any"; lineF.clear(); show(); });
  const filterMenu = h("details", { class: "filter-menu" },
    h("summary", { class: "btn cut" }, "Filter", filterCount),
    h("div", { class: "filter-body" }, h("p", { class: "tile-label" }, "House"), pledgeSeg, h("p", { class: "tile-label" }, "Specialization"), lineSeg,
      h("p", { class: "note" }, "A house is in a line by a reference mapping from a public community tracker; the data holds no link between a house and a line."), groupBlock, clearFilters));
  const layoutButtons = new Map();
  const layoutButton = (k, text) => {
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": "false" }, text);
    b.addEventListener("click", () => { layout = k; show(true); say(`${text} view`); });
    layoutButtons.set(k, b);
    return b;
  };
  const search = h("input", { type: "search", class: "find", "aria-label": "Find house", name: "find-house" });
  search.addEventListener("input", () => { query = search.value; show(true); });

  const standingLine = l.known ? h("p", { class: "board-counts" }, `${number(l.top)} top tier · ${number(l.inProgress)} in progress · ${number(l.notStarted)} not started`) : null;
  const legend = h("p", { class: "key-row" },
    h("span", null, h("span", { class: "sw f-ok" }), "Pledged to Atreides"), h("span", null, h("span", { class: "sw f-bad" }), "Pledged to Harkonnen"), h("span", null, h("span", { class: "sw none" }), "Undecided"),
    winning.size ? h("span", null, h("span", { class: "sw win" }), "Winning houses · Sysselraad secured") : null);

  const board = h("section", { class: "panel cut", "aria-labelledby": "board-h" },
    h("div", { class: "board-head" },
      h("div", null, h("p", { class: "eyebrow" }, "The great houses"), h("h2", { class: "heading", id: "board-h" }, "The Landsraad"), h("p", { class: "note term-line" }, `Term ${t.number || NOT_REPORTED}`), standingLine),
      h("div", { class: "seg", role: "group", "aria-label": "Layout" }, layoutButton("grid", "Grid"), layoutButton("list", "List"))),
    h("div", { class: "controls" },
      h("div", { class: "seg", role: "group", "aria-label": "Show houses" }, h("span", { class: "seg-label" }, "Show"), FILTERS.map(filterButton)),
      filterMenu,
      h("label", { class: "find-wrap" }, h("span", { class: "tile-label" }, "Find house"), search),
      count),
    unknownNote, goDetail,
    l.known ? null : h("p", { class: "note" }, "This server's console shows the Landsraad board for the whole world but has no way to say what your character contributed, so your tiers are not shown."),
    legend, list, listWrap, empty,
    h("p", { class: "note" }, "Pledged is the faction that took the house. Earned tiers are your own, worked out from your contribution. A house without a picture shows its board number. Wavering (progress by both factions) and which tiers were collected are not in this data."));

  // Imperial victory analysis: the same reading as the banner's plaque, in Tau's rail above House intelligence, with the lines still possible.
  const victory = h("section", { class: "panel cut victory", "aria-label": "Imperial victory analysis" },
    h("p", { class: "eyebrow" }, "Imperial victory analysis"),
    h("p", { class: "vtag" }, v.head),
    h("p", { class: "vhead" }, v.tally),
    sys.state === "unavailable" || sys.state === "secured" ? null : h("p", { class: "note" }, sys.lines && sys.lines.exact ? `Lines of five still possible: Atreides ${sys.lines.a} · Harkonnen ${sys.lines.h}` : `Lines of five still possible: ${NOT_REPORTED}`),
    sys.state === "unavailable" ? h("p", { class: "note" }, `Houses read: ${number(houses.length)}`) : null);
  const view = h("div", { class: "stack lsr" }, banner, termPanel, h("div", { class: "board-layout" }, board, h("div", { class: "board-side" }, victory, slot)), dialog);
  // a link from the Specializations tab: the houses of one line are the ones shown, the first of them chosen
  onGoto("landsraad", (name) => {
    const x = houses.find((y) => houseKey(y.name) === houseKey(name));
    if (!x) return;
    filter = "all"; pledgeF = "any"; lineF.clear(); query = ""; search.value = ""; show(true);
    select(x.id, true);
    if (!dialog.open) { const b = cards.get(x.id).b; b.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); b.focus({ preventScroll: true }); }
  });
  select(null, true);
  place();
  show(true);
  return view;
}
