// Plain formatting helpers. Pure functions, no DOM, so they are tested on their own.

export const NOT_REPORTED = "Not reported";

// A missing value (null, undefined, "") is "not reported", never zero: Number(null) would be 0.
const finite = (value) => (value == null || value === "" ? null : Number.isFinite(Number(value)) ? Number(value) : null);

export function number(value) {
  const n = finite(value);
  return n === null ? NOT_REPORTED : new Intl.NumberFormat("en-US").format(n);
}

// "0 d 5 h 40 m", the portal's own way of showing generator run time; zero or missing is "Empty".
export function runtime(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  if (!total) return "Empty";
  const d = Math.floor(total / 86400), h = Math.floor((total % 86400) / 3600), m = Math.floor((total % 3600) / 60);
  return `${d} d ${h} h ${String(m).padStart(2, "0")} m`;
}

// "212 h" or "45 m" for a number of seconds played.
export function playtime(seconds) {
  const s = finite(seconds);
  if (s === null || s < 0) return NOT_REPORTED;
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${number(h)} h` : `${m} m`;
}

// "14:32" in the viewer's own time zone; an unreadable value is "Not reported".
export function clock(iso) {
  const d = new Date(iso);
  if (!Number.isFinite(d.getTime())) return NOT_REPORTED;
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

// "2 min ago", "3 h ago", "4 d ago"; `now` is a parameter so a test can fix it.
export function ago(iso, now = Date.now()) {
  const t = new Date(iso).getTime();
  if (!Number.isFinite(t)) return NOT_REPORTED;
  const min = Math.max(0, Math.floor((now - t) / 60000));
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const hours = Math.floor(min / 60);
  return hours < 24 ? `${hours} h ago` : `${Math.floor(hours / 24)} d ago`;
}

// "in 5 d 14 h", "in 3 h 20 min", "in 12 min", "ended": the time left to a moment; `now` is a parameter so a test can fix it.
export function until(iso, now = Date.now()) {
  const t = new Date(iso).getTime();
  if (!Number.isFinite(t)) return NOT_REPORTED;
  const min = Math.floor((t - now) / 60000);
  if (min < 1) return "ended";
  if (min < 60) return `in ${min} min`;
  const hours = Math.floor(min / 60);
  if (hours < 24) return `in ${hours} h ${min % 60} min`;
  return `in ${Math.floor(hours / 24)} d ${hours % 24} h`;
}

export function coordinates(x, y) {
  const a = finite(x), b = finite(y);
  if (a === null || b === null) return NOT_REPORTED;
  return `${number(Math.round(a))} / ${number(Math.round(b))}`;
}

// "06:32" for today, "28 Nov 06:32" for an earlier day, so an old snapshot is never read as today's.
export function stamp(iso, now = Date.now()) {
  const d = new Date(iso);
  if (!Number.isFinite(d.getTime())) return NOT_REPORTED;
  const sameDay = d.toDateString() === new Date(now).toDateString();
  return sameDay ? clock(iso) : `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })} ${clock(iso)}`;
}

// "28 Nov 2026, 10:12": the day with its year, for a list of events that may be old.
export function dated(iso) {
  const d = new Date(iso == null || iso === "" ? NaN : iso); // new Date(null) is 1970, which is not a time that was reported
  if (!Number.isFinite(d.getTime())) return NOT_REPORTED;
  return `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}, ${clock(iso)}`;
}

// True when a snapshot is more than a day old.
export const isOld = (iso, now = Date.now()) => now - new Date(iso).getTime() > 24 * 3600 * 1000;

// A status word gets a colour only when its meaning is plain; any other word stays neutral. The word is always shown. One table for
// the server, the maps, the market and the care packages. A word must start with the plain word (so "Upgrading" is not "up"), and the
// bad words are tested first ("Unsold", "Not sold", "Incomplete", "Undelivered" are not good).
const BAD_WORD = /^(not\b|unsold|undeliver|incomplete|fail|error|reject|cancel|expire|refus|stopped|offline|down\b)/;
const GOOD_WORD = /^(ok\b|ready\b|running\b|online\b|up\b|sold\b|success|complete|deliver|bought\b)/;
export const statusTone = (word) => { const w = String(word || "").trim().toLowerCase(); return BAD_WORD.test(w) ? "bad" : GOOD_WORD.test(w) ? "ok" : ""; };
