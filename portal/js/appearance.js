// The Appearance tab's rules, with no page code: reading the server's answer (tools/appearance.py build) and choosing the picture.
// `pick` repeats tools/appearance.py `pick`; portal/tests/fixtures/appearance-pick.json holds both to the same cases.
// Nothing here is shown as HTML: the view (js/appearanceview.js) puts text into elements, and a picture's address is rebuilt from its number.

export const VIEWS = ["avatar", "card"];
export const VARIANTS = ["hooded", "unhooded"];
const SRC = /^appearance\/i([1-9][0-9]?)\.webp$/;
const KEY = /^[A-Za-z0-9_]{1,120}$/;
const APPLIED = ["armorVariant", "transmog", "swatch", "helmetVisibility", "eyesOfIbad"];
// the words of the things the Console does not report (the order of the list on the page)
export const APPLIED_LABELS = { armorVariant: "Armor variant", transmog: "Transmog (appearance override)", swatch: "Swatch", helmetVisibility: "Helmet shown or hidden", eyesOfIbad: "Eyes of Ibad" };

const isTime = (v) => typeof v === "string" && Number.isFinite(Date.parse(v));
const int = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi;
const text = (v, max = 120) => (typeof v === "string" && v.length > 0 && v.length <= max ? v : null);
const key = (v) => (typeof v === "string" && KEY.test(v) ? v : null);
// How many pictures and items the page takes from an answer; what is past these is cut, and the page says so (parse's `cut`).
export const MAX_IMAGES = 24, MAX_GEAR_ITEMS = 40, MAX_CHANGED_ITEMS = 20;
const longer = (list, max) => Array.isArray(list) && list.length > max;

function items(list, max) {
  return (Array.isArray(list) ? list : []).slice(0, max).flatMap((g) => (g && typeof g === "object" && key(g.item) ? [{ item: g.item, name: text(g.name), slot: text(g.slot, 40), variant: text(g.variant, 100), swatch: text(g.swatch, 100) }] : []));
}

// The answer as the page uses it, or null when it is not an answer of this version. A field that is wrong is dropped, never guessed.
export function parse(raw) {
  let data;
  try { data = typeof raw === "string" ? JSON.parse(raw) : raw; } catch { return null; }
  if (!data || typeof data !== "object" || data.schema !== 1 || !Array.isArray(data.images)) return null;
  const images = data.images.slice(0, MAX_IMAGES).flatMap((i) => {
    if (!i || typeof i !== "object" || !SRC.test(String(i.src)) || !VIEWS.includes(i.view) || !VARIANTS.includes(i.variant)) return [];
    if (!["default", "ibad"].includes(i.eyes) || !isTime(i.capturedAt) || !int(i.width, 64, 4096) || !int(i.height, 64, 4096)) return [];
    return [{ src: i.src, view: i.view, variant: i.variant, eyes: i.eyes, weapon: key(i.weapon), capturedAt: i.capturedAt, width: i.width, height: i.height,
      state: ["current", "out-of-date", "unknown"].includes(i.state) ? i.state : "unknown", added: items(i.added, MAX_CHANGED_ITEMS), removed: items(i.removed, MAX_CHANGED_ITEMS),
      weaponInLoadout: typeof i.weaponInLoadout === "boolean" ? i.weaponInLoadout : null }];
  });
  const gear = data.gear && typeof data.gear === "object" ? {
    observedAt: isTime(data.gear.observedAt) ? data.gear.observedAt : null,
    readAtLatestUpdate: typeof data.gear.readAtLatestUpdate === "boolean" ? data.gear.readAtLatestUpdate : null,
    truncated: data.gear.truncated === true,
    equipped: items(data.gear.equipped, MAX_GEAR_ITEMS), weapons: items(data.gear.weapons, MAX_GEAR_ITEMS), tools: items(data.gear.tools, MAX_GEAR_ITEMS),
  } : null;
  // What the page could not use, so it can say so and never shows a smaller picture of the answer as the whole of it: pictures of the first 24 that were not valid
  // (`dropped`), pictures past the 24 (`imagesCut`), and gear lists past 40 or changed-gear lists past 20 (`itemsCut`).
  const dropped = Math.min(data.images.length, MAX_IMAGES) - images.length;
  const imagesCut = Math.max(0, data.images.length - MAX_IMAGES);
  const itemsCut = !!(data.gear && typeof data.gear === "object" && ["equipped", "weapons", "tools"].some((k) => longer(data.gear[k], MAX_GEAR_ITEMS)))
    || data.images.slice(0, MAX_IMAGES).some((i) => i && typeof i === "object" && (longer(i.added, MAX_CHANGED_ITEMS) || longer(i.removed, MAX_CHANGED_ITEMS)));
  const dw = data.displayWeapon && typeof data.displayWeapon === "object" && key(data.displayWeapon.item)
    ? { item: data.displayWeapon.item, name: text(data.displayWeapon.name), source: data.displayWeapon.source === "preference" ? "preference" : "default" } : null;
  const variants = Object.fromEntries(VIEWS.map((v) => [v, VARIANTS.filter((x) => images.some((i) => i.view === v && i.variant === x))])); // from the pictures themselves
  const d = data.defaults && typeof data.defaults === "object" ? data.defaults : {};
  const applied = Object.fromEntries(APPLIED.map((k) => [k, data.applied && data.applied[k] && data.applied[k].status === "verified" ? "verified" : "unknown"]));
  const appliedValue = Object.fromEntries(APPLIED.map((k) => [k, applied[k] === "verified" ? text(data.applied[k].value, 200) : null]));
  const lookAt = data.look && typeof data.look === "object" && isTime(data.look.observedAt) ? data.look.observedAt : null;
  return {
    images, dropped, imagesCut, itemsCut, variants, gear, displayWeapon: dw, applied, appliedValue, lookAt,
    defaults: { variant: VARIANTS.includes(d.variant) && images.some((i) => i.variant === d.variant) ? d.variant : (variants.card[0] || variants.avatar[0] || null), eyes: d.eyes === "ibad" ? "ibad" : "default" },
    eyesPicture: images.some((i) => i.eyes === "ibad"),
    weaponNote: text(data.weaponNote, 200),
  };
}

// The picture to show and what could not be matched: { image, eyesMatched, weaponMatched } or null. The same rules as tools/appearance.py pick.
export function pick(images, view, variant, eyes = "default", weapon = null) {
  const pool = images.filter((i) => i.view === view && i.variant === variant);
  if (!pool.length) return null;
  const wantIbad = variant === "unhooded" && eyes === "ibad";
  let ok = pool.filter((i) => i.eyes === (wantIbad ? "ibad" : "default")), eyesMatched = true;
  if (!ok.length && wantIbad) { ok = pool.filter((i) => i.eyes === "default"); eyesMatched = false; }
  if (!ok.length) return null;
  if (view === "card" && weapon) {
    const armed = ok.find((i) => i.weapon === weapon);
    if (armed) return { image: armed, eyesMatched, weaponMatched: true };
    const bare = ok.find((i) => i.weapon === null);
    return bare ? { image: bare, eyesMatched, weaponMatched: false } : null;
  }
  const bare = ok.find((i) => i.weapon === null);
  return bare ? { image: bare, eyesMatched, weaponMatched: true } : null;
}
