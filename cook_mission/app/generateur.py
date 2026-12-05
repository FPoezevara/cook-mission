"""Composition d'une serie de repas : recherche gloutonne, retour arriere, redemarrages (R9).

Le probleme est minuscule, quelques centaines de candidats pour au plus quatorze places, donc un
solveur de contraintes serait disproportionne. La recherche descend en choisissant parmi les
meilleurs candidats, revient en arriere quand elle se bloque, et redemarre avec un autre ordre
tire de la meme graine. A graine fixee, le resultat est reproductible, ce que le workflow de
developpement exige.

Le relachement se fait par niveaux, dans l'ordre contractuel de `contraintes.ORDRE_RELACHEMENT`.
Chaque niveau franchi est declare dans le resultat (FR-021).
"""
from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from . import contraintes
from .contraintes import Candidat, Reglages
from .journal import logger

_log = logger("generateur")

#: Nombre de candidats explores par place. Au-dela, la recherche s'etale sans mieux trouver : le
#: score classe correctement, le retour arriere n'a besoin que de quelques alternatives.
LARGEUR = 4

#: Pas de recherche autorises par redemarrage, garde-fou contre une explosion combinatoire.
BUDGET = 8000

#: Redemarrages par niveau de relachement, avec un ordre different a chaque fois.
REDEMARRAGES = 12


class _BudgetEpuise(RuntimeError):
    pass


@dataclass
class Resultat:
    """Sortie de la composition, telle que la restitue `GET /api/series/{id}`."""

    repas: list[Candidat] = field(default_factory=list)
    relachements: list[dict[str, Any]] = field(default_factory=list)
    complete: bool = False
    motif: str | None = None
    equilibre: dict[str, Any] = field(default_factory=dict)
    repartition: dict[str, int] = field(default_factory=dict)
    #: Exclusions mises en cause quand la serie n'aboutit pas (FR-015). Vide sinon.
    exclusions_bloquantes: list[dict[str, Any]] = field(default_factory=list)

    def diagnostic(self) -> dict[str, Any]:
        """Ce qu'il faut dire a Francis quand la serie n'est pas complete."""
        return {"motif": self.motif, "exclusions_bloquantes": list(self.exclusions_bloquantes),
                "complete": self.complete}


def candidat_depuis_extraite(extraite: Any) -> Candidat:
    """Passerelle depuis `extraction.RecetteExtraite`, pour composer sans passer par la base."""
    return Candidat(
        id=extraite.id,
        titre=extraite.titre,
        appareil=extraite.appareil,
        proteine=extraite.proteine,
        feculent=extraite.feculent,
        legume=extraite.legume,
        frit=extraite.frit,
        type_plat=extraite.type_plat,
        duree_min=extraite.duree_min,
        appareil_secondaire=extraite.appareil_secondaire,
        ingredients=frozenset(extraite.slugs_resolus),
    )


def _placement(serie: Sequence[Candidat], candidat: Candidat,
               suites_autorisees: bool) -> str | None:
    """Placement au rang suivant. `suites_autorisees` leve les regles de succession.

    C'est ce que relache le troisieme niveau : un stock qui ne tient que sur un appareil, ou que
    sur une proteine, ne doit pas rendre toute generation impossible.
    """
    motif = contraintes.placement_possible(serie, candidat)
    if motif in ("appareil", "proteine") and suites_autorisees:
        return None
    return motif


def _chercher(candidats: Sequence[Candidat], reglages: Reglages, alea: random.Random,
              niveau: int) -> tuple[list[Candidat] | None, list[Candidat]]:
    """Cherche une serie complete a ce niveau de relachement.

    Rend (serie complete ou None, meilleure serie partielle rencontree).
    """
    eligibles = [c for c in candidats
                 if contraintes.eligible(c, reglages, fenetre_relachee=niveau >= 1) is None]
    ignorer_plafonds = niveau >= 2
    suites_autorisees = niveau >= 3
    meilleure: list[Candidat] = []
    pas = [0]

    def descendre(serie: list[Candidat], restants: list[Candidat]) -> list[Candidat] | None:
        nonlocal meilleure
        if len(serie) > len(meilleure):
            meilleure = list(serie)
        if len(serie) == reglages.nb_repas:
            if ignorer_plafonds or contraintes.equilibre_respecte(serie, reglages):
                return list(serie)
            return None
        if pas[0] >= BUDGET:
            raise _BudgetEpuise
        pas[0] += 1
        if not ignorer_plafonds and not contraintes.equilibre_encore_atteignable(serie, reglages):
            return None
        possibles = [c for c in restants if _placement(serie, c, suites_autorisees) is None]
        if not possibles:
            return None
        possibles.sort(
            key=lambda c: (-contraintes.score(serie, c, reglages, ignorer_plafonds), c.id))
        tete = possibles[:LARGEUR]
        # L'ordre entre les meilleurs est tire de la graine : c'est ce qui fait varier les series
        # d'une graine a l'autre tout en restant reproductible.
        alea.shuffle(tete)
        for choisi in tete:
            serie.append(choisi)
            trouve = descendre(serie, [c for c in restants if c.id != choisi.id])
            serie.pop()
            if trouve is not None:
                return trouve
        return None

    try:
        return descendre([], list(eligibles)), meilleure
    except _BudgetEpuise:
        _log.info("Budget de recherche epuise au niveau %d", niveau)
        return None, meilleure


def composer(candidats: Sequence[Candidat], reglages: Reglages, graine: int,
             redemarrages: int = REDEMARRAGES) -> Resultat:
    """Compose une serie. Ne leve jamais : un echec rend une serie partielle et son motif."""
    alea = random.Random(graine)
    relachements: list[dict[str, Any]] = []
    meilleure: list[Candidat] = []

    for niveau in range(len(contraintes.ORDRE_RELACHEMENT) + 1):
        if niveau:
            relachements.append(_declarer(contraintes.ORDRE_RELACHEMENT[niveau - 1], reglages))
        for _ in range(max(1, redemarrages)):
            serie, partielle = _chercher(candidats, reglages, alea, niveau)
            if len(partielle) > len(meilleure):
                meilleure = partielle
            if serie is not None:
                return _resultat(serie, reglages, relachements, complete=True)
        if not candidats:
            break

    bloquantes = exclusions_bloquantes(candidats, reglages)
    if bloquantes:
        _log.warning("Serie incomplete : %d repas sur %d. Exclusions en cause : %s",
                     len(meilleure), reglages.nb_repas,
                     ", ".join(f"{e['ingredient_id']} ({e['recettes_ecartees']})"
                               for e in bloquantes[:5]))
    else:
        _log.info("Serie incomplete : %d repas sur %d demandes",
                  len(meilleure), reglages.nb_repas)
    motif = "exclusions_bloquantes" if bloquantes else "stock_insuffisant"
    return _resultat(meilleure, reglages, relachements, complete=False, motif=motif,
                     bloquantes=bloquantes)


def exclusions_bloquantes(candidats: Sequence[Candidat],
                          reglages: Reglages) -> list[dict[str, Any]]:
    """Nomme les exclusions qui ecartent le plus de recettes, les plus couteuses d'abord (FR-015).

    Une serie vide sans explication est inexploitable : si trois exclusions ecartent quatre-vingts
    pour cent du stock, c'est cela qu'il faut dire, et non « stock insuffisant ». Une recette
    ecartee par plusieurs exclusions est comptee pour chacune : ce qui interesse Francis, c'est ce
    que lever **une** exclusion lui rendrait.
    """
    if not reglages.exclusions:
        return []
    comptes: dict[str, int] = dict.fromkeys(reglages.exclusions, 0)
    for candidat in candidats:
        # On ne compte que les recettes qui seraient autrement composables : une recette sans tag
        # ou d'un type de plat non eligible n'est pas la faute d'une exclusion.
        sans_exclusion = contraintes.Reglages(
            nb_repas=reglages.nb_repas, cibles=reglages.cibles, exclusions=frozenset(),
            evitements=reglages.evitements, aimes=reglages.aimes,
            recentes=reglages.recentes, plafonds=reglages.plafonds,
            plancher=reglages.plancher, duree_confort=reglages.duree_confort,
            types_eligibles=reglages.types_eligibles,
            secondaires_autorises=reglages.secondaires_autorises)
        if contraintes.eligible(candidat, sans_exclusion, fenetre_relachee=True) is not None:
            continue
        for slug in candidat.ingredients & reglages.exclusions:
            comptes[slug] += 1
    bloquantes = [{"ingredient_id": slug, "recettes_ecartees": nombre}
                  for slug, nombre in comptes.items() if nombre]
    return sorted(bloquantes, key=lambda e: (-e["recettes_ecartees"], e["ingredient_id"]))


def _declarer(contrainte: str, reglages: Reglages) -> dict[str, Any]:
    """Decrit un relachement dans la forme du contrat : contrainte, de, a, motif."""
    if contrainte == "fenetre_non_repetition":
        return {"contrainte": contrainte, "de": len(reglages.recentes), "a": 0,
                "motif": "stock_insuffisant"}
    if contrainte == "plafonds_equilibre":
        return {"contrainte": contrainte, "de": dict(reglages.plafonds), "a": None,
                "motif": "stock_insuffisant"}
    return {"contrainte": contrainte, "de": "succession interdite", "a": "succession admise",
            "motif": "stock_insuffisant"}


def _resultat(serie: Sequence[Candidat], reglages: Reglages,
              relachements: list[dict[str, Any]], complete: bool,
              motif: str | None = None,
              bloquantes: list[dict[str, Any]] | None = None) -> Resultat:
    # Les relachements declares sont ceux qui ont servi : si la serie tient sans le dernier
    # niveau franchi, le declarer serait faux.
    utiles = _relachements_utiles(serie, reglages, relachements, complete)
    return Resultat(repas=list(serie), relachements=utiles, complete=complete, motif=motif,
                    equilibre=contraintes.mesures(serie, reglages),
                    repartition=contraintes.repartition(serie),
                    exclusions_bloquantes=list(bloquantes or []))


def _a_une_suite(valeurs: Any) -> bool:
    """Vrai si deux valeurs identiques se suivent."""
    precedente = object()
    for valeur in valeurs:
        if valeur == precedente:
            return True
        precedente = valeur
    return False


def _relachements_utiles(serie: Sequence[Candidat], reglages: Reglages,
                         relachements: list[dict[str, Any]],
                         complete: bool) -> list[dict[str, Any]]:
    if not complete or not relachements:
        return list(relachements)
    utiles = []
    for declare in relachements:
        if declare["contrainte"] == "fenetre_non_repetition":
            if any(repas.id in reglages.recentes for repas in serie):
                utiles.append(declare)
            continue
        if declare["contrainte"] == "plafonds_equilibre":
            if not contraintes.equilibre_respecte(serie, reglages):
                utiles.append(declare)
            continue
        if _a_une_suite(repas.appareil for repas in serie) or \
                _a_une_suite(repas.proteine for repas in serie):
            utiles.append(declare)
    return utiles


# ---------------------------------------------------------------------------
# Remplacement sur refus (FR-025)
# ---------------------------------------------------------------------------

def _compatible_avec_le_motif(candidat: Candidat, refuse: Candidat, motif: str,
                              ingredient_id: str | None) -> bool:
    """Le remplacant doit repondre au motif du refus, sinon le refus n'aurait servi a rien."""
    if motif == "ingredient":
        return bool(ingredient_id) and ingredient_id not in candidat.ingredients
    if motif == "appareil":
        return candidat.appareil != refuse.appareil
    if motif == "duree":
        return (candidat.duree_min or 0) < (refuse.duree_min or 0)
    # `deja_vu` et `pas_envie` ne portent sur aucun attribut : tout autre plat convient.
    return True


def remplacer(serie: Sequence[Candidat], rang: int, candidats: Sequence[Candidat],
              reglages: Reglages, graine: int, motif: str,
              ingredient_id: str | None = None) -> Candidat | None:
    """Choisit un remplacant pour le repas de ce rang. Rend None s'il n'y en a aucun.

    Le remplacant doit tenir face aux **deux** voisins, pas seulement au precedent : remplacer au
    milieu d'une serie, c'est s'inserer entre deux plats deja retenus.
    """
    if not 0 <= rang < len(serie):
        raise IndexError(f"rang {rang} hors de la serie de {len(serie)} repas")
    refuse = serie[rang]
    avant = serie[:rang]
    apres = serie[rang + 1:]
    presents = {repas.id for repas in serie}
    fenetre_relachee = any(repas.id in reglages.recentes for repas in serie)

    possibles = []
    for candidat in candidats:
        if candidat.id in presents:
            continue
        if contraintes.eligible(candidat, reglages, fenetre_relachee) is not None:
            continue
        if not _compatible_avec_le_motif(candidat, refuse, motif, ingredient_id):
            continue
        if contraintes.placement_possible(avant, candidat) is not None:
            continue
        if apres and contraintes.placement_possible([candidat], apres[0]) is not None:
            continue
        possibles.append(candidat)

    if not possibles:
        _log.info("Aucun remplacant pour le rang %d (motif '%s')", rang, motif)
        return None
    possibles.sort(key=lambda c: (-contraintes.score(avant, c, reglages), c.id))
    tete = possibles[:LARGEUR]
    random.Random(graine + rang).shuffle(tete)
    return tete[0]


# ---------------------------------------------------------------------------
# Lecture du stock (T047)
# ---------------------------------------------------------------------------

async def reglages_depuis_base(cx: Any, nb_repas: int, convives: Sequence[str],
                               fenetre_jours: int,
                               plafonds: dict[str, int] | None = None,
                               types_eligibles: Sequence[str] | None = None,
                               secondaires_autorises: bool = False,
                               duree_confort: int | None = None,
                               plancher_jours: int | None = None) -> Reglages:
    """Assemble les reglages d'une generation depuis la base.

    Les exclusions ne retiennent que les convives **declares pour cette serie** : une exclusion
    d'Elisa ne contraint pas un repas qu'elle ne mange pas (FR-011, invariant 2 du modele).
    """
    from . import stockage

    cibles = await stockage.parts_cibles(cx)
    exclusions: set[str] = set()
    evitements: set[str] = set()
    aimes: set[str] = set()
    if convives:
        trous = ", ".join("?" * len(convives))
        # La force de l'exclusion vient du convive : stricte pour un adulte, simple evitement pour
        # un enfant. La jointure la lit ici plutot que de la supposer ailleurs.
        async with cx.execute(
            f"SELECT p.ingredient_id, p.sens, c.exclusions_strictes FROM preference_convive p"
            f" JOIN convive c ON c.slug = p.convive_slug"
            f" WHERE p.convive_slug IN ({trous})", tuple(convives)) as cur:
            async for ingredient_id, sens, strictes in cur:
                if sens != "exclut":
                    aimes.add(ingredient_id)
                elif strictes:
                    exclusions.add(ingredient_id)
                else:
                    evitements.add(ingredient_id)
    # Une exclusion l'emporte sur un gout : si l'un exclut ce que l'autre aime, le plat sort. Un
    # evitement, lui, ne fait que s'opposer au gout dans le score.
    aimes -= exclusions
    evitements -= exclusions

    async def servies_depuis(jours: int) -> set[str]:
        if jours <= 0:
            return set()
        async with cx.execute(
            "SELECT DISTINCT recette_id FROM historique_repas"
            " WHERE retenu_le >= datetime('now', ?)", (f"-{int(jours)} days",)) as cur:
            return {ligne[0] async for ligne in cur}

    recentes = await servies_depuis(int(fenetre_jours))
    plancher = await servies_depuis(
        contraintes.PLANCHER_DEFAUT if plancher_jours is None else int(plancher_jours))

    return Reglages(
        nb_repas=nb_repas,
        cibles=cibles,
        exclusions=frozenset(exclusions),
        evitements=frozenset(evitements),
        aimes=frozenset(aimes),
        recentes=frozenset(recentes),
        plancher=frozenset(plancher),
        plafonds=dict(plafonds or contraintes.PLAFONDS_DEFAUT),
        types_eligibles=tuple(types_eligibles or contraintes.TYPES_PLAT_ELIGIBLES_DEFAUT),
        secondaires_autorises=secondaires_autorises,
        duree_confort=(contraintes.DUREE_CONFORT_DEFAUT if duree_confort is None
                       else int(duree_confort)),
    )


async def candidats_depuis_base(cx: Any, reglages: Reglages) -> list[Candidat]:
    """Charge les recettes composables et leurs ingredients resolus.

    Le filtre dur est applique en SQL pour ce que la base sait faire, puis en Python par
    `contraintes.eligible`, qui reste l'unique juge : les deux doivent dire la meme chose, et
    c'est le second qui fait foi.
    """
    trous = ", ".join("?" * len(reglages.types_eligibles))
    requete = (
        "SELECT id, titre, appareil, proteine, feculent, legume, frit, type_plat, duree_min,"
        " appareil_secondaire FROM recette"
        f" WHERE etat = 'resolue' AND type_plat IN ({trous})")
    valeurs: list[Any] = list(reglages.types_eligibles)
    if not reglages.secondaires_autorises:
        requete += " AND appareil_secondaire = 0"
    async with cx.execute(requete, valeurs) as cur:
        lignes = [dict(ligne) async for ligne in cur]
    if not lignes:
        return []

    par_recette: dict[str, set[str]] = {ligne["id"]: set() for ligne in lignes}
    async with cx.execute(
        "SELECT recette_id, ingredient_id FROM ligne_ingredient"
        " WHERE ingredient_id IS NOT NULL") as cur:
        async for recette_id, ingredient_id in cur:
            if recette_id in par_recette:
                par_recette[recette_id].add(ingredient_id)

    candidats = [
        Candidat(id=ligne["id"], titre=ligne["titre"], appareil=ligne["appareil"],
                 proteine=ligne["proteine"], feculent=ligne["feculent"], legume=ligne["legume"],
                 frit=ligne["frit"], type_plat=ligne["type_plat"],
                 duree_min=ligne["duree_min"],
                 appareil_secondaire=ligne["appareil_secondaire"],
                 ingredients=frozenset(par_recette[ligne["id"]]))
        for ligne in lignes
    ]
    _log.info("Stock composable : %d recettes, %d exclusions, %d recettes dans la fenetre",
              len(candidats), len(reglages.exclusions), len(reglages.recentes))
    return candidats
