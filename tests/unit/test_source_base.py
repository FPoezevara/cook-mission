"""Contrat de transport des sources (T029, FR-010, research.md R11).

L'horloge et l'attente sont injectees : la cadence et le coupe-circuit se verifient sans attendre
reellement et sans reseau.
"""
from __future__ import annotations

import pytest
from app.sources.base import (
    CADENCE_DEFAUT,
    RETRY_AFTER_MAX,
    SEUIL_COUPE_CIRCUIT,
    Reponse,
    RequeteRefusee,
    SourceDesactivee,
    Transport,
    agent_utilisateur,
)

ROBOTS_TOUT_PERMIS = b"User-agent: *\nDisallow:\n"
ROBOTS_RECETTES_INTERDITES = b"User-agent: *\nDisallow: /recettes/\n"


class FauxReseau:
    """Double d'executeur. Rend les reponses programmees et journalise les appels."""

    def __init__(self, reponses=None, robots=ROBOTS_TOUT_PERMIS):
        self.reponses = list(reponses or [])
        self.robots = robots
        self.appels: list[tuple[str, str, dict]] = []

    async def __call__(self, methode, url, entetes, corps):
        self.appels.append((methode, url, entetes))
        if url.endswith("/robots.txt"):
            if self.robots is None:
                raise OSError("robots illisible")
            return Reponse(200, self.robots)
        if self.reponses:
            suivante = self.reponses.pop(0)
            if isinstance(suivante, Exception):
                raise suivante
            return suivante
        return Reponse(200, b"ok")


class Horloge:
    def __init__(self):
        self.t = 1000.0
        self.attentes: list[float] = []

    def __call__(self):
        return self.t

    async def dormir(self, duree):
        self.attentes.append(duree)
        self.t += duree


def transport(reseau=None, **kw):
    h = Horloge()
    reseau = reseau or FauxReseau()
    t = Transport(reseau, horloge=h, dormir=h.dormir, **kw)
    return t, reseau, h


# --- agent utilisateur ----------------------------------------------------------------------

def test_agent_utilisateur_identifie_l_add_on_et_son_depot():
    ua = agent_utilisateur("1.2.3")
    assert "CookMission/1.2.3" in ua
    assert "github.com/FPoezevara/cook-mission" in ua
    assert "Mozilla" not in ua and "Cookeo/" not in ua, "aucune imitation d'un autre client"


async def test_chaque_requete_porte_l_agent_utilisateur():
    t, reseau, _ = transport()
    await t.requete("marmiton", "GET", "https://x.test/a")
    assert all("CookMission/" in e["User-Agent"] for _, _, e in reseau.appels)


# --- cadence --------------------------------------------------------------------------------

async def test_la_premiere_requete_n_attend_pas():
    t, _, h = transport()
    await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    assert h.attentes == []


async def test_la_cadence_est_respectee_entre_deux_requetes_d_une_meme_source():
    t, _, h = transport(cadence_defaut=3.0)
    await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    await t.requete("marmiton", "GET", "https://x.test/b", respecte_robots=False)
    assert h.attentes == [3.0]


async def test_deux_sources_ne_se_bloquent_pas_mutuellement():
    t, _, h = transport(cadence_defaut=3.0)
    await t.requete("marmiton", "GET", "https://a.test/a", respecte_robots=False)
    await t.requete("750g", "GET", "https://b.test/a", respecte_robots=False)
    assert h.attentes == []


async def test_cadence_par_source():
    t, _, _ = transport(cadences={"cookeo": 0.35}, cadence_defaut=3.0)
    assert t.cadence("cookeo") == 0.35
    assert t.cadence("marmiton") == CADENCE_DEFAUT


async def test_le_temps_ecoule_est_decompte_de_l_attente():
    t, _, h = transport(cadence_defaut=3.0)
    await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    h.t += 2.0
    await t.requete("marmiton", "GET", "https://x.test/b", respecte_robots=False)
    assert h.attentes == [pytest.approx(1.0)]


# --- robots.txt -----------------------------------------------------------------------------

async def test_un_chemin_interdit_est_refuse():
    t, _, _ = transport(FauxReseau(robots=ROBOTS_RECETTES_INTERDITES))
    with pytest.raises(RequeteRefusee, match="robots.txt"):
        await t.requete("marmiton", "GET", "https://x.test/recettes/tarte")


async def test_un_chemin_permis_passe():
    t, _, _ = transport(FauxReseau(robots=ROBOTS_RECETTES_INTERDITES))
    r = await t.requete("marmiton", "GET", "https://x.test/autre/page")
    assert r.statut == 200


async def test_robots_est_lu_une_seule_fois_par_hote():
    t, reseau, _ = transport()
    await t.requete("marmiton", "GET", "https://x.test/a")
    await t.requete("marmiton", "GET", "https://x.test/b")
    assert sum(1 for _, url, _ in reseau.appels if url.endswith("/robots.txt")) == 1


async def test_robots_illisible_n_impose_aucune_restriction():
    t, _, _ = transport(FauxReseau(robots=None))
    assert (await t.requete("marmiton", "GET", "https://x.test/a")).statut == 200


async def test_une_api_privee_ne_consulte_pas_robots():
    """L'API du catalogue Cookeo n'est pas un site moissonne (research.md R11)."""
    t, reseau, _ = transport()
    await t.requete("cookeo", "POST", "https://api.test/search", respecte_robots=False)
    assert not any(url.endswith("/robots.txt") for _, url, _ in reseau.appels)


# --- Retry-After ----------------------------------------------------------------------------

async def test_retry_after_est_honore_puis_la_requete_est_rejouee():
    reseau = FauxReseau([Reponse(429, b"", {"Retry-After": "7"}), Reponse(200, b"ok")])
    t, _, h = transport(reseau)
    r = await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    assert h.attentes == [7.0]
    assert r.statut == 200


async def test_retry_after_est_plafonne():
    reseau = FauxReseau([Reponse(503, b"", {"Retry-After": "99999"}), Reponse(200, b"ok")])
    t, _, h = transport(reseau)
    await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    assert h.attentes == [RETRY_AFTER_MAX]


async def test_retry_after_illisible_est_ignore():
    reseau = FauxReseau([Reponse(429, b"", {"Retry-After": "bientot"})])
    t, _, h = transport(reseau)
    with pytest.raises(RequeteRefusee):
        await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    assert h.attentes == []


# --- coupe-circuit --------------------------------------------------------------------------

async def test_la_source_est_desactivee_apres_trois_echecs_consecutifs():
    reseau = FauxReseau([Reponse(500, b"")] * SEUIL_COUPE_CIRCUIT)
    t, _, _ = transport(reseau)
    for _ in range(SEUIL_COUPE_CIRCUIT):
        with pytest.raises(RequeteRefusee):
            await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    assert t.etat("marmiton").active is False
    assert t.etat("marmiton").dernier_motif == "HTTP 500"
    with pytest.raises(SourceDesactivee):
        await t.requete("marmiton", "GET", "https://x.test/b", respecte_robots=False)


async def test_un_succes_remet_le_compteur_a_zero():
    reseau = FauxReseau([Reponse(500, b""), Reponse(500, b""), Reponse(200, b"ok"),
                         Reponse(500, b"")])
    t, _, _ = transport(reseau)
    for _ in range(2):
        with pytest.raises(RequeteRefusee):
            await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    await t.requete("marmiton", "GET", "https://x.test/b", respecte_robots=False)
    assert t.etat("marmiton").echecs_consecutifs == 0
    with pytest.raises(RequeteRefusee):
        await t.requete("marmiton", "GET", "https://x.test/c", respecte_robots=False)
    assert t.etat("marmiton").active is True


async def test_un_404_ne_compte_pas_comme_un_echec_de_source():
    """Une recette absente ne dit rien de la sante de la source."""
    reseau = FauxReseau([Reponse(404, b"")] * 5)
    t, _, _ = transport(reseau)
    for _ in range(5):
        with pytest.raises(RequeteRefusee) as e:
            await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
        assert e.value.statut == 404
    assert t.etat("marmiton").active is True
    assert t.etat("marmiton").echecs_consecutifs == 0


async def test_la_reactivation_est_explicite_jamais_automatique():
    reseau = FauxReseau([Reponse(500, b"")] * SEUIL_COUPE_CIRCUIT + [Reponse(200, b"ok")])
    t, _, _ = transport(reseau)
    for _ in range(SEUIL_COUPE_CIRCUIT):
        with pytest.raises(RequeteRefusee):
            await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    t.reactiver("marmiton")
    assert (await t.requete("marmiton", "GET", "https://x.test/b",
                            respecte_robots=False)).statut == 200


async def test_une_exception_reseau_compte_pour_le_coupe_circuit():
    reseau = FauxReseau([OSError("connexion perdue")])
    t, _, _ = transport(reseau)
    with pytest.raises(OSError):
        await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    assert t.etat("marmiton").echecs_consecutifs == 1


async def test_trois_pannes_reseau_desactivent_la_source():
    reseau = FauxReseau([OSError("connexion perdue")] * SEUIL_COUPE_CIRCUIT)
    t, _, _ = transport(reseau)
    for _ in range(SEUIL_COUPE_CIRCUIT):
        with pytest.raises(OSError):
            await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    assert t.etat("marmiton").active is False
    assert "OSError" in (t.etat("marmiton").dernier_motif or "")
    with pytest.raises(SourceDesactivee):
        await t.requete("marmiton", "GET", "https://x.test/b", respecte_robots=False)


async def test_un_delai_depasse_compte_aussi():
    import asyncio as _a
    reseau = FauxReseau([_a.TimeoutError()])
    t, _, _ = transport(reseau)
    with pytest.raises(_a.TimeoutError):
        await t.requete("marmiton", "GET", "https://x.test/a", respecte_robots=False)
    assert t.etat("marmiton").echecs_consecutifs == 1
