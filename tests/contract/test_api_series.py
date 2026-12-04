"""Contrat des routes de serie (T046, contracts/http-api.md, FR-016 a FR-027).

Le serveur tourne pour de vrai, le stock vient des trente recettes de fixture, et aucune requete
ne sort : toutes ces routes sont marquees hors ligne au contrat.

Quatre points sont contractuels et verifies ici : les bornes de `nb_repas_demande`, le 409 quand
une serie tourne, les motifs de refus admis, et le fait qu'un refus d'ingredient **propose** une
preference sans l'ecrire.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest
from app import extraction, stockage, web
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]
FIXTURES = RACINE / "tests" / "fixtures" / "recettes" / "recettes.json"


@pytest.fixture
async def service(tmp_path):
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    for brute in json.loads(FIXTURES.read_text())["recettes"]:
        extraite = extraction.extraire(
            {cle: valeur for cle, valeur in brute.items() if not cle.startswith("_")}, voc)
        await stockage.enregistrer(base, extraite)
    await base.execute("INSERT INTO convive (slug, libelle, actif) VALUES"
                       " ('francis', 'Francis', 1), ('elisa', 'Elisa', 1),"
                       " ('invite', 'Invite', 0)")
    await base.commit()
    contexte = {"version": "0.2.0", "vocabulaire": voc, "base": base,
                "web": str(RACINE / "cook_mission" / "web"),
                "transport": None, "sources": [], "campagne": None, "serie": None, "bus": None,
                "reglages": {"fenetre_non_repetition_jours": 28, "marge_restes": 1.25}}
    coureur = await web.demarrer(contexte, port=0)
    async with aiohttp.ClientSession(
            base_url=f"http://127.0.0.1:{contexte['port']}") as session:
        session.contexte = contexte
        yield session
    courante = contexte.get("serie")
    if courante and courante.get("tache"):
        await asyncio.gather(courante["tache"], return_exceptions=True)
    await coureur.cleanup()
    await base.close()


async def _generer(service, **corps):
    charge = {"nb_repas": 7, "convives": ["francis"], "marge_restes": 1.25}
    charge.update(corps)
    async with service.post("/api/series", json=charge) as r:
        statut, vue = r.status, await r.json()
    courante = service.contexte.get("serie")
    if courante and courante.get("tache"):
        await asyncio.wait_for(asyncio.shield(courante["tache"]), timeout=30)
    return statut, vue


# --- POST /api/series ---

async def test_generation_acceptee_et_menee_en_tache_de_fond(service):
    statut, vue = await _generer(service)
    assert statut == 202
    assert vue["etat"] == "en_cours"
    assert vue["id"]
    async with service.get("/api/series/" + vue["id"]) as r:
        assert r.status == 200
        serie = await r.json()
    assert serie["etat"] == "proposee"
    assert serie["nb_repas_demande"] == 7
    assert len(serie["repas"]) == 7
    assert [repas["rang"] for repas in serie["repas"]] == list(range(1, 8))
    assert all(repas["etat"] == "retenu" for repas in serie["repas"])
    assert serie["graine"], "la graine est tiree et restituee, pour rejouer la serie"
    assert serie["convives"] == ["francis"]


@pytest.mark.parametrize("nb", [0, 15, -1, "sept", None])
async def test_bornes_du_nombre_de_repas(service, nb):
    async with service.post("/api/series", json={"nb_repas": nb,
                                                 "convives": ["francis"]}) as r:
        assert r.status == 400, nb


@pytest.mark.parametrize("nb", [1, 14])
async def test_bornes_admises(service, nb):
    statut, _ = await _generer(service, nb_repas=nb)
    assert statut == 202


@pytest.mark.parametrize("marge", [0.9, 2.1, "beaucoup"])
async def test_bornes_de_la_marge_de_restes(service, marge):
    async with service.post("/api/series", json={"nb_repas": 7, "convives": ["francis"],
                                                 "marge_restes": marge}) as r:
        assert r.status == 400


async def test_convives_obligatoires_et_actifs(service):
    async with service.post("/api/series", json={"nb_repas": 7, "convives": []}) as r:
        assert r.status == 400
    async with service.post("/api/series", json={"nb_repas": 7,
                                                 "convives": ["inconnu"]}) as r:
        assert r.status == 400
        assert (await r.json())["details"]["inconnus"] == ["inconnu"]
    async with service.post("/api/series", json={"nb_repas": 7,
                                                 "convives": ["invite"]}) as r:
        assert r.status == 400, "un convive inactif ne peut pas etre declare"


async def test_409_si_une_serie_est_en_cours(service):
    async with service.post("/api/series", json={"nb_repas": 7, "convives": ["francis"]}) as r:
        assert r.status == 202
    async with service.post("/api/series", json={"nb_repas": 7, "convives": ["francis"]}) as r:
        assert r.status == 409
        assert (await r.json())["erreur"] == "serie_en_cours"
    courante = service.contexte["serie"]
    await asyncio.wait_for(asyncio.shield(courante["tache"]), timeout=30)


async def test_une_graine_fournie_rejoue_la_meme_serie(service):
    _, premiere = await _generer(service, graine=4242)
    async with service.get("/api/series/" + premiere["id"]) as r:
        a = await r.json()
    _, seconde = await _generer(service, graine=4242)
    async with service.get("/api/series/" + seconde["id"]) as r:
        b = await r.json()
    assert [repas["recette"]["id"] for repas in a["repas"]] == \
           [repas["recette"]["id"] for repas in b["repas"]]


async def test_serie_inconnue_en_404(service):
    async with service.get("/api/series/01INCONNUE") as r:
        assert r.status == 404


async def test_la_vue_porte_equilibre_repartition_et_relachements(service):
    _, vue = await _generer(service)
    async with service.get("/api/series/" + vue["id"]) as r:
        serie = await r.json()
    assert set(serie["equilibre"]) == {"poissons", "sans_viande", "frits", "legumes", "respecte"}
    assert sum(serie["repartition"].values()) == 7
    assert isinstance(serie["relachements"], list)
    premier = serie["repas"][0]["recette"]
    assert {"id", "titre", "appareil", "proteine", "duree_min"} <= set(premier)


async def test_stock_insuffisant_rend_une_serie_partielle_avec_son_motif(service):
    """Le contrat prevoit une serie partielle, pas une erreur : FR-021 veut une sortie declaree."""
    await service.contexte["base"].execute(
        "UPDATE recette SET etat = 'ecartee', motif_ecart = 'test', resolue_le = NULL"
        " WHERE id IN (SELECT id FROM recette LIMIT 28)")
    await service.contexte["base"].commit()
    _, vue = await _generer(service, nb_repas=7)
    async with service.get("/api/series/" + vue["id"]) as r:
        serie = await r.json()
    assert serie["etat"] == "proposee"
    assert len(serie["repas"]) < 7
    assert serie["motif"] == "stock_insuffisant"


# --- refus ---

async def test_refus_remplace_le_repas_et_chaine_le_precedent(service):
    _, vue = await _generer(service)
    async with service.post(f"/api/series/{vue['id']}/repas/3/refus",
                            json={"motif": "pas_envie"}) as r:
        assert r.status == 200
        reponse = await r.json()
    assert reponse["repas"]["rang"] == 3
    assert reponse["repas"]["etat"] == "retenu"
    assert reponse.get("preference_proposee") is None

    async with service.get("/api/series/" + vue["id"]) as r:
        serie = await r.json()
    retenus = [repas for repas in serie["repas"] if repas["etat"] == "retenu"]
    assert len(retenus) == 7
    refuses = [repas for repas in serie["repas"] if repas["etat"] == "refuse"]
    assert len(refuses) == 1
    assert refuses[0]["rang"] == 3
    nouveau = next(repas for repas in retenus if repas["rang"] == 3)
    assert nouveau["remplace_id"] == refuses[0]["id"]
    assert nouveau["recette"]["id"] != refuses[0]["recette"]["id"]


@pytest.mark.parametrize("motif", ["ingredient", "duree", "appareil", "deja_vu", "pas_envie"])
async def test_motifs_de_refus_admis(service, motif):
    _, vue = await _generer(service)
    corps = {"motif": motif}
    if motif == "ingredient":
        async with service.get("/api/series/" + vue["id"]) as r:
            serie = await r.json()
        async with service.get("/api/recettes/" + serie["repas"][0]["recette"]["id"]) as r:
            recette = await r.json()
        corps["ingredient_id"] = next(ligne["ingredient_id"] for ligne in recette["lignes"]
                                      if ligne["ingredient_id"])
        corps["convive_slug"] = "francis"
    async with service.post(f"/api/series/{vue['id']}/repas/1/refus", json=corps) as r:
        assert r.status == 200, await r.text()


async def test_motif_inconnu_refuse(service):
    _, vue = await _generer(service)
    async with service.post(f"/api/series/{vue['id']}/repas/1/refus",
                            json={"motif": "pas_beau"}) as r:
        assert r.status == 400
        assert "pas_beau" in (await r.json())["message"]


async def test_motif_ingredient_exige_un_ingredient(service):
    _, vue = await _generer(service)
    async with service.post(f"/api/series/{vue['id']}/repas/1/refus",
                            json={"motif": "ingredient"}) as r:
        assert r.status == 400


async def test_refus_d_un_rang_inconnu(service):
    _, vue = await _generer(service)
    async with service.post(f"/api/series/{vue['id']}/repas/99/refus",
                            json={"motif": "pas_envie"}) as r:
        assert r.status == 404


# --- preference proposee, jamais ecrite sans confirmation (FR-026) ---

async def test_un_refus_d_ingredient_propose_une_preference_sans_l_ecrire(service):
    _, vue = await _generer(service)
    async with service.get("/api/series/" + vue["id"]) as r:
        serie = await r.json()
    async with service.get("/api/recettes/" + serie["repas"][0]["recette"]["id"]) as r:
        recette = await r.json()
    indesirable = next(ligne["ingredient_id"] for ligne in recette["lignes"]
                       if ligne["ingredient_id"])

    async with service.post(f"/api/series/{vue['id']}/repas/1/refus",
                            json={"motif": "ingredient", "ingredient_id": indesirable,
                                  "convive_slug": "elisa"}) as r:
        assert r.status == 200
        reponse = await r.json()
    assert reponse["preference_proposee"] == {"convive_slug": "elisa",
                                              "ingredient_id": indesirable, "sens": "exclut"}
    async with service.contexte["base"].execute(
            "SELECT count(*) FROM preference_convive") as cur:
        assert (await cur.fetchone())[0] == 0, "FR-026 : rien n'est ecrit avant confirmation"


async def test_la_confirmation_est_le_seul_appel_qui_ecrit_une_preference(service):
    _, vue = await _generer(service)
    async with service.post(f"/api/series/{vue['id']}/preferences/confirmer",
                            json={"convive_slug": "elisa", "ingredient_id": "coriandre",
                                  "sens": "exclut"}) as r:
        assert r.status == 200
    async with service.contexte["base"].execute(
            "SELECT convive_slug, ingredient_id, sens, origine FROM preference_convive") as cur:
        ligne = await cur.fetchone()
    assert tuple(ligne) == ("elisa", "coriandre", "exclut", "refus_motive")


async def test_confirmation_d_un_slug_inconnu_refusee(service):
    _, vue = await _generer(service)
    async with service.post(f"/api/series/{vue['id']}/preferences/confirmer",
                            json={"convive_slug": "elisa", "ingredient_id": "zorglub",
                                  "sens": "exclut"}) as r:
        assert r.status == 400
    async with service.post(f"/api/series/{vue['id']}/preferences/confirmer",
                            json={"convive_slug": "fantome", "ingredient_id": "coriandre",
                                  "sens": "exclut"}) as r:
        assert r.status == 400
