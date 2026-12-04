"""Mise a l'echelle et arrondi d'achat (T060, FR-030, data-model.md §3).

Trois operations s'enchainent, dans cet ordre : diviser par le rendement de la recette, multiplier
par le nombre de convives et par la marge de restes, puis arrondir a une quantite achetable. Les
inverser donnerait des resultats differents, et l'arrondi doit venir en dernier, sinon on arrondit
un nombre intermediaire qui ne veut rien dire.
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


def apport(ingredient_id, quantite, unite=None, parts=4, convives=4, marge=1.0, grammes=None):
    return courses.Apport(ingredient_id=ingredient_id, quantite=quantite, unite=unite,
                          grammes=grammes, facultatif=0, parts=parts, convives=convives,
                          marge=marge)


# --- echelle ---

def test_sans_changement_de_convives_ni_marge_la_quantite_est_inchangee(voc):
    """Le riz s'achete par 250 g : 1 kg pour quatre reste 1 kg, deja multiple du pas d'achat."""
    [ligne] = courses.agreger([apport("riz", 1000, "gramme")], voc)
    assert ligne.quantite_brute == pytest.approx(1000)
    assert ligne.quantite == pytest.approx(1000)


def test_division_par_le_rendement_de_la_recette(voc):
    """Une recette pour 4 servie a 2 convives : la moitie des quantites."""
    [ligne] = courses.agreger([apport("riz", 1000, "gramme", parts=4, convives=2)], voc)
    assert ligne.quantite_brute == pytest.approx(1000), "la trace garde la quantite d'origine"
    assert ligne.quantite == pytest.approx(500)


def test_un_seul_convive_sur_une_recette_pour_quatre(voc):
    [ligne] = courses.agreger([apport("riz", 1000, "gramme", parts=4, convives=1)], voc)
    assert ligne.quantite == pytest.approx(250)


def test_application_de_la_marge_de_restes(voc):
    [ligne] = courses.agreger([apport("riz", 400, "gramme", marge=1.25)], voc)
    assert ligne.quantite == pytest.approx(500), "400 g majores de 25 pourcent font 500 g"


def test_echelle_et_marge_se_composent(voc):
    [ligne] = courses.agreger(
        [apport("riz", 600, "gramme", parts=6, convives=8, marge=1.25)], voc)
    assert 600 / 6 * 8 * 1.25 == 1000, "l'echelle exacte tombe juste sur un multiple du pas"
    assert ligne.quantite == pytest.approx(1000)


def test_deux_apports_d_echelles_differentes(voc):
    """Chaque apport porte le rendement de sa propre recette : l'echelle est par apport.

    L'arrondi vient apres l'agregation, pas apport par apport : 300 g et 300 g font 600 g, qui
    s'achetent en 750 g de riz. Arrondir chaque apport aurait donne 500 plus 500, soit un kilo.
    """
    lignes = courses.agreger([apport("riz", 600, "gramme", parts=6, convives=3),
                              apport("riz", 200, "gramme", parts=2, convives=3)], voc)
    assert len(lignes) == 1
    assert lignes[0].quantite_brute == pytest.approx(800)
    assert lignes[0].quantite == pytest.approx(750)


# --- arrondi d'achat ---

def test_arrondi_au_pas_d_achat_vers_le_haut(voc):
    """Le blanc de poulet s'achete par 100 g : 310 g demandes, 400 g achetes."""
    assert voc.ingredients["blanc_de_poulet"].pas_achat == 100
    [ligne] = courses.agreger([apport("blanc_de_poulet", 310, "gramme")], voc)
    assert ligne.quantite == pytest.approx(400)


def test_une_quantite_deja_multiple_n_est_pas_arrondie(voc):
    [ligne] = courses.agreger([apport("blanc_de_poulet", 300, "gramme")], voc)
    assert ligne.quantite == pytest.approx(300)


def test_pas_d_arrondi_quand_l_unite_n_est_pas_celle_d_achat(voc):
    """L'ail s'achete a la gousse : une quantite en grammes ne s'arrondit pas a la gousse."""
    assert voc.ingredients["ail"].unite_achat == "gousse"
    [ligne] = courses.agreger([apport("ail", 12, "gramme")], voc)
    assert ligne.unite == "gramme"
    assert ligne.quantite == pytest.approx(12)


def test_arrondi_d_un_denombrement_a_l_entier_superieur(voc):
    """Deux gousses pour quatre, servies a trois : 1,5 gousse, donc 2 gousses a acheter."""
    [ligne] = courses.agreger([apport("ail", 2, "gousse", parts=4, convives=3)], voc)
    assert ligne.quantite == pytest.approx(2)


def test_un_denombrement_sans_unite_s_arrondit_aussi(voc):
    [ligne] = courses.agreger([apport("oignon", 1, None, parts=4, convives=3)], voc)
    assert ligne.quantite == pytest.approx(1)
    [ligne] = courses.agreger([apport("oignon", 3, None, parts=4, convives=3)], voc)
    assert ligne.quantite == pytest.approx(3), "2,25 oignons arrondis a 3"


def test_une_quantite_mise_a_l_echelle_ne_descend_jamais_a_zero(voc):
    """Un ingredient present dans la serie doit figurer sur la liste, meme en trace."""
    [ligne] = courses.agreger([apport("sel", 1, "pincee", parts=12, convives=1)], voc)
    assert ligne.quantite > 0


def test_la_marge_hors_bornes_est_refusee(voc):
    with pytest.raises(ValueError):
        courses.agreger([apport("riz", 100, "gramme", marge=0.5)], voc)
    with pytest.raises(ValueError):
        courses.agreger([apport("riz", 100, "gramme", marge=3.0)], voc)


def test_un_rendement_nul_ou_absent_est_refuse(voc):
    with pytest.raises(ValueError):
        courses.agreger([apport("riz", 100, "gramme", parts=0)], voc)


def test_les_grammes_de_la_source_sont_mis_a_l_echelle_aussi(voc):
    [ligne] = courses.agreger(
        [apport("blanc_de_poulet", 2, None, grammes=360, parts=4, convives=2)], voc)
    assert ligne.quantite == pytest.approx(200), "180 g arrondis au pas de 100"
