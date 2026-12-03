import test from "node:test";
import assert from "node:assert/strict";
import { number, runtime, playtime, clock, ago, until, coordinates, statusTone, NOT_REPORTED } from "../js/format.js";

test("number groups digits and refuses what is not a number", () => {
  assert.equal(number(1284300), "1,284,300");
  assert.equal(number("42"), "42");
  assert.equal(number(undefined), NOT_REPORTED);
  assert.equal(number("abc"), NOT_REPORTED);
});

test("runtime is d h m, and empty for zero or nothing", () => {
  assert.equal(runtime(20400), "0 d 5 h 40 m");
  assert.equal(runtime(424500), "4 d 21 h 55 m");
  assert.equal(runtime(0), "Empty");
  assert.equal(runtime(undefined), "Empty");
  assert.equal(runtime(-5), "Empty");
});

test("playtime shows hours, or minutes under an hour", () => {
  assert.equal(playtime(763200), "212 h");
  assert.equal(playtime(2700), "45 m");
  assert.equal(playtime(null), NOT_REPORTED);
  assert.equal(playtime(-1), NOT_REPORTED);
});

test("until counts the time left from a fixed now", () => {
  const now = Date.parse("2026-11-30T14:34:00Z");
  assert.equal(until("2026-12-06T04:34:00Z", now), "in 5 d 14 h");
  assert.equal(until("2026-11-30T17:54:00Z", now), "in 3 h 20 min");
  assert.equal(until("2026-11-30T14:46:00Z", now), "in 12 min");
  assert.equal(until("2026-11-30T14:34:30Z", now), "ended");
  assert.equal(until("2026-11-29T14:34:00Z", now), "ended");
  assert.equal(until("nonsense", now), NOT_REPORTED);
});

test("ago counts from a fixed now", () => {
  const now = Date.parse("2026-11-30T14:34:00Z");
  assert.equal(ago("2026-11-30T14:32:00Z", now), "2 min ago");
  assert.equal(ago("2026-11-30T14:33:40Z", now), "just now");
  assert.equal(ago("2026-11-30T11:34:00Z", now), "3 h ago");
  assert.equal(ago("2026-11-26T14:34:00Z", now), "4 d ago");
  assert.equal(ago("nonsense", now), NOT_REPORTED);
});

test("clock and coordinates tolerate bad input", () => {
  assert.equal(clock("nonsense"), NOT_REPORTED);
  assert.match(clock("2026-11-30T14:32:00Z"), /^\d{2}:\d{2}$/);
  assert.equal(coordinates(-112400.4, 38950.6), "-112,400 / 38,951");
  assert.equal(coordinates(null, 1), NOT_REPORTED);
});

import { stamp, isOld } from "../js/format.js";

test("stamp shows the date only when the day is not today", () => {
  const now = new Date(2026, 10, 30, 15, 0).getTime();
  assert.match(stamp(new Date(2026, 10, 30, 6, 32).toISOString(), now), /^06:32$/);
  assert.match(stamp(new Date(2026, 10, 28, 6, 32).toISOString(), now), /^28 Nov 06:32$/);
  assert.equal(stamp("nonsense", now), NOT_REPORTED);
});

test("isOld means more than a day", () => {
  const now = Date.parse("2026-11-30T12:00:00Z");
  assert.equal(isOld("2026-11-29T13:00:00Z", now), false);
  assert.equal(isOld("2026-11-29T11:00:00Z", now), true);
});

test("dated shows the day with its year, for events that may be old", async () => {
  const { dated } = await import("../js/format.js");
  assert.match(dated("2026-11-28T10:12:00Z"), /^\d{1,2} Nov 2026, \d{2}:\d{2}$/);
  assert.equal(dated("not a time"), NOT_REPORTED);
  assert.equal(dated(""), NOT_REPORTED);
  assert.equal(dated(null), NOT_REPORTED);
  assert.equal(dated(undefined), NOT_REPORTED);
});

test("statusTone: a plain word gets a tone, bad words win, anything else is neutral", () => {
  for (const w of ["Sold", "Ready", "Running", "Online", "delivered", "Success", "ok", "Up"]) assert.equal(statusTone(w), "ok", w);
  for (const w of ["Failed", "Cancelled", "Stopped", "Offline", "Unsold", "Not sold", "Incomplete", "Undelivered", "Down"]) assert.equal(statusTone(w), "bad", w);
  for (const w of ["Upgrading", "Updating", "Starting", "Listed", "Closing soon", "", null, undefined, 7]) assert.equal(statusTone(w), "", String(w));
});
