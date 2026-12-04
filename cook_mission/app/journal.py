"""Journalisation structuree, niveau pilote par les options de l'add-on."""
from __future__ import annotations

import logging
import os
import sys

_NIVEAUX = {"debug": logging.DEBUG, "info": logging.INFO,
            "warning": logging.WARNING, "error": logging.ERROR}


def configurer(niveau: str | None = None) -> logging.Logger:
    """Installe le format commun sur la racine et rend le logger de l'application."""
    niveau = (niveau or os.environ.get("COOK_MISSION_LOG_LEVEL") or "info").lower()
    racine = logging.getLogger()
    racine.setLevel(_NIVEAUX.get(niveau, logging.INFO))
    for h in list(racine.handlers):
        racine.removeHandler(h)
    sortie = logging.StreamHandler(sys.stdout)
    sortie.setFormatter(logging.Formatter(
        fmt="%(asctime)s %(levelname)-7s %(name)-22s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    ))
    racine.addHandler(sortie)
    # aiomqtt et aiohttp sont bavards en debug : on les tient un cran au-dessus.
    for bruyant in ("aiomqtt", "aiohttp.access", "asyncio"):
        logging.getLogger(bruyant).setLevel(max(racine.level, logging.INFO))
    return logging.getLogger("cook_mission")


def logger(nom: str) -> logging.Logger:
    return logging.getLogger("cook_mission." + nom)
