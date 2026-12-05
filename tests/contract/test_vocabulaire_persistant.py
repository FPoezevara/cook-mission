"""Persistance du vocabulaire hors de l'image de l'add-on.

La boucle de consolidation ecrit dans les fichiers du vocabulaire. Tant qu'ils vivaient dans
`/opt/cook_mission/vocabulaire`, a l'interieur de l'image, chaque mise a jour de l'add-on effacait
le travail de consolidation : l'image est reconstruite, le dossier avec. Le vocabulaire vit donc
sur `/data`, et le dossier livre avec l'image n'en est plus que la base.

Les deux exigences qui portent ce fichier : une entree locale n'est jamais perdue, et une entree
livree avec une nouvelle version finit par arriver.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from app import ingredients

RACINE = Path(__file__).resolve().parents[2]
VOCABULAIRE = RACINE / "cook_mission" / "vocabulaire"


@pytest.fixture
def image(tmp_path):
    """Le vocabulaire livre avec l'image, en lecture seule du point de vue de l'add-on."""
    cible = tmp_path / "image"
    shutil.copytree(VOCABULAIRE, cible)
    return cible


@pytest.fixture
def local(tmp_path):
    return tmp_path / "data"


def _ecrire(chemin: Path, mutation):
    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    mutation(donnees)
    chemin.write_text(json.dumps(donnees, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")


def _ingredient(slug: str) -> dict:
    return {"slug": slug, "libelle": slug.capitalize(), "formulations": [slug],
            "categorie": "legume", "proteine": None, "rayon": "fruits_legumes",
            "unite_achat": None, "pas_achat": None, "cookeo_food_keys": []}


def test_premiere_installation_copie_le_vocabulaire_livre(image, local):
    bilan = ingredients.synchroniser(image, local)
    assert set(bilan) == set(ingredients.FICHIERS)
    voc = ingredients.charger(local)
    assert len(voc.ingredients) == len(ingredients.charger(image).ingredients)


def test_une_entree_locale_survit_a_une_mise_a_jour(image, local):
    ingredients.synchroniser(image, local)
    _ecrire(local / "ingredients.json",
            lambda d: d["ingredients"].append(_ingredient("zorglub")))
    _ecrire(local / "regles_tags.json",
            lambda d: d["types_plat"]["plat"].append("zorglubs farcis"))

    # Nouvelle version de l'add-on : le dossier livre gagne une entree de son cote.
    _ecrire(image / "ingredients.json",
            lambda d: d["ingredients"].append(_ingredient("machin")))

    ingredients.synchroniser(image, local)
    voc = ingredients.charger(local)
    assert "zorglub" in voc.ingredients, "l'entree consolidee par Francis a disparu"
    assert "machin" in voc.ingredients, "l'entree livree n'est pas arrivee"
    assert voc.type_plat_declare("zorglubs farcis") == "plat"


def test_une_entree_livree_ne_remplace_jamais_la_locale(image, local):
    ingredients.synchroniser(image, local)
    _ecrire(local / "ingredients.json", lambda d: [
        entree.update({"libelle": "Riz de Francis"})
        for entree in d["ingredients"] if entree["slug"] == "riz"])

    ingredients.synchroniser(image, local)
    assert ingredients.charger(local).ingredients["riz"].libelle == "Riz de Francis"


def test_un_libelle_de_categorie_deja_pris_localement_n_est_pas_duplique(image, local):
    """Sans ce garde-fou, le chargement refuserait le fichier fusionne."""
    ingredients.synchroniser(image, local)
    _ecrire(local / "regles_tags.json",
            lambda d: d["types_plat"]["plat"].append("zorglub sucre"))
    _ecrire(image / "regles_tags.json",
            lambda d: d["types_plat"]["dessert"].append("zorglub sucre"))

    ingredients.synchroniser(image, local)
    voc = ingredients.charger(local)
    assert voc.type_plat_declare("zorglub sucre") == "plat", "la decision locale l'emporte"


def test_la_synchronisation_est_rejouable(image, local):
    ingredients.synchroniser(image, local)
    assert all(valeur == 0 for valeur in ingredients.synchroniser(image, local).values())


def test_l_add_on_ne_pointe_pas_son_vocabulaire_dans_l_image():
    """Le defaut qui effacait la consolidation a chaque mise a jour."""
    run = (RACINE / "cook_mission" / "run.sh").read_text(encoding="utf-8")
    assert 'COOK_MISSION_VOCABULAIRE="/data/vocabulaire"' in run
    assert 'COOK_MISSION_VOCABULAIRE_BASE="/opt/cook_mission/vocabulaire"' in run
