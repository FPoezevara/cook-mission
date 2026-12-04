"""Serveur de la web UI, servie en ingress par le Superviseur.

L'authentification est faite par Home Assistant en amont : aucune gestion de jeton ici. Le chemin
de base arrive dans l'en-tete `X-Ingress-Path` et est restitue au client, qui prefixe ses appels.
Format d'erreur et codes : contracts/http-api.md.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from aiohttp import web

from .journal import logger

_log = logger("web")

PORT = 8099

#: Cle typee du contexte applicatif (aiohttp recommande AppKey plutot qu'une chaine).
CONTEXTE = web.AppKey("contexte", dict)


class ErreurMetier(Exception):
    """Erreur metier portant un code machine. Le middleware la rend au format du contrat."""

    def __init__(self, erreur: str, message: str, statut: int = 422,
                 details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.erreur = erreur
        self.message_metier = message
        self.statut = statut
        self.details = details or {}


_CODES = {400: "requete_invalide", 404: "introuvable", 405: "methode_refusee",
          409: "conflit", 422: "contrainte_metier", 503: "indisponible"}


def _reponse_erreur(erreur: str, message: str, statut: int,
                    details: dict[str, Any] | None = None) -> web.Response:
    return web.json_response(
        {"erreur": erreur, "message": message, "details": details or {}}, status=statut)


@web.middleware
async def middleware_erreurs(request: web.Request, handler: Any) -> web.StreamResponse:
    """Uniformise toute sortie d'erreur sur le format {erreur, message, details}.

    Le second parametre doit s'appeler `handler` : aiohttp le passe en argument nomme.
    """
    try:
        return await handler(request)
    except ErreurMetier as e:
        return _reponse_erreur(e.erreur, e.message_metier, e.statut, e.details)
    except web.HTTPException as e:
        if e.status < 400:
            raise
        return _reponse_erreur(_CODES.get(e.status, "erreur"), e.reason or "erreur", e.status)
    except Exception as e:
        _log.exception("Erreur non geree sur %s %s", request.method, request.path)
        return _reponse_erreur("erreur_interne", str(e), 500)


async def _sante(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    from . import stockage
    compteurs = await stockage.compteurs_stock(contexte["base"])
    return web.json_response({
        "version": contexte["version"],
        "version_schema": stockage.VERSION_SCHEMA,
        "vocabulaire": {
            "unites": len(contexte["vocabulaire"].unites),
            "ingredients": len(contexte["vocabulaire"].ingredients),
        },
        "stock": compteurs,
        "ingress_path": request.headers.get("X-Ingress-Path", ""),
    })


async def _index(request: web.Request) -> web.StreamResponse:
    fichier = Path(request.app[CONTEXTE]["web"]) / "index.html"
    if not fichier.exists():
        raise ErreurMetier("web_absent", "Fichiers de la web UI introuvables", 503,
                           {"chemin": str(fichier)})
    return web.FileResponse(fichier)


async def _api_introuvable(request: web.Request) -> web.StreamResponse:
    """Attrape-tout des routes d'API inconnues.

    Sans lui, le service statique monte sur `/` repondrait a la place et rendrait un 404
    hors contrat, en `application/octet-stream`.
    """
    raise ErreurMetier("introuvable", f"Route d'API inconnue : {request.path}", 404,
                       {"chemin": request.path})


def construire(contexte: dict[str, Any]) -> web.Application:
    app = web.Application(middlewares=[middleware_erreurs])
    app[CONTEXTE] = contexte
    app.router.add_get("/api/sante", _sante)
    # L'attrape-tout d'API precede le service statique : l'ordre d'enregistrement decide.
    app.router.add_route("*", "/api/{reste:.*}", _api_introuvable)
    app.router.add_get("/", _index)
    racine = Path(contexte["web"])
    if racine.exists():
        app.router.add_static("/", racine, show_index=False)
    return app


async def demarrer(contexte: dict[str, Any], port: int | None = None) -> web.AppRunner:
    """Demarre le site. `port` a 0 fait choisir un port libre, ce qu'utilisent les tests."""
    app = construire(contexte)
    coureur = web.AppRunner(app, access_log=None)
    await coureur.setup()
    if port is None:
        port = int(os.environ.get("COOK_MISSION_PORT", PORT))
    site = web.TCPSite(coureur, "0.0.0.0", port)
    await site.start()
    effectif = site._server.sockets[0].getsockname()[1] if site._server else port
    contexte["port"] = effectif
    _log.info("Web UI en ecoute sur le port %s", effectif)
    return coureur
