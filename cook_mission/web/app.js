// Squelette de navigation. La logique metier arrive avec chaque user story.
// En ingress, toute URL doit etre prefixee par le chemin de base servi par le Superviseur :
// il est deduit de l'emplacement courant, et confirme par /api/sante.
(function () {
  "use strict";

  const base = window.location.pathname.replace(/\/$/, "");

  function api(chemin) {
    return fetch(base + chemin, { headers: { Accept: "application/json" } }).then(function (r) {
      if (!r.ok) {
        return r.json().then(
          function (e) { throw new Error(e.message || e.erreur || r.statusText); },
          function () { throw new Error(r.statusText); }
        );
      }
      return r.json();
    });
  }

  function montrer(nom) {
    document.querySelectorAll(".ecran").forEach(function (s) {
      s.hidden = s.id !== "ecran-" + nom;
    });
    document.querySelectorAll("#onglets button").forEach(function (b) {
      b.classList.toggle("actif", b.dataset.ecran === nom);
    });
  }

  document.querySelectorAll("#onglets button").forEach(function (b) {
    b.addEventListener("click", function () { montrer(b.dataset.ecran); });
  });

  function ligne(cle, valeur) {
    return "<div class=\"ligne\"><span>" + cle + "</span><strong>" + valeur + "</strong></div>";
  }

  api("/api/sante").then(function (s) {
    document.getElementById("bandeau").textContent =
      "Version " + s.version + ", sch\u00e9ma " + s.version_schema;
    document.getElementById("sante").innerHTML =
      ligne("Recettes exploitables", s.stock.resolues) +
      ligne("En consolidation", s.stock.en_consolidation) +
      ligne("\u00c9cart\u00e9es", s.stock.ecartees) +
      ligne("Lignes \u00e0 consolider", s.stock.lignes_en_attente) +
      ligne("Unit\u00e9s au vocabulaire", s.vocabulaire.unites) +
      ligne("Ingr\u00e9dients au vocabulaire", s.vocabulaire.ingredients);
  }).catch(function (e) {
    document.getElementById("bandeau").textContent = "Add-on injoignable : " + e.message;
  });
})();
