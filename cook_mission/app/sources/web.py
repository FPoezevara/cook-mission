"""Socle commun des catalogues web : enumeration par sitemap, analyse par `recipe-scrapers`.

Une regle de fond ici : **l'add-on ne fabrique jamais une URL de recette**. Il lit les sitemaps que
le site declare dans son `robots.txt`, et ne retient que les URL qui y figurent. Deviner des
identifiants reviendrait a frapper au hasard chez quelqu'un d'autre, ce que le principe IV
interdit, et a produire du bruit d'erreurs 404 sans rien gagner.

Consequence : un site qui ne declare aucun sitemap n'est pas moissonnable, et la source le dit
plutot que de se rabattre sur une construction d'URL. C'est volontaire.

Les motifs d'URL de recette de chaque site sont declares dans les modules par site. Ils n'ont pas
pu etre verifies depuis l'environnement de developpement, qui n'atteint pas ces hotes : chaque
source journalise donc le nombre d'URL retenues et rejetees, de sorte qu'un motif faux se voie
immediatement (zero retenue, N rejetees). `tools/sitemap_sonde.py` fait cette verification en une
commande depuis une machine qui a acces au reseau.
"""
from __future__ import annotations

import gzip
import re
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from .. import extraction
from ..journal import logger
from .base import RequeteRefusee, SourceDesactivee, Transport

_log = logger("sources.web")

#: Nombre maximal de fichiers sitemap parcourus pour une campagne. Les grands catalogues en
#: publient des dizaines ; au-dela, l'objectif de la campagne est atteint depuis longtemps.
PLAFOND_SITEMAPS = 200

#: Garde-fou memoire : au-dela, on arrete de memoriser les URL vues et on accepte le risque de
#: redonner une URL deja rendue, que la base dedoublonnera de toute facon.
PLAFOND_VUS = 100_000


@dataclass(frozen=True)
class Catalogue:
    """Declaration d'un site : ce qui change d'un catalogue a l'autre, et rien de plus."""

    slug: str
    hote: str
    #: Expression reconnaissant une URL de page de recette parmi celles du sitemap.
    motif_recette: str
    #: Expression filtrant les sitemaps a parcourir. None les parcourt tous.
    motif_sitemap: str | None = None
    #: Sitemaps connus du site, utilises quand son `robots.txt` n'en declare aucun. C'est de la
    #: donnee, pas une devinette : on n'y met qu'une URL observee, par exemple avec
    #: `tools/sitemap_sonde.py`.
    sitemaps: tuple[str, ...] = ()
    #: False quand `recipe-scrapers` n'a pas de scraper dedie pour cet hote et doit se replier
    #: sur le balisage schema.org generique.
    scraper_dedie: bool = True
    #: False retire le catalogue des campagnes sans retirer sa declaration : un site qui ne
    #: publie pas de plan reste documente, avec la mesure qui l'a ecarte.
    actif: bool = True


def _decompresser(corps: bytes) -> str:
    """Un sitemap est souvent servi en `.xml.gz`, sans que l'extension le dise toujours."""
    if corps[:2] == b"\x1f\x8b":
        corps = gzip.decompress(corps)
    return corps.decode("utf-8", "replace")


def _local(balise: str) -> str:
    return balise.rsplit("}", 1)[-1]


def lire_sitemap(texte: str) -> tuple[list[str], list[str]]:
    """Rend (sitemaps enfants, URL de pages). Tolere l'absence d'espace de noms.

    Un `sitemapindex` renvoie des enfants, un `urlset` des pages. Un XML illisible rend deux
    listes vides : un fichier casse chez la source n'est pas une raison d'arreter la campagne.
    """
    try:
        racine = ET.fromstring(texte)
    except ET.ParseError as e:
        _log.info("Sitemap illisible (%s)", e)
        return [], []
    enfants: list[str] = []
    pages: list[str] = []
    cible = enfants if _local(racine.tag) == "sitemapindex" else pages
    for entree in racine:
        for champ in entree:
            if _local(champ.tag) == "loc" and (champ.text or "").strip():
                cible.append(champ.text.strip())
                break
    return enfants, pages


class SourceWeb:
    """Adaptateur generique d'un catalogue web, conforme au protocole `Source` de `base.py`."""

    #: Aucun catalogue web n'est la source dediee d'un appareil : la regle de routage exclusif ne
    #: joue que pour le Cookeo (FR-010b).
    appareil_dedie = None
    respecte_robots = True

    def __init__(self, catalogue: Catalogue) -> None:
        self.catalogue = catalogue
        self.slug = catalogue.slug
        self._re_recette = re.compile(catalogue.motif_recette)
        self._re_sitemap = (re.compile(catalogue.motif_sitemap)
                            if catalogue.motif_sitemap else None)

    @property
    def racine(self) -> str:
        return f"https://{self.catalogue.hote}/"

    # --- enumeration ---

    async def _fichiers_sitemap(self, transport: Transport) -> list[str]:
        """Sitemaps du site, par ordre de fiabilite decroissante.

        D'abord ceux que le `robots.txt` declare, qui font foi. Sinon ceux que le catalogue
        declare en dur, parce qu'ils ont ete observes sur le site. Sinon `/sitemap.xml`, le nom
        conventionnel, en dernier recours.
        """
        declares = await transport.sitemaps_declares(self.slug, self.racine)
        if declares:
            return declares
        if self.catalogue.sitemaps:
            _log.info("'%s' ne declare aucun sitemap dans robots.txt, %d sitemap(s) connu(s)"
                      " utilise(s)", self.slug, len(self.catalogue.sitemaps))
            return list(self.catalogue.sitemaps)
        _log.info("'%s' ne declare aucun sitemap dans robots.txt, essai de /sitemap.xml",
                  self.slug)
        return [self.racine + "sitemap.xml"]

    async def identifiants(self, transport: Transport,
                           cible: int | None = None) -> AsyncIterator[str]:
        """Parcourt les sitemaps du site et rend les URL de recettes, sans doublon.

        L'identifiant d'une recette web est son URL : il n'y a rien d'autre de stable, et c'est
        aussi ce que `recipe-scrapers` attend.
        """
        files = await self._fichiers_sitemap(transport)
        vus: set[str] = set()
        rendus = 0
        rejetees = 0
        lus = 0
        while files and lus < PLAFOND_SITEMAPS:
            fichier = files.pop(0)
            if self._re_sitemap is not None and not self._re_sitemap.search(fichier):
                continue
            lus += 1
            try:
                reponse = await transport.requete(
                    self.slug, "GET", fichier, {"Accept": "application/xml, text/xml"})
            except SourceDesactivee:
                raise
            except (RequeteRefusee, OSError) as e:
                _log.info("Sitemap %s inaccessible (%s)", fichier, e)
                continue
            enfants, pages = lire_sitemap(_decompresser(reponse.corps))
            files.extend(enfants)
            for url in pages:
                if not self._re_recette.search(url):
                    rejetees += 1
                    continue
                if url in vus:
                    continue
                if len(vus) < PLAFOND_VUS:
                    vus.add(url)
                yield url
                rendus += 1
                if cible is not None and rendus >= cible:
                    _log.info("'%s' : cible de %d URL atteinte", self.slug, cible)
                    return
        _log.info("'%s' : %d URL de recettes retenues, %d rejetees par le motif %r,"
                  " %d sitemaps lus", self.slug, rendus, rejetees,
                  self.catalogue.motif_recette, lus)
        if rendus == 0 and rejetees > 0:
            _log.warning("'%s' : aucune URL retenue sur %d candidates. Le motif de recette est"
                         " probablement a corriger (voir tools/sitemap_sonde.py).",
                         self.slug, rejetees)

    # --- fiche ---

    async def recette(self, transport: Transport, identifiant: str) -> dict[str, Any]:
        """Recupere la page et la fait analyser. `identifiant` est l'URL de la recette."""
        reponse = await transport.requete(self.slug, "GET", identifiant,
                                          {"Accept": "text/html"})
        html = reponse.corps.decode("utf-8", "replace")
        return extraction.normaliser_html(html, identifiant, self.slug,
                                          self.catalogue.scraper_dedie)
