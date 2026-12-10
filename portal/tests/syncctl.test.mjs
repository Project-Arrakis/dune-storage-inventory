import test from "node:test";
import assert from "node:assert/strict";

// A very small stand-in for the DOM: enough for dom.js's h() and for the banner's host.
class FakeNode {}
class FakeText extends FakeNode { constructor(t) { super(); this.t = t; } get text() { return this.t; } }
class FakeEl extends FakeNode {
  constructor(tag) { super(); this.tag = tag; this.attrs = {}; this.kids = []; this.listeners = {}; this.disabled = false; }
  setAttribute(k, v) { this.attrs[k] = v; }
  append(...c) { this.kids.push(...c); }
  replaceChildren(...c) { this.kids = c; }
  addEventListener(t, f) { this.listeners[t] = f; }
  get text() { return this.kids.map((k) => k.text).join(" "); }
  find(tag) { return this.kids.flatMap((k) => (k instanceof FakeEl ? (k.tag === tag ? [k] : k.find(tag)) : [])); }
}
globalThis.Node = FakeNode;
globalThis.document = { createElement: (t) => new FakeEl(t), createTextNode: (t) => new FakeText(t) };
const { createSync, POLL_UPDATING_MS, POLL_DELAYED_MS, FAILS_SHOWN, FAILS_STOP, MAX_WAIT_MS } = await import("../js/sync.js");

const A = "2026-11-30T14:32:00+00:00", B = "2026-12-03T09:15:00+00:00";
const sy = (state, snapshotAt = A) => ({ state, snapshotAt, requestedAt: null });

// a scheduler that runs nothing until told: the test decides when a poll fires
function rig(readings, extra = {}) {
  const host = new FakeEl("div"), said = [], timers = new Map(); let id = 0, reads = 0, hidden = false, reloads = 0;
  const ctl = createSync({
    host, say: (t) => said.push(t), hidden: () => hidden,
    // "fail": nothing readable came back; "throw": the request failed with no answer; a number: the server answered with that status (and a Retry-After, if `retry` has one)
    read: async () => {
      const r = readings[Math.min(reads++, readings.length - 1)];
      if (typeof r === "number") return Promise.reject(Object.assign(new Error(String(r)), { status: r, retryAfter: extra.retry || 0 }));
      return r === "fail" ? null : r === "throw" ? Promise.reject(new Error("x")) : { sync: r };
    },
    reload: async () => { reloads++; if (extra.failReload && reloads === 1) throw new Error("no"); return { sync: extra.after ?? sy("current", B) }; },
    focus: () => said.push("focus"),
    schedule: (fn, ms) => { timers.set(++id, { fn, ms }); return id; }, cancel: (t) => timers.delete(t),
  });
  const next = async () => { const [k, t] = [...timers][0]; timers.delete(k); t.fn(); await new Promise((r) => setTimeout(r, 0)); return t.ms; };
  return { host, said, timers, ctl, next, set hidden(v) { hidden = v; }, get reads() { return reads; } };
}

test("updating arms one 20 s timer, says the words once, and a current-and-same answer clears it and stops", async () => {
  const r = rig([sy("updating"), sy("updating"), sy("current", A)]);
  r.ctl.begin(sy("updating"));
  assert.equal(r.timers.size, 1);
  assert.match(r.host.text, /Updating your data/);
  assert.equal(r.said.length, 1);
  assert.equal(await r.next(), POLL_UPDATING_MS);
  assert.equal(r.said.length, 1); // the same words are not said again at each poll
  assert.equal(r.timers.size, 1);
  await r.next();
  assert.match(r.host.text, /Updating/);
  await r.next();
  assert.equal(r.host.text, ""); // the ask ran out and nothing came
  assert.equal(r.timers.size, 0); // an answer ends the polling
});

test("late is polled every 60 s, a failed read leaves the banner and doubles the wait, and a hidden page does not ask", async () => {
  const r = rig(["fail", "throw", sy("delayed"), sy("delayed")]);
  r.ctl.begin(sy("delayed"));
  assert.equal([...r.timers.values()][0].ms, POLL_DELAYED_MS);
  assert.equal(await r.next(), POLL_DELAYED_MS); // the first read fails: the banner stays
  assert.match(r.host.text, /taking longer than expected/);
  assert.equal([...r.timers.values()][0].ms, POLL_DELAYED_MS * 2); // and the next try waits twice as long (issue 338)
  assert.equal(await r.next(), POLL_DELAYED_MS * 2); // a read that throws
  assert.equal([...r.timers.values()][0].ms, POLL_DELAYED_MS * 4);
  assert.equal(await r.next(), POLL_DELAYED_MS * 4);
  assert.equal([...r.timers.values()][0].ms, POLL_DELAYED_MS); // an answer that works: the pace is the poll's own again
  assert.doesNotMatch(r.host.text, /No contact|Signed out/); // two failures in a row say nothing yet
  r.hidden = true;
  const before = r.reads;
  await r.next();
  assert.equal(r.reads, before); // a hidden page does not ask
  assert.equal(r.timers.size, 1); // and keeps looking once it is shown again
});

test("a newer snapshot offers one button; it shows the data, ends the polling, and a double click does nothing twice", async () => {
  const r = rig([sy("current", B)]);
  r.ctl.begin(sy("updating"));
  await r.next();
  assert.match(r.host.text, /^Update\s+Updated\./);
  const buttons = r.host.find("button");
  assert.equal(buttons.length, 1);
  assert.equal(r.timers.size, 0);
  const click = buttons[0].listeners.click;
  await Promise.all([click(), click()]);
  assert.equal(r.host.text, "");
  assert.ok(r.said.includes("focus"), "focus is put back");
  assert.equal(r.timers.size, 0);
});

test("a reload that fails says so, keeps the button, and can be tried again", async () => {
  const r = rig([sy("current", B)], { failReload: true });
  r.ctl.begin(sy("updating"));
  await r.next();
  await r.host.find("button")[0].listeners.click();
  assert.match(r.host.text, /could not be read/);
  const again = r.host.find("button")[0];
  assert.equal(again.disabled, false);
  await again.listeners.click();
  assert.equal(r.host.text, "");
});

test("an answer to a poll that was stopped meanwhile is dropped", async () => {
  let release; const gate = new Promise((res) => { release = res; });
  const host = new FakeEl("div"), timers = new Map(); let id = 0;
  const ctl = createSync({ host, say() {}, hidden: () => false, read: () => gate.then(() => ({ sync: sy("current", B) })), reload: async () => ({ sync: sy("current", B) }),
    schedule: (fn, ms) => { timers.set(++id, fn); return id; }, cancel: (t) => timers.delete(t) });
  ctl.begin(sy("updating"));
  const [k, fn] = [...timers][0]; timers.delete(k); fn(); // a poll is in flight
  ctl.begin(sy("delayed")); // the state is set again meanwhile
  release();
  await new Promise((r) => setTimeout(r, 0));
  assert.match(host.text, /taking longer than expected/); // the old answer did not paint over it
});

test("current and unknown states paint nothing and arm nothing", () => {
  for (const s of [sy("current"), null]) { const r = rig([s]); r.ctl.begin(s); assert.equal(r.host.text, ""); assert.equal(r.timers.size, 0); }
});

// Issue 338: a poll that fails backs off, says so after three, stops after eight, and one that works clears the line.
test("repeated failures double the wait up to five minutes, stop at eight, and a session that ended is called Signed out", async () => {
  const r = rig([404]); // every poll is answered 404: this session is not known any more
  r.ctl.begin(sy("updating"));
  const waits = [];
  for (let n = 1; n <= FAILS_STOP; n++) {
    assert.equal(r.timers.size, 1, "a poll is armed before failure " + n);
    waits.push(await r.next());
    if (n < FAILS_SHOWN) assert.match(r.host.text, /^Update\s+Updating/, "two failures say nothing yet");
  }
  assert.deepEqual(waits, [20000, 40000, 80000, 160000, MAX_WAIT_MS, MAX_WAIT_MS, MAX_WAIT_MS, MAX_WAIT_MS]);
  assert.equal(r.reads, FAILS_STOP);
  assert.equal(r.timers.size, 0, "the eighth failure stops the polling");
  assert.match(r.host.text, /Signed out/);
  assert.match(r.host.text, /You were signed out\. Use Imperium home at the top to sign in again/);
  assert.doesNotMatch(r.host.text, /Updating your data/);
  assert.equal(r.said.filter((t) => /signed out/.test(t)).length, 1, "said once, not at every failure");
});

test("the signed-out line comes at the third failure, for 401, 403 and 404 only; any other failure is No contact", async () => {
  for (const [status, want] of [[401, /Signed out/], [403, /Signed out/], [404, /Signed out/], [500, /No contact/], [429, /No contact/], ["throw", /No contact/], ["fail", /No contact/]]) {
    const r = rig([status]);
    r.ctl.begin(sy("delayed"));
    for (let n = 1; n < FAILS_SHOWN; n++) await r.next();
    assert.match(r.host.text, /taking longer than expected/, String(status));
    await r.next();
    assert.match(r.host.text, want, String(status));
    assert.equal(r.host.find("a").length, 0, "no link is drawn: the page's own header has the way home");
  }
});

test("one poll that works clears the line, goes back to the banner and the poll's own pace, and starts the count again", async () => {
  const r = rig([404, 404, 404, sy("updating"), 404, 404, sy("updating")]);
  r.ctl.begin(sy("updating"));
  for (let n = 0; n < 3; n++) await r.next();
  assert.match(r.host.text, /Signed out/);
  assert.equal([...r.timers.values()][0].ms, 160000);
  await r.next();
  assert.doesNotMatch(r.host.text, /Signed out/);
  assert.match(r.host.text, /Updating your data/);
  assert.equal([...r.timers.values()][0].ms, POLL_UPDATING_MS);
  await r.next(); await r.next(); // two failures after a good one: not three, so nothing is said
  assert.doesNotMatch(r.host.text, /Signed out|No contact/);
  assert.equal([...r.timers.values()][0].ms, 80000);
  await r.next();
  assert.equal([...r.timers.values()][0].ms, POLL_UPDATING_MS);
});

test("a Retry-After from the server is waited for, within ten minutes", async () => {
  let r = rig([429], { retry: 120 });
  r.ctl.begin(sy("updating"));
  await r.next();
  assert.equal([...r.timers.values()][0].ms, 120000, "longer than the doubled 40 s");
  r = rig([429], { retry: 100000 });
  r.ctl.begin(sy("updating"));
  await r.next();
  assert.equal([...r.timers.values()][0].ms, 600000, "capped at ten minutes");
});

test("a hidden page does not count a failure, and a new begin starts the count again", async () => {
  const r = rig([404]);
  r.ctl.begin(sy("updating"));
  r.hidden = true;
  for (let n = 0; n < 10; n++) await r.next();
  assert.equal(r.reads, 0);
  assert.equal([...r.timers.values()][0].ms, POLL_UPDATING_MS);
  r.hidden = false;
  for (let n = 0; n < 3; n++) await r.next();
  assert.match(r.host.text, /Signed out/);
  r.ctl.begin(sy("updating")); // the person asked for the new data again
  assert.match(r.host.text, /^Update\s+Updating/);
  assert.equal([...r.timers.values()][0].ms, POLL_UPDATING_MS);
  await r.next();
  assert.equal([...r.timers.values()][0].ms, 40000, "the count started from one again");
});
