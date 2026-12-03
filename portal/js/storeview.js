// The Storage tab, laid out like Tau's: Bases (a list, the open base's Inventory with its groups and containers, an opened container's
// items) and the cargo hold of each vehicle. Read-only: Tau's Delete, Add item, Clear and stack boxes are not here, and nothing is written.
// A section the dataset does not carry says "Not reported"; a figure it does not carry is "Not reported" too, never 0.
import { h, replace } from "./dom.js";
import { number, NOT_REPORTED } from "./format.js";
import { table, tile, missing } from "./views.js";
import { GROUPS, SORTS, storage, cargo, room, topContents, sumBoxes, filterBoxes, filterItems, boxMatch, sortBoxes, pageOf } from "./storage.js";
import { onGoto } from "./nav.js";

// The name and its Open button share the first cell, so on a phone (where the other columns scroll sideways) the button is never out of sight.
const named = (name, action) => h("span", { class: "stor-name" }, h("span", null, name), action);
const lines = (n) => (n === null ? NOT_REPORTED : number(n));
const plural = (n, one, many) => `${number(n)} ${n === 1 ? one : many}`;

// The item table of a container or a hold. Quantity, Stacks, Grade are always there; Durability and Augments only when some row has them.
function itemTable(caption, list) {
  const some = (key) => list.some((x) => x[key] !== null);
  const head = [["Item"], ["Quantity", true], ["Stacks", true], ["Grade", true], ...(some("durability") ? [["Lowest durability", true]] : []), ...(some("augments") ? [["Augments", true]] : [])];
  const rows = list.map((x) => [[h("span", { title: x.id || "No item id" }, x.name)], [lines(x.quantity), true], [lines(x.stacks), true], [lines(x.quality), true],
    ...(some("durability") ? [[x.durability === null ? NOT_REPORTED : `${Math.floor(x.durability)}%`, true]] : []), ...(some("augments") ? [[lines(x.augments), true]] : [])]);
  return table(caption, head, rows);
}

// Big lists: a base with many containers starts folded, boxes and item rows come a page at a time, and a search covers container and item names.
const COLLAPSE_AT = 12, BOX_PAGE = 25, ITEM_PAGE = 50, FILTER_ITEMS_AT = 10;

// After "Show more": focus goes to the first row that was just added, so the next Tab or arrow reads the new lines.
function focusRow(scope, was) {
  const row = scope.querySelectorAll("tbody tr")[was];
  if (row) { row.setAttribute("tabindex", "-1"); row.focus(); }
}

// The items of one container or hold: a search box when the list is long, the first page of the table, and a button for the rest.
function itemsView(caption, list, q0) {
  const root = h("div", { class: "stor-items" }), out = h("div");
  let q = q0 || "", shown = ITEM_PAGE;
  const input = list.length > FILTER_ITEMS_AT || q ? h("input", { type: "search", class: "find", name: "find-item", "aria-label": `Find an item in ${caption.replace(/^Items in /, "")}` }) : null;
  if (input) input.value = q;
  const say2 = (t) => { const live = document.getElementById("live"); if (live) { live.textContent = ""; setTimeout(() => { live.textContent = t; }, 40); } };
  function draw() {
    const rows = filterItems(list, q), pg = pageOf(rows, shown);
    const more = pg.left ? h("button", { type: "button", class: "btn cut", "data-more": "items" }, `Show ${Math.min(ITEM_PAGE, pg.left)} more (${number(pg.left)} left)`) : null;
    if (more) more.addEventListener("click", () => { const was = shown; shown += ITEM_PAGE; draw(); focusRow(out, was); say2(`${Math.min(shown, rows.length)} of ${rows.length} item rows shown`); });
    out.replaceChildren(...[rows.length ? itemTable(caption, pg.rows) : h("p", { class: "dim" }, `No item in this list matches “${q.trim()}”.`),
      list.length > ITEM_PAGE || q.trim() ? h("p", { class: "note stor-shown" }, `Showing ${number(pg.rows.length)} of ${number(rows.length)}${q.trim() ? ` matching rows (${number(list.length)} in all)` : " item rows"}.`) : null, more].filter(Boolean));
  }
  if (input) input.addEventListener("input", () => { q = input.value; shown = ITEM_PAGE; draw(); });
  root.append(...(input ? [h("label", { class: "find-wrap" }, h("span", { class: "tile-label" }, "Find item"), input)] : []), out);
  draw();
  return root;
}

export function renderStorage(feed) {
  const st = storage(feed.player), cg = cargo(feed.player);
  if (!st && !cg) return missing("Storage", "This copy has no storage for this character: neither the boxes of its bases nor the cargo of its vehicles.");
  const state = { base: 0, group: null, box: null, vehicle: null, q: "", sort: "items", shown: BOX_PAGE, collapsed: null };
  const live = document.getElementById("live");
  const say = (t) => { if (!live) return; live.textContent = ""; setTimeout(() => { live.textContent = t; }, 40); };

  // ---- the numbers at a glance ----------------------------------------------------------------------------------------------------------
  const cut = st && st.truncated, atLeast = (v) => (v === null ? NOT_REPORTED : cut ? `At least ${number(v)}` : number(v)); // a cut list understates every total
  const boxes = st ? st.bases.reduce((n, b) => (n === null || b.containers === null ? null : n + b.containers.length), 0) : null;
  const all = st ? sumBoxes(st.bases) : null; // rows, stacks and total quantity over every base: each is not reported unless every base gives it
  const holdCount = cg ? cg.vehicles.filter((v) => room(v).state !== "none").length : null; // a hold with no slots is not a cargo hold
  const glance = h("section", { class: "panel cut" },
    h("h2", { class: "eyebrow rule" }, "Storage"),
    h("div", { class: "tiles" },
      tile("Bases listed", st ? atLeast(st.bases.length) : NOT_REPORTED),
      tile("Containers", st ? atLeast(boxes) : NOT_REPORTED),
      tile("Item rows in containers", st ? atLeast(all.lines) : NOT_REPORTED),
      tile("Stacks in containers", st ? atLeast(all.stacks) : NOT_REPORTED),
      tile("Total quantity", st ? atLeast(all.quantity) : NOT_REPORTED),
      tile("Vehicles with a cargo hold", cg && cg.known ? number(holdCount) : NOT_REPORTED)),
    st && st.truncated ? h("p", { class: "note" }, "The list of bases or containers was cut when this copy was made, so some boxes are not shown.") : null,
    h("p", { class: "note" }, "Read-only: this page shows what is stored. It cannot add, remove or move an item. A row is one item at one grade in one container; a stack is one of the game's own stacks; the total quantity adds up what every row holds."));

  // ---- Bases -------------------------------------------------------------------------------------------------------------------------------
  const basesPanel = h("section", { class: "panel cut", "aria-labelledby": "stor-bases-h" });
  const baseCard = h("section", { class: "panel cut stor-card", "aria-labelledby": "stor-inv-h" });
  const boxCard = h("section", { class: "panel cut stor-card", id: "stor-box-card", "aria-labelledby": "stor-box-h", hidden: true });

  function drawBases() {
    if (!st) { replace(basesPanel, h("h2", { class: "eyebrow", id: "stor-bases-h" }, "Bases"), h("p", { class: "dim" }, "Not reported: this copy has no base storage for this character (the source could not read it).")); baseCard.hidden = true; boxCard.hidden = true; return; }
    if (!st.bases.length) { replace(basesPanel, h("h2", { class: "eyebrow", id: "stor-bases-h" }, "Bases"), h("p", { class: "dim" }, "No base with storage in this copy.")); baseCard.hidden = true; boxCard.hidden = true; return; }
    const rowsOf = st.bases.map((b, i) => {
      const on = i === state.base;
      const open = on ? h("span", { class: "chip cut" }, "Open below")
        : (() => { const btn = h("button", { type: "button", class: "btn cut quiet", "aria-label": `Open the storage of ${b.name}` }, "Open"); btn.addEventListener("click", () => chooseBase(i, true)); return btn; })();
      return [[named(b.name, open)], [b.map || NOT_REPORTED], [b.sietch || NOT_REPORTED], [b.containers === null ? NOT_REPORTED : atLeast(b.containers.length), true], [b.lines === null ? NOT_REPORTED : atLeast(b.lines), true], [b.stacks === null ? NOT_REPORTED : atLeast(b.stacks), true]];
    });
    replace(basesPanel, h("h2", { class: "eyebrow", id: "stor-bases-h" }, `Bases (${number(st.bases.length)})`),
      table("Bases and their storage", [["Base name"], ["Map"], ["Sietch"], ["Containers", true], ["Item rows", true], ["Stacks", true]], rowsOf));
    drawInventory();
  }

  function chooseBase(i, byUser) {
    state.base = i; state.group = null; state.box = null; state.q = ""; state.shown = BOX_PAGE; state.collapsed = null;
    drawBases();
    if (byUser) { const heading = baseCard.querySelector("[tabindex='-1']"); if (heading) heading.focus(); say(`Storage of ${st.bases[i].name} is shown below the list`); }
  }

  // The inventory card of the open base. Built whole when the base or the group changes; typing, sorting, paging and folding redraw only
  // the list below the controls, so the box a person is typing in keeps its focus.
  const ui = {};
  function drawInventory() {
    const b = st.bases[state.base];
    baseCard.hidden = false;
    const head = h("h2", { class: "eyebrow", id: "stor-inv-h", tabindex: "-1" }, `Inventory: ${b.name}`);
    if (b.containers === null) { replace(baseCard, head, h("p", { class: "dim" }, "Not reported: this copy lists no containers for this base.")); boxCard.hidden = true; return; }
    // The real data may omit a container's type: nothing then says Storage from Refining, so the boxes are listed together, ungrouped, and the page says so.
    const typed = b.containers.length === 0 || b.containers.some((c) => c.type); // no box at all still shows Tau's four groups, each at 0
    const found = (g) => filterBoxes(typed ? b.containers.filter((c) => c.group === g) : b.containers, state.q);
    const countOf = (g) => b.containers.filter((c) => c.group === g).length;
    const group = state.group || (GROUPS.find(([g]) => countOf(g)) || GROUPS[0])[0]; // the first group with containers until one is chosen; a chosen group stays, even empty
    state.group = group;
    if (state.collapsed === null) state.collapsed = b.containers.length > COLLAPSE_AT; // a base with many boxes starts folded, under its summary
    Object.assign(ui, { b, typed, found, countOf, group });

    const buttons = !typed ? null : h("div", { class: "seg", role: "group", "aria-label": "Container groups" }, GROUPS.map(([g, label]) => {
      const btn = h("button", { type: "button", class: "btn cut", "data-group": g, "aria-pressed": String(g === group) }, `${label} (${countOf(g)})`);
      btn.addEventListener("click", () => { state.group = g; state.box = null; state.shown = BOX_PAGE; drawInventory(); const again = baseCard.querySelector(`[data-group="${g}"]`); if (again) again.focus(); say(`${label}, ${plural(state.q.trim() ? found(g).length : countOf(g), "container", "containers")}${state.q.trim() ? " match" : ""}`); }); // the row is drawn again, so focus goes to the new button
      return btn;
    }));
    ui.groupButtons = buttons ? [...buttons.querySelectorAll("[data-group]")] : [];

    // the summary: how many boxes and lines, and what the base holds most of
    const top = topContents(b.containers, 5);
    const summary = h("p", { class: "stor-summary" }, `${plural(b.containers.length, "container", "containers")}${cut ? " or more" : ""} · ${b.lines === null ? "item rows not reported" : plural(b.lines, "item row", "item rows")} · ${b.stacks === null ? "stacks not reported" : plural(b.stacks, "stack", "stacks")} · ${b.quantity === null ? "total quantity not reported" : `total quantity ${number(b.quantity)}`}`,
      top.length ? ` · Most stored: ${top.map((x) => `${x.name} ${x.partial ? "at least " : ""}${number(x.quantity)}`).join(", ")}` : "");

    // the controls: search, sort, fold. Container names and item names are searched together.
    ui.input = h("input", { type: "search", class: "find", id: "stor-q", name: "find-storage", "aria-label": "Find a container or an item in this base" });
    ui.input.value = state.q;
    ui.input.addEventListener("input", () => { state.q = ui.input.value; state.shown = BOX_PAGE; if (state.q.trim() !== "") state.collapsed = false; state.box = null; drawList(); drawBox(); });
    ui.sortBtns = new Map();
    const sorter = h("div", { class: "seg", role: "group", "aria-label": "Sort containers" }, SORTS.map(([k, label]) => {
      const btn = h("button", { type: "button", class: "btn cut", "aria-pressed": String(k === state.sort) }, label);
      btn.addEventListener("click", () => { state.sort = k; state.shown = BOX_PAGE; for (const [kk, bb] of ui.sortBtns) bb.setAttribute("aria-pressed", String(kk === k)); drawList(); say(`Sorted by ${label.toLowerCase()}`); });
      ui.sortBtns.set(k, btn);
      return btn;
    }));
    ui.fold = h("button", { type: "button", class: "btn cut", "aria-controls": "stor-list" });
    ui.fold.addEventListener("click", () => { state.collapsed = !state.collapsed; if (state.collapsed) state.box = null; drawList(); drawBox(); ui.fold.focus(); }); // a folded list has no Close button, so its open box goes with it
    ui.count = h("span", { class: "stor-count", role: "status" }); // the live region: the count is read as the search narrows
    ui.out = h("div", { id: "stor-list" });
    const controls = b.containers.length ? h("div", { class: "stor-controls" }, h("label", { class: "find-wrap" }, h("span", { class: "tile-label" }, "Find container or item"), ui.input), sorter, ui.fold, ui.count) : null;

    replace(baseCard, head, summary, buttons, controls, ui.out,
      h("p", { class: "note" }, `Only containers that belong to this base are listed. A container's slot capacity is not in this copy, so "slots used" is not shown. ${typed ? "A container whose type is not reported, or that this page does not know, is listed under Other." : "This copy does not give the type of a container, so they are not sorted into Storage, Refining, Crafting and Other."}`));
    drawList();
    drawBox();
  }

  // The list of containers under the controls: matches in the chosen group, sorted, the first page of them, and a button for the rest.
  function drawList() {
    const { b, typed, found, group } = ui;
    const matched = sortBoxes(found(group), state.sort), q = state.q.trim();
    ui.shownCount = matched.length;
    for (const btn of ui.groupButtons) { const g = btn.getAttribute("data-group"); btn.textContent = `${GROUPS.find(([k]) => k === g)[1]} (${q ? found(g).length : ui.countOf(g)})`; }
    ui.fold.textContent = state.collapsed ? `Show containers (${matched.length})` : "Hide containers";
    ui.fold.setAttribute("aria-expanded", String(!state.collapsed));
    ui.count.textContent = q ? `${plural(matched.length, "container matches", "containers match")} “${q}”` : "";
    if (!matched.length) { ui.out.replaceChildren(h("p", { class: "dim" }, q ? `No container or item matches “${q}”.` : "No containers in this group.")); return; }
    if (state.collapsed) { ui.out.replaceChildren(h("p", { class: "dim" }, `${plural(matched.length, "container is", "containers are")} folded. Search, or choose Show containers.`)); return; }
    const pg = pageOf(matched, state.shown), label = (c) => c.name || NOT_REPORTED;
    const openBtn = (c) => {
      const on = state.box === c.index;
      const btn = h("button", { type: "button", class: "btn cut quiet", "data-box": c.index, "aria-expanded": String(on), "aria-controls": "stor-box-card", "aria-label": `Items of ${label(c)}` }, on ? "Close" : "Open");
      btn.addEventListener("click", () => { state.box = on ? null : c.index; drawList(); drawBox(); const next = on ? ui.out.querySelector(`[data-box="${c.index}"]`) : boxCard.querySelector("[tabindex='-1']"); if (next) next.focus(); }); // focus follows: to the items when they open, back to the button when they close
      return btn;
    };
    const lineWords = (c) => { const m = q ? boxMatch(c, q).lines : null; return m !== null && c.lines !== null && m > 0 && m !== c.lines ? `${lines(c.lines)} (${plural(m, "match", "matches")})` : lines(c.lines); };
    const more = pg.left ? h("button", { type: "button", class: "btn cut", "data-more": "boxes" }, `Show ${Math.min(BOX_PAGE, pg.left)} more (${number(pg.left)} left)`) : null;
    if (more) more.addEventListener("click", () => { const was = state.shown; state.shown += BOX_PAGE; drawList(); focusRow(ui.out, was); say(`${Math.min(state.shown, matched.length)} of ${matched.length} containers shown`); });
    ui.out.replaceChildren(
      table(typed ? `${GROUPS.find(([g]) => g === group)[1]} containers` : "Containers", [["Container"], ...(typed ? [["Type"]] : []), ["Rows", true], ["Stacks", true], ["Total quantity", true]],
        pg.rows.map((c) => [[named(label(c), openBtn(c))], ...(typed ? [[c.type || NOT_REPORTED]] : []), [lineWords(c), true], [lines(c.stacks), true], [lines(c.quantity), true]])),
      h("p", { class: "note stor-shown" }, `Showing ${number(pg.rows.length)} of ${number(matched.length)}.`), ...(more ? [more] : []));
  }

  // The items of the opened container, under the list, with their own search and a button for the rest.
  function drawBox() {
    const { b } = ui;
    const c = state.box === null ? null : b.containers.find((x) => x.index === state.box);
    boxCard.hidden = !c;
    if (!c) return;
    const label = c.name || NOT_REPORTED;
    replace(boxCard, h("h3", { class: "eyebrow", id: "stor-box-h", tabindex: "-1" }, `Inventory: ${label}`),
      c.items === null ? h("p", { class: "dim" }, "Not reported: this copy lists no items for this container.")
        : c.items.length ? itemsView(`Items in ${label}`, c.items, boxMatch(c, state.q).lines > 0 ? state.q : "") : h("p", { class: "dim" }, "This container is empty."));
  }

  // ---- Vehicles ----------------------------------------------------------------------------------------------------------------------------
  const vehiclesPanel = h("section", { class: "panel cut", "aria-labelledby": "stor-veh-h" });
  const holdCard = h("section", { class: "panel cut stor-card", id: "stor-hold-card", "aria-labelledby": "stor-hold-h", hidden: true });
  function drawVehicles() {
    if (!cg) { replace(vehiclesPanel, h("h2", { class: "eyebrow", id: "stor-veh-h" }, "Vehicles"), h("p", { class: "dim" }, "Not reported: this copy has no vehicles for this character.")); holdCard.hidden = true; return; }
    if (!cg.known) {
      replace(vehiclesPanel, h("h2", { class: "eyebrow", id: "stor-veh-h" }, "Vehicles"),
        h("p", { class: "dim" }, cg.without ? `Not reported: this copy has no cargo figures for ${plural(cg.without, "vehicle", "vehicles")}.` : "Not reported: this copy lists no vehicles for this character."));
      holdCard.hidden = true; return;
    }
    const rowsOf = cg.vehicles.map((v, i) => {
      const r = room(v), on = state.vehicle === i;
      const btn = h("button", { type: "button", class: "btn cut quiet", "data-veh": i, "aria-expanded": String(on), "aria-controls": "stor-hold-card", "aria-label": `Cargo hold of ${v.name}` }, on ? "Close" : "Open");
      btn.addEventListener("click", () => { state.vehicle = on ? null : i; drawVehicles(); const next = on ? vehiclesPanel.querySelector(`[data-veh="${i}"]`) : holdCard.querySelector("[tabindex='-1']"); if (next) next.focus(); });
      return [[named(v.name, btn)], [v.type], [v.map || NOT_REPORTED], [h("span", { class: r.state === "full" ? "tight full" : r.state === "near" ? "tight" : "" }, r.words, r.state === "near" ? h("span", { class: "sr" }, " (nearly full)") : null)]];
    });
    replace(vehiclesPanel, h("h2", { class: "eyebrow", id: "stor-veh-h" }, `Vehicles (${number(cg.vehicles.length)})`),
      table("Vehicles and their cargo holds", [["Vehicle"], ["Type"], ["Map"], ["Cargo hold"]], rowsOf),
      cg.without ? h("p", { class: "note" }, `${plural(cg.without, "other vehicle has", "other vehicles have")} no cargo figures in this copy.`) : null);
    const v = state.vehicle === null ? null : cg.vehicles[state.vehicle];
    holdCard.hidden = !v;
    if (v) {
      const r = room(v);
      replace(holdCard, h("h3", { class: "eyebrow", id: "stor-hold-h", tabindex: "-1" }, `Cargo hold: ${v.name}`), h("p", { class: "note" }, r.words),
        r.state === "none" && !(v.items && v.items.length) ? null
          : v.items === null ? h("p", { class: "dim" }, "Not reported: this copy lists no items for this hold.")
            : v.items.length ? itemsView(`Items in the cargo hold of ${v.name}`, v.items, "") : h("p", { class: "dim" }, "The cargo hold is empty."));
    }
  }

  drawBases();
  drawVehicles();
  // a link from the Bases or Vehicles tab ("base:Name" or "vehicle:Name"): the thing is opened here
  onGoto("storage", (arg) => {
    const s = String(arg || ""), at = s.indexOf(":"), what = s.slice(0, at), name = s.slice(at + 1);
    if (what === "base" && st) { const i = st.bases.findIndex((b) => b.name === name); if (i >= 0) chooseBase(i, true); }
    if (what === "vehicle" && cg) { const i = cg.vehicles.findIndex((v) => String(v.index) === name); // by the vehicle's place in the list, which both tabs share: two vehicles can have the same name
       if (i >= 0) { state.vehicle = i; drawVehicles(); const hd = holdCard.querySelector("[tabindex='-1']"); if (hd) { hd.scrollIntoView({ block: "nearest" }); hd.focus({ preventScroll: true }); } } }
  });
  return h("div", { class: "stack" }, glance, basesPanel, baseCard, boxCard, vehiclesPanel, holdCard);
}
