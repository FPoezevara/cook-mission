"""Composition d'une serie de repas (T044, research.md R9, FR-016 a FR-021).

Les candidats viennent des trente recettes ecrites a la main de `tests/fixtures/recettes/`, passees
par l'extraction reelle : les tags testes ici sont ceux que les regles produisent, pas des valeurs
posees a la main dans le test.

Trois proprietes sont contractuelles et verifiees ici : a graine fixee la serie est reproductible,
les exclusions ne sont jamais relachees, et l'ordre de relachement est stable et declare.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from app import contraintes, extraction, generateur, stockage
from app.contraintes import Reglages
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]
FIXTURES = RACINE / "tests" / "fixtures" / "recettes" / "recettes.json"
CIBLES = {"cookeo": 0.4, "airfryer": 0.3, "four": 0.2, "poele": 0.1}


@pytest.fixture(scope="module")
def voc():
    return charger(RACINE / "cook_mission" / "vocabulaire")


@pytest.fixture(scope="module")
def candidats(voc):
    brutes = json.loads(FIXTURES.read_text())["recettes"]
    sortie = []
    for brute in brutes:
        extraite = extraction.extraire(
            {cle: valeur for cle, valeur in brute.items() if not cle.startswith("_")}, voc)
        sortie.append(generateur.candidat_depuis_extraite(extraite))
    return sortie


def reglages(**champs):
    base = {"nb_repas": 7, "cibles": CIBLES}
    base.update(champs)
    return Reglages(**base)


# --- reproductibilite ---

def test_a_graine_fixee_la_serie_est_reproductible(candidats):
    a = generateur.composer(candidats, reglages(), graine=12345)
    b = generateur.composer(candidats, reglages(), graine=12345)
    assert [c.id for c in a.repas] == [c.id for c in b.repas]
    assert a.relachements == b.relachements


def test_deux_graines_donnent_des_series_differentes(candidats):
    series = {tuple(c.id for c in generateur.composer(candidats, reglages(), graine=g).repas)
              for g in range(1, 8)}
    assert len(series) > 1, "le generateur doit explorer, pas rendre toujours la meme serie"


def test_la_serie_a_le_nombre_de_repas_demande(candidats):
    for nb in (1, 2, 5, 7, 10):
        resultat = generateur.composer(candidats, reglages(nb_repas=nb), graine=7)
        assert resultat.complete, f"{nb} repas devraient tenir dans 30 recettes"
        assert len(resultat.repas) == nb


# --- contraintes dures ---

def test_les_exclusions_ne_sont_jamais_relachees(candidats):
    """Meme en forcant le relachement jusqu'au bout, une exclusion reste une exclusion."""
    exclus = {"blanc_de_poulet", "cuisse_de_poulet", "boeuf", "boeuf_hache", "porc", "lardons"}
    resultat = generateur.composer(candidats, reglages(nb_repas=5,
                                                       exclusions=frozenset(exclus)), graine=3)
    for repas in resultat.repas:
        assert not (repas.ingredients & exclus), repas.titre


def test_jamais_deux_fois_le_meme_appareil_d_affilee(candidats):
    resultat = generateur.composer(candidats, reglages(), graine=99)
    appareils = [c.appareil for c in resultat.repas]
    assert all(a != b for a, b in zip(appareils, appareils[1:], strict=False))


def test_jamais_deux_fois_la_meme_proteine_d_affilee(candidats):
    resultat = generateur.composer(candidats, reglages(), graine=99)
    proteines = [c.proteine for c in resultat.repas]
    assert all(a != b for a, b in zip(proteines, proteines[1:], strict=False))


def test_une_recette_n_apparait_qu_une_fois(candidats):
    resultat = generateur.composer(candidats, reglages(nb_repas=10), graine=5)
    identifiants = [c.id for c in resultat.repas]
    assert len(set(identifiants)) == len(identifiants)


def test_seules_les_recettes_eligibles_entrent(candidats):
    resultat = generateur.composer(candidats, reglages(), graine=1)
    for repas in resultat.repas:
        assert repas.type_plat in reglages().types_eligibles
        assert repas.appareil_secondaire == 0


# --- relachements ---

def test_sans_contrainte_relachee_la_liste_est_vide(candidats):
    resultat = generateur.composer(candidats, reglages(nb_repas=4), graine=2)
    assert resultat.relachements == []


def test_la_fenetre_est_relachee_avant_les_plafonds(candidats):
    """Toutes les recettes sauf huit sont vues recemment : seule la fenetre doit ceder."""
    gardees = {c.id for c in candidats[:8]}
    recentes = frozenset(c.id for c in candidats if c.id not in gardees)
    resultat = generateur.composer(candidats, reglages(nb_repas=7, recentes=recentes), graine=4)
    assert resultat.complete
    noms = [r["contrainte"] for r in resultat.relachements]
    assert noms == ["fenetre_non_repetition"], noms
    assert resultat.relachements[0]["motif"] == "stock_insuffisant"


def test_l_ordre_de_relachement_est_celui_du_contrat():
    assert contraintes.ORDRE_RELACHEMENT == ("fenetre_non_repetition", "plafonds_equilibre",
                                             "quotas_appareil")


def test_les_plafonds_cedent_avant_les_quotas(candidats):
    """Un stock sans poisson ni repas sans viande force a relacher les plafonds."""
    sans_poisson = [c for c in candidats
                    if c.proteine not in ("poisson", "fruits_de_mer", "vegetal", "oeuf")]
    resultat = generateur.composer(sans_poisson, reglages(nb_repas=5), graine=6)
    assert resultat.complete
    assert "plafonds_equilibre" in [r["contrainte"] for r in resultat.relachements]
    assert "quotas_appareil" not in [r["contrainte"] for r in resultat.relachements]


def test_serie_partielle_quand_le_stock_ne_suffit_pas(candidats):
    maigre = candidats[:2]
    resultat = generateur.composer(maigre, reglages(nb_repas=7), graine=8)
    assert resultat.complete is False
    assert len(resultat.repas) <= 2
    assert resultat.motif == "stock_insuffisant"


def test_stock_vide_rend_une_serie_vide_sans_lever(candidats):
    resultat = generateur.composer([], reglages(nb_repas=3), graine=1)
    assert resultat.repas == []
    assert resultat.complete is False


# --- mesures rendues ---

def test_le_resultat_porte_equilibre_et_repartition(candidats):
    resultat = generateur.composer(candidats, reglages(), graine=11)
    assert set(resultat.equilibre) == {"poissons", "sans_viande", "frits", "legumes", "respecte"}
    assert sum(resultat.repartition.values()) == 7
    assert resultat.equilibre["respecte"] is True


def test_la_repartition_suit_les_cibles_quand_le_stock_le_permet(candidats):
    """Cibles 0,4 / 0,3 / 0,2 / 0,1 sur 10 repas : le cookeo doit mener, et rien n'est a zero."""
    resultat = generateur.composer(candidats, reglages(nb_repas=10), graine=13)
    repartition = resultat.repartition
    assert repartition.get("cookeo", 0) >= repartition.get("poele", 0)
    assert len(repartition) >= 3, repartition


# --- remplacement sur refus ---

def test_remplacement_sur_refus_d_ingredient_evite_cet_ingredient(candidats):
    resultat = generateur.composer(candidats, reglages(), graine=21)
    rang = next(i for i, c in enumerate(resultat.repas) if c.ingredients)
    indesirable = next(iter(resultat.repas[rang].ingredients))
    remplacant = generateur.remplacer(resultat.repas, rang, candidats, reglages(), graine=21,
                                      motif="ingredient", ingredient_id=indesirable)
    assert remplacant is not None
    assert indesirable not in remplacant.ingredients
    assert remplacant.id != resultat.repas[rang].id


def test_remplacement_sur_refus_d_appareil_change_d_appareil(candidats):
    resultat = generateur.composer(candidats, reglages(), graine=22)
    rang = 2
    refuse = resultat.repas[rang]
    remplacant = generateur.remplacer(resultat.repas, rang, candidats, reglages(), graine=22,
                                      motif="appareil")
    assert remplacant is not None
    assert remplacant.appareil != refuse.appareil


def test_remplacement_sur_refus_de_duree_raccourcit(candidats):
    resultat = generateur.composer(candidats, reglages(), graine=23)
    rang = max(range(len(resultat.repas)), key=lambda i: resultat.repas[i].duree_min or 0)
    refuse = resultat.repas[rang]
    remplacant = generateur.remplacer(resultat.repas, rang, candidats, reglages(), graine=23,
                                      motif="duree")
    assert remplacant is not None
    assert (remplacant.duree_min or 0) < (refuse.duree_min or 0)


def test_le_remplacant_respecte_les_contraintes_de_placement(candidats):
    resultat = generateur.composer(candidats, reglages(), graine=24)
    rang = 3
    remplacant = generateur.remplacer(resultat.repas, rang, candidats, reglages(), graine=24,
                                      motif="pas_envie")
    assert remplacant is not None
    serie = list(resultat.repas)
    serie[rang] = remplacant
    appareils = [c.appareil for c in serie]
    assert all(a != b for a, b in zip(appareils, appareils[1:], strict=False))
    assert len({c.id for c in serie}) == len(serie)


def test_aucun_remplacant_disponible_rend_none(candidats):
    resultat = generateur.composer(candidats[:8], reglages(nb_repas=7), graine=25)
    assert generateur.remplacer(resultat.repas, 0, candidats[:8], reglages(nb_repas=7),
                                graine=25, motif="pas_envie") is None


# --- lecture du stock (T047) ---

@pytest.fixture
async def base(tmp_path, voc):
    from app import extraction as extraction_mod
    from app import stockage
    cx = await stockage.ouvrir(str(tmp_path / "t.db"))
    brutes = json.loads(FIXTURES.read_text())["recettes"]
    for brute in brutes:
        extraite = extraction_mod.extraire(
            {cle: valeur for cle, valeur in brute.items() if not cle.startswith("_")}, voc)
        await stockage.enregistrer(cx, extraite)
    await cx.execute("INSERT INTO convive (slug, libelle) VALUES ('francis', 'Francis'),"
                     " ('elisa', 'Elisa'), ('renaud', 'Renaud')")
    await cx.commit()
    yield cx
    await cx.close()


async def test_les_candidats_viennent_du_stock_resolu(base):
    r = await generateur.reglages_depuis_base(base, 7, ["francis"], 28)
    candidats = await generateur.candidats_depuis_base(base, r)
    assert len(candidats) == 30
    assert all(c.ingredients for c in candidats), "les ingredients resolus doivent etre charges"
    assert all(contraintes.eligible(c, r) is None for c in candidats)


async def test_une_recette_ecartee_ne_sort_pas_du_stock(base):
    from app import stockage
    r = await generateur.reglages_depuis_base(base, 7, ["francis"], 28)
    avant = await generateur.candidats_depuis_base(base, r)
    await stockage.ecarter(base, avant[0].id, "pas envie")
    apres = await generateur.candidats_depuis_base(base, r)
    assert len(apres) == len(avant) - 1


async def test_les_exclusions_ne_viennent_que_des_convives_declares(base):
    await base.execute(
        "INSERT INTO preference_convive (convive_slug, ingredient_id, sens, origine, pose_le)"
        " VALUES ('elisa', 'saumon', 'exclut', 'saisie', '2026-12-01T10:00:00Z'),"
        " ('renaud', 'curry', 'exclut', 'saisie', '2026-12-01T10:00:00Z'),"
        " ('francis', 'citron', 'aime', 'saisie', '2026-12-01T10:00:00Z')")
    await base.commit()
    avec_elisa = await generateur.reglages_depuis_base(base, 7, ["francis", "elisa"], 28)
    assert avec_elisa.exclusions == frozenset({"saumon"})
    assert avec_elisa.aimes == frozenset({"citron"})
    sans_elisa = await generateur.reglages_depuis_base(base, 7, ["francis"], 28)
    assert sans_elisa.exclusions == frozenset()


async def test_une_exclusion_annule_un_gout(base):
    await base.execute(
        "INSERT INTO preference_convive (convive_slug, ingredient_id, sens, origine, pose_le)"
        " VALUES ('francis', 'citron', 'aime', 'saisie', '2026-12-01T10:00:00Z'),"
        " ('elisa', 'citron', 'exclut', 'saisie', '2026-12-01T10:00:00Z')")
    await base.commit()
    r = await generateur.reglages_depuis_base(base, 7, ["francis", "elisa"], 28)
    assert r.exclusions == frozenset({"citron"})
    assert r.aimes == frozenset()


async def test_la_fenetre_de_non_repetition_vient_de_l_historique(base):
    r = await generateur.reglages_depuis_base(base, 7, ["francis"], 28)
    candidats = await generateur.candidats_depuis_base(base, r)
    # Le schema exige `validee_le` des qu'une serie est validee : l'insertion le fournit.
    await base.execute("INSERT INTO serie_repas (id, demandee_le, nb_repas_demande, convives,"
                       " graine, etat, marge_restes, validee_le)"
                       " VALUES ('s1', '2026-11-20T10:00:00Z', 7, '[\"francis\"]', 1,"
                       " 'validee', 1.25, '2026-11-20T11:00:00Z')")
    await base.execute("INSERT INTO historique_repas (recette_id, serie_id, retenu_le)"
                       " VALUES (?, 's1', datetime('now', '-10 days'))", (candidats[0].id,))
    await base.execute("INSERT INTO historique_repas (recette_id, serie_id, retenu_le)"
                       " VALUES (?, 's1', datetime('now', '-40 days'))", (candidats[1].id,))
    await base.commit()

    r = await generateur.reglages_depuis_base(base, 7, ["francis"], 28)
    assert candidats[0].id in r.recentes, "10 jours est dans la fenetre de 28"
    assert candidats[1].id not in r.recentes, "40 jours est hors fenetre"
    r_sans_fenetre = await generateur.reglages_depuis_base(base, 7, ["francis"], 0)
    assert r_sans_fenetre.recentes == frozenset()


async def test_les_cibles_viennent_des_appareils_actifs(base):
    r = await generateur.reglages_depuis_base(base, 7, ["francis"], 28)
    defaut = {slug: part for slug, _, part, actif in stockage.APPAREILS_DEFAUT if actif}
    assert r.cibles == pytest.approx(defaut)
    assert sum(r.cibles.values()) == pytest.approx(1.0, abs=0.01)


async def test_un_appareil_inactif_n_a_pas_de_cible(base):
    await base.execute("UPDATE appareil SET actif = 0, part_cible = 0"
                       " WHERE slug = 'micro_ondes'")
    await base.commit()
    r = await generateur.reglages_depuis_base(base, 7, ["francis"], 28)
    assert "micro_ondes" not in r.cibles


async def test_composer_depuis_la_base_de_bout_en_bout(base):
    r = await generateur.reglages_depuis_base(base, 7, ["francis"], 28)
    candidats = await generateur.candidats_depuis_base(base, r)
    resultat = generateur.composer(candidats, r, graine=4321)
    assert resultat.complete
    assert len(resultat.repas) == 7
    assert resultat.equilibre["respecte"] is True


# --- diagnostic des exclusions bloquantes (T074, FR-015) ---

def test_les_exclusions_responsables_sont_nommees(candidats):
    """Une serie vide sans explication est inexploitable : il faut dire quoi lever."""
    exclus = {"blanc_de_poulet", "cuisse_de_poulet", "boeuf", "boeuf_hache", "porc", "lardons",
              "veau", "saumon", "cabillaud", "crevette", "moule", "oeuf", "tofu", "lentille",
              "pois_chiche", "haricot_rouge", "quinoa", "boulgour", "pates", "riz"}
    resultat = generateur.composer(
        candidats, reglages(nb_repas=7, exclusions=frozenset(exclus)), graine=3)
    assert resultat.complete is False
    assert resultat.motif == "exclusions_bloquantes"
    assert resultat.exclusions_bloquantes, "les exclusions en cause doivent etre nommees"
    premiere = resultat.exclusions_bloquantes[0]
    assert premiere["ingredient_id"] in exclus
    assert premiere["recettes_ecartees"] >= 1
    comptes = [e["recettes_ecartees"] for e in resultat.exclusions_bloquantes]
    assert comptes == sorted(comptes, reverse=True), "les plus couteuses d'abord"


def test_sans_exclusion_le_motif_reste_le_stock(candidats):
    resultat = generateur.composer(candidats[:2], reglages(nb_repas=7), graine=8)
    assert resultat.motif == "stock_insuffisant"
    assert resultat.exclusions_bloquantes == []


def test_une_exclusion_qui_n_ecarte_rien_n_est_pas_citee(candidats):
    bloquantes = generateur.exclusions_bloquantes(
        candidats, reglages(exclusions=frozenset({"zorglub", "ail"})))
    cites = {e["ingredient_id"] for e in bloquantes}
    assert "zorglub" not in cites
    assert "ail" in cites, "l'ail est dans plusieurs recettes de fixture"


def test_une_serie_complete_ne_porte_aucun_diagnostic(candidats):
    resultat = generateur.composer(candidats, reglages(), graine=12)
    assert resultat.complete
    assert resultat.exclusions_bloquantes == []
    assert resultat.diagnostic()["complete"] is True
