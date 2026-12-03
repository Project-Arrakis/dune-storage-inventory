// The theme switch of the pages around the portal (sign in, signed-in home, errors): one list in the header with "Follow the system" and the
// portal's themes, grouped. It only calls what js/theme.js offers (window.ImperiumTheme), which keeps the one id in this browser; this
// file stores nothing, sets no style and makes no request. Without script the pages show the dark theme and have no switch.
(function () {
  var api = window.ImperiumTheme;
  var box = document.getElementById("themebox");
  if (!api || !box) return;
  var SYSTEM = "system";
  var label = document.createElement("label");
  label.appendChild(document.createTextNode("Theme"));
  var select = document.createElement("select");
  select.setAttribute("aria-label", "Theme");
  function option(value, text) {
    var o = document.createElement("option");
    o.value = value;
    o.textContent = text;
    return o;
  }
  select.appendChild(option(SYSTEM, "Follow the system"));
  var groups = {};
  var order = [];
  api.list().forEach(function (t) {
    var name = t.group || "Themes";
    if (!groups[name]) {
      var g = document.createElement("optgroup");
      g.label = name;
      groups[name] = g;
      order.push(g);
    }
    groups[name].appendChild(option(t.id, t.name));
  });
  order.forEach(function (g) { select.appendChild(g); });
  function sync() { select.value = api.following() ? SYSTEM : api.current(); }
  select.addEventListener("change", function () {
    if (select.value === SYSTEM) api.follow(); else api.choose(select.value);
    sync();
  });
  document.addEventListener("imperium-theme", sync);
  label.appendChild(select);
  box.appendChild(label);
  sync();
})();
