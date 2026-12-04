"""Acces au Core de Home Assistant par le proxy du Superviseur.

Appel d'action par REST, lecture d'action a reponse par le proxy WebSocket. Le jeton est
`SUPERVISOR_TOKEN`, fourni a l'add-on des lors que `homeassistant_api: true` (research.md R6).
"""
from __future__ import annotations

import json
import os
from typing import Any

import aiohttp

from .journal import logger

_log = logger("ha")

BASE_REST = "http://supervisor/core/api"
BASE_WS = "ws://supervisor/core/websocket"


class CoreIndisponible(RuntimeError):
    pass


def _jeton() -> str:
    jeton = os.environ.get("SUPERVISOR_TOKEN")
    if not jeton:
        raise CoreIndisponible(
            "SUPERVISOR_TOKEN absent. Verifiez 'homeassistant_api: true' dans config.yaml.")
    return jeton


def _entetes() -> dict[str, str]:
    return {"Authorization": f"Bearer {_jeton()}", "Content-Type": "application/json"}


class Core:
    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def appeler_action(self, domaine: str, action: str,
                             donnees: dict[str, Any] | None = None) -> Any:
        """Appelle une action sans reponse, par exemple todo.add_item."""
        url = f"{BASE_REST}/services/{domaine}/{action}"
        async with self._session.post(url, headers=_entetes(),
                                      json=donnees or {}) as reponse:
            corps = await reponse.text()
            if reponse.status >= 400:
                raise CoreIndisponible(
                    f"{domaine}.{action} a repondu {reponse.status} : {corps[:200]}")
            return json.loads(corps) if corps.strip().startswith(("{", "[")) else corps

    async def lire_action(self, domaine: str, action: str,
                          cible: dict[str, Any] | None = None,
                          donnees: dict[str, Any] | None = None) -> Any:
        """Appelle une action a reponse, par exemple todo.get_items, par le proxy WebSocket.

        Le proxy REST du Superviseur ne transmet pas toujours la reponse d'action : le chemin
        WebSocket est le chemin principal retenu (research.md R6).
        """
        async with self._session.ws_connect(BASE_WS, heartbeat=30) as ws:
            bonjour = await ws.receive_json()
            if bonjour.get("type") != "auth_required":
                raise CoreIndisponible(f"reponse inattendue du proxy WebSocket : {bonjour!r}")
            await ws.send_json({"type": "auth", "access_token": _jeton()})
            resultat = await ws.receive_json()
            if resultat.get("type") != "auth_ok":
                raise CoreIndisponible(f"authentification WebSocket refusee : {resultat!r}")
            await ws.send_json({
                "id": 1,
                "type": "call_service",
                "domain": domaine,
                "service": action,
                "target": cible or {},
                "service_data": donnees or {},
                "return_response": True,
            })
            while True:
                message = await ws.receive_json()
                if message.get("id") != 1:
                    continue
                if not message.get("success", False):
                    raise CoreIndisponible(
                        f"{domaine}.{action} a echoue : {message.get('error')!r}")
                return (message.get("result") or {}).get("response")

    async def etat_entite(self, entity_id: str) -> dict[str, Any] | None:
        async with self._session.get(f"{BASE_REST}/states/{entity_id}",
                                     headers=_entetes()) as reponse:
            if reponse.status == 404:
                return None
            if reponse.status >= 400:
                raise CoreIndisponible(f"lecture de {entity_id} : {reponse.status}")
            return await reponse.json()
