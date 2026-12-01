// The Activity tab for one character. Pure functions, no DOM. Whether the character is online and when it was last seen
// come from either source; the care package history only from a portal feed, so a console says it has none to give.
const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");

export function activity(player) {
  const o = player.overview && typeof player.overview === "object" ? player.overview : {};
  const care = player.carePackages && typeof player.carePackages === "object" && !Array.isArray(player.carePackages) ? player.carePackages : null;
  const history = care
    ? (Array.isArray(care.history) ? care.history : []).filter((r) => r && typeof r === "object").map((r) => ({ at: text(r.timestamp), kit: text(r.kitName) || "Care Package", status: text(r.status), summary: text(r.summary) }))
        .sort((a, b) => (Date.parse(b.at) || 0) - (Date.parse(a.at) || 0))
    : null;
  return {
    online: typeof o.online === "boolean" ? o.online : null,
    lastSeen: text(o.lastSeen),
    care: history === null ? null : { enabled: typeof care.enabled === "boolean" ? care.enabled : null, history },
  };
}
