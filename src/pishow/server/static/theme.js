// SPDX-FileCopyrightText: 2026 Michael Resch
// SPDX-License-Identifier: EUPL-1.2
// Sets data-theme before the first paint (DESIGN.md, section 4). External file: strict CSP.
(function () {
  var KEY = "pishow.theme";
  var media = window.matchMedia("(prefers-color-scheme: dark)");
  function apply() {
    var pref = localStorage.getItem(KEY) || "auto";
    var theme = pref === "auto" ? (media.matches ? "dark" : "light") : pref;
    document.documentElement.setAttribute("data-theme", theme);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", theme === "dark" ? "#111318" : "#f4f5f8");
  }
  apply();
  media.addEventListener("change", apply);
  window.pishowTheme = { key: KEY, apply: apply };
})();
