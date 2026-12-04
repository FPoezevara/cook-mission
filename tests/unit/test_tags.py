"""Deduction des tags de tri d'une recette (T027, research.md R5).

Aucune affectation par defaut : une recette sans indice d'appareil reste non taguee et part en
consolidation, parce qu'un tag faux fausserait les quotas de FR-017 sans que cela se voie.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from app.ingredients import charger
from app.tags import deduire

VOCABULAIRE = Path(__file__).resolve().parents[2] / "cook_mission" / "vocabulaire"


@pytest.fixture(scope="module")
def voc():
    return charger(VOCABULAIRE)


# --- appareil -------------------------------------------------------------------------------

def test_mot_cle_dans_le_titre_porte_la_confiance_du_titre(voc):
    t = deduire("Poulet au Cookeo", ["Mettre le tout dans la cuve."], ["blanc_de_poulet"], voc)
    assert t.appareil == "cookeo"
    assert t.appareil_confiance == 0.9


def test_mot_cle_dans_les_etapes_porte_la_confiance_des_etapes(voc):
    t = deduire("Poulet basquaise", ["Faire revenir les oignons a la poele."],
                ["blanc_de_poulet", "oignon"], voc)
    assert t.appareil == "poele"
    assert t.appareil_confiance == 0.7


def test_airfryer_reconnu_sous_ses_differentes_formes(voc):
    for texte in ["Frites a l'airfryer", "Poulet air fryer", "Legumes a la friteuse a air"]:
        assert deduire(texte, [], ["pomme_de_terre"], voc).appareil == "airfryer"


def test_la_priorite_des_regles_tranche_entre_deux_indices(voc):
    """Le cookeo est prioritaire : il gagne meme trouve dans les etapes contre un four au titre."""
    t = deduire("Gratin au four", ["Cuire au cookeo 15 minutes.", "Finir au four."],
                ["pomme_de_terre"], voc)
    assert t.appareil == "cookeo"
    assert t.appareil_confiance == 0.7, "la confiance suit le champ de la correspondance"


def test_accents_indifferents(voc):
    assert deduire("Préchauffer au four", [], ["oeuf"], voc).appareil == "four"
    assert deduire("Cuisson à la poêle", [], ["oeuf"], voc).appareil == "poele"


def test_aucun_indice_laisse_l_appareil_nul(voc):
    t = deduire("Salade de lentilles", ["Melanger tous les ingredients."], ["lentille"], voc)
    assert t.appareil is None
    assert t.appareil_confiance is None
    assert t.complet is False
    assert t.manque == ["appareil"]


# --- proteine -------------------------------------------------------------------------------

@pytest.mark.parametrize("ingredients,attendu", [
    (["blanc_de_poulet", "oignon"], "volaille"),
    (["boeuf_hache", "tomate"], "viande_rouge"),
    (["saumon", "citron"], "poisson"),
    (["crevette", "riz"], "fruits_de_mer"),
    (["lardons", "pates"], "porc"),
    (["oeuf", "lait"], "oeuf"),
    (["lentille", "carotte"], "vegetal"),
])
def test_proteine_deduite_des_ingredients(voc, ingredients, attendu):
    assert deduire("Plat", ["Au four."], ingredients, voc).proteine == attendu


def test_priorite_entre_plusieurs_proteines(voc):
    """L'ordre est declare dans le vocabulaire : le poisson passe devant, car les plafonds
    d'equilibre comptent les repas de poisson."""
    assert deduire("Plat", ["Au four."], ["saumon", "lardons"], voc).proteine == "poisson"
    assert deduire("Plat", ["Au four."], ["blanc_de_poulet", "lardons"], voc).proteine == "volaille"


def test_sans_ingredient_porteur_de_proteine_le_plat_est_vegetal(voc):
    assert deduire("Ratatouille", ["Au four."], ["courgette", "aubergine", "tomate"],
                   voc).proteine == "vegetal"


# --- feculent, legume, friture --------------------------------------------------------------

@pytest.mark.parametrize("ingredients,attendu", [
    (["pates", "tomate"], "pates"),
    (["riz", "crevette"], "riz"),
    (["pomme_de_terre"], "pomme_de_terre"),
    (["lentille"], "legumineuse"),
    (["semoule"], "cereale"),
    (["blanc_de_poulet", "courgette"], "aucun"),
])
def test_feculent(voc, ingredients, attendu):
    assert deduire("Plat", ["Au four."], ingredients, voc).feculent == attendu


@pytest.mark.parametrize("ingredients,attendu", [
    (["blanc_de_poulet", "courgette"], 1),
    (["blanc_de_poulet", "pates"], 0),
    (["carotte", "poireau"], 1),
])
def test_presence_de_legume(voc, ingredients, attendu):
    assert deduire("Plat", ["Au four."], ingredients, voc).legume == attendu


def test_friture_par_mot_cle_pas_par_appareil(voc):
    """Le tag `frit` porte sur l'aliment, pas sur l'appareil.

    Mesure du 04/12/2026 : la regle d'origine marquait `frit` toute recette d'airfryer. Or une
    friteuse a air cuit a l'air chaud, c'est tout son interet, et le plafond `frits_max` entrait
    alors en collision frontale avec la part cible de l'airfryer, que FR-017 veut prioritaire.
    Une courgette rotie a l'airfryer n'est pas une friture ; des nuggets panes en sont une, quel
    que soit l'appareil qui les cuit.
    """
    assert deduire("Beignets", ["Frire dans un bain d'huile."], ["farine"], voc).frit == 1
    assert deduire("Frites a l'airfryer", ["Cuire 20 minutes."], ["pomme_de_terre"], voc).frit == 1
    assert deduire("Nuggets de poulet", ["Cuire a l'airfryer."], ["blanc_de_poulet"], voc).frit == 1
    assert deduire("Courgettes a l'airfryer", ["Cuire 15 minutes a l'airfryer."],
                   ["courgette"], voc).frit == 0
    assert deduire("Poulet roti", ["Enfourner 45 minutes."], ["blanc_de_poulet"], voc).frit == 0


# --- completude -----------------------------------------------------------------------------

def test_tags_complets(voc):
    t = deduire("Poulet au cookeo", ["Cuire."], ["blanc_de_poulet", "carotte", "riz"], voc)
    assert t.complet is True
    assert t.manque == []
    assert (t.appareil, t.proteine, t.feculent, t.legume, t.frit) == \
        ("cookeo", "volaille", "riz", 1, 0)


def test_sans_ingredient_resolu_les_tags_sont_incomplets(voc):
    t = deduire("Plat mystere", ["Cuire au four."], [], voc)
    assert t.complet is False
    assert "ingredients" in t.manque


# --- appareil connu par la source -------------------------------------------------------------

def test_un_appareil_connu_court_circuite_la_deduction(voc):
    """Le catalogue Cookeo connait l'appareil : la plupart de ses recettes ne le nomment pas."""
    t = deduire("Mijote de poulet aux pommes de terre", ["Melanger et cuire."],
                ["blanc_de_poulet", "pomme_de_terre"], voc, appareil_connu="cookeo")
    assert t.appareil == "cookeo"
    assert t.appareil_confiance == 1.0
    assert t.complet is True


def test_sans_appareil_connu_la_meme_recette_resterait_incomplete(voc):
    t = deduire("Mijote de poulet aux pommes de terre", ["Melanger et cuire."],
                ["blanc_de_poulet", "pomme_de_terre"], voc)
    assert t.appareil is None
    assert t.manque == ["appareil"]


def test_l_appareil_connu_ne_dicte_pas_les_autres_tags(voc):
    t = deduire("Gateau renversant aux pommes", ["Cuire."], ["pomme", "sucre", "oeuf"], voc,
                appareil_connu="cookeo")
    assert t.proteine == "oeuf"
    assert t.frit == 0
