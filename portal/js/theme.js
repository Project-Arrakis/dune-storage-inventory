// The theme. The page ships a closed list of themes (js/themetable.js, generated from the Dune Docker Console's themes): the built-in pair,
// dark ("Arrakis night") and light ("Dayside"), and the Console's own. It follows the system, dark or light, until a theme is chosen; from
// then on the choice is kept in this browser (issues 86 and 87) as the theme's id under one key. That is the only thing the page ever
// stores, and it never leaves the browser (the page only makes GET requests to its own address). A stored value that is not an id in
// the closed list is ignored, and "Follow the system" removes the key. If the browser refuses storage (private mode, blocked) a choice
// still works for the visit and the page falls back to the system. The theme is applied by one attribute on the page (data-theme), whose
// colours live in css/tokens.css and css/themes.css, so the strict content security policy needs no inline style.
// This is a plain script in the head (not a module) so the theme is set before the first paint. The picker (js/themepicker.js) uses the
// small API at the end: it never touches storage itself.
(function () {
  var KEY = "imperium-theme";
  var root = document.documentElement;
  var query = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
  var table = window.IMPERIUM_THEMES || [];
  // The built-in pair is always known, so the Light theme button and a stored "light" or "dark" work even if the table did not load.
  var names = { dark: { id: "dark", name: "Arrakis night" }, light: { id: "light", name: "Dayside" } };
  for (var i = 0; i < table.length; i++) names[table[i].id] = table[i];
  function known(id) {
    return typeof id === "string" && Object.prototype.hasOwnProperty.call(names, id);
  }
  function saved() {
    try {
      var v = window.localStorage.getItem(KEY);
      return known(v) ? v : null;
    } catch (e) { return null; }
  }
  function keep(id) {
    try { window.localStorage.setItem(KEY, id); } catch (e) { /* the choice lasts for this visit only */ }
  }
  function forget() {
    try { window.localStorage.removeItem(KEY); } catch (e) { /* nothing was kept */ }
  }
  var kept = saved();   // read once: the answer applied below is the answer that decides "chosen"
  var chosen = kept !== null;
  function system() { return query && query.matches ? "light" : "dark"; }
  // The header's Light theme button belongs to the dark and light pair: while a Console theme is in use it is hidden (the picker covers it).
  function showButton(button, id) {
    button.hidden = id !== "dark" && id !== "light";
    button.setAttribute("aria-pressed", String(id === "light"));
  }
  function apply(id) {
    root.setAttribute("data-theme", id);
    var button = document.getElementById("theme");
    if (button) showButton(button, id);
    document.dispatchEvent(new Event("imperium-theme"));
  }
  apply(chosen ? kept : system());
  if (query && query.addEventListener) query.addEventListener("change", function () { if (!chosen) apply(system()); });
  document.addEventListener("DOMContentLoaded", function () {
    var button = document.getElementById("theme");
    if (!button) return;
    showButton(button, root.getAttribute("data-theme"));
    button.addEventListener("click", function () { choose(root.getAttribute("data-theme") === "light" ? "dark" : "light"); });
  });
  function choose(id) {
    if (!known(id)) return false;
    chosen = true;
    apply(id);
    keep(id);
    return true;
  }
  function follow() {
    chosen = false;
    forget();
    apply(system());
  }
  window.ImperiumTheme = Object.freeze({
    list: function () { return table; },
    current: function () { return root.getAttribute("data-theme"); },
    following: function () { return !chosen; },
    choose: choose,
    follow: follow
  });
})();
