"""Contrat de la couche HTTP (contracts/http-api.md).

Le serveur est demarre pour de vrai sur un port libre : c'est la seule facon de verifier que le
middleware est bien branche, ce qu'une construction d'application ne dit pas.
"""
from __future__ import annotations

from pathlib import Path

import aiohttp
import pytest
from aiohttp import web as aioweb
from app import ingredients, stockage, web

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture
async def service(tmp_path):
    voc = ingredients.charger(RACINE / "cook_mission" / "vocabulaire")
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    contexte = {"version": "0.1.0", "vocabulaire": voc, "base": base,
                "web": str(RACINE / "cook_mission" / "web")}
    coureur = await web.demarrer(contexte, port=0)
    async with aiohttp.ClientSession(
        base_url=f"http://127.0.0.1:{contexte['port']}"
    ) as session:
        yield session
    await coureur.cleanup()
    await base.close()


async def test_sante_rend_les_compteurs_et_le_vocabulaire(service):
    async with service.get("/api/sante") as r:
        assert r.status == 200
        corps = await r.json()
    assert corps["version"] == "0.1.0"
    assert corps["version_schema"] == stockage.VERSION_SCHEMA
    assert corps["vocabulaire"]["unites"] > 0
    assert corps["vocabulaire"]["ingredients"] > 0
    assert corps["stock"]["resolues"] == 0


async def test_chemin_ingress_restitue(service):
    async with service.get("/api/sante", headers={"X-Ingress-Path": "/abc/def"}) as r:
        assert (await r.json())["ingress_path"] == "/abc/def"


async def test_index_et_statiques_servis(service):
    async with service.get("/") as r:
        assert r.status == 200
        assert "text/html" in r.headers["Content-Type"]
    for fichier in ("style.css", "app.js"):
        async with service.get("/" + fichier) as r:
            assert r.status == 200, fichier


async def test_route_inconnue_rend_le_format_d_erreur_du_contrat(service):
    """Le middleware doit etre branche : c'est ce que ce test verifie reellement."""
    async with service.get("/api/inexistant") as r:
        assert r.status == 404
        assert r.headers["Content-Type"].startswith("application/json")
        corps = await r.json()
    assert set(corps) == {"erreur", "message", "details"}
    assert corps["erreur"] == "introuvable"


async def test_methode_refusee_sur_une_route_connue(service):
    """POST sur /api/sante tombe sur l'attrape-tout d'API, qui rend un 404 au format."""
    async with service.post("/api/sante") as r:
        assert r.status == 404
        corps = await r.json()
    assert corps["erreur"] == "introuvable"
    assert corps["details"]["chemin"] == "/api/sante"


async def test_statiques_inconnus_ne_passent_pas_par_le_format_d_api(service):
    """Un fichier absent reste un 404 du service statique : seul /api/ suit le contrat JSON."""
    async with service.get("/inexistant.css") as r:
        assert r.status == 404


async def test_erreur_metier_porte_son_code_et_ses_details():
    """ErreurMetier levee par un handler ressort au format du contrat, avec son statut."""
    async def casse(request):
        raise web.ErreurMetier("stock_insuffisant", "9 recettes eligibles", 422,
                               {"eligibles": 9})

    app = aioweb.Application(middlewares=[web.middleware_erreurs])
    app.router.add_get("/casse", casse)
    coureur = aioweb.AppRunner(app, access_log=None)
    await coureur.setup()
    site = aioweb.TCPSite(coureur, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        async with (aiohttp.ClientSession() as s,
                    s.get(f"http://127.0.0.1:{port}/casse") as r):
            assert r.status == 422
            corps = await r.json()
    finally:
        await coureur.cleanup()
    assert corps == {"erreur": "stock_insuffisant", "message": "9 recettes eligibles",
                     "details": {"eligibles": 9}}


async def test_exception_inattendue_rend_500_au_format():
    async def casse(request):
        raise ValueError("boum")

    app = aioweb.Application(middlewares=[web.middleware_erreurs])
    app.router.add_get("/casse", casse)
    coureur = aioweb.AppRunner(app, access_log=None)
    await coureur.setup()
    site = aioweb.TCPSite(coureur, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        async with (aiohttp.ClientSession() as s,
                    s.get(f"http://127.0.0.1:{port}/casse") as r):
            assert r.status == 500
            corps = await r.json()
    finally:
        await coureur.cleanup()
    assert corps["erreur"] == "erreur_interne" and corps["message"] == "boum"


# --- accord de version (T052, la mise a jour du Superviseur en depend) ---

def test_les_options_de_l_add_on_couvrent_les_reglages_bornes():
    """Un reglage sans option ni schema ne serait pilotable que depuis l'ecran."""
    import yaml
    from app import stockage
    config = yaml.safe_load((RACINE / "cook_mission" / "config.yaml").read_text("utf-8"))
    pilotables = {"marge_restes", "fenetre_non_repetition_jours", "cadence_par_source",
                  "duree_confort_min", "fenetre_plancher_jours"}
    # Decision du 5 decembre : les restes ne sont pas geres, la marge est neutre par defaut.
    assert config["options"]["marge_restes"] == 1.0
    assert pilotables <= set(stockage.BORNES_REGLAGES)
    manquantes = sorted(pilotables - set(config["options"]))
    assert not manquantes, f"options absentes de config.yaml : {manquantes}"
    assert not sorted(pilotables - set(config["schema"])), "schema incomplet"


def test_la_version_du_code_et_celle_de_config_yaml_concordent():
    """Un `config.yaml` en retard et le Superviseur ne propose aucune mise a jour."""
    from app.version import VERSION
    config = (RACINE / "cook_mission" / "config.yaml").read_text(encoding="utf-8")
    assert f'version: "{VERSION}"' in config, (
        f"config.yaml ne declare pas la version {VERSION}")


@pytest.mark.parametrize("chemin", ["CHANGELOG.md", "cook_mission/CHANGELOG.md"])
def test_le_changelog_documente_la_version_en_cours(chemin):
    """Celui de `cook_mission/` est le texte que le Superviseur affiche a la mise a jour.

    Il etait reste a la 0.1.0 pendant six versions : une mise a jour montrait le journal de la
    premiere installation.
    """
    from app.version import VERSION
    journal = (RACINE / chemin).read_text(encoding="utf-8")
    assert f"## {VERSION}" in journal
