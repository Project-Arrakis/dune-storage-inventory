// The Storage tab, laid out like Tau's: Bases (a list, the open base's Inventory with its groups and containers, an opened container's
// items) and the cargo hold of each vehicle. Read-only: Tau's Delete, Add item, Clear and stack boxes are not here, and nothing is written.
// A section the dataset does not carry says "Not reported"; a figure it does not carry is "Not reported" too, never 0.
import { h, replace } from "./dom.js";
import { number, NOT_REPORTED } from "./format.js";
import { table, tile, missing } from "./views.js";
import { GROUPS, storage, cargo, room } from "./storage.js";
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

export function renderStorage(feed) {
  const st = storage(feed.player), cg = cargo(feed.player);
  if (!st && !cg) return missing("Storage", "This copy has no storage for this character: neither the boxes of its bases nor the cargo of its vehicles.");
  const state = { base: 0, group: null, box: null, vehicle: null };
  const live = document.getElementById("live");
  const say = (t) => { if (!live) return; live.textContent = ""; setTimeout(() => { live.textContent = t; }, 40); };

  // ---- the numbers at a glance ----------------------------------------------------------------------------------------------------------
  const cut = st && st.truncated, atLeast = (v) => (v === null ? NOT_REPORTED : cut ? `At least ${number(v)}` : number(v)); // a cut list understates every total
  const boxes = st ? st.bases.reduce((n, b) => (n === null || b.containers === null ? null : n + b.containers.length), 0) : null;
  const itemLines = st ? (st.bases.every((b) => b.lines !== null) ? st.bases.reduce((n, b) => n + b.lines, 0) : null) : null;
  const holdCount = cg ? cg.vehicles.filter((v) => room(v).state !== "none").length : null; // a hold with no slots is not a cargo hold
  const glance = h("section", { class: "panel cut" },
    h("h2", { class: "eyebrow rule" }, "Storage"),
    h("div", { class: "tiles" },
      tile("Bases listed", st ? atLeast(st.bases.length) : NOT_REPORTED),
      tile("Containers", st ? atLeast(boxes) : NOT_REPORTED),
      tile("Item lines in containers", st ? atLeast(itemLines) : NOT_REPORTED),
      tile("Vehicles with a cargo hold", cg && cg.known ? number(holdCount) : NOT_REPORTED)),
    st && st.truncated ? h("p", { class: "note" }, "The list of bases or containers was cut when this copy was made, so some boxes are not shown.") : null,
    h("p", { class: "note" }, "Read-only: this page shows what is stored. It cannot add, remove or move an item. A stack is the game's own count; a line is one item at one grade."));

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
      return [[named(b.name, open)], [b.map || NOT_REPORTED], [b.sietch || NOT_REPORTED], [b.containers === null ? NOT_REPORTED : atLeast(b.containers.length), true], [b.lines === null ? NOT_REPORTED : atLeast(b.lines), true]];
    });
    replace(basesPanel, h("h2", { class: "eyebrow", id: "stor-bases-h" }, `Bases (${number(st.bases.length)})`),
      table("Bases and their storage", [["Base name"], ["Map"], ["Sietch"], ["Containers", true], ["Item lines", true]], rowsOf));
    drawInventory();
  }

  function chooseBase(i, byUser) {
    state.base = i; state.group = null; state.box = null;
    drawBases();
    if (byUser) { const heading = baseCard.querySelector("[tabindex='-1']"); if (heading) heading.focus(); say(`Storage of ${st.bases[i].name} is shown below the list`); }
  }

  function drawInventory() {
    const b = st.bases[state.base];
    baseCard.hidden = false;
    if (b.containers === null) { replace(baseCard, h("h2", { class: "eyebrow", id: "stor-inv-h", tabindex: "-1" }, `Inventory: ${b.name}`), h("p", { class: "dim" }, "Not reported: this copy lists no containers for this base.")); boxCard.hidden = true; return; }
    // The real data may omit a container's type: nothing then says Storage from Refining, so the boxes are listed together, ungrouped, and the page says so.
    const typed = b.containers.length === 0 || b.containers.some((c) => c.type); // no box at all still shows Tau's four groups, each at 0
    const countOf = (g) => b.containers.filter((c) => c.group === g).length;
    const group = state.group || (GROUPS.find(([g]) => countOf(g)) || GROUPS[0])[0]; // the first group with containers until one is chosen; a chosen group stays, even empty
    state.group = group;
    const inGroup = typed ? b.containers.filter((c) => c.group === group) : b.containers;
    const buttons = !typed ? null : h("div", { class: "seg", role: "group", "aria-label": "Container groups" }, GROUPS.map(([g, label]) => {
      const btn = h("button", { type: "button", class: "btn cut", "data-group": g, "aria-pressed": String(g === group) }, `${label} (${countOf(g)})`);
      btn.addEventListener("click", () => { state.group = g; state.box = null; drawInventory(); const again = baseCard.querySelector(`[data-group="${g}"]`); if (again) again.focus(); say(`${label}, ${plural(countOf(g), "container", "containers")}`); }); // the row is drawn again, so focus goes to the new button
      return btn;
    }));
    const label = (c) => c.name || NOT_REPORTED;
    const openBtn = (c) => {
      const on = state.box === c.index;
      const btn = h("button", { type: "button", class: "btn cut quiet", "data-box": c.index, "aria-expanded": String(on), "aria-controls": "stor-box-card", "aria-label": `Items of ${label(c)}` }, on ? "Close" : "Open");
      btn.addEventListener("click", () => { state.box = on ? null : c.index; drawInventory(); const next = on ? baseCard.querySelector(`[data-box="${c.index}"]`) : boxCard.querySelector("[tabindex='-1']"); if (next) next.focus(); }); // focus follows: to the items when they open, back to the button when they close
      return btn;
    };
    replace(baseCard, h("h2", { class: "eyebrow", id: "stor-inv-h", tabindex: "-1" }, `Inventory: ${b.name}`), buttons,
      inGroup.length ? table(typed ? `${GROUPS.find(([g]) => g === group)[1]} containers` : "Containers", [["Container"], ...(typed ? [["Type"]] : []), ["Items", true], ["Total quantity", true]],
        inGroup.map((c) => [[named(label(c), openBtn(c))], ...(typed ? [[c.type || NOT_REPORTED]] : []), [lines(c.lines), true], [lines(c.quantity), true]]))
        : h("p", { class: "dim" }, "No containers in this group."),
      h("p", { class: "note" }, `Only containers that belong to this base are listed. A container's slot capacity is not in this copy, so "slots used" is not shown. ${typed ? "A container whose type is not reported, or that this page does not know, is listed under Other." : "This copy does not give the type of a container, so they are not sorted into Storage, Refining, Crafting and Other."}`));
    const c = state.box === null ? null : b.containers.find((x) => x.index === state.box);
    boxCard.hidden = !c;
    if (c) replace(boxCard, h("h3", { class: "eyebrow", id: "stor-box-h", tabindex: "-1" }, `Inventory: ${label(c)}`),
      c.items === null ? h("p", { class: "dim" }, "Not reported: this copy lists no items for this container.")
        : c.items.length ? itemTable(`Items in ${label(c)}`, c.items) : h("p", { class: "dim" }, "This container is empty."));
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
            : v.items.length ? itemTable(`Items in the cargo hold of ${v.name}`, v.items) : h("p", { class: "dim" }, "The cargo hold is empty."));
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
