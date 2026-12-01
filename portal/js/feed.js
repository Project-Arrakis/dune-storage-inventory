// Reading a saved Player Portal feed. The text is parsed as JSON and checked here; nothing in it is ever
// run, and the page shows its strings only as text. Pure functions: no DOM, no network.

export const MAX_BYTES = 20 * 1024 * 1024;

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

// Returns { ok: true, feed } or { ok: false, error }. The feed is normalised to
// { server: { name }, person, observedAt, playtimeSeconds, mapEnabled, player }.
export function parseFeed(text) {
  if (typeof text !== "string" || !text.trim()) return fail("The file is empty.");
  if (text.length > MAX_BYTES) return fail("The file is larger than 20 MB, so it is not a portal feed.");
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    return fail("The file is not valid JSON.");
  }
  if (!isObject(body)) return fail("The feed must be a JSON object.");
  // The portal wraps the player's data in `player`; the storage tools also accept the bare player object.
  const player = isObject(body.player) ? body.player : isObject(body.overview) ? body : null;
  if (!player) return fail("This does not look like a Player Portal feed: no `player` object.");
  if (!isObject(player.overview)) return fail("This feed has no `player.overview`, so there is no character to show.");
  const wrapped = player !== body;
  return {
    ok: true,
    feed: {
      server: { name: str(wrapped && isObject(body.server) ? body.server.name : player.serverInfo?.name) },
      person: str(wrapped ? body.person : "").slice(0, 40), // the owner's own key for one character across servers
      observedAt: str(wrapped ? body.observedAt : ""),
      playtimeSeconds: body.playtimeSeconds != null && body.playtimeSeconds !== "" && Number.isFinite(Number(body.playtimeSeconds)) ? Number(body.playtimeSeconds) : null, // null is not zero
      mapEnabled: wrapped ? body.mapEnabled !== false : true,
      player,
    },
  };
}

const fail = (error) => ({ ok: false, error });
const str = (v) => (typeof v === "string" ? v : "");
