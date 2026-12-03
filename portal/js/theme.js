// The theme: dark ("Arrakis night") or light ("Dayside"). It follows the system until the button is pressed once; from then
// on the choice is kept in this browser (issue 86), as the single word "light" or "dark" under one key. That is the only thing
// the page ever stores, and it never leaves the browser (the page only makes GET requests to its own address). If the browser
// refuses storage (private mode, blocked) the button still works for the visit and the page falls back to the system.
// This is a plain script in the head (not a module) so the theme is set before the first paint.
(function () {
  var KEY = "imperium-theme";
  var root = document.documentElement;
  var query = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
  function saved() {
    try {
      var v = window.localStorage.getItem(KEY);
      return v === "light" || v === "dark" ? v : null;
    } catch (e) { return null; }
  }
  function keep(name) {
    try { window.localStorage.setItem(KEY, name); } catch (e) { /* the choice lasts for this visit only */ }
  }
  var chosen = saved() !== null;
  function apply(light) {
    root.setAttribute("data-theme", light ? "light" : "dark");
    var button = document.getElementById("theme");
    if (button) button.setAttribute("aria-pressed", String(light));
  }
  apply(chosen ? saved() === "light" : !!(query && query.matches));
  if (query && query.addEventListener) query.addEventListener("change", function (e) { if (!chosen) apply(e.matches); });
  document.addEventListener("DOMContentLoaded", function () {
    var button = document.getElementById("theme");
    if (!button) return;
    button.hidden = false;
    button.setAttribute("aria-pressed", String(root.getAttribute("data-theme") === "light"));
    button.addEventListener("click", function () {
      chosen = true;
      var light = root.getAttribute("data-theme") !== "light";
      apply(light);
      keep(light ? "light" : "dark");
    });
  });
})();
