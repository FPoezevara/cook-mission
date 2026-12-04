"""Adaptateur du catalogue officiel Cookeo, via l'API privee du Groupe SEB.

Source dediee de l'appareil `cookeo` : les recettes destinees au multicuiseur viennent d'ici en
priorite, et des catalogues generalistes seulement si celle-ci est bloquee (FR-010b, principe IV
v1.1.0). Toutes les constantes et tous les garde-fous ci-dessous viennent de mesures sur le
catalogue reel, consignees en research.md R13.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlencode

from ..journal import logger
from .base import RequeteRefusee, SourceDesactivee, Transport

_log = logger("sources.cookeo")

SLUG = "cookeo"
BASE = "https://sebplatform.api.groupe-seb.com"
CHEMIN_RECHERCHE = "/common-api/v4/search/recipes"
CHEMIN_DETAIL = "/common-api/v3/recipes/PRO/{fid}/?format=mobile"
VERSION_APP = "36.0.0-RC3"
GROUPE_APPAREIL = "APPLIANCE_GROUP_15"
MARCHE = "GS_FR"
LANGUE = "fr"
TAILLE_PAGE = 20

#: Cadence retenue par l'outil de reference (tools/cookeo_catalog.py).
CADENCE = 0.35

#: Au-dela, le nombre de parts est une erreur de saisie du catalogue : une recette de riz y annonce
#: 600 parts (research.md R13). Mieux vaut l'hypothese par defaut qu'une valeur absurde, qui
#: fausserait toute la mise a l'echelle des quantites.
PARTS_MAX = 20
PARTS_DEFAUT = 4

#: Cles stables des types de plat. Le libelle francais sert de repli si une cle nouvelle apparait.
TYPES_PLAT = {
    "MAIN_COURSE": "plat",
    "STARTER": "entree",
    "DESSERT": "dessert",
    "SIDE_DISH": "accompagnement",
}
TYPES_PLAT_PAR_NOM = {"plat": "plat", "entree": "entree", "entrée": "entree",
                      "dessert": "dessert", "accompagnement": "accompagnement"}

#: 24 % des entrees de recherche portent un identifiant en forme de chemin, par exemple
#: « /v1/variants/50531/ », que l'endpoint de detail ne resout pas. On les reconnait et on les saute
#: sans compter d'echec de source (research.md R13).
_RE_ID_NUMERIQUE = re.compile(r"^\d+$")


class CleManquante(RuntimeError):
    pass


class SourceCookeo:
    """Adaptateur conforme au protocole `Source` de `base.py`."""

    slug = SLUG
    #: Une API privee n'est pas un site moissonne : aucun `robots.txt` ne s'y applique (R11).
    respecte_robots = False
    appareil_dedie = "cookeo"

    def __init__(self, cle: str | None = None) -> None:
        self._cle = cle or os.environ.get("COOK_MISSION_APIKEY_COOKEO") or ""

    def _entetes(self) -> dict[str, str]:
        if not self._cle:
            raise CleManquante(
                "cle Cookeo absente : renseignez l'option 'cookeo_apikey' de l'add-on."
                " Voir docs/api-cookeo-seb.md.")
        return {
            "ApiKey": self._cle,
            "Gseb-App-Version": VERSION_APP,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    # --- collecte des identifiants ---

    def _corps_recherche(self) -> bytes:
        corps = {"fieldFilters": [
            {"field": "lang.key", "values": [LANGUE]},
            {"field": "market.key", "values": [MARCHE]},
            {"field": "applianceGroups.reference.key", "values": [GROUPE_APPAREIL]},
            {"field": "topRecipe.type.key", "values": ["BRAND"]},
        ]}
        return json.dumps(corps).encode()

    def _url_recherche(self, page: int) -> str:
        params = urlencode({"lang": LANGUE, "market": MARCHE, "page": page, "size": TAILLE_PAGE,
                            "q": "", "myUniverse": "false", "myOwnRecipe": "false",
                            "withAutomaticSpellcheck": "true"})
        return f"{BASE}{CHEMIN_RECHERCHE}?{params}"

    async def identifiants(self, transport: Transport,
                           cible: int | None = None) -> AsyncIterator[str]:
        """Parcourt la recherche paginee et rend les identifiants exploitables, sans doublon."""
        vus: set[str] = set()
        rendus = 0
        page = 0
        total_pages = 1
        sautes = 0
        while page < total_pages:
            try:
                reponse = await transport.requete(
                    self.slug, "POST", self._url_recherche(page), self._entetes(),
                    self._corps_recherche(), respecte_robots=False)
            except SourceDesactivee:
                raise
            except (RequeteRefusee, OSError) as e:
                _log.warning("Page %d de la recherche Cookeo en echec (%s), on continue", page, e)
                page += 1
                continue
            charge = json.loads(reponse.corps)
            if page == 0:
                total_pages = int((charge.get("page") or {}).get("totalPages") or 1)
                total = (charge.get("page") or {}).get("totalElements")
                _log.info("Catalogue Cookeo : %s recettes annoncees sur %d pages",
                          total, total_pages)
            for entree in charge.get("content") or []:
                fid = ((entree.get("identifier") or {}).get("functionalId") or "").strip()
                if not fid or fid in vus:
                    continue
                if not _RE_ID_NUMERIQUE.match(fid):
                    sautes += 1
                    continue
                vus.add(fid)
                yield fid
                rendus += 1
                if cible is not None and rendus >= cible:
                    _log.info("Cible de %d identifiants atteinte", cible)
                    return
            page += 1
        _log.info("Collecte terminee : %d identifiants, %d sautes (identifiant non numerique)",
                  rendus, sautes)

    # --- fiche ---

    async def recette(self, transport: Transport, identifiant: str) -> dict[str, Any]:
        url = BASE + CHEMIN_DETAIL.format(fid=identifiant)
        reponse = await transport.requete(self.slug, "GET", url, self._entetes(),
                                          respecte_robots=False)
        return normaliser_fiche(json.loads(reponse.corps))


def _duree_utile(durations: dict[str, Any]) -> int | None:
    """Somme preparation, cuisson et cuisson hors appareil, en excluant le repos.

    `totalTime` inclut le repos : un ballotin de foie gras y annonce 2906 minutes pour 26 minutes
    de travail reel (research.md R13). Le motif de refus « duree » doit porter sur le temps que
    Francis passe en cuisine, pas sur une nuit au frais.
    """
    utile = sum(float(durations.get(c) or 0)
                for c in ("prepTime", "cookingTime", "offApplianceCookingTime"))
    if utile > 0:
        return int(utile)
    total = durations.get("totalTime")
    return int(total) if total else None


def _parts(rendement: dict[str, Any]) -> tuple[int, int]:
    """Rend (parts, parts_supposees). Une valeur absurde retombe sur l'hypothese par defaut."""
    brut = rendement.get("quantity")
    try:
        valeur = int(float(brut))
    except (TypeError, ValueError):
        return PARTS_DEFAUT, 1
    if valeur < 1 or valeur > PARTS_MAX:
        _log.info("Nombre de parts aberrant (%s), hypothese de %d retenue", brut, PARTS_DEFAUT)
        return PARTS_DEFAUT, 1
    return valeur, 0


def _type_plat(courses: list[dict[str, Any]]) -> str | None:
    for course in courses or []:
        cle = (course.get("key") or "").upper()
        if cle in TYPES_PLAT:
            return TYPES_PLAT[cle]
        nom = (course.get("name") or "").strip().lower()
        if nom in TYPES_PLAT_PAR_NOM:
            return TYPES_PLAT_PAR_NOM[nom]
    return None


def _image(medias: list[dict[str, Any]]) -> str | None:
    for media in medias or []:
        if media.get("isCover") and (media.get("media") or {}).get("original"):
            return media["media"]["original"]
    return None


def _etapes(fiche: dict[str, Any]) -> list[str]:
    instructions = [t for t in (fiche.get("instructions") or [])
                    if isinstance(t, str) and t.strip()]
    if instructions:
        return instructions
    return [e["applicationDescription"] for e in fiche.get("steps") or []
            if isinstance(e, dict) and (e.get("applicationDescription") or "").strip()]


def normaliser_fiche(fiche: dict[str, Any]) -> dict[str, Any]:
    """Fiche brute de l'API vers la forme attendue par le stockage.

    Fonction pure : c'est elle que les tests exercent sur des fiches reelles reduites.
    """
    grouping = (fiche.get("groupingId") or {}).get("functionalId")
    fid = (fiche.get("fid") or {}).get("functionalId")
    cle_canonique = grouping or fid
    parts, supposees = _parts(fiche.get("yield") or {})

    lignes = []
    for rang, ingredient in enumerate(fiche.get("ingredients") or [], start=1):
        if not isinstance(ingredient, dict):
            continue
        texte = (ingredient.get("applicationDescription")
                 or (ingredient.get("food") or {}).get("name") or "").strip()
        if not texte:
            continue
        lignes.append({
            "rang": rang,
            "texte_source": texte,
            "quantite": ingredient.get("quantity"),
            "unite_brute": (ingredient.get("unit") or {}).get("abbreviation"),
            "grammes": (ingredient.get("weight") or {}).get("quantity"),
            "cookeo_food_key": (ingredient.get("food") or {}).get("key"),
            "food_nom": (ingredient.get("food") or {}).get("name"),
        })

    return {
        "source_slug": SLUG,
        "url_canonique": f"cookeo://recette/{cle_canonique}",
        "titre": (fiche.get("title") or "").strip(),
        "etapes": _etapes(fiche),
        "duree_min": _duree_utile(fiche.get("durations") or {}),
        "parts": parts,
        "parts_supposees": supposees,
        "image_url": _image(fiche.get("resourceMedias") or []),
        # L'appareil est connu par construction : cette source ne sert que le multicuiseur.
        "appareil": "cookeo",
        "appareil_confiance": 1.0,
        "type_plat": _type_plat(fiche.get("courses") or []),
        "cookeo_grouping_id": grouping,
        "cookeo_uuid": None,
        "lignes": lignes,
    }
