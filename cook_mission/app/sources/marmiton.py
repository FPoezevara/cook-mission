"""Catalogue Marmiton. Scraper dedie disponible dans `recipe-scrapers` (hote `marmiton.org`).

**Mesure du 04/12/2026** (`tools/sitemap_sonde.py`). Le `robots.txt` declare 12 plans :
actualites, articles, images, videos, tags, sections, autres, trois plans de pages supprimees en
410, le forum, et `wsitemap_recipes_index.xml`, un index de neuf plans qui porte les fiches. Le
nom est en anglais, ce qu'un filtre cherchant « recette » aurait manque : d'ou une liste blanche
plutot qu'une liste noire.

Le motif de recette a ete corrige deux fois par la mesure. `recette[_-]` retenait des articles
editoriaux publies sous `/recettes/`, de la forme `recette-de-courgette-...-s4115723.html`. Les
fiches sont servies sous `recette_<titre>_<id>.aspx`.
"""
from __future__ import annotations

from .web import Catalogue, SourceWeb

CATALOGUE = Catalogue(
    slug="marmiton",
    hote="www.marmiton.org",
    motif_recette=r"/recettes/recette_[^/]+\.aspx",
    # Liste blanche : seuls les plans de recettes sont lus, index comme enfants.
    motif_sitemap=r"wsitemap_recipes",
)


def source() -> SourceWeb:
    return SourceWeb(CATALOGUE)
