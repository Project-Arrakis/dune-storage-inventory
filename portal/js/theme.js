// The theme: dark ("Arrakis night") or light ("Dayside"). It follows the system until the button is pressed once, and then
// stays where it was put until the page is closed. Nothing is stored: the page keeps nothing in the browser, so a reload
// follows the system again. This is a plain script in the head (not a module) so the theme is set before the first paint.
(function () {
  var root = document.documentElement;
  var query = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
  var chosen = false;
  function apply(light) {
    root.setAttribute("data-theme", light ? "light" : "dark");
    var button = document.getElementById("theme");
    if (button) button.setAttribute("aria-pressed", String(light));
  }
  apply(!!(query && query.matches));
  if (query && query.addEventListener) query.addEventListener("change", function (e) { if (!chosen) apply(e.matches); });
  document.addEventListener("DOMContentLoaded", function () {
    var button = document.getElementById("theme");
    if (!button) return;
    button.hidden = false;
    button.setAttribute("aria-pressed", String(root.getAttribute("data-theme") === "light"));
    button.addEventListener("click", function () {
      chosen = true;
      apply(root.getAttribute("data-theme") !== "light");
    });
  });
})();
