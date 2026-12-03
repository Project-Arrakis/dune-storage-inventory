// The 1.6 vitals on the Player summary: Cold (with its frostbite), Sunstroke and Ice in backpack, worded as Tau words them (the operator's
// instruction: copy Tau, no design of our own). Plain text, no meters. A figure the data does not carry is null, which the summary names in its
// "Not reported in this copy" line; nothing is shown as 0 unless the data says 0, and no maximum is invented.
//
// FIELDS is the one place that names where each figure sits in `player.console`, so a rename on the collector's side is one line here.
import { number } from "./format.js";

export const FIELDS = {
  cold: "coldLevel", maxCold: "maxColdLevel", maxColdEstimated: "maxColdLevelEstimated",
  stageName: "frostbiteStageName", stacks: "frostbiteStacks",
  heat: "heatExhaustion", maxHeat: "maxHeatExhaustion", sunstroke: "sunstroke",
  ice: "iceBackpack",
};

// Tau's two hover notes, word for word (tabr-tau, internal/web/static/app.js: coldStageTip, sunstrokeTip). The summary also prints them under
// the tiles as text, so a phone, which has no hover, reaches them.
export const COLD_NOTE = "Estimate: the stage is guessed from the saved level (Cold from 33, Deep Cold from 70, Frostbite from 100). The save does not hold the maximum of the cold bar, so this may differ from the game.";
export const SUNSTROKE_NOTE = "The save holds the bar value and the sunstroke flag. It does not hold the end of the bar: the 100 is the value in the game’s table, and sunstroke starts when the bar reaches it.";
export const SUNSTROKE_BAR_END = 100; // the game table's end of the heat bar, which Tau uses when the data gives none
// When the console gives its own maximum and says it is not a guess, the stage is the console's, not ours.
export const coldNoteFor = (max) => `The stage is the console’s, worked out from the level and a maximum of ${number(max)}.`;

// A figure is a number that is not negative: a real number, or plain decimal text from an older save ("12", "12.5"). A boolean, "0x1A", " 12 ",
// "1e3", a negative or anything else is not a figure.
const one = (v) => {
  const n = typeof v === "number" ? v : typeof v === "string" && /^\d+(\.\d+)?$/.test(v) ? Number(v) : NaN;
  return Number.isFinite(n) && n >= 0 ? n : null;
};
const whole = (v) => { const n = one(v); return n !== null && Number.isInteger(n) ? n : null; };
const decimal = (v) => new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(v);
const flag = (v) => (typeof v === "boolean" ? v : null);
// Tau shows the stage word from stage 1 on; below the first threshold it shows the level alone. A "no stage" word from the console counts as none.
const NO_STAGE = /^(none|normal|no frostbite|stage 0|0)$/i;

// "17.5", "41.5 (Cold)", "41.5 (Cold), 2 frostbite stacks". The stage word follows in brackets, with Tau's note; the stack count is added only when
// it is more than 0. No cold level in the data: no tile.
export function coldTile(c) {
  const level = one(c[FIELDS.cold]);
  if (level === null) return null;
  const name = typeof c[FIELDS.stageName] === "string" ? c[FIELDS.stageName].trim() : "";
  const staged = name !== "" && !NO_STAGE.test(name);
  const stacks = whole(c[FIELDS.stacks]);
  const max = one(c[FIELDS.maxCold]);
  const note = !staged ? null : c[FIELDS.maxColdEstimated] === false && max !== null && max > 0 ? coldNoteFor(max) : COLD_NOTE;
  return {
    value: `${decimal(level)}${staged ? ` (${name})` : ""}${stacks !== null && stacks > 0 ? `, ${number(stacks)} frostbite ${stacks === 1 ? "stack" : "stacks"}` : ""}`,
    note,
  };
}

// "12.0 of 100, not active". With no bar value the flag stands alone, as in Tau; with neither there is no tile.
export function sunstrokeTile(c) {
  const bar = one(c[FIELDS.heat]), on = flag(c[FIELDS.sunstroke]);
  if (bar === null) return on === null ? null : { value: on ? "active" : "not active", note: null };
  const given = one(c[FIELDS.maxHeat]), end = given !== null && given > 0 ? given : SUNSTROKE_BAR_END;
  return { value: `${decimal(bar)} of ${number(end)}${on === null ? "" : on ? ", active" : ", not active"}`, note: SUNSTROKE_NOTE };
}

// "4,210": the Processed Ice in the backpack, a whole number, shown whenever the data has it (0 when there is none).
export function iceTile(c) {
  const n = whole(c[FIELDS.ice]);
  return n === null ? null : { value: number(n), note: null };
}
