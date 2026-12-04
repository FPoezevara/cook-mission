"""Amorcage par un catalogue web, de bout en bout et hors ligne (T031, T042).

C'est le chemin de production des appareils sans source dediee : sitemap declare par le site,
page lue par `recipe-scrapers`, tags deduits par les regles, recette ecrite en base. Le transport
rend les fixtures ecrites a la main de `tests/fixtures/web/`.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import aiohttp
import pytest
from app import stockage, web
from app.ingredients import charger
from app.sources.base import Reponse, Transport
from app.sources.web import Catalogue, SourceWeb

RACINE = Path(__file__).resolve().parents[2]
FIXTURES = RACINE / "tests" / "fixtures" / "web"

CATALOGUE = Catalogue(slug="exemple", hote="exemple.test",
                      motif_recette=r"/recettes/recette[_-]", scraper_dedie=False)


async def _ne_dort_pas(_):
    return None


class Reseau:
    """Sert robots.txt, les deux sitemaps et la meme page de recette pour toute URL de recette."""

    def __init__(self):
        self.appels = []

    async def __call__(self, methode, url, entetes, corps):
        self.appels.append(url)
        if url.endswith("/robots.txt"):
            return Reponse(200, b"User-agent: *\nAllow: /\n"
                                b"Sitemap: https://exemple.test/sitemapindex.xml\n", {})
        for nom in ("sitemapindex.xml", "urlset.xml"):
            if nom.split(".")[0] in url or (nom == "urlset.xml" and "recettes-1" in url):
                return Reponse(200, (FIXTURES / nom).read_bytes(), {})
        if "/recettes/recette" in url:
            return Reponse(200, (FIXTURES / "recette.html").read_bytes(), {})
        return Reponse(404, b"", {})


@pytest.fixture
async def service(tmp_path):
    pytest.importorskip("recipe_scrapers")
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    reseau = Reseau()
    contexte = {
        "version": "0.2.0", "vocabulaire": voc, "base": base,
        "web": str(RACINE / "cook_mission" / "web"),
        "transport": Transport(reseau, horloge=lambda: 0.0, dormir=_ne_dort_pas),
        "sources": [SourceWeb(CATALOGUE)],
        "campagne": None, "bus": None,
        "reglages": {"fenetre_non_repetition_jours": 28, "marge_restes": 1.25},
    }
    coureur = await web.demarrer(contexte, port=0)
    async with aiohttp.ClientSession(
            base_url=f"http://127.0.0.1:{contexte['port']}") as session:
        session.contexte = contexte
        session.reseau = reseau
        yield session
    await coureur.cleanup()
    await base.close()


async def test_campagne_sur_un_catalogue_web(service):
    async with service.post("/api/campagnes", json={"cible": 3}) as r:
        assert r.status == 202
        lancee = await r.json()
    assert lancee["plan"]["generalistes"] == ["exemple"]
    assert lancee["plan"]["dediees"] == {}
    courante = service.contexte["campagne"]
    if courante:
        await asyncio.wait_for(asyncio.shield(courante["tache"]), timeout=20)

    async with service.get("/api/campagnes/" + lancee["id"]) as r:
        fin = await r.json()
    assert fin["etat"] == "terminee"
    # Trois URL de recettes dans le sitemap, mais une seule page distincte : les trois
    # s'enregistrent sous trois URL canoniques differentes.
    assert fin["recuperees"] >= 1

    async with service.get("/api/recettes") as r:
        stock = await r.json()
    assert stock["total"] >= 1
    recette = stock["recettes"][0]
    assert recette["appareil"] == "poele"
    assert recette["proteine"] == "volaille"
    assert recette["etat"] == "resolue"
    assert recette["source_slug"] == "exemple"

    # robots.txt lu une fois, puis uniquement des URL du site declarees dans son sitemap.
    assert service.reseau.appels[0].endswith("/robots.txt")
    assert all(u.startswith("https://exemple.test/") for u in service.reseau.appels)


async def test_recette_web_resolue_est_eligible(service):
    async with service.post("/api/campagnes", json={"cible": 1}) as r:
        lancee = await r.json()
    courante = service.contexte["campagne"]
    if courante:
        await asyncio.wait_for(asyncio.shield(courante["tache"]), timeout=20)
    async with service.get("/api/recettes?eligible=1") as r:
        eligibles = await r.json()
    assert eligibles["total"] >= 1
    async with service.get("/api/etat") as r:
        etat = await r.json()
    assert etat["stock"]["eligibles"] >= 1
    assert lancee["plan"]["par_appareil"]
