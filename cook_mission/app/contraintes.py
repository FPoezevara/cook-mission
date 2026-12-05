"""Contraintes de composition d'une serie, dures et souples.

La distinction porte tout le module, et elle vient de R9 : une contrainte **dure** ecarte un
candidat, une contrainte **souple** le fait reculer dans l'ordre de preference. Les exclusions de
convives sont dures et ne sont jamais relachees ; les quotas d'appareil sont souples et cedent en
dernier.

L'ordre de relachement est une donnee du contrat, pas un detail d'implementation : FR-021 oblige
le systeme a declarer ce qu'il a relache.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

#: Ordre de relachement, stable et contractuel (FR-021, contracts/http-api.md). Les exclusions de
#: convives n'y figurent pas : elles ne sont jamais relachees.
ORDRE_RELACHEMENT = ("fenetre_non_repetition", "plafonds_equilibre", "quotas_appareil")

#: Plafonds d'equilibre par defaut. Reglages, pas constantes metier : T073 les expose.
#:
#: `sans_viande_min` compte les repas dont la proteine est vegetale ou l'oeuf, et non le poisson.
#: Compter le poisson comme « sans viande » rendrait la regle redondante avec `poissons_min` : un
#: seul repas de poisson satisferait les deux, et la variete visee par FR-019 serait perdue.
#:
#: `poissons_max` encadre par le haut ce que `poissons_min` encadre par le bas : a 1 et 1, c'est
#: « exactement un poisson par semaine » (decision 1.2 du 5 decembre). Le repas sans viande n'a
#: pas de plafond haut, il peut arriver aussi souvent que le stock le permet.
PLAFONDS_DEFAUT: dict[str, int] = {
    "poissons_min": 1,
    "poissons_max": 1,
    "sans_viande_min": 1,
    "frits_max": 2,
    # En dessous de cinq repas, exiger un poisson et un repas sans viande n'a pas de sens.
    "seuil_application": 5,
}

PROTEINES_MER = ("poisson", "fruits_de_mer")
PROTEINES_SANS_VIANDE = ("vegetal", "oeuf")

TYPES_PLAT_ELIGIBLES_DEFAUT = ("plat", "accompagnement")

#: Duree a partir de laquelle une recette commence a reculer dans l'ordre de preference
#: (decision 1.5 du 5 decembre). Contrainte souple et non plafond dur : un plafond viderait le
#: stock eligible sans le dire, alors qu'une penalite laisse la recette longue passer quand il n'y
#: a rien de plus court. A 0, la penalite est desactivee.
DUREE_CONFORT_DEFAUT = 30

#: Plancher de la fenetre de non-repetition : une recette servie dans ces derniers jours n'est
#: jamais reproposee, meme quand le relachement ouvre la fenetre.
PLANCHER_DEFAUT = 7


@dataclass(frozen=True)
class Candidat:
    """Une recette resolue, reduite a ce que la composition regarde."""

    id: str
    titre: str
    appareil: str | None
    proteine: str | None
    feculent: str | None
    legume: int | None
    frit: int | None
    type_plat: str | None = None
    duree_min: int | None = None
    appareil_secondaire: int = 0
    ingredients: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Reglages:
    """Tout ce qui parametre une generation. Fige, pour qu'une serie soit rejouable."""

    nb_repas: int
    cibles: Mapping[str, float]
    exclusions: frozenset[str] = field(default_factory=frozenset)
    #: Exclusions des convives non stricts : elles font reculer la recette, elles ne l'ecartent
    #: pas. « Pour les enfants ce n'est pas une regle stricte » (decision du 5 decembre).
    evitements: frozenset[str] = field(default_factory=frozenset)
    aimes: frozenset[str] = field(default_factory=frozenset)
    #: Identifiants de recettes retenues dans la fenetre de non-repetition.
    recentes: frozenset[str] = field(default_factory=frozenset)
    #: Recettes servies dans le plancher de la fenetre. Jamais reproposees, meme fenetre relachee :
    #: « on peut assouplir, mais pas dans la semaine » (decision du 5 decembre).
    plancher: frozenset[str] = field(default_factory=frozenset)
    plafonds: Mapping[str, int] = field(default_factory=lambda: dict(PLAFONDS_DEFAUT))
    types_eligibles: tuple[str, ...] = TYPES_PLAT_ELIGIBLES_DEFAUT
    #: FR-010c : une recette d'appareil a source dediee venue d'un generaliste reste en reserve.
    secondaires_autorises: bool = False
    #: Duree au dela de laquelle la penalite de duree s'applique. 0 la desactive.
    duree_confort: int = DUREE_CONFORT_DEFAUT

    def plafond(self, nom: str) -> int:
        return int(self.plafonds.get(nom, PLAFONDS_DEFAUT[nom]))


# ---------------------------------------------------------------------------
# Contraintes dures
# ---------------------------------------------------------------------------

#: Tags exiges pour qu'une recette soit composable. L'etat `resolue` les garantit deja en base,
#: mais le generateur ne depend pas de cette garantie : il la verifie.
#:
#: Deux tags seulement depuis le 5 decembre : l'appareil porte la repartition, la proteine porte
#: les regles de succession et les plafonds. Le feculent, le legume et la friture ne pesent que
#: dans l'ordre de preference, ou leur absence ne vaut simplement aucun point. Les exiger mettait
#: en consolidation des recettes parfaitement composables.
TAGS_REQUIS = ("appareil", "proteine")


def eligible(candidat: Candidat, reglages: Reglages,
             fenetre_relachee: bool = False) -> str | None:
    """Rend None si le candidat est eligible, sinon le motif d'ecart.

    L'ordre d'evaluation est significatif : l'exclusion est testee avant la fenetre, pour qu'une
    recette exclue le reste meme quand la fenetre est relachee.
    """
    if any(getattr(candidat, tag) is None for tag in TAGS_REQUIS):
        return "tag_manquant"
    if candidat.type_plat not in reglages.types_eligibles:
        return "type_plat"
    if candidat.ingredients & reglages.exclusions:
        return "exclusion"
    if candidat.appareil_secondaire and not reglages.secondaires_autorises:
        return "appareil_secondaire"
    # Le plancher passe avant la fenetre : il tient meme quand celle-ci est relachee.
    if candidat.id in reglages.plancher:
        return "fenetre_plancher"
    if candidat.id in reglages.recentes and not fenetre_relachee:
        return "fenetre_non_repetition"
    return None


def placement_possible(serie: Sequence[Candidat], candidat: Candidat) -> str | None:
    """Rend None si le candidat peut occuper le rang suivant, sinon le motif.

    Les deux contraintes de suite ne portent que sur le repas precedent (FR-018, FR-020) : deux
    plats de poulet dans la semaine sont admis, deux soirs d'affilee non.
    """
    if any(repas.id == candidat.id for repas in serie):
        return "deja_dans_la_serie"
    if not serie:
        return None
    precedent = serie[-1]
    if precedent.appareil == candidat.appareil:
        return "appareil"
    if precedent.proteine == candidat.proteine:
        return "proteine"
    return None


# ---------------------------------------------------------------------------
# Equilibre
# ---------------------------------------------------------------------------

def equilibre(serie: Sequence[Candidat]) -> dict[str, int]:
    """Compte les mesures d'equilibre d'une serie, sans porter de jugement."""
    return {
        "poissons": sum(1 for c in serie if c.proteine in PROTEINES_MER),
        "sans_viande": sum(1 for c in serie if c.proteine in PROTEINES_SANS_VIANDE),
        "frits": sum(1 for c in serie if c.frit),
        "legumes": sum(1 for c in serie if c.legume),
    }


def plafonds_applicables(reglages: Reglages) -> bool:
    return reglages.nb_repas >= reglages.plafond("seuil_application")


def equilibre_respecte(serie: Sequence[Candidat], reglages: Reglages) -> bool:
    """Vrai si la serie tient les plafonds. Toujours vrai sous le seuil d'application."""
    if not plafonds_applicables(reglages):
        return True
    mesure = equilibre(serie)
    return (mesure["poissons"] >= reglages.plafond("poissons_min")
            and mesure["poissons"] <= reglages.plafond("poissons_max")
            and mesure["sans_viande"] >= reglages.plafond("sans_viande_min")
            and mesure["frits"] <= reglages.plafond("frits_max"))


def equilibre_encore_atteignable(serie: Sequence[Candidat], reglages: Reglages) -> bool:
    """Elague une branche dont les minimas ne peuvent plus etre atteints.

    Les plafonds minimaux ne se verifient qu'une fois la serie complete, mais ils se **refutent**
    plus tot : s'il reste deux places et qu'il manque un poisson et un repas sans viande, la
    branche est encore vivante ; s'il n'en reste qu'une, elle est morte. Sans cet elagage, la
    recherche explore des sous-arbres entiers voues a l'echec.
    """
    if not plafonds_applicables(reglages):
        return True
    mesure = equilibre(serie)
    restants = reglages.nb_repas - len(serie)
    if mesure["frits"] > reglages.plafond("frits_max"):
        return False
    if mesure["poissons"] > reglages.plafond("poissons_max"):
        return False
    manques = (max(0, reglages.plafond("poissons_min") - mesure["poissons"])
               + max(0, reglages.plafond("sans_viande_min") - mesure["sans_viande"]))
    return manques <= restants


def repartition(serie: Sequence[Candidat]) -> dict[str, int]:
    sortie: dict[str, int] = {}
    for repas in serie:
        if repas.appareil:
            sortie[repas.appareil] = sortie.get(repas.appareil, 0) + 1
    return sortie


# ---------------------------------------------------------------------------
# Contraintes souples : le score
# ---------------------------------------------------------------------------

#: Poids des composantes du score. Le retard sur la cible d'appareil domine, parce que FR-017 en
#: fait une exigence ; le reste ajuste a la marge.
POIDS_APPAREIL = 10.0
POIDS_PROTEINE_NEUVE = 3.0
POIDS_FECULENT_NEUF = 1.5
POIDS_LEGUME = 1.0
POIDS_AIME = 2.0
POIDS_SECONDAIRE = -4.0
POIDS_EQUILIBRE = 2.5
#: Penalite maximale d'une recette longue, atteinte au double de la duree de confort. Du meme
#: ordre que la nouveaute d'une proteine : elle fait reculer, elle n'ecarte pas.
POIDS_DUREE = -3.0
#: Penalite par ingredient evite, c'est-a-dire exclu par un convive non strict. Plus lourde que
#: tous les bonus reunis sauf le retard d'appareil : la recette passe derriere, elle reste
#: possible quand il n'y a rien d'autre.
POIDS_EVITEMENT = -6.0


def penalite_duree(candidat: Candidat, reglages: Reglages) -> float:
    """Penalite de duree, nulle en dessous du seuil et bornee au double de celui-ci.

    Une duree inconnue ne vaut aucune penalite : on ne reproche pas a une recette ce que la source
    n'a pas publie.
    """
    confort = reglages.duree_confort
    if not confort or candidat.duree_min is None or candidat.duree_min <= confort:
        return 0.0
    depassement = (candidat.duree_min - confort) / confort
    return POIDS_DUREE * min(1.0, depassement)


def score(serie: Sequence[Candidat], candidat: Candidat, reglages: Reglages,
          ignorer_plafonds: bool = False) -> float:
    """Preference pour ce candidat au rang suivant. Plus haut vaut mieux.

    Fonction pure et deterministe : c'est elle qui rend la composition rejouable a graine fixee.
    """
    total = 0.0

    # Retard sur la cible de l'appareil, mesure en nombre de repas.
    if candidat.appareil:
        cible = float(reglages.cibles.get(candidat.appareil, 0.0)) * reglages.nb_repas
        deja = repartition(serie).get(candidat.appareil, 0)
        total += POIDS_APPAREIL * (cible - deja) / max(reglages.nb_repas, 1)

    servies = {repas.proteine for repas in serie}
    if candidat.proteine not in servies:
        total += POIDS_PROTEINE_NEUVE
    if candidat.feculent not in {repas.feculent for repas in serie}:
        total += POIDS_FECULENT_NEUF
    if candidat.legume:
        total += POIDS_LEGUME
    total += POIDS_AIME * len(candidat.ingredients & reglages.aimes)
    total += POIDS_EVITEMENT * len(candidat.ingredients & reglages.evitements)
    if candidat.appareil_secondaire:
        total += POIDS_SECONDAIRE
    total += penalite_duree(candidat, reglages)

    # Progression vers les minimas d'equilibre, tant qu'ils ne sont pas atteints.
    if not ignorer_plafonds and plafonds_applicables(reglages):
        mesure = equilibre(serie)
        if (candidat.proteine in PROTEINES_MER
                and mesure["poissons"] < reglages.plafond("poissons_min")):
            total += POIDS_EQUILIBRE
        if (candidat.proteine in PROTEINES_SANS_VIANDE
                and mesure["sans_viande"] < reglages.plafond("sans_viande_min")):
            total += POIDS_EQUILIBRE
        if candidat.frit and mesure["frits"] >= reglages.plafond("frits_max"):
            total -= POIDS_EQUILIBRE
        if (candidat.proteine in PROTEINES_MER
                and mesure["poissons"] >= reglages.plafond("poissons_max")):
            total -= POIDS_EQUILIBRE
    return total


def mesures(serie: Sequence[Candidat], reglages: Reglages) -> dict[str, Any]:
    """Equilibre d'une serie, verdict inclus, tel que le rend l'API."""
    return {**equilibre(serie), "respecte": equilibre_respecte(serie, reglages)}
