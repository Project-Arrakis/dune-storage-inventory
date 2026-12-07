// What the new shell page (portal/shell/index.html, served at /new/) loads, read from the page itself with a DOM parser: the order of its scripts, which of them and which style
// sheets hold up the first paint, which file each address is, and how big the whole set is. Shared by the markup tests (shell-page.test.mjs) and the size budgets
// (shell-budget.test.mjs). The parser (linkedom) is a development dependency of the tests only: nothing here is served or shipped.
import { readFileSync, statSync } from "node:fs";

const portal = new URL("../../", import.meta.url);
export const read = (rel) => readFileSync(new URL(rel, portal), "utf8");
export const sizeOf = (rel) => statSync(new URL(rel, portal)).size;

// The DOM library, or null when it is not installed. On a developer box without `npm ci` the tests that need it are skipped with a message; in CI (CI is set) a missing library is a failure, never a silent skip.
export async function loadDom() {
  try {
    return await import("linkedom");
  } catch (e) {
    if (process.env.CI || process.env.REQUIRE_DOM_TESTS) throw new Error(`the DOM test library is not installed (run "npm ci --ignore-scripts" in portal/): ${e.message}`);
    return null;
  }
}
export const SKIP_NO_DOM = "linkedom is not installed (run `npm ci --ignore-scripts` in portal/)";

// URL path -> file under portal/, for every file the page may be given: the shell's own (its two pages, /new/ and /new/notices, and its scripts), and the vendored editor and design files the way the server lays them out
// (the editor's files at the root, the design module's assets under /design/). The page itself is /new/.
export function routes() {
  const table = new Map([["/new/", "shell/index.html"], ["/new/notices", "shell/notices.html"]]);
  for (const f of JSON.parse(read("shell/MANIFEST.json")).files) if (!f.path.endsWith(".html")) table.set("/shell/" + f.path, "shell/" + f.path); // the two pages are at /new/ and /new/notices
  for (const f of JSON.parse(read("vendor/MANIFEST.json")).files) {
    if (f.path.startsWith("tau/")) table.set("/" + f.path.slice(4), "vendor/" + f.path);
    else if (f.path.startsWith("design/assets/")) table.set("/design/" + f.path.slice("design/assets/".length), "vendor/" + f.path);
    else if (f.path === "notices/tau-HOSTED-NOTICES.txt") table.set("/" + f.path, "vendor/" + f.path); // the licence texts, the one file of the notices folder the server gives (SERVED_TEXT)
  }
  return table;
}

// Every script and style sheet the page names, in document order: { kind, path, where, blocking }. `blocking` is true for what holds up the first paint: a style sheet, and a script
// in the head that is not async, deferred or a module.
export function resources(document) {
  const found = [];
  for (const el of document.querySelectorAll("script[src], link[rel~=stylesheet]")) {
    const script = el.localName === "script";
    const path = script ? el.getAttribute("src") : el.getAttribute("href");
    const inHead = !!el.closest("head");
    const deferred = script && (el.hasAttribute("async") || el.hasAttribute("defer") || el.getAttribute("type") === "module");
    found.push({ kind: script ? "script" : "style", path, where: inHead ? "head" : "body", blocking: !script || (inHead && !deferred) });
  }
  return found;
}

// The numbers the budgets limit. `sizeOfPath(urlPath)` gives the bytes of one address, so a test can plant a padded file without touching the tree.
export function measure(document, table, sizeOfPath) {
  const list = resources(document);
  const sum = (items) => items.reduce((n, r) => n + sizeOfPath(r.path), 0);
  const blocking = list.filter((r) => r.blocking);
  const shell = list.filter((r) => r.path.startsWith("/shell/"));
  const m = {
    "shell page bytes": sizeOfPath("/new/"),
    "shell scripts bytes": sum(shell),
    "blocking bytes": sizeOfPath("/new/") + sum(blocking),
    "blocking files": blocking.length,
    "script bytes": sum(list.filter((r) => r.kind === "script")),
    "style bytes": sum(list.filter((r) => r.kind === "style")),
    "page bytes": sizeOfPath("/new/") + sum(list),
    "page files": 1 + list.length,
  };
  for (const r of shell) m[`file ${r.path.slice("/shell/".length)}`] = sizeOfPath(r.path);
  return m;
}

// The problems in a measurement against its limits: a number over its limit, a limit with no number (a file the page no longer loads), a number with no limit (a file added with no budget).
// Plain sentences; an empty list is a page inside its budgets. The same rule is tests/portal_guards.py over_budget, which the browser run uses.
export function overBudget(measured, limits) {
  const problems = [];
  for (const [key, limit] of Object.entries(limits)) {
    if (!(key in measured)) problems.push(`${key}: has a limit (${limit}) but is not measured`);
    else if (measured[key] > limit) problems.push(`${key}: ${measured[key]} is over its limit ${limit}`);
  }
  for (const key of Object.keys(measured)) if (key.startsWith("file ") && !(key in limits)) problems.push(`${key}: ${measured[key]} bytes and no limit (add it to shell-budgets.json)`);
  return problems;
}
