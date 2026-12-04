"""Catalogue 750g. **Ecarte au 04/12/2026, faute de plan de site.**

Le nom du module est ecrit en lettres parce qu'un module Python ne peut pas commencer par un
chiffre ; le slug de la source reste `750g`.

**Mesure** (`tools/sitemap_sonde.py`) : le `robots.txt` repond bien (979 octets) mais ne contient
aucune directive `Sitemap`, et les quatre noms usuels repondent 404 :
`/sitemap.xml`, `/sitemap_index.xml`, `/sitemap-index.xml`, `/sitemaps.xml`.

Ce site n'est donc pas enumerable par la seule voie que l'add-on s'autorise (R14). Les deux facons
d'y arriver quand meme seraient de parcourir ses pages de listing, ce que R1 a ecarte pour cout de
maintenance, ou de fabriquer des URL par motif, ce que le principe IV interdit. Le catalogue reste
declare, `actif=False`, avec la mesure qui l'ecarte : si 750g publie un plan ailleurs, il suffira
de renseigner `sitemaps` et de repasser `actif` a True.

Le scraper dedie de `recipe-scrapers` existe pour cet hote : un import ponctuel par
`POST /api/import` avec l'URL d'une recette 750g fonctionne, et c'est tout ce que cette source
peut servir en l'etat.
"""
from __future__ import annotations

from .web import Catalogue, SourceWeb

CATALOGUE = Catalogue(
    slug="750g",
    hote="www.750g.com",
    motif_recette=r"-r\d+\.htm",
    actif=False,
)


def source() -> SourceWeb:
    return SourceWeb(CATALOGUE)
