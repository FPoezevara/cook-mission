"""Aucun secret dans le depot (T089).

Le depot est public et la cle de l'API SEB est personnelle : elle vit dans les options de l'add-on,
jamais dans un fichier versionne. Ce test echoue sur un motif de cle, pas sur une liste de fichiers
connus : c'est ce qui le rend utile le jour ou quelqu'un colle une cle au mauvais endroit.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]

#: Motifs de secret. Chacun vise une forme reelle, pas une chaine au hasard : une cle d'API SEB,
#: un jeton Home Assistant, une cle OpenAI ou Anthropic, un mot de passe en clair.
MOTIFS = {
    "cle SEB en dur": re.compile(r"(?i)apikey\s*[:=]\s*['\"][A-Za-z0-9]{16,}['\"]"),
    "jeton long HA": re.compile(r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}"),
    "cle OpenAI": re.compile(r"sk-[A-Za-z0-9]{20,}"),
    "cle Anthropic": re.compile(r"sk-ant-[A-Za-z0-9-]{20,}"),
    "mot de passe en clair": re.compile(
        r"(?i)(password|motdepasse|mot_de_passe)\s*[:=]\s*['\"][^'\"\s]{8,}['\"]"),
}

#: Extensions binaires ou sans interet : on ne les lit pas.
IGNOREES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".db"}

#: Ce fichier porte les motifs eux-memes, et la doc de l'API en cite la forme.
EXEMPTES = {"tests/unit/test_pas_de_secret.py"}


def fichiers_versionnes() -> list[Path]:
    sortie = subprocess.run(["git", "ls-files"], cwd=RACINE, capture_output=True, text=True,
                            check=True)
    return [RACINE / ligne for ligne in sortie.stdout.splitlines() if ligne]


def test_le_depot_est_un_depot_git():
    assert (RACINE / ".git").exists(), "sans git, ce test ne verifie rien"
    assert fichiers_versionnes(), "aucun fichier versionne, le test ne verifie rien"


@pytest.mark.parametrize("nom_motif", sorted(MOTIFS))
def test_aucun_secret_dans_les_fichiers_versionnes(nom_motif):
    motif = MOTIFS[nom_motif]
    coupables = []
    for chemin in fichiers_versionnes():
        relatif = chemin.relative_to(RACINE).as_posix()
        if relatif in EXEMPTES or chemin.suffix.lower() in IGNOREES or not chemin.is_file():
            continue
        try:
            contenu = chemin.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for numero, ligne in enumerate(contenu.splitlines(), start=1):
            if motif.search(ligne):
                coupables.append(f"{relatif}:{numero}")
    assert not coupables, f"{nom_motif} trouve dans : {', '.join(coupables)}"


def test_la_cle_cookeo_n_a_pas_de_valeur_par_defaut():
    """Une valeur par defaut dans config.yaml serait un secret versionne.

    Et le type declare doit etre `password`, pour que le Superviseur masque la saisie.
    """
    import yaml

    config = yaml.safe_load((RACINE / "cook_mission" / "config.yaml").read_text("utf-8"))
    assert config["options"]["cookeo_apikey"] == ""
    assert config["schema"]["cookeo_apikey"].startswith("password")


def test_les_donnees_moissonnees_ne_sont_pas_versionnees():
    """Le cache de recettes reste hors du depot : ce n'est pas a nous de redistribuer ce contenu."""
    versionnes = {chemin.relative_to(RACINE).as_posix() for chemin in fichiers_versionnes()}
    assert not [c for c in versionnes if c.startswith("cookeo_data/")], \
        "le cache de moisson ne doit pas etre versionne"
    gitignore = (RACINE / ".gitignore").read_text(encoding="utf-8")
    assert "cookeo_data" in gitignore
