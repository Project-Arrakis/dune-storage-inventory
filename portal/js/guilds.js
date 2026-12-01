// Guilds across characters. A guild is told apart by server and name, so two of the owner's characters in one guild share
// a card, and a guild of the same name on another server is another guild. Pure functions, no DOM.

import { NOT_REPORTED } from "./format.js";

const lower = (s) => String(s).toLowerCase();
const count = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? null : Number(v));
const name = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");

export function guilds(datasets) {
  const cards = new Map();
  const unguilded = [];
  for (const d of datasets) {
    const p = d.feed.player, character = p.overview.characterName || "Unknown player", server = d.feed.server.name || "Server";
    const g = p.guild && typeof p.guild === "object" ? p.guild : {};
    const guildName = name(g.name) || name(p.overview.guild);
    if (!guildName) { unguilded.push({ character, server }); continue; }
    const key = `${lower(server)}\u0000${lower(guildName)}`;
    if (!cards.has(key)) cards.set(key, { name: guildName, server, mine: [], members: null, onlineNames: null, total: null });
    const card = cards.get(key);
    card.mine.push({ character, role: name(g.role) });
    if (!card.members && Array.isArray(g.members) && g.members.length) card.members = g.members;
    if (!card.onlineNames && Array.isArray(g.onlineMembers)) card.onlineNames = g.onlineMembers.filter((n) => typeof n === "string");
    card.total = Math.max(card.total ?? 0, count(g.membershipCount) ?? 0) || card.total;
  }
  return {
    unguilded,
    cards: [...cards.values()].map((c) => {
      const members = c.members || [];
      const roles = new Map();
      // A console gives member names only: a role or a status that is not there is "not reported", never "Member" or "Offline".
      for (const m of members) if (name(m.role)) roles.set(name(m.role), (roles.get(name(m.role)) || 0) + 1);
      const known = members.filter((m) => name(m.status));
      const online = known.length ? known.filter((m) => m.status === "Online").length : c.onlineNames ? c.onlineNames.length : null;
      const mine = new Set(c.mine.map((m) => lower(m.character)));
      return {
        name: c.name, server: c.server, mine: c.mine,
        total: c.total ?? (members.length || null),
        online,
        roles: [...roles.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])),
        // other players: the portal shows these to the player; the page keeps them folded, and marks the owner's own
        roster: members.map((m) => ({ name: name(m.name) || "Unknown member", role: name(m.role) || NOT_REPORTED, level: count(m.level), status: name(m.status) || NOT_REPORTED, you: mine.has(lower(name(m.name))) })),
        onlineNames: members.length ? [] : c.onlineNames || [],
      };
    }), // in the order the characters come, so the first character's guild is first
  };
}
