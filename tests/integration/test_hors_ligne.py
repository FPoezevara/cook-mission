"""Non-regression : aucun acces reseau pendant une generation (T088, principe III, SC-009).

La resolution de noms est coupee pendant tout le test. Une seule tentative de sortie vers un hote
nomme leve, donc le test echoue : c'est la seule facon de prouver qu'une route marquee « hors
ligne » au contrat l'est vraiment, plutot que de l'affirmer.

Les connexions par adresse litterale restent possibles, sinon le serveur de test lui-meme ne
pourrait pas tourner sur la boucle locale.
"""
from __future__ import annotations

import asyncio
import json
import socket
from pathlib import Path

import aiohttp
import pytest
from app import extraction, stockage, web
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]
FIXTURES = RACINE / "tests" / "fixtures" / "recettes" / "recettes.json"


class SortieInterdite(AssertionError):
    """Levee des qu'un nom d'hote est resolu : le test doit echouer, pas se rattraper."""


@pytest.fixture
def reseau_coupe(monkeypatch):
    """Coupe la resolution de noms. Les adresses litterales passent encore."""
    vrai = socket.getaddrinfo

    def getaddrinfo(hote, port, *args, **kwargs):
        try:
            socket.inet_aton(str(hote))
        except OSError as e:
            raise SortieInterdite(
                f"resolution de '{hote}' pendant une operation hors ligne") from e
        return vrai(hote, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return getaddrinfo


class CoreDouble:
    """Double du Core : la publication des courses passe par le Superviseur, pas par un nom."""

    def __init__(self):
        self.ajouts: list[str] = []

    async def lire_action(self, domaine, action, cible=None, donnees=None):
        return {(cible or {}).get("entity_id", "todo.liste_dachats"): {"items": []}}

    async def appeler_action(self, domaine, action, donnees=None):
        self.ajouts.append((donnees or {}).get("item", ""))


@pytest.fixture
async def service(tmp_path, reseau_coupe):
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    for brute in json.loads(FIXTURES.read_text())["recettes"]:
        await stockage.enregistrer(base, extraction.extraire(
            {cle: valeur for cle, valeur in brute.items() if not cle.startswith("_")}, voc))
    contexte = {"version": "0.6.0", "vocabulaire": voc, "base": base,
                "web": str(RACINE / "cook_mission" / "web"),
                "transport": None, "sources": [], "campagne": None, "serie": None,
                "bus": None, "core": CoreDouble(),
                "options": {"fenetre_non_repetition_jours": 28, "marge_restes": 1.25,
                            "todo_entity_id": "todo.liste_dachats"}}
    coureur = await web.demarrer(contexte, port=0)
    async with aiohttp.ClientSession(
            base_url=f"http://127.0.0.1:{contexte['port']}") as session:
        session.contexte = contexte
        yield session
    await coureur.cleanup()
    await base.close()


async def test_la_garde_du_test_fonctionne(reseau_coupe):
    """Sans cette verification, un test vert ne prouverait rien."""
    with pytest.raises(SortieInterdite):
        socket.getaddrinfo("marmiton.org", 443)
    assert socket.getaddrinfo("127.0.0.1", 80), "les adresses litterales passent"


async def test_generation_validation_et_courses_sans_reseau(service):
    async with service.get("/api/etat") as r:
        assert r.status == 200
    async with service.get("/api/recettes?limit=5") as r:
        assert r.status == 200
    async with service.post("/api/series", json={"nb_repas": 5, "convives": ["foyer"],
                                                 "graine": 99}) as r:
        assert r.status == 202
        lancee = await r.json()
    await asyncio.wait_for(asyncio.shield(service.contexte["serie"]["tache"]), timeout=30)

    async with service.get("/api/series/" + lancee["id"]) as r:
        serie = await r.json()
    assert len([repas for repas in serie["repas"] if repas["etat"] == "retenu"]) == 5

    async with service.post(f"/api/series/{lancee['id']}/repas/1/refus",
                            json={"motif": "pas_envie"}) as r:
        assert r.status == 200
    async with service.post(f"/api/series/{lancee['id']}/valider", json={}) as r:
        assert r.status == 200
        resultat = await r.json()
    assert resultat["etat"] == "validee"
    assert resultat["publiees"] == len(resultat["courses"])
    assert service.contexte["core"].ajouts


async def test_les_reglages_et_la_consolidation_sont_hors_ligne(service, tmp_path,
                                                                monkeypatch):
    monkeypatch.setenv("COOK_MISSION_CONSOLIDATION", str(tmp_path / "lots"))
    async with service.put("/api/reglages", json={"marge_restes": 1.4}) as r:
        assert r.status == 200
    async with service.get("/api/convives") as r:
        assert r.status == 200
    async with service.put("/api/convives/foyer/preferences",
                           json={"exclut": ["coriandre"]}) as r:
        assert r.status == 200
    async with service.get("/api/consolidation/lots") as r:
        assert r.status == 200
