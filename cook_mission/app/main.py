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
from .bus import publier_etats
from .sources import cookeo as source_cookeo
from .sources.base import ExecuteurAiohttp, Transport
from .version import VERSION

ATTENTES_RECONNEXION = (5, 15, 30, 60)

#: Cible d'une campagne de prechauffage lancee depuis le bouton MQTT, sans parametre.
PRECHAUFFAGE_DEFAUT = 50

#: Nombre de repas d'une generation lancee depuis MQTT sans parametre : une semaine.
REPAS_DEFAUT = 7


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


#: Intervalle entre deux reveils de la boucle de prechauffage.
PRECHAUFFAGE_INTERVALLE = 30 * 60

#: Un prechauffage ne ramene que de petits lots : il doit pouvoir ceder la main a tout moment.
PRECHAUFFAGE_LOT = 20

#: Au-dela de ce multiple du seuil de non-repetition, le stock est confortable et le prechauffage
#: ne sert plus a rien. En dessous, il travaille.
PRECHAUFFAGE_CONFORT = 2.0


async def boucle_prechauffage(contexte: dict[str, Any], arret: asyncio.Event,
                              intervalle: float = PRECHAUFFAGE_INTERVALLE,
                              lot: int = PRECHAUFFAGE_LOT) -> None:
    """Complete le stock entre deux usages, a cadence respectee, et cede la main a l'utilisateur.

    Le prechauffage ne se declenche que si le stock eligible est sous le confort, et jamais pendant
    qu'une campagne ou une serie tourne. Toute action de l'utilisateur l'interrompt, parce qu'il
    vaut mieux un stock incomplet qu'une attente (T083, FR-013).
    """
    log = journal.logger("prechauffage")
    while not arret.is_set():
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(arret.wait(), timeout=intervalle)
        if arret.is_set():
            return
        if contexte.get("campagne") or contexte.get("serie"):
            continue
        base = contexte["base"]
        fenetre = int((contexte.get("reglages") or {}).get("fenetre_non_repetition_jours", 28))
        compteurs = await stockage.compteurs_stock(base)
        seuil = await stockage.seuil_non_repetition(base, fenetre)
        if compteurs["eligibles"] >= seuil * PRECHAUFFAGE_CONFORT:
            continue
        try:
            vue = await web_ui.lancer_campagne(contexte, "prechauffage", lot, fond=True)
        except web_ui.ErreurMetier as e:
            log.info("Prechauffage differe : %s", e.erreur)
            continue
        log.info("Prechauffage %s lance : %d recettes eligibles pour un seuil de %d",
                 vue.get("id"), compteurs["eligibles"], seuil)


async def executer() -> None:
    log = journal.configurer()
    log.info("Cook Mission %s", VERSION)

    # 1. Vocabulaire d'abord : un defaut ici doit empecher le demarrage. La copie locale, sur le
    # volume persistant, recoit d'abord les entrees livrees avec cette version qui lui manquent.
    base_livree = os.environ.get("COOK_MISSION_VOCABULAIRE_BASE")
    local = os.environ.get("COOK_MISSION_VOCABULAIRE")
    if base_livree and local and pathlib.Path(base_livree) != pathlib.Path(local):
        try:
            ingredients.synchroniser(base_livree, local)
        except (OSError, ValueError) as e:
            log.error("Synchronisation du vocabulaire impossible : %s", e)
            raise SystemExit(1) from e
    try:
        vocabulaire = ingredients.charger()
    except ingredients.VocabulaireInvalide as e:
        log.error("Vocabulaire invalide, demarrage interrompu : %s", e)
        raise SystemExit(1) from e

    # 2. Base locale.
    base = await stockage.ouvrir()
    # Les libelles de categorie livres avec cette version profitent aux recettes deja en stock :
    # sans ca, une recette resterait « a traduire » alors que le vocabulaire sait la classer.
    classees = await stockage.appliquer_types_plat(base, vocabulaire)
    if classees:
        log.info("Types de plat renseignes au demarrage : %d recettes", classees)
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
        # `options` vient de config.yaml et sert de defaut ; `reglages` est le resultat de la
        # fusion avec ce que l'interface a change, recalcule a chaque ecriture.
        "options": {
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

    contexte["reglages"] = stockage.fusionner_reglages(
        contexte["options"], await stockage.reglages_persistes(base))
    log.info("Reglages effectifs : %s", ", ".join(
        f"{cle}={valeur}" for cle, valeur in sorted(contexte["reglages"].items())
        if not isinstance(valeur, dict)))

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
        if action == "regler":
            # Reglage depuis un `input_number` de Home Assistant. Le sens est unique : HA vers
            # l'add-on. Republier l'etat vers l'input_number creerait une boucle de retour, et
            # l'interface de l'add-on reste l'autre entree.
            cle, valeur = commande.get("cle"), commande.get("valeur")
            try:
                await stockage.ecrire_reglages(base, {cle: valeur})
            except (ValueError, KeyError) as e:
                log.warning("Reglage '%s' refuse : %s", cle, e)
                await bus.publier_evenement("commande_refusee", action=action,
                                            motif="reglage_invalide", cle=cle)
                return
            contexte["reglages"] = stockage.fusionner_reglages(
                contexte["options"], await stockage.reglages_persistes(base))
            log.info("Reglage '%s' porte a %r depuis Home Assistant", cle, valeur)
            return
        # Les autres actions arrivent avec leurs user stories.
        await bus.publier_evenement("commande_refusee", action=action,
                                    motif="non_implemente_en_0_1_0")

    bus.sur_commande(traiter)

    prechauffage = asyncio.create_task(boucle_prechauffage(contexte, arret),
                                       name="prechauffage")
    try:
        await boucle_mqtt(bus, base, arret,
                          fenetre_jours=contexte["reglages"]["fenetre_non_repetition_jours"])
    finally:
        prechauffage.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await prechauffage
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
