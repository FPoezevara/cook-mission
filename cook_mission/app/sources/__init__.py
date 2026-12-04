"""Registre des sources. Un seul endroit declare ce que l'add-on interroge.

L'ordre compte : le Cookeo d'abord, parce que c'est la source dediee de son appareil et que le
routage la privilegie (FR-010b). Les catalogues web suivent, interroges en alternance pour les
appareils qui n'ont pas de source dediee.

Un catalogue declare `actif=False` reste documente mais n'entre dans aucune campagne : c'est le
cas de 750g, qui ne publie pas de plan de site (R14).
"""
from __future__ import annotations

from typing import Any

from . import cuisineaz, journaldesfemmes, marmiton, recette_plus, sept_cent_cinquante_g
from .cookeo import SourceCookeo
from .web import Catalogue, SourceWeb

#: Tous les catalogues web declares, actifs ou non, dans l'ordre d'interrogation.
CATALOGUES_WEB: tuple[Catalogue, ...] = (
    marmiton.CATALOGUE,
    cuisineaz.CATALOGUE,
    journaldesfemmes.CATALOGUE,
    recette_plus.CATALOGUE,
    sept_cent_cinquante_g.CATALOGUE,
)


def catalogues_actifs() -> tuple[Catalogue, ...]:
    return tuple(c for c in CATALOGUES_WEB if c.actif)


def sources_web() -> list[SourceWeb]:
    """Adaptateurs des catalogues web actifs."""
    return [SourceWeb(c) for c in catalogues_actifs()]


def toutes(cle_cookeo: str | None = None) -> list[Any]:
    """Toutes les sources d'une campagne, source dediee en tete."""
    return [SourceCookeo(cle_cookeo), *sources_web()]
