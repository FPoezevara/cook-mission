"""Extraction d'une fiche de source vers la forme persistee.

Deux entrees, un seul resultat. Les sources structurees (le catalogue Cookeo aujourd'hui) rendent
deja un dictionnaire normalise par leur adaptateur ; les sources web passent par
`recipe-scrapers`, qui lit le balisage schema.org de la page. Dans les deux cas on aboutit a un
`RecetteExtraite`, et c'est `stockage.enregistrer` qui decide de l'etat et ecrit.

Fonctions pures, sans reseau ni base : c'est ce qui rend l'extraction testable sur des fiches
reelles reduites (tests/fixtures/sources/).
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from . import tags as tags_module
from .ingredients import LigneAnalysee, Vocabulaire, depuis_source
from .journal import logger

_log = logger("extraction")

#: Hypothese de parts quand la source ne la donne pas (data-model.md §1, FR-029).
PARTS_DEFAUT = 4

#: Longueur de l'identifiant de recette : sha256 tronque, data-model.md §1.
ID_LONGUEUR = 16

_RE_ENTIER = re.compile(r"\d+")

def identifiant(source_slug: str, url_canonique: str) -> str:
    """Identifiant stable d'une recette : le meme couple rend toujours le meme id."""
    graine = f"{source_slug}:{url_canonique}".encode()
    return hashlib.sha256(graine).hexdigest()[:ID_LONGUEUR]


@dataclass
class RecetteExtraite:
    """Une recette prete a ecrire, avec ses lignes analysees et ce qui manque pour la resoudre."""

    source_slug: str
    url_canonique: str
    titre: str
    etapes: list[str]
    lignes: list[LigneAnalysee]
    duree_min: int | None = None
    parts: int = PARTS_DEFAUT
    parts_supposees: int = 1
    image_url: str | None = None
    appareil: str | None = None
    appareil_confiance: float | None = None
    appareil_secondaire: int = 0
    proteine: str | None = None
    feculent: str | None = None
    legume: int | None = None
    frit: int | None = None
    type_plat: str | None = None
    #: Categorie telle que la source l'ecrit, conservee meme quand elle n'est pas traduisible :
    #: c'est elle qui part en consolidation.
    categorie_source: str | None = None
    cookeo_uuid: str | None = None
    cookeo_grouping_id: str | None = None
    manque: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return identifiant(self.source_slug, self.url_canonique)

    @property
    def etapes_json(self) -> str:
        return json.dumps(self.etapes, ensure_ascii=False)

    @property
    def lignes_non_resolues(self) -> int:
        """Lignes qui bloquent la resolution : non rattachees et non facultatives."""
        return sum(1 for ligne in self.lignes
                   if ligne.ingredient_id is None and not ligne.facultatif)

    @property
    def slugs_resolus(self) -> list[str]:
        return [ligne.ingredient_id for ligne in self.lignes if ligne.ingredient_id]


class FicheInexploitable(ValueError):
    """Levee quand la fiche n'a ni titre ni ingredient : rien a ecrire, rien a consolider."""


def _parts(brute: dict[str, Any]) -> tuple[int, int]:
    """Rend (parts, parts_supposees). L'hypothese de quatre parts est tracee, jamais silencieuse."""
    valeur = brute.get("parts")
    if valeur is None:
        return PARTS_DEFAUT, 1
    try:
        entier = int(valeur)
    except (TypeError, ValueError):
        return PARTS_DEFAUT, 1
    if entier < 1:
        return PARTS_DEFAUT, 1
    supposees = brute.get("parts_supposees")
    return entier, 1 if supposees else 0


def _categorie(brut: Any) -> str | None:
    """Categorie telle que la source la donne, reduite a une chaine. None si absente."""
    if isinstance(brut, (list, tuple)):
        brut = next((x for x in brut if x), None)
    texte = str(brut).strip() if brut else ""
    return texte or None


def extraire(brute: dict[str, Any], voc: Vocabulaire) -> RecetteExtraite:
    """Fiche normalisee d'un adaptateur vers `RecetteExtraite`.

    Les lignes passent toutes par `depuis_source`, qui emprunte le chemin structure quand la source
    a tague l'aliment et retombe sur l'analyseur par regles sinon. L'appareil deja connu de la
    source court-circuite la deduction par mot-cle (tags.deduire).
    """
    titre = (brute.get("titre") or "").strip()
    if not titre:
        raise FicheInexploitable("fiche sans titre")

    lignes: list[LigneAnalysee] = []
    for brute_ligne in brute.get("lignes") or []:
        texte = (brute_ligne.get("texte_source") or "").strip()
        if not texte:
            continue
        ligne = depuis_source(
            texte, voc,
            quantite=brute_ligne.get("quantite"),
            unite_brute=brute_ligne.get("unite_brute"),
            grammes=brute_ligne.get("grammes"),
            cookeo_food_key=brute_ligne.get("cookeo_food_key"),
            food_nom=brute_ligne.get("food_nom"),
        )
        lignes.append(ligne)

    etapes = [e.strip() for e in (brute.get("etapes") or []) if isinstance(e, str) and e.strip()]
    parts, supposees = _parts(brute)
    tags = tags_module.deduire(titre, etapes, [ligne.ingredient_id for ligne in lignes
                                               if ligne.ingredient_id],
                               voc, appareil_connu=brute.get("appareil"))

    return RecetteExtraite(
        source_slug=brute["source_slug"],
        url_canonique=brute["url_canonique"],
        titre=titre,
        etapes=etapes,
        lignes=lignes,
        duree_min=brute.get("duree_min"),
        parts=parts,
        parts_supposees=supposees,
        image_url=brute.get("image_url"),
        appareil=tags.appareil,
        appareil_confiance=tags.appareil_confiance if tags.appareil else None,
        proteine=tags.proteine,
        feculent=tags.feculent,
        legume=tags.legume,
        frit=tags.frit,
        # Une source structuree donne le type de plat (le catalogue Cookeo le fait) ; une source
        # web donne une categorie libre, que le vocabulaire traduit.
        type_plat=brute.get("type_plat") or voc.type_plat(brute.get("categorie_source")),
        categorie_source=brute.get("categorie_source"),
        cookeo_uuid=brute.get("cookeo_uuid"),
        cookeo_grouping_id=brute.get("cookeo_grouping_id"),
        manque=list(tags.manque),
    )


# --- sources web ---

def _parts_depuis_rendement(rendement: str | None) -> int | None:
    """« 4 parts », « Pour 6 personnes », « 4 servings » : on prend le premier entier."""
    if not rendement:
        return None
    trouve = _RE_ENTIER.search(str(rendement))
    return int(trouve.group()) if trouve else None


def _appeler(scraper: Any, methode: str, defaut: Any = None) -> Any:
    """Appelle une methode de `recipe-scrapers` en absorbant son absence.

    Les scrapers levent des exceptions variees quand un champ manque dans la page
    (`SchemaOrgException`, `NotImplementedError`, `KeyError`...). Aucun champ optionnel ne doit
    faire perdre la recette entiere.
    """
    try:
        return getattr(scraper, methode)()
    except Exception as e:  # noqa: BLE001 - la bibliotheque ne garantit pas le type leve
        _log.debug("%s() indisponible : %s", methode, e)
        return defaut


def normaliser_html(html: str, url: str, source_slug: str,
                    scraper_dedie: bool = True) -> dict[str, Any]:
    """HTML d'une page de recette vers la forme normalisee attendue par `extraire`.

    `scraper_dedie` a False autorise le repli generique de `recipe-scrapers` sur le balisage
    schema.org, pour un hote que la bibliotheque ne couvre pas par un scraper propre. Le repli
    echoue franchement quand la page ne porte pas de schema, et c'est le comportement voulu :
    mieux vaut une source qui annonce qu'elle n'est pas lisible qu'une recette devinee.

    L'import de `recipe-scrapers` est tardif : la bibliotheque n'est pas necessaire aux tests des
    sources structurees, et une VM de developpement sans elle doit pouvoir faire tourner la suite.
    """
    from recipe_scrapers import scrape_html

    try:
        scraper = scrape_html(html, url, supported_only=scraper_dedie)
    except Exception as e:  # noqa: BLE001 - toute defaillance ici veut dire page inexploitable
        raise FicheInexploitable(f"{type(e).__name__} sur {url} : {e}") from e
    ingredients = _appeler(scraper, "ingredients", []) or []
    if not ingredients:
        raise FicheInexploitable(f"aucun ingredient lisible sur {url}")

    etapes = _appeler(scraper, "instructions_list", None)
    if not etapes:
        brut = _appeler(scraper, "instructions", "") or ""
        etapes = [p.strip() for p in str(brut).split("\n") if p.strip()]

    parts = _parts_depuis_rendement(_appeler(scraper, "yields", None))
    return {
        "source_slug": source_slug,
        # La categorie brute est conservee telle quelle : c'est une donnee de source, au meme
        # titre que `texte_source` d'une ligne d'ingredient. Sa traduction en `type_plat` est une
        # affaire de vocabulaire, faite dans `extraire`.
        "categorie_source": _categorie(_appeler(scraper, "category", None)),
        "url_canonique": _appeler(scraper, "canonical_url", None) or url,
        "titre": _appeler(scraper, "title", "") or "",
        "etapes": etapes,
        "duree_min": _appeler(scraper, "total_time", None),
        "parts": parts,
        # Hypothese de quatre parts tracee par `parts_supposees` (T032, data-model.md §1).
        "parts_supposees": parts is None,
        "image_url": _appeler(scraper, "image", None),
        "lignes": [{"texte_source": texte} for texte in ingredients],
    }


def depuis_html(html: str, url: str, source_slug: str, voc: Vocabulaire,
                scraper_dedie: bool = True) -> RecetteExtraite:
    """Raccourci : HTML d'une page vers `RecetteExtraite`."""
    return extraire(normaliser_html(html, url, source_slug, scraper_dedie), voc)
