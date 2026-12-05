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
      const actif = b.dataset.ecran === nom;
      b.classList.toggle("actif", actif);
      b.setAttribute("aria-current", String(actif));
    });
    if (nom === "etat") { rafraichirEtat(); }
    if (nom === "stock") { chargerStock(); }
    if (nom === "generation") { chargerConvives(); }
    if (nom === "preferences") { chargerPreferences(); }
    if (nom === "consolidation") { chargerConsolidation(); }
  }

  document.querySelectorAll("#onglets button").forEach(function (b) {
    b.addEventListener("click", function () { montrer(b.dataset.ecran); });
  });

  // --- ecran Etat ---

  function parAppareil(repartition, total) {
    const slugs = Object.keys(repartition || {}).sort();
    if (!slugs.length) { return "<p class=\"discret\">Aucune recette taguée.</p>"; }
    return slugs.map(function (slug) {
      return ligne(libelleTag(slug), repartition[slug]) + jauge(repartition[slug], total);
    }).join("");
  }

  function jauge(valeur, total) {
    return "<meter class=\"part\" aria-hidden=\"true\" min=\"0\" max=\"" +
      (total || 1) + "\" value=\"" + texte(valeur) + "\"></meter>";
  }

  function etatSources(sources) {
    return (sources || []).map(function (s) {
      const etiquette = s.active ? "Active" : "Coupée (" + (s.dernier_motif || "?") + ")";
      return ligne(s.slug + (s.appareil_dedie ? " — source dédiée" : ""), etiquette);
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
        ligne("Catégories à traduire", e.categories_en_attente);
      el("seuil").innerHTML = ligne("Seuil de non-répétition", e.seuil_non_repetition);
      el("appareils").innerHTML = parAppareil(e.stock_par_appareil, e.stock.resolues);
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

  function libelleTag(valeur) {
    const libelles = {
      airfryer: "Airfryer", cookeo: "Cookeo", four: "Four", poele: "Poêle",
      oeuf: "Œuf", vegetal: "Végétal", entree: "Entrée", feculent: "Féculent",
      en_consolidation: "En consolidation", ecartee: "Écartée"
    };
    return Object.hasOwn(libelles, valeur) ? libelles[valeur] : String(valeur).replace(/_/g, " ");
  }

  function etiquettes(r) {
    const tags = [r.appareil, r.proteine, r.feculent, r.type_plat];
    if (r.appareil_secondaire) { tags.push("secondaire"); }
    if (r.frit) { tags.push("frit"); }
    return tags.filter(Boolean).map(function (t) {
      return "<span class=\"tag\">" + texte(libelleTag(t)) + "</span>";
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
          (r.etat !== "resolue" ? "<span class=\"tag etat\">" + texte(libelleTag(r.etat)) + "</span>" : "") +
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
            "\" checked><span class=\"initiale\" aria-hidden=\"true\">" +
            texte(String(c.libelle || "").charAt(0).toUpperCase()) +
            "</span>" + texte(c.libelle) + "</label>";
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
        "<span class=\"rang\">Repas " + repas.rang + "</span>" +
        "<span class=\"titre\">" + texte(r.titre) + "</span>" +
        "<span class=\"tags\">" + etiquettes(r) +
        "<span class=\"tag\">" + texte(duree) + "</span></span>" +
        "<div class=\"barre\"><select aria-label=\"Motif du refus\" data-rang=\"" + repas.rang + "\">" + options +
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
    el("garde-manger").hidden = true;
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
      const quantite = quantiteLisible(ligne);
      const etat = ligne.publiee
        ? "<span class=\"tag\">publiée</span>"
        : "<span class=\"tag manquant\">à publier</span>";
      return entete + "<li><span class=\"titre\">" + texte(ligne.libelle) +
        (quantite ? " <span class=\"discret\">" + texte(quantite) + "</span>" : "") +
        "</span> " + etat +
        (ligne.facultatif ? " <span class=\"tag\">facultatif</span>" : "") + "</li>";
    }).join("");
  }

  function quantiteLisible(ligne) {
    return ligne.unite || ligne.quantite !== 1
      ? ligne.quantite + (ligne.unite ? " " + texte(ligne.unite) : "")
      : "";
  }

  function lignesGardeManger(lignes) {
    return lignes.map(function (ligne) {
      const quantite = quantiteLisible(ligne);
      const cle = ligne.ingredient_id + "|" + (ligne.unite || "");
      const action = ligne.publiee
        ? "<span class=\"tag\">ajoutée</span>"
        : "<button class=\"secondaire\" data-ajouter=\"" + texte(cle) + "\">Ajouter</button>";
      return "<li><span class=\"titre\">" + texte(ligne.libelle) +
        (quantite ? " <span class=\"discret\">" + texte(quantite) + "</span>" : "") +
        "</span> " + action + "</li>";
    }).join("");
  }

  function afficherGardeManger(lignes) {
    const reserve = lignes || [];
    el("garde-manger").hidden = reserve.length === 0;
    el("lignes-garde-manger").innerHTML = lignesGardeManger(reserve);
    el("lignes-garde-manger").querySelectorAll("[data-ajouter]").forEach(function (b) {
      b.addEventListener("click", function () { ajouterGardeManger(b.dataset.ajouter, b); });
    });
  }

  function ajouterGardeManger(cle, bouton) {
    if (!serieCourante) { return; }
    const parts = cle.split("|");
    const corps = { ingredient_id: parts[0] };
    if (parts[1]) { corps.unite = parts[1]; }
    bouton.disabled = true;
    api("/api/series/" + serieCourante.id + "/courses/garde-manger", { corps: corps })
      .then(function () { return api("/api/series/" + serieCourante.id + "/courses"); })
      .then(function (vue) {
        afficherCourses(vue.courses, vue.a_publier, vue.garde_manger);
        message("avis-serie", "Ligne ajoutée à la liste de courses.", "");
      })
      .catch(function (err) {
        bouton.disabled = false;
        message("avis-serie", err.message, "erreur");
      });
  }

  function afficherCourses(courses, aPublier, reserve) {
    el("courses").hidden = false;
    el("lignes-courses").innerHTML = lignesCourses(courses);
    el("resume-courses").textContent = courses.length + " ligne(s)" +
      (aPublier ? ", " + aPublier + " à publier" : ", toutes publiées");
    el("republier").hidden = !aPublier;
    afficherGardeManger(reserve);
  }

  el("valider").addEventListener("click", function () {
    if (!serieCourante) { return; }
    const identifiant = serieCourante.id;
    el("valider").disabled = true;
    api("/api/series/" + identifiant + "/valider", { corps: {} }).then(function (resultat) {
      const aPublier = resultat.courses.filter(function (l) { return !l.publiee; }).length;
      afficherCourses(resultat.courses, aPublier, resultat.garde_manger);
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
        afficherCourses(vue.courses, vue.a_publier, vue.garde_manger);
        message("avis-serie", vue.a_publier
          ? vue.a_publier + " ligne(s) resistent encore."
          : "Liste entièrement publiée.", vue.a_publier ? "attention" : "");
      })
      .catch(function (err) { message("avis-serie", err.message, "erreur"); });
  });

  // --- ecran Preferences ---

  let convives = [];
  let appareils = [];
  let reglages = {};
  let gouts = { aime: [], exclut: [] };

  const CHAMPS_REGLAGES = [
    ["marge_restes", "Marge de restes", 0.05],
    ["fenetre_non_repetition_jours", "Fen\u00eatre de non-r\u00e9p\u00e9tition (jours)", 1],
    ["fenetre_plancher_jours", "Plancher non relach\u00e9 (jours)", 1],
    ["cadence_par_source", "Cadence par source (s)", 0.5],
    ["duree_confort_min", "Dur\u00e9e de confort (min, 0 = sans effet)", 5]
  ];
  const CHAMPS_PLAFONDS = [
    ["poissons_min", "Poissons au minimum"],
    ["poissons_max", "Poissons au maximum"],
    ["sans_viande_min", "Repas sans viande au minimum"],
    ["frits_max", "Fritures au maximum"],
    ["seuil_application", "Seuil d'application (repas)"]
  ];

  function chargerPreferences() {
    return Promise.all([
      api("/api/convives"), api("/api/appareils"), api("/api/reglages")
    ]).then(function (reponses) {
      convives = reponses[0];
      appareils = reponses[1];
      reglages = reponses[2];
      rendreConvives();
      rendreAppareils();
      rendreReglages();
      choisirConvive(convives.length ? convives[0].slug : null);
    }).catch(function (err) {
      message("avis-reglages", err.message, "erreur");
    });
  }

  function rendreConvives() {
    el("liste-convives").innerHTML = convives.map(function (c) {
      return "<div class=\"ligne\"><span>" + texte(c.libelle) + "</span>" +
        "<label class=\"case\"><input type=\"checkbox\" data-convive=\"" + texte(c.slug) +
        "\"" + (c.actif ? " checked" : "") + "> actif</label>" +
        "<label class=\"case\"><input type=\"checkbox\" data-strictes=\"" + texte(c.slug) +
        "\"" + (c.exclusions_strictes ? " checked" : "") +
        "> exclusions strictes</label></div>";
    }).join("");
    el("liste-convives").querySelectorAll("[data-convive]").forEach(function (c) {
      c.addEventListener("change", function () {
        const convive = convives.filter(function (x) { return x.slug === c.dataset.convive; })[0];
        enregistrerConvive(convive, { actif: c.checked });
      });
    });
    el("liste-convives").querySelectorAll("[data-strictes]").forEach(function (c) {
      c.addEventListener("change", function () {
        const convive = convives.filter(function (x) { return x.slug === c.dataset.strictes; })[0];
        enregistrerConvive(convive, { exclusions_strictes: c.checked });
      });
    });
    el("convive-choisi").innerHTML = convives.map(function (c) {
      return "<option value=\"" + texte(c.slug) + "\">" + texte(c.libelle) + "</option>";
    }).join("");
  }

  function enregistrerConvive(convive, champs) {
    const corps = {
      libelle: convive.libelle,
      actif: convive.actif ? true : false,
      exclusions_strictes: convive.exclusions_strictes ? true : false
    };
    api("/api/convives/" + convive.slug, { method: "PUT",
                                           corps: Object.assign(corps, champs) })
      .then(chargerPreferences)
      .catch(function (err) { message("avis-reglages", err.message, "erreur"); });
  }

  function choisirConvive(slug) {
    if (!slug) { el("gouts").innerHTML = ""; return; }
    el("convive-choisi").value = slug;
    const convive = convives.filter(function (c) { return c.slug === slug; })[0] || {};
    gouts = { aime: (convive.aime || []).slice(), exclut: (convive.exclut || []).slice() };
    rendreGouts();
  }

  function rendreGouts() {
    function bloc(sens, titre) {
      const lignes = gouts[sens].map(function (slug) {
        return "<li>" + texte(slug) +
          " <button class=\"secondaire\" data-retirer=\"" + sens + ":" + texte(slug) +
          "\">retirer</button></li>";
      }).join("");
      return "<div class=\"gout\"><h4>" + titre + "</h4><ul class=\"courses\">" +
        (lignes || "<li class=\"discret\">aucun</li>") + "</ul></div>";
    }
    el("gouts").innerHTML = bloc("aime", "Aime") + bloc("exclut", "Exclut");
    el("gouts").querySelectorAll("[data-retirer]").forEach(function (b) {
      b.addEventListener("click", function () {
        const parts = b.dataset.retirer.split(":");
        gouts[parts[0]] = gouts[parts[0]].filter(function (s) { return s !== parts[1]; });
        enregistrerGouts();
      });
    });
  }

  function enregistrerGouts() {
    const slug = el("convive-choisi").value;
    if (!slug) { return; }
    api("/api/convives/" + slug + "/preferences", { method: "PUT", corps: gouts })
      .then(function () {
        message("avis-reglages", "Go\u00fbts de " + slug + " enregistr\u00e9s.", "");
        return chargerPreferences();
      })
      .catch(function (err) {
        message("avis-reglages", err.details && err.details.rejetes
          ? "Ingr\u00e9dients inconnus : " + err.details.rejetes.join(", ")
          : err.message, "erreur");
        chargerPreferences();
      });
  }

  let minuteurRecherche = null;
  el("recherche-ingredient").addEventListener("input", function () {
    const terme = el("recherche-ingredient").value.trim();
    if (minuteurRecherche) { window.clearTimeout(minuteurRecherche); }
    if (terme.length < 2) { return; }
    minuteurRecherche = window.setTimeout(function () {
      api("/api/ingredients?q=" + encodeURIComponent(terme)).then(function (trouves) {
        el("vocabulaire").innerHTML = trouves.map(function (i) {
          return "<option value=\"" + texte(i.slug) + "\">" + texte(i.libelle) + "</option>";
        }).join("");
      }).catch(function () { });
    }, 200);
  });

  function ajouterGout(sens) {
    const slug = el("recherche-ingredient").value.trim();
    if (!slug) { return; }
    const autre = sens === "aime" ? "exclut" : "aime";
    gouts[autre] = gouts[autre].filter(function (s) { return s !== slug; });
    if (gouts[sens].indexOf(slug) === -1) { gouts[sens].push(slug); }
    el("recherche-ingredient").value = "";
    enregistrerGouts();
  }

  el("ajouter-aime").addEventListener("click", function () { ajouterGout("aime"); });
  el("ajouter-exclut").addEventListener("click", function () { ajouterGout("exclut"); });
  el("convive-choisi").addEventListener("change", function () {
    choisirConvive(el("convive-choisi").value);
  });

  el("ajouter-convive").addEventListener("click", function () {
    const libelle = el("nouveau-convive").value.trim();
    if (!libelle) { return; }
    const slug = libelle.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
    api("/api/convives/" + slug, { method: "PUT", corps: { libelle: libelle, actif: true } })
      .then(function () {
        el("nouveau-convive").value = "";
        return chargerPreferences();
      })
      .catch(function (err) { message("avis-reglages", err.message, "erreur"); });
  });

  function rendreAppareils() {
    el("appareils-reglage").innerHTML = appareils.map(function (a) {
      return "<div class=\"appareil-reglage\"><div class=\"ligne\"><span>" +
        texte(a.libelle) + "</span><span>" +
        "<input type=\"number\" step=\"0.05\" min=\"0\" max=\"1\" value=\"" +
        a.part_cible + "\" aria-label=\"Part cible : " + texte(a.libelle) +
        "\" data-part=\"" + texte(a.slug) + "\" style=\"width:5rem\">" +
        "<label class=\"case\"><input type=\"checkbox\" data-actif=\"" + texte(a.slug) +
        "\"" + (a.actif ? " checked" : "") + "> actif</label></span></div>" + jauge(a.part_cible, 1) + "</div>";
    }).join("");
  }

  el("appareils-reglage").addEventListener("input", function (e) {
    if (e.target.matches("[data-part]")) {
      e.target.closest(".appareil-reglage").querySelector("meter").value = Number(e.target.value);
    }
  });

  el("enregistrer-appareils").addEventListener("click", function () {
    const charge = appareils.map(function (a) {
      const part = el("appareils-reglage").querySelector("[data-part=\"" + a.slug + "\"]");
      const actif = el("appareils-reglage").querySelector("[data-actif=\"" + a.slug + "\"]");
      return { slug: a.slug, part_cible: parseFloat(part.value) || 0, actif: actif.checked };
    });
    api("/api/appareils", { method: "PUT", corps: charge }).then(function (maj) {
      appareils = maj;
      rendreAppareils();
      message("avis-reglages", "Parts cibles enregistr\u00e9es.", "");
    }).catch(function (err) {
      message("avis-reglages", err.code === "parts_cibles"
        ? err.message : err.message, "erreur");
    });
  });

  function champNombre(cle, libelle, pas, valeur) {
    return "<div class=\"ligne\"><span>" + texte(libelle) + "</span>" +
      "<input type=\"number\" aria-label=\"" + texte(libelle) + "\" step=\"" + pas + "\" value=\"" +
      (valeur === undefined || valeur === null ? "" : valeur) +
      "\" data-reglage=\"" + cle + "\" style=\"width:6rem\"></div>";
  }

  function rendreReglages() {
    const plafonds = reglages.plafonds || {};
    el("reglages").innerHTML =
      CHAMPS_REGLAGES.map(function (c) {
        return champNombre(c[0], c[1], c[2], reglages[c[0]]);
      }).join("") +
      "<div class=\"ligne\"><span>Entit\u00e9 de la liste de courses</span>" +
      "<input value=\"" + texte(reglages.todo_entity_id || "") +
      "\" aria-label=\"Entité de la liste de courses\" data-reglage=\"todo_entity_id\"></div>" +
      CHAMPS_PLAFONDS.map(function (c) {
        return champNombre(c[0], c[1], 1, plafonds[c[0]]);
      }).join("");
  }

  el("enregistrer-reglages").addEventListener("click", function () {
    const charge = { plafonds: {} };
    el("reglages").querySelectorAll("[data-reglage]").forEach(function (champ) {
      const cle = champ.dataset.reglage;
      if (champ.value === "") { return; }
      if (cle === "todo_entity_id") {
        charge[cle] = champ.value.trim();
      } else if (CHAMPS_PLAFONDS.some(function (c) { return c[0] === cle; })) {
        charge.plafonds[cle] = parseFloat(champ.value);
      } else {
        charge[cle] = parseFloat(champ.value);
      }
    });
    api("/api/reglages", { method: "PUT", corps: charge }).then(function (maj) {
      reglages = maj;
      rendreReglages();
      message("avis-reglages", "R\u00e9glages enregistr\u00e9s.", "");
    }).catch(function (err) { message("avis-reglages", err.message, "erreur"); });
  });

  // --- ecran Consolidation ---

  const LIBELLES_TYPES = {
    plat: "Plat", entree: "Entr\u00e9e", dessert: "Dessert",
    accompagnement: "Accompagnement", boisson: "Boisson"
  };

  function rendreCategories(vue) {
    const attente = (vue && vue.en_attente) || [];
    const types = (vue && vue.types_plat) || [];
    el("categories").innerHTML = attente.length
      ? attente.map(function (c) {
          const boutons = types.map(function (t) {
            return "<button class=\"secondaire\" data-ranger=\"" +
              texte(c.categorie_source) + "\u001f" + texte(t) + "\">" +
              texte(LIBELLES_TYPES[t] || t) + "</button>";
          }).join(" ");
          return "<li><span class=\"titre\">" + texte(c.categorie_source) + "</span> " +
            "<span class=\"discret\">" + texte(c.n) + " recette(s), " +
            texte(c.source_slug) + "</span><div class=\"barre\">" + boutons + "</div></li>";
        }).join("")
      : "<li class=\"discret\">aucune cat\u00e9gorie en attente</li>";
    el("categories").querySelectorAll("[data-ranger]").forEach(function (b) {
      b.addEventListener("click", function () { ranger(b.dataset.ranger, b); });
    });
  }

  function ranger(cle, bouton) {
    const parts = cle.split("\u001f");
    message("avis-consolidation", "", "");
    bouton.disabled = true;
    api("/api/categories", { method: "PUT", corps: {
      categorie_source: parts[0], type_plat: parts[1]
    } }).then(function (resultat) {
      message("avis-consolidation", "« " + parts[0] + " » rang\u00e9 en " +
        (LIBELLES_TYPES[parts[1]] || parts[1]).toLowerCase() + " : " +
        resultat.recettes_classees + " recette(s) class\u00e9e(s).", "");
      rendreCategories(resultat.en_attente
        ? { en_attente: resultat.en_attente, types_plat: Object.keys(LIBELLES_TYPES) }
        : null);
      return chargerConsolidation();
    }).catch(function (err) {
      bouton.disabled = false;
      message("avis-consolidation", err.message, "erreur");
    });
  }

  function chargerConsolidation() {
    return Promise.all([api("/api/etat"), api("/api/consolidation/lots"),
                        api("/api/categories")])
      .then(function (reponses) {
        const etat = reponses[0];
        rendreCategories(reponses[2]);
        el("attente").innerHTML =
          ligne("Lignes \u00e0 consolider", etat.lignes_en_attente) +
          ligne("Cat\u00e9gories \u00e0 traduire", etat.categories_en_attente) +
          ligne("Recettes en consolidation", etat.stock.en_consolidation);
        el("lots").innerHTML = reponses[1].length
          ? reponses[1].map(function (lot) {
              const etatLot = lot.reimporte_le
                ? "<span class=\"tag\">r\u00e9import\u00e9, " +
                  (lot.nb_resolues || 0) + " r\u00e9solues</span>"
                : "<span class=\"tag manquant\">en attente</span>";
              return "<li><span class=\"titre\">" + texte(lot.id) + "</span> " +
                texte(lot.nb_lignes) + " lignes " + etatLot +
                " <a href=\"" + base + "/api/consolidation/lots/" + texte(lot.id) +
                "/fichier\" download>t\u00e9l\u00e9charger</a></li>";
            }).join("")
          : "<li class=\"discret\">aucun lot</li>";
      })
      .catch(function (err) { message("avis-consolidation", err.message, "erreur"); });
  }

  el("exporter").addEventListener("click", function () {
    message("avis-consolidation", "", "");
    api("/api/consolidation/export", { corps: {} }).then(function (lot) {
      message("avis-consolidation", "Lot " + lot.id + " export\u00e9 : " + lot.nb_lignes +
        " lignes, " + lot.nb_tags_manquants + " recettes sans appareil.", "");
      window.location.href = base + lot.url;
      return chargerConsolidation();
    }).catch(function (err) {
      message("avis-consolidation", err.code === "rien_a_consolider"
        ? "Rien \u00e0 consolider pour l'instant." : err.message, "erreur");
    });
  });

  el("importer").addEventListener("click", function () {
    const champ = el("fichier-lot");
    if (!champ.files || !champ.files.length) {
      message("avis-consolidation", "Choisissez d'abord un fichier.", "erreur");
      return;
    }
    const lecteur = new FileReader();
    lecteur.onload = function () {
      let charge;
      try {
        charge = JSON.parse(lecteur.result);
      } catch (e) {
        message("avis-consolidation", "Fichier JSON illisible : " + e.message, "erreur");
        return;
      }
      const identifiant = charge.lot;
      if (!identifiant) {
        message("avis-consolidation", "Le fichier ne porte pas de champ « lot ».", "erreur");
        return;
      }
      api("/api/consolidation/lots/" + identifiant + "/import", { corps: charge })
        .then(function (rendu) {
          el("compte-rendu").innerHTML =
            ligne("Lignes rattach\u00e9es", rendu.lignes_rattachees) +
            ligne("Ingr\u00e9dients cr\u00e9\u00e9s", rendu.ingredients_crees) +
            ligne("Ingr\u00e9dients compl\u00e9t\u00e9s", rendu.ingredients_fusionnes) +
            ligne("Unit\u00e9s cr\u00e9\u00e9es", rendu.unites_creees) +
            ligne("Tags appliqu\u00e9s", rendu.tags_appliques) +
            ligne("Recettes r\u00e9solues", rendu.recettes_resolues) +
            (rendu.rejets.length
              ? "<h4>Rejets</h4><ul class=\"courses\">" + rendu.rejets.map(function (r) {
                  return "<li><span class=\"tag manquant\">" + texte(r.quoi) + "</span> " +
                    texte(r.ref) + " : " + texte(r.raison) + "</li>";
                }).join("") + "</ul>"
              : "");
          message("avis-consolidation", rendu.rejets.length
            ? rendu.recettes_resolues + " recettes r\u00e9solues, " + rendu.rejets.length +
              " entr\u00e9e(s) rejet\u00e9e(s)."
            : rendu.recettes_resolues + " recettes r\u00e9solues.",
            rendu.rejets.length ? "attention" : "");
          champ.value = "";
          return chargerConsolidation();
        })
        .catch(function (err) {
          message("avis-consolidation", err.message, "erreur");
        });
    };
    lecteur.readAsText(champ.files[0]);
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
