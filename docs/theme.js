"use strict";

/* Applique le thème sauvegardé avant le premier rendu (compatible CSP stricte). */
(function () {
  try {
    var saved = localStorage.getItem("mastercal_theme");
    if (saved === "dark" || saved === "light") {
      document.documentElement.setAttribute("data-theme", saved);
    }
  } catch (_e) {
    // Stockage local indisponible
  }
})();
