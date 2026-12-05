"""Contrat du lot de consolidation (T078, contracts/consolidation.md).

Quatre exigences y sont verifiees, et chacune porte la decroissance de la charge manuelle. Le
regroupement des lignes identiques, qui fait qu'une formulation ne se traite qu'une fois pour
toutes les recettes qui l'emploient. L'application partielle, parce qu'une coquille ne doit pas
couter une passe entiere. L'ecriture dans les fichiers du vocabulaire, pour que le resultat soit
commitable. Et l'idempotence, pour qu'un rejeu ne cree ni doublon ni seconde resolution.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from app import consolidation, extraction, stockage
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]
VOCABULAIRE = RACINE / "cook_mission" / "vocabulaire"


@pytest.fixture
def dossier(tmp_path):
    """Copie du vocabulaire : la consolidation ecrit dedans, le depot ne doit pas bouger."""
    cible = tmp_path / "vocabulaire"
    shutil.copytree(VOCABULAIRE, cible)
    return cible


@pytest.fixture
async def base(tmp_path, dossier):
    voc = charger(dossier)
    cx = await stockage.ouvrir(str(tmp_path / "t.db"))
    cx.voc = voc
    yield cx
    await cx.close()


async def _recette(base, identifiant, lignes, titre="Plat", appareil="four", etapes=None):
    brute = {"source_slug": "marmiton", "url_canonique": f"https://marmiton/{identifiant}",
             "titre": titre,
             "etapes": etapes if etapes is not None else ["Enfourner 30 min.", "Servir."],
             "appareil": appareil,
             "parts": 4, "parts_supposees": 0, "type_plat": "plat",
             "lignes": [{"texte_source": texte} for texte in lignes]}
    extraite = extraction.extraire(brute, base.voc)
    await stockage.enregistrer(base, extraite)
    return extraite.id


# --- export ---

async def test_format_de_l_export(base, dossier):
    await _recette(base, "1", ["2 blancs de poulet", "1 zorglub frais"])
    lot = await consolidation.exporter(base, base.voc)
    assert lot["lot"].startswith("lot-")
    assert lot["vocabulaire_version"] == 1
    assert "ail" in lot["ingredients_connus"]
    assert "gramme" in lot["unites_connues"]
    assert len(lot["lignes"]) == 1
    ligne = lot["lignes"][0]
    assert ligne["texte_source"] == "1 zorglub frais"
    assert ligne["source_slug"] == "marmiton"
    assert ligne["recette_titre"] == "Plat"
    assert ligne["echec"] in ("ingredient_inconnu", "unite_inconnue",
                              "quantite_illisible", "structure_non_reconnue")
    assert ligne["ref"] == [f"{(await _refs(base))[0]}"]


async def _refs(base):
    async with base.execute(
        "SELECT recette_id || ':' || rang FROM ligne_ingredient"
        " WHERE ingredient_id IS NULL ORDER BY recette_id, rang") as cur:
        return [valeur async for (valeur,) in cur]


async def test_les_lignes_identiques_sont_regroupees_avec_toutes_leurs_ref(base):
    """C'est ce qui fait decroitre la charge : une formulation traitee une fois vaut pour toutes."""
    await _recette(base, "1", ["2 blancs de poulet", "1 zorglub frais"], titre="A")
    await _recette(base, "2", ["150 g de riz", "1 zorglub frais"], titre="B")
    await _recette(base, "3", ["1 zorglub frais"], titre="C")
    lot = await consolidation.exporter(base, base.voc)
    assert len(lot["lignes"]) == 1, "une seule entree pour trois recettes"
    assert len(lot["lignes"][0]["ref"]) == 3
    assert all(":" in reference for reference in lot["lignes"][0]["ref"])


async def test_les_lignes_facultatives_et_ecartees_ne_sont_pas_exportees(base):
    await _recette(base, "1", ["1 brouzouf (facultatif)"])
    identifiant = await _recette(base, "2", ["1 zorglub"])
    await stockage.ecarter(base, identifiant, "test")
    lot = await consolidation.exporter(base, base.voc)
    assert lot["lignes"] == []


async def test_les_recettes_sans_tag_sont_signalees(base):
    """Des etapes qui ne nomment aucun appareil : c'est exactement le cas a consolider."""
    await _recette(base, "1", ["2 blancs de poulet"], appareil=None,
                   etapes=["Melanger le tout.", "Laisser reposer 10 minutes."])
    lot = await consolidation.exporter(base, base.voc)
    assert len(lot["tags_manquants"]) == 1
    entree = lot["tags_manquants"][0]
    assert entree["manque"] == ["appareil"]
    assert entree["etapes_extrait"][0].startswith("Melanger")


async def test_le_lot_est_enregistre_et_listable(base):
    await _recette(base, "1", ["1 zorglub"])
    lot = await consolidation.exporter(base, base.voc)
    await consolidation.enregistrer_lot(base, lot)
    liste = await consolidation.lots(base)
    assert liste[0]["id"] == lot["lot"]
    assert liste[0]["nb_lignes"] == 1
    assert liste[0]["reimporte_le"] is None


# --- reimport ---

async def test_une_ligne_rattachee_resout_la_recette(base, dossier):
    identifiant = await _recette(base, "1", ["2 blancs de poulet", "1 zorglub"])
    async with base.execute("SELECT etat FROM recette WHERE id = ?", (identifiant,)) as cur:
        assert (await cur.fetchone())[0] == "en_consolidation"

    lot = {"lot": "lot-20261205-0100", "lignes": [
        {"ref": f"{identifiant}:2", "ingredient_id": "oignon", "quantite": 1, "unite": None}]}
    resultat, modifie = await consolidation.importer(base, lot, dossier, base.voc)
    assert resultat.lignes_rattachees == 1
    assert resultat.recettes_resolues == 1
    assert resultat.rejets == []
    assert modifie is False
    async with base.execute("SELECT etat, analyse_par FROM recette r"
                            " JOIN ligne_ingredient li ON li.recette_id = r.id"
                            " WHERE r.id = ? AND li.rang = 2", (identifiant,)) as cur:
        etat, analyse = await cur.fetchone()
    assert etat == "resolue"
    assert analyse == "consolidation"


async def test_un_ingredient_nouveau_est_ecrit_dans_le_vocabulaire(base, dossier):
    """Regle 3 : dans les fichiers, pas en base, pour etre commitable."""
    identifiant = await _recette(base, "1", ["2 blancs de poulet", "1 sumac"])
    lot = {"lot": "l", "ingredients_nouveaux": [{
        "slug": "sumac", "libelle": "sumac", "formulations": ["sumac"], "categorie": "aromate",
        "proteine": None, "rayon": "epicerie", "unite_achat": "gramme", "pas_achat": 50}],
        "lignes": [{"ref": f"{identifiant}:2", "ingredient_id": "sumac", "quantite": 1}]}
    resultat, modifie = await consolidation.importer(base, lot, dossier, base.voc)
    assert resultat.ingredients_crees == 1
    assert resultat.lignes_rattachees == 1
    assert modifie is True
    donnees = json.loads((dossier / "ingredients.json").read_text())
    slugs = [entree["slug"] for entree in donnees["ingredients"]]
    assert "sumac" in slugs
    assert slugs == sorted(slugs), "le fichier reste trie, pour un diff git lisible"


async def test_une_formulation_deja_attribuee_est_rejetee(base, dossier):
    """Regle 2 : le conflit appartient a Francis, l'add-on ne tranche pas."""
    lot = {"lot": "l", "ingredients_nouveaux": [{
        "slug": "aromate_mystere", "libelle": "mystere", "formulations": ["ail"],
        "categorie": "aromate"}]}
    resultat, _ = await consolidation.importer(base, lot, dossier, base.voc)
    assert resultat.ingredients_crees == 0
    assert len(resultat.rejets) == 1
    assert "deja attribuee a 'ail'" in resultat.rejets[0].raison


async def test_un_slug_connu_voit_ses_formulations_fusionnees_sans_ecrasement(base, dossier):
    avant = json.loads((dossier / "ingredients.json").read_text())
    ail_avant = next(i for i in avant["ingredients"] if i["slug"] == "ail")
    lot = {"lot": "l", "ingredients_nouveaux": [{
        "slug": "ail", "libelle": "AIL EN POUDRE", "formulations": ["ail nouveau"],
        "categorie": "aromate", "rayon": "autre"}]}
    resultat, _ = await consolidation.importer(base, lot, dossier, base.voc)
    assert resultat.ingredients_fusionnes == 1
    apres = json.loads((dossier / "ingredients.json").read_text())
    ail = next(i for i in apres["ingredients"] if i["slug"] == "ail")
    assert "ail nouveau" in ail["formulations"]
    assert set(ail_avant["formulations"]) <= set(ail["formulations"])
    assert ail["libelle"] == ail_avant["libelle"], "les champs existants ne sont pas ecrases"
    assert ail["rayon"] == ail_avant["rayon"]


async def test_application_partielle_d_un_lot_dont_une_entree_est_invalide(base, dossier):
    """Regle 1 : un lot n'est jamais rejete en bloc."""
    identifiant = await _recette(base, "1", ["2 blancs de poulet", "1 zorglub", "1 brouzouf"])
    lot = {"lot": "l",
           "ingredients_nouveaux": [
               {"slug": "sumac", "libelle": "sumac", "formulations": ["sumac"],
                "categorie": "aromate"},
               {"slug": "mauvais", "formulations": [], "categorie": "aromate"},
               {"slug": "autre", "formulations": ["x"], "categorie": "inventee"}],
           "lignes": [
               {"ref": f"{identifiant}:2", "ingredient_id": "sumac"},
               {"ref": f"{identifiant}:3", "ingredient_id": "inconnu_du_vocabulaire"},
               {"ref": "sans_rang", "ingredient_id": "ail"}]}
    resultat, _ = await consolidation.importer(base, lot, dossier, base.voc)
    assert resultat.ingredients_crees == 1
    assert resultat.lignes_rattachees == 1
    raisons = [rejet.raison for rejet in resultat.rejets]
    assert len(raisons) == 4, raisons
    assert any("formulations vide" in r for r in raisons)
    assert any("categorie" in r for r in raisons)
    assert any("inconnu du vocabulaire" in r for r in raisons)
    assert any("id:rang" in r for r in raisons)


async def test_un_tag_humain_porte_une_confiance_pleine(base, dossier):
    """Regle 5 : une interpretation humaine ne repasse pas au plancher des regles."""
    identifiant = await _recette(base, "1", ["2 blancs de poulet"], appareil=None)
    lot = {"lot": "l", "tags": [{"recette_id": identifiant, "appareil": "four"}]}
    resultat, _ = await consolidation.importer(base, lot, dossier, base.voc)
    assert resultat.tags_appliques == 1
    async with base.execute(
        "SELECT appareil, appareil_confiance, etat FROM recette WHERE id = ?",
        (identifiant,)) as cur:
        appareil, confiance, etat = await cur.fetchone()
    assert (appareil, confiance) == ("four", 1.0)
    assert etat == "resolue"


async def test_une_ligne_declaree_facultative_sans_ingredient_passe(base, dossier):
    identifiant = await _recette(base, "1", ["2 blancs de poulet", "papier sulfurise"])
    lot = {"lot": "l", "lignes": [{"ref": f"{identifiant}:2", "facultatif": True}]}
    resultat, _ = await consolidation.importer(base, lot, dossier, base.voc)
    assert resultat.lignes_rattachees == 1
    assert resultat.recettes_resolues == 1


async def test_le_rejeu_du_meme_lot_est_idempotent(base, dossier):
    """Regle 6 : ni doublon de vocabulaire, ni seconde resolution."""
    identifiant = await _recette(base, "1", ["2 blancs de poulet", "1 sumac"])
    lot = {"lot": "lot-20261205-0200", "ingredients_nouveaux": [{
        "slug": "sumac", "libelle": "sumac", "formulations": ["sumac"], "categorie": "aromate"}],
        "lignes": [{"ref": f"{identifiant}:2", "ingredient_id": "sumac"}]}
    premier, _ = await consolidation.importer(base, lot, dossier, base.voc)
    voc = charger(dossier)
    second, modifie = await consolidation.importer(base, lot, dossier, voc)

    assert premier.ingredients_crees == 1
    assert second.ingredients_crees == 0
    assert second.ingredients_fusionnes == 0
    assert modifie is False
    assert second.lignes_rattachees == 1, "la ligne est reecrite a l'identique"
    assert second.recettes_resolues == 1
    donnees = json.loads((dossier / "ingredients.json").read_text())
    assert [i["slug"] for i in donnees["ingredients"]].count("sumac") == 1


async def test_une_unite_nouvelle_est_validee_contre_son_contrat(base, dossier):
    lot = {"lot": "l", "unites_nouvelles": [
        {"slug": "lichette", "libelle": "lichette", "abreviations": ["lichettes"],
         "dimension": "denombrement", "expression_pint": None},
        {"slug": "mauvaise", "libelle": "x", "dimension": "masse", "expression_pint": None},
        {"slug": "bizarre", "libelle": "y", "dimension": "denombrement",
         "expression_pint": "1 * gram"}]}
    resultat, _ = await consolidation.importer(base, lot, dossier, base.voc)
    assert resultat.unites_creees == 1
    raisons = [rejet.raison for rejet in resultat.rejets]
    assert any("expression pint" in r for r in raisons)
    donnees = json.loads((dossier / "unites.json").read_text())
    assert "lichette" in [u["slug"] for u in donnees["unites"]]


async def test_le_lot_vide_ne_fait_rien(base, dossier):
    resultat, modifie = await consolidation.importer(base, {"lot": "l"}, dossier, base.voc)
    assert resultat.en_dict()["lignes_rattachees"] == 0
    assert modifie is False


# --- validation des tags d'un lot ---

async def test_un_appareil_inconnu_est_rejete_et_non_leve(base, dossier):
    """Une valeur hors enumeration levait une IntegrityError et faisait echouer tout le lot."""
    identifiant = await _recette(base, "1", ["200 g de farine"])
    resultat, _ = await consolidation.importer(
        base, {"lot": "l1", "tags": [
            {"recette_id": identifiant, "appareil": "gaufrier"},
            {"recette_id": identifiant, "appareil": "four"},
        ]}, dossier, base.voc)
    assert resultat.tags_appliques == 1
    assert [r.raison for r in resultat.rejets if "gaufrier" in r.raison]
    async with base.execute("SELECT appareil FROM recette WHERE id = ?", (identifiant,)) as cur:
        assert (await cur.fetchone())[0] == "four", "le tag valide du meme lot est passe"


async def test_un_type_de_plat_inconnu_est_rejete(base, dossier):
    identifiant = await _recette(base, "1", ["200 g de farine"])
    resultat, _ = await consolidation.importer(
        base, {"lot": "l1", "tags": [{"recette_id": identifiant, "type_plat": "zorglub"}]},
        dossier, base.voc)
    assert resultat.tags_appliques == 0
    assert resultat.rejets


async def test_sans_cuisson_est_un_appareil_admis(base, dossier):
    """Salades composees, tartares, carpaccios : sans appareil, mais composables."""
    identifiant = await _recette(base, "1", ["200 g de farine"])
    resultat, _ = await consolidation.importer(
        base, {"lot": "l1", "tags": [{"recette_id": identifiant, "appareil": "sans_cuisson",
                                      "type_plat": "plat"}]},
        dossier, base.voc)
    assert resultat.tags_appliques == 1
    assert resultat.rejets == []


async def test_le_drapeau_de_garde_manger_est_ecrit_quand_il_contredit_la_categorie(dossier):
    voc = charger(dossier)
    consolidation.ecrire_vocabulaire(dossier, [
        {"slug": "mirin", "libelle": "Mirin", "formulations": ["mirin"],
         "categorie": "epicerie", "garde_manger": True},
        {"slug": "bisque", "libelle": "Bisque", "formulations": ["bisque"],
         "categorie": "epicerie", "garde_manger": False},
    ], [], voc)
    relu = charger(dossier)
    assert relu.ingredients["mirin"].garde_manger is True, "defaut de la categorie, conserve"
    assert relu.ingredients["bisque"].garde_manger is False, "contredit sa categorie"


# --- classement des categories de source (decision 1.4 du 5 decembre) ---

async def _recette_categorisee(base, identifiant, categorie):
    brute = {"source_slug": "cuisineaz", "url_canonique": f"https://cuisineaz/{identifiant}",
             "titre": "Feuillete", "etapes": ["Enfourner 20 min."], "appareil": "four",
             "parts": 4, "parts_supposees": 0, "categorie_source": categorie,
             "lignes": [{"texte_source": "200 g de farine"}]}
    extraite = extraction.extraire(brute, base.voc)
    await stockage.enregistrer(base, extraite)
    return extraite.id


async def test_un_libelle_livre_classe_les_recettes_au_demarrage(base, dossier):
    """Les libelles de categorie livres avec une version profitent au stock deja en place."""
    identifiant = await _recette_categorisee(base, "1", "Cocktail de Noel au rhum")
    async with base.execute("SELECT type_plat FROM recette WHERE id = ?",
                            (identifiant,)) as cur:
        depart = (await cur.fetchone())[0]
    voc = charger(dossier)
    assert voc.type_plat("Cocktail de Noel au rhum") == "boisson"
    if depart is None:
        assert await stockage.appliquer_types_plat(base, voc) == 1
    async with base.execute("SELECT type_plat FROM recette WHERE id = ?",
                            (identifiant,)) as cur:
        assert (await cur.fetchone())[0] == "boisson"


async def test_une_categorie_inconnue_laisse_la_recette_hors_menus(base):
    identifiant = await _recette_categorisee(base, "1", "Zorglubs")
    async with base.execute("SELECT type_plat, categorie_source FROM recette WHERE id = ?",
                            (identifiant,)) as cur:
        ligne = await cur.fetchone()
    assert ligne["type_plat"] is None
    assert ligne["categorie_source"] == "Zorglubs"
    attente = await stockage.categories_en_attente(base)
    assert [(c["categorie_source"], c["n"]) for c in attente] == [("Zorglubs", 1)]


def test_classer_ecrit_le_libelle_dans_le_vocabulaire(dossier):
    voc = charger(dossier)
    libelle, modifie = consolidation.classer_categorie(dossier, voc, "Zorglubs", "entree")
    assert (libelle, modifie) == ("zorglubs", True)
    relu = charger(dossier)
    assert relu.type_plat_declare("Zorglubs") == "entree"
    assert relu.type_plat("Zorglubs farcis") == "entree", "la sous-chaine en profite aussi"


def test_classer_deux_fois_le_meme_libelle_ne_change_rien(dossier):
    voc = charger(dossier)
    consolidation.classer_categorie(dossier, voc, "Zorglubs", "entree")
    voc = charger(dossier)
    assert consolidation.classer_categorie(dossier, voc, "zorglubs", "entree") == ("zorglubs",
                                                                                   False)


def test_classer_un_libelle_deja_pris_par_un_autre_type_est_refuse(dossier):
    voc = charger(dossier)
    with pytest.raises(consolidation.CategorieDejaClassee, match="dessert"):
        consolidation.classer_categorie(dossier, voc, "gateau", "plat")


def test_type_de_plat_inconnu_refuse(dossier):
    voc = charger(dossier)
    with pytest.raises(ValueError, match="type de plat"):
        consolidation.classer_categorie(dossier, voc, "Zorglubs", "zorglub")


async def test_le_classement_rattrape_les_recettes_en_attente(base, dossier):
    await _recette_categorisee(base, "1", "Zorglubs")
    await _recette_categorisee(base, "2", "Zorglubs farcis")
    await _recette_categorisee(base, "3", "Machins")
    consolidation.classer_categorie(dossier, base.voc, "Zorglubs", "plat")
    voc = charger(dossier)

    assert await stockage.appliquer_types_plat(base, voc) == 2
    async with base.execute("SELECT count(*) FROM recette WHERE type_plat = 'plat'") as cur:
        assert (await cur.fetchone())[0] == 2
    attente = await stockage.categories_en_attente(base)
    assert [c["categorie_source"] for c in attente] == ["Machins"]
    assert await stockage.appliquer_types_plat(base, voc) == 0, "rejouable sans effet"
