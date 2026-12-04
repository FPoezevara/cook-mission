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
        d["ingredients"][0]["cookeo_food_key"] = "M_FOOD_171"
        d["ingredients"][1]["cookeo_food_key"] = "M_FOOD_171"
    _modifier(dossier, "ingredients.json", mutation)
    with pytest.raises(VocabulaireInvalide, match="cookeo_food_key"):
        charger(dossier)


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
