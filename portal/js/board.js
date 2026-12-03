// The Landsraad tab: the term, the two factions' scores and the board of houses with a detail for the chosen house.
// Cards are built once; a filter hides them and a pick moves aria-current, so focus and hover are never destroyed.
// Everything shown comes from the fields the dataset already carries (see landsraad.js); a figure the source does not report
// is "Not reported", never 0. A house picture is a fixed file chosen by the house's name from a closed table (art.js).
import { h } from "./dom.js";
import { number, stamp, until, NOT_REPORTED } from "./format.js";
import { picture } from "./art.js";
import { landsraad, houseStatus, isKnown, gave, hasGoal, hasProgress, inFilter, countIn, tierRows, scores } from "./landsraad.js";
import { missing } from "./views.js";

const TONE = { Atreides: "f-ok", Harkonnen: "f-bad" }; // the edge colour of a card taken by a faction (any other faction is f-warn)
const CHIP = { Atreides: "ok", Harkonnen: "bad" };
const pad = (n) => String(n).padStart(2, "0");
const itemText = (t) => `${t.amount !== null ? `${number(t.amount)} × ` : ""}${t.item || "reward"}`;

const meter = (value, max, valueText, labelledby) => h("progress", { class: "meter", value: Math.max(0, Math.min(value, max)), max, "aria-valuetext": valueText, "aria-labelledby": labelledby });

// One sentence per card for a screen reader: the card's own text is split over several small spans.
const cardLabel = (x, selected) => {
  const st = houseStatus(x);
  const mine = isKnown(x) ? `you gave ${number(x.mine)}` : "your contribution is not reported";
  return `House ${pad(x.no)}, ${x.name}, ${selected ? "selected, " : ""}${st.long.toLowerCase()}${x.special ? ", Sysselraad" : ""}, ${hasProgress(x) ? `${number(x.progress)} of ${number(x.goal)}, ` : ""}${mine}`;
};

export function renderLandsraad(feed) {
  const l = landsraad(feed.player);
  if (!l) return missing("Landsraad", "This copy has no Landsraad board for this server.");
  const houses = l.houses, byNo = new Map(houses.map((x) => [x.no, x]));
  const t = l.term;
  const live = document.getElementById("live");
  const say = (text) => { if (!live) return; live.textContent = ""; setTimeout(() => { live.textContent = text; }, 40); };
  const wide = matchMedia("(min-width: 1001px)");
  let filter = "all", chosen = null;
  const cards = new Map();

  const card = (x) => {
    const st = houseStatus(x);
    const b = h("button", { type: "button", class: `house cut ${x.winner ? (TONE[x.winner] || "f-warn") : ""} ${x.special ? "sys" : ""}`.trim(), "data-house": x.no, "aria-label": cardLabel(x, false) },
      h("span", { class: "house-no" }, h("span", null, pad(x.no)),
        x.special ? h("span", { class: "sysmark" }, "Sysselraad") : null, h("span", { class: "selmark" }, "✓ Selected")),
      picture("house", x.name, x.name, { text: pad(x.no) }),
      h("span", { class: "house-name" }, x.name),
      h("span", { class: "house-state" }, st.word),
      x.winner || x.completed || !hasProgress(x) ? h("span", { class: "meter-gap" }) : meter(x.progress, x.goal, `${number(x.progress)} of ${number(x.goal)}`, null),
      h("span", { class: `house-mine${gave(x) ? " gave" : ""}` }, gave(x) ? `You gave ${number(x.mine)}` : ""));
    b.addEventListener("click", () => select(x.no));
    const li = h("li", null, b);
    cards.set(x.no, { li, b });
    return li;
  };

  // The detail of one house; `p` makes the ids unique when it is drawn in the panel and in the phone dialog.
  const detail = (x, p) => {
    const st = houseStatus(x), { next, rows } = tierRows(x);
    const tone = x.winner ? (CHIP[x.winner] || "warn") : x.completed ? "warn" : "";
    const words = { done: "Threshold met", next: "Next threshold", locked: "Not met", unknown: "Not known" };
    const met = isKnown(x) ? rows.filter((r) => r.state === "done").length : null;
    return h("div", { class: "detail-body" },
      h("div", { class: "detail-head" }, picture("house", x.name, x.name, { text: pad(x.no) }),
        h("div", null, h("p", { class: "eyebrow" }, `House ${pad(x.no)}${x.special ? " · Sysselraad" : ""}`), h("h2", { class: "heading", id: `${p}-h`, tabindex: "-1" }, x.name))),
      h("p", { class: "state-line" }, h("strong", { class: `chip cut ${tone}`.trim() }, st.long)),
      hasGoal(x) ? h("div", null,
        h("div", { class: "bar-label" }, h("span", { id: `${p}-pl` }, "Server progress"), h("span", null, x.progress === null ? NOT_REPORTED : `${number(x.progress)} of ${number(x.goal)}`)),
        x.progress === null ? null : meter(x.progress, x.goal, `${number(x.progress)} of ${number(x.goal)}`, `${p}-pl`),
        h("p", { class: "note" }, "Everyone's contributions combined. This page cannot split it by faction."))
        : h("p", { class: "dim" }, "Goal not reported for this house."),
      h("dl", { class: "rows" },
        h("div", null, h("dt", null, "Your contribution"), h("dd", null, isKnown(x) ? number(x.mine) : NOT_REPORTED)),
        h("div", null, h("dt", null, "Thresholds met"), h("dd", null, met === null ? NOT_REPORTED : `${met} of ${x.tiers.length}`)),
        next ? h("div", null, h("dt", null, "Next"), h("dd", null, `${itemText(next)} at ${number(next.threshold)} (${number(next.threshold - x.mine)} more needed)`)) : null),
      h("h3", { class: "eyebrow", id: `${p}-t` }, "Reward tiers"),
      rows.length ? h("ol", { class: "tiers", "aria-labelledby": `${p}-t` }, rows.map(({ tier, state }) =>
        h("li", { "data-s": state }, h("span", { class: "mark", "aria-hidden": "true" }, state === "done" ? "✓" : state === "next" ? "›" : "·"),
          h("span", null, `At ${number(tier.threshold)}: ${itemText(tier)}`), h("span", { class: "when" }, words[state]))))
        : h("p", { class: "dim" }, "No reward tiers reported for this house."),
      h("p", { class: "note" }, "Worked out by this page from your number and each threshold. Rewards are paid in the game; this page cannot see whether one was collected."));
  };

  const slot = h("section", { class: "panel cut detail", "aria-label": "House detail", id: "board-detail" });
  const dialogBody = h("div", { class: "dialog-body" });
  const closeBtn = h("button", { type: "button", class: "btn cut" }, "Close");
  const dialog = h("dialog", { "aria-labelledby": "board-dialog-title" },
    h("div", { class: "dialog-bar" }, h("h2", { class: "eyebrow", id: "board-dialog-title" }, "House detail"), closeBtn), dialogBody);
  let opener = null; // the card that opened the dialog: focus goes back to it whatever the browser does by itself
  closeBtn.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { if (opener && opener.isConnected) opener.focus(); opener = null; });
  const widen = () => { if (!dialog.isConnected) wide.removeEventListener("change", widen); else if (wide.matches && dialog.open) dialog.close(); };
  wide.addEventListener("change", widen);

  function select(no, quiet = false) {
    chosen = no;
    for (const [n, c] of cards) {
      const on = n === no;
      if (on) c.b.setAttribute("aria-current", "true"); else c.b.removeAttribute("aria-current");
      c.b.setAttribute("aria-label", cardLabel(byNo.get(n), on)); // the visible "Selected" is part of the name (WCAG 2.5.3)
    }
    goDetail.hidden = no === null || !wide.matches;
    const x = no === null ? null : byNo.get(no);
    slot.replaceChildren(x ? detail(x, "d") : h("div", { class: "detail-body" }, h("p", { class: "eyebrow" }, "House detail"),
      h("p", { class: "empty-pick" }, "Choose a house to see its progress, your contribution and its reward tiers.")));
    if (!x) { if (!quiet) say("Selection cleared"); return; }
    if (wide.matches) { say(`Details for ${x.name} are shown beside the board`); return; }
    dialogBody.replaceChildren(detail(x, "m"));
    dialog.setAttribute("aria-labelledby", "board-dialog-title m-h"); // "House detail" and the house's name
    opener = cards.get(no).b;
    dialog.showModal();
  }

  const goDetail = h("button", { type: "button", class: "btn cut quiet", hidden: true }, "Go to house detail");
  goDetail.addEventListener("click", () => { const heading = slot.querySelector("[tabindex='-1']"); if (heading) heading.focus(); });
  const count = h("span", null), unknownNote = h("span", null), empty = h("div", { class: "empty-filter", hidden: true });
  const filterButtons = new Map();
  const unknownCount = houses.filter((x) => !isKnown(x)).length;

  function show(quiet = false) {
    let n = 0;
    for (const x of houses) { const ok = inFilter(x, filter); cards.get(x.no).li.hidden = !ok; if (ok) n++; }
    for (const [f, b] of filterButtons) b.setAttribute("aria-pressed", String(f === filter));
    count.textContent = `Showing ${n} of ${houses.length} houses`;
    unknownNote.textContent = unknownCount ? `${unknownCount} ${unknownCount === 1 ? "house has" : "houses have"} no contribution figure in this copy.` : "";
    empty.hidden = n > 0;
    empty.replaceChildren();
    if (!n) {
      const all = h("button", { type: "button", class: "btn cut" }, "Show all houses");
      all.addEventListener("click", () => { filter = "all"; show(); filterButtons.get("all").focus(); });
      empty.append(h("p", { class: "dim" }, filter === "gave" ? (unknownCount === houses.length ? "Your contributions are not reported in this copy." : "You have not given to any house this term.") : "Every house is taken."), all);
    }
    if (chosen !== null && cards.get(chosen).li.hidden) { select(null); say(`The chosen house is hidden by this filter. Showing ${n} of ${houses.length} houses`); return; }
    if (!quiet) say(`Showing ${n} of ${houses.length} houses`);
  }

  const filterButton = (f, text) => {
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": "false" }, text);
    b.addEventListener("click", () => { filter = f; show(); });
    filterButtons.set(f, b);
    return b;
  };

  const sc = scores(houses);
  const score = (faction, n) => h("div", { class: `score cut ${TONE[faction]}`, role: "group", "aria-label": `House ${faction}: ${n} ${n === 1 ? "house" : "houses"} taken` },
    h("span", { class: "eyebrow", "aria-hidden": "true" }, `House ${faction}`), h("b", { "aria-hidden": "true" }, number(n)), h("span", { "aria-hidden": "true" }, n === 1 ? "House taken" : "Houses taken"));
  const extra = [sc.others.length ? `${number(sc.others.reduce((s, [, n]) => s + n, 0))} taken by another faction (${sc.others.map(([f, n]) => `${f} ${number(n)}`).join(", ")})` : "",
    sc.doneOnly ? `${number(sc.doneOnly)} completed, winner not reported` : "", l.open ? `${number(l.open)} still open` : ""].filter(Boolean);

  const when = (iso) => (iso && Number.isFinite(Date.parse(iso)) ? stamp(iso) : NOT_REPORTED);
  const decree = (id, label) => h("span", { class: "decree" }, picture("decree", id, label, { optional: true }), h("span", null, label));
  const facts = [["Term", t.number || NOT_REPORTED], ["Reigning", t.reigning || NOT_REPORTED], ["Active decree", t.active ? decree(t.activeId, t.active) : NOT_REPORTED],
    ...(t.elected ? [["Elected decree", decree(t.electedId, t.elected)]] : []),
    ["Started", when(t.startsAt)], ["Ends", t.endsAt && Number.isFinite(Date.parse(t.endsAt)) ? `${stamp(t.endsAt)} (your time), ${until(t.endsAt)}` : NOT_REPORTED]];

  const view = h("div", { class: "stack" },
    h("section", { class: "panel cut", "aria-labelledby": "term-h" },
      h("div", { class: "term-head" },
        h("div", null, h("p", { class: "eyebrow" }, "Current term"), h("h2", { class: "heading", id: "term-h" }, "The Landsraad")),
        h("dl", { class: "term-facts" }, facts.map(([k, v]) => h("div", null, h("dt", null, k), h("dd", null, v)))))),
    h("div", null, h("div", { class: "scores" }, score("Atreides", sc.atreides), score("Harkonnen", sc.harkonnen)), extra.length ? h("p", { class: "note" }, `Also: ${extra.join("; ")}.`) : null),
    h("div", { class: "board-layout" },
      h("section", { class: "panel cut", "aria-labelledby": "board-h" },
        h("div", { class: "board-head" },
          h("h2", { class: "heading", id: "board-h" }, "The Landsraad board"),
          h("div", { class: "seg", role: "group", "aria-label": "Show houses" },
            filterButton("all", `All (${countIn(houses, "all")})`), filterButton("gave", `Where I gave (${countIn(houses, "gave")})`), filterButton("open", `Still open (${countIn(houses, "open")})`))),
        h("p", { class: "note status-row" }, count, " ", unknownNote),
        goDetail,
        l.known ? null : h("p", { class: "note" }, "This server's console shows the Landsraad board for the whole world but has no way to say what your character contributed, so your part is not shown."),
        h("p", { class: "key-row" }, h("span", { class: "sw sys" }), "Sysselraad: a house in the special line. A house shows the faction that took it, or Open."),
        h("ul", { class: "houses", "aria-label": "Houses" }, houses.map(card)),
        empty,
        h("p", { class: "note" }, "The bar on a card is the whole server's progress on that house, not your own. A house without a picture shows its board number. Taken means a faction has won that house.")),
      slot),
    dialog);
  select(null, true);
  show(true);
  return view;
}
