// Moving between tabs without writing anything: a link on one tab (a house on Specializations, a line on the Landsraad board) opens
// another tab and asks it to show one thing. The page sets how tabs are switched; a tab says what it does when it is asked.
let go = null;
const handlers = new Map();

export function setGo(fn) { go = typeof fn === "function" ? fn : null; handlers.clear(); }
// A tab registers what it does when another tab links to it (the argument is a plain string chosen by the caller).
export function onGoto(tab, fn) { handlers.set(tab, fn); }
export function goto(tab, arg) {
  if (go) go(tab);
  const fn = handlers.get(tab);
  if (fn) fn(arg);
}
