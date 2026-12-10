// The page's only network access: it reads the profile and the datasets it names, from this same server.
import { parseFeed } from "./feed.js";
import { parseProfile } from "./profile.js";

async function get(base, name) {
  const response = await fetch(base + name, { cache: "no-store", credentials: "omit" });
  if (!response.ok) throw Object.assign(new Error(String(response.status)), { status: response.status, retryAfter: Number(response.headers.get("Retry-After")) || 0 });
  return response.text();
}

// Returns { datasets: [{ id, feed }], failed: [file name], total }. A dataset that cannot be read is listed, not a stop.
// Throws an error with `missing: true` when there is no profile at all (nothing fetched yet).
export async function loadAll(base) {
  let text;
  try {
    text = await get(base, "profile.json");
  } catch (e) {
    throw Object.assign(new Error(e.status === 404 ? "No portal data yet." : "The portal data list could not be read."), { missing: e.status === 404 });
  }
  const profile = parseProfile(text);
  if (!profile.ok) throw new Error(profile.error);
  const datasets = [], failed = [];
  for (const [n, file] of profile.files.entries()) {
    try {
      const parsed = parseFeed(await get(base, file));
      if (parsed.ok) datasets.push({ id: `d${n + 1}`, feed: parsed.feed });
      else failed.push(file);
    } catch {
      failed.push(file);
    }
  }
  return { datasets, failed, total: profile.files.length, sync: profile.sync };
}

// The Appearance tab's answer for one dataset (d1, d2, ...), as text: the same server, a GET, at the dataset's own address (js/appearanceview.js reads it
// when the tab is opened). It goes through get() so this file stays the page's one fetch.
export async function loadAppearance(base, id) {
  if (!/^d[1-9][0-9]?$/.test(id)) throw new Error("not a dataset");
  return get(base, `${id}/appearance.json`);
}

// Reads the profile again, only for what it says about the snapshot (the update banner polls with this). A GET of this same server, like the
// rest. It throws when the profile cannot be read (the error carries the answer's status and Retry-After, if there was one), so the banner
// can tell a session that ended (401, 403, 404) from a portal that cannot be reached, and back off (issue 338).
export async function readSync(base) {
  const profile = parseProfile(await get(base, "profile.json"));
  if (!profile.ok) throw new Error(profile.error);
  return { sync: profile.sync };
}
