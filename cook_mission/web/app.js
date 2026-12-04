// Ecrans Etat et Stock (T041). Sans dependance : en ingress, aucun CDN n'est joignable, et une
// page qui se charge toujours vaut mieux qu'un framework.
//
// En ingress, toute URL doit etre prefixee par le chemin de base servi par le Superviseur : il est
// deduit de l'emplacement courant, et confirme par /api/sante.
(function () {
  "use strict";

  const base = window.location.pathname.replace(/\/$/, "");
  const PAGE = 50;
  let campagne = null;
  let minuteur = null;
  let decalage = 0;

  // --- acces API ---

  function api(chemin, options) {
    const config = Object.assign({ headers: { Accept: "application/json" } }, options || {});
    if (config.corps !== undefined) {
      config.method = config.method || "POST";
      config.headers["Content-Type"] = "application/json";
      config.body = JSON.stringify(config.corps);
      delete config.corps;
    }
    return fetch(base + chemin, config).then(function (r) {
      if (r.status === 204) { return null; }
      return r.json().then(function (charge) {
        if (!r.ok) {
          const erreur = new Error(charge.message || charge.erreur || r.statusText);
          erreur.code = charge.erreur;
          erreur.details = charge.details;
          throw erreur;
        }
        return charge;
      }, function () {
        if (!r.ok) { throw new Error(r.statusText); }
        return null;
      });
    });
  }

  // --- rendu ---

  function texte(valeur) {
    return String(valeur === null || valeur === undefined ? "" : valeur)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function ligne(cle, valeur) {
    return "<div class=\"ligne\"><span>" + texte(cle) + "</span><strong>" +
      texte(valeur) + "</strong></div>";
  }

  function el(id) { return document.getElementById(id); }

  function message(id, contenu, classe) {
    const cible = el(id);
    cible.className = "avis " + (classe || "");
    cible.innerHTML = contenu ? texte(contenu) : "";
    cible.hidden = !contenu;
  }

  function montrer(nom) {
    document.querySelectorAll(".ecran").forEach(function (s) {
      s.hidden = s.id !== "ecran-" + nom;
    });
    document.querySelectorAll("#onglets button").forEach(function (b) {
      b.classList.toggle("actif", b.dataset.ecran === nom);
    });
    if (nom === "etat") { rafraichirEtat(); }
    if (nom === "stock") { chargerStock(); }
  }

  document.querySelectorAll("#onglets button").forEach(function (b) {
    b.addEventListener("click", function () { montrer(b.dataset.ecran); });
  });

  // --- ecran Etat ---

  function parAppareil(repartition) {
    const slugs = Object.keys(repartition || {}).sort();
    if (!slugs.length) { return "<p class=\"discret\">Aucune recette taggee.</p>"; }
    return slugs.map(function (slug) {
      return ligne(slug, repartition[slug]);
    }).join("");
  }

  function etatSources(sources) {
    return (sources || []).map(function (s) {
      const etiquette = s.active ? "active" : "coupee (" + (s.dernier_motif || "?") + ")";
      return ligne(s.slug + (s.appareil_dedie ? " — source dediee" : ""), etiquette);
    }).join("");
  }

  function rafraichirEtat() {
    return api("/api/etat").then(function (e) {
      el("compteurs").innerHTML =
        ligne("Recettes exploitables", e.stock.resolues) +
        ligne("Éligibles à la génération", e.stock.eligibles) +
        ligne("En consolidation", e.stock.en_consolidation) +
        ligne("Écartées", e.stock.ecartees) +
        ligne("Lignes à consolider", e.lignes_en_attente) +
        ligne("Catégories à traduire", e.categories_en_attente) +
        ligne("Seuil de non-répétition", e.seuil_non_repetition);
      el("appareils").innerHTML = parAppareil(e.stock_par_appareil);
      el("sources").innerHTML = etatSources(e.sources);
      message("alerte", e.alerte_stock
        ? "Stock sous le seuil : " + e.stock.eligibles + " recettes éligibles pour un "
          + "seuil de " + e.seuil_non_repetition + ". Lancez un amorçage."
        : "", "attention");
      if (e.campagne_en_cours && e.campagne_en_cours.etat === "en_cours") {
        suivre(e.campagne_en_cours.id, e.campagne_en_cours);
      } else {
        arreterSuivi();
      }
      return e;
    }).catch(function (err) {
      message("alerte", "État indisponible : " + err.message, "erreur");
    });
  }

  function progression(c) {
    const cible = c.cible || 0;
    const fait = c.recuperees || 0;
    const part = cible ? Math.min(100, Math.round((fait * 100) / cible)) : 0;
    let detail = fait + " / " + cible + " recettes";
    if (c.resolues !== undefined) { detail += ", " + c.resolues + " résolues"; }
    if (c.secondaires) { detail += ", " + c.secondaires + " secondaires"; }
    if (c.echecs) { detail += ", " + c.echecs + " échecs"; }
    let html = "<div class=\"jauge\"><div style=\"width:" + part + "%\"></div></div>" +
      "<p class=\"discret\">" + texte(detail) + "</p>";
    if (c.reports && c.reports.length) {
      html += "<p class=\"discret\">Objectif reporté sur les catalogues généralistes : "
        + texte(c.reports.join(", ")) + "</p>";
    }
    return html;
  }

  function suivre(identifiant, vue) {
    campagne = identifiant;
    el("campagne").hidden = false;
    el("amorcer").disabled = true;
    if (vue) { el("progres").innerHTML = progression(vue); }
    if (minuteur) { return; }
    minuteur = window.setInterval(function () {
      api("/api/campagnes/" + identifiant).then(function (c) {
        el("progres").innerHTML = progression(c);
        if (c.etat !== "en_cours") {
          arreterSuivi();
          message("alerte", "Campagne " + c.etat + " : " + (c.recuperees || 0) +
            " recettes récupérées.", "");
          rafraichirEtat();
        }
      }).catch(function () { arreterSuivi(); });
    }, 2000);
  }

  function arreterSuivi() {
    if (minuteur) { window.clearInterval(minuteur); minuteur = null; }
    campagne = null;
    el("amorcer").disabled = false;
    el("campagne").hidden = true;
  }

  el("amorcer").addEventListener("click", function () {
    const cible = parseInt(el("cible").value, 10) || 250;
    message("alerte", "", "");
    api("/api/campagnes", { corps: { type: "amorcage", cible: cible } })
      .then(function (c) { suivre(c.id, c); })
      .catch(function (err) {
        message("alerte", err.code === "campagne_en_cours"
          ? "Une campagne tourne déjà." : err.message, "erreur");
        rafraichirEtat();
      });
  });

  el("interrompre").addEventListener("click", function () {
    if (!campagne) { return; }
    api("/api/campagnes/" + campagne, { method: "DELETE" }).then(function () {
      arreterSuivi();
      rafraichirEtat();
    }).catch(function (err) { message("alerte", err.message, "erreur"); });
  });

  // --- ecran Stock ---

  function filtres() {
    const params = [];
    document.querySelectorAll("#filtres [name]").forEach(function (champ) {
      const valeur = champ.type === "checkbox" ? (champ.checked ? "1" : "") : champ.value.trim();
      if (valeur) { params.push(champ.name + "=" + encodeURIComponent(valeur)); }
    });
    params.push("limit=" + PAGE, "offset=" + decalage);
    return "?" + params.join("&");
  }

  function etiquettes(r) {
    const tags = [r.appareil, r.proteine, r.feculent, r.type_plat];
    if (r.appareil_secondaire) { tags.push("secondaire"); }
    if (r.frit) { tags.push("frit"); }
    return tags.filter(Boolean).map(function (t) {
      return "<span class=\"tag\">" + texte(t) + "</span>";
    }).join("");
  }

  function chargerStock() {
    return api("/api/recettes" + filtres()).then(function (page) {
      const fin = Math.min(page.offset + page.recettes.length, page.total);
      el("compte").textContent = page.total
        ? (page.offset + 1) + " à " + fin + " sur " + page.total
        : "Aucune recette. Lancez un amorçage depuis l'écran État.";
      el("precedent").disabled = page.offset === 0;
      el("suivant").disabled = fin >= page.total;
      el("liste").innerHTML = page.recettes.map(function (r) {
        return "<li><button data-id=\"" + texte(r.id) + "\">" +
          "<span class=\"titre\">" + texte(r.titre) + "</span>" +
          "<span class=\"tags\">" + etiquettes(r) +
          (r.etat !== "resolue" ? "<span class=\"tag etat\">" + texte(r.etat) + "</span>" : "") +
          "</span></button></li>";
      }).join("");
      el("liste").querySelectorAll("button").forEach(function (b) {
        b.addEventListener("click", function () { ouvrirFiche(b.dataset.id); });
      });
    }).catch(function (err) {
      el("compte").textContent = "Stock indisponible : " + err.message;
    });
  }

  document.querySelectorAll("#filtres [name]").forEach(function (champ) {
    champ.addEventListener("change", function () { decalage = 0; chargerStock(); });
  });
  el("chercher").addEventListener("submit", function (e) {
    e.preventDefault();
    decalage = 0;
    chargerStock();
  });
  el("precedent").addEventListener("click", function () {
    decalage = Math.max(0, decalage - PAGE);
    chargerStock();
  });
  el("suivant").addEventListener("click", function () {
    decalage += PAGE;
    chargerStock();
  });

  function fiche(r) {
    const duree = r.duree_min ? r.duree_min + " min" : "durée inconnue";
    const parts = r.parts + " parts" + (r.parts_supposees ? " (supposées)" : "");
    let html = "<h3>" + texte(r.titre) + "</h3>" +
      "<p class=\"tags\">" + etiquettes(r) + "</p>" +
      ligne("Source", r.source_slug) + ligne("État", r.etat) +
      ligne("Durée utile", duree) + ligne("Rendement", parts);
    if (r.motif_ecart) { html += ligne("Motif d'écart", r.motif_ecart); }
    html += "<h4>Ingrédients</h4><ul class=\"ingredients\">" +
      r.lignes.map(function (li) {
        const rattachee = li.ingredient_id
          ? "<span class=\"tag\">" + texte(li.ingredient_id) + "</span>"
          : "<span class=\"tag manquant\">non rattachée</span>";
        return "<li" + (li.ingredient_id ? "" : " class=\"manquante\"") + ">" +
          texte(li.texte_source) + " " + rattachee +
          (li.facultatif ? " <span class=\"tag\">facultatif</span>" : "") + "</li>";
      }).join("") + "</ul>";
    if (r.lignes_non_rattachees.length) {
      html += "<p class=\"discret\">" + r.lignes_non_rattachees.length +
        " ligne(s) attendent une consolidation : la recette reste hors génération.</p>";
    }
    html += "<h4>Étapes</h4><ol class=\"etapes\">" +
      r.etapes.map(function (e) { return "<li>" + texte(e) + "</li>"; }).join("") + "</ol>";
    if (r.etat !== "ecartee") {
      html += "<button id=\"ecarter\" class=\"secondaire\">Écarter cette recette</button>";
    }
    return html;
  }

  function ouvrirFiche(identifiant) {
    api("/api/recettes/" + identifiant).then(function (r) {
      const panneau = el("fiche");
      panneau.innerHTML = fiche(r);
      panneau.hidden = false;
      panneau.scrollIntoView({ block: "nearest" });
      const bouton = el("ecarter");
      if (!bouton) { return; }
      bouton.addEventListener("click", function () {
        const motif = window.prompt("Motif de l'écart ?", "pas envie");
        if (!motif) { return; }
        api("/api/recettes/" + identifiant + "/ecarter", { corps: { motif: motif } })
          .then(function () { panneau.hidden = true; chargerStock(); })
          .catch(function (err) { window.alert(err.message); });
      });
    }).catch(function (err) { window.alert(err.message); });
  }

  // --- amorcage de la page ---

  api("/api/sante").then(function (s) {
    el("bandeau").textContent = "Version " + s.version + ", schéma " + s.version_schema +
      ", " + s.vocabulaire.ingredients + " ingrédients au vocabulaire";
  }).catch(function (e) {
    el("bandeau").textContent = "Add-on injoignable : " + e.message;
  });
  rafraichirEtat();
})();
