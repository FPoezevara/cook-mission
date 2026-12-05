"""Amorcage de bout en bout sur fixtures locales (T042), sans reseau.

Le chemin complet est exerce : adaptateur Cookeo reel -> extraction -> machine a etats ->
base, pilote par la route `POST /api/campagnes`. Le transport rend les fiches de
`tests/fixtures/sources/`, aucune socket ne s'ouvre vers l'exterieur.

Les deux proprietes verifiees ici sont celles du routage (FR-010b, FR-010c) : le Cookeo est servi
par sa source dediee, et une recette Cookeo rapportee par un catalogue generaliste est conservee
marquee, sans decompter l'objectif.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest
from app import stockage, web
from app.ingredients import charger
from app.sources.base import Reponse, Transport
from app.sources.cookeo import BASE, SourceCookeo

RACINE = Path(__file__).resolve().parents[2]
FIXTURES = RACINE / "tests" / "fixtures" / "sources"
FICHES = ["plat", "dessert", "repos", "parts_aberrantes"]


async def _ne_dort_pas(_):
    return None


class TransportFixtures:
    """Executeur hors ligne : la recherche rend des identifiants, le detail rend une fixture.

    Chaque identifiant demande recoit une fixture differente, et son `groupingId` est reecrit
    pour que la deduplication par variante ne les confonde pas.
    """

    def __init__(self, nb=8):
        self._nb = nb
        self.fiches = {}
        for i in range(nb):
            fiche = json.loads((FIXTURES / f"cookeo-{FICHES[i % len(FICHES)]}.json").read_text())
            fiche["groupingId"] = {"functionalId": f"G{i}"}
            fiche["fid"] = {"functionalId": str(1000 + i)}
            fiche["title"] = f"{fiche.get('title', 'Recette')} {i}"
            self.fiches[str(1000 + i)] = fiche
        self.appels = []

    async def __call__(self, methode, url, entetes, corps):
        self.appels.append((methode, url))
        if methode == "POST":
            charge = {"page": {"totalPages": 1, "totalElements": self._nb},
                      "content": [{"identifier": {"functionalId": fid}}
                                  for fid in self.fiches]}
            return Reponse(200, json.dumps(charge).encode(), {})
        for fid, fiche in self.fiches.items():
            if f"/{fid}/" in url:
                return Reponse(200, json.dumps(fiche).encode(), {})
        return Reponse(404, b"{}", {})


class CatalogueGeneraliste:
    """Double d'un catalogue web : toutes ses recettes parlent du Cookeo."""

    slug = "marmiton"
    respecte_robots = True
    appareil_dedie = None

    def __init__(self, nb=4):
        self._nb = nb

    async def identifiants(self, transport, cible=None):
        for i in range(self._nb):
            yield f"recette-{i}"

    async def recette(self, transport, identifiant):
        return {
            "source_slug": self.slug,
            "url_canonique": f"https://marmiton.org/{identifiant}",
            "titre": f"Poulet au cookeo {identifiant}",
            "etapes": ["Lancer la cuisson sous pression au cookeo."],
            "parts": 4, "parts_supposees": 0, "type_plat": "plat",
            "lignes": [{"texte_source": "2 blancs de poulet"},
                       {"texte_source": "150 g de riz"},
                       {"texte_source": "1 oignon"}],
        }


@pytest.fixture
async def service(tmp_path):
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    executeur = TransportFixtures()
    contexte = {
        "version": "0.1.0", "vocabulaire": voc, "base": base,
        "web": str(RACINE / "cook_mission" / "web"),
        "transport": Transport(executeur, horloge=lambda: 0.0, dormir=_ne_dort_pas),
        "sources": [SourceCookeo(cle="cle-de-test"), CatalogueGeneraliste()],
        "campagne": None, "bus": None,
        "reglages": {"fenetre_non_repetition_jours": 28, "marge_restes": 1.25},
    }
    coureur = await web.demarrer(contexte, port=0)
    async with aiohttp.ClientSession(
            base_url=f"http://127.0.0.1:{contexte['port']}") as session:
        session.contexte = contexte
        session.executeur = executeur
        yield session
    await coureur.cleanup()
    await base.close()


async def _amorcer(service, cible):
    async with service.post("/api/campagnes",
                            json={"type": "amorcage", "cible": cible}) as r:
        assert r.status == 202
        lancee = await r.json()
    courante = service.contexte["campagne"]
    if courante:
        await asyncio.wait_for(asyncio.shield(courante["tache"]), timeout=20)
    async with service.get("/api/campagnes/" + lancee["id"]) as r:
        return lancee, await r.json()


async def test_amorcage_hors_ligne_remplit_le_stock(service):
    lancee, fin = await _amorcer(service, 10)
    assert lancee["plan"]["dediees"] == {"cookeo": "cookeo"}
    assert fin["etat"] == "terminee"

    async with service.get("/api/etat") as r:
        etat = await r.json()
    assert etat["stock"]["resolues"] >= 1
    assert etat["campagne_en_cours"] is None
    # Aucune requete vers autre chose que la plateforme SEB : le generaliste est un double.
    assert all(url.startswith(BASE) for _, url in service.executeur.appels)


async def test_quota_du_cookeo_servi_par_sa_source_dediee(service):
    lancee, _ = await _amorcer(service, 10)
    parts = {slug: part for slug, _, part, actif in stockage.APPAREILS_DEFAUT if actif}
    assert lancee["plan"]["par_appareil"]["cookeo"] == round(parts["cookeo"] * 10)
    async with service.get("/api/recettes?appareil=cookeo") as r:
        cookeo = await r.json()
    dediees = [r for r in cookeo["recettes"] if r["source_slug"] == "cookeo"]
    assert dediees
    assert all(r["appareil_secondaire"] == 0 for r in dediees)


async def test_recette_cookeo_d_un_generaliste_marquee_et_hors_decompte(service):
    _, fin = await _amorcer(service, 10)
    assert fin["secondaires"] >= 1
    async with service.get("/api/recettes?appareil=cookeo") as r:
        recettes = (await r.json())["recettes"]
    secondaires = [r for r in recettes if r["source_slug"] == "marmiton"]
    assert secondaires
    assert all(r["appareil_secondaire"] == 1 for r in secondaires)
    # Hors decompte : les secondaires ne sont pas comptees dans les recuperees utiles.
    async with service.get("/api/recettes?eligible=1") as r:
        eligibles = await r.json()
    assert all(r["appareil_secondaire"] == 0 for r in eligibles["recettes"])


async def test_variante_deja_connue_ne_gonfle_ni_le_stock_ni_l_objectif(service):
    """Deux fiches du meme `groupingId` sont la meme recette : une seule entree, un seul decompte.

    Le catalogue publie les variantes 2, 4 et 6 personnes sous un meme groupe ; l'URL canonique
    etant derivee de ce groupe, la seconde fiche met a jour la premiere. Elle ne doit pas
    decompter l'objectif une seconde fois, sinon une campagne s'arreterait avant d'avoir fait
    croitre le stock du compte demande.
    """
    executeur = service.executeur
    doublon = dict(executeur.fiches["1000"])
    doublon["fid"] = {"functionalId": "9999"}
    executeur.fiches["9999"] = doublon

    _, fin = await _amorcer(service, 40)
    assert fin["mises_a_jour"] >= 1
    async with service.get("/api/recettes?limit=200") as r:
        recettes = (await r.json())["recettes"]
    cookeo = [r for r in recettes if r["source_slug"] == "cookeo"]
    assert len(cookeo) == len({r["id"] for r in cookeo})
    assert len(cookeo) == len(executeur.fiches) - 1
