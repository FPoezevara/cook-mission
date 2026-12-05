"""Prechauffage de fond (T083, FR-013).

Deux proprietes portent ce fichier. Le prechauffage ne travaille que quand le stock en a besoin,
et il **cede la main** a toute action de l'utilisateur : mieux vaut un stock incomplet qu'une
attente ou un 409 oppose a Francis.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from app import main, stockage, web
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture
async def contexte(tmp_path):
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    ctx = {"version": "0.5.0", "vocabulaire": charger(RACINE / "cook_mission" / "vocabulaire"),
           "base": base, "web": str(RACINE / "cook_mission" / "web"),
           "transport": None, "sources": [], "campagne": None, "serie": None, "bus": None,
           "core": None, "motifs_series": {},
           "reglages": {"fenetre_non_repetition_jours": 28}}
    yield ctx
    await base.close()


class SourceLente:
    slug = "lente"
    respecte_robots = False
    appareil_dedie = None

    def __init__(self):
        self.demandes = 0

    async def identifiants(self, transport, cible=None):
        for i in range(500):
            yield f"r{i}"

    async def recette(self, transport, identifiant):
        self.demandes += 1
        await asyncio.sleep(0.05)
        return {"source_slug": self.slug, "url_canonique": f"https://lente/{identifiant}",
                "titre": f"Plat {identifiant}", "etapes": ["Enfourner 20 min."],
                "parts": 4, "parts_supposees": 0, "type_plat": "plat",
                "lignes": [{"texte_source": "2 blancs de poulet"},
                           {"texte_source": "150 g de riz"}]}


def _transport():
    from app.sources.base import Reponse, Transport

    async def executeur(methode, url, entetes, corps):
        return Reponse(200, b"{}", {})

    async def ne_dort_pas(_):
        return None

    return Transport(executeur, horloge=lambda: 0.0, dormir=ne_dort_pas)


async def test_le_prechauffage_ne_part_pas_quand_le_stock_est_confortable(contexte):
    """Seuil de 28 par defaut : il faut 56 recettes eligibles pour que le fond se taise."""
    contexte["sources"] = [SourceLente()]
    contexte["transport"] = _transport()
    from app import extraction
    for i in range(60):
        await stockage.enregistrer(contexte["base"], extraction.extraire(
            {"source_slug": "f", "url_canonique": f"f://{i}", "titre": f"Plat {i}",
             "etapes": ["Enfourner."], "parts": 4, "parts_supposees": 0, "type_plat": "plat",
             "lignes": [{"texte_source": "2 blancs de poulet"},
                        {"texte_source": "150 g de riz"}]}, contexte["vocabulaire"]))
    arret = asyncio.Event()
    tache = asyncio.create_task(main.boucle_prechauffage(contexte, arret, intervalle=0.01))
    await asyncio.sleep(0.1)
    arret.set()
    await tache
    assert contexte["campagne"] is None
    assert contexte["sources"][0].demandes == 0


async def test_le_prechauffage_part_quand_le_stock_est_maigre(contexte):
    contexte["sources"] = [SourceLente()]
    contexte["transport"] = _transport()
    arret = asyncio.Event()
    tache = asyncio.create_task(
        main.boucle_prechauffage(contexte, arret, intervalle=0.01, lot=3))
    await asyncio.sleep(0.3)
    arret.set()
    await tache
    courante = contexte.get("campagne")
    if courante:
        courante["arret"].set()
        await asyncio.gather(courante["tache"], return_exceptions=True)
    assert contexte["sources"][0].demandes > 0, "le fond doit avoir travaille"


async def test_une_generation_interrompt_le_prechauffage(contexte):
    """Le coeur de T083 : l'utilisateur ne doit jamais attendre le fond, ni recevoir un 409."""
    contexte["sources"] = [SourceLente()]
    contexte["transport"] = _transport()
    await web.lancer_campagne(contexte, "prechauffage", 200, fond=True)
    assert contexte["campagne"]["fond"] is True
    await asyncio.sleep(0.1)

    await base_semee(contexte)
    vue = await web.lancer_serie(contexte, 2, ["foyer"], graine=1)
    assert vue["etat"] == "en_cours"
    assert contexte["campagne"] is None, "le prechauffage a rendu la main"
    await asyncio.wait_for(asyncio.shield(contexte["serie"]["tache"]), timeout=30)

    async with contexte["base"].execute(
        "SELECT etat FROM campagne ORDER BY id DESC LIMIT 1") as cur:
        assert (await cur.fetchone())[0] == "interrompue"


async def base_semee(contexte):
    from app import extraction
    for i in range(8):
        await stockage.enregistrer(contexte["base"], extraction.extraire(
            {"source_slug": "f", "url_canonique": f"f://semee{i}", "titre": f"Semee {i}",
             "etapes": ["Enfourner." if i % 2 else "Faire revenir a la poele."],
             "parts": 4, "parts_supposees": 0, "type_plat": "plat",
             "lignes": [{"texte_source": "2 blancs de poulet" if i % 2 else "150 g de saumon"},
                        {"texte_source": "150 g de riz"}]}, contexte["vocabulaire"]))


async def test_une_campagne_demandee_interrompt_le_prechauffage(contexte):
    contexte["sources"] = [SourceLente()]
    contexte["transport"] = _transport()
    await web.lancer_campagne(contexte, "prechauffage", 200, fond=True)
    await asyncio.sleep(0.1)
    vue = await web.lancer_campagne(contexte, "amorcage", 2)
    assert vue["etat"] == "en_cours"
    assert contexte["campagne"]["fond"] is False
    contexte["campagne"]["arret"].set()
    await asyncio.gather(contexte["campagne"]["tache"], return_exceptions=True)


async def test_une_campagne_demandee_n_est_pas_interrompue_par_une_autre(contexte):
    contexte["sources"] = [SourceLente()]
    contexte["transport"] = _transport()
    await web.lancer_campagne(contexte, "amorcage", 200)
    await asyncio.sleep(0.05)
    with pytest.raises(web.ErreurMetier) as erreur:
        await web.lancer_campagne(contexte, "amorcage", 2)
    assert erreur.value.erreur == "campagne_en_cours"
    contexte["campagne"]["arret"].set()
    await asyncio.gather(contexte["campagne"]["tache"], return_exceptions=True)
