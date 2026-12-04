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
    if (nom === "generation") { chargerConvives(); }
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

  // --- ecran Generation ---

  const MOTIFS = {
    pas_envie: "Pas envie",
    deja_vu: "Déjà vu récemment",
    duree: "Trop long",
    appareil: "Pas cet appareil",
    ingredient: "Un ingrédient"
  };
  let serieCourante = null;
  let minuteurSerie = null;

  function chargerConvives() {
    return api("/api/convives").then(function (liste) {
      el("convives").innerHTML = liste.filter(function (c) { return c.actif; })
        .map(function (c) {
          return "<label class=\"case\"><input type=\"checkbox\" value=\"" + texte(c.slug) +
            "\" checked> " + texte(c.libelle) + "</label>";
        }).join("");
    }).catch(function (err) {
      message("avis-serie", "Convives indisponibles : " + err.message, "erreur");
    });
  }

  function convivesChoisis() {
    return Array.prototype.slice
      .call(el("convives").querySelectorAll("input:checked"))
      .map(function (c) { return c.value; });
  }

  function lignesRepas(serie) {
    const retenus = serie.repas.filter(function (r) { return r.etat === "retenu"; });
    return retenus.map(function (repas) {
      const r = repas.recette;
      const duree = r.duree_min ? r.duree_min + " min" : "durée inconnue";
      const options = Object.keys(MOTIFS).map(function (motif) {
        return "<option value=\"" + motif + "\">" + texte(MOTIFS[motif]) + "</option>";
      }).join("");
      return "<li><div class=\"repas\">" +
        "<span class=\"titre\">" + repas.rang + ". " + texte(r.titre) + "</span>" +
        "<span class=\"tags\">" + etiquettes(r) +
        "<span class=\"tag\">" + texte(duree) + "</span></span>" +
        "<div class=\"barre\"><select data-rang=\"" + repas.rang + "\">" + options +
        "</select><button class=\"secondaire\" data-refus=\"" + repas.rang +
        "\">Refuser</button></div></div></li>";
    }).join("");
  }

  function afficherSerie(serie) {
    serieCourante = serie;
    el("serie").hidden = false;
    const equilibre = serie.equilibre || {};
    const repartition = Object.keys(serie.repartition || {}).sort().map(function (a) {
      return a + " " + serie.repartition[a];
    }).join(", ");
    el("resume-serie").textContent =
      serie.repas.filter(function (r) { return r.etat === "retenu"; }).length + " repas · " +
      repartition + " · " + (equilibre.poissons || 0) + " poisson(s), " +
      (equilibre.sans_viande || 0) + " sans viande, " + (equilibre.frits || 0) + " friture(s)";
    el("repas").innerHTML = lignesRepas(serie);
    el("repas").querySelectorAll("[data-refus]").forEach(function (b) {
      b.addEventListener("click", function () { refuser(serie.id, b.dataset.refus); });
    });
    const relaches = (serie.relachements || []).map(function (r) { return r.contrainte; });
    el("relachements").textContent = relaches.length
      ? "Contraintes relâchées faute de stock : " + relaches.join(", ")
      : "";
    if (serie.motif === "stock_insuffisant") {
      message("avis-serie", "Stock insuffisant : la série est partielle. Lancez un amorçage" +
        " depuis l'écran État.", "attention");
    }
  }

  function suivreSerie(identifiant) {
    el("generer").disabled = true;
    if (minuteurSerie) { return; }
    minuteurSerie = window.setInterval(function () {
      api("/api/series/" + identifiant).then(function (serie) {
        if (serie.etat === "en_cours") { return; }
        window.clearInterval(minuteurSerie);
        minuteurSerie = null;
        el("generer").disabled = false;
        afficherSerie(serie);
      }).catch(function (err) {
        window.clearInterval(minuteurSerie);
        minuteurSerie = null;
        el("generer").disabled = false;
        message("avis-serie", err.message, "erreur");
      });
    }, 1000);
  }

  el("generer").addEventListener("click", function () {
    const convives = convivesChoisis();
    message("avis-serie", "", "");
    if (!convives.length) {
      message("avis-serie", "Choisissez au moins un convive.", "erreur");
      return;
    }
    el("serie").hidden = true;
    el("courses").hidden = true;
    el("valider").disabled = false;
    api("/api/series", { corps: {
      nb_repas: parseInt(el("nb-repas").value, 10) || 7,
      convives: convives
    } }).then(function (serie) {
      message("avis-serie", "Génération en cours…", "");
      suivreSerie(serie.id);
    }).catch(function (err) {
      message("avis-serie", err.code === "serie_en_cours"
        ? "Une génération tourne déjà." : err.message, "erreur");
    });
  });

  function refuser(identifiant, rang) {
    const choix = el("repas").querySelector("select[data-rang=\"" + rang + "\"]");
    const motif = choix ? choix.value : "pas_envie";
    const corps = { motif: motif };
    if (motif === "ingredient") {
      const repas = serieCourante.repas.filter(function (r) {
        return r.etat === "retenu" && String(r.rang) === String(rang);
      })[0];
      const saisi = window.prompt("Quel ingrédient ? (slug canonique)", "");
      if (!saisi) { return; }
      corps.ingredient_id = saisi.trim();
      corps.convive_slug = convivesChoisis()[0];
      void repas;
    }
    api("/api/series/" + identifiant + "/repas/" + rang + "/refus", { corps: corps })
      .then(function (reponse) {
        if (reponse.preference_proposee) {
          const p = reponse.preference_proposee;
          if (window.confirm("Exclure « " + p.ingredient_id + " » pour " + p.convive_slug +
                             " à l'avenir ?")) {
            return api("/api/series/" + identifiant + "/preferences/confirmer", { corps: p });
          }
        }
        return null;
      })
      .then(function () { return api("/api/series/" + identifiant); })
      .then(afficherSerie)
      .catch(function (err) {
        message("avis-serie", err.code === "aucun_remplacant"
          ? "Aucun remplaçant ne convient pour ce motif." : err.message, "erreur");
      });
  }

  // --- liste de courses ---

  function lignesCourses(courses) {
    let rayon = null;
    return courses.map(function (ligne) {
      const entete = ligne.rayon !== rayon
        ? "<li class=\"rayon\">" + texte(ligne.rayon || "Divers") + "</li>"
        : "";
      rayon = ligne.rayon;
      const quantite = ligne.unite || ligne.quantite !== 1
        ? ligne.quantite + (ligne.unite ? " " + texte(ligne.unite) : "")
        : "";
      const etat = ligne.publiee
        ? "<span class=\"tag\">publiée</span>"
        : "<span class=\"tag manquant\">à publier</span>";
      return entete + "<li><span class=\"titre\">" + texte(ligne.libelle) +
        (quantite ? " <span class=\"discret\">" + texte(quantite) + "</span>" : "") +
        "</span> " + etat +
        (ligne.facultatif ? " <span class=\"tag\">facultatif</span>" : "") + "</li>";
    }).join("");
  }

  function afficherCourses(courses, aPublier) {
    el("courses").hidden = false;
    el("lignes-courses").innerHTML = lignesCourses(courses);
    el("resume-courses").textContent = courses.length + " ligne(s)" +
      (aPublier ? ", " + aPublier + " à publier" : ", toutes publiées");
    el("republier").hidden = !aPublier;
  }

  el("valider").addEventListener("click", function () {
    if (!serieCourante) { return; }
    const identifiant = serieCourante.id;
    el("valider").disabled = true;
    api("/api/series/" + identifiant + "/valider", { corps: {} }).then(function (resultat) {
      const aPublier = resultat.courses.filter(function (l) { return !l.publiee; }).length;
      afficherCourses(resultat.courses, aPublier);
      message("avis-serie", aPublier
        ? "Série validée. " + aPublier + " ligne(s) n'ont pas pu être publiées."
        : "Série validée et liste publiée dans Home Assistant.",
        aPublier ? "attention" : "");
      el("repas").querySelectorAll("button").forEach(function (b) { b.disabled = true; });
    }).catch(function (err) {
      el("valider").disabled = false;
      message("avis-serie", err.message, "erreur");
    });
  });

  el("republier").addEventListener("click", function () {
    if (!serieCourante) { return; }
    const identifiant = serieCourante.id;
    api("/api/series/" + identifiant + "/courses/publier", { corps: {} })
      .then(function () { return api("/api/series/" + identifiant + "/courses"); })
      .then(function (vue) {
        afficherCourses(vue.courses, vue.a_publier);
        message("avis-serie", vue.a_publier
          ? vue.a_publier + " ligne(s) resistent encore."
          : "Liste entièrement publiée.", vue.a_publier ? "attention" : "");
      })
      .catch(function (err) { message("avis-serie", err.message, "erreur"); });
  });

  // --- amorcage de la page ---

  api("/api/sante").then(function (s) {
    el("bandeau").textContent = "Version " + s.version + ", schéma " + s.version_schema +
      ", " + s.vocabulaire.ingredients + " ingrédients au vocabulaire";
  }).catch(function (e) {
    el("bandeau").textContent = "Add-on injoignable : " + e.message;
  });
  rafraichirEtat();
})();
