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
from . import ingredients, journal, stockage
from . import web as web_ui

VERSION = "0.1.0"


ATTENTES_RECONNEXION = (5, 15, 30, 60)


async def publier_etats(bus: bus_mqtt.Bus, base: Any) -> dict[str, Any]:
    """Publie l'etat courant de toutes les entites. Rend les compteurs publies."""
    compteurs = await stockage.compteurs_stock(base)
    await bus.publier_etat("stock", compteurs["resolues"], compteurs)
    await bus.publier_etat("serie", "aucune", {})
    await bus.publier_etat("campagne", "aucune", {})
    await bus.publier_etat("consolidation", compteurs["lignes_en_attente"], {})
    await bus.publier_etat("alerte_stock", "OFF", {"resolues": compteurs["resolues"]})
    return compteurs


async def boucle_mqtt(bus: bus_mqtt.Bus, base: Any, arret: asyncio.Event,
                      attentes: tuple[int, ...] = ATTENTES_RECONNEXION) -> None:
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
                compteurs = await publier_etats(bus, base)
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
    contexte: dict[str, Any] = {
        "version": VERSION,
        "vocabulaire": vocabulaire,
        "base": base,
        "session": session,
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

    async def traiter(commande: dict[str, Any]) -> None:
        # Les actions sont implementees avec leurs user stories ; ici on trace la reception.
        log.info("Commande recue : %s", commande.get("action"))
        await bus.publier_evenement("commande_refusee", action=commande.get("action"),
                                    motif="non_implemente_en_0_1_0")

    bus.sur_commande(traiter)

    try:
        await boucle_mqtt(bus, base, arret)
    finally:
        log.info("Arret en cours")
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
