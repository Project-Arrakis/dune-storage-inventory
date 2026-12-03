// Hide names, for screenshots. Character, guild, member, base, Sietch, vehicle, server and person names found in the
// datasets are replaced by plain aliases ("Character #1", "Base #2") in the text and in the labels of the page, and the page
// is drawn again from the datasets when the switch goes off, so no real name has to be kept anywhere while they are hidden.
// Text marked data-private (the server's message of the day, which may name anyone) is replaced as a whole.
// Nothing is stored: a reload shows names again. Coordinates are not names and are not hidden.
import { kind as pretty, vehicleKind, vehicleLabel } from "./character.js";

const KINDS = { person: "Person", character: "Character", guild: "Guild", member: "Member", sietch: "Sietch", base: "Base", container: "Container", vehicle: "Vehicle", server: "Server" };
// Words the page itself uses: a thing that is named like one of these is not hidden (it would rewrite the page's own text).
const GENERIC = new Set(["base", "container", "vehicle", "you", "server", "character", "guild", "member", "sietch", "person"]);
export const PRIVATE = "Hidden while names are hidden.";

const nameOf = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");

// The names in `datasets` ([{ feed }]) as Map(name -> alias), under the name as written and in lower case. The first sight
// of a name decides its alias, and an alias is never also a name, so hiding twice gives the same text.
export function collect(datasets) {
  const aliases = new Map(), counts = {};
  const add = (kind, value, own) => {
    const name = nameOf(value), key = name.toLowerCase();
    if (!name || GENERIC.has(key) || (own && own.has(key)) || aliases.has(key)) return;
    let alias;
    do { counts[kind] = (counts[kind] || 0) + 1; alias = `${KINDS[kind]} #${counts[kind]}`; } while (aliases.has(alias.toLowerCase()));
    aliases.set(key, alias);
    aliases.set(name, alias);
  };
  // The characters of every dataset first, so a character who is also in someone's guild roster is still a character.
  for (const d of datasets) {
    add("person", d?.feed?.person);
    add("character", d?.feed?.player?.overview?.characterName);
  }
  for (const d of datasets) {
    const feed = d?.feed || {}, p = feed.player || {}, o = p.overview || {}, g = p.guild && typeof p.guild === "object" ? p.guild : {};
    add("server", feed.server?.name);
    add("server", p.serverInfo?.name);
    add("guild", typeof o.guild === "string" ? o.guild : null);
    add("guild", g.name);
    for (const m of Array.isArray(g.members) ? g.members : []) add("member", m?.name);
    for (const m of Array.isArray(g.onlineMembers) ? g.onlineMembers : []) add("member", m);
    add("sietch", o.homeSietch?.name);
    for (const b of Array.isArray(p.bases) ? p.bases : []) add("base", b?.name);
    for (const b of Array.isArray(p.storage?.bases) ? p.storage.bases : []) { add("base", b?.name); add("sietch", b?.sietch);
      for (const c of Array.isArray(b?.containers) ? b.containers : []) { const type = nameOf(c?.type).toLowerCase(); add("container", c?.name, new Set([type, pretty(nameOf(c?.type)).toLowerCase()])); } // a box named like its own type is just the type
    } // the Storage tab names them too
    for (const v of Array.isArray(p.vehicles) ? p.vehicles : []) {
      const type = nameOf(v?.type).toLowerCase(), shown = pretty(nameOf(v?.type)).toLowerCase(), named = vehicleKind(nameOf(v?.type)).toLowerCase();
      add("vehicle", v?.name, new Set([type, shown, named]));
      add("vehicle", vehicleLabel(v || {}), new Set([type, shown, named])); // the name as shown when the source name was a blueprint key // a vehicle named like its own type is just the type
    }
  }
  return aliases;
}

const WORD = /[\p{L}\p{N}_]/u; // a fixed pattern: no pattern is ever built from a name
const before = (text, i) => {
  if (i <= 0) return "";
  const low = text.charCodeAt(i - 1);
  return low >= 0xdc00 && low <= 0xdfff && i > 1 ? text.slice(i - 2, i) : text[i - 1];
};
const after = (text, j) => (j >= text.length ? "" : String.fromCodePoint(text.codePointAt(j)));

// A function that swaps every whole-word occurrence of a name for its alias, longest first, case ignored. Aliases are
// keys too and map to themselves, so a second pass over already hidden text changes nothing. It scans the text itself
// instead of building a regular expression from the names.
// The names are kept in a prefix tree, one step per character with case folded, so a place in the text is compared with the
// few names that start the same way and not with every name (a page with a thousand named things stays quick). The tree only
// finds candidates; each one is still checked with the exact comparison below.
const fold = (unit) => unit.toLowerCase().replace("ς", "σ");
function tree(keys) {
  const root = { next: new Map(), ends: [] };
  for (const e of keys) {
    let node = root;
    for (const ch of e.k) { // by character, not by UTF-16 unit, so letters outside the basic plane fold too
      const label = fold(ch);
      let child = node.next.get(label);
      if (!child) node.next.set(label, (child = { next: new Map(), ends: [] }));
      node = child;
    }
    node.ends.push(e);
  }
  return root;
}
function candidates(root, text, i) {
  const found = [];
  let node = root;
  for (let j = i; j < text.length;) {
    const ch = String.fromCodePoint(text.codePointAt(j));
    node = node.next.get(fold(ch));
    if (!node) break;
    j += ch.length;
    if (node.ends.length) found.push(...node.ends);
  }
  return found.sort((a, b) => b.k.length - a.k.length); // the longest first
}

export function masker(aliases) {
  const keys = [...new Set([...aliases.keys(), ...aliases.values()])].sort((a, b) => b.length - a.length)
    .map((k) => ({ k, lower: k.toLowerCase() }));
  if (!keys.length) return (text) => text;
  const root = tree(keys);
  return (input) => {
    const text = String(input);
    let out = "", i = 0;
    while (i < text.length) {
      let hit = null;
      if (!WORD.test(before(text, i))) {
        for (const e of candidates(root, text, i)) {
          const piece = text.substr(i, e.k.length);
          if (piece.length === e.k.length && (piece === e.k || piece.toLowerCase() === e.lower) && !WORD.test(after(text, i + e.k.length))) { hit = e; break; }
        }
      }
      if (hit) {
        out += aliases.get(hit.k) ?? aliases.get(hit.lower) ?? text.substr(i, hit.k.length);
        i += hit.k.length;
      } else {
        out += text[i];
        i += 1;
      }
    }
    return out;
  };
}

const IDREFS = new Set(["aria-labelledby", "aria-controls", "aria-describedby", "aria-owns", "aria-activedescendant", "aria-flowto", "aria-details", "aria-errormessage"]);
let mask = null, observer = null, hidden = false, known = new Map(), watched = null;

export const namesHidden = () => hidden;
// A string for a place the page cannot mask by itself (the document title).
export const maskText = (text) => (hidden && mask ? mask(text) : text);

function maskAttributes(el) {
  for (const attr of [...el.attributes]) {
    if (attr.name !== "title" && !(attr.name.startsWith("aria-") && !IDREFS.has(attr.name))) continue;
    const next = mask(attr.value);
    if (next !== attr.value) el.setAttribute(attr.name, next);
  }
}

function maskNode(node) {
  if (node.nodeType === Node.TEXT_NODE) {
    const next = mask(node.nodeValue);
    if (next !== node.nodeValue) node.nodeValue = next;
    return;
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return;
  maskAttributes(node);
  if (node.hasAttribute("data-private")) {
    if (node.textContent !== PRIVATE) node.textContent = PRIVATE;
    return;
  }
  for (const child of node.childNodes) maskNode(child);
}

function changed(mutations) {
  for (const m of mutations) {
    if (m.type === "childList") m.addedNodes.forEach(maskNode);
    else if (m.type === "characterData") maskNode(m.target);
    else if (m.type === "attributes") maskAttributes(m.target);
  }
}

// Remember the names of these datasets. Call again when the datasets change.
export function register(datasets) {
  known = collect(datasets);
  // New data while the names are hidden: the mask is built again from the new names and the page is masked once more, so a name that only the
  // new snapshot has (a new base, a new guild member) is never shown in clear.
  if (hidden && watched) {
    mask = masker(known);
    maskNode(watched);
    document.title = mask(document.title);
  }
}

// Turns hiding on or off for `root`. Off calls `redraw()`, which must draw the page again from the datasets.
export function setHidden(on, root, redraw) {
  if (on === hidden) return;
  hidden = on;
  if (on) {
    mask = masker(known);
    watched = root;
    maskNode(root);
    document.title = mask(document.title);
    observer = new MutationObserver(changed); // anything drawn later is masked as it appears
    observer.observe(root, { subtree: true, childList: true, characterData: true, attributes: true });
  } else {
    observer?.disconnect();
    observer = null;
    mask = null;
    watched = null;
    redraw();
  }
}
