"""Contrat des routes de campagne et de stock (T028, contracts/http-api.md).

Le serveur tourne pour de vrai sur un port libre, avec des sources doubles : aucune requete ne
sort, et le routage par appareil est verifie sur la reponse de l'API, pas sur le journal.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import aiohttp
import pytest
from app import extraction, stockage, web
from app.ingredients import charger
from app.sources.base import Reponse, Transport

RACINE = Path(__file__).resolve().parents[2]


async def _ne_dort_pas(_):
    return None


class SourceDouble:
    def __init__(self, slug, appareil_dedie=None, appareil=None, nb=12, lent=False):
        self.slug = slug
        self.respecte_robots = False
        self.appareil_dedie = appareil_dedie
        self._appareil = appareil
        self._nb = nb
        self._lent = lent

    async def identifiants(self, transport, cible=None):
        for i in range(self._nb):
            yield f"{self.slug}-{i}"

    async def recette(self, transport, identifiant):
        if self._lent:
            await asyncio.sleep(0.05)
        return {
            "source_slug": self.slug,
            "url_canonique": f"https://{self.slug}/{identifiant}",
            "titre": f"Gratin {identifiant}",
            "etapes": ["Enfourner 30 minutes."],
            "appareil": self._appareil,
            "parts": 4, "parts_supposees": 0, "type_plat": "plat",
            "lignes": [{"texte_source": "2 blancs de poulet"},
                       {"texte_source": "150 g de riz"},
                       {"texte_source": "1 oignon"}],
        }


@pytest.fixture
async def service(tmp_path):
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    base = await stockage.ouvrir(str(tmp_path / "t.db"))

    async def executeur(methode, url, entetes, corps):
        return Reponse(200, b"{}", {})

    contexte = {
        "version": "0.1.0", "vocabulaire": voc, "base": base,
        "web": str(RACINE / "cook_mission" / "web"),
        "transport": Transport(executeur, horloge=lambda: 0.0, dormir=_ne_dort_pas),
        "sources": [SourceDouble("cookeo", appareil_dedie="cookeo", appareil="cookeo"),
                    SourceDouble("marmiton")],
        "campagne": None, "bus": None,
        "reglages": {"fenetre_non_repetition_jours": 28, "marge_restes": 1.25},
    }
    coureur = await web.demarrer(contexte, port=0)
    async with aiohttp.ClientSession(
            base_url=f"http://127.0.0.1:{contexte['port']}") as session:
        session.contexte = contexte
        yield session
    courante = contexte.get("campagne")
    if courante:
        courante["arret"].set()
        await asyncio.gather(courante["tache"], return_exceptions=True)
    await coureur.cleanup()
    await base.close()


async def _attendre_fin(contexte, limite=5.0):
    courante = contexte.get("campagne")
    if courante:
        await asyncio.wait_for(asyncio.shield(courante["tache"]), timeout=limite)


# --- GET /api/etat ---

async def test_etat_rend_le_contrat_complet(service):
    async with service.get("/api/etat") as r:
        assert r.status == 200
        corps = await r.json()
    for cle in ("stock", "stock_par_appareil", "seuil_non_repetition", "alerte_stock",
                "campagne_en_cours", "serie_en_cours", "lignes_en_attente", "sources"):
        assert cle in corps, cle
    assert corps["campagne_en_cours"] is None
    assert corps["serie_en_cours"] is None
    assert corps["seuil_non_repetition"] == 28
    assert corps["alerte_stock"] is True
    assert {s["slug"] for s in corps["sources"]} == {"cookeo", "marmiton"}
    assert all(s["active"] for s in corps["sources"])


# --- POST /api/campagnes ---

async def test_campagne_acceptee_et_routee_par_appareil(service):
    async with service.post("/api/campagnes", json={"type": "amorcage", "cible": 10}) as r:
        assert r.status == 202
        corps = await r.json()
    assert corps["etat"] == "en_cours"
    assert corps["plan"]["dediees"] == {"cookeo": "cookeo"}
    assert corps["plan"]["generalistes"] == ["marmiton"]
    assert sum(corps["plan"]["par_appareil"].values()) == 10
    # Le quota du Cookeo suit sa part cible, 30 % depuis le 5 decembre.
    attendu = round(dict((s, p) for s, _, p, a in stockage.APPAREILS_DEFAUT
                         if a)["cookeo"] * 10)
    assert corps["plan"]["par_appareil"]["cookeo"] == attendu
    await _attendre_fin(service.contexte)
    async with service.get("/api/campagnes/" + corps["id"]) as r:
        fin = await r.json()
    assert fin["etat"] == "terminee"
    assert fin["recuperees"] >= attendu


async def test_409_si_une_campagne_tourne_deja(service):
    lente = SourceDouble("marmiton", nb=50, lent=True)
    service.contexte["sources"] = [lente]
    async with service.post("/api/campagnes", json={"cible": 40}) as r:
        assert r.status == 202
    async with service.post("/api/campagnes", json={"cible": 5}) as r:
        assert r.status == 409
        corps = await r.json()
    assert corps["erreur"] == "campagne_en_cours"
    assert corps["details"]["id"]


async def test_cible_hors_bornes_refusee(service):
    async with service.post("/api/campagnes", json={"cible": 0}) as r:
        assert r.status == 400
        assert (await r.json())["erreur"] == "requete_invalide"


async def test_type_de_campagne_inconnu_refuse(service):
    async with service.post("/api/campagnes", json={"type": "n_importe_quoi"}) as r:
        assert r.status == 400


async def test_source_inconnue_refusee(service):
    async with service.post("/api/campagnes", json={"sources": ["fourchette_et_bikini"]}) as r:
        assert r.status == 400
        assert (await r.json())["details"]["inconnues"] == ["fourchette_et_bikini"]


async def test_campagne_inconnue_en_404(service):
    async with service.get("/api/campagnes/01INCONNUE") as r:
        assert r.status == 404


async def test_interruption_conserve_les_recettes_deja_recuperees(service):
    service.contexte["sources"] = [SourceDouble("marmiton", nb=50, lent=True)]
    async with service.post("/api/campagnes", json={"cible": 50}) as r:
        identifiant = (await r.json())["id"]
    await asyncio.sleep(0.25)
    async with service.delete("/api/campagnes/" + identifiant) as r:
        assert r.status == 200
        corps = await r.json()
    assert corps["etat"] == "interrompue"
    async with service.get("/api/recettes") as r:
        stock = await r.json()
    assert stock["total"] >= 1
    assert stock["total"] < 50


async def test_interruption_d_une_campagne_absente(service):
    async with service.delete("/api/campagnes/01INCONNUE") as r:
        assert r.status == 404


# --- POST /api/import ---

async def test_import_par_url(service):
    async with service.post("/api/import",
                            json={"url": "https://marmiton/une-recette"}) as r:
        assert r.status == 200
        corps = await r.json()
    assert corps["statut"] == "creee"
    assert corps["etat"] == "resolue"


async def test_import_par_uuid_cookeo(service):
    async with service.post("/api/import", json={"cookeo_uuid": "123456"}) as r:
        assert r.status == 200
        assert (await r.json())["etat"] == "resolue"


async def test_import_exige_une_seule_cle(service):
    async with service.post("/api/import", json={}) as r:
        assert r.status == 400
    async with service.post("/api/import",
                            json={"url": "https://marmiton/x", "cookeo_uuid": "1"}) as r:
        assert r.status == 400


async def test_import_d_une_url_hors_sources(service):
    async with service.post("/api/import", json={"url": "https://exemple.invalide/x"}) as r:
        assert r.status == 400
        assert (await r.json())["erreur"] == "source_inconnue"


async def test_corps_json_illisible(service):
    async with service.post("/api/campagnes", data=b"{pas du json",
                            headers={"Content-Type": "application/json"}) as r:
        assert r.status == 400


# --- GET /api/recettes ---

async def _semer(contexte, nb=5, **champs):
    voc = contexte["vocabulaire"]
    ids = []
    for i in range(nb):
        brute = {"source_slug": "marmiton", "url_canonique": f"https://marmiton/{i}",
                 "titre": f"Recette {i:02d}", "etapes": ["Enfourner."], "appareil": "four",
                 "parts": 4, "parts_supposees": 0, "type_plat": "plat",
                 "lignes": [{"texte_source": "2 blancs de poulet"},
                            {"texte_source": "150 g de riz"},
                            {"texte_source": "1 oignon"}]}
        brute.update(champs)
        extraite = extraction.extraire(brute, voc)
        await stockage.enregistrer(contexte["base"], extraite)
        ids.append(extraite.id)
    return ids


async def test_pagination_et_plafond(service):
    await _semer(service.contexte, 12)
    async with service.get("/api/recettes?limit=5") as r:
        corps = await r.json()
    assert corps["total"] == 12
    assert len(corps["recettes"]) == 5
    assert corps["limit"] == 5
    async with service.get("/api/recettes?limit=5&offset=10") as r:
        assert len(((await r.json()))["recettes"]) == 2
    async with service.get("/api/recettes?limit=500") as r:
        assert r.status == 400


async def test_filtres_du_stock(service):
    await _semer(service.contexte, 3)
    await _semer(service.contexte, 2, appareil="cookeo",
                 url_canonique="https://marmiton/c", titre="Cookeo chose")
    async with service.get("/api/recettes?appareil=cookeo") as r:
        assert (await r.json())["total"] >= 1
    async with service.get("/api/recettes?etat=resolue&eligible=1") as r:
        assert (await r.json())["total"] >= 3
    async with service.get("/api/recettes?q=Recette 0") as r:
        assert (await r.json())["total"] == 3
    async with service.get("/api/recettes?etat=n_importe_quoi") as r:
        assert r.status == 400
    async with service.get("/api/recettes?proteine=licorne") as r:
        assert r.status == 400


async def test_fiche_de_recette_montre_les_lignes_non_rattachees(service):
    [identifiant] = await _semer(
        service.contexte, 1,
        lignes=[{"texte_source": "2 blancs de poulet"}, {"texte_source": "1 zorglub"}])
    async with service.get("/api/recettes/" + identifiant) as r:
        assert r.status == 200
        corps = await r.json()
    assert corps["etat"] == "en_consolidation"
    assert corps["lignes_non_rattachees"] == ["1 zorglub"]
    assert len(corps["lignes"]) == 2
    assert corps["etapes"] == ["Enfourner."]


async def test_recette_inconnue_en_404(service):
    async with service.get("/api/recettes/inconnue") as r:
        assert r.status == 404
        assert (await r.json())["erreur"] == "introuvable"


async def test_ecart_d_une_recette(service):
    [identifiant] = await _semer(service.contexte, 1)
    async with service.post(f"/api/recettes/{identifiant}/ecarter",
                            json={"motif": "trop longue"}) as r:
        assert r.status == 200
        assert (await r.json())["etat"] == "ecartee"
    async with service.get("/api/recettes/" + identifiant) as r:
        assert (await r.json())["motif_ecart"] == "trop longue"
    async with service.post(f"/api/recettes/{identifiant}/ecarter", json={}) as r:
        assert r.status == 400
    async with service.post("/api/recettes/inconnue/ecarter", json={"motif": "x"}) as r:
        assert r.status == 404
