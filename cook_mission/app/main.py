"""Orchestration de l'add-on.

Ordre de demarrage, qui n'est pas negociable : le vocabulaire est charge et valide avant tout le
reste, parce qu'un vocabulaire incoherent rendrait fausses toutes les sorties suivantes.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
import pathlib
import signal
from typing import Any

import aiohttp

from . import bus as bus_mqtt
from . import ha, ingredients, journal, stockage
from . import sources as registre_sources
from . import web as web_ui
from .sources import cookeo as source_cookeo
from .sources.base import ExecuteurAiohttp, Transport
from .version import VERSION

ATTENTES_RECONNEXION = (5, 15, 30, 60)

#: Cible d'une campagne de prechauffage lancee depuis le bouton MQTT, sans parametre.
PRECHAUFFAGE_DEFAUT = 50

#: Nombre de repas d'une generation lancee depuis MQTT sans parametre : une semaine.
REPAS_DEFAUT = 7


async def publier_etats(bus: bus_mqtt.Bus, base: Any, fenetre_jours: int = 28) -> dict[str, Any]:
    """Publie l'etat courant de toutes les entites. Rend les compteurs publies."""
    compteurs = await stockage.compteurs_stock(base)
    seuil = await stockage.seuil_non_repetition(base, fenetre_jours)
    sous_le_seuil = compteurs["eligibles"] < seuil
    await bus.publier_etat("stock", compteurs["resolues"],
                           bus_mqtt.attributs_stock(compteurs, seuil))
    await bus.publier_etat("serie", "aucune", bus_mqtt.attributs_serie(None))
    await bus.publier_etat("campagne", "aucune", bus_mqtt.attributs_campagne(None))
    await bus.publier_etat("consolidation", compteurs["lignes_en_attente"], {})
    await bus.publier_etat("alerte_stock", "ON" if sous_le_seuil else "OFF",
                           bus_mqtt.attributs_alerte(compteurs, seuil))
    return compteurs


async def boucle_mqtt(bus: bus_mqtt.Bus, base: Any, arret: asyncio.Event,
                      attentes: tuple[int, ...] = ATTENTES_RECONNEXION,
                      fenetre_jours: int = 28) -> None:
    """Tient la connexion MQTT, avec reconnexion a delai croissant.

    Le broker n'est pas une dependance dure : la web UI et la base continuent de servir sans lui.
    Une panne de Mosquitto ne doit pas faire tomber l'add-on en boucle de redemarrage.
    """
    log = journal.logger("mqtt")
    tentative = 0
    while not arret.is_set():
        try:
            async with bus:
                tentative = 0
                compteurs = await publier_etats(bus, base, fenetre_jours)
                ecoute = asyncio.create_task(bus.ecouter())
                log.info("Pret. Stock : %d recettes resolues.", compteurs["resolues"])
                attente_arret = asyncio.create_task(arret.wait())
                await asyncio.wait({ecoute, attente_arret},
                                   return_when=asyncio.FIRST_COMPLETED)
                for tache in (ecoute, attente_arret):
                    tache.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await tache
                if arret.is_set():
                    return
                log.warning("Connexion MQTT interrompue, reconnexion")
        except Exception as e:
            delai = attentes[min(tentative, len(attentes) - 1)]
            tentative += 1
            log.warning("MQTT injoignable (%s: %s). Nouvelle tentative dans %d s. "
                        "La web UI reste disponible.", type(e).__name__, e, delai)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(arret.wait(), timeout=delai)


async def executer() -> None:
    log = journal.configurer()
    log.info("Cook Mission %s", VERSION)

    # 1. Vocabulaire d'abord : un defaut ici doit empecher le demarrage.
    try:
        vocabulaire = ingredients.charger()
    except ingredients.VocabulaireInvalide as e:
        log.error("Vocabulaire invalide, demarrage interrompu : %s", e)
        raise SystemExit(1) from e

    # 2. Base locale.
    base = await stockage.ouvrir()
    somme = await stockage.somme_parts_cibles(base)
    if abs(somme - 1.0) > 0.01:
        log.warning("Somme des parts cibles des appareils actifs : %.2f, attendu 1,00", somme)

    session = aiohttp.ClientSession()
    cadence = float(os.environ.get("COOK_MISSION_CADENCE") or 3.0)
    transport = Transport(ExecuteurAiohttp(session), VERSION,
                          cadences={source_cookeo.SLUG: source_cookeo.CADENCE},
                          cadence_defaut=cadence)
    sources = registre_sources.toutes()
    log.info("Sources : %s", ", ".join(s.slug for s in sources))
    contexte: dict[str, Any] = {
        "version": VERSION,
        "vocabulaire": vocabulaire,
        "base": base,
        "session": session,
        "transport": transport,
        "core": ha.Core(session),
        "sources": sources,
        "campagne": None,
        "bus": None,
        "reglages": {
            "marge_restes": float(os.environ.get("COOK_MISSION_MARGE_RESTES") or 1.25),
            "fenetre_non_repetition_jours": int(
                os.environ.get("COOK_MISSION_FENETRE_JOURS") or 28),
            "cadence_par_source": cadence,
            "todo_entity_id": os.environ.get("COOK_MISSION_TODO_ENTITY") or "todo.liste_dachats",
        },
        "web": os.environ.get(
            "COOK_MISSION_WEB", str(pathlib.Path(__file__).resolve().parent.parent / "web")),
    }

    arret = asyncio.Event()
    boucle = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            boucle.add_signal_handler(sig, arret.set)

    coureur = await web_ui.demarrer(contexte)

    bus = bus_mqtt.Bus(VERSION)
    contexte["bus"] = bus

    async def traiter(commande: dict[str, Any]) -> None:
        action = commande.get("action")
        log.info("Commande recue : %s", action)
        if action == "prechauffer":
            try:
                vue = await web_ui.lancer_campagne(
                    contexte, "prechauffage",
                    int(commande.get("cible") or PRECHAUFFAGE_DEFAUT))
            except web_ui.ErreurMetier as e:
                await bus.publier_evenement("commande_refusee", action=action, motif=e.erreur)
                return
            await bus.publier_etat("campagne", "en_cours",
                                   bus_mqtt.attributs_campagne(vue))
            return
        if action == "generer":
            # Sans convives dans la commande, tous les convives actifs sont retenus : un bouton
            # dans Home Assistant n'a pas de formulaire.
            try:
                vue = await web_ui.lancer_serie(
                    contexte, commande.get("nb_repas") or REPAS_DEFAUT,
                    commande.get("convives"), commande.get("graine"))
            except web_ui.ErreurMetier as e:
                await bus.publier_evenement("commande_refusee", action=action, motif=e.erreur)
                return
            await bus.publier_etat("serie", "en_cours", bus_mqtt.attributs_serie(vue))
            return
        # Les autres actions arrivent avec leurs user stories.
        await bus.publier_evenement("commande_refusee", action=action,
                                    motif="non_implemente_en_0_1_0")

    bus.sur_commande(traiter)

    try:
        await boucle_mqtt(bus, base, arret,
                          fenetre_jours=contexte["reglages"]["fenetre_non_repetition_jours"])
    finally:
        log.info("Arret en cours")
        courante = contexte.get("campagne")
        if courante:
            courante["arret"].set()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(courante["tache"], timeout=20)
        await coureur.cleanup()
        await session.close()
        await base.close()
        log.info("Arrete proprement")


def main() -> None:
    try:
        asyncio.run(executer())
    except KeyboardInterrupt:  # pragma: no cover
        pass


if __name__ == "__main__":
    main()
