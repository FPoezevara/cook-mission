"""Catalogue CuisineAZ. Scraper dedie disponible dans `recipe-scrapers` (hote `cuisineaz.com`).

**Mesure du 04/12/2026** (`tools/sitemap_sonde.py`) : `robots.txt` declare `/xml/sitemap.xml`,
index de 19 plans dont dix de recettes, `sitemap-cuisineaz-recette-1.xml` a `-10.xml`, de 10 000
URL chacun. Le premier donne 10 000 URL retenues et aucune rejetee. Le filtre ecarte les plans de
diaporamas, d'articles, de categories, de portails, de profils, de videos et `google.xml`.

C'est le catalogue web le mieux structure des quatre, et le plus volumineux.
"""
from __future__ import annotations

from .web import Catalogue, SourceWeb

CATALOGUE = Catalogue(
    slug="cuisineaz",
    hote="www.cuisineaz.com",
    motif_recette=r"/recettes/[^/]+\.aspx",
    # L'index lui-meme, puis ses seuls enfants de recettes.
    motif_sitemap=r"(/xml/sitemap\.xml$|cuisineaz-recette)",
)


def source() -> SourceWeb:
    return SourceWeb(CATALOGUE)
