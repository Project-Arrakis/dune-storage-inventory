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
