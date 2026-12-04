"""Routage des campagnes (T036) : repartition, priorite de la source dediee, report, decompte.

Aucun reseau : les sources sont des doubles qui rendent des fiches deja normalisees, et le
transport est celui de production avec un executeur en dur, pour que le coupe-circuit joue
vraiment.
"""
from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest
from app import campagnes, stockage
from app.ingredients import charger
from app.sources.base import Reponse, RequeteRefusee, Transport

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def voc():
    return charger(RACINE / "cook_mission" / "vocabulaire")


@pytest.fixture
async def base(tmp_path):
    cx = await stockage.ouvrir(str(tmp_path / "t.db"))
    yield cx
    await cx.close()


def transport():
    async def executeur(methode, url, entetes, corps):
        return Reponse(200, b"{}", {})
    return Transport(executeur, horloge=lambda: 0.0, dormir=_ne_dort_pas)


async def _ne_dort_pas(_):
    return None


class SourceDouble:
    """Source de test : rend n fiches normalisees, avec l'appareil et le titre demandes."""

    def __init__(self, slug, appareil_dedie=None, appareil="four", nb=10,
                 echecs=(), titre="Gratin"):
        self.slug = slug
        self.respecte_robots = False
        self.appareil_dedie = appareil_dedie
        self._appareil = appareil
        self._nb = nb
        self._echecs = set(echecs)
        self._titre = titre
        self.demandes = []
        self.epuisee = False

    async def identifiants(self, transport, cible=None):
        for i in range(self._nb):
            yield f"{self.slug}-{i}"
        self.epuisee = True

    async def recette(self, transport, identifiant):
        self.demandes.append(identifiant)
        if identifiant in self._echecs:
            raise RequeteRefusee(f"{identifiant} introuvable", statut=404)
        return {
            "source_slug": self.slug,
            "url_canonique": f"https://{self.slug}/{identifiant}",
            "titre": f"{self._titre} {identifiant}",
            "etapes": ["Enfourner 30 minutes."],
            "appareil": self._appareil if self.appareil_dedie else None,
            "parts": 4,
            "parts_supposees": 0,
            "type_plat": "plat",
            "lignes": [{"texte_source": "2 blancs de poulet"},
                       {"texte_source": "150 g de riz"},
                       {"texte_source": "1 oignon"}],
        }


# --- repartition ---

def test_repartition_proportionnelle():
    quotas = campagnes.repartir({"cookeo": 0.4, "airfryer": 0.3, "four": 0.2, "poele": 0.1}, 100)
    assert quotas == {"cookeo": 40, "airfryer": 30, "four": 20, "poele": 10}


def test_repartition_conserve_le_total_malgre_les_arrondis():
    quotas = campagnes.repartir({"cookeo": 0.4, "airfryer": 0.3, "four": 0.2, "poele": 0.1}, 7)
    assert sum(quotas.values()) == 7
    assert quotas["cookeo"] >= quotas["poele"]


def test_repartition_renormalise_une_somme_fausse():
    quotas = campagnes.repartir({"a": 0.5, "b": 0.5, "c": 0.5}, 9)
    assert sum(quotas.values()) == 9
    assert quotas == {"a": 3, "b": 3, "c": 3}


def test_repartition_cible_nulle_ou_parts_vides():
    assert campagnes.repartir({"a": 1.0}, 0) == {"a": 0}
    assert campagnes.repartir({}, 10) == {}
    assert campagnes.repartir({"a": 0.0}, 10) == {"a": 0}


# --- planification ---

def test_source_dediee_prioritaire_et_generalistes_pour_le_reste():
    plan = campagnes.planifier(
        {"cookeo": 0.5, "four": 0.5}, 10,
        [SourceDouble("cookeo", appareil_dedie="cookeo"), SourceDouble("marmiton")],
        transport())
    assert plan.dediees == {"cookeo": "cookeo"}
    assert plan.generalistes == ["marmiton"]
    assert plan.par_appareil == {"cookeo": 5, "four": 5}
    assert plan.objectif_generaliste == 5
    assert plan.reports == []


def test_source_dediee_coupee_reporte_l_objectif():
    tr = transport()
    tr.etats["cookeo"] = type(tr.etat("cookeo"))("cookeo", active=False,
                                                 dernier_motif="HTTP 403")
    plan = campagnes.planifier(
        {"cookeo": 0.5, "four": 0.5}, 10,
        [SourceDouble("cookeo", appareil_dedie="cookeo"), SourceDouble("marmiton")], tr)
    assert plan.dediees == {}
    assert plan.reports == ["cookeo"]
    # L'objectif total est tenu : les 5 du Cookeo passent aux generalistes.
    assert plan.objectif_generaliste == 10


def test_pas_de_report_si_l_appareil_coupe_n_avait_pas_de_quota():
    tr = transport()
    tr.etats["cookeo"] = type(tr.etat("cookeo"))("cookeo", active=False)
    plan = campagnes.planifier(
        {"cookeo": 0.0, "four": 1.0}, 10,
        [SourceDouble("cookeo", appareil_dedie="cookeo"), SourceDouble("marmiton")], tr)
    assert plan.reports == []


# --- collecte ---

async def test_collecte_dediee_s_arrete_au_quota(base, voc):
    cookeo = SourceDouble("cookeo", appareil_dedie="cookeo", appareil="cookeo", nb=50)
    plan = campagnes.Plan(cible=4, par_appareil={"cookeo": 4}, dediees={"cookeo": "cookeo"},
                          generalistes=[])
    avancement = await campagnes.Collecteur(base, voc, transport(), [cookeo]).executer(plan)
    assert avancement.recuperees == 4
    assert avancement.resolues == 4
    assert len(cookeo.demandes) == 4
    assert not cookeo.epuisee


async def test_recette_cookeo_venue_d_un_generaliste_est_secondaire_et_ne_compte_pas(base, voc):
    """FR-010c : conservee, marquee, mais hors decompte de l'objectif."""
    cookeo = SourceDouble("cookeo", appareil_dedie="cookeo", appareil="cookeo", nb=0)
    marmiton = SourceDouble("marmiton", nb=6, titre="Poulet au cookeo")
    plan = campagnes.Plan(cible=3, par_appareil={"four": 3}, dediees={},
                          generalistes=["marmiton"])
    avancement = await campagnes.Collecteur(
        base, voc, transport(), [cookeo, marmiton]).executer(plan)
    assert avancement.secondaires == 6
    assert avancement.recuperees == 6
    async with base.execute(
        "SELECT count(*) FROM recette WHERE appareil = 'cookeo' AND appareil_secondaire = 1"
    ) as cur:
        assert (await cur.fetchone())[0] == 6
    # L'objectif n'est jamais atteint par des secondaires : la source est allee au bout.
    assert marmiton.epuisee


async def test_echec_de_fiche_n_arrete_pas_la_campagne(base, voc):
    marmiton = SourceDouble("marmiton", nb=10, echecs={"marmiton-0", "marmiton-1"})
    plan = campagnes.Plan(cible=3, par_appareil={"four": 3}, dediees={},
                          generalistes=["marmiton"])
    avancement = await campagnes.Collecteur(
        base, voc, transport(), [marmiton]).executer(plan)
    assert avancement.echecs == 2
    assert avancement.recuperees == 3


async def test_alternance_entre_generalistes(base, voc):
    a = SourceDouble("a", nb=10)
    b = SourceDouble("b", nb=10)
    plan = campagnes.Plan(cible=4, par_appareil={"four": 4}, dediees={},
                          generalistes=["a", "b"])
    await campagnes.Collecteur(base, voc, transport(), [a, b]).executer(plan)
    assert len(a.demandes) == 2
    assert len(b.demandes) == 2


async def test_arret_interrompt_et_conserve_le_deja_recupere(base, voc):
    arret = asyncio.Event()
    marmiton = SourceDouble("marmiton", nb=20)

    async def progres(avancement):
        if avancement.recuperees >= 2:
            arret.set()

    plan = campagnes.Plan(cible=20, par_appareil={"four": 20}, dediees={},
                          generalistes=["marmiton"])
    avancement = await campagnes.Collecteur(
        base, voc, transport(), [marmiton], arret=arret, progres=progres).executer(plan)
    assert avancement.interrompue
    assert avancement.recuperees == 2
    async with base.execute("SELECT count(*) FROM recette") as cur:
        assert (await cur.fetchone())[0] == 2


async def test_doublon_ne_compte_pas_mais_n_echoue_pas(base, voc):
    class Repetitive(SourceDouble):
        async def recette(self, transport, identifiant):
            fiche = await SourceDouble.recette(self, transport, identifiant)
            fiche["url_canonique"] = "https://marmiton/toujours-la-meme"
            return fiche

    source = Repetitive("marmiton", nb=5)
    plan = campagnes.Plan(cible=3, par_appareil={"four": 3}, dediees={},
                          generalistes=["marmiton"])
    avancement = await campagnes.Collecteur(
        base, voc, transport(), [source]).executer(plan)
    async with base.execute("SELECT count(*) FROM recette") as cur:
        assert (await cur.fetchone())[0] == 1
    assert avancement.echecs == 0


# --- persistance ---

async def test_cycle_de_vie_d_une_campagne(base):
    assert await campagnes.en_cours(base) is None
    cid = await campagnes.ouvrir(base, "amorcage", 250)
    courante = await campagnes.en_cours(base)
    assert courante["id"] == cid
    assert courante["type"] == "amorcage"
    await campagnes.avancer(base, cid, campagnes.Avancement(cible=250, recuperees=12, resolues=9))
    await campagnes.cloturer(base, cid, "terminee")
    assert await campagnes.en_cours(base) is None
    async with base.execute("SELECT * FROM campagne WHERE id = ?", (cid,)) as cur:
        ligne = await cur.fetchone()
    assert (ligne["etat"], ligne["recuperees"], ligne["resolues"]) == ("terminee", 12, 9)
    assert ligne["terminee_le"] is not None


async def test_une_seule_campagne_en_cours(base):
    await campagnes.ouvrir(base, "amorcage", 10)
    # L'index unique partiel est la garantie de fond : meme si une route oubliait le 409,
    # la base refuserait la seconde campagne.
    with pytest.raises(sqlite3.IntegrityError):
        await campagnes.ouvrir(base, "prechauffage", 10)


async def test_cloture_refuse_un_etat_invalide(base):
    cid = await campagnes.ouvrir(base, "amorcage", 10)
    with pytest.raises(ValueError):
        await campagnes.cloturer(base, cid, "en_cours")
    with pytest.raises(ValueError):
        await campagnes.ouvrir(base, "n_importe_quoi", 10)
