"""Catalogue Cuisine du Journal des femmes.

Constat verifie sur `recipe-scrapers` 15.12.0 : contrairement a ce qu'annoncait R1, cet hote n'a
**pas** de scraper dedie. La source passe donc par le repli generique schema.org
(`scraper_dedie=False`), qui echoue franchement si la page ne porte pas de balisage de recette.

**Mesure du 04/12/2026** (`tools/sitemap_sonde.py`) : deux plans declares, dont un index de sept
enfants qui melange recettes (`code=cuisine_jdf_recipe`, en `type=last`, `page=1` et `page=2`),
contenus editoriaux (`jdf_content`) et tags (`jdf_tag`). Le filtre ne garde que les recettes.

Les plans sont des URL a parametres, sans extension `.xml` : c'est legitime et le lecteur de
sitemap n'en depend pas.
"""
from __future__ import annotations

from .web import Catalogue, SourceWeb

CATALOGUE = Catalogue(
    slug="journaldesfemmes",
    hote="cuisine.journaldesfemmes.fr",
    motif_recette=r"/recette/\d+",
    # L'index racine, puis ses seuls enfants de recettes.
    motif_sitemap=r"(/sitemap/$|cuisine_jdf_recipe)",
    scraper_dedie=False,
)


def source() -> SourceWeb:
    return SourceWeb(CATALOGUE)
