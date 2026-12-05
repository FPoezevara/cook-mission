"""Vocabulaire d'ingredients, table d'unites et resolution d'une formulation.

Le chargement est bloquant par conception : un vocabulaire incoherent produirait des listes de
courses fausses sans que cela se voie. Toute erreur porte le chemin exact du defaut.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .journal import logger

_log = logger("ingredients")

DIMENSIONS = ("masse", "volume", "denombrement")
CATEGORIES = ("viande", "poisson", "legume", "fruit", "feculent", "produit_laitier",
              "epicerie", "aromate", "boisson", "autre")
PROTEINES = ("volaille", "viande_rouge", "porc", "poisson", "fruits_de_mer", "oeuf", "vegetal")

#: Categories dont les ingredients sont du garde-manger par defaut : on les a deja, donc on ne les
#: fait pas acheter (1.1 des decisions du 5 decembre). Un ingredient peut porter `garde_manger` et
#: contredire sa categorie : le basilic frais est un aromate qu'il faut acheter, le tofu une
#: epicerie qui porte le repas.
CATEGORIES_GARDE_MANGER = ("epicerie", "aromate")
TYPES_PLAT = ("plat", "entree", "accompagnement", "dessert", "boisson")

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
    # Les ligatures ne sont pas decomposees par NFD : sans cela « Œuf » et « Bœuf », soit le
    # deuxieme aliment le plus frequent du catalogue, ne correspondraient jamais a « oeuf ».
    sans_accent = sans_accent.replace("œ", "oe").replace("æ", "ae")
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
    #: Plusieurs cles peuvent designer le meme ingredient : le catalogue contient de vrais
    #: doublons, « Mais » y figure deux fois avec deux cles distinctes.
    cookeo_food_keys: tuple[str, ...]
    #: Vrai si on l'a deja dans le placard : la ligne n'est pas publiee dans la liste de courses,
    #: elle est proposee a part avec son besoin reel.
    garde_manger: bool = False


@dataclass
class Vocabulaire:
    unites: dict[str, Unite] = field(default_factory=dict)
    ingredients: dict[str, Ingredient] = field(default_factory=dict)
    regles: dict[str, Any] = field(default_factory=dict)
    # index de resolution : forme normalisee -> slug
    _unites_par_forme: dict[str, str] = field(default_factory=dict)
    _ingredients_par_forme: dict[str, str] = field(default_factory=dict)
    _par_food_key: dict[str, str] = field(default_factory=dict)
    #: (libelle de categorie, type_plat), du libelle le plus long au plus court.
    _types_plat: tuple[tuple[str, str], ...] = ()
    # longueurs de formulation presentes, du plus long au plus court
    _longueurs: tuple[int, ...] = ()

    def unite(self, texte: str) -> Unite | None:
        slug = self._unites_par_forme.get(normaliser(texte))
        return self.unites.get(slug) if slug else None

    def ingredient_par_food_key(self, cle: str) -> Ingredient | None:
        slug = self._par_food_key.get(cle)
        return self.ingredients.get(slug) if slug else None

    def type_plat_declare(self, libelle: str) -> str | None:
        """Type declare pour ce libelle exact, sans recherche par sous-chaine.

        Sert au classement d'une categorie : savoir si le libelle est deja pris, et par quoi.
        """
        return dict(self._types_plat).get(normaliser(str(libelle)))

    def types_plat_declares(self) -> dict[str, str]:
        """Table complete libelle normalise vers type de plat."""
        return dict(self._types_plat)

    def type_plat(self, categorie: Any) -> str | None:
        """Libelle de categorie d'une source web vers `Recette.type_plat`.

        Les libelles sont essayes du plus long au plus court, l'ordre de declaration des types
        tranchant a longueur egale : « plat principal » passe avant « plat », et « plat de
        legumes » avant « legume ». Un libelle inconnu rend None, ce qui laisse la recette hors
        generation et sa categorie brute en consolidation (FR-016b).
        """
        if not categorie:
            return None
        if isinstance(categorie, (list, tuple)):
            for element in categorie:
                trouve = self.type_plat(element)
                if trouve:
                    return trouve
            return None
        forme = normaliser(str(categorie))
        if not forme:
            return None
        for libelle, type_plat in self._types_plat:
            if libelle in forme:
                return type_plat
        return None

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


#: Fichiers du vocabulaire, dans l'ordre ou ils sont valides.
FICHIERS = ("unites.json", "ingredients.json", "regles_tags.json")


def _fusionner_liste(base: list[dict[str, Any]], local: list[dict[str, Any]],
                     cle: str) -> tuple[list[dict[str, Any]], int]:
    """Ajoute les entrees de `base` absentes de `local`. Une entree locale n'est jamais ecrasee."""
    connus = {entree.get(cle) for entree in local}
    ajoutees = [entree for entree in base if entree.get(cle) not in connus]
    return local + ajoutees, len(ajoutees)


def _fusionner_regles(base: dict[str, Any], local: dict[str, Any]) -> int:
    """Ajoute les libelles et mots-cles livres qui manquent au fichier local.

    Les familles de regles sont des listes de libelles ou d'objets ; seules les chaines sont
    fusionnees, un objet local etant une decision a ne pas toucher. Un libelle de `types_plat`
    deja attribue localement a un autre type est laisse ou il est : le conflit appartient a
    Francis, et le chargement le refuserait de toute facon.
    """
    ajoutees = 0
    attribues = {normaliser(str(libelle)): type_plat
                 for type_plat, libelles in (local.get("types_plat") or {}).items()
                 if not type_plat.startswith("_") and isinstance(libelles, list)
                 for libelle in libelles if isinstance(libelle, str)}
    for famille, valeurs in base.items():
        if famille.startswith("_") or famille == "version":
            continue
        if famille == "types_plat" and isinstance(valeurs, dict):
            table = local.setdefault("types_plat", {})
            for type_plat, libelles in valeurs.items():
                if type_plat.startswith("_") or not isinstance(libelles, list):
                    table.setdefault(type_plat, libelles)
                    continue
                cible = table.setdefault(type_plat, [])
                for libelle in libelles:
                    forme = normaliser(str(libelle))
                    if forme in attribues:
                        continue
                    cible.append(libelle)
                    attribues[forme] = type_plat
                    ajoutees += 1
            continue
        if isinstance(valeurs, list) and all(isinstance(v, str) for v in valeurs):
            cible = local.setdefault(famille, [])
            manquants = [v for v in valeurs if v not in cible]
            cible.extend(manquants)
            ajoutees += len(manquants)
        else:
            local.setdefault(famille, valeurs)
    return ajoutees


def synchroniser(base: str | os.PathLike[str], local: str | os.PathLike[str]) -> dict[str, int]:
    """Verse dans le vocabulaire local les entrees livrees avec l'image qui lui manquent.

    L'add-on ecrit ses nouvelles entrees dans le vocabulaire : celui-ci doit donc vivre sur un
    volume persistant, et non dans l'image, qui est reconstruite a chaque mise a jour. La
    contrepartie est que les entrees livrees avec une nouvelle version n'arriveraient jamais sur
    une instance deja installee. Cette fonction resout les deux : un fichier absent est copie en
    entier, un fichier present recoit les entrees livrees qu'il n'a pas, et aucune entree locale
    n'est jamais ecrasee.
    """
    chemin_base, chemin_local = Path(base), Path(local)
    chemin_local.mkdir(parents=True, exist_ok=True)
    bilan: dict[str, int] = {}
    for nom in FICHIERS:
        source, cible = chemin_base / nom, chemin_local / nom
        if not source.exists():
            continue
        if not cible.exists():
            cible.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
            bilan[nom] = -1
            _log.info("Vocabulaire local initialise depuis l'image : %s", nom)
            continue
        livre = json.loads(source.read_text(encoding="utf-8"))
        garde = json.loads(cible.read_text(encoding="utf-8"))
        if nom == "regles_tags.json":
            ajoutees = _fusionner_regles(livre, garde)
        else:
            racine = "unites" if nom == "unites.json" else "ingredients"
            garde[racine], ajoutees = _fusionner_liste(
                livre.get(racine) or [], garde.get(racine) or [], "slug")
        bilan[nom] = ajoutees
        if ajoutees:
            garde.setdefault("version", livre.get("version", VERSION_CONNUE))
            cible.write_text(json.dumps(garde, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
            _log.info("Vocabulaire local complete depuis l'image : %s, %d entrees",
                      nom, ajoutees)
    return bilan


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
        garde_manger = ing.get("garde_manger")
        if garde_manger is not None and not isinstance(garde_manger, bool):
            raise VocabulaireInvalide(f"{ou} : 'garde_manger' doit etre un booleen")
        if garde_manger is None:
            garde_manger = categorie in CATEGORIES_GARDE_MANGER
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
        cles = ing.get("cookeo_food_keys")
        if cles is None:
            cle_unique = ing.get("cookeo_food_key")
            cles = [cle_unique] if cle_unique else []
        if isinstance(cles, str):
            cles = [cles]
        cles = tuple(c for c in cles if c)
        for cle in cles:
            if cle in par_food_key and par_food_key[cle] != slug:
                raise VocabulaireInvalide(
                    f"{ou} : cookeo_food_key '{cle}' deja attribuee"
                    f" a l'ingredient '{par_food_key[cle]}'")
            par_food_key[cle] = slug
        voc.ingredients[slug] = Ingredient(
            slug, ing.get("libelle") or slug, formulations, categorie, proteine,
            ing.get("rayon"), unite_achat,
            float(pas_achat) if pas_achat is not None else None, cles, bool(garde_manger))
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
    priorite = data.get("proteine_priorite") or []
    if not priorite:
        raise VocabulaireInvalide(
            f"{chemin} : 'proteine_priorite' absente, l'ordre de dominance serait implicite")
    inconnues = [x for x in priorite if x not in PROTEINES]
    if inconnues:
        raise VocabulaireInvalide(
            f"{chemin} : proteine_priorite contient des valeurs hors enum : {inconnues}")
    manquantes = [x for x in PROTEINES if x not in priorite]
    if manquantes:
        raise VocabulaireInvalide(
            f"{chemin} : proteine_priorite n'ordonne pas {manquantes}")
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
    voc._types_plat = _charger_types_plat(data.get("types_plat") or {}, chemin)
    voc.regles = data

    _log.info(
        "Vocabulaire charge : %d unites, %d ingredients, %d formulations, %d regles d'appareil,"
        " %d libelles de categorie",
        len(voc.unites), len(voc.ingredients), len(formes_ing), len(appareils),
        len(voc._types_plat))
    return voc


def _charger_types_plat(brut: dict[str, Any], chemin: Path) -> tuple[tuple[str, str], ...]:
    """Valide la table des categories et la rend triee, du libelle le plus long au plus court.

    Deux defauts sont bloquants parce qu'ils rendraient le classement imprevisible : un type hors
    enumeration, et un libelle declare pour deux types. Le tri par longueur decroissante, a
    priorite de declaration egale, est ce qui rend la resolution deterministe : la regle se lit
    dans le fichier, elle ne depend pas de l'ordre d'iteration d'un dictionnaire.
    """
    paires: list[tuple[int, str, str]] = []
    vus: dict[str, str] = {}
    for rang, (type_plat, libelles) in enumerate(brut.items()):
        if type_plat.startswith("_"):
            continue
        if type_plat not in TYPES_PLAT:
            raise VocabulaireInvalide(
                f"{chemin} : types_plat['{type_plat}'] hors de {list(TYPES_PLAT)}")
        if not libelles:
            raise VocabulaireInvalide(f"{chemin} : types_plat['{type_plat}'] est vide")
        for libelle in libelles:
            forme = normaliser(str(libelle))
            if not forme:
                raise VocabulaireInvalide(
                    f"{chemin} : types_plat['{type_plat}'] a un libelle vide")
            if forme in vus:
                raise VocabulaireInvalide(
                    f"{chemin} : libelle '{forme}' declare pour '{vus[forme]}' et '{type_plat}'")
            vus[forme] = type_plat
            paires.append((rang, forme, type_plat))
    paires.sort(key=lambda p: (-len(p[1]), p[0], p[1]))
    return tuple((forme, type_plat) for _, forme, type_plat in paires)


# ---------------------------------------------------------------------------------------------
# Analyseur de lignes d'ingredients
#
# Patron dominant des sources francophones : [quantite] [unite] [de|d'] [libelle]. Le parseur ne
# devine jamais : une ligne qu'il ne reconnait pas rend un ingredient nul, ce qui place la recette
# en consolidation (research.md R3, data-model.md section 2).
# ---------------------------------------------------------------------------------------------

FRACTIONS = {
    "\u00bd": 0.5, "\u2153": 1 / 3, "\u2154": 2 / 3, "\u00bc": 0.25, "\u00be": 0.75,
    "\u2155": 0.2, "\u2156": 0.4, "\u2157": 0.6, "\u2158": 0.8, "\u2159": 1 / 6,
    "\u215a": 5 / 6, "\u215b": 0.125, "\u215c": 0.375, "\u215d": 0.625, "\u215e": 0.875,
}

NOMBRES_EN_MOTS = {
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
    "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "quinze": 15, "vingt": 20,
    "demi": 0.5, "demie": 0.5, "quart": 0.25,
}

MARQUEURS_FACULTATIF = (
    "facultatif", "facultative", "optionnel", "optionnelle", "pour servir", "au gout",
    "selon le gout", "selon les gouts", "selon vos gouts", "si vous aimez", "a volonte",
    "pour decorer", "pour la decoration", "pour la deco", "en accompagnement", "si besoin",
)

ARTICLES = ("de la ", "de l'", "d'", "du ", "des ", "de ", "a la ", "au ", "aux ")

#: Lignes qui ne designent rien a acheter : materiel de cuisine, ou en-tete de section. Les
#: traiter comme facultatives evite qu'une feuille de papier sulfurise bloque une recette entiere.
NON_ALIMENTS = (
    "papier sulfurise", "papier cuisson", "papier aluminium", "papier film", "film alimentaire",
    "ficelle", "pic en bois", "pics en bois", "cure-dent", "cure dent", "moule a", "ramequin",
    "feuille de papier", "sachet de cuisson", "brochette",
)


def est_non_aliment(texte: str) -> bool:
    """Vrai pour le materiel de cuisine et les en-tetes de section, par exemple « Sauce : »."""
    nom = normaliser(texte)
    if nom.endswith(":"):
        return True
    return any(marqueur in nom for marqueur in NON_ALIMENTS)

_FRACTIONS_CLASSE = "".join(FRACTIONS)
_NOMBRE = r"\d+(?:[.,]\d+)?"
_RE_INTERVALLE = re.compile(rf"^({_NOMBRE})\s*(?:a|-|\u2013)\s*({_NOMBRE})\b")
_RE_MIXTE = re.compile(rf"^(\d+)\s*([{_FRACTIONS_CLASSE}])")
_RE_FRACTION_ASCII = re.compile(r"^(\d+)\s*/\s*(\d+)\b")
_RE_FRACTION_SEULE = re.compile(rf"^([{_FRACTIONS_CLASSE}])")
_RE_SIMPLE = re.compile(rf"^({_NOMBRE})")
_RE_COLLE = re.compile(r"(\d)\s*([a-z])")
_RE_PARENTHESE = re.compile(r"\(([^)]*)\)")
# Une virgule entre deux chiffres est un separateur decimal francais, pas de la ponctuation :
# « 0,5 l de lait » ne doit pas devenir « 0 5 l de lait ».
_RE_VIRGULE_TEXTE = re.compile(r"(?<!\d),|,(?!\d)")

LONGUEUR_MAX_UNITE = 4


#: Codes d'echec du contrat de consolidation (contracts/consolidation.md). Ils disent ou regarder
#: sans presumer de la correction, et separent un defaut de vocabulaire d'un defaut de structure :
#: c'est cette distinction qui rend un lot actionnable.
ECHECS = ("unite_inconnue", "ingredient_inconnu", "quantite_illisible", "structure_non_reconnue")


@dataclass(frozen=True)
class LigneAnalysee:
    """Resultat de l'analyse d'une ligne. `texte_source` est la ligne d'origine, intacte."""

    texte_source: str
    quantite: float | None
    quantite_max: float | None
    unite: str | None
    ingredient_id: str | None
    facultatif: bool
    grammes: float | None = None
    analyse_par: str = "regles"
    echec: str | None = None

    @property
    def resolue(self) -> bool:
        return self.ingredient_id is not None


def _nombre(texte: str) -> float:
    return float(texte.replace(",", "."))


def _lire_quantite(t: str) -> tuple[float | None, float | None, str]:
    """Extrait la quantite en tete. Rend (quantite, quantite_max, reste)."""
    m = _RE_INTERVALLE.match(t)
    if m:
        mini, maxi = _nombre(m.group(1)), _nombre(m.group(2))
        if maxi > mini:
            return mini, maxi, t[m.end():].strip()
    m = _RE_MIXTE.match(t)
    if m:
        return int(m.group(1)) + FRACTIONS[m.group(2)], None, t[m.end():].strip()
    m = _RE_FRACTION_ASCII.match(t)
    if m and int(m.group(2)):
        return int(m.group(1)) / int(m.group(2)), None, t[m.end():].strip()
    m = _RE_FRACTION_SEULE.match(t)
    if m:
        return FRACTIONS[m.group(1)], None, t[m.end():].strip()
    m = _RE_SIMPLE.match(t)
    if m:
        return _nombre(m.group(1)), None, t[m.end():].strip()
    premier = t.split(" ", 1)[0] if t else ""
    if premier in NOMBRES_EN_MOTS:
        return NOMBRES_EN_MOTS[premier], None, t[len(premier):].strip()
    return None, None, t


def _lire_unite(t: str, voc: Vocabulaire) -> tuple[str | None, str]:
    """Cherche une unite en tete, puis apres un mot saute (« 1 beau bouquet de ... »)."""
    mots = t.split()
    for saut in (0, 1):
        if len(mots) <= saut:
            break
        for taille in range(min(LONGUEUR_MAX_UNITE, len(mots) - saut), 0, -1):
            candidat = " ".join(mots[saut:saut + taille])
            unite = voc.unite(candidat)
            if unite is not None:
                return unite.slug, " ".join(mots[saut + taille:])
    return None, t


def _retirer_article(t: str) -> str:
    for article in ARTICLES:
        if t.startswith(article):
            return t[len(article):].strip()
    return t


def analyser(texte: str, voc: Vocabulaire) -> LigneAnalysee:
    """Analyse une ligne d'ingredient par regles. Ne leve jamais : un echec rend des champs nuls."""
    t = normaliser(texte)
    facultatif = (any(marqueur in t for marqueur in MARQUEURS_FACULTATIF)
                  or est_non_aliment(texte))

    # Les parentheses sont mises de cote : « 1 boite (400 g) de tomates » vaut 400 g a l'achat.
    parentheses = _RE_PARENTHESE.findall(t)
    t = _RE_PARENTHESE.sub(" ", t)
    for marqueur in MARQUEURS_FACULTATIF:
        t = t.replace(marqueur, " ")
    t = _RE_COLLE.sub(r"\1 \2", t)
    t = " ".join(_RE_VIRGULE_TEXTE.sub(" ", t).replace(";", " ").split()).strip(" .-")

    quantite, quantite_max, reste = _lire_quantite(t)
    unite, apres_unite = _lire_unite(reste, voc)
    libelle = _retirer_article(apres_unite)
    ingredient = voc.resoudre(libelle) if libelle else None

    # Repli : le mot pris pour une unite peut faire partie du nom de l'ingredient. « 1 bouillon
    # cube » n'est pas un cube de bouillon, c'est un bouillon cube, et `_lire_unite` saute un mot
    # pour attraper « 1 beau bouquet de persil ». On ne retient l'unite que si ce qui reste
    # designe un ingredient connu ; sinon on relit la ligne sans unite.
    if ingredient is None and unite is not None:
        sans_unite = _retirer_article(reste)
        repli = voc.resoudre(sans_unite) if sans_unite else None
        if repli is not None:
            unite, libelle, ingredient = None, sans_unite, repli

    # Une quantite de conditionnement cede la place a un poids explicite entre parentheses.
    if parentheses and (unite is None or voc.unites[unite].dimension == "denombrement"):
        for contenu in parentheses:
            q, _, suite = _lire_quantite(_RE_COLLE.sub(r"\1 \2", contenu.strip()))
            u, _ = _lire_unite(suite, voc)
            if q is not None and u is not None and voc.unites[u].dimension != "denombrement":
                quantite, quantite_max, unite = q, None, u
                break

    return LigneAnalysee(
        texte_source=texte,
        quantite=quantite,
        quantite_max=quantite_max,
        unite=unite,
        ingredient_id=ingredient.slug if ingredient else None,
        facultatif=facultatif,
        echec=None if ingredient else _diagnostiquer(t, libelle, quantite, unite),
    )


def _diagnostiquer(nettoye: str, libelle: str, quantite: float | None,
                   unite: str | None) -> str:
    """Classe l'echec selon les codes du contrat de consolidation.

    L'heuristique de `unite_inconnue` : un libelle de la forme « <mot> de <reste> » resté non resolu
    signale que le premier mot etait probablement une unite que le vocabulaire ignore, par exemple
    « 2 verrines de mousse ». Sans ce depart, une passe de consolidation ne saurait pas s'il faut
    ajouter une unite ou un ingredient.
    """
    if not nettoye:
        return "structure_non_reconnue"
    if not libelle:
        return "structure_non_reconnue"
    mots = libelle.split()
    if unite is None and quantite is not None and len(mots) >= 3 and mots[1] in ("de", "des", "du"):
        return "unite_inconnue"
    if quantite is None and unite is None and len(mots) == 1:
        return "ingredient_inconnu"
    return "ingredient_inconnu"


def depuis_source(texte_source: str, voc: Vocabulaire, quantite: float | None = None,
                  unite_brute: str | None = None, grammes: float | None = None,
                  cookeo_food_key: str | None = None,
                  food_nom: str | None = None) -> LigneAnalysee:
    """Construit une ligne a partir de donnees deja structurees par la source.

    Aucune analyse de texte : la quantite et le poids viennent de la source. La resolution de
    l'ingredient essaie d'abord la cle stable du catalogue, puis le libelle canonique, et ne
    retombe jamais sur le texte libre, qui porte des qualificatifs de preparation.
    """
    if not cookeo_food_key and not food_nom:
        # La source n'a pas tague cette ligne : 243 lignes du catalogue Cookeo sont dans ce cas,
        # et une partie designe de vrais ingredients (« 80 g de pepites de chocolat »). On
        # retombe alors sur l'analyseur par regles, qui est fait pour le texte libre.
        return analyser(texte_source, voc)

    ingredient = None
    if cookeo_food_key:
        ingredient = voc.ingredient_par_food_key(cookeo_food_key)
    if ingredient is None and food_nom:
        ingredient = voc.resoudre(food_nom)

    unite = voc.unite(unite_brute) if unite_brute else None
    echec = None
    if ingredient is None:
        echec = "ingredient_inconnu"

    return LigneAnalysee(
        texte_source=texte_source,
        quantite=quantite,
        quantite_max=None,
        unite=unite.slug if unite else None,
        ingredient_id=ingredient.slug if ingredient else None,
        facultatif=(any(m in normaliser(texte_source) for m in MARQUEURS_FACULTATIF)
                    or est_non_aliment(texte_source)),
        grammes=grammes,
        analyse_par="source",
        echec=echec,
    )
