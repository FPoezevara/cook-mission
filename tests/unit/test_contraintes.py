"""Contraintes de composition d'une serie (T045, data-model.md §9, FR-017 a FR-020).

La distinction qui porte tout ce fichier : une contrainte **dure** ecarte un candidat, une
contrainte **souple** le fait seulement reculer dans l'ordre de preference. Les exclusions d'un
convive sont dures et ne sont jamais relachees (R9) ; les quotas d'appareil sont souples.
"""
from __future__ import annotations

import pytest
from app import contraintes
from app.contraintes import Candidat, Reglages

CIBLES = {"cookeo": 0.4, "airfryer": 0.3, "four": 0.2, "poele": 0.1}


def candidat(identifiant="r1", appareil="cookeo", proteine="volaille", feculent="riz",
             legume=1, frit=0, type_plat="plat", duree_min=25, secondaire=0, ingredients=()):
    return Candidat(id=identifiant, titre=f"Recette {identifiant}", appareil=appareil,
                    proteine=proteine, feculent=feculent, legume=legume, frit=frit,
                    type_plat=type_plat, duree_min=duree_min, appareil_secondaire=secondaire,
                    ingredients=frozenset(ingredients))


def reglages(**champs):
    base = {"nb_repas": 7, "cibles": CIBLES}
    base.update(champs)
    return Reglages(**base)


# --- contraintes dures : eligibilite ---

def test_un_candidat_ordinaire_est_eligible():
    assert contraintes.eligible(candidat(), reglages()) is None


def test_ingredient_exclu_ecarte_le_candidat():
    r = reglages(exclusions=frozenset({"coriandre"}))
    assert contraintes.eligible(candidat(ingredients=["coriandre", "riz"]), r) == "exclusion"
    assert contraintes.eligible(candidat(ingredients=["riz"]), r) is None


def test_type_de_plat_non_eligible_ecarte_le_candidat():
    r = reglages()
    assert contraintes.eligible(candidat(type_plat="dessert"), r) == "type_plat"
    assert contraintes.eligible(candidat(type_plat=None), r) == "type_plat"
    assert contraintes.eligible(candidat(type_plat="accompagnement"), r) is None


def test_recette_vue_recemment_ecartee_sauf_fenetre_relachee():
    r = reglages(recentes=frozenset({"r1"}))
    assert contraintes.eligible(candidat("r1"), r) == "fenetre_non_repetition"
    assert contraintes.eligible(candidat("r1"), r, fenetre_relachee=True) is None
    assert contraintes.eligible(candidat("r2"), r) is None


def test_un_evitement_fait_reculer_sans_ecarter():
    """Decision du 5 decembre : pour les enfants, une exclusion n'est pas une regle stricte."""
    r = reglages(evitements=frozenset({"coriandre"}))
    avec = candidat("a", ingredients=["coriandre", "riz"])
    sans = candidat("b", ingredients=["riz"])
    assert contraintes.eligible(avec, r) is None, "l'evitement n'ecarte pas"
    assert contraintes.score([], sans, r) > contraintes.score([], avec, r)


def test_un_evitement_pese_plus_qu_un_gout():
    """Si un enfant evite ce qu'un autre aime, la recette recule quand meme."""
    r = reglages(evitements=frozenset({"coriandre"}), aimes=frozenset({"citron"}))
    evitee = candidat("a", ingredients=["coriandre", "citron"])
    neutre = candidat("b", ingredients=["riz"])
    assert contraintes.score([], neutre, r) > contraintes.score([], evitee, r)


def test_une_exclusion_stricte_reste_dure():
    r = reglages(exclusions=frozenset({"coriandre"}))
    assert contraintes.eligible(candidat(ingredients=["coriandre"]), r) == "exclusion"


def test_le_plancher_tient_meme_quand_la_fenetre_est_relachee():
    """« On peut assouplir, mais pas dans la semaine » : le plancher n'est pas relachable."""
    r = reglages(recentes=frozenset({"r1", "r2"}), plancher=frozenset({"r1"}))
    assert contraintes.eligible(candidat("r1"), r) == "fenetre_plancher"
    assert contraintes.eligible(candidat("r1"), r, fenetre_relachee=True) == "fenetre_plancher"
    assert contraintes.eligible(candidat("r2"), r, fenetre_relachee=True) is None


def test_le_plancher_ne_figure_pas_dans_l_ordre_de_relachement():
    assert "fenetre_plancher" not in contraintes.ORDRE_RELACHEMENT


def test_deux_tags_suffisent_a_composer():
    """Feculent, legume et friture absents : la recette reste composable, sans leurs points."""
    r = reglages()
    sans = candidat(feculent=None, legume=None, frit=None)
    assert contraintes.eligible(sans, r) is None
    complet = candidat("r2", feculent="riz", legume=1, frit=0)
    assert contraintes.score([], complet, r) > contraintes.score([], sans, r)


def test_appareil_ou_proteine_manquant_ecarte_encore():
    r = reglages()
    assert contraintes.eligible(candidat(appareil=None), r) == "tag_manquant"
    assert contraintes.eligible(candidat(proteine=None), r) == "tag_manquant"


def test_recette_secondaire_ecartee_sauf_autorisation():
    """FR-010c : une recette d'appareil a source dediee venue d'un generaliste est en reserve."""
    r = reglages()
    assert contraintes.eligible(candidat(secondaire=1), r) == "appareil_secondaire"
    assert contraintes.eligible(candidat(secondaire=1), reglages(
        secondaires_autorises=True)) is None


def test_tag_manquant_ecarte_le_candidat():
    r = reglages()
    assert contraintes.eligible(candidat(appareil=None), r) == "tag_manquant"
    assert contraintes.eligible(candidat(proteine=None), r) == "tag_manquant"


def test_exclusion_prime_sur_la_fenetre():
    """L'ordre des motifs compte : la fenetre est relachable, l'exclusion jamais."""
    r = reglages(exclusions=frozenset({"riz"}), recentes=frozenset({"r1"}))
    assert contraintes.eligible(candidat("r1", ingredients=["riz"]), r,
                                fenetre_relachee=True) == "exclusion"


# --- contraintes dures : placement ---

def test_deux_repas_consecutifs_sur_le_meme_appareil_refuses():
    serie = [candidat("r1", appareil="cookeo")]
    assert contraintes.placement_possible(serie, candidat("r2", appareil="cookeo")) == "appareil"
    assert contraintes.placement_possible(serie, candidat("r2", appareil="four",
                                                          proteine="poisson")) is None


def test_deux_repas_consecutifs_de_la_meme_proteine_refuses():
    serie = [candidat("r1", proteine="volaille")]
    candidat_meme = candidat("r2", appareil="four", proteine="volaille")
    assert contraintes.placement_possible(serie, candidat_meme) == "proteine"


def test_la_contrainte_ne_porte_que_sur_le_repas_precedent():
    serie = [candidat("r1", appareil="cookeo"), candidat("r2", appareil="four",
                                                         proteine="poisson")]
    assert contraintes.placement_possible(serie, candidat("r3", appareil="cookeo",
                                                          proteine="porc")) is None


def test_une_recette_n_apparait_qu_une_fois_par_serie():
    serie = [candidat("r1")]
    assert contraintes.placement_possible(serie, candidat("r1")) == "deja_dans_la_serie"


def test_premier_repas_sans_contrainte_de_placement():
    assert contraintes.placement_possible([], candidat()) is None


# --- equilibre ---

def serie_type():
    return [
        candidat("a", appareil="cookeo", proteine="volaille", frit=0, legume=1),
        candidat("b", appareil="four", proteine="poisson", frit=0, legume=1),
        candidat("c", appareil="poele", proteine="vegetal", frit=0, legume=1),
        candidat("d", appareil="airfryer", proteine="porc", frit=1, legume=0),
        candidat("e", appareil="four", proteine="fruits_de_mer", frit=0, legume=1),
    ]


def serie_conforme():
    """Serie de cinq repas qui tient tous les plafonds par defaut, poissons_max inclus."""
    serie = serie_type()
    serie[4] = candidat("e", appareil="four", proteine="viande_rouge", frit=0, legume=1)
    return serie


def test_comptage_de_l_equilibre():
    mesure = contraintes.equilibre(serie_type())
    assert mesure["poissons"] == 2, "poisson et fruits de mer comptent ensemble"
    assert mesure["sans_viande"] == 1, "seuls vegetal et oeuf comptent comme sans viande"
    assert mesure["frits"] == 1
    assert mesure["legumes"] == 4


def test_plafonds_respectes_sur_une_serie_equilibree():
    assert contraintes.equilibre_respecte(serie_conforme(), reglages(nb_repas=5)) is True


def test_deux_poissons_rompent_le_plafond_haut():
    """Decision 1.2 : un poisson par semaine, pas deux. Les fruits de mer comptent dedans."""
    assert contraintes.equilibre_respecte(serie_type(), reglages(nb_repas=5)) is False
    relache = reglages(nb_repas=5, plafonds={**contraintes.PLAFONDS_DEFAUT, "poissons_max": 2})
    assert contraintes.equilibre_respecte(serie_type(), relache) is True


def test_le_plafond_haut_de_poisson_elague_la_branche():
    """Une serie deja au-dela du plafond ne peut plus revenir : la branche est morte."""
    r = reglages(nb_repas=5)
    assert contraintes.equilibre_encore_atteignable(serie_type()[:2], r) is True
    deux_poissons = [candidat("a", proteine="poisson"),
                     candidat("b", appareil="four", proteine="fruits_de_mer")]
    assert contraintes.equilibre_encore_atteignable(deux_poissons, r) is False


def test_le_score_penalise_un_poisson_de_trop():
    r = reglages(nb_repas=5)
    deja = [candidat("a", appareil="four", proteine="poisson")]
    poisson = contraintes.score(deja, candidat("b", appareil="poele", proteine="poisson"), r)
    autre = contraintes.score(deja, candidat("c", appareil="poele", proteine="porc"), r)
    assert autre > poisson


def test_trop_de_fritures_rompt_l_equilibre():
    serie = serie_conforme()
    serie[0] = candidat("a", appareil="cookeo", proteine="volaille", frit=1)
    serie[2] = candidat("c", appareil="poele", proteine="vegetal", frit=1)
    assert contraintes.equilibre_respecte(serie, reglages(nb_repas=5)) is False


def test_absence_de_poisson_rompt_l_equilibre():
    serie = [candidat(str(i), appareil="cookeo", proteine="volaille") for i in range(5)]
    assert contraintes.equilibre_respecte(serie, reglages(nb_repas=5)) is False


def test_plafonds_ne_s_appliquent_pas_sous_le_seuil():
    """Sur quatre repas ou moins, exiger un poisson et un repas sans viande serait absurde."""
    serie = [candidat(str(i), appareil="cookeo", proteine="volaille") for i in range(4)]
    assert contraintes.equilibre_respecte(serie, reglages(nb_repas=4)) is True
    assert contraintes.equilibre_respecte(serie, reglages(nb_repas=4, plafonds={
        **contraintes.PLAFONDS_DEFAUT, "seuil_application": 3})) is False


def test_seuil_d_application_par_defaut_a_cinq():
    assert contraintes.PLAFONDS_DEFAUT["seuil_application"] == 5


# --- repartition et score ---

def test_repartition_par_appareil():
    assert contraintes.repartition(serie_type()) == {"cookeo": 1, "four": 2, "poele": 1,
                                                     "airfryer": 1}


def test_le_score_favorise_l_appareil_le_plus_en_retard_sur_sa_cible():
    serie = [candidat("a", appareil="cookeo"), candidat("b", appareil="cookeo")]
    r = reglages()
    en_retard = contraintes.score(serie, candidat("c", appareil="airfryer", proteine="poisson"), r)
    en_avance = contraintes.score(serie, candidat("d", appareil="cookeo", proteine="poisson"), r)
    assert en_retard > en_avance


def test_le_score_favorise_un_ingredient_aime():
    r = reglages(aimes=frozenset({"citron"}))
    avec = contraintes.score([], candidat("a", ingredients=["citron", "riz"]), r)
    sans = contraintes.score([], candidat("b", ingredients=["riz"]), r)
    assert avec > sans


# --- penalite de duree (decision 1.5 du 5 decembre) ---

def test_une_recette_sous_le_seuil_n_est_pas_penalisee():
    r = reglages()
    assert contraintes.penalite_duree(candidat(duree_min=20), r) == 0.0
    assert contraintes.penalite_duree(candidat(duree_min=30), r) == 0.0


def test_la_penalite_croit_avec_le_depassement_puis_plafonne():
    r = reglages()
    courte = contraintes.penalite_duree(candidat(duree_min=45), r)
    longue = contraintes.penalite_duree(candidat(duree_min=60), r)
    interminable = contraintes.penalite_duree(candidat(duree_min=180), r)
    assert courte < 0
    assert longue < courte
    assert interminable == longue, "la penalite plafonne au double de la duree de confort"
    assert longue == pytest.approx(contraintes.POIDS_DUREE)


def test_une_duree_inconnue_n_est_pas_penalisee():
    """On ne reproche pas a une recette ce que la source n'a pas publie."""
    assert contraintes.penalite_duree(candidat(duree_min=None), reglages()) == 0.0


def test_un_seuil_nul_desactive_la_penalite():
    r = reglages(duree_confort=0)
    assert contraintes.penalite_duree(candidat(duree_min=240), r) == 0.0


def test_le_score_fait_reculer_la_recette_longue_sans_l_ecarter():
    r = reglages()
    longue = candidat("a", duree_min=90)
    courte = candidat("b", duree_min=20)
    assert contraintes.score([], courte, r) > contraintes.score([], longue, r)
    assert contraintes.eligible(longue, r) is None, "souple : elle reste composable"


def test_le_score_penalise_une_proteine_deja_servie():
    serie = [candidat("a", proteine="volaille"), candidat("b", appareil="four",
                                                           proteine="poisson")]
    r = reglages()
    nouvelle = contraintes.score(serie, candidat("c", appareil="poele", proteine="porc"), r)
    repetee = contraintes.score(serie, candidat("d", appareil="poele", proteine="volaille"), r)
    assert nouvelle > repetee


def test_le_score_prefere_une_recette_non_secondaire():
    r = reglages(secondaires_autorises=True)
    principale = contraintes.score([], candidat("a", secondaire=0), r)
    secondaire = contraintes.score([], candidat("b", secondaire=1), r)
    assert principale > secondaire


def test_le_score_ne_depend_pas_de_l_ordre_d_appel():
    r = reglages()
    c = candidat("a")
    assert contraintes.score([], c, r) == pytest.approx(contraintes.score([], c, r))
