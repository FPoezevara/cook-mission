"""Resilience de la connexion MQTT (T021).

Le broker n'est pas une dependance dure : une panne de Mosquitto ne doit pas faire tomber
l'add-on, qui doit continuer a servir sa web UI et retenter la connexion.
"""
from __future__ import annotations

import asyncio

import pytest
from app import main, stockage


class FauxBus:
    """Bus dont les premieres entrees en contexte echouent, puis reussissent."""

    def __init__(self, echecs: int) -> None:
        self.echecs = echecs
        self.entrees = 0
        self.etats: list[tuple[str, object]] = []
        self.ecoutes = 0

    async def __aenter__(self):
        self.entrees += 1
        if self.entrees <= self.echecs:
            raise OSError("broker injoignable")
        return self

    async def __aexit__(self, *exc):
        return None

    async def publier_etat(self, objet, etat, attributs=None):
        self.etats.append((objet, etat))

    async def ecouter(self):
        self.ecoutes += 1
        await asyncio.Event().wait()  # ne rend jamais la main, comme la vraie boucle


@pytest.fixture
async def base(tmp_path):
    cx = await stockage.ouvrir(str(tmp_path / "t.db"))
    yield cx
    await cx.close()


async def test_connexion_reussie_publie_les_cinq_etats(base):
    bus = FauxBus(echecs=0)
    arret = asyncio.Event()
    tache = asyncio.create_task(main.boucle_mqtt(bus, base, arret, attentes=(0,)))
    await asyncio.sleep(0.05)
    arret.set()
    await asyncio.wait_for(tache, timeout=2)
    assert [o for o, _ in bus.etats] == ["stock", "serie", "campagne", "consolidation",
                                         "alerte_stock"]
    assert bus.ecoutes == 1


async def test_echecs_successifs_ne_font_pas_tomber_l_add_on(base):
    bus = FauxBus(echecs=2)
    arret = asyncio.Event()
    tache = asyncio.create_task(main.boucle_mqtt(bus, base, arret, attentes=(0,)))
    await asyncio.sleep(0.1)
    assert not tache.done(), "la boucle doit survivre a un broker injoignable"
    arret.set()
    await asyncio.wait_for(tache, timeout=2)
    assert bus.entrees >= 3, "la connexion doit avoir ete retentee"
    assert bus.etats, "les etats doivent etre publies une fois le broker revenu"


async def test_arret_pendant_l_attente_de_reconnexion(base):
    """Une demande d'arret pendant le delai de reconnexion doit etre honoree sans l'attendre."""
    bus = FauxBus(echecs=99)
    arret = asyncio.Event()
    tache = asyncio.create_task(main.boucle_mqtt(bus, base, arret, attentes=(30,)))
    await asyncio.sleep(0.05)
    arret.set()
    await asyncio.wait_for(tache, timeout=2)
    assert tache.done()
