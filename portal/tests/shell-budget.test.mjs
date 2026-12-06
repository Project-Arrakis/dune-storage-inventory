// Size budgets for the new shell page (served at /new/): the page, its five scripts and the vendored editor files it loads. The limits are in fixtures/shell-budgets.json (the browser run,
// tests/test_portal_shell_hosted.py, reads the same file for what a boot requests). A limit is the size measured when it was set plus a small margin; a change that goes over fails here, and
// raising a limit is a change to that file in the same pull request, so a person reads it. These read files and the page's own markup; no network and no browser.
import test from "node:test";
import assert from "node:assert/strict";
import { SKIP_NO_DOM, loadDom, measure, overBudget, read, routes, sizeOf } from "./helpers/shell-page.mjs";

const budgets = JSON.parse(read("tests/fixtures/shell-budgets.json"));
const dom = await loadDom();
const skip = dom ? false : SKIP_NO_DOM;
const table = routes();
const sizeOfPath = (p) => sizeOf(table.get(p) ?? assert.fail(`${p} is not a file the page can be given`));
const page = () => dom.parseHTML(read("shell/index.html")).document;

test("the shell page, its scripts and the vendored files it loads are inside the size budgets", { skip }, () => {
  const measured = measure(page(), table, sizeOfPath);
  assert.deepEqual(overBudget(measured, budgets.static), [], "measured: " + JSON.stringify(measured));
});

test("every limit is a real, modest margin over what is measured now (a stale budget that nothing can reach is not a budget)", { skip }, () => {
  const measured = measure(page(), table, sizeOfPath);
  for (const [key, limit] of Object.entries(budgets.static)) {
    assert.ok(key in measured, `${key} is not measured`);
    assert.ok(limit >= measured[key], `${key}: limit ${limit} is under the ${measured[key]} measured`);
    assert.ok(limit <= measured[key] * 1.3 + 200, `${key}: limit ${limit} is far over the ${measured[key]} measured; lower it`);
  }
});

// Planted failures: each kind of growth must be reported, so the check above is not a blind spot.
test("a padded shell script, a padded vendored file, an added script and a file with no limit each fail the budget", { skip }, () => {
  const doc = page();
  const padded = (path, extra) => (p) => sizeOfPath(p) + (p === path ? extra : 0);
  const adapter = overBudget(measure(doc, table, padded("/shell/adapter.js", 20000)), budgets.static);
  assert.ok(adapter.some((s) => s.startsWith("file adapter.js:")), adapter.join("; "));
  assert.ok(adapter.some((s) => s.startsWith("shell scripts bytes:")));
  const app = overBudget(measure(doc, table, padded("/app.js", 200000)), budgets.static);
  for (const key of ["script bytes", "page bytes"]) assert.ok(app.some((s) => s.startsWith(key + ":")), `${key} not flagged: ${app.join("; ")}`);
  const css = overBudget(measure(doc, table, padded("/app.css", 60000)), budgets.static);
  for (const key of ["blocking bytes", "style bytes"]) assert.ok(css.some((s) => s.startsWith(key + ":")), `${key} not flagged: ${css.join("; ")}`);
  // another script in the head: one more file that holds up the first paint, and a script the budget file does not name
  const more = dom.parseHTML(read("shell/index.html").replace('<script src="/shell/readonly.js"></script>', '<script src="/shell/readonly.js"></script><script src="/shell/extra.js"></script>')).document;
  const grown = overBudget(measure(more, table, (p) => (p === "/shell/extra.js" ? 1000 : sizeOfPath(p))), budgets.static);
  for (const key of ["blocking files", "page files", "file extra.js"]) assert.ok(grown.some((s) => s.startsWith(key + ":")), `${key} not flagged: ${grown.join("; ")}`);
  // a limit for a file the page no longer loads
  assert.ok(overBudget({}, { "file gone.js": 5 }).some((s) => s.includes("not measured")));
});
