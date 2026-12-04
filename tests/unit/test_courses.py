"""Conversion et agregation de la liste de courses (T059, data-model.md §2, §4, §11, FR-028).

Trois regles portent ce fichier, et elles viennent de R4 : on convertit a l'interieur d'une famille
dimensionnelle, on refuse de convertir entre familles, et on ne convertit jamais un denombrement.
Une gousse d'ail n'est ni un gramme ni un millilitre, et personne ne sait combien pese une pincee.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from app import courses
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def voc():
    return charger(RACINE / "cook_mission" / "vocabulaire")


def apport(ingredient_id, quantite=None, unite=None, grammes=None, facultatif=0,
           parts=4, convives=4, marge=1.0):
    """Un apport d'une recette a la liste : la ligne, son rendement et l'echelle demandee."""
    return courses.Apport(ingredient_id=ingredient_id, quantite=quantite, unite=unite,
                          grammes=grammes, facultatif=facultatif, parts=parts,
                          convives=convives, marge=marge)


def agreger(voc, apports):
    return courses.agreger(apports, voc)


# --- somme dans une meme dimension ---

def test_deux_apports_de_la_meme_unite_s_additionnent(voc):
    lignes = agreger(voc, [apport("riz", 150, "gramme"), apport("riz", 100, "gramme")])
    assert len(lignes) == 1
    assert lignes[0].ingredient_id == "riz"
    assert lignes[0].unite == "gramme"
    assert lignes[0].quantite_brute == pytest.approx(250)


def test_conversion_dans_la_dimension_masse(voc):
    lignes = agreger(voc, [apport("riz", 150, "gramme"), apport("riz", 1, "kilogramme")])
    assert len(lignes) == 1
    assert lignes[0].unite == "gramme"
    assert lignes[0].quantite_brute == pytest.approx(1150)


def test_conversion_dans_la_dimension_volume(voc):
    """Une cuillere a soupe vaut 15 ml : le facteur d'echelle de l'expression pint est applique."""
    lignes = agreger(voc, [apport("huile_olive", 2, "cuillere_a_soupe"),
                           apport("huile_olive", 20, "centilitre")])
    assert len(lignes) == 1
    assert lignes[0].unite == "millilitre"
    assert lignes[0].quantite_brute == pytest.approx(230)


def test_masse_et_volume_restent_sur_deux_lignes(voc):
    """Convertir un volume en masse exigerait une densite par ingredient, hors perimetre (R4)."""
    lignes = agreger(voc, [apport("creme_fraiche", 200, "gramme"),
                           apport("creme_fraiche", 20, "centilitre")])
    assert len(lignes) == 2
    assert {ligne.unite for ligne in lignes} == {"gramme", "millilitre"}
    assert {ligne.ingredient_id for ligne in lignes} == {"creme_fraiche"}


# --- denombrements ---

def test_deux_unites_de_denombrement_distinctes_restent_separees(voc):
    lignes = agreger(voc, [apport("ail", 3, "gousse"), apport("ail", 1, "botte")])
    assert len(lignes) == 2
    assert {ligne.unite for ligne in lignes} == {"gousse", "botte"}


def test_le_meme_denombrement_s_additionne(voc):
    lignes = agreger(voc, [apport("ail", 3, "gousse"), apport("ail", 2, "gousse")])
    assert len(lignes) == 1
    assert lignes[0].quantite_brute == pytest.approx(5)


def test_un_denombrement_ne_se_convertit_pas_en_masse(voc):
    lignes = agreger(voc, [apport("ail", 3, "gousse"), apport("ail", 50, "gramme")])
    assert len(lignes) == 2


def test_apport_sans_unite_compte_les_pieces(voc):
    lignes = agreger(voc, [apport("oignon", 2), apport("oignon", 1)])
    assert len(lignes) == 1
    assert lignes[0].unite is None
    assert lignes[0].quantite_brute == pytest.approx(3)


def test_apport_sans_quantite_vaut_une_piece(voc):
    """« Sel » sans quantite reste sur la liste : on en achete, on ne sait pas combien."""
    lignes = agreger(voc, [apport("sel"), apport("sel")])
    assert len(lignes) == 1
    assert lignes[0].quantite_brute == pytest.approx(2)
    assert lignes[0].unite is None


# --- priorite du poids fourni par la source ---

def test_les_grammes_de_la_source_primeny_sur_la_quantite(voc):
    """Le catalogue Cookeo donne un poids normalise : il est additionnable tel quel (§2)."""
    lignes = agreger(voc, [apport("blanc_de_poulet", 2, None, grammes=360)])
    assert len(lignes) == 1
    assert lignes[0].unite == "gramme"
    assert lignes[0].quantite_brute == pytest.approx(360)


def test_grammes_et_quantite_classique_s_additionnent(voc):
    lignes = agreger(voc, [apport("blanc_de_poulet", 2, None, grammes=360),
                           apport("blanc_de_poulet", 150, "gramme")])
    assert len(lignes) == 1
    assert lignes[0].quantite_brute == pytest.approx(510)


# --- facultatif ---

def test_une_ligne_facultative_est_signalee_et_hors_calcul(voc):
    lignes = agreger(voc, [apport("coriandre", 1, "botte", facultatif=1)])
    assert len(lignes) == 1
    assert lignes[0].facultatif == 1
    assert lignes[0].quantite_brute == pytest.approx(1)


def test_un_ingredient_a_la_fois_requis_et_facultatif_est_requis(voc):
    lignes = agreger(voc, [apport("ail", 2, "gousse", facultatif=1),
                           apport("ail", 1, "gousse", facultatif=0)])
    assert len(lignes) == 1
    assert lignes[0].facultatif == 0, "une seule recette qui en a besoin suffit"
    assert lignes[0].quantite_brute == pytest.approx(3)


# --- tri et libelles ---

def test_les_lignes_sortent_triees_par_rayon_puis_libelle(voc):
    lignes = agreger(voc, [apport("riz", 100, "gramme"), apport("ail", 1, "gousse"),
                           apport("blanc_de_poulet", 200, "gramme")])
    rayons = [ligne.rayon for ligne in lignes]
    assert rayons == sorted(rayons, key=lambda r: (r is None, r or ""))
    assert all(ligne.libelle for ligne in lignes)


def test_un_ingredient_inconnu_du_vocabulaire_est_ignore_avec_un_journal(voc, caplog):
    with caplog.at_level("WARNING"):
        lignes = agreger(voc, [apport("zorglub", 1, "gramme"), apport("riz", 100, "gramme")])
    assert [ligne.ingredient_id for ligne in lignes] == ["riz"]
    assert any("zorglub" in message for message in caplog.messages)


def test_aucun_apport_rend_une_liste_vide(voc):
    assert agreger(voc, []) == []
