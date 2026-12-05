"""Generation de bout en bout (T058) : fixtures, graine fixee, reseau coupe.

Le scenario est celui de Francis un dimanche soir : il demande sept repas, regarde la proposition,
refuse deux plats avec un motif, confirme l'exclusion d'un ingredient pour un convive, et relit la
serie. Tout passe par l'API HTTP, et aucune source n'est declaree : le contrat dit que ces routes
sont hors ligne, le test le prouve en ne donnant aucun transport.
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
GRAINE = 20261205


@pytest.fixture
async def service(tmp_path):
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    for brute in json.loads(FIXTURES.read_text())["recettes"]:
        await stockage.enregistrer(base, extraction.extraire(
            {cle: valeur for cle, valeur in brute.items() if not cle.startswith("_")}, voc))
    await base.execute("INSERT INTO convive (slug, libelle, actif) VALUES"
                       " ('francis', 'Francis', 1), ('ada', 'Ada', 1)")
    await base.commit()
    contexte = {"version": "0.2.0", "vocabulaire": voc, "base": base,
                "web": str(RACINE / "cook_mission" / "web"),
                # Aucune source, aucun transport : une requete sortante serait une erreur.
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


async def _generer(service, nb_repas=7, convives=("francis", "ada"), graine=GRAINE):
    async with service.post("/api/series", json={"nb_repas": nb_repas,
                                                 "convives": list(convives),
                                                 "graine": graine}) as r:
        assert r.status == 202, await r.text()
        lancee = await r.json()
    courante = service.contexte.get("serie")
    if courante and courante.get("tache"):
        await asyncio.wait_for(asyncio.shield(courante["tache"]), timeout=30)
    async with service.get("/api/series/" + lancee["id"]) as r:
        return await r.json()


async def test_serie_complete_puis_deux_refus_motives(service):
    serie = await _generer(service)
    assert serie["etat"] == "proposee"
    retenus = [repas for repas in serie["repas"] if repas["etat"] == "retenu"]
    assert len(retenus) == 7
    assert serie["equilibre"]["respecte"] is True
    assert serie["relachements"] == []

    appareils = [repas["recette"]["appareil"] for repas in retenus]
    assert all(a != b for a, b in zip(appareils, appareils[1:], strict=False))

    # Premier refus : la duree. Le remplacant doit etre plus court.
    rang_long = max(retenus, key=lambda repas: repas["recette"]["duree_min"] or 0)["rang"]
    avant = next(r for r in retenus if r["rang"] == rang_long)["recette"]
    async with service.post(f"/api/series/{serie['id']}/repas/{rang_long}/refus",
                            json={"motif": "duree"}) as r:
        assert r.status == 200
        reponse = await r.json()
    assert reponse["repas"]["recette"]["duree_min"] < avant["duree_min"]
    assert reponse["preference_proposee"] is None

    # Second refus : un ingredient, pour Ada. La preference est proposee, pas ecrite.
    async with service.get("/api/series/" + serie["id"]) as r:
        serie = await r.json()
    retenus = [repas for repas in serie["repas"] if repas["etat"] == "retenu"]
    cible = retenus[0]
    async with service.get("/api/recettes/" + cible["recette"]["id"]) as r:
        recette = await r.json()
    indesirable = next(ligne["ingredient_id"] for ligne in recette["lignes"]
                       if ligne["ingredient_id"])
    async with service.post(f"/api/series/{serie['id']}/repas/{cible['rang']}/refus",
                            json={"motif": "ingredient", "ingredient_id": indesirable,
                                  "convive_slug": "ada"}) as r:
        assert r.status == 200
        reponse = await r.json()
    assert reponse["preference_proposee"]["convive_slug"] == "ada"
    async with service.contexte["base"].execute(
            "SELECT count(*) FROM preference_convive") as cur:
        assert (await cur.fetchone())[0] == 0

    # Confirmation : la preference est ecrite, et la serie reste coherente.
    async with service.post(f"/api/series/{serie['id']}/preferences/confirmer",
                            json=reponse["preference_proposee"]) as r:
        assert r.status == 200
    async with service.get("/api/series/" + serie["id"]) as r:
        finale = await r.json()
    retenus = [repas for repas in finale["repas"] if repas["etat"] == "retenu"]
    refuses = [repas for repas in finale["repas"] if repas["etat"] == "refuse"]
    assert len(retenus) == 7, "chaque refus a bien ete remplace"
    assert len(refuses) == 2
    assert all(repas["remplace_id"] for repas in retenus if repas["rang"] in
               {rang_long, cible["rang"]})
    identifiants = [repas["recette"]["id"] for repas in retenus]
    assert len(set(identifiants)) == 7, "aucune recette en double apres remplacement"
    appareils = [repas["recette"]["appareil"] for repas in retenus]
    assert all(a != b for a, b in zip(appareils, appareils[1:], strict=False))


async def test_la_graine_rejoue_exactement_la_meme_serie(service):
    premiere = await _generer(service)
    seconde = await _generer(service)
    assert [repas["recette"]["id"] for repas in premiere["repas"]] == \
           [repas["recette"]["id"] for repas in seconde["repas"]]


async def test_l_etat_general_signale_la_serie_et_le_stock(service):
    async with service.get("/api/etat") as r:
        etat = await r.json()
    assert etat["stock"]["eligibles"] == 30
    assert etat["serie_en_cours"] is None
    await _generer(service, nb_repas=3)
    async with service.get("/api/etat") as r:
        etat = await r.json()
    assert etat["serie_en_cours"] is None, "la serie est proposee, plus en cours"


async def _historique(base, jours, limite=28):
    """Place `limite` recettes en historique, servies il y a `jours` jours."""
    await base.execute(
        "INSERT INTO serie_repas (id, demandee_le, nb_repas_demande, convives, graine, etat,"
        " marge_restes, validee_le) VALUES ('ancienne', '2026-11-25T10:00:00Z', 7,"
        " '[\"francis\"]', 1, 'validee', 1.0, '2026-11-25T11:00:00Z')")
    async with base.execute("SELECT id FROM recette ORDER BY id LIMIT ?", (limite,)) as cur:
        anciennes = [ligne[0] async for ligne in cur]
    await base.executemany(
        "INSERT INTO historique_repas (recette_id, serie_id, retenu_le)"
        f" VALUES (?, 'ancienne', datetime('now', '-{int(jours)} days'))",
        [(i,) for i in anciennes])
    await base.commit()
    return set(anciennes)


async def test_le_plancher_de_la_fenetre_tient_meme_relachee(service):
    """« On peut assouplir, mais pas dans la semaine » : rien de la derniere semaine ne revient."""
    recentes = await _historique(service.contexte["base"], jours=3)
    serie = await _generer(service, nb_repas=7)
    retenus = {repas["recette"]["id"] for repas in serie["repas"]
               if repas["etat"] == "retenu"}
    assert not (retenus & recentes), "une recette servie il y a trois jours est revenue"
    assert "fenetre_plancher" not in [r["contrainte"] for r in serie["relachements"]], \
        "le plancher n'est pas relachable"


async def test_la_fenetre_de_non_repetition_est_respectee_puis_relachee(service):
    """Vingt-huit recettes passees en historique : la fenetre doit ceder, et le dire.

    L'historique est pose a vingt jours : dans la fenetre de 28 jours, donc relachable, mais hors
    du plancher de 7 jours, qui ne cede jamais.
    """
    base = service.contexte["base"]
    await _historique(base, jours=20)

    serie = await _generer(service, nb_repas=7)
    contraintes_relachees = [r["contrainte"] for r in serie["relachements"]]
    assert contraintes_relachees[0] == "fenetre_non_repetition"
    assert serie["relachements"][0]["motif"] == "stock_insuffisant"
    retenus = [repas for repas in serie["repas"] if repas["etat"] == "retenu"]
    assert len(retenus) == 7


async def test_aucune_requete_sortante_pendant_une_generation(service):
    """Le contexte n'a ni transport ni source : toute sortie reseau leverait une exception."""
    assert service.contexte["transport"] is None
    assert service.contexte["sources"] == []
    serie = await _generer(service, nb_repas=5)
    assert len([r for r in serie["repas"] if r["etat"] == "retenu"]) == 5
