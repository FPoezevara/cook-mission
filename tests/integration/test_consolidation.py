"""Boucle de consolidation de bout en bout (T087, US5 scenario 2).

Le test independant de la user story : apres consolidation d'un lot, les recettes concernees
passent a `resolue` et deviennent eligibles a la generation suivante. Le rejeu du meme fichier ne
doit rien doubler.

Le vocabulaire est copie dans un dossier temporaire : la consolidation ecrit dedans, et le depot
ne doit pas bouger pendant les tests.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import aiohttp
import pytest
from app import extraction, stockage, web
from app import ingredients as ingredients_mod
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture
async def service(tmp_path, monkeypatch):
    dossier = tmp_path / "vocabulaire"
    shutil.copytree(RACINE / "cook_mission" / "vocabulaire", dossier)
    monkeypatch.setenv("COOK_MISSION_VOCABULAIRE", str(dossier))
    monkeypatch.setenv("COOK_MISSION_CONSOLIDATION", str(tmp_path / "lots"))
    voc = charger(dossier)
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    contexte = {"version": "0.5.0", "vocabulaire": voc, "base": base,
                "web": str(RACINE / "cook_mission" / "web"),
                "transport": None, "sources": [], "campagne": None, "serie": None,
                "bus": None, "core": None,
                "options": {"fenetre_non_repetition_jours": 28, "marge_restes": 1.25}}
    coureur = await web.demarrer(contexte, port=0)
    async with aiohttp.ClientSession(
            base_url=f"http://127.0.0.1:{contexte['port']}") as session:
        session.contexte = contexte
        session.dossier = dossier
        yield session
    await coureur.cleanup()
    await base.close()


async def _recette(service, identifiant, lignes, titre="Plat"):
    extraite = extraction.extraire(
        {"source_slug": "marmiton", "url_canonique": f"https://marmiton/{identifiant}",
         "titre": titre, "etapes": ["Enfourner 30 min."], "parts": 4, "parts_supposees": 0,
         "type_plat": "plat", "lignes": [{"texte_source": t} for t in lignes]},
        service.contexte["vocabulaire"])
    await stockage.enregistrer(service.contexte["base"], extraite)
    return extraite.id


async def test_export_traitement_reimport_puis_rejeu(service):
    a = await _recette(service, "1", ["2 blancs de poulet", "1 sumac", "150 g de riz"], "A")
    b = await _recette(service, "2", ["150 g de saumon", "1 sumac"], "B")

    async with service.get("/api/etat") as r:
        avant = await r.json()
    assert avant["stock"]["en_consolidation"] == 2
    assert avant["stock"]["eligibles"] == 0
    assert avant["lignes_en_attente"] == 2

    # 1. Export : les deux « 1 sumac » sont regroupes en une entree.
    async with service.post("/api/consolidation/export", json={}) as r:
        assert r.status == 200
        lot = await r.json()
    assert lot["nb_lignes"] == 1
    async with service.get(lot["url"]) as r:
        assert r.status == 200
        fichier = json.loads(await r.text())
    assert len(fichier["lignes"][0]["ref"]) == 2, "une entree, deux references"
    assert "sumac" not in fichier["ingredients_connus"]

    # 2. Traitement, tel qu'il sortirait d'une session Claude.
    traite = {
        "lot": fichier["lot"],
        "ingredients_nouveaux": [{
            "slug": "sumac", "libelle": "sumac", "formulations": ["sumac", "sumac moulu"],
            "categorie": "aromate", "proteine": None, "rayon": "epicerie",
            "unite_achat": "gramme", "pas_achat": 50}],
        "lignes": [{"ref": reference, "ingredient_id": "sumac", "quantite": 1}
                   for reference in fichier["lignes"][0]["ref"]],
    }

    # 3. Reimport : les deux recettes deviennent eligibles.
    async with service.post(f"/api/consolidation/lots/{fichier['lot']}/import",
                            json=traite) as r:
        assert r.status == 200
        rendu = await r.json()
    assert rendu["ingredients_crees"] == 1
    assert rendu["lignes_rattachees"] == 2
    assert rendu["recettes_resolues"] == 2
    assert rendu["rejets"] == []
    assert rendu["vocabulaire_recharge"] is True

    async with service.get("/api/etat") as r:
        apres = await r.json()
    assert apres["stock"]["en_consolidation"] == 0
    assert apres["stock"]["eligibles"] == 2
    assert apres["lignes_en_attente"] == 0

    # Le vocabulaire a ete ecrit dans les fichiers, donc commitable (regle 3).
    donnees = json.loads((service.dossier / "ingredients.json").read_text())
    assert "sumac" in [entree["slug"] for entree in donnees["ingredients"]]

    # Et le processus voit l'entree sans redemarrage.
    async with service.get("/api/ingredients?q=sumac") as r:
        assert "sumac" in {i["slug"] for i in await r.json()}

    # 4. Rejeu du meme fichier : rien ne double.
    async with service.post(f"/api/consolidation/lots/{fichier['lot']}/import",
                            json=traite) as r:
        rejeu = await r.json()
    assert rejeu["ingredients_crees"] == 0
    assert rejeu["ingredients_fusionnes"] == 0
    assert rejeu["recettes_resolues"] == 2, "deja resolues, et toujours resolues"
    donnees = json.loads((service.dossier / "ingredients.json").read_text())
    assert [e["slug"] for e in donnees["ingredients"]].count("sumac") == 1
    assert (a, b) == (a, b)


async def test_les_recettes_consolidees_sont_eligibles_a_la_generation(service):
    """Le test independant d'US5 : ce qui sort de la consolidation entre dans la generation."""
    for i in range(6):
        await _recette(service, str(i),
                       ["2 blancs de poulet" if i % 2 else "150 g de saumon",
                        "1 sumac", "150 g de riz"], f"Plat {i}")
    async with service.post("/api/consolidation/export", json={}) as r:
        lot = await r.json()
    async with service.get(lot["url"]) as r:
        fichier = json.loads(await r.text())
    traite = {"lot": fichier["lot"],
              "ingredients_nouveaux": [{"slug": "sumac", "libelle": "sumac",
                                        "formulations": ["sumac"], "categorie": "aromate"}],
              "lignes": [{"ref": reference, "ingredient_id": "sumac"}
                         for reference in fichier["lignes"][0]["ref"]]}
    async with service.post(f"/api/consolidation/lots/{fichier['lot']}/import",
                            json=traite) as r:
        rendu = await r.json()
    assert rendu["recettes_resolues"] == 6

    async with service.post("/api/series", json={"nb_repas": 2, "convives": ["foyer"],
                                                 "graine": 1}) as r:
        assert r.status == 202, await r.text()
        lancee = await r.json()
    import asyncio
    await asyncio.wait_for(asyncio.shield(service.contexte["serie"]["tache"]), timeout=30)
    async with service.get("/api/series/" + lancee["id"]) as r:
        serie = await r.json()
    assert len([repas for repas in serie["repas"] if repas["etat"] == "retenu"]) == 2


async def test_un_export_sans_rien_a_consolider_est_refuse(service):
    await _recette(service, "1", ["2 blancs de poulet", "150 g de riz"])
    async with service.post("/api/consolidation/export", json={}) as r:
        assert r.status == 422
        assert (await r.json())["erreur"] == "rien_a_consolider"


async def test_un_lot_dont_l_identifiant_ne_correspond_pas_est_refuse(service):
    await _recette(service, "1", ["1 sumac"])
    async with service.post("/api/consolidation/export", json={}) as r:
        lot = await r.json()
    async with service.post(f"/api/consolidation/lots/{lot['id']}/import",
                            json={"lot": "lot-19700101-0000", "lignes": []}) as r:
        assert r.status == 400


async def test_le_fichier_d_un_lot_inconnu_rend_404(service):
    async with service.get("/api/consolidation/lots/lot-19700101-0000/fichier") as r:
        assert r.status == 404


async def test_la_liste_des_lots_suit_les_reimports(service):
    await _recette(service, "1", ["1 sumac"])
    async with service.post("/api/consolidation/export", json={}) as r:
        lot = await r.json()
    async with service.get("/api/consolidation/lots") as r:
        liste = await r.json()
    assert liste[0]["id"] == lot["id"]
    assert liste[0]["reimporte_le"] is None
    async with service.post(f"/api/consolidation/lots/{lot['id']}/import",
                            json={"lot": lot["id"], "lignes": []}) as r:
        assert r.status == 200
    async with service.get("/api/consolidation/lots") as r:
        liste = await r.json()
    assert liste[0]["reimporte_le"] is not None


# --- classement des categories depuis l'ecran (decision 1.4 du 5 decembre) ---

async def _recette_categorisee(service, identifiant, categorie):
    extraite = extraction.extraire(
        {"source_slug": "cuisineaz", "url_canonique": f"https://cuisineaz/{identifiant}",
         "titre": "Feuillete", "etapes": ["Enfourner 20 min."], "appareil": "four",
         "parts": 4, "parts_supposees": 0, "categorie_source": categorie,
         "lignes": [{"texte_source": "200 g de farine"}]},
        service.contexte["vocabulaire"])
    await stockage.enregistrer(service.contexte["base"], extraite)
    return extraite.id


async def test_la_file_des_categories_est_lisible(service):
    await _recette_categorisee(service, "1", "Zorglubs")
    async with service.get("/api/categories") as r:
        assert r.status == 200
        vue = await r.json()
    assert [c["categorie_source"] for c in vue["en_attente"]] == ["Zorglubs"]
    assert set(vue["types_plat"]) == set(ingredients_mod.TYPES_PLAT)
    assert "boisson" in vue["types_plat"], "les cocktails ont besoin de leur categorie"


async def test_ranger_une_categorie_classe_les_recettes_et_ecrit_le_vocabulaire(service):
    await _recette_categorisee(service, "1", "Zorglubs")
    await _recette_categorisee(service, "2", "Zorglubs farcis")

    async with service.put("/api/categories",
                           json={"categorie_source": "Zorglubs", "type_plat": "plat"}) as r:
        assert r.status == 200, await r.text()
        resultat = await r.json()
    assert resultat["libelle"] == "zorglubs"
    assert resultat["recettes_classees"] == 2
    assert resultat["vocabulaire_recharge"] is True
    assert resultat["en_attente"] == []

    regles = json.loads((service.dossier / "regles_tags.json").read_text(encoding="utf-8"))
    assert "zorglubs" in regles["types_plat"]["plat"]
    assert service.contexte["vocabulaire"].type_plat_declare("Zorglubs") == "plat"


async def test_une_categorie_rangee_rend_la_recette_eligible(service):
    await _recette_categorisee(service, "1", "Zorglubs")
    async with service.get("/api/etat") as r:
        avant = await r.json()
    assert avant["categories_en_attente"] == 1

    async with service.put("/api/categories",
                           json={"categorie_source": "Zorglubs", "type_plat": "plat"}) as r:
        assert r.status == 200
    async with service.get("/api/etat") as r:
        apres = await r.json()
    assert apres["categories_en_attente"] == 0
    assert apres["stock"]["par_type_plat"].get("plat")


async def test_ranger_un_libelle_deja_pris_rend_409(service):
    async with service.put("/api/categories",
                           json={"categorie_source": "gateau", "type_plat": "plat"}) as r:
        assert r.status == 409


async def test_ranger_sans_champ_ou_avec_un_type_inconnu_rend_400(service):
    async with service.put("/api/categories", json={"categorie_source": "Zorglubs"}) as r:
        assert r.status == 400
    async with service.put("/api/categories",
                           json={"categorie_source": "Zorglubs", "type_plat": "zorglub"}) as r:
        assert r.status == 400
