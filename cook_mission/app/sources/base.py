"""Contrat commun aux adaptateurs de source : transport, cadence, robots.txt, coupe-circuit.

Les exigences viennent de FR-010 et de research.md R11, et le principe IV de la constitution les
rend non negociables : cadence limitee par source, `robots.txt` respecte, `Retry-After` honore,
en-tete `User-Agent` identifiant l'add-on et son depot, aucun contournement.

Le transport prend son horloge et sa fonction d'attente en parametres. C'est ce qui rend la cadence
et le coupe-circuit testables sans attendre reellement, et sans reseau.
"""
from __future__ import annotations

import asyncio
import time
import urllib.robotparser
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urljoin, urlparse

from ..journal import logger
from ..version import VERSION

_log = logger("sources")

#: Identifie l'add-on et son depot. C'est l'exigence du principe IV, et c'est aussi ce qui passe le
#: filtrage Cloudflare de la plateforme SEB (research.md R2).
def agent_utilisateur(version: str = VERSION) -> str:
    return f"CookMission/{version} (+https://github.com/FPoezevara/cook-mission)"


#: Nombre d'echecs consecutifs apres lequel une source est desactivee (research.md R11).
SEUIL_COUPE_CIRCUIT = 3

#: Plafond d'attente impose par un `Retry-After`, pour qu'une campagne ne reste pas bloquee.
RETRY_AFTER_MAX = 120.0

CADENCE_DEFAUT = 3.0


class SourceDesactivee(RuntimeError):
    """Levee quand le coupe-circuit d'une source est ouvert."""


class RequeteRefusee(RuntimeError):
    """Levee sur un refus definitif : statut d'erreur, ou chemin interdit par robots.txt."""

    def __init__(self, message: str, statut: int | None = None) -> None:
        super().__init__(message)
        self.statut = statut


@dataclass
class Reponse:
    statut: int
    corps: bytes
    entetes: dict[str, str] = field(default_factory=dict)


class Executeur(Protocol):
    """Execute une requete HTTP. Implemente par aiohttp en production, par un double en test."""

    async def __call__(self, methode: str, url: str, entetes: dict[str, str],
                       corps: bytes | None) -> Reponse:
        ...


@dataclass
class EtatSource:
    """Miroir en memoire de la table `source_etat`."""

    slug: str
    active: bool = True
    echecs_consecutifs: int = 0
    derniere_requete: float | None = None
    dernier_motif: str | None = None


class Transport:
    """Enveloppe les requetes d'une campagne : cadence par source, robots.txt, coupe-circuit."""

    def __init__(self, executeur: Executeur, version: str = VERSION,
                 cadences: dict[str, float] | None = None,
                 cadence_defaut: float = CADENCE_DEFAUT,
                 horloge: Callable[[], float] = time.monotonic,
                 dormir: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._executeur = executeur
        self._ua = agent_utilisateur(version)
        self._cadences = cadences or {}
        self._cadence_defaut = cadence_defaut
        self._horloge = horloge
        self._dormir = dormir
        self.etats: dict[str, EtatSource] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    # --- etat des sources ---

    def etat(self, slug: str) -> EtatSource:
        return self.etats.setdefault(slug, EtatSource(slug))

    def cadence(self, slug: str) -> float:
        return self._cadences.get(slug, self._cadence_defaut)

    def _succes(self, slug: str) -> None:
        etat = self.etat(slug)
        etat.echecs_consecutifs = 0
        etat.dernier_motif = None

    def _echec(self, slug: str, motif: str) -> None:
        etat = self.etat(slug)
        etat.echecs_consecutifs += 1
        etat.dernier_motif = motif
        if etat.echecs_consecutifs >= SEUIL_COUPE_CIRCUIT and etat.active:
            etat.active = False
            _log.warning("Source '%s' desactivee apres %d echecs consecutifs : %s",
                         slug, etat.echecs_consecutifs, motif)

    def reactiver(self, slug: str) -> None:
        """Referme le coupe-circuit. Appele a la demande, jamais automatiquement."""
        etat = self.etat(slug)
        etat.active = True
        etat.echecs_consecutifs = 0
        etat.dernier_motif = None

    # --- cadence ---

    async def _attendre_son_tour(self, slug: str) -> None:
        etat = self.etat(slug)
        if etat.derniere_requete is None:
            return
        reste = self.cadence(slug) - (self._horloge() - etat.derniere_requete)
        if reste > 0:
            await self._dormir(reste)

    # --- robots.txt ---

    async def robots_autorise(self, slug: str, url: str, respecte: bool = True) -> bool:
        """Verifie `robots.txt` pour l'hote de l'URL. Le resultat est mis en cache par hote.

        `respecte=False` est reserve aux sources qui ne sont pas des sites moissonnes : l'API privee
        du catalogue Cookeo n'a pas de `robots.txt` applicable (research.md R11).
        """
        if not respecte:
            return True
        hote = urlparse(url).netloc
        if hote not in self._robots:
            self._robots[hote] = await self._charger_robots(slug, url)
        parseur = self._robots[hote]
        if parseur is None:
            return True
        return parseur.can_fetch(self._ua, url)

    async def _charger_robots(self, slug: str,
                              url: str) -> urllib.robotparser.RobotFileParser | None:
        cible = urljoin(url, "/robots.txt")
        try:
            reponse = await self._requete_brute(slug, "GET", cible, {})
        except Exception as e:
            _log.info("robots.txt de %s illisible (%s), aucune restriction appliquee", cible, e)
            return None
        if reponse.statut >= 400:
            return None
        parseur = urllib.robotparser.RobotFileParser()
        parseur.parse(reponse.corps.decode("utf-8", "replace").splitlines())
        return parseur

    async def sitemaps_declares(self, slug: str, url: str) -> list[str]:
        """Sitemaps declares par le `robots.txt` de l'hote. Liste vide s'il n'en declare aucun.

        C'est la seule facon honnete d'enumerer un catalogue web : le site publie lui-meme la
        liste de ses pages a destination des robots. Construire des URL de recette a la main
        reviendrait a frapper au hasard chez quelqu'un d'autre.
        """
        hote = urlparse(url).netloc
        if hote not in self._robots:
            self._robots[hote] = await self._charger_robots(slug, url)
        parseur = self._robots[hote]
        if parseur is None:
            return []
        return list(parseur.site_maps() or [])

    # --- requetes ---

    async def _requete_brute(self, slug: str, methode: str, url: str,
                             entetes: dict[str, str], corps: bytes | None = None) -> Reponse:
        await self._attendre_son_tour(slug)
        self.etat(slug).derniere_requete = self._horloge()
        return await self._executeur(methode, url, {"User-Agent": self._ua, **entetes}, corps)

    async def _executer_comptabilise(self, slug: str, methode: str, url: str,
                                     entetes: dict[str, str],
                                     corps: bytes | None) -> Reponse:
        """Execute une requete en comptant une panne reseau comme un echec de source.

        Une connexion perdue ou un delai depasse ne rend aucun statut : sans ce comptage, une
        source injoignable au niveau TCP serait retentee indefiniment, alors que c'est exactement
        le cas pour lequel le coupe-circuit existe.
        """
        try:
            return await self._requete_brute(slug, methode, url, entetes, corps)
        except Exception as e:
            self._echec(slug, f"{type(e).__name__}: {e}")
            raise

    async def requete(self, slug: str, methode: str, url: str,
                      entetes: dict[str, str] | None = None, corps: bytes | None = None,
                      respecte_robots: bool = True) -> Reponse:
        """Execute une requete sous toutes les contraintes du principe IV.

        Un `Retry-After` est honore une fois, plafonne. Un statut d'erreur compte pour le
        coupe-circuit ; un 404 non, parce qu'une recette absente ne dit rien de la sante de la
        source.
        """
        etat = self.etat(slug)
        if not etat.active:
            raise SourceDesactivee(
                f"source '{slug}' desactivee ({etat.dernier_motif or 'motif inconnu'})")
        if not await self.robots_autorise(slug, url, respecte_robots):
            raise RequeteRefusee(f"robots.txt interdit {url}")

        reponse = await self._executer_comptabilise(slug, methode, url, entetes or {}, corps)

        if reponse.statut in (429, 503):
            attente = _retry_after(reponse.entetes)
            if attente is not None:
                _log.info("Source '%s' demande d'attendre %.0f s", slug, attente)
                await self._dormir(attente)
                reponse = await self._executer_comptabilise(
                    slug, methode, url, entetes or {}, corps)

        if reponse.statut == 404:
            self._succes(slug)
            raise RequeteRefusee(f"{url} introuvable", statut=404)
        if reponse.statut >= 400:
            self._echec(slug, f"HTTP {reponse.statut}")
            raise RequeteRefusee(f"{url} a repondu {reponse.statut}", statut=reponse.statut)

        self._succes(slug)
        return reponse


def _retry_after(entetes: dict[str, str]) -> float | None:
    brut = entetes.get("Retry-After") or entetes.get("retry-after")
    if not brut:
        return None
    try:
        return min(max(float(brut), 0.0), RETRY_AFTER_MAX)
    except ValueError:
        return None


class ExecuteurAiohttp:
    """Executeur de production : une session aiohttp partagee par toutes les sources.

    Le transport reste l'unique point de sortie reseau de l'application, ce qui garde la cadence
    et le coupe-circuit sur le chemin de toutes les requetes.
    """

    def __init__(self, session: Any, delai: float = 30.0) -> None:
        self._session = session
        self._delai = delai

    async def __call__(self, methode: str, url: str, entetes: dict[str, str],
                       corps: bytes | None) -> Reponse:
        async with self._session.request(methode, url, headers=entetes, data=corps,
                                         timeout=self._delai) as reponse:
            return Reponse(reponse.status, await reponse.read(), dict(reponse.headers))


class Source(Protocol):
    """Contrat d'un adaptateur de source.

    `respecte_robots` vaut False pour une API privee, qui n'est pas un site moissonne.
    `appareil_dedie` nomme l'appareil dont cette source est la source dediee, et porte la regle de
    routage exclusif du principe IV (FR-010b) : aujourd'hui seul le Cookeo en a une.
    """

    slug: str
    respecte_robots: bool
    appareil_dedie: str | None

    async def identifiants(self, transport: Transport, cible: int | None) -> Any:
        """Rend un iterable asynchrone d'identifiants de recettes a recuperer."""
        ...

    async def recette(self, transport: Transport, identifiant: str) -> dict[str, Any]:
        """Rend une recette brute normalisee, prete pour `extraction.py`."""
        ...
