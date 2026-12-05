"""Contrat des fichiers de vocabulaire (contracts/vocabulaire.md).

Le chargement doit echouer bruyamment sur un vocabulaire incoherent, avec le chemin du defaut.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from app.ingredients import VocabulaireInvalide, charger, normaliser

VOCABULAIRE = Path(__file__).resolve().parents[2] / "cook_mission" / "vocabulaire"


def test_vocabulaire_livre_est_valide():
    voc = charger(VOCABULAIRE)
    assert voc.unites and voc.ingredients and voc.regles
    assert voc.regles["appareil"], "aucune regle d'appareil, aucun tag ne serait deduit"


def test_resolution_prend_la_formulation_la_plus_longue():
    voc = charger(VOCABULAIRE)
    assert voc.resoudre("blanc de poulet").slug == "blanc_de_poulet"
    assert voc.resoudre("poulet").slug == "poulet"
    assert voc.resoudre("escalopes de poulet").slug == "blanc_de_poulet"
    assert voc.resoudre("ingredient parfaitement inconnu") is None


def test_resolution_ignore_accents_et_casse():
    voc = charger(VOCABULAIRE)
    assert voc.resoudre("Coriandre Fraîche").slug == "coriandre"
    assert voc.unite("C. à S.").slug == "cuillere_a_soupe"


def test_normalisation_apostrophes_typographiques():
    assert normaliser("huile d’olive") == "huile d'olive"


@pytest.fixture
def dossier(tmp_path):
    cible = tmp_path / "vocabulaire"
    shutil.copytree(VOCABULAIRE, cible)
    return cible


def _modifier(dossier: Path, nom: str, mutation):
    chemin = dossier / nom
    data = json.loads(chemin.read_text())
    mutation(data)
    chemin.write_text(json.dumps(data, ensure_ascii=False))


def test_abreviation_dupliquee_bloque(dossier):
    _modifier(dossier, "unites.json",
              lambda d: d["unites"][1]["abreviations"].append("g"))
    with pytest.raises(VocabulaireInvalide, match="deja attribuee a l'unite"):
        charger(dossier)


def test_formulation_dupliquee_bloque(dossier):
    _modifier(dossier, "ingredients.json",
              lambda d: d["ingredients"][1]["formulations"].append("blanc de poulet"))
    with pytest.raises(VocabulaireInvalide, match="deja attribuee a l'ingredient"):
        charger(dossier)


def test_food_key_dupliquee_bloque(dossier):
    def mutation(d):
        d["ingredients"][0]["cookeo_food_keys"] = ["M_FOOD_DOUBLON"]
        d["ingredients"][1]["cookeo_food_keys"] = ["M_FOOD_DOUBLON"]
    _modifier(dossier, "ingredients.json", mutation)
    with pytest.raises(VocabulaireInvalide, match="cookeo_food_key"):
        charger(dossier)


def test_plusieurs_cles_pour_un_meme_ingredient(dossier):
    """Le catalogue contient de vrais doublons : « Mais » y figure deux fois."""
    def mutation(d):
        d["ingredients"][0]["cookeo_food_keys"] = ["M_FOOD_A", "M_FOOD_B"]
    _modifier(dossier, "ingredients.json", mutation)
    voc = charger(dossier)
    slug = voc.ingredients[list(voc.ingredients)[0]].slug
    assert voc.ingredient_par_food_key("M_FOOD_A").slug == slug
    assert voc.ingredient_par_food_key("M_FOOD_B").slug == slug


def test_l_ancien_champ_au_singulier_est_encore_lu(dossier):
    """Compatibilite : un vocabulaire ecrit avant le passage a la liste doit charger."""
    def mutation(d):
        d["ingredients"][0].pop("cookeo_food_keys", None)
        d["ingredients"][0]["cookeo_food_key"] = "M_FOOD_ANCIEN"
    _modifier(dossier, "ingredients.json", mutation)
    voc = charger(dossier)
    assert voc.ingredient_par_food_key("M_FOOD_ANCIEN") is not None


def test_expression_pint_manquante_bloque(dossier):
    _modifier(dossier, "unites.json",
              lambda d: d["unites"][0].update({"expression_pint": None}))
    with pytest.raises(VocabulaireInvalide, match="expression_pint' obligatoire"):
        charger(dossier)


def test_expression_pint_sur_denombrement_bloque(dossier):
    def mutation(d):
        for u in d["unites"]:
            if u["dimension"] == "denombrement":
                u["expression_pint"] = "1 * gram"
                break
    _modifier(dossier, "unites.json", mutation)
    with pytest.raises(VocabulaireInvalide, match="interdite pour un denombrement"):
        charger(dossier)


def test_pas_achat_sans_unite_bloque(dossier):
    def mutation(d):
        d["ingredients"][0]["unite_achat"] = None
        d["ingredients"][0]["pas_achat"] = 100
    _modifier(dossier, "ingredients.json", mutation)
    with pytest.raises(VocabulaireInvalide, match="exige 'unite_achat'"):
        charger(dossier)


def test_categorie_inconnue_bloque(dossier):
    _modifier(dossier, "ingredients.json",
              lambda d: d["ingredients"][0].update({"categorie": "divers"}))
    with pytest.raises(VocabulaireInvalide, match="categorie"):
        charger(dossier)


def test_garde_manger_suit_la_categorie_par_defaut():
    """Decision 1.1 : l'epicerie et les aromates sont du placard, sauf drapeau contraire."""
    voc = charger(VOCABULAIRE)
    assert voc.ingredients["huile_olive"].garde_manger
    assert voc.ingredients["poivre"].garde_manger
    assert not voc.ingredients["poulet"].garde_manger
    assert not voc.ingredients["tomate"].garde_manger


def test_un_drapeau_explicite_contredit_la_categorie():
    """Les aromates frais et les epiceries qui portent le repas s'achetent."""
    voc = charger(VOCABULAIRE)
    for slug in ("ail", "basilic", "coriandre", "persil", "tofu", "lait_de_coco"):
        assert not voc.ingredients[slug].garde_manger, slug


def test_garde_manger_non_booleen_bloque(dossier):
    _modifier(dossier, "ingredients.json",
              lambda d: d["ingredients"][0].update({"garde_manger": "oui"}))
    with pytest.raises(VocabulaireInvalide, match="garde_manger"):
        charger(dossier)


def test_feculent_referencant_un_ingredient_inconnu_bloque(dossier):
    _modifier(dossier, "regles_tags.json",
              lambda d: d["feculent"][0]["ingredients"].append("ingredient_fantome"))
    with pytest.raises(VocabulaireInvalide, match="ingredient inconnu"):
        charger(dossier)


def test_version_future_bloque(dossier):
    _modifier(dossier, "unites.json", lambda d: d.update({"version": 99}))
    with pytest.raises(VocabulaireInvalide, match="version 99"):
        charger(dossier)


def test_json_invalide_porte_la_ligne(dossier):
    (dossier / "unites.json").write_text('{"version": 1, "unites": [,]}')
    with pytest.raises(VocabulaireInvalide, match="JSON invalide ligne"):
        charger(dossier)


# --- categorie d'une source web vers type de plat (T031, R15) ---

#: Libelles releves le 04/12/2026 par `tools/sitemap_sonde.py` sur CuisineAZ, le Journal des
#: femmes et Recette Plus, plus quelques cas limites de la table. Les deux premiers sites
#: categorisent par type de preparation, pas par moment du repas : c'est ce qui rend cette table
#: necessaire, et c'est elle qui s'allonge hors runtime.
LIBELLES_MESURES = [
    ("Plat principal", "plat"),
    # Marmiton categorise par moment du repas, au singulier.
    ("Dessert", "dessert"),
    ("Escalope de veau", "plat"),
    ("Ravioli", "plat"),
    ("Gateaux Au Yaourt", "dessert"),
    ("Desserts", "dessert"),
    ("Autre legume roti au four", "accompagnement"),
    # Mesure : non traduisible, et c'est assume. Un vol-au-vent est un plat en Belgique, une
    # bouchee a la reine une entree ailleurs : trancher ici serait deviner.
    ("Feuilletes", None),
    ("Plat de legumes", "plat"),
    ("Riz au lait", "dessert"),
    ("Terrine de poisson", "entree"),
    ("Soupe", "entree"),
    ("Sauce tomate", "accompagnement"),
    ("Boisson", "boisson"),
    ("Zorglubs", None),
    ("Petit dejeuner", None),
    (["Dessert", "Autre"], "dessert"),
    ("", None),
    (None, None),
]


@pytest.mark.parametrize(("categorie", "attendu"), LIBELLES_MESURES)
def test_categorie_vers_type_de_plat(categorie, attendu):
    assert charger(VOCABULAIRE).type_plat(categorie) == attendu


def test_libelles_essayes_du_plus_long_au_plus_court():
    longueurs = [len(libelle) for libelle, _ in charger(VOCABULAIRE)._types_plat]
    assert longueurs == sorted(longueurs, reverse=True)


def test_un_libelle_declare_pour_deux_types_bloque(dossier):
    _modifier(dossier, "regles_tags.json",
              lambda d: d["types_plat"]["dessert"].append("plat"))
    with pytest.raises(VocabulaireInvalide, match="declare pour"):
        charger(dossier)


def test_type_de_plat_hors_enumeration_bloque(dossier):
    _modifier(dossier, "regles_tags.json",
              lambda d: d["types_plat"].__setitem__("gouter", ["quatre heures"]))
    with pytest.raises(VocabulaireInvalide, match="hors de"):
        charger(dossier)


def test_type_de_plat_sans_libelle_bloque(dossier):
    _modifier(dossier, "regles_tags.json",
              lambda d: d["types_plat"].__setitem__("entree", []))
    with pytest.raises(VocabulaireInvalide, match="est vide"):
        charger(dossier)
