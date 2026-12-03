// The update banner (issue 104). On the hosted portal, opening the page can ask the collector for a newer snapshot of the player's data; the
// profile then says `sync` (see parseSync in profile.js). While a newer snapshot is being made the page says so, shows which snapshot it is
// looking at, polls the profile for the answer and, when a newer snapshot arrives, offers one button to show it. Nothing is stored in the
// browser, and the only request is a GET of the profile at this page's own address. With no `sync` in the profile (the local build, the
// sample, an older pilot) none of this runs.
import { h } from "./dom.js";
import { stamp } from "./format.js";

export const POLL_UPDATING_MS = 20000; // the collector's reads are rate limited, so this is a moderate pace
export const POLL_DELAYED_MS = 60000;  // a late update may still arrive: keep looking, more slowly

const when = (iso) => (iso ? stamp(iso) : "a time that is not reported");

// The banner's words for a sync state; null when nothing is to be said (current, or nothing known).
export function words(sync) {
  if (!sync) return null;
  if (sync.state === "updating") return `Updating your data. You are looking at the snapshot from ${when(sync.snapshotAt)}. This takes a few minutes.`;
  if (sync.state === "delayed") return `Your update is taking longer than expected. You are looking at the snapshot from ${when(sync.snapshotAt)}.`;
  return null;
}

// What a reading of the profile means for a page that is showing the snapshot `shown` (an ISO time or null):
//   { kind: "banner", sync }  an update is being made, or is late
//   { kind: "updated" }       the state is current and the snapshot is newer than the one shown
//   { kind: "none" }          nothing to say (current and the same, or no sync in the profile)
export function decide(shown, now) {
  if (!now) return { kind: "none" };
  if (now.state === "updating" || now.state === "delayed") return { kind: "banner", sync: now };
  const a = shown ? Date.parse(shown) : NaN, b = now.snapshotAt ? Date.parse(now.snapshotAt) : NaN;
  return Number.isFinite(b) && (!Number.isFinite(a) || b > a) ? { kind: "updated" } : { kind: "none" };
}

// The delay before the next poll, or null when none is needed.
export const pollDelay = (sync) => (sync && sync.state === "updating" ? POLL_UPDATING_MS : sync && sync.state === "delayed" ? POLL_DELAYED_MS : null);

// Runs the banner in `host` (an empty element). `read()` gives the profile's {sync} or null; `reload()` shows the newer data and gives its
// {sync}; `say(text)` announces. Returns { begin(sync), stop() }.
export function createSync({ host, read, reload, say, focus = () => {}, schedule = (fn, ms) => setTimeout(fn, ms), cancel = (t) => clearTimeout(t), hidden = () => document.hidden }) {
  let shown = null, timer = null, text = "", running = false, delay = null, gen = 0; // gen: an answer to a poll that was stopped meanwhile is dropped

  function paint(kind, message, button) {
    if (kind === "none") { host.replaceChildren(); text = ""; return; }
    host.replaceChildren(h("div", { class: `alert sync-${kind}` }, h("span", { class: "chip cut" }, "Update"), h("span", null, message), ...(button ? [button] : [])));
    if (message !== text) { text = message; say(message); } // said once, not at every poll
  }

  function show(d, failed) {
    if (d.kind === "banner") return paint("banner", words(d.sync));
    if (d.kind !== "updated") return paint("none");
    const button = h("button", { type: "button", class: "btn cut", id: "sync-show" }, "Show the new data");
    button.addEventListener("click", async () => {
      button.disabled = true;
      let next;
      try { next = await reload(); } catch { return show(d, true); }
      begin(next ? next.sync : null);
      focus();
    });
    paint("updated", failed ? "The new data could not be read. Try again." : "Updated. A newer snapshot of your data is ready.", button);
  }

  function tick() {
    timer = null;
    if (!running) return;
    if (hidden()) return arm(delay); // a hidden page does not ask
    const mine = gen;
    Promise.resolve(read()).then((got) => {
      if (!running || mine !== gen) return;
      if (!got) return arm(delay); // a poll that failed changes nothing: the banner stays and the next one tries again, at the same pace
      const d = decide(shown, got.sync);
      show(d);
      if (d.kind === "banner") { delay = pollDelay(got.sync); arm(delay); } else running = false; // an answer ends the polling
    }, () => { if (running && mine === gen) arm(delay); });
  }
  function arm(ms) { if (running && ms !== null && timer === null) timer = schedule(tick, ms); }

  function begin(sync) {
    stop();
    shown = sync ? sync.snapshotAt : null;
    const d = decide(shown, sync);
    show(d);
    running = d.kind === "banner";
    delay = pollDelay(sync);
    if (running) arm(delay);
  }
  function stop() { gen += 1; running = false; if (timer !== null) { cancel(timer); timer = null; } }
  return { begin, stop };
}
