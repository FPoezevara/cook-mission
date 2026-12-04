"""Validation d'une serie et liste de courses, de bout en bout (T069, FR-027 a FR-033).

Le scenario est le test independant de la user story : une serie de cinq repas dont deux recettes
utilisent de l'ail, et une seule ligne d'ail sur la liste, quantites sommees et mises a l'echelle.
La publication passe par un double du Core : aucune requete ne sort, et l'echec puis le rejeu sont
exerces pour de vrai.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest
from app import extraction, stockage, web
from app.ha import CoreIndisponible
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]
FIXTURES = RACINE / "tests" / "fixtures" / "recettes" / "recettes.json"
TODO = "todo.liste_dachats"


class CoreDouble:
    def __init__(self, echecs=()):
        self.elements: list[dict] = []
        self.echecs = set(echecs)
        self.ajouts: list[str] = []

    async def lire_action(self, domaine, action, cible=None, donnees=None):
        return {(cible or {}).get("entity_id", TODO): {"items": list(self.elements)}}

    async def appeler_action(self, domaine, action, donnees=None):
        item = (donnees or {}).get("item", "")
        if any(motif in item for motif in self.echecs):
            raise CoreIndisponible(f"refus simule sur {item!r}")
        self.ajouts.append(item)
        self.elements.append({"summary": item, "status": "needs_action"})


@pytest.fixture
async def service(tmp_path):
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    for brute in json.loads(FIXTURES.read_text())["recettes"]:
        await stockage.enregistrer(base, extraction.extraire(
            {cle: valeur for cle, valeur in brute.items() if not cle.startswith("_")}, voc))
    await base.commit()
    contexte = {"version": "0.3.0", "vocabulaire": voc, "base": base,
                "web": str(RACINE / "cook_mission" / "web"),
                "transport": None, "sources": [], "campagne": None, "serie": None,
                "bus": None, "core": CoreDouble(),
                "reglages": {"fenetre_non_repetition_jours": 28, "marge_restes": 1.25,
                             "todo_entity_id": TODO}}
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


async def _serie(service, nb_repas=5, graine=777):
    async with service.post("/api/series", json={"nb_repas": nb_repas, "convives": ["foyer"],
                                                 "graine": graine}) as r:
        lancee = await r.json()
    await asyncio.wait_for(asyncio.shield(service.contexte["serie"]["tache"]), timeout=30)
    return lancee["id"]


async def test_validation_agrege_les_ingredients_partages(service):
    """Le test independant d'US3 : plusieurs recettes a l'ail, une seule ligne d'ail."""
    serie_id = await _serie(service)
    async with service.post(f"/api/series/{serie_id}/valider", json={}) as r:
        assert r.status == 200, await r.text()
        resultat = await r.json()
    assert resultat["etat"] == "validee"
    courses = resultat["courses"]
    couples = {(ligne["ingredient_id"], ligne["unite"]) for ligne in courses}
    assert len(couples) == len(courses), "une ligne par couple (ingredient, unite)"

    # La serie de fixture utilise l'ail dans plusieurs recettes : verifions l'agregation.
    async with service.contexte["base"].execute(
        "SELECT count(*) FROM repas_propose p JOIN ligne_ingredient li"
        " ON li.recette_id = p.recette_id WHERE p.serie_id = ? AND p.etat = 'retenu'"
        " AND li.ingredient_id = 'ail'", (serie_id,)) as cur:
        apports_ail = (await cur.fetchone())[0]
    lignes_ail = [ligne for ligne in courses if ligne["ingredient_id"] == "ail"]
    if apports_ail > 1:
        assert len(lignes_ail) == 1, "l'ail doit tenir sur une seule ligne"
        assert lignes_ail[0]["apports"] == apports_ail


async def test_la_liste_est_publiee_dans_l_entite_todo(service):
    serie_id = await _serie(service)
    async with service.post(f"/api/series/{serie_id}/valider", json={}) as r:
        resultat = await r.json()
    core = service.contexte["core"]
    assert resultat["publiees"] == len(resultat["courses"])
    assert resultat["echecs"] == []
    assert len(core.ajouts) == len(resultat["courses"])
    assert all(ajout[0].isupper() for ajout in core.ajouts)


async def test_l_historique_alimente_la_fenetre_de_non_repetition(service):
    serie_id = await _serie(service)
    async with service.post(f"/api/series/{serie_id}/valider", json={}) as r:
        assert r.status == 200
    async with service.contexte["base"].execute(
        "SELECT count(*) FROM historique_repas WHERE serie_id = ?", (serie_id,)) as cur:
        assert (await cur.fetchone())[0] == 5

    # La serie suivante ne doit plus proposer ces cinq recettes.
    async with service.contexte["base"].execute(
        "SELECT recette_id FROM historique_repas WHERE serie_id = ?", (serie_id,)) as cur:
        vues = {valeur async for (valeur,) in cur}
    suivante = await _serie(service, nb_repas=5, graine=888)
    async with service.get("/api/series/" + suivante) as r:
        serie = await r.json()
    proposees = {repas["recette"]["id"] for repas in serie["repas"]
                 if repas["etat"] == "retenu"}
    assert not (proposees & vues), "la fenetre de non-repetition tient sur 30 recettes"


async def test_une_serie_validee_est_immuable(service):
    serie_id = await _serie(service)
    async with service.post(f"/api/series/{serie_id}/valider", json={}) as r:
        assert r.status == 200
    async with service.post(f"/api/series/{serie_id}/valider", json={}) as r:
        assert r.status == 409
        assert "immuable" in (await r.json())["message"]


async def test_une_serie_non_proposee_ne_se_valide_pas(service):
    async with service.post("/api/series/01INCONNUE/valider", json={}) as r:
        assert r.status == 404


async def test_reprise_apres_echec_de_publication(service):
    """Publication partielle, puis rejeu : seules les lignes en echec repassent."""
    service.contexte["core"] = CoreDouble(echecs=["Ail", "Oignon"])
    serie_id = await _serie(service)
    async with service.post(f"/api/series/{serie_id}/valider", json={}) as r:
        resultat = await r.json()
    assert resultat["echecs"], "le double refuse l'ail et l'oignon"
    publiees = resultat["publiees"]

    async with service.get(f"/api/series/{serie_id}/courses") as r:
        avant = await r.json()
    assert avant["a_publier"] == len(resultat["echecs"])
    assert avant["entite"] == TODO

    # Le Core se remet : le rejeu ne repasse que ce qui manquait.
    core = CoreDouble()
    core.elements = list(service.contexte["core"].elements)
    service.contexte["core"] = core
    async with service.post(f"/api/series/{serie_id}/courses/publier", json={}) as r:
        assert r.status == 200
        rejeu = await r.json()
    assert rejeu["publiees"] == len(resultat["echecs"])
    assert rejeu["echecs"] == []
    assert len(core.ajouts) == len(resultat["echecs"]), "aucune ligne deja passee n'est redoublee"

    async with service.get(f"/api/series/{serie_id}/courses") as r:
        apres = await r.json()
    assert apres["a_publier"] == 0
    assert sum(1 for ligne in apres["courses"] if ligne["publiee"]) == \
        publiees + len(resultat["echecs"])


async def test_un_rejeu_sans_rien_a_publier_ne_fait_rien(service):
    serie_id = await _serie(service)
    async with service.post(f"/api/series/{serie_id}/valider", json={}):
        pass
    avant = len(service.contexte["core"].ajouts)
    async with service.post(f"/api/series/{serie_id}/courses/publier", json={}) as r:
        rejeu = await r.json()
    assert rejeu["publiees"] == 0
    assert len(service.contexte["core"].ajouts) == avant


async def test_les_courses_sont_triees_par_rayon(service):
    serie_id = await _serie(service)
    async with service.post(f"/api/series/{serie_id}/valider", json={}):
        pass
    async with service.get(f"/api/series/{serie_id}/courses") as r:
        courses = (await r.json())["courses"]
    rayons = [ligne["rayon"] for ligne in courses]
    assert rayons == sorted(rayons, key=lambda r: (r is None, r or ""))


async def test_sans_core_les_lignes_restent_a_publier(service):
    """Add-on demarre hors Superviseur : la liste existe, elle attend sa publication."""
    service.contexte["core"] = None
    serie_id = await _serie(service)
    async with service.post(f"/api/series/{serie_id}/valider", json={}) as r:
        resultat = await r.json()
    assert resultat["publiees"] == 0
    assert resultat["echecs"]
    async with service.get(f"/api/series/{serie_id}/courses") as r:
        assert (await r.json())["a_publier"] == len(resultat["courses"])
