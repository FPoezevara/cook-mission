"""Machine a etats de Recette et ecriture en base (T035, data-model.md §1).

Les cinq transitions du modele sont exercees une par une, plus les deux refus d'ecriture :
une recette ecartee ne revient jamais, et une variante d'un groupe Cookeo deja connu non plus.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from app import extraction, stockage
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def voc():
    return charger(RACINE / "cook_mission" / "vocabulaire")


@pytest.fixture
async def base(tmp_path):
    cx = await stockage.ouvrir(str(tmp_path / "t.db"))
    yield cx
    await cx.close()


def _brute(**champs):
    brute = {"source_slug": "cookeo", "url_canonique": "cookeo://recette/1",
             "titre": "Poulet au curry", "etapes": ["Mettre en cuisson sous pression."],
             "appareil": "cookeo", "parts": 4, "parts_supposees": 0, "type_plat": "plat",
             "lignes": [{"texte_source": "2 blancs de poulet"},
                        {"texte_source": "150 g de riz"},
                        {"texte_source": "1 oignon"}]}
    brute.update(champs)
    return brute


# --- decision d'etat ---

def test_etat_resolue_quand_tout_est_la():
    assert stockage.etat_cible("cookeo", "volaille", "riz", 1, 0, 4, 3, 0) == ("resolue", None)


def test_etat_en_consolidation_sur_ligne_non_rattachee():
    etat, motif = stockage.etat_cible("cookeo", "volaille", "riz", 1, 0, 4, 3, 1)
    assert (etat, motif) == ("en_consolidation", None)


@pytest.mark.parametrize("manquant", [0, 1])
def test_etat_en_consolidation_sur_tag_structurant_manquant(manquant):
    """Seuls l'appareil et la proteine conditionnent la composition (decision du 5 decembre)."""
    tags = ["cookeo", "volaille", "riz", 1, 0]
    tags[manquant] = None
    etat, _ = stockage.etat_cible(*tags, 4, 3, 0)
    assert etat == "en_consolidation"


@pytest.mark.parametrize("manquant", [2, 3, 4])
def test_un_tag_de_preference_manquant_n_empeche_pas_la_resolution(manquant):
    """Feculent, legume et friture ne pesent que dans l'ordre de preference : absents, zero point.

    Les exiger mettait en consolidation des recettes parfaitement composables.
    """
    tags = ["cookeo", "volaille", "riz", 1, 0]
    tags[manquant] = None
    etat, motif = stockage.etat_cible(*tags, 4, 3, 0)
    assert (etat, motif) == ("resolue", None)


def test_recette_sans_ingredient_ecartee():
    assert stockage.etat_cible("cookeo", "volaille", "riz", 1, 0, 4, 0, 0) == (
        "ecartee", stockage.MOTIF_AUCUN_INGREDIENT)


# --- ecriture ---

async def test_enregistrement_resolu(base, voc):
    extraite = extraction.extraire(_brute(), voc)
    assert await stockage.enregistrer(base, extraite) == ("creee", "resolue")
    async with base.execute(
        "SELECT etat, resolue_le, parts, type_plat FROM recette WHERE id = ?",
        (extraite.id,)) as cur:
        ligne = await cur.fetchone()
    assert ligne["etat"] == "resolue"
    assert ligne["resolue_le"] is not None
    assert (ligne["parts"], ligne["type_plat"]) == (4, "plat")
    async with base.execute(
        "SELECT count(*) FROM ligne_ingredient WHERE recette_id = ?", (extraite.id,)) as cur:
        assert (await cur.fetchone())[0] == 3


async def test_enregistrement_en_consolidation_sur_ingredient_inconnu(base, voc):
    extraite = extraction.extraire(
        _brute(lignes=[{"texte_source": "2 blancs de poulet"}, {"texte_source": "1 zorglub"}]),
        voc)
    statut, etat = await stockage.enregistrer(base, extraite)
    assert (statut, etat) == ("creee", "en_consolidation")
    async with base.execute(
        "SELECT resolue_le FROM recette WHERE id = ?", (extraite.id,)) as cur:
        assert (await cur.fetchone())["resolue_le"] is None


async def test_enregistrement_sans_ingredient_ecarte(base, voc):
    extraite = extraction.extraire(_brute(lignes=[]), voc)
    assert await stockage.enregistrer(base, extraite) == ("creee", "ecartee")
    async with base.execute(
        "SELECT motif_ecart FROM recette WHERE id = ?", (extraite.id,)) as cur:
        assert (await cur.fetchone())["motif_ecart"] == stockage.MOTIF_AUCUN_INGREDIENT


async def test_reecriture_remplace_les_lignes(base, voc):
    extraite = extraction.extraire(_brute(), voc)
    await stockage.enregistrer(base, extraite)
    reduite = extraction.extraire(_brute(lignes=[{"texte_source": "2 blancs de poulet"}]), voc)
    assert await stockage.enregistrer(base, reduite) == ("mise_a_jour", "resolue")
    async with base.execute(
        "SELECT count(*) FROM ligne_ingredient WHERE recette_id = ?", (extraite.id,)) as cur:
        assert (await cur.fetchone())[0] == 1


async def test_recette_ecartee_jamais_reecrite(base, voc):
    extraite = extraction.extraire(_brute(), voc)
    await stockage.enregistrer(base, extraite)
    assert await stockage.ecarter(base, extraite.id, "trop longue")
    assert await stockage.enregistrer(base, extraite) == ("ignoree_ecartee", "ecartee")
    async with base.execute(
        "SELECT etat, motif_ecart FROM recette WHERE id = ?", (extraite.id,)) as cur:
        ligne = await cur.fetchone()
    assert (ligne["etat"], ligne["motif_ecart"]) == ("ecartee", "trop longue")


async def test_ecart_sans_motif_refuse(base, voc):
    extraite = extraction.extraire(_brute(), voc)
    await stockage.enregistrer(base, extraite)
    with pytest.raises(ValueError):
        await stockage.ecarter(base, extraite.id, "   ")


async def test_ecart_d_une_recette_inconnue(base):
    assert await stockage.ecarter(base, "inconnue", "motif") is False


async def test_variante_du_meme_groupe_cookeo_ignoree(base, voc):
    quatre = extraction.extraire(_brute(cookeo_grouping_id="G42"), voc)
    six = extraction.extraire(_brute(url_canonique="cookeo://recette/2",
                                     cookeo_grouping_id="G42"), voc)
    assert await stockage.enregistrer(base, quatre) == ("creee", "resolue")
    assert await stockage.enregistrer(base, six) == ("ignoree_doublon", "ecartee")
    async with base.execute("SELECT count(*) FROM recette") as cur:
        assert (await cur.fetchone())[0] == 1


# --- reevaluation ---

async def test_reevaluation_resout_apres_rattachement(base, voc):
    extraite = extraction.extraire(
        _brute(lignes=[{"texte_source": "2 blancs de poulet"}, {"texte_source": "1 zorglub"}]),
        voc)
    await stockage.enregistrer(base, extraite)
    await base.execute(
        "UPDATE ligne_ingredient SET ingredient_id = 'oignon', analyse_par = 'consolidation'"
        " WHERE recette_id = ? AND ingredient_id IS NULL", (extraite.id,))
    await base.commit()
    assert await stockage.reevaluer(base, extraite.id) == "resolue"
    async with base.execute(
        "SELECT resolue_le FROM recette WHERE id = ?", (extraite.id,)) as cur:
        assert (await cur.fetchone())["resolue_le"] is not None


async def test_reevaluation_ramene_en_consolidation_sur_ligne_invalidee(base, voc):
    extraite = extraction.extraire(_brute(), voc)
    await stockage.enregistrer(base, extraite)
    await base.execute(
        "UPDATE ligne_ingredient SET ingredient_id = NULL WHERE recette_id = ? AND rang = 1",
        (extraite.id,))
    await base.commit()
    assert await stockage.reevaluer(base, extraite.id) == "en_consolidation"
    async with base.execute(
        "SELECT resolue_le FROM recette WHERE id = ?", (extraite.id,)) as cur:
        assert (await cur.fetchone())["resolue_le"] is None


async def test_reevaluation_ne_ressuscite_pas_un_ecart(base, voc):
    extraite = extraction.extraire(_brute(), voc)
    await stockage.enregistrer(base, extraite)
    await stockage.ecarter(base, extraite.id, "decision de Francis")
    assert await stockage.reevaluer(base, extraite.id) == "ecartee"


async def test_reevaluation_d_une_recette_inconnue(base):
    assert await stockage.reevaluer(base, "inconnue") is None


def test_identifiant_ordonne_croissant():
    suite = [stockage.nouvel_id() for _ in range(5)]
    assert suite == sorted(suite)
    assert len(set(suite)) == 5


# --- file des categories a traduire (R15) ---

async def test_categorie_non_traduite_bloque_l_eligibilite_et_entre_en_file(base, voc):
    """Une categorie que le vocabulaire ne connait pas laisse la recette en stock, hors generation.

    C'est le pendant exact des lignes d'ingredients non rattachees : la recette est resolue, elle
    est juste inutilisable en repas tant que `types_plat` ne sait pas traduire sa categorie.
    """
    for i, categorie in enumerate(["Plat principal", "Feuilletes", "Feuilletes"]):
        extraite = extraction.extraire(
            _brute(source_slug="cuisineaz", url_canonique=f"https://cuisineaz/{i}",
                   appareil="four", type_plat=None, categorie_source=categorie), voc)
        assert await stockage.enregistrer(base, extraite) == ("creee", "resolue")

    compteurs = await stockage.compteurs_stock(base)
    assert compteurs["resolues"] == 3
    assert compteurs["eligibles"] == 1, "seule la recette a categorie traduite est eligible"
    assert compteurs["categories_en_attente"] == 1, "comptees une fois, pas par recette"

    file = await stockage.categories_en_attente(base)
    assert file == [{"categorie_source": "Feuilletes", "source_slug": "cuisineaz", "n": 2}]


async def test_categorie_brute_conservee_meme_quand_elle_est_traduite(base, voc):
    extraite = extraction.extraire(
        _brute(type_plat=None, categorie_source="Gateaux Au Yaourt"), voc)
    await stockage.enregistrer(base, extraite)
    recette = await stockage.recette_complete(base, extraite.id)
    assert recette["type_plat"] == "dessert"
    assert recette["categorie_source"] == "Gateaux Au Yaourt"
    assert (await stockage.compteurs_stock(base))["categories_en_attente"] == 0


async def test_type_de_plat_de_la_source_prime_sur_la_categorie(base, voc):
    """Le catalogue Cookeo donne `type_plat` directement : le vocabulaire ne le recalcule pas."""
    extraite = extraction.extraire(
        _brute(type_plat="dessert", categorie_source="Plat principal"), voc)
    assert extraite.type_plat == "dessert"
