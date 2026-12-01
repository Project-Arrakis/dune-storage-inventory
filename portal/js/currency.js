// Currency across characters: Solaris and Intel per character, per server, per person and combined. Pure functions, no DOM.
// Solaris and Intel are never added to each other, and nothing here puts a price on items.

const num = (v) => (v == null || v === "" ? null : Number.isFinite(Number(v)) ? Number(v) : null);

// null when none of the values was reported, so "not reported" is never shown as zero.
const sum = (values) => {
  const known = values.filter((v) => v !== null);
  return known.length ? known.reduce((a, b) => a + b, 0) : null;
};

const lower = (s) => String(s).toLowerCase();

// One row per character per server. `person` is the owner's own key when there is one; otherwise the name groups them.
export function rowsOf(datasets) {
  return datasets.map((d) => {
    const w = d.feed.player.wallet || {};
    const character = d.feed.player.overview.characterName || "Unknown player";
    return {
      id: d.id, character, server: d.feed.server.name || "Server", observedAt: d.feed.observedAt,
      person: d.feed.person || "", solaris: num(w.solaris), intel: num(w.intel),
    };
  });
}

function group(rows, keyOf, labelOf) {
  const groups = new Map();
  for (const r of rows) {
    const key = keyOf(r);
    if (!groups.has(key)) groups.set(key, { label: labelOf(r), rows: [] });
    groups.get(key).rows.push(r);
  }
  return [...groups.values()].map((g) => ({
    label: g.label, rows: g.rows, characters: g.rows.length,
    servers: [...new Set(g.rows.map((r) => r.server))],
    solaris: sum(g.rows.map((r) => r.solaris)), intel: sum(g.rows.map((r) => r.intel)),
  }));
}

export function currency(datasets) {
  const rows = rowsOf(datasets);
  const byServer = group(rows, (r) => lower(r.server), (r) => r.server);
  const byPerson = group(rows, (r) => (r.person ? `p:${lower(r.person)}` : `n:${lower(r.character)}`), (r) => r.person || r.character)
    .map((g) => ({ ...g, byName: !g.rows[0].person }));
  return {
    rows, byServer, byPerson,
    combined: { solaris: sum(rows.map((r) => r.solaris)), intel: sum(rows.map((r) => r.intel)) },
    unreported: rows.filter((r) => r.solaris === null && r.intel === null).length,
    // people only get their own table when it tells something the character table does not: someone appears twice
    showPeople: byPerson.some((g) => g.characters > 1),
  };
}
