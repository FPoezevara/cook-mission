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

_log = logger("bus")

PREFIXE_DECOUVERTE = "homeassistant"
PREFIXE_ETAT = "cook_mission"
SUJET_DISPONIBILITE = PREFIXE_ETAT + "/disponibilite"
SUJET_COMMANDE = PREFIXE_ETAT + "/commande"
SUJET_EVENEMENT = PREFIXE_ETAT + "/evenement"

ACTIONS = ("prechauffer", "exporter_lot", "generer", "publier_courses")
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


def payloads_decouverte(version: str = "0.1.0") -> dict[str, dict[str, Any]]:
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

    def __init__(self, version: str = "0.1.0") -> None:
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
