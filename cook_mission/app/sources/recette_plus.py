"""Catalogue Recette Plus. Scraper dedie disponible dans `recipe-scrapers` (hote `recette.plus`).

**Mesure du 04/12/2026** (`tools/sitemap_sonde.py`) : le plan est servi sur `www.recette.plus` et
non sur l'apex, ce qui corrige l'hote. Son index porte quatre plans ; `news_pages.xml` contient
12 849 URL, dont 12 513 retenues, les rejetees etant des pages de blog. Le filtre ecarte
`static_pages.xml` et `category_pages.xml`, dont les 132 URL « retenues » par le motif d'origine
etaient en realite des listes de categories.

Des quatre catalogues web, c'est le seul qui categorise par moment du repas : les trois pages
mesurees annoncent « Plat principal », donc un `type_plat` exploitable (R15). Il porte aussi des
recettes explicitement airfryer, ce qui sert directement le quota de cet appareil.
"""
from __future__ import annotations

from .web import Catalogue, SourceWeb

CATALOGUE = Catalogue(
    slug="recette_plus",
    hote="www.recette.plus",
    # Une fiche porte un dernier segment de fichier sous /recettes/ ; une categorie finit par un
    # slash, et les pages de blog sont sous /blog/.
    motif_recette=r"/recettes/(?:[^/]+/)*[^/]+\.[a-z]{3,4}$",
    motif_sitemap=r"^(?!.*(static_pages|category_pages)).*",
)


def source() -> SourceWeb:
    return SourceWeb(CATALOGUE)
