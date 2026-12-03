// The profile is the list of datasets the page may show, written by tools/build_portal.py. The page takes file
// names only from here, and only plain ones: it never lists a folder or builds a name of its own.

const FILE = /^[A-Za-z0-9]{1,16}\.json$/;
export const MAX_DATASETS = 50;

// What the profile says about the snapshot (issue 104, hosted portal only): { state: "current" | "updating" | "delayed", snapshotAt: ISO time or
// null, requestedAt: ISO time or null }. Anything else (no `sync`, an unknown state, not an object) is null and the page treats it as current:
// no banner. A time that is not a valid date is null, never a made-up time.
const SYNC_STATES = ["current", "updating", "delayed"];
const iso = (v) => (typeof v === "string" && Number.isFinite(Date.parse(v)) ? v : null);
export function parseSync(v) {
  if (!v || typeof v !== "object" || Array.isArray(v) || !SYNC_STATES.includes(v.state)) return null;
  return { state: v.state, snapshotAt: iso(v.snapshotAt), requestedAt: iso(v.requestedAt) };
}

// Returns { ok: true, files: [name, ...], sync } or { ok: false, error }.
export function parseProfile(text) {
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    return { ok: false, error: "The portal data list is not valid JSON." };
  }
  const list = body && typeof body === "object" ? body.datasets : null;
  if (!Array.isArray(list)) return { ok: false, error: "The portal data list has no `datasets`." };
  const files = [];
  for (const entry of list.slice(0, MAX_DATASETS)) {
    const file = entry && typeof entry === "object" ? entry.file : null;
    if (typeof file === "string" && FILE.test(file) && file !== "profile.json" && !files.includes(file)) files.push(file);
  }
  return { ok: true, files, sync: parseSync(body.sync) };
}
