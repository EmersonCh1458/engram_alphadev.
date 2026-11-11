// Theme bootstrap. Classic script (no module) loaded before the first
// stylesheet so the console never flashes the wrong palette.
//
// Priority: an explicit choice in this browser > the value the server injected
// from settings.json > dark. `system` is resolved here and re-resolved by
// app.js when the OS preference changes.
(function () {
  var KEY = "engram.theme";
  var root = document.documentElement;
  var stored = null;
  try {
    stored = window.localStorage.getItem(KEY);
  } catch (error) {
    stored = null; // storage disabled: fall back to the server value
  }
  var pref = stored === "dark" || stored === "light" || stored === "system" ? stored : null;
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  var system = media && media.matches ? "dark" : "light";
  var server = root.getAttribute("data-theme");
  var theme;
  if (pref === "system") theme = system;
  else if (pref) theme = pref;
  else if (server === "light" || server === "dark") theme = server;
  else theme = "dark";
  root.setAttribute("data-theme", theme);
  if (pref) root.setAttribute("data-theme-pref", pref);
  root.setAttribute("data-theme-ready", "1");
})();
