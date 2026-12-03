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
const { createSync, POLL_UPDATING_MS, POLL_DELAYED_MS } = await import("../js/sync.js");

const A = "2026-11-30T14:32:00+00:00", B = "2026-12-03T09:15:00+00:00";
const sy = (state, snapshotAt = A) => ({ state, snapshotAt, requestedAt: null });

// a scheduler that runs nothing until told: the test decides when a poll fires
function rig(readings, extra = {}) {
  const host = new FakeEl("div"), said = [], timers = new Map(); let id = 0, reads = 0, hidden = false, reloads = 0;
  const ctl = createSync({
    host, say: (t) => said.push(t), hidden: () => hidden,
    read: async () => { const r = readings[Math.min(reads++, readings.length - 1)]; return r === "fail" ? null : r === "throw" ? Promise.reject(new Error("x")) : { sync: r }; },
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

test("late is polled every 60 s, also after a failed or thrown read and when the page is hidden", async () => {
  const r = rig([sy("delayed"), "fail", "throw", sy("delayed")]);
  r.ctl.begin(sy("delayed"));
  assert.equal([...r.timers.values()][0].ms, POLL_DELAYED_MS);
  assert.equal(await r.next(), POLL_DELAYED_MS); // the read fails: nothing changes
  assert.match(r.host.text, /taking longer than expected/);
  assert.equal([...r.timers.values()][0].ms, POLL_DELAYED_MS); // and the next try keeps the pace
  assert.equal(await r.next(), POLL_DELAYED_MS);
  assert.equal([...r.timers.values()][0].ms, POLL_DELAYED_MS);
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
