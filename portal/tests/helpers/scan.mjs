// The identifier and secret scan (issue 134), for answers and for text. The rules are in ../fixtures/scan-rules.json, the file the Python scan (tests/portal_scan.py) reads too.
// scanAnswer(value) walks a JSON value and returns the findings, each { where, rule, sample }: where is a path such as $.tasks[3].player_id, rule says what matched, sample is a short cut of
// the matching text (never more than 24 characters, so a failure message does not itself print a whole secret). An empty list is a clean answer.
import { readFileSync } from "node:fs";

export const RULES = JSON.parse(readFileSync(new URL("../fixtures/scan-rules.json", import.meta.url), "utf8"));
const compiled = RULES.values.map((r) => ({ name: r.name, binary: !!r.binary, re: new RegExp(r.pattern, (r.flags || "").replace("g", "") + "g") }));
const norm = (k) => String(k).toLowerCase().replace(/[^a-z0-9]/g, "");
const IDENT = new Set(RULES.identityKeys), SECRET = new Set(RULES.secretKeys);
const cut = (s) => (s.length > 24 ? s.slice(0, 21) + "..." : s);

/** The rule a key breaks, or null. */
export function keyRule(key) {
  const n = norm(key);
  if (!n) return null;
  if (IDENT.has(n) || RULES.identitySuffixes.some((s) => n.endsWith(s))) return "identity key";
  if (SECRET.has(n) || RULES.secretSuffixes.some((s) => n.endsWith(s))) return "secret key";
  return null;
}

/** Every value rule that matches the text, as [{ rule, sample }]. With binary set, only the rules that also apply to the bytes of a picture or a font. */
export function valueFindings(text, { binary = false } = {}) {
  const out = [];
  for (const r of compiled) {
    if (binary && !r.binary) continue;
    r.re.lastIndex = 0;
    const m = r.re.exec(text);
    if (m) out.push({ rule: r.name, sample: cut(m[0]) });
  }
  return out;
}

export function scanAnswer(value, where = "$") {
  const out = [];
  const visit = (v, at) => {
    if (Array.isArray(v)) return v.forEach((x, i) => visit(x, `${at}[${i}]`));
    if (v && typeof v === "object") {
      for (const k of Object.keys(v)) {
        const rule = keyRule(k);
        if (rule) out.push({ where: `${at}.${k}`, rule, sample: cut(k) });
        for (const f of valueFindings(k)) out.push({ where: `${at}.${k} (the key)`, ...f });
        visit(v[k], `${at}.${k}`);
      }
      return;
    }
    for (const f of valueFindings(typeof v === "string" ? v : String(v))) out.push({ where: at, ...f });
  };
  visit(value, where);
  return out;
}

// ---- the position rule: a dataset keeps no position of any kind (decision 2026-12-03). Separate from scanAnswer: it is run over datasets, not over the adapter's answers (the Landsraad answer
// carries the editor's fixed map pins of the Houses, which are facts of the map and not a player's place).
const POS_KEYS = new Set(RULES.positionKeys);
const posValues = RULES.positionValues.map((r) => ({ name: r.name, re: new RegExp(r.pattern, (r.flags || "").replace("g", "")) }));

export function positionFindings(value, where = "$") {
  const out = [];
  const text = (t, at) => { for (const r of posValues) { const m = r.re.exec(t); if (m) out.push({ where: at, rule: r.name, sample: cut(m[0]) }); } };
  const visit = (v, at) => {
    if (Array.isArray(v)) return v.forEach((x, i) => visit(x, `${at}[${i}]`));
    if (v && typeof v === "object") {
      for (const k of Object.keys(v)) {
        if (POS_KEYS.has(norm(k))) out.push({ where: `${at}.${k}`, rule: "position key", sample: cut(k) });
        text(k, `${at}.${k} (the key)`);
        visit(v[k], `${at}.${k}`);
      }
      return;
    }
    if (typeof v === "string") text(v, at);
  };
  visit(value, where);
  return out;
}

// What the position tests plant: odd numbers that appear nowhere else, so a copy of one anywhere is found by value.
export const POSITION_SENTINELS = ["987654", "876543", "765432"];
export function plantPosition(v) {
  if (Array.isArray(v)) return v.map(plantPosition);
  if (v && typeof v === "object") {
    const o = {};
    for (const k of Object.keys(v)) o[k] = plantPosition(v[k]);
    return Object.assign(o, { x: 987654.25, y: -876543.5, z: 765432.75, position: { x: 987654.25, y: -876543.5 }, coordinates: [987654.25, -876543.5], posX: 987654.25, lat: 765432.75, location: "987654, -876543" });
  }
  return v;
}
