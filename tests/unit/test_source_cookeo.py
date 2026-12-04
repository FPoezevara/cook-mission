"""Adaptateur du catalogue Cookeo (T030), exerce sur des fiches reelles reduites.

Les valeurs attendues viennent des fixtures de `tests/fixtures/sources/`, extraites du catalogue
reel. Les garde-fous testes ici repondent aux constats de research.md R13.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.ingredients import charger, depuis_source
from app.sources.base import Reponse
from app.sources.cookeo import (
    PARTS_DEFAUT,
    CleManquante,
    SourceCookeo,
    normaliser_fiche,
)

RACINE = Path(__file__).resolve().parents[2]
FIXTURES = RACINE / "tests" / "fixtures" / "sources"


def fiche(nom):
    return json.loads((FIXTURES / f"cookeo-{nom}.json").read_text())


@pytest.fixture(scope="module")
def voc():
    return charger(RACINE / "cook_mission" / "vocabulaire")


class FauxTransport:
    """Double de transport. Rend les reponses programmees et journalise les appels."""

    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.appels = []

    async def requete(self, slug, methode, url, entetes=None, corps=None,
                      respecte_robots=True):
        self.appels.append({"slug": slug, "methode": methode, "url": url,
                            "entetes": entetes or {}, "respecte_robots": respecte_robots})
        suivante = self.reponses.pop(0)
        if isinstance(suivante, Exception):
            raise suivante
        return suivante


def page(contenu, total_pages=1, total=None):
    charge = {"content": contenu,
              "page": {"totalPages": total_pages, "totalElements": total or len(contenu)}}
    return Reponse(200, json.dumps(charge).encode())


def entree(fid):
    return {"identifier": {"functionalId": fid}}


# --- normalisation d'une fiche ---------------------------------------------------------------

def test_plat_normalise():
    r = normaliser_fiche(fiche("plat"))
    assert r["source_slug"] == "cookeo"
    assert r["url_canonique"] == "cookeo://recette/3158982"
    assert r["titre"] == "Mijoté de poulet aux pommes de terre"
    assert r["type_plat"] == "plat"
    assert r["parts"] == 2 and r["parts_supposees"] == 0
    assert r["duree_min"] == 44
    assert r["cookeo_grouping_id"] == "3158982"
    assert r["etapes"] and all(isinstance(e, str) for e in r["etapes"])
    assert r["image_url"].startswith("https://")


def test_l_appareil_est_connu_par_construction():
    """Cette source ne sert que le multicuiseur : aucune deduction par mot-cle."""
    r = normaliser_fiche(fiche("plat"))
    assert r["appareil"] == "cookeo"
    assert r["appareil_confiance"] == 1.0


@pytest.mark.parametrize("nom,attendu", [
    ("plat", "plat"), ("dessert", "dessert"), ("repos", "entree"),
    ("parts_aberrantes", None),
])
def test_type_de_plat(nom, attendu):
    assert normaliser_fiche(fiche(nom))["type_plat"] == attendu


def test_la_duree_exclut_le_repos():
    """Le ballotin de foie gras annonce 2906 minutes au total pour 26 de travail reel."""
    f = fiche("repos")
    assert f["durations"]["totalTime"] == 2906
    assert f["durations"]["restingTime"] == 2880
    assert normaliser_fiche(f)["duree_min"] == 26


def test_un_nombre_de_parts_aberrant_retombe_sur_l_hypothese():
    f = fiche("parts_aberrantes")
    assert f["yield"]["quantity"] == 600.0
    r = normaliser_fiche(f)
    assert r["parts"] == PARTS_DEFAUT
    assert r["parts_supposees"] == 1, "l'hypothese doit etre signalee, pas masquee"


def test_une_duree_nulle_devient_absente():
    f = fiche("plat")
    f["durations"] = {"prepTime": 0, "cookingTime": 0, "offApplianceCookingTime": 0,
                      "restingTime": 0, "totalTime": 0}
    assert normaliser_fiche(f)["duree_min"] is None


def test_les_lignes_portent_leur_poids_et_leur_cle_stable():
    lignes = normaliser_fiche(fiche("plat"))["lignes"]
    assert [ligne["rang"] for ligne in lignes] == list(range(1, len(lignes) + 1))
    premiere = lignes[0]
    assert premiere["texte_source"] == "2 càs d’huile d’olive"
    assert premiere["quantite"] == 2.0
    assert premiere["unite_brute"] == "càs"
    assert premiere["grammes"] == 27.6
    assert premiere["cookeo_food_key"] == "M_FOOD_246"
    assert premiere["food_nom"] == "Huile d'olive"


def test_une_fiche_sans_grouping_retombe_sur_son_fid():
    f = fiche("plat")
    del f["groupingId"]
    r = normaliser_fiche(f)
    assert r["url_canonique"].endswith(f["fid"]["functionalId"])
    assert r["cookeo_grouping_id"] is None


def test_les_etapes_repliees_sur_steps_si_instructions_manque():
    f = fiche("plat")
    f.pop("instructions", None)
    f["steps"] = [{"applicationDescription": "Tout mettre dans la cuve."}, {"x": 1}]
    assert normaliser_fiche(f)["etapes"] == ["Tout mettre dans la cuve."]


# --- collecte des identifiants ----------------------------------------------------------------

async def test_les_identifiants_non_numeriques_sont_sautes():
    """24 % des entrees portent un chemin de ressource que le detail ne resout pas (R13)."""
    t = FauxTransport([page([entree("1065714"), entree("/v1/variants/50531/"),
                             entree("1068168")], total_pages=1)])
    src = SourceCookeo("cle")
    assert [f async for f in src.identifiants(t)] == ["1065714", "1068168"]


async def test_les_doublons_entre_pages_sont_ecartes():
    t = FauxTransport([
        page([entree("1"), entree("2")], total_pages=2),
        page([entree("2"), entree("3")], total_pages=2),
    ])
    src = SourceCookeo("cle")
    assert [f async for f in src.identifiants(t)] == ["1", "2", "3"]


async def test_la_cible_arrete_la_collecte():
    t = FauxTransport([page([entree(str(i)) for i in range(10)], total_pages=5)])
    src = SourceCookeo("cle")
    assert len([f async for f in src.identifiants(t, cible=3)]) == 3


async def test_une_page_en_echec_n_interrompt_pas_la_collecte():
    from app.sources.base import RequeteRefusee
    t = FauxTransport([
        page([entree("1")], total_pages=3),
        RequeteRefusee("500", statut=500),
        page([entree("3")], total_pages=3),
    ])
    src = SourceCookeo("cle")
    assert [f async for f in src.identifiants(t)] == ["1", "3"]


async def test_une_source_desactivee_interrompt_la_collecte():
    from app.sources.base import SourceDesactivee
    t = FauxTransport([page([entree("1")], total_pages=3), SourceDesactivee("coupe-circuit")])
    src = SourceCookeo("cle")
    with pytest.raises(SourceDesactivee):
        [f async for f in src.identifiants(t)]


async def test_la_recherche_ne_consulte_pas_robots_et_porte_la_cle():
    t = FauxTransport([page([entree("1")])])
    src = SourceCookeo("ma-cle")
    [f async for f in src.identifiants(t)]
    appel = t.appels[0]
    assert appel["respecte_robots"] is False
    assert appel["entetes"]["ApiKey"] == "ma-cle"
    assert appel["entetes"]["Content-Type"] == "application/json"


async def test_sans_cle_l_adaptateur_refuse_de_partir():
    t = FauxTransport([page([entree("1")])])
    src = SourceCookeo("")
    with pytest.raises(CleManquante, match="cookeo_apikey"):
        [f async for f in src.identifiants(t)]


async def test_recuperation_d_une_fiche():
    t = FauxTransport([Reponse(200, json.dumps(fiche("plat")).encode())])
    r = await SourceCookeo("cle").recette(t, "1068168")
    assert r["titre"] == "Mijoté de poulet aux pommes de terre"
    assert "1068168" in t.appels[0]["url"]
    assert t.appels[0]["respecte_robots"] is False


# --- resolution d'une ligne deja structuree ---------------------------------------------------

def test_une_ligne_de_source_se_resout_par_le_libelle_canonique(voc):
    ligne = depuis_source("2 càs d’huile d’olive", voc, quantite=2.0, unite_brute="càs",
                          grammes=27.6, cookeo_food_key="M_FOOD_246", food_nom="Huile d'olive")
    assert ligne.ingredient_id == "huile_olive"
    assert ligne.unite == "cuillere_a_soupe"
    assert ligne.grammes == 27.6
    assert ligne.analyse_par == "source"
    assert ligne.echec is None


def test_la_cle_stable_prime_sur_le_libelle(voc):
    """La cle du catalogue doit court-circuiter le libelle, meme si celui-ci est inconnu."""
    cle_libre = "M_FOOD_INVENTEE"
    assert cle_libre not in voc._par_food_key
    voc._par_food_key[cle_libre] = "riz"
    try:
        ligne = depuis_source("600 grammes de zorglub", voc, quantite=600.0, unite_brute="g",
                              cookeo_food_key=cle_libre, food_nom="Libelle inconnu")
        assert ligne.ingredient_id == "riz"
    finally:
        del voc._par_food_key[cle_libre]


def test_un_aliment_inconnu_part_en_consolidation(voc):
    ligne = depuis_source("125 g de zorglub éveiné", voc, quantite=125.0, unite_brute="g",
                          grammes=125.0, cookeo_food_key="M_FOOD_INCONNUE", food_nom="Zorglub")
    assert ligne.ingredient_id is None
    assert ligne.echec == "ingredient_inconnu"
    assert ligne.texte_source == "125 g de zorglub éveiné"


def test_le_texte_libre_n_est_jamais_utilise_pour_resoudre(voc):
    """Le texte libre nomme un ingredient connu, le libelle canonique non : rien ne doit resoudre.

    Si la resolution retombait sur le texte libre, elle trouverait « pomme de terre » ici et
    attribuerait un ingredient que la source ne designe pas.
    """
    assert voc.resoudre("pomme de terre") is not None
    ligne = depuis_source("250 g de gros cubes de pomme de terre épluchée", voc,
                          quantite=250.0, unite_brute="g", grammes=250.0,
                          cookeo_food_key="M_FOOD_INCONNUE", food_nom="Zorglub")
    assert ligne.ingredient_id is None
    assert ligne.echec == "ingredient_inconnu"


def test_une_unite_inconnue_du_vocabulaire_laisse_le_champ_vide(voc):
    ligne = depuis_source("1 tas de riz", voc, quantite=1.0, unite_brute="tas",
                          grammes=200.0, food_nom="Riz")
    assert ligne.unite is None
    assert ligne.grammes == 200.0, "l'agregation se fera sur les grammes"
    assert ligne.ingredient_id == "riz"


def test_une_ligne_sans_aliment_retombe_sur_l_analyseur(voc):
    """243 lignes du catalogue n'ont aucun aliment, dont de vrais ingredients non tagues."""
    ligne = depuis_source("150 g de pâtes tortiglioni", voc, quantite=None, unite_brute=None)
    assert ligne.ingredient_id == "pates"
    assert ligne.quantite == 150
    assert ligne.unite == "gramme"
    assert ligne.analyse_par == "regles", "l'analyse vient des regles, pas de la source"


def test_une_ligne_de_materiel_sans_aliment_devient_facultative(voc):
    ligne = depuis_source("Papier sulfurisé", voc)
    assert ligne.facultatif is True
    assert ligne.ingredient_id is None
