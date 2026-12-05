"""Publication MQTT : decouverte, etats, commandes et evenements.

La construction des charges utiles de decouverte est une fonction pure, pour etre testable sans
broker (tests/contract/test_mqtt.py).
"""
from __future__ import annotations

import json
import os
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from .journal import logger
from .version import VERSION

_log = logger("bus")

PREFIXE_DECOUVERTE = "homeassistant"
PREFIXE_ETAT = "cook_mission"
SUJET_DISPONIBILITE = PREFIXE_ETAT + "/disponibilite"
SUJET_COMMANDE = PREFIXE_ETAT + "/commande"
SUJET_EVENEMENT = PREFIXE_ETAT + "/evenement"

ACTIONS = ("prechauffer", "exporter_lot", "generer", "publier_courses", "regler")
EVENEMENTS = ("serie_proposee", "serie_validee", "courses_publiees", "campagne_terminee",
              "source_desactivee", "alerte_stock", "commande_refusee")

# objet -> (composant, nom affiche, icone, options propres au composant)
ENTITES: dict[str, tuple[str, str, str, dict[str, Any]]] = {
    "stock": ("sensor", "Stock de recettes", "mdi:book-open-variant",
              {"unit_of_measurement": "recettes", "state_class": "measurement"}),
    "serie": ("sensor", "Serie en cours", "mdi:silverware-fork-knife", {}),
    "campagne": ("sensor", "Campagne", "mdi:cloud-download-outline", {}),
    "consolidation": ("sensor", "Lignes a consolider", "mdi:text-search",
                      {"unit_of_measurement": "lignes", "state_class": "measurement"}),
    "alerte_stock": ("binary_sensor", "Alerte de stock", "mdi:alert-outline",
                     {"device_class": "problem"}),
    "prechauffer": ("button", "Prechauffer le stock", "mdi:play-circle-outline", {}),
    "exporter_lot": ("button", "Exporter un lot", "mdi:tray-arrow-down", {}),
}


def attributs_stock(compteurs: dict[str, Any], seuil: int) -> dict[str, Any]:
    """Attributs de `sensor.cook_mission_stock` (contracts/mqtt.md). Fonction pure."""
    return {
        "brutes": compteurs.get("brutes", 0),
        "en_consolidation": compteurs.get("en_consolidation", 0),
        "ecartees": compteurs.get("ecartees", 0),
        "eligibles": compteurs.get("eligibles", 0),
        "par_appareil": compteurs.get("par_appareil", {}),
        "seuil_non_repetition": seuil,
    }


def attributs_campagne(vue: dict[str, Any] | None) -> dict[str, Any]:
    """Attributs de `sensor.cook_mission_campagne`. `None` rend l'etat au repos."""
    if not vue:
        return {"type": None, "cible": None, "recuperees": 0, "resolues": 0,
                "sources": [], "demarree_le": None}
    plan = vue.get("plan") or {}
    sources = sorted({*plan.get("generalistes", []), *(plan.get("dediees") or {}).values()}) \
        or sorted(vue.get("par_source") or {})
    return {
        "type": vue.get("type"),
        "cible": vue.get("cible"),
        "recuperees": vue.get("recuperees", 0),
        "resolues": vue.get("resolues", 0),
        "secondaires": vue.get("secondaires", 0),
        "sources": sources,
        "reports": vue.get("reports", []),
        "demarree_le": vue.get("demarree_le"),
    }


def attributs_serie(vue: dict[str, Any] | None) -> dict[str, Any]:
    """Attributs de `sensor.cook_mission_serie` (contracts/mqtt.md). `None` rend l'etat au repos.

    `repas` est une liste de titres avec leur appareil : le capteur sert a lire la semaine d'un
    coup d'oeil depuis un tableau de bord, pas a rejouer la serie.
    """
    if not vue:
        return {"id": None, "nb_repas_demande": None, "convives": [], "repas": [],
                "relachements": [], "repartition": {}, "equilibre": {}}
    retenus = [repas for repas in vue.get("repas") or [] if repas["etat"] == "retenu"]
    return {
        "id": vue.get("id"),
        "nb_repas_demande": vue.get("nb_repas_demande"),
        "convives": vue.get("convives") or [],
        "repas": [f"{repas['recette']['titre']} ({repas['recette']['appareil']})"
                  for repas in retenus],
        "relachements": [r.get("contrainte") for r in vue.get("relachements") or []],
        "repartition": vue.get("repartition") or {},
        "equilibre": vue.get("equilibre") or {},
    }


def attributs_alerte(compteurs: dict[str, Any], seuil: int) -> dict[str, Any]:
    """Attributs de `binary_sensor.cook_mission_alerte_stock`."""
    return {"resolues": compteurs.get("resolues", 0), "eligibles": compteurs.get("eligibles", 0),
            "seuil_non_repetition": seuil}


def appareil(version: str) -> dict[str, Any]:
    return {
        "identifiers": ["cook_mission"],
        "name": "Cook Mission",
        "manufacturer": "FPoezevara",
        "model": "Add-on Home Assistant",
        "sw_version": version,
    }


def sujet_etat(objet: str) -> str:
    return f"{PREFIXE_ETAT}/{objet}/etat"


def sujet_attributs(objet: str) -> str:
    return f"{PREFIXE_ETAT}/{objet}/attributs"


def payloads_decouverte(version: str = VERSION) -> dict[str, dict[str, Any]]:
    """Rend {sujet de configuration: charge utile} pour les sept entites. Fonction pure."""
    dev = appareil(version)
    sorties: dict[str, dict[str, Any]] = {}
    for objet, (composant, nom, icone, extras) in ENTITES.items():
        charge: dict[str, Any] = {
            "name": nom,
            "unique_id": f"cook_mission_{objet}",
            "object_id": f"cook_mission_{objet}",
            "icon": icone,
            "availability_topic": SUJET_DISPONIBILITE,
            "payload_available": "online",
            "payload_not_available": "offline",
            "device": dev,
        }
        if composant == "button":
            charge["command_topic"] = SUJET_COMMANDE
            charge["payload_press"] = json.dumps({"action": objet}, separators=(",", ":"))
        else:
            charge["state_topic"] = sujet_etat(objet)
            charge["json_attributes_topic"] = sujet_attributs(objet)
        if composant == "binary_sensor":
            charge["payload_on"] = "ON"
            charge["payload_off"] = "OFF"
        charge.update(extras)
        sujet = f"{PREFIXE_DECOUVERTE}/{composant}/cook_mission/{objet}/config"
        sorties[sujet] = charge
    return sorties


class Bus:
    """Enveloppe aiomqtt. Importe aiomqtt paresseusement, pour que les tests de contrat
    puissent utiliser payloads_decouverte sans la dependance."""

    def __init__(self, version: str = VERSION) -> None:
        self.version = version
        self._client: Any = None
        self._gestionnaire: Callable[[dict[str, Any]], Awaitable[None]] | None = None

    def sur_commande(self, gestionnaire: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self._gestionnaire = gestionnaire

    def _parametres(self) -> dict[str, Any]:
        return {
            "hostname": os.environ.get("COOK_MISSION_MQTT_HOTE", "core-mosquitto"),
            "port": int(os.environ.get("COOK_MISSION_MQTT_PORT", "1883")),
            "username": os.environ.get("COOK_MISSION_MQTT_UTILISATEUR") or None,
            "password": os.environ.get("COOK_MISSION_MQTT_MOTDEPASSE") or None,
        }

    async def __aenter__(self) -> Bus:
        import aiomqtt

        p = self._parametres()
        self._client = aiomqtt.Client(
            will=aiomqtt.Will(SUJET_DISPONIBILITE, b"offline", qos=1, retain=True), **p)
        await self._client.__aenter__()
        _log.info("MQTT connecte a %s:%s", p["hostname"], p["port"])
        for sujet, charge in payloads_decouverte(self.version).items():
            await self._client.publish(sujet, json.dumps(charge, ensure_ascii=False),
                                       qos=1, retain=True)
        await self._client.publish(SUJET_DISPONIBILITE, "online", qos=1, retain=True)
        await self._client.subscribe(SUJET_COMMANDE, qos=1)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._client is None:
            return
        try:
            await self._client.publish(SUJET_DISPONIBILITE, "offline", qos=1, retain=True)
        finally:
            await self._client.__aexit__(*exc)
            self._client = None

    async def publier_etat(self, objet: str, etat: Any,
                           attributs: dict[str, Any] | None = None) -> None:
        if self._client is None:
            return
        await self._client.publish(sujet_etat(objet), str(etat), qos=1, retain=True)
        if attributs is not None:
            await self._client.publish(sujet_attributs(objet),
                                       json.dumps(attributs, ensure_ascii=False),
                                       qos=1, retain=True)

    async def publier_evenement(self, type_evenement: str, **champs: Any) -> None:
        if self._client is None:
            return
        if type_evenement not in EVENEMENTS:
            _log.warning("Evenement inconnu ignore : %s", type_evenement)
            return
        charge = {"type": type_evenement,
                  "horodatage": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  **champs}
        await self._client.publish(SUJET_EVENEMENT, json.dumps(charge, ensure_ascii=False), qos=1)

    async def ecouter(self) -> None:
        """Boucle de reception des commandes. Une action inconnue est journalisee et ignoree."""
        if self._client is None:
            return
        async for message in self._client.messages:
            try:
                charge = json.loads(message.payload.decode())
            except (ValueError, UnicodeDecodeError):
                _log.warning("Commande illisible ignoree sur %s", message.topic)
                continue
            action = charge.get("action") if isinstance(charge, dict) else None
            if action not in ACTIONS:
                _log.warning("Action inconnue ignoree : %r", action)
                continue
            if self._gestionnaire is None:
                _log.warning("Aucun gestionnaire de commande, action '%s' ignoree", action)
                continue
            try:
                await self._gestionnaire(charge)
            except Exception:
                _log.exception("Echec du traitement de la commande '%s'", action)


def _stockage() -> Any:
    """Import tardif : `stockage` n'a pas besoin du bus, et le bus n'a besoin de lui qu'ici."""
    from . import stockage

    return stockage


async def publier_etats(bus: Bus, base: Any, fenetre_jours: int = 28,
                        alerter: bool = False) -> dict[str, Any]:
    """Publie l'etat courant de toutes les entites. Rend les compteurs publies.

    `alerter` fait aussi partir l'evenement `alerte_stock` quand le stock est sous le seuil. Il
    n'est vrai qu'aux moments ou l'alerte a un sens, c'est-a-dire apres un changement de stock :
    une alerte republiee a chaque reconnexion MQTT serait du bruit.
    """
    compteurs = await _stockage().compteurs_stock(base)
    seuil = await _stockage().seuil_non_repetition(base, fenetre_jours)
    sous_le_seuil = compteurs["eligibles"] < seuil
    await bus.publier_etat("stock", compteurs["resolues"],
                           attributs_stock(compteurs, seuil))
    await bus.publier_etat("serie", "aucune", attributs_serie(None))
    await bus.publier_etat("campagne", "aucune", attributs_campagne(None))
    await bus.publier_etat("consolidation", compteurs["lignes_en_attente"], {})
    await bus.publier_etat("alerte_stock", "ON" if sous_le_seuil else "OFF",
                           attributs_alerte(compteurs, seuil))
    if alerter and sous_le_seuil:
        # FR-035 : avertir avant que la fenetre ne commence a etre relachee, et non apres.
        await bus.publier_evenement("alerte_stock", **attributs_alerte(compteurs, seuil))
    return compteurs
