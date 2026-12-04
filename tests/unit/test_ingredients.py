"""Analyseur de lignes d'ingredients (T026, research.md R3).

Les lignes d'exemple suivent le patron dominant des sources francophones. Une ligne non reconnue
doit rendre un ingredient nul, ce qui place la recette en consolidation : le parseur ne devine
jamais (data-model.md section 2).
"""
from __future__ import annotations

from pathlib import Path

import pytest
from app.ingredients import ECHECS, analyser, charger

VOCABULAIRE = Path(__file__).resolve().parents[2] / "cook_mission" / "vocabulaire"


@pytest.fixture(scope="module")
def voc():
    return charger(VOCABULAIRE)


def a(voc, texte):
    return analyser(texte, voc)


# --- patron de base -------------------------------------------------------------------------

@pytest.mark.parametrize("texte,quantite,unite,ingredient", [
    ("500 g de blanc de poulet", 500, "gramme", "blanc_de_poulet"),
    ("500g de blanc de poulet", 500, "gramme", "blanc_de_poulet"),
    ("1 kg de pommes de terre", 1, "kilogramme", "pomme_de_terre"),
    ("20 cl de creme fraiche", 20, "centilitre", "creme_fraiche"),
    ("2 cuilleres a soupe d'huile d'olive", 2, "cuillere_a_soupe", "huile_olive"),
    ("2 c. a soupe d'huile d'olive", 2, "cuillere_a_soupe", "huile_olive"),
    ("1 c. a c. de curcuma", 1, "cuillere_a_cafe", "curcuma"),
    ("3 gousses d'ail", 3, "gousse", "ail"),
    ("1 pincee de sel", 1, "pincee", "sel"),
    ("4 tranches de jambon", 4, "tranche", "jambon"),
])
def test_patron_quantite_unite_ingredient(voc, texte, quantite, unite, ingredient):
    r = a(voc, texte)
    assert r.quantite == quantite
    assert r.unite == unite
    assert r.ingredient_id == ingredient
    assert r.texte_source == texte
    assert r.analyse_par == "regles"


@pytest.mark.parametrize("texte,quantite,ingredient", [
    ("2 oignons", 2, "oignon"),
    ("3 carottes", 3, "carotte"),
    ("1 courgette", 1, "courgette"),
    ("6 oeufs", 6, "oeuf"),
])
def test_quantite_sans_unite(voc, texte, quantite, ingredient):
    r = a(voc, texte)
    assert r.quantite == quantite
    assert r.unite is None
    assert r.ingredient_id == ingredient


def test_sans_quantite_ni_unite(voc):
    r = a(voc, "Sel")
    assert r.quantite is None and r.unite is None and r.ingredient_id == "sel"
    r = a(voc, "Poivre du moulin")
    assert r.ingredient_id == "poivre"


# --- nombres ------------------------------------------------------------------------------

@pytest.mark.parametrize("texte,attendu", [
    ("0,5 l de lait", 0.5),
    ("1.5 kg de pommes de terre", 1.5),
    ("1/2 citron", 0.5),
    ("½ citron", 0.5),
    ("¼ de courgette", 0.25),
    ("1 ½ kg de boeuf", 1.5),
    ("une pincee de sel", 1),
    ("deux oignons", 2),
    ("trois carottes", 3),
    ("douze oeufs", 12),
])
def test_formes_numeriques(voc, texte, attendu):
    assert a(voc, texte).quantite == attendu


@pytest.mark.parametrize("texte,mini,maxi", [
    ("2 a 3 oignons", 2, 3),
    ("2-3 carottes", 2, 3),
    ("200 a 250 g de riz", 200, 250),
])
def test_intervalles(voc, texte, mini, maxi):
    r = a(voc, texte)
    assert r.quantite == mini
    assert r.quantite_max == maxi


# --- cas facultatifs ------------------------------------------------------------------------

@pytest.mark.parametrize("texte", [
    "1 bouquet de coriandre (facultatif)",
    "Coriandre fraiche, facultatif",
    "Persil, pour servir",
    "Parmesan rape, selon le gout",
    "Poivre, au gout",
    "Basilic frais (optionnel)",
])
def test_lignes_facultatives(voc, texte):
    assert a(voc, texte).facultatif is True


def test_une_ligne_ordinaire_n_est_pas_facultative(voc):
    assert a(voc, "500 g de blanc de poulet").facultatif is False


# --- parentheses ----------------------------------------------------------------------------

def test_poids_entre_parentheses_prefere_a_l_unite_de_conditionnement(voc):
    """« 1 boite (400 g) de tomates » vaut 400 g pour la liste de courses, pas 1 boite."""
    r = a(voc, "1 boite (400 g) de tomates concassees")
    assert r.quantite == 400
    assert r.unite == "gramme"
    assert r.ingredient_id == "tomate_concassee"


def test_parenthese_sans_quantite_est_ignoree(voc):
    r = a(voc, "2 oignons (jaunes de preference)")
    assert r.quantite == 2 and r.ingredient_id == "oignon"


# --- preparation et qualificatifs -----------------------------------------------------------

@pytest.mark.parametrize("texte,ingredient", [
    ("500 g de blanc de poulet coupe en des", "blanc_de_poulet"),
    ("2 oignons emincees", "oignon"),
    ("1 bouquet de persil plat cisele", "persil"),
    ("200 g de champignons de paris emincees", "champignon"),
])
def test_qualificatifs_de_preparation_n_empechent_pas_la_resolution(voc, texte, ingredient):
    assert a(voc, texte).ingredient_id == ingredient


def test_formulation_la_plus_longue_gagne_sur_une_ligne_complete(voc):
    """« blanc de poulet » doit l'emporter sur « poulet » dans une ligne reelle."""
    assert a(voc, "4 blancs de poulet").ingredient_id == "blanc_de_poulet"


# --- echecs qui partent en consolidation ----------------------------------------------------

@pytest.mark.parametrize("texte", [
    "1 beau bouquet de zorglub frais",
    "Quelques feuilles de brouzouf",
    "150 g de schmilblick",
])
def test_ingredient_inconnu_ne_resout_pas(voc, texte):
    r = a(voc, texte)
    assert r.ingredient_id is None, "le parseur ne doit rien deviner"
    assert r.texte_source == texte


def test_unite_inconnue_est_signalee(voc):
    r = a(voc, "2 verrines de mousse")
    assert r.unite is None
    assert r.ingredient_id is None


def test_ligne_vide(voc):
    r = a(voc, "   ")
    assert r.ingredient_id is None and r.quantite is None


# --- invariants -----------------------------------------------------------------------------

def test_texte_source_est_toujours_conserve_tel_quel(voc):
    texte = "  2 Cuillères à Soupe d'Huile d'Olive  "
    r = a(voc, texte)
    assert r.texte_source == texte, "data-model.md : texte_source est immuable"
    assert r.unite == "cuillere_a_soupe"
    assert r.ingredient_id == "huile_olive"


def test_quantite_max_implique_quantite(voc):
    """Contrainte du schema : quantite_max exige quantite et lui est superieure."""
    for texte in ["2 a 3 oignons", "200 a 250 g de riz", "2 oignons"]:
        r = a(voc, texte)
        if r.quantite_max is not None:
            assert r.quantite is not None and r.quantite_max > r.quantite


# --- codes d'echec du contrat de consolidation ----------------------------------------------

def test_ligne_resolue_ne_porte_aucun_echec(voc):
    r = a(voc, "500 g de blanc de poulet")
    assert r.echec is None
    assert r.resolue is True


@pytest.mark.parametrize("texte,code", [
    ("150 g de schmilblick", "ingredient_inconnu"),
    ("Brouzouf", "ingredient_inconnu"),
    ("2 verrines de mousse", "unite_inconnue"),
    ("3 bols de dashi", "unite_inconnue"),
    ("   ", "structure_non_reconnue"),
])
def test_codes_d_echec(voc, texte, code):
    r = a(voc, texte)
    assert r.resolue is False
    assert r.echec == code


def test_tout_echec_appartient_au_contrat(voc):
    lignes = ["150 g de schmilblick", "2 verrines de zorglub", "   ", "Brouzouf",
              "1 beau bouquet de zorglub frais", "Quelques feuilles de brouzouf"]
    for ligne in lignes:
        r = a(voc, ligne)
        assert r.echec in ECHECS, (ligne, r.echec)


# --- lignes qui ne designent rien a acheter ---------------------------------------------------

@pytest.mark.parametrize("texte", [
    "Papier sulfurisé",
    "Papier cuisson pour papillote",
    "1 feuille de papier aluminium",
    "Ficelle de cuisine",
    "Sauce :",
    "Pour la garniture :",
])
def test_le_non_alimentaire_est_facultatif(voc, texte):
    """Une feuille de papier sulfurisé ne doit pas bloquer une recette entiere."""
    assert a(voc, texte).facultatif is True
