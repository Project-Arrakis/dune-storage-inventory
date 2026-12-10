// The Appearance tab: a square head-and-shoulders picture and a full-body card of the character, from the player's own approved captures, and
// the gear panel beside them. Read-only. The pictures are screenshots the player took in the game; the page shows only what the server
// lists as approved, and says plainly what it cannot know. The applied armor variant, swatch, hood and Eyes of Ibad come from the game's own
// saved settings when the operator has set up the collector's look read; without it they are "Not reported". Which weapon is drawn is never saved. Choices made here (hood, Eyes of Ibad, display weapon) are kept in
// this view only; nothing is sent anywhere.
import { h } from "./dom.js";
import { ago, stamp, isOld, NOT_REPORTED } from "./format.js";
import { parse, pick, APPLIED_LABELS, MAX_IMAGES, MAX_GEAR_ITEMS, MAX_CHANGED_ITEMS } from "./appearance.js";
import { itemName } from "./catalog.js";
import { maskText } from "./names.js";
import { loadAppearance } from "./load.js";

const nameOf = (g) => g.name || itemName(g.item);
// the applied armor variant and swatch the game stores for one item, as a quiet line under its name (nothing when the game stores none)
const looks = (g) => (g.variant || g.swatch ? h("span", { class: "dim ap-look" }, [g.variant && `Look: ${g.variant}`, g.swatch && `Swatch: ${g.swatch}`].filter(Boolean).join(" · ")) : null);
const when = (iso) => `${stamp(iso)}, ${ago(iso)}`;
const VARIANT_WORDS = { hooded: "Hooded", unhooded: "Unhooded" };
const VIEW_WORDS = { avatar: "head and shoulders", card: "full body" };

function picture(match, view, characterName, where) {
  const i = match.image, img = document.createElement("img");
  const eyes = i.variant === "unhooded" && i.eyes === "ibad" ? ", Eyes of Ibad" : "";
  img.className = `ap-img ap-${view}`;
  img.setAttribute("src", where + i.src); // i.src is rebuilt by parse() from the picture's number: nothing from the answer's text; where is this page's own data folder and the position
  img.setAttribute("alt", maskText(`${characterName || "Character"}, ${i.variant}, ${VIEW_WORDS[view]}${eyes}${i.weapon ? ", holding a weapon" : ""}`));
  img.setAttribute("width", String(i.width));
  img.setAttribute("height", String(i.height));
  img.setAttribute("decoding", "async");
  img.setAttribute("loading", "lazy");
  img.setAttribute("sizes", view === "avatar" ? "(max-width: 640px) 80vw, 320px" : "(max-width: 640px) 90vw, 420px");
  // A picture the server does not give (it was removed, or the connection failed) leaves its tile in place with words in it, never an empty box.
  img.addEventListener("error", () => img.replaceWith(h("p", { class: "dim ap-img-failed", role: "status" }, "This picture could not be loaded.")), { once: true });
  return img;
}

// What this picture's gear check says, in words; [] when there is nothing to say.
function pictureNotes(match, gear, weaponName) {
  const i = match.image, notes = [];
  if (i.state === "out-of-date") {
    const list = (rows) => rows.map(nameOf).join(", ");
    const parts = [i.added.length ? `now worn: ${list(i.added)}` : null, i.removed.length ? `no longer worn: ${list(i.removed)}` : null].filter(Boolean);
    notes.push({ tone: "warn", text: `Your gear has changed since this picture was taken (${parts.join("; ")}). The picture may be out of date.` });
  } else if (i.state === "unknown") {
    notes.push({ tone: "dim", text: gear ? "This picture has no record of the gear it shows, so it cannot be checked against your gear." : "Your gear has not been read, so this picture cannot be checked against it." });
  }
  if (i.weapon && i.weaponInLoadout === false) notes.push({ tone: "warn", text: "The weapon in this picture is no longer in your hotbar." });
  if (!match.eyesMatched) notes.push({ tone: "dim", text: "No capture shows Eyes of Ibad here, so the standard eyes are shown." });
  if (weaponName && !match.weaponMatched) notes.push({ tone: "dim", text: `No full-body picture shows ${weaponName}, so the hands are empty here.` });
  return notes;
}

// Why a read failed, in words the reader can act on, and one fixed word for the console (never the answer or an address): the session ended (401, 403),
// the portal is busy (429, 503: the wait it asks for, when it says), no appearance was found (404, which can also be a session that ended: the load of the
// page treats it that way), or anything else (a network error, a server error, an answer that is not of this version).
const wait = (seconds) => (seconds < 90 ? `${seconds} s` : `${Math.ceil(seconds / 60)} min`);
function failure(e) {
  const status = e && Number.isInteger(e.status) ? e.status : 0;
  if (status === 401 || status === 403) return { cause: "session", text: "You have been signed out. Sign in again to see your appearance." };
  if (status === 429 || status === 503) {
    const after = e.retryAfter > 0 && e.retryAfter <= 3600 ? Math.ceil(e.retryAfter) : 0;
    return { cause: "busy", text: `The portal is busy. Try again ${after ? `in about ${wait(after)}` : "in a little while"}.` };
  }
  if (status === 404) return { cause: "missing", text: "No appearance could be found for this character. If you were signed out, sign in again." };
  return { cause: "failed", text: "Appearance could not be read right now. Try again after the next update." };
}

export function renderAppearance(feed, id, available, base = "data/") {
  const panel = h("section", { class: "panel cut ap" });
  const body = h("div", { class: "stack" });
  panel.append(h("p", { class: "eyebrow" }, "Appearance"), h("h2", { class: "heading" }, "Appearance"), body);
  if (!available) {
    body.append(h("p", { class: "dim" }, "Appearance is shown on the hosted portal, from pictures the operator adds. This copy does not have them."));
    return panel;
  }
  const characterName = feed && feed.player && feed.player.overview ? feed.player.overview.characterName : null;
  // The tab is drawn once (tabs.js keeps it), so a failed read offers its own way to try again.
  function load() {
    body.replaceChildren(h("p", { class: "dim", role: "status" }, "Loading appearance…"));
    loadAppearance(base, id).then((text) => {
      const model = parse(text);
      if (!model) throw new Error("shape");
      body.replaceChildren(...draw(model, characterName, `${base}${id}/`));
    }).catch((e) => {
      const f = failure(e);
      console.error(`appearance: ${f.cause}`); // one fixed word: nothing from the answer, the address or the character
      const again = h("button", { type: "button", class: "btn cut ap-retry" }, "Try again");
      again.addEventListener("click", load);
      body.replaceChildren(h("p", { class: "dim", role: "status" }, f.text), again);
    });
  }
  load();
  return panel;
}

function draw(model, characterName, where) {
  const out = [];
  const state = { variant: model.defaults.variant, eyes: model.defaults.eyes, weapon: model.displayWeapon ? model.displayWeapon.item : null };
  const weapons = model.gear ? model.gear.weapons : [];
  const stage = h("div", { class: "ap-stage" });
  const notes = h("ul", { class: "ap-notes", role: "status" });
  const controls = h("div", { class: "ap-controls" });
  const gearBox = h("div", { class: "ap-gear" });
  const hasPictures = model.images.length > 0;

  function weaponName() {
    const w = weapons.find((x) => x.item === state.weapon);
    return w ? nameOf(w) : null;
  }

  function drawStage() {
    const kids = [], listed = [];
    for (const view of ["avatar", "card"]) {
      const match = state.variant ? pick(model.images, view, state.variant, state.eyes, view === "card" ? state.weapon : null) : null;
      if (!match) continue;
      const i = match.image;
      kids.push(h("figure", { class: `ap-frame ap-frame-${view}` },
        picture(match, view, characterName, where),
        h("figcaption", { class: "ap-cap" }, h("span", { class: "ap-cap-view" }, view === "avatar" ? "Avatar" : "Full body"),
          h("span", { class: i.state === "out-of-date" ? "chip warn cut" : "dim" }, i.state === "out-of-date" ? "May be out of date" : `Captured ${when(i.capturedAt)}`),
          i.state === "out-of-date" ? h("span", { class: "dim" }, `Captured ${when(i.capturedAt)}`) : null)));
      listed.push(...pictureNotes(match, model.gear, view === "card" ? weaponName() : null));
    }
    stage.replaceChildren(...kids);
    const seen = new Set();
    notes.replaceChildren(...listed.filter((n) => (seen.has(n.text) ? false : seen.add(n.text))).map((n) => h("li", { class: `note ap-note ${n.tone}` }, n.text)));
    notes.hidden = !listed.length;
  }

  function button(label, pressed, onClick, extra = {}) {
    const b = h("button", { type: "button", class: "btn cut", "aria-pressed": String(pressed), ...extra }, label);
    b.addEventListener("click", onClick);
    return b;
  }

  function drawControls() {
    const kids = [];
    const active = document.activeElement;  // the buttons are drawn again on a choice: the one in use keeps the keyboard focus
    const keep = active && controls.contains(active) ? active.textContent : null;
    const both = [...new Set([...model.variants.avatar, ...model.variants.card])];
    if (both.length > 1) {
      kids.push(h("div", { class: "ap-ctl", role: "group", "aria-label": "Hood" },
        h("span", { class: "ap-ctl-label" }, "Hood"),
        ...both.map((v) => button(VARIANT_WORDS[v], state.variant === v, () => { state.variant = v; drawControls(); drawStage(); }))));
    } else if (both.length === 1) {
      kids.push(h("p", { class: "dim ap-ctl" }, `${VARIANT_WORDS[both[0]]} pictures only.`));
    }
    if (state.variant === "unhooded") {
      kids.push(h("div", { class: "ap-ctl", role: "group", "aria-label": "Eyes of Ibad" },
        button("Eyes of Ibad", state.eyes === "ibad", () => { state.eyes = state.eyes === "ibad" ? "default" : "ibad"; drawControls(); drawStage(); }),
        h("span", { class: "note" }, "This follows your choice here. The Console does not say whether you have them on.")));
    } else if (state.variant === "hooded" && model.eyesPicture) {
      kids.push(h("p", { class: "note ap-ctl" }, "The hooded view keeps its lenses. Eyes of Ibad shows in the unhooded view."));
    }
    if (weapons.length && model.images.some((i) => i.view === "card")) {
      const select = h("select", { id: "ap-weapon", class: "ap-select" });
      select.append(...weapons.map((w) => { const o = h("option", { value: w.item }, nameOf(w)); o.selected = w.item === state.weapon; return o; }));
      select.addEventListener("change", () => { state.weapon = weapons.some((w) => w.item === select.value) ? select.value : null; drawStage(); drawGear(); });
      kids.push(h("div", { class: "ap-ctl" }, h("label", { class: "ap-ctl-label", for: "ap-weapon" }, "Display weapon"), select));
    }
    controls.replaceChildren(...kids);
    controls.hidden = !kids.length;
    const again = keep ? [...controls.querySelectorAll("button")].find((b) => b.textContent === keep) : null;
    if (again) again.focus();
  }

  function drawGear() {
    const g = model.gear, kids = [];
    kids.push(h("h3", { class: "heading ap-h" }, "Gear"));
    if (!g) {
      kids.push(h("p", { class: "dim" }, `Gear: ${NOT_REPORTED}. It has not been read for this character yet.`));
    } else {
      if (g.observedAt) {
        kids.push(h("p", { class: `note ap-read${isOld(g.observedAt) ? " warn" : ""}` }, `Gear last read ${when(g.observedAt)}.`));
      } else {
        kids.push(h("p", { class: "note ap-read" }, "When the gear was last read is not reported."));
      }
      if (g.readAtLatestUpdate === false) kids.push(h("p", { class: "note warn ap-read" }, "The latest update could not read your gear. This is the last gear that was read."));
      kids.push(h("h4", { class: "eyebrow ap-sub" }, "Worn"));
      kids.push(g.equipped.length
        ? h("ul", { class: "ap-list" }, ...g.equipped.map((e) => h("li", null, h("span", { class: "ap-slot" }, e.slot || "Worn item"), h("span", null, nameOf(e), looks(e)))))
        : h("p", { class: "dim" }, "Nothing worn was reported."));
      kids.push(h("h4", { class: "eyebrow ap-sub" }, "Hotbar weapons (loadout options)"));
      kids.push(g.weapons.length
        ? h("ul", { class: "ap-list" }, ...g.weapons.map((w) => h("li", null, h("span", null, nameOf(w), looks(w)),
          w.item === state.weapon ? h("span", { class: "chip ok cut" }, "Display weapon") : null)))
        : h("p", { class: "dim" }, "No weapon in the hotbar was reported."));
      if (g.tools.length) {
        kids.push(h("h4", { class: "eyebrow ap-sub" }, "Other hotbar items"));
        kids.push(h("ul", { class: "ap-list" }, ...g.tools.map((w) => h("li", null, h("span", null, nameOf(w), looks(w))))));
      }
      kids.push(h("p", { class: "note" }, model.weaponNote || "The Console lists the weapons in your hotbar. It does not say which one is drawn."));
      if (g.truncated) kids.push(h("p", { class: "note" }, "The Console's list was cut, so some items may be missing."));
    }
    const known = Object.entries(APPLIED_LABELS).filter(([k]) => model.applied[k] === "verified");
    const unknown = Object.entries(APPLIED_LABELS).filter(([k]) => model.applied[k] !== "verified");
    if (known.length) {
      kids.push(h("h4", { class: "eyebrow ap-sub" }, "Saved in the game"));
      kids.push(h("ul", { class: "ap-list" }, ...known.map(([k, label]) => h("li", null, h("span", null, label), h("span", null, model.appliedValue[k] || "Verified")))));
      if (model.lookAt) kids.push(h("p", { class: `note ap-read${isOld(model.lookAt) ? " warn" : ""}` }, `These settings were last read ${when(model.lookAt)}.`));
    }
    if (unknown.length) {
      kids.push(h("h4", { class: "eyebrow ap-sub" }, "Not reported"));
      kids.push(h("ul", { class: "ap-list ap-unknown" }, ...unknown.map(([k, label]) => h("li", null, h("span", null, label), h("span", { class: "dim" }, NOT_REPORTED)))));
    }
    gearBox.replaceChildren(...kids);
  }

  const droppedWords = model.dropped ? `${model.dropped} ${model.dropped === 1 ? "picture" : "pictures"} could not be shown.` : null;
  const note = (t) => h("p", { class: "note warn ap-cut", role: "status" }, t);
  const cutNotes = [
    hasPictures ? droppedWords : null,  // with no picture left, the empty state says it in its own first line
    model.imagesCut ? `Only the first ${MAX_IMAGES} pictures are used; ${model.imagesCut} more ${model.imagesCut === 1 ? "was" : "were"} not read.` : null,
    model.itemsCut ? `Some gear items are not listed: a list is cut at ${MAX_GEAR_ITEMS} items (${MAX_CHANGED_ITEMS} for the changes since a picture).` : null,
  ].filter(Boolean).map(note);
  if (!hasPictures) {
    out.push(h("div", { class: "ap-empty" },
      h("p", { class: "lead" }, droppedWords || "No picture of this character yet."),
      h("p", { class: "dim" }, "Pictures come from screenshots you take in the game: the character-select screen for the head and shoulders, the inventory screen for the full body. Give them to the operator, who adds them here. Your gear is shown below.")));
  } else {
    out.push(controls, stage, notes);
  }
  out.push(...cutNotes, gearBox);
  drawControls();
  drawStage();
  drawGear();
  return out;
}

