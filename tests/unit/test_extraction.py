"""Extraction d'une fiche de source vers la forme persistee (T032).

Les fiches viennent du catalogue reel, reduites aux champs lus par l'adaptateur. Deux points sont
contractuels et testes ici : l'identifiant stable, et l'hypothese de quatre parts tracee par
`parts_supposees` plutot que silencieuse.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from app import extraction
from app.ingredients import charger
from app.sources.cookeo import normaliser_fiche

RACINE = Path(__file__).resolve().parents[2]
FIXTURES = RACINE / "tests" / "fixtures" / "sources"


def fiche(nom):
    return json.loads((FIXTURES / f"cookeo-{nom}.json").read_text())


@pytest.fixture(scope="module")
def voc():
    return charger(RACINE / "cook_mission" / "vocabulaire")


def test_identifiant_stable_et_distinct():
    a = extraction.identifiant("cookeo", "cookeo://recette/1")
    assert a == extraction.identifiant("cookeo", "cookeo://recette/1")
    assert a != extraction.identifiant("marmiton", "cookeo://recette/1")
    assert len(a) == extraction.ID_LONGUEUR


def test_extraction_d_un_plat_cookeo(voc):
    extraite = extraction.extraire(normaliser_fiche(fiche("plat")), voc)
    assert extraite.source_slug == "cookeo"
    assert extraite.url_canonique.startswith("cookeo://recette/")
    assert extraite.titre
    assert extraite.appareil == "cookeo"
    assert extraite.appareil_confiance == 1.0
    assert extraite.type_plat == "plat"
    assert extraite.lignes
    # Le catalogue structure ses ingredients : les lignes ne passent pas par l'analyseur.
    assert all(ligne.analyse_par == "source" for ligne in extraite.lignes
               if ligne.ingredient_id)
    assert extraite.parts_supposees == 0
    assert json.loads(extraite.etapes_json) == extraite.etapes


def test_parts_absentes_posees_a_quatre_et_signalees(voc):
    brute = normaliser_fiche(fiche("plat"))
    brute["parts"] = None
    brute["parts_supposees"] = False
    extraite = extraction.extraire(brute, voc)
    assert extraite.parts == extraction.PARTS_DEFAUT
    assert extraite.parts_supposees == 1


def test_parts_aberrantes_ramenees_par_l_adaptateur(voc):
    extraite = extraction.extraire(normaliser_fiche(fiche("parts_aberrantes")), voc)
    assert extraite.parts == extraction.PARTS_DEFAUT
    assert extraite.parts_supposees == 1


def test_fiche_sans_titre_refusee(voc):
    with pytest.raises(extraction.FicheInexploitable):
        extraction.extraire({"source_slug": "x", "url_canonique": "u", "titre": "  ",
                             "lignes": []}, voc)


def test_lignes_sans_tag_de_source_passent_par_les_regles(voc):
    brute = {"source_slug": "marmiton", "url_canonique": "https://ex/r", "titre": "Pates",
             "etapes": ["Faire cuire les pates a la poele."],
             "lignes": [{"texte_source": "150 g de pates"},
                        {"texte_source": "2 gousses d'ail"}]}
    extraite = extraction.extraire(brute, voc)
    assert [ligne.analyse_par for ligne in extraite.lignes] == ["regles", "regles"]
    assert extraite.lignes[0].quantite == 150
    assert extraite.lignes[0].unite == "gramme"
    assert extraite.feculent == "pates"
    assert extraite.appareil == "poele"


def test_lignes_vides_ignorees(voc):
    brute = {"source_slug": "marmiton", "url_canonique": "https://ex/r", "titre": "Plat",
             "etapes": [], "lignes": [{"texte_source": "  "}, {"texte_source": "2 oeufs"}]}
    assert len(extraction.extraire(brute, voc).lignes) == 1


def test_lignes_non_resolues_comptees_hors_facultatif(voc):
    brute = {"source_slug": "marmiton", "url_canonique": "https://ex/r", "titre": "Plat",
             "etapes": [], "lignes": [
                 {"texte_source": "2 oeufs"},
                 {"texte_source": "1 zorglub"},
                 {"texte_source": "du brouzouf (facultatif)"}]}
    extraite = extraction.extraire(brute, voc)
    assert extraite.lignes_non_resolues == 1
    assert extraite.slugs_resolus == ["oeuf"]


def test_rendement_texte_vers_parts():
    assert extraction._parts_depuis_rendement("4 parts") == 4
    assert extraction._parts_depuis_rendement("Pour 6 personnes") == 6
    assert extraction._parts_depuis_rendement("servings") is None
    assert extraction._parts_depuis_rendement(None) is None


def test_appel_absorbe_l_absence_d_un_champ():
    class Scraper:
        def title(self):
            return "Titre"

        def image(self):
            raise KeyError("image")

    scraper = Scraper()
    assert extraction._appeler(scraper, "title") == "Titre"
    assert extraction._appeler(scraper, "image", "defaut") == "defaut"

