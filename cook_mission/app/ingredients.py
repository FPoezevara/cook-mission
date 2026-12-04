"""Vocabulaire d'ingredients, table d'unites et resolution d'une formulation.

Le chargement est bloquant par conception : un vocabulaire incoherent produirait des listes de
courses fausses sans que cela se voie. Toute erreur porte le chemin exact du defaut.
"""
from __future__ import annotations

import json
import os
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .journal import logger

_log = logger("ingredients")

DIMENSIONS = ("masse", "volume", "denombrement")
CATEGORIES = ("viande", "poisson", "legume", "feculent", "produit_laitier", "epicerie",
              "aromate", "autre")
PROTEINES = ("volaille", "viande_rouge", "porc", "poisson", "fruits_de_mer", "oeuf", "vegetal")

VERSION_CONNUE = 1


class VocabulaireInvalide(RuntimeError):
    """Leve avec le chemin exact du defaut, pour que le journal soit actionnable."""


def normaliser(texte: str) -> str:
    """Minuscules, sans accent, espaces reduits. Les pluriels ne sont pas normalises :
    les deux formes figurent dans le vocabulaire."""
    sans_accent = "".join(
        c for c in unicodedata.normalize("NFD", texte.lower())
        if unicodedata.category(c) != "Mn"
    )
    sans_accent = sans_accent.replace("’", "'").replace("ʼ", "'")
    return " ".join(sans_accent.split())


@dataclass(frozen=True)
class Unite:
    slug: str
    libelle: str
    abreviations: tuple[str, ...]
    dimension: str
    expression_pint: str | None


@dataclass(frozen=True)
class Ingredient:
    slug: str
    libelle: str
    formulations: tuple[str, ...]
    categorie: str
    proteine: str | None
    rayon: str | None
    unite_achat: str | None
    pas_achat: float | None
    cookeo_food_key: str | None


@dataclass
class Vocabulaire:
    unites: dict[str, Unite] = field(default_factory=dict)
    ingredients: dict[str, Ingredient] = field(default_factory=dict)
    regles: dict[str, Any] = field(default_factory=dict)
    # index de resolution : forme normalisee -> slug
    _unites_par_forme: dict[str, str] = field(default_factory=dict)
    _ingredients_par_forme: dict[str, str] = field(default_factory=dict)
    _par_food_key: dict[str, str] = field(default_factory=dict)
    # longueurs de formulation presentes, du plus long au plus court
    _longueurs: tuple[int, ...] = ()

    def unite(self, texte: str) -> Unite | None:
        slug = self._unites_par_forme.get(normaliser(texte))
        return self.unites.get(slug) if slug else None

    def ingredient_par_food_key(self, cle: str) -> Ingredient | None:
        slug = self._par_food_key.get(cle)
        return self.ingredients.get(slug) if slug else None

    def resoudre(self, libelle: str) -> Ingredient | None:
        """Rend l'ingredient dont une formulation correspond, la plus longue d'abord.

        « blanc de poulet » l'emporte donc sur « poulet », ce qui evite qu'un ingredient
        generique capte les variantes precises (contracts/vocabulaire.md).
        """
        forme = normaliser(libelle)
        exact = self._ingredients_par_forme.get(forme)
        if exact:
            return self.ingredients[exact]
        mots = forme.split()
        for taille in self._longueurs:
            if taille > len(mots):
                continue
            for debut in range(0, len(mots) - taille + 1):
                slug = self._ingredients_par_forme.get(" ".join(mots[debut:debut + taille]))
                if slug:
                    return self.ingredients[slug]
        return None


def _lire(chemin: Path) -> dict[str, Any]:
    if not chemin.exists():
        raise VocabulaireInvalide(f"fichier absent : {chemin}")
    try:
        return json.loads(chemin.read_text())
    except json.JSONDecodeError as e:
        raise VocabulaireInvalide(
            f"{chemin} : JSON invalide ligne {e.lineno} colonne {e.colno} ({e.msg})") from e


def _version(data: dict[str, Any], chemin: Path) -> None:
    v = data.get("version")
    if not isinstance(v, int):
        raise VocabulaireInvalide(f"{chemin} : champ 'version' entier absent")
    if v > VERSION_CONNUE:
        raise VocabulaireInvalide(
            f"{chemin} : version {v}, cet add-on connait la version {VERSION_CONNUE}")


def charger(dossier: str | os.PathLike[str] | None = None) -> Vocabulaire:
    """Charge et valide les trois fichiers. Leve VocabulaireInvalide au premier defaut."""
    base = Path(dossier or os.environ.get("COOK_MISSION_VOCABULAIRE")
                or Path(__file__).resolve().parent.parent / "vocabulaire")
    voc = Vocabulaire()

    # --- unites ---
    chemin = base / "unites.json"
    data = _lire(chemin)
    _version(data, chemin)
    formes_unites: dict[str, str] = {}
    for i, u in enumerate(data.get("unites", [])):
        ou = f"{chemin} : unites[{i}]"
        slug = u.get("slug")
        if not slug:
            raise VocabulaireInvalide(f"{ou} : 'slug' absent")
        if slug in voc.unites:
            raise VocabulaireInvalide(f"{ou} : slug '{slug}' deja defini")
        dimension = u.get("dimension")
        if dimension not in DIMENSIONS:
            raise VocabulaireInvalide(f"{ou} : dimension '{dimension}' hors de {list(DIMENSIONS)}")
        expression = u.get("expression_pint")
        if dimension in ("masse", "volume") and not expression:
            raise VocabulaireInvalide(
                f"{ou} : 'expression_pint' obligatoire pour la dimension '{dimension}'")
        if dimension == "denombrement" and expression:
            raise VocabulaireInvalide(
                f"{ou} : 'expression_pint' interdite pour un denombrement")
        abreviations = tuple(u.get("abreviations") or ())
        for forme in (slug, u.get("libelle", ""), *abreviations):
            if not forme:
                continue
            n = normaliser(forme)
            if n in formes_unites and formes_unites[n] != slug:
                raise VocabulaireInvalide(
                    f"{ou} : la forme '{forme}' est deja attribuee a l'unite '{formes_unites[n]}'")
            formes_unites[n] = slug
        voc.unites[slug] = Unite(slug, u.get("libelle") or slug, abreviations,
                                 dimension, expression)
    voc._unites_par_forme = formes_unites

    # --- ingredients ---
    chemin = base / "ingredients.json"
    data = _lire(chemin)
    _version(data, chemin)
    formes_ing: dict[str, str] = {}
    par_food_key: dict[str, str] = {}
    for i, ing in enumerate(data.get("ingredients", [])):
        ou = f"{chemin} : ingredients[{i}]"
        slug = ing.get("slug")
        if not slug:
            raise VocabulaireInvalide(f"{ou} : 'slug' absent")
        if slug in voc.ingredients:
            raise VocabulaireInvalide(f"{ou} : slug '{slug}' deja defini")
        categorie = ing.get("categorie")
        if categorie not in CATEGORIES:
            raise VocabulaireInvalide(f"{ou} : categorie '{categorie}' hors de {list(CATEGORIES)}")
        proteine = ing.get("proteine")
        if proteine is not None and proteine not in PROTEINES:
            raise VocabulaireInvalide(f"{ou} : proteine '{proteine}' hors de {list(PROTEINES)}")
        unite_achat = ing.get("unite_achat")
        if unite_achat and unite_achat not in voc.unites:
            raise VocabulaireInvalide(f"{ou} : unite_achat '{unite_achat}' absente de unites.json")
        pas_achat = ing.get("pas_achat")
        if pas_achat is not None and not unite_achat:
            raise VocabulaireInvalide(f"{ou} : 'pas_achat' exige 'unite_achat'")
        formulations = tuple(ing.get("formulations") or ())
        if not formulations:
            raise VocabulaireInvalide(f"{ou} : 'formulations' vide")
        for forme in formulations:
            n = normaliser(forme)
            if n in formes_ing and formes_ing[n] != slug:
                raise VocabulaireInvalide(
                    f"{ou} : la formulation '{forme}' est deja attribuee"
                    f" a l'ingredient '{formes_ing[n]}'")
            formes_ing[n] = slug
        cle = ing.get("cookeo_food_key")
        if cle:
            if cle in par_food_key and par_food_key[cle] != slug:
                raise VocabulaireInvalide(
                    f"{ou} : cookeo_food_key '{cle}' deja attribuee"
                    f" a l'ingredient '{par_food_key[cle]}'")
            par_food_key[cle] = slug
        voc.ingredients[slug] = Ingredient(
            slug, ing.get("libelle") or slug, formulations, categorie, proteine,
            ing.get("rayon"), unite_achat,
            float(pas_achat) if pas_achat is not None else None, cle)
    voc._ingredients_par_forme = formes_ing
    voc._par_food_key = par_food_key
    voc._longueurs = tuple(sorted({len(f.split()) for f in formes_ing}, reverse=True))

    # --- regles de tags ---
    chemin = base / "regles_tags.json"
    data = _lire(chemin)
    _version(data, chemin)
    appareils = data.get("appareil") or []
    if not appareils:
        raise VocabulaireInvalide(f"{chemin} : 'appareil' vide, aucun tag ne pourrait etre deduit")
    priorites: set[int] = set()
    for i, regle in enumerate(appareils):
        ou = f"{chemin} : appareil[{i}]"
        if not regle.get("slug"):
            raise VocabulaireInvalide(f"{ou} : 'slug' absent")
        if not regle.get("mots_cles"):
            raise VocabulaireInvalide(f"{ou} : 'mots_cles' vide")
        p = regle.get("priorite")
        if not isinstance(p, int):
            raise VocabulaireInvalide(f"{ou} : 'priorite' entiere absente")
        if p in priorites:
            raise VocabulaireInvalide(f"{ou} : priorite {p} deja utilisee")
        priorites.add(p)
    confiance = data.get("confiance") or {}
    for champ in ("titre", "etapes", "plancher"):
        if not isinstance(confiance.get(champ), (int, float)):
            raise VocabulaireInvalide(f"{chemin} : confiance['{champ}'] absente ou non numerique")
    for slug_feculent in (r.get("slug") for r in data.get("feculent") or []):
        if not slug_feculent:
            raise VocabulaireInvalide(f"{chemin} : une regle 'feculent' sans 'slug'")
    for regle in data.get("feculent") or []:
        for slug_ing in regle.get("ingredients") or []:
            if slug_ing not in voc.ingredients:
                raise VocabulaireInvalide(
                    f"{chemin} : feculent '{regle.get('slug')}' reference"
                    f" l'ingredient inconnu '{slug_ing}'")
    voc.regles = data

    _log.info(
        "Vocabulaire charge : %d unites, %d ingredients, %d formulations, %d regles d'appareil",
        len(voc.unites), len(voc.ingredients), len(formes_ing), len(appareils))
    return voc
