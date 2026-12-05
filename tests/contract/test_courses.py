"""Contrat de publication de la liste de courses (T061, FR-031, FR-032, research.md R6).

Aucun Core n'est joignable ici : le double enregistre les appels et rend les reponses programmees.
Ce qui est verifie, c'est la forme des appels, pas leur effet dans Home Assistant.

Deux exigences portent ce fichier. FR-032 interdit d'effacer les elements non coches de la liste :
l'add-on lit donc la liste avant d'ecrire, et n'ajoute que ce qui manque. Et une publication
partiellement echouee doit pouvoir etre rejouee sans doubler les lignes deja passees.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from app import courses
from app.ha import CoreIndisponible
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]
TODO = "todo.liste_dachats"


@pytest.fixture(scope="module")
def voc():
    return charger(RACINE / "cook_mission" / "vocabulaire")


class CoreDouble:
    """Double du Core : journalise les appels, rend les elements programmes, peut echouer."""

    def __init__(self, elements=(), echecs=()):
        self.elements = [{"summary": s, "status": st} for s, st in elements]
        self.echecs = set(echecs)
        self.appels: list[tuple[str, str, dict]] = []

    async def lire_action(self, domaine, action, cible=None, donnees=None):
        self.appels.append((domaine, action, {"cible": cible, "donnees": donnees}))
        return {(cible or {}).get("entity_id", TODO): {"items": list(self.elements)}}

    async def appeler_action(self, domaine, action, donnees=None):
        self.appels.append((domaine, action, donnees or {}))
        item = (donnees or {}).get("item", "")
        if any(motif in item for motif in self.echecs):
            raise CoreIndisponible(f"refus simule sur {item!r}")
        self.elements.append({"summary": item, "status": "needs_action"})
        return None


def lignes(voc, *apports):
    return courses.agreger(
        [courses.Apport(ingredient_id=i, quantite=q, unite=u) for i, q, u in apports], voc)


# --- forme des appels ---

async def test_la_liste_est_lue_avant_d_etre_ecrite(voc):
    """FR-032 : sans lecture prealable, on ne saurait pas ce qui est deja sur la liste."""
    core = CoreDouble()
    await courses.publier(core, TODO, lignes(voc, ("riz", 1000, "gramme")), voc)
    assert core.appels[0][0:2] == ("todo", "get_items")
    assert core.appels[0][2]["cible"] == {"entity_id": TODO}
    assert core.appels[1][0:2] == ("todo", "add_item")


async def test_charge_utile_de_add_item(voc):
    core = CoreDouble()
    await courses.publier(core, TODO, lignes(voc, ("riz", 1000, "gramme")), voc)
    _, action, donnees = core.appels[1]
    assert action == "add_item"
    assert donnees["entity_id"] == TODO
    assert donnees["item"] == "Riz 1000 g"
    assert set(donnees) <= {"entity_id", "item", "description"}, \
        "l'action n'accepte que item, description et les dates (R6)"


@pytest.mark.parametrize(("apports", "attendu"), [
    ((("riz", 1000, "gramme"),), "Riz 1000 g"),
    ((("ail", 3, "gousse"),), "Ail 3 gousses"),
    ((("ail", 1, "gousse"),), "Ail 1 gousse"),
    ((("huile_olive", 20, "centilitre"),), "Huile d'olive 200 ml"),
    ((("oignon", 2, None),), "Oignon 2"),
    ((("sel", None, None),), "Sel"),
])
async def test_libelle_de_l_element(voc, apports, attendu):
    core = CoreDouble()
    await courses.publier(core, TODO, lignes(voc, *apports), voc)
    assert [d["item"] for _, a, d in core.appels if a == "add_item"] == [attendu]


# --- garde-manger (decision 1.1 du 5 decembre) ---

async def test_le_garde_manger_est_marque_et_ecarte_de_la_publication(voc):
    """Les lignes d'epicerie et d'aromate sec ne partent pas dans la liste."""
    toutes = lignes(voc, ("riz", 1000, "gramme"), ("huile_olive", 20, "centilitre"),
                    ("sel", 1, "pincee"))
    a_publier, reserve = courses.partager(toutes)
    assert [ligne.ingredient_id for ligne in a_publier] == ["riz"]
    assert sorted(ligne.ingredient_id for ligne in reserve) == ["huile_olive", "sel"]
    assert all(ligne.garde_manger for ligne in reserve)
    assert not any(ligne.garde_manger for ligne in a_publier)


async def test_une_ligne_de_garde_manger_annonce_le_besoin_reel(voc):
    """Sans arrondi au conditionnement : 200 ml de besoin ne font pas acheter 500 ml."""
    ligne = lignes(voc, ("huile_olive", 20, "centilitre"))[0]
    assert ligne.garde_manger == 1
    assert ligne.quantite == pytest.approx(200.0)


async def test_une_ligne_de_garde_manger_basculee_en_achat_prend_le_conditionnement(voc):
    ligne = lignes(voc, ("huile_olive", 20, "centilitre"))[0]
    achat = courses.pour_achat(ligne, voc)
    assert achat.quantite == pytest.approx(500.0)
    assert achat.garde_manger == 1, "la ligne reste du garde-manger, elle est juste achetee"
    assert ligne.quantite == pytest.approx(200.0), "l'original n'est pas modifie"


async def test_un_aromate_frais_reste_un_achat(voc):
    """L'ail et la coriandre fraiche sont des aromates qu'on achete, drapeau explicite."""
    a_publier, reserve = courses.partager(lignes(voc, ("ail", 3, "gousse"),
                                                ("coriandre", 1, "bouquet")))
    assert sorted(ligne.ingredient_id for ligne in a_publier) == ["ail", "coriandre"]
    assert reserve == []


async def test_une_proteine_d_epicerie_reste_un_achat(voc):
    """Le tofu porte le repas : il est classe epicerie mais doit s'acheter."""
    a_publier, _ = courses.partager(lignes(voc, ("tofu", 300, "gramme")))
    assert [ligne.ingredient_id for ligne in a_publier] == ["tofu"]


async def test_une_ligne_facultative_est_signalee(voc):
    core = CoreDouble()
    ligne = courses.agreger([courses.Apport("coriandre", 1, "bouquet", facultatif=1)], voc)
    await courses.publier(core, TODO, ligne, voc)
    assert "facultatif" in [d["item"] for _, a, d in core.appels if a == "add_item"][0]


# --- ajout sans ecrasement (FR-032) ---

async def test_un_element_deja_present_et_non_coche_n_est_pas_redouble(voc):
    core = CoreDouble(elements=[("Riz 1000 g", "needs_action")])
    resultat = await courses.publier(core, TODO, lignes(voc, ("riz", 1000, "gramme")), voc)
    assert [a for _, a, _ in core.appels] == ["get_items"], "aucun ajout"
    assert resultat.deja_presentes == 1
    assert resultat.publiees == 0


async def test_un_element_coche_est_republie(voc):
    """Une ligne cochee a ete achetee la semaine derniere : la nouvelle serie la redemande."""
    core = CoreDouble(elements=[("Riz 1000 g", "completed")])
    resultat = await courses.publier(core, TODO, lignes(voc, ("riz", 1000, "gramme")), voc)
    assert resultat.publiees == 1


async def test_les_elements_etrangers_ne_sont_jamais_touches(voc):
    core = CoreDouble(elements=[("Lessive", "needs_action"), ("Timbres", "needs_action")])
    await courses.publier(core, TODO, lignes(voc, ("riz", 1000, "gramme")), voc)
    assert [a for _, a, _ in core.appels if a not in ("get_items", "add_item")] == []
    assert {e["summary"] for e in core.elements} == {"Lessive", "Timbres", "Riz 1000 g"}


# --- echecs et rejeu ---

async def test_un_echec_sur_une_ligne_n_arrete_pas_les_autres(voc):
    core = CoreDouble(echecs=["Ail"])
    resultat = await courses.publier(
        core, TODO, lignes(voc, ("riz", 1000, "gramme"), ("ail", 2, "gousse")), voc)
    assert resultat.publiees == 1
    assert len(resultat.echecs) == 1
    assert resultat.echecs[0]["ingredient_id"] == "ail"
    assert "refus simule" in resultat.echecs[0]["motif"]


async def test_le_rejeu_ne_republie_que_les_lignes_en_echec(voc):
    core = CoreDouble(echecs=["Ail"])
    toutes = lignes(voc, ("riz", 1000, "gramme"), ("ail", 2, "gousse"))
    premier = await courses.publier(core, TODO, toutes, voc)
    assert premier.publiees == 1

    core.echecs.clear()
    restantes = [ligne for ligne in toutes if not ligne.publiee]
    second = await courses.publier(core, TODO, restantes, voc)
    assert second.publiees == 1
    assert second.echecs == []
    ajouts = [d["item"] for _, a, d in core.appels if a == "add_item"]
    assert ajouts.count("Riz 1000 g") == 1, "la ligne deja passee n'est pas redoublee"


async def test_une_ligne_publiee_porte_son_drapeau(voc):
    core = CoreDouble(echecs=["Ail"])
    toutes = lignes(voc, ("riz", 1000, "gramme"), ("ail", 2, "gousse"))
    await courses.publier(core, TODO, toutes, voc)
    par_ingredient = {ligne.ingredient_id: ligne.publiee for ligne in toutes}
    assert par_ingredient == {"riz": 1, "ail": 0}


async def test_un_core_injoignable_a_la_lecture_n_empeche_pas_la_publication(voc):
    """La lecture sert a eviter les doublons ; son echec ne doit pas perdre la liste."""

    class CoreSansLecture(CoreDouble):
        async def lire_action(self, *args, **kwargs):
            raise CoreIndisponible("websocket ferme")

    core = CoreSansLecture()
    resultat = await courses.publier(core, TODO, lignes(voc, ("riz", 1000, "gramme")), voc)
    assert resultat.publiees == 1
    assert resultat.deja_presentes == 0


async def test_une_entite_todo_absente_rend_un_echec_global(voc):
    class CoreMuet(CoreDouble):
        async def appeler_action(self, *args, **kwargs):
            raise CoreIndisponible("Entity todo.inconnue not found")

    core = CoreMuet()
    resultat = await courses.publier(core, "todo.inconnue",
                                     lignes(voc, ("riz", 1000, "gramme")), voc)
    assert resultat.publiees == 0
    assert len(resultat.echecs) == 1
