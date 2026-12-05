"""Liste de courses : agregation, conversion d'unites, mise a l'echelle, publication.

Trois regles de conversion, qui viennent de R4 et qu'on ne contourne pas : on convertit a
l'interieur d'une famille dimensionnelle, on refuse de convertir entre familles, et on ne convertit
jamais un denombrement. Convertir un volume en masse exigerait une densite par ingredient, donnee
que le projet n'a pas ; et personne ne sait combien pese une pincee.

L'ordre des operations est lui aussi une regle : diviser par le rendement de la recette, multiplier
par les convives et la marge, **puis** arrondir. Arrondir plus tot reviendrait a arrondir un nombre
intermediaire qui ne designe rien.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from .ingredients import Vocabulaire
from .journal import logger

_log = logger("courses")

#: Unite de reference par famille dimensionnelle. Les grammes et les millilitres sont les unites
#: dans lesquelles on achete, et celles dans lesquelles les expressions pint du vocabulaire sont
#: ecrites.
UNITE_REFERENCE = {"masse": "gramme", "volume": "millilitre"}

MARGE_MIN, MARGE_MAX = 1.0, 2.0

#: Precision de sortie, pour ne pas afficher 316,66666 g.
DECIMALES = 2


@dataclass(frozen=True)
class Apport:
    """Ce qu'une recette de la serie apporte a la liste, avec son echelle propre.

    `parts` est le rendement de la recette et `convives` le nombre de personnes servies : les deux
    sont portes par l'apport, parce que deux recettes d'une meme serie n'ont pas le meme rendement.
    """

    ingredient_id: str
    quantite: float | None = None
    unite: str | None = None
    #: Poids normalise fourni par la source (catalogue Cookeo). Prime sur quantite/unite (§2).
    grammes: float | None = None
    facultatif: int = 0
    parts: int = 4
    convives: int = 4
    marge: float = 1.0

    @property
    def echelle(self) -> float:
        return self.convives / self.parts * self.marge


@dataclass
class LigneCourses:
    """Une ligne de la liste, prete a ecrire en base et a publier."""

    ingredient_id: str
    unite: str | None
    quantite: float
    quantite_brute: float
    facultatif: int = 0
    libelle: str = ""
    rayon: str | None = None
    publiee: int = 0
    #: Ingredients dont cette ligne agrege les apports, pour la tracabilite.
    apports: int = 1
    #: Ligne de garde-manger : hors publication, et quantite non arrondie au conditionnement.
    garde_manger: int = 0

    def en_dict(self) -> dict[str, Any]:
        return {"ingredient_id": self.ingredient_id, "unite": self.unite,
                "quantite": self.quantite, "quantite_brute": self.quantite_brute,
                "facultatif": self.facultatif, "libelle": self.libelle, "rayon": self.rayon,
                "publiee": self.publiee, "apports": self.apports,
                "garde_manger": self.garde_manger}


class _Registre:
    """Enveloppe paresseuse autour de pint : l'import coute, et tout le code n'en a pas besoin."""

    def __init__(self) -> None:
        self._ur: Any = None

    def quantite(self, valeur: float, expression: str) -> Any:
        if self._ur is None:
            import pint

            self._ur = pint.UnitRegistry()
        # `parse_expression` et non `Quantity(valeur, unite)` : les expressions du vocabulaire
        # portent un facteur d'echelle (« 15 * milliliter » pour une cuillere a soupe), que pint
        # refuse dans une expression d'unite mais accepte dans une expression de quantite.
        return valeur * self._ur.parse_expression(expression)


_registre = _Registre()


def _cle(apport: Apport, voc: Vocabulaire) -> tuple[str, str | None] | None:
    """Cle d'agregation : (ingredient, unite de regroupement). None si l'apport est inexploitable.

    Deux apports ne se somment que sous la meme cle. Une dimension convertible est ramenee a son
    unite de reference, un denombrement garde la sienne, et l'absence d'unite est une cle a part.
    """
    if apport.grammes is not None:
        return apport.ingredient_id, UNITE_REFERENCE["masse"]
    if apport.unite is None:
        return apport.ingredient_id, None
    unite = voc.unites.get(apport.unite)
    if unite is None:
        _log.warning("Unite inconnue '%s' sur '%s', apport ignore",
                     apport.unite, apport.ingredient_id)
        return None
    if unite.dimension in UNITE_REFERENCE and unite.expression_pint:
        return apport.ingredient_id, UNITE_REFERENCE[unite.dimension]
    return apport.ingredient_id, unite.slug


def _valeur_dans_la_reference(apport: Apport, voc: Vocabulaire,
                              unite_cible: str | None) -> float:
    """Quantite de l'apport exprimee dans l'unite de regroupement."""
    if apport.grammes is not None:
        return float(apport.grammes)
    quantite = 1.0 if apport.quantite is None else float(apport.quantite)
    if apport.unite is None or apport.unite == unite_cible:
        return quantite
    unite = voc.unites[apport.unite]
    cible = voc.unites[unite_cible] if unite_cible else None
    if cible is None or not unite.expression_pint or not cible.expression_pint:
        return quantite
    mesure = _registre.quantite(quantite, unite.expression_pint)
    reference = _registre.quantite(1.0, cible.expression_pint)
    return float((mesure / reference).to("dimensionless").magnitude)


def _arrondir(quantite: float, unite: str | None, ingredient: Any,
              voc: Vocabulaire, achat: bool = True) -> float:
    """Arrondit a une quantite achetable (FR-030).

    Le pas d'achat n'est applique que si l'unite de la ligne est bien celle dans laquelle on
    achete : arrondir des grammes d'ail a la gousse n'aurait aucun sens. Un denombrement est
    toujours arrondi a l'entier superieur, parce qu'on n'achete pas 1,5 oignon.

    `achat=False` sert les lignes de garde-manger : elles annoncent le besoin reel et non un
    conditionnement, puisqu'elles ne commandent aucun achat. L'entier superieur reste applique aux
    denombrements, « 1,5 bouillon cube » ne voulant rien dire non plus.
    """
    if quantite <= 0:
        return 0.0
    pas = ingredient.pas_achat
    if achat and pas and ingredient.unite_achat == unite:
        return round(math.ceil(quantite / pas) * pas, DECIMALES)
    if unite is None or voc.unites[unite].dimension == "denombrement":
        return float(math.ceil(quantite))
    return round(quantite, DECIMALES)


def agreger(apports: Iterable[Apport], voc: Vocabulaire) -> list[LigneCourses]:
    """Agrege les apports d'une serie en lignes de courses, triees par rayon puis libelle.

    Les lignes facultatives restent dans la liste et portent leur drapeau : elles sont signalees
    plutot que comptees (data-model.md §2). Un ingredient apporte a la fois comme requis et comme
    facultatif est requis : une seule recette qui en a besoin suffit.
    """
    groupes: dict[tuple[str, str | None], LigneCourses] = {}
    for apport in apports:
        if not MARGE_MIN <= apport.marge <= MARGE_MAX:
            raise ValueError(
                f"marge de restes hors bornes : {apport.marge} (attendu {MARGE_MIN} a {MARGE_MAX})")
        if not apport.parts or apport.parts <= 0:
            raise ValueError(f"rendement invalide pour '{apport.ingredient_id}' : {apport.parts}")
        ingredient = voc.ingredients.get(apport.ingredient_id)
        if ingredient is None:
            _log.warning("Ingredient '%s' inconnu du vocabulaire, apport ignore",
                         apport.ingredient_id)
            continue
        cle = _cle(apport, voc)
        if cle is None:
            continue
        brute = _valeur_dans_la_reference(apport, voc, cle[1])
        mise_a_l_echelle = brute * apport.echelle
        ligne = groupes.get(cle)
        if ligne is None:
            groupes[cle] = LigneCourses(
                ingredient_id=cle[0], unite=cle[1], quantite=mise_a_l_echelle,
                quantite_brute=brute, facultatif=apport.facultatif,
                libelle=ingredient.libelle, rayon=ingredient.rayon,
                garde_manger=int(ingredient.garde_manger))
        else:
            ligne.quantite += mise_a_l_echelle
            ligne.quantite_brute += brute
            ligne.facultatif = min(ligne.facultatif, apport.facultatif)
            ligne.apports += 1

    lignes = []
    for (ingredient_id, unite), ligne in groupes.items():
        ingredient = voc.ingredients[ingredient_id]
        ligne.quantite = _arrondir(ligne.quantite, unite, ingredient, voc,
                                   achat=not ligne.garde_manger)
        ligne.quantite_brute = round(ligne.quantite_brute, DECIMALES)
        lignes.append(ligne)
    return trier(lignes)


def trier(lignes: Sequence[LigneCourses]) -> list[LigneCourses]:
    """Ordre de parcours en magasin : rayon, puis libelle. Un rayon absent passe en fin."""
    return sorted(lignes, key=lambda ligne: (ligne.rayon is None, ligne.rayon or "",
                                             ligne.libelle, ligne.unite or ""))


def partager(lignes: Sequence[LigneCourses]) -> tuple[list[LigneCourses], list[LigneCourses]]:
    """Separe ce qui se publie de ce qui attend un geste.

    Decision 1.1 du 5 decembre : le garde-manger ne part pas dans la liste. Il reste visible dans
    l'ecran, avec son besoin reel, et c'est un bouton par ligne qui le fait basculer en achat.
    """
    a_publier = [ligne for ligne in lignes if not ligne.garde_manger]
    reserve = [ligne for ligne in lignes if ligne.garde_manger]
    return a_publier, reserve


def pour_achat(ligne: LigneCourses, voc: Vocabulaire) -> LigneCourses:
    """Copie d'une ligne de garde-manger, arrondie au conditionnement du magasin.

    L'arrondi n'est applique qu'ici : une ligne de garde-manger affiche un besoin, mais celui qui
    clique « ajouter » n'en a plus, donc il achete un conditionnement.
    """
    ingredient = voc.ingredients.get(ligne.ingredient_id)
    if ingredient is None:
        return ligne
    return replace(ligne, quantite=_arrondir(ligne.quantite, ligne.unite, ingredient, voc))


# ---------------------------------------------------------------------------
# Publication vers l'entite todo de Home Assistant (T065, FR-031, FR-032)
# ---------------------------------------------------------------------------

#: Etats d'un element de liste todo dans Home Assistant.
NON_COCHE = "needs_action"


@dataclass
class ResultatPublication:
    """Ce que la publication a reellement fait, ligne par ligne."""

    publiees: int = 0
    deja_presentes: int = 0
    echecs: list[dict[str, Any]] = field(default_factory=list)

    def en_dict(self) -> dict[str, Any]:
        return {"publiees": self.publiees, "deja_presentes": self.deja_presentes,
                "echecs": list(self.echecs)}


def _pluriel(libelle: str, quantite: float) -> str:
    if quantite <= 1 or libelle.endswith("s"):
        return libelle
    return libelle + "s"


def texte_item(ligne: LigneCourses, voc: Vocabulaire) -> str:
    """Libelle d'un element de la liste de courses, tel qu'il s'affiche dans Home Assistant.

    Les masses et les volumes prennent l'abreviation, qui est l'usage d'une liste de courses
    (« 750 g » et non « 750 grammes ») ; les denombrements prennent le libelle accorde. Une ligne
    sans quantite utile n'affiche que son nom : « Sel », et non « Sel 1 ».
    """
    nom = ligne.libelle or ligne.ingredient_id
    nom = nom[:1].upper() + nom[1:]
    morceaux = [nom]
    quantite = ligne.quantite
    entier = int(quantite) if float(quantite).is_integer() else None
    valeur = str(entier) if entier is not None else f"{quantite:.2f}".rstrip("0").rstrip(".")

    unite = voc.unites.get(ligne.unite) if ligne.unite else None
    if unite is not None and unite.dimension in UNITE_REFERENCE:
        morceaux.append(f"{valeur} {unite.abreviations[0] if unite.abreviations else unite.slug}")
    elif unite is not None:
        morceaux.append(f"{valeur} {_pluriel(unite.libelle, quantite)}")
    elif entier != 1:
        morceaux.append(valeur)

    texte = " ".join(morceaux)
    return texte + " (facultatif)" if ligne.facultatif else texte


async def _elements_existants(core: Any, entity_id: str) -> set[str]:
    """Resumes des elements non coches deja sur la liste.

    Un echec de lecture n'est pas bloquant : sans elle on risque un doublon, sans publication on
    perd la liste. Le doublon est le moindre mal, et il est journalise.
    """
    try:
        reponse = await core.lire_action("todo", "get_items",
                                         cible={"entity_id": entity_id})
    except Exception as e:  # noqa: BLE001 - toute defaillance de lecture est non bloquante
        _log.warning("Lecture de %s impossible (%s), publication sans dedoublonnage",
                     entity_id, e)
        return set()
    contenu = (reponse or {}).get(entity_id) or {}
    return {(element.get("summary") or "").strip()
            for element in contenu.get("items") or []
            if (element.get("status") or NON_COCHE) == NON_COCHE}


async def publier(core: Any, entity_id: str, lignes: Sequence[LigneCourses],
                  voc: Vocabulaire) -> ResultatPublication:
    """Ajoute les lignes a la liste todo, sans effacer ni redoubler (FR-032).

    Chaque ligne publiee porte `publiee = 1` : un rejeu ne repasse que ce qui a echoue, et c'est
    ce que `POST /api/series/{id}/courses/publier` exploite.
    """
    resultat = ResultatPublication()
    if not lignes:
        return resultat
    presents = await _elements_existants(core, entity_id)

    for ligne in lignes:
        item = texte_item(ligne, voc)
        if item in presents:
            ligne.publiee = 1
            resultat.deja_presentes += 1
            continue
        try:
            await core.appeler_action("todo", "add_item",
                                      {"entity_id": entity_id, "item": item})
        except Exception as e:  # noqa: BLE001 - un echec par ligne ne doit pas arreter le reste
            ligne.publiee = 0
            resultat.echecs.append({"ingredient_id": ligne.ingredient_id, "item": item,
                                    "motif": str(e)})
            continue
        ligne.publiee = 1
        presents.add(item)
        resultat.publiees += 1

    if resultat.echecs:
        _log.warning("Publication partielle dans %s : %d publiees, %d en echec",
                     entity_id, resultat.publiees, len(resultat.echecs))
    else:
        _log.info("Liste publiee dans %s : %d lignes, %d deja presentes",
                  entity_id, resultat.publiees, resultat.deja_presentes)
    return resultat


# ---------------------------------------------------------------------------
# Lecture et ecriture en base (T064, T066)
# ---------------------------------------------------------------------------

async def apports_de_la_serie(base: Any, serie_id: str) -> list[Apport]:
    """Apports des repas retenus d'une serie : une entree par ligne d'ingredient rattachee.

    Les lignes non rattachees sont ecartees ici : elles n'ont pas d'ingredient canonique, donc rien
    a agreger. Elles ne disparaissent pas pour autant, la fiche de recette les montre et la file de
    consolidation les attend.
    """
    async with base.execute(
        "SELECT convives, marge_restes FROM serie_repas WHERE id = ?", (serie_id,)) as cur:
        serie = await cur.fetchone()
    if serie is None:
        raise LookupError(f"serie {serie_id} inconnue")
    import json as _json

    convives = max(1, len(_json.loads(serie["convives"])))
    marge = float(serie["marge_restes"])

    async with base.execute(
        "SELECT li.ingredient_id, li.quantite, li.unite, li.grammes, li.facultatif,"
        " r.parts FROM repas_propose p"
        " JOIN recette r ON r.id = p.recette_id"
        " JOIN ligne_ingredient li ON li.recette_id = r.id"
        " WHERE p.serie_id = ? AND p.etat = 'retenu' AND li.ingredient_id IS NOT NULL"
        " ORDER BY p.rang, li.rang", (serie_id,)) as cur:
        lignes = [dict(entree) async for entree in cur]

    return [Apport(ingredient_id=entree["ingredient_id"], quantite=entree["quantite"],
                   unite=entree["unite"], grammes=entree["grammes"],
                   facultatif=entree["facultatif"], parts=entree["parts"] or 4,
                   convives=convives, marge=marge)
            for entree in lignes]


async def enregistrer_lignes(base: Any, serie_id: str,
                             lignes: Sequence[LigneCourses]) -> None:
    """Ecrit les lignes de courses d'une serie. Rejouable : les lignes sont remplacees en bloc."""
    await base.execute("DELETE FROM ligne_courses WHERE serie_id = ?", (serie_id,))
    await base.executemany(
        "INSERT INTO ligne_courses (serie_id, ingredient_id, unite, quantite, quantite_brute,"
        " facultatif, publiee) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(serie_id, ligne.ingredient_id, ligne.unite, ligne.quantite, ligne.quantite_brute,
          ligne.facultatif, ligne.publiee) for ligne in lignes])
    await base.commit()


async def lignes_de_la_serie(base: Any, serie_id: str,
                             voc: Vocabulaire) -> list[LigneCourses]:
    """Relit les lignes de courses d'une serie, triees pour le magasin."""
    async with base.execute(
        "SELECT ingredient_id, unite, quantite, quantite_brute, facultatif, publiee"
        " FROM ligne_courses WHERE serie_id = ?", (serie_id,)) as cur:
        brutes = [dict(entree) async for entree in cur]
    lignes = []
    for entree in brutes:
        ingredient = voc.ingredients.get(entree["ingredient_id"])
        lignes.append(LigneCourses(
            ingredient_id=entree["ingredient_id"], unite=entree["unite"],
            quantite=entree["quantite"], quantite_brute=entree["quantite_brute"],
            facultatif=entree["facultatif"], publiee=entree["publiee"],
            libelle=ingredient.libelle if ingredient else entree["ingredient_id"],
            rayon=ingredient.rayon if ingredient else None,
            garde_manger=int(bool(ingredient and ingredient.garde_manger))))
    return trier(lignes)


async def enregistrer_achat(base: Any, serie_id: str, ligne: LigneCourses) -> None:
    """Fige une ligne de garde-manger basculee en achat : quantite du conditionnement et drapeau.

    La base garde ce qui a reellement ete demande, pour que l'ecran et la liste todo racontent la
    meme chose apres un rechargement.
    """
    await base.execute(
        "UPDATE ligne_courses SET quantite = ?, publiee = ? WHERE serie_id = ?"
        " AND ingredient_id = ? AND coalesce(unite, '') = coalesce(?, '')",
        (ligne.quantite, ligne.publiee, serie_id, ligne.ingredient_id, ligne.unite))
    await base.commit()


async def marquer_publiees(base: Any, serie_id: str,
                           lignes: Sequence[LigneCourses]) -> None:
    """Reporte le drapeau `publiee` des lignes qui sont passees."""
    await base.executemany(
        "UPDATE ligne_courses SET publiee = ? WHERE serie_id = ? AND ingredient_id = ?"
        " AND coalesce(unite, '') = coalesce(?, '')",
        [(ligne.publiee, serie_id, ligne.ingredient_id, ligne.unite) for ligne in lignes])
    await base.commit()
