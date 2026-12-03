import test from "node:test";
import assert from "node:assert/strict";
import { parseSync, parseProfile } from "../js/profile.js";
import { words, decide, pollDelay, POLL_UPDATING_MS, POLL_DELAYED_MS } from "../js/sync.js";

const A = "2026-11-30T14:32:00+00:00", B = "2026-12-03T09:15:00+00:00";

test("the profile's sync is read as a closed set of states, and anything else is no sync at all", () => {
  assert.deepEqual(parseSync({ state: "updating", snapshotAt: A, requestedAt: B }), { state: "updating", snapshotAt: A, requestedAt: B });
  assert.deepEqual(parseSync({ state: "current", snapshotAt: A }), { state: "current", snapshotAt: A, requestedAt: null });
  assert.deepEqual(parseSync({ state: "delayed", snapshotAt: "nonsense", requestedAt: 5 }), { state: "delayed", snapshotAt: null, requestedAt: null }); // never a made-up time
  for (const bad of [undefined, null, "updating", 3, [], ["updating"], {}, { state: "mystery" }, { state: "UPDATING" }, { snapshotAt: A }]) assert.equal(parseSync(bad), null, JSON.stringify(bad));
});

test("a profile carries its sync, and an old profile without one has none", () => {
  const files = [{ id: "d1", file: "d1.json" }];
  assert.equal(parseProfile(JSON.stringify({ datasets: files })).sync, null);
  assert.deepEqual(parseProfile(JSON.stringify({ datasets: files, sync: { state: "updating", snapshotAt: A } })).sync, { state: "updating", snapshotAt: A, requestedAt: null });
});

test("the banner's words are the agreed ones, name the snapshot, and say nothing when current", () => {
  assert.match(words({ state: "updating", snapshotAt: A }), /^Updating your data\. You are looking at the snapshot from .+\. This takes a few minutes\.$/);
  assert.match(words({ state: "delayed", snapshotAt: A }), /^Your update is taking longer than expected\. You are looking at the snapshot from .+\.$/);
  assert.match(words({ state: "updating", snapshotAt: null }), /snapshot from a time that is not reported\./);
  assert.equal(words({ state: "current", snapshotAt: A }), null);
  assert.equal(words(null), null);
});

test("what a reading means: a banner while updating or late, Updated only for a newer snapshot, nothing otherwise", () => {
  assert.deepEqual(decide(A, { state: "updating", snapshotAt: A }).kind, "banner");
  assert.deepEqual(decide(A, { state: "delayed", snapshotAt: A }).kind, "banner");
  assert.equal(decide(A, { state: "current", snapshotAt: B }).kind, "updated");
  assert.equal(decide(A, { state: "current", snapshotAt: A }).kind, "none"); // the ask ran out and nothing came: no "Updated"
  assert.equal(decide(B, { state: "current", snapshotAt: A }).kind, "none"); // an older one is never "newer"
  assert.equal(decide(A, { state: "current", snapshotAt: null }).kind, "none");
  assert.equal(decide(A, null).kind, "none");
  assert.equal(decide(null, { state: "current", snapshotAt: B }).kind, "updated"); // nothing was known before: what arrived is new
});

test("polling: every 20 seconds while updating, slower when late, none when current or unknown", () => {
  assert.equal(pollDelay({ state: "updating" }), POLL_UPDATING_MS);
  assert.equal(POLL_UPDATING_MS, 20000);
  assert.equal(pollDelay({ state: "delayed" }), POLL_DELAYED_MS);
  assert.equal(pollDelay({ state: "current" }), null);
  assert.equal(pollDelay(null), null);
});
