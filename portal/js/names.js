// Hide names, for screenshots. Character, guild, member, base, Sietch, vehicle and person names found in the datasets are
// replaced by plain aliases ("Character 1", "Base 2") in the text and in the labels of the page, and the page is drawn
// again from the datasets when the switch goes off, so no real name has to be kept anywhere while they are hidden.
// Nothing is stored: a reload shows names again.

const KINDS = { person: "Person", character: "Character", guild: "Guild", member: "Member", sietch: "Sietch", base: "Base", vehicle: "Vehicle" };

const nameOf = (v) => (typeof v === "string" && v.trim().length >= 2 ? v.trim() : "");

// The names in `datasets` ([{ feed }]) as Map(lower-case name -> alias). The first sight of a name decides its alias.
export function collect(datasets) {
  const aliases = new Map(), counts = {};
  const add = (kind, value) => {
    const name = nameOf(value), key = name.toLowerCase();
    if (!name || aliases.has(key)) return;
    counts[kind] = (counts[kind] || 0) + 1;
    aliases.set(key, `${KINDS[kind]} ${counts[kind]}`);
  };
  // The characters of every dataset first, so a character who is also in someone's guild roster is still a character.
  for (const d of datasets) {
    add("person", d?.feed?.person);
    add("character", d?.feed?.player?.overview?.characterName);
  }
  for (const d of datasets) {
    const feed = d?.feed || {}, p = feed.player || {}, o = p.overview || {}, g = p.guild && typeof p.guild === "object" ? p.guild : {};
    add("guild", typeof o.guild === "string" ? o.guild : null);
    add("guild", g.name);
    for (const m of Array.isArray(g.members) ? g.members : []) add("member", m?.name);
    for (const m of Array.isArray(g.onlineMembers) ? g.onlineMembers : []) add("member", m);
    add("sietch", o.homeSietch?.name);
    for (const b of Array.isArray(p.bases) ? p.bases : []) add("base", b?.name);
    for (const v of Array.isArray(p.vehicles) ? p.vehicles : []) add("vehicle", v?.name);
  }
  return aliases;
}

const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// A function that swaps every whole-word occurrence of a name for its alias, longest names first.
export function masker(aliases) {
  const keys = [...aliases.keys()].sort((a, b) => b.length - a.length);
  if (!keys.length) return (text) => text;
  const re = new RegExp(`(?<![\\p{L}\\p{N}_])(?:${keys.map(escape).join("|")})(?![\\p{L}\\p{N}_])`, "giu");
  return (text) => String(text).replace(re, (m) => aliases.get(m.toLowerCase()) ?? m);
}

const LABELS = ["aria-label", "title"];
let mask = null, observer = null, hidden = false, known = new Map();

export const namesHidden = () => hidden;
// A string for a place the page cannot mask by itself (the document title).
export const maskText = (text) => (hidden && mask ? mask(text) : text);

function maskNode(node) {
  if (node.nodeType === Node.TEXT_NODE) {
    const next = mask(node.nodeValue);
    if (next !== node.nodeValue) node.nodeValue = next;
    return;
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return;
  for (const name of LABELS) {
    const value = node.getAttribute(name);
    if (value) {
      const next = mask(value);
      if (next !== value) node.setAttribute(name, next);
    }
  }
  for (const child of node.childNodes) maskNode(child);
}

function changed(mutations) {
  for (const m of mutations) {
    if (m.type === "childList") m.addedNodes.forEach(maskNode);
    else if (m.type === "characterData") maskNode(m.target);
    else if (m.type === "attributes") maskNode(m.target);
  }
}

// Remember the names of these datasets. Call again when the datasets change.
export function register(datasets) {
  known = collect(datasets);
}

// Turns hiding on or off for `root`. Off calls `redraw()`, which must draw the page again from the datasets.
export function setHidden(on, root, redraw) {
  if (on === hidden) return;
  hidden = on;
  if (on) {
    mask = masker(known);
    maskNode(root);
    document.title = mask(document.title);
    observer = new MutationObserver(changed); // anything drawn later is masked as it appears
    observer.observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: LABELS });
  } else {
    observer?.disconnect();
    observer = null;
    mask = null;
    redraw();
  }
}
