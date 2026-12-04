"""Les outils de `tools/` doivent au moins s'importer.

Ils ne sont pas couverts par le reste de la suite et sont exclus de ruff, parce qu'ils contiennent
du code repris tel quel. Resultat : un import mort y passe inapercu, ce qui est arrive le
04/12/2026 quand la table des types de plat est sortie du code pour entrer dans le vocabulaire.
Ce fichier est le garde-fou minimal : il n'exerce pas leur logique, il verifie que leurs imports
resolvent encore.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

OUTILS = Path(__file__).resolve().parents[2] / "tools"


def _charger(nom: str):
    chemin = OUTILS / nom
    specification = importlib.util.spec_from_file_location(f"outil_{chemin.stem}", chemin)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


@pytest.mark.parametrize("nom", ["sitemap_sonde.py", "vocabulaire_depuis_cookeo.py",
                                 "cookeo_catalog.py"])
def test_l_outil_s_importe(nom, monkeypatch):
    if not (OUTILS / nom).exists():
        pytest.skip(f"{nom} absent")
    # `cookeo_catalog.py` s'arrete des l'import sans cle ; la valeur est factice et aucun appel
    # reseau n'a lieu a l'import.
    monkeypatch.setenv("COOKEO_APIKEY", "cle-de-test")
    _charger(nom)


def test_la_sonde_connait_les_catalogues_actifs():
    sonde = _charger("sitemap_sonde.py")
    assert "750g" in sonde.CATALOGUES, "un catalogue ecarte doit rester sondable"
    assert {"marmiton", "cuisineaz", "journaldesfemmes", "recette_plus"} <= set(sonde.CATALOGUES)
    assert sonde.AGENT.startswith("CookMission/")
    assert sonde.CADENCE >= 3.0, "la cadence de la sonde ne doit pas descendre sous celle de"\
                                 " l'add-on"
