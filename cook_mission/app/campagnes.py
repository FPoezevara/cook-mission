"""Campagnes de collecte : repartition de l'objectif par appareil et routage des sources.

Trois regles portent tout ce module, et elles viennent de la constitution (principe IV v1.1.0)
plus de FR-010b et FR-010c :

1. un appareil dote d'une source dediee est servi par elle en priorite ; aujourd'hui seul le
   Cookeo en a une ;
2. une recette rapportee par un catalogue generaliste alors qu'elle releve d'un appareil a source
   dediee est conservee avec `appareil_secondaire = 1` et ne decompte jamais l'objectif ;
3. si la source dediee est coupee par son coupe-circuit, l'objectif de son appareil est reporte
   sur les generalistes pour la campagne en cours, et l'etat de la campagne le signale.

La regle 2 ne connait pas d'exception, pas meme en report : une recette Cookeo venue de Marmiton
reste secondaire. Ce qui change en report, c'est son eligibilite a la generation (FR-010c), pas
son decompte ici.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import extraction, stockage
from .ingredients import Vocabulaire
from .journal import logger
from .sources.base import RequeteRefusee, SourceDesactivee, Transport

_log = logger("campagnes")

#: Nombre d'echecs d'affilee sur une meme source apres lequel on la laisse tomber pour la
#: campagne en cours. Le coupe-circuit du transport joue deja ce role sur les erreurs HTTP ;
#: celui-ci couvre en plus les fiches illisibles, qui ne sont pas des echecs de source.
ECHECS_MAX_PAR_SOURCE = 25


def repartir(parts: dict[str, float], cible: int) -> dict[str, int]:
    """Repartit `cible` recettes selon les parts cibles, methode des plus forts restes.

    Les parts sont renormalisees : une somme qui ne fait pas 1 est un reglage incoherent, deja
    signale au demarrage, et une campagne ne doit pas s'arreter pour autant.
    """
    actifs = {slug: max(float(p), 0.0) for slug, p in parts.items()}
    total = sum(actifs.values())
    if cible <= 0 or not actifs or total <= 0:
        return dict.fromkeys(actifs, 0)
    exacts = {slug: cible * part / total for slug, part in actifs.items()}
    quotas = {slug: int(valeur) for slug, valeur in exacts.items()}
    reste = cible - sum(quotas.values())
    ordre = sorted(exacts, key=lambda s: (-(exacts[s] - quotas[s]), s))
    for slug in ordre[:reste]:
        quotas[slug] += 1
    return quotas


@dataclass
class Plan:
    """Routage d'une campagne, calcule avant la premiere requete."""

    cible: int
    par_appareil: dict[str, int]
    #: appareil -> slug de sa source dediee, uniquement celles qui sont joignables.
    dediees: dict[str, str]
    generalistes: list[str]
    #: Appareils dont l'objectif a ete reporte sur les generalistes, source dediee coupee.
    reports: list[str] = field(default_factory=list)

    @property
    def objectif_generaliste(self) -> int:
        """Objectif des catalogues generalistes : appareils sans source dediee, plus les reports."""
        return sum(quota for appareil, quota in self.par_appareil.items()
                   if appareil not in self.dediees)


def planifier(parts: dict[str, float], cible: int, sources: Sequence[Any],
              transport: Transport | None = None) -> Plan:
    """Construit le plan de routage. Ne touche ni au reseau ni a la base."""
    par_appareil = repartir(parts, cible)
    dediees: dict[str, str] = {}
    reports: list[str] = []
    generalistes: list[str] = []
    for source in sources:
        appareil = getattr(source, "appareil_dedie", None)
        if not appareil:
            generalistes.append(source.slug)
            continue
        if transport is not None and not transport.etat(source.slug).active:
            if par_appareil.get(appareil):
                reports.append(appareil)
                _log.warning("Source dediee '%s' coupee : objectif de '%s' reporte sur les"
                             " catalogues generalistes", source.slug, appareil)
            continue
        dediees[appareil] = source.slug
    return Plan(cible=cible, par_appareil=par_appareil, dediees=dediees,
                generalistes=generalistes, reports=reports)


@dataclass
class Avancement:
    """Compteurs d'une campagne, repris tels quels par `GET /api/campagnes/{id}`."""

    cible: int
    recuperees: int = 0
    resolues: int = 0
    en_consolidation: int = 0
    ecartees: int = 0
    secondaires: int = 0
    doublons: int = 0
    mises_a_jour: int = 0
    echecs: int = 0
    interrompue: bool = False
    par_appareil: dict[str, int] = field(default_factory=dict)
    par_source: dict[str, int] = field(default_factory=dict)
    reports: list[str] = field(default_factory=list)

    def en_dict(self) -> dict[str, Any]:
        return {
            "cible": self.cible, "recuperees": self.recuperees, "resolues": self.resolues,
            "en_consolidation": self.en_consolidation, "ecartees": self.ecartees,
            "secondaires": self.secondaires, "doublons": self.doublons,
            "mises_a_jour": self.mises_a_jour, "echecs": self.echecs,
            "interrompue": self.interrompue, "par_appareil": dict(self.par_appareil),
            "par_source": dict(self.par_source), "reports": list(self.reports),
        }


class Collecteur:
    """Moissonne des sources sous un plan, extrait et ecrit. Sans reseau propre : tout passe par
    le transport, ce qui rend l'ensemble testable avec un executeur en dur."""

    def __init__(self, base: Any, voc: Vocabulaire, transport: Transport,
                 sources: Sequence[Any], arret: asyncio.Event | None = None,
                 progres: Callable[[Avancement], Awaitable[None]] | None = None) -> None:
        self._base = base
        self._voc = voc
        self._transport = transport
        self._sources = {source.slug: source for source in sources}
        self._arret = arret or asyncio.Event()
        self._progres = progres
        #: Appareils dotes d'une source dediee, meme coupee : c'est la regle de routage qui
        #: compte ici, pas la disponibilite du moment.
        self._appareils_dedies = {getattr(s, "appareil_dedie", None) for s in sources}
        self._appareils_dedies.discard(None)

    async def executer(self, plan: Plan) -> Avancement:
        avancement = Avancement(cible=plan.cible, reports=list(plan.reports))
        for appareil, slug in plan.dediees.items():
            quota = plan.par_appareil.get(appareil, 0)
            if quota <= 0 or self._arret.is_set():
                continue
            _log.info("Phase dediee : %d recettes attendues de '%s' pour '%s'",
                      quota, slug, appareil)
            await self._moissonner([slug], quota, avancement)
        objectif = plan.objectif_generaliste
        if objectif > 0 and plan.generalistes and not self._arret.is_set():
            _log.info("Phase generaliste : %d recettes attendues de %s",
                      objectif, ", ".join(plan.generalistes))
            await self._moissonner(plan.generalistes, objectif, avancement)
        avancement.interrompue = self._arret.is_set()
        return avancement

    async def _moissonner(self, slugs: Sequence[str], objectif: int,
                          avancement: Avancement) -> None:
        """Consomme les identifiants des sources en alternance jusqu'a l'objectif.

        L'alternance evite de vider une source avant de toucher la suivante : une campagne
        interrompue laisse alors un stock reparti, pas un stock monosource.
        """
        flux = {}
        for slug in slugs:
            source = self._sources.get(slug)
            if source is None:
                continue
            flux[slug] = source.identifiants(self._transport, None)
        echecs: dict[str, int] = dict.fromkeys(flux, 0)
        comptees = 0
        try:
            while flux and comptees < objectif and not self._arret.is_set():
                for slug in list(flux):
                    if comptees >= objectif or self._arret.is_set():
                        break
                    try:
                        identifiant = await flux[slug].__anext__()
                    except StopAsyncIteration:
                        del flux[slug]
                        continue
                    except SourceDesactivee as e:
                        _log.warning("Source '%s' coupee pendant la campagne : %s", slug, e)
                        del flux[slug]
                        continue
                    except (RequeteRefusee, OSError) as e:
                        avancement.echecs += 1
                        echecs[slug] += 1
                        _log.info("Source '%s' en echec sur la liste (%s)", slug, e)
                        if echecs[slug] >= ECHECS_MAX_PAR_SOURCE:
                            del flux[slug]
                        continue
                    compte = await self._traiter(slug, identifiant, avancement)
                    if compte:
                        comptees += 1
                    elif compte is None:
                        echecs[slug] += 1
                        if echecs[slug] >= ECHECS_MAX_PAR_SOURCE:
                            _log.warning("Source '%s' abandonnee apres %d echecs de fiche",
                                         slug, echecs[slug])
                            del flux[slug]
                    if self._progres is not None:
                        await self._progres(avancement)
        finally:
            for generateur in flux.values():
                with contextlib.suppress(Exception):
                    await generateur.aclose()

    async def _traiter(self, slug: str, identifiant: str,
                       avancement: Avancement) -> bool | None:
        """Recupere, extrait et ecrit une recette.

        Rend True si elle decompte l'objectif, False si elle est conservee sans le decompter,
        None sur un echec de recuperation. Ne decomptent pas : une variante deja connue, une
        recette deja en stock, une recette secondaire (FR-010c) et une fiche ecartee. L'objectif
        porte sur la croissance du stock, pas sur le nombre de fiches lues.
        """
        source = self._sources[slug]
        try:
            brute = await source.recette(self._transport, identifiant)
        except SourceDesactivee:
            raise
        except (RequeteRefusee, OSError, ValueError) as e:
            avancement.echecs += 1
            _log.info("Fiche %s de '%s' illisible (%s)", identifiant, slug, e)
            return None

        try:
            extraite = extraction.extraire(brute, self._voc)
        except extraction.FicheInexploitable as e:
            avancement.echecs += 1
            _log.info("Fiche %s de '%s' inexploitable (%s)", identifiant, slug, e)
            return None

        # FR-010c : un appareil a source dediee servi par un catalogue generaliste.
        secondaire = (getattr(source, "appareil_dedie", None) is None
                      and extraite.appareil in self._appareils_dedies)
        extraite.appareil_secondaire = 1 if secondaire else 0

        statut, etat = await stockage.enregistrer(self._base, extraite)
        avancement.par_source[slug] = avancement.par_source.get(slug, 0) + 1
        if statut.startswith("ignoree"):
            avancement.doublons += 1
            return False
        if statut == "mise_a_jour":
            avancement.mises_a_jour += 1
            return False

        avancement.recuperees += 1
        if etat == "resolue":
            avancement.resolues += 1
        elif etat == "en_consolidation":
            avancement.en_consolidation += 1
        else:
            avancement.ecartees += 1
        if extraite.appareil:
            cle = extraite.appareil
            avancement.par_appareil[cle] = avancement.par_appareil.get(cle, 0) + 1
        if secondaire:
            avancement.secondaires += 1
            return False
        return etat != "ecartee"


# ---------------------------------------------------------------------------
# Persistance d'une campagne
# ---------------------------------------------------------------------------

async def en_cours(base: Any) -> dict[str, Any] | None:
    """Campagne active, s'il y en a une. Le 409 des routes s'appuie sur elle."""
    async with base.execute(
        "SELECT * FROM campagne WHERE etat = 'en_cours' ORDER BY id DESC LIMIT 1") as cur:
        ligne = await cur.fetchone()
    return dict(ligne) if ligne else None


async def ouvrir(base: Any, type_campagne: str, cible: int | None,
                 source_slug: str | None = None) -> str:
    """Cree la campagne et rend son identifiant. Leve si une campagne tourne deja."""
    if type_campagne not in stockage.TYPES_CAMPAGNE:
        raise ValueError(f"type de campagne inconnu : {type_campagne}")
    campagne_id = stockage.nouvel_id()
    await base.execute(
        "INSERT INTO campagne (id, type, source_slug, demarree_le, etat, cible)"
        " VALUES (?, ?, ?, ?, 'en_cours', ?)",
        (campagne_id, type_campagne, source_slug, stockage.maintenant(), cible))
    await base.commit()
    return campagne_id


async def avancer(base: Any, campagne_id: str, avancement: Avancement) -> None:
    """Reporte les compteurs en base, pour que la web UI et MQTT suivent la progression.

    `detail` porte le rapport complet, qui doit survivre a la cloture de la campagne.
    """
    await base.execute(
        "UPDATE campagne SET recuperees = ?, resolues = ?, echecs_consecutifs = ?, detail = ?"
        " WHERE id = ?",
        (avancement.recuperees, avancement.resolues, avancement.echecs,
         json.dumps(avancement.en_dict(), ensure_ascii=False), campagne_id))
    await base.commit()


async def cloturer(base: Any, campagne_id: str, etat: str,
                   avancement: Avancement | None = None) -> None:
    """Ferme la campagne. `etat` vaut `terminee`, `interrompue` ou `echouee`."""
    if etat not in stockage.ETATS_CAMPAGNE or etat == "en_cours":
        raise ValueError(f"etat de cloture invalide : {etat}")
    if avancement is not None:
        await avancer(base, campagne_id, avancement)
    await base.execute(
        "UPDATE campagne SET etat = ?, terminee_le = ? WHERE id = ?",
        (etat, stockage.maintenant(), campagne_id))
    await base.commit()
