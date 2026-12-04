#!/usr/bin/env python3
"""Verifie les motifs d'URL de recette des catalogues web, sans rien ecrire en base.

Les motifs declares dans `cook_mission/app/sources/*.py` n'ont pas pu etre verifies depuis
l'environnement de developpement, qui n'atteint pas ces hotes. Cette sonde fait la verification en
une commande depuis une machine qui a acces au reseau : elle lit le `robots.txt`, suit les
sitemaps declares, et compte les URL retenues et rejetees par le motif.

Avec `--pages N`, elle va plus loin : elle recupere N pages de recette retenues et rapporte ce que
`recipe-scrapers` en tire, en particulier la **categorie**. C'est la mesure qui decide de l'utilite
reelle d'une source : sans categorie declaree, `type_plat` reste NULL et la recette n'est pas
eligible a la generation (FR-016b).

Usage :
    python3 tools/sitemap_sonde.py                    # les cinq catalogues
    python3 tools/sitemap_sonde.py marmiton 750g      # une selection
    python3 tools/sitemap_sonde.py --fichiers 5 --exemples 10 marmiton
    python3 tools/sitemap_sonde.py --pages 5 marmiton # verifie aussi l'analyse des pages

Elle respecte les memes regles que l'add-on : un seul agent identifiant, une requete toutes les
trois secondes, et aucune URL fabriquee.
"""
from __future__ import annotations

import argparse
import gzip
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "cook_mission"))

from app.sources import (  # noqa: E402
    cuisineaz,
    journaldesfemmes,
    marmiton,
    recette_plus,
    sept_cent_cinquante_g,
)
from app.extraction import type_plat_depuis_categorie  # noqa: E402
from app.sources.base import agent_utilisateur  # noqa: E402
from app.sources.web import lire_sitemap  # noqa: E402

CATALOGUES = {m.CATALOGUE.slug: m.CATALOGUE for m in
              (marmiton, sept_cent_cinquante_g, cuisineaz, journaldesfemmes, recette_plus)}
CADENCE = 3.0
AGENT = agent_utilisateur()


def recuperer(url: str) -> bytes:
    requete = urllib.request.Request(url, headers={"User-Agent": AGENT,
                                                   "Accept": "application/xml, text/xml, */*"})
    with urllib.request.urlopen(requete, timeout=30) as reponse:
        corps = reponse.read()
    return gzip.decompress(corps) if corps[:2] == b"\x1f\x8b" else corps


def tenter(url: str) -> tuple[int, bytes, str]:
    """Rend (statut, corps, motif). Un echec rend un statut 0 et le motif en clair.

    `urllib.robotparser.read()` avale les erreurs HTTP sans rien dire : un 403 y devient un
    robots.txt vide, donc « aucun sitemap declare ». Ici on veut voir le statut.
    """
    requete = urllib.request.Request(url, headers={"User-Agent": AGENT,
                                                   "Accept": "text/plain, application/xml, */*"})
    try:
        with urllib.request.urlopen(requete, timeout=30) as reponse:
            corps = reponse.read()
            statut = reponse.status
    except urllib.error.HTTPError as e:
        return e.code, b"", f"HTTP {e.code} {e.reason}"
    except (urllib.error.URLError, OSError) as e:
        return 0, b"", f"{type(e).__name__}: {e}"
    if corps[:2] == b"\x1f\x8b":
        corps = gzip.decompress(corps)
    return statut, corps, f"HTTP {statut}, {len(corps)} octets"


#: Noms de sitemap essayes quand robots.txt n'en declare aucun. Le premier est celui que
#: l'adaptateur essaie en production ; les suivants ne servent qu'au diagnostic.
REPLIS = ("sitemap.xml", "sitemap_index.xml", "sitemap-index.xml", "sitemaps.xml")


def _champ(scraper, nom):
    try:
        return getattr(scraper, nom)()
    except Exception as e:
        return f"<{type(e).__name__}>"


def sonder_pages(catalogue, urls: list[str]) -> None:
    """Recupere quelques pages et rapporte ce que recipe-scrapers en tire."""
    try:
        from recipe_scrapers import scrape_html
    except ImportError:
        print("    recipe-scrapers absent : pip install recipe-scrapers")
        return
    avec_categorie = 0
    for url in urls:
        time.sleep(CADENCE)
        try:
            html = recuperer(url).decode("utf-8", "replace")
        except (urllib.error.URLError, OSError) as e:
            print(f"    page inaccessible : {e}")
            continue
        try:
            scraper = scrape_html(html, url, supported_only=catalogue.scraper_dedie)
        except Exception as e:
            print(f"    {url}\n      ECHEC {type(e).__name__}: {e}")
            continue
        categorie = _champ(scraper, "category")
        type_plat = type_plat_depuis_categorie(categorie
                                               if isinstance(categorie, (str, list)) else None)
        if type_plat:
            avec_categorie += 1
        ingredients = _champ(scraper, "ingredients")
        print(f"    {url}")
        print(f"      titre      {_champ(scraper, 'title')}")
        print(f"      categorie  {categorie!r} -> type_plat {type_plat!r}")
        print(f"      rendement  {_champ(scraper, 'yields')!r}"
              f"   duree {_champ(scraper, 'total_time')!r}")
        print(f"      ingredients {len(ingredients) if isinstance(ingredients, list) else 0}")
    if urls:
        print(f"    pages avec un type de plat exploitable : {avec_categorie}/{len(urls)}")
        if not avec_categorie:
            print("    => cette source nourrit le stock mais pas la generation tant que"
                  " type_plat reste NULL")


def sonder(catalogue, max_fichiers: int, max_exemples: int, max_pages: int = 0) -> None:
    racine = f"https://{catalogue.hote}/"
    etat = "" if catalogue.actif else "  [ECARTE, actif=False]"
    print(f"\n=== {catalogue.slug} ({catalogue.hote}){etat}")
    print(f"    motif : {catalogue.motif_recette!r}")

    statut, corps, motif = tenter(racine + "robots.txt")
    print(f"    robots.txt : {motif}")
    parseur = urllib.robotparser.RobotFileParser()
    parseur.set_url(racine + "robots.txt")
    if statut == 200 and corps:
        parseur.parse(corps.decode("utf-8", "replace").splitlines())
    elif statut in (401, 403):
        print("    robots.txt refuse a notre agent : on ne peut rien conclure de son contenu,"
              " et le site doit etre considere comme ferme a la moisson")
        return
    declares = list(parseur.site_maps() or [])
    print(f"    sitemaps declares : {len(declares)}")
    garde = re.compile(catalogue.motif_sitemap) if catalogue.motif_sitemap else None
    for sitemap in declares:
        marque = "  " if garde is None or garde.search(sitemap) else "x "
        print(f"      {marque}{sitemap}")
    if garde is not None:
        print(f"      (x = ecarte par le filtre {catalogue.motif_sitemap!r})")

    if not declares:
        print("    aucune directive Sitemap, essai des noms usuels :")
        for nom in REPLIS:
            time.sleep(CADENCE)
            statut, corps, motif = tenter(racine + nom)
            marque = "OK " if statut == 200 and corps else "   "
            print(f"      {marque}{racine}{nom} : {motif}")
            if statut == 200 and corps:
                declares = [racine + nom]
                break
    if not declares:
        print("    aucun sitemap trouve : ce catalogue n'est pas moissonnable par sitemap.")
        print("    Verifiez a la main https://" + catalogue.hote + "/robots.txt : si le site"
              " publie un plan de site ailleurs, son URL se declare dans le module de la source.")
        return

    motif = re.compile(catalogue.motif_recette)
    files = list(declares)
    retenues, rejetees, lus = 0, 0, 0
    exemples: list[str] = []
    rejets: list[str] = []
    while files and lus < max_fichiers:
        fichier = files.pop(0)
        if garde is not None and not garde.search(fichier):
            continue
        time.sleep(CADENCE)
        try:
            corps = recuperer(fichier)
        except (urllib.error.URLError, OSError) as e:
            print(f"    {fichier} inaccessible : {e}")
            continue
        lus += 1
        enfants, pages = lire_sitemap(corps.decode("utf-8", "replace"))
        if enfants:
            print(f"    {fichier} : index de {len(enfants)} sitemaps")
            for enfant in enfants:
                retenu = garde is None or garde.search(enfant)
                print(f"        {'  ' if retenu else 'x '}{enfant}")
            files = [e for e in enfants if garde is None or garde.search(e)] + files
            continue
        for url in pages:
            if motif.search(url):
                retenues += 1
                if len(exemples) < max_exemples:
                    exemples.append(url)
            else:
                rejetees += 1
                if len(rejets) < max_exemples:
                    rejets.append(url)
        print(f"    {fichier} : {len(pages)} URL, {retenues} retenues au total")
        if retenues >= max_exemples:
            break

    if exemples and not parseur.can_fetch(AGENT, exemples[0]):
        print("    ATTENTION : robots.txt interdit cette URL a notre agent")
    print(f"    bilan : {retenues} retenues, {rejetees} rejetees sur {lus} fichier(s)")
    for url in exemples:
        print(f"      retenue  {url}")
    for url in rejets[:3]:
        print(f"      rejetee  {url}")
    if retenues == 0:
        print("    => motif a corriger dans cook_mission/app/sources/"
              f"{catalogue.slug.replace('750g', 'sept_cent_cinquante_g')}.py")
    if max_pages and exemples:
        print("    --- analyse des pages")
        sonder_pages(catalogue, exemples[:max_pages])


def main() -> None:
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("slugs", nargs="*", default=[], help="catalogues a sonder")
    analyseur.add_argument("--fichiers", type=int, default=3,
                           help="nombre maximal de fichiers sitemap lus par catalogue")
    analyseur.add_argument("--exemples", type=int, default=5,
                           help="nombre d'URL affichees en exemple")
    analyseur.add_argument("--pages", type=int, default=0,
                           help="nombre de pages de recette recuperees et analysees")
    analyseur.add_argument("--url", action="append", default=[],
                           help="analyse directement cette URL de recette, sans enumeration"
                                " (repetable) ; utile quand le site n'expose pas de sitemap")
    options = analyseur.parse_args()
    if options.url:
        print(f"Agent : {AGENT}")
        for url in options.url:
            catalogue = next((c for c in CATALOGUES.values() if c.hote in url), None)
            if catalogue is None:
                print(f"\n=== {url}\n    aucun catalogue declare ne couvre cet hote,"
                      " analyse en repli schema.org")
                catalogue = CATALOGUES["journaldesfemmes"]
            else:
                print(f"\n=== {catalogue.slug} : {url}")
                motif = re.compile(catalogue.motif_recette)
                verdict = "retenue" if motif.search(url) else "REJETEE par le motif"
                print(f"    {verdict} ({catalogue.motif_recette!r})")
            sonder_pages(catalogue, [url])
        return
    slugs = options.slugs or list(CATALOGUES)
    inconnus = [s for s in slugs if s not in CATALOGUES]
    if inconnus:
        analyseur.error(f"catalogues inconnus : {', '.join(inconnus)}."
                        f" Connus : {', '.join(CATALOGUES)}")
    print(f"Agent : {AGENT}\nCadence : {CADENCE} s entre deux requetes")
    for slug in slugs:
        sonder(CATALOGUES[slug], options.fichiers, options.exemples, options.pages)


if __name__ == "__main__":
    main()
