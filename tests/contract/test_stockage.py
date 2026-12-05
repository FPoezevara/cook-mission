"""Contrat du schema SQLite (data-model.md).

Les contraintes verifiees ici sont celles qu'une base relationnelle ne donne pas gratuitement :
enums, unicites partielles, et l'unicite de ligne_courses malgre une unite nulle.
"""
from __future__ import annotations

import sqlite3

import pytest
from app import stockage


@pytest.fixture
async def base(tmp_path):
    cx = await stockage.ouvrir(str(tmp_path / "test.db"))
    yield cx
    await cx.close()


async def _recette(cx, rid="r1", etat="brute", **champs):
    valeurs = {
        "id": rid, "source_slug": "marmiton", "url_canonique": f"https://ex/{rid}",
        "titre": "Plat", "etapes": "[]", "etat": etat,
        "recuperee_le": "2026-12-04T10:00:00Z",
    }
    valeurs.update(champs)
    colonnes = ", ".join(valeurs)
    trous = ", ".join("?" * len(valeurs))
    await cx.execute(f"INSERT INTO recette ({colonnes}) VALUES ({trous})",
                     tuple(valeurs.values()))
    await cx.commit()
    return rid


async def _serie(cx, sid="s1", etat="en_cours", **champs):
    valeurs = {"id": sid, "demandee_le": "2026-12-04T10:00:00Z", "nb_repas_demande": 7,
               "convives": '["francis"]', "graine": 1, "etat": etat, "marge_restes": 1.25}
    valeurs.update(champs)
    if etat == "validee":
        valeurs.setdefault("validee_le", "2026-12-04T11:00:00Z")
    colonnes = ", ".join(valeurs)
    trous = ", ".join("?" * len(valeurs))
    await cx.execute(f"INSERT INTO serie_repas ({colonnes}) VALUES ({trous})",
                     tuple(valeurs.values()))
    await cx.commit()
    return sid


async def test_appareils_par_defaut_somment_a_un(base):
    assert abs(await stockage.somme_parts_cibles(base) - 1.0) < 0.01


async def test_version_du_schema_posee(base):
    async with base.execute("PRAGMA user_version") as cur:
        assert (await cur.fetchone())[0] == stockage.VERSION_SCHEMA


async def test_migration_idempotente(base):
    assert await stockage.migrer(base) == stockage.VERSION_SCHEMA
    assert await stockage.migrer(base) == stockage.VERSION_SCHEMA


async def test_etat_de_recette_hors_enum_refuse(base):
    with pytest.raises(sqlite3.IntegrityError):
        await _recette(base, etat="bizarre")


async def test_parts_nulles_ou_negatives_refusees(base):
    with pytest.raises(sqlite3.IntegrityError):
        await _recette(base, parts=0)


async def test_confiance_hors_intervalle_refusee(base):
    with pytest.raises(sqlite3.IntegrityError):
        await _recette(base, appareil="four", appareil_confiance=1.5)


async def test_resolue_exige_une_date_de_resolution(base):
    with pytest.raises(sqlite3.IntegrityError):
        await _recette(base, etat="resolue")
    await _recette(base, rid="r2", etat="resolue", resolue_le="2026-12-04T10:30:00Z")


async def test_ecartee_exige_un_motif_et_reciproquement(base):
    with pytest.raises(sqlite3.IntegrityError):
        await _recette(base, etat="ecartee")
    with pytest.raises(sqlite3.IntegrityError):
        await _recette(base, rid="r3", etat="brute", motif_ecart="sans objet")


async def test_url_unique_par_source(base):
    await _recette(base, rid="r1")
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute(
            "INSERT INTO recette (id, source_slug, url_canonique, titre, etapes, etat,"
            " recuperee_le) VALUES ('autre', 'marmiton', 'https://ex/r1', 'T', '[]', 'brute', 'x')")


async def test_intervalle_de_quantite_coherent(base):
    await _recette(base)
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute(
            "INSERT INTO ligne_ingredient (recette_id, rang, texte_source, quantite,"
            " quantite_max, analyse_par) VALUES ('r1', 1, '2 a 1 oignons', 2, 1, 'regles')")


async def test_quantite_max_sans_quantite_refusee(base):
    await _recette(base)
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute(
            "INSERT INTO ligne_ingredient (recette_id, rang, texte_source, quantite_max,"
            " analyse_par) VALUES ('r1', 1, 'quelques oignons', 3, 'regles')")


async def test_analyse_par_source_est_admise(base):
    """Les lignes du catalogue Cookeo arrivent deja structurees (research.md R2)."""
    await _recette(base)
    await base.execute(
        "INSERT INTO ligne_ingredient (recette_id, rang, texte_source, quantite, unite,"
        " ingredient_id, grammes, analyse_par)"
        " VALUES ('r1', 1, '1 kg Endives', 1, 'kilogramme', 'endive', 1000, 'source')")
    await base.commit()


async def test_une_seule_serie_en_cours(base):
    await _serie(base, "s1")
    with pytest.raises(sqlite3.IntegrityError):
        await _serie(base, "s2")
    await base.execute("UPDATE serie_repas SET etat = 'proposee' WHERE id = 's1'")
    await base.commit()
    await _serie(base, "s2")


async def test_nb_repas_borne_de_un_a_quatorze(base):
    with pytest.raises(sqlite3.IntegrityError):
        await _serie(base, "s9", nb_repas_demande=15)
    with pytest.raises(sqlite3.IntegrityError):
        await _serie(base, "s8", nb_repas_demande=0)


async def test_marge_restes_bornee(base):
    with pytest.raises(sqlite3.IntegrityError):
        await _serie(base, "s7", marge_restes=2.5)


async def test_validee_exige_une_date(base):
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute(
            "INSERT INTO serie_repas (id, demandee_le, nb_repas_demande, convives, graine,"
            " etat, marge_restes) VALUES ('sv', 'x', 7, '[]', 1, 'validee', 1.25)")


async def test_une_seule_recette_retenue_par_rang_et_par_serie(base):
    await _recette(base, "r1")
    await _recette(base, "r2")
    await _serie(base, "s1", etat="proposee")
    await base.execute("INSERT INTO repas_propose (serie_id, rang, recette_id, etat)"
                       " VALUES ('s1', 1, 'r1', 'retenu')")
    await base.commit()
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute("INSERT INTO repas_propose (serie_id, rang, recette_id, etat)"
                           " VALUES ('s1', 1, 'r2', 'retenu')")
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute("INSERT INTO repas_propose (serie_id, rang, recette_id, etat)"
                           " VALUES ('s1', 2, 'r1', 'retenu')")
    # un refuse au meme rang reste possible : c'est la trace du remplacement
    await base.execute("INSERT INTO repas_propose (serie_id, rang, recette_id, etat)"
                       " VALUES ('s1', 1, 'r2', 'refuse')")
    await base.commit()


async def test_refus_pour_ingredient_exige_l_ingredient(base):
    await _recette(base, "r1")
    await _serie(base, "s1", etat="proposee")
    cur = await base.execute("INSERT INTO repas_propose (serie_id, rang, recette_id, etat)"
                             " VALUES ('s1', 1, 'r1', 'refuse')")
    repas_id = cur.lastrowid
    await base.commit()
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute("INSERT INTO refus (repas_id, motif, refuse_le)"
                           " VALUES (?, 'ingredient', 'x')", (repas_id,))
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute("INSERT INTO refus (repas_id, motif, ingredient_id, refuse_le)"
                           " VALUES (?, 'duree', 'ail', 'x')", (repas_id,))
    await base.execute("INSERT INTO refus (repas_id, motif, ingredient_id, refuse_le)"
                       " VALUES (?, 'ingredient', 'coriandre', 'x')", (repas_id,))
    await base.commit()


async def test_une_ligne_de_courses_par_ingredient_et_unite_meme_si_unite_nulle(base):
    """SC-005. Sans COALESCE dans l'index, deux NULL passeraient pour distincts."""
    await _serie(base, "s1", etat="validee")
    await base.execute("INSERT INTO ligne_courses (serie_id, ingredient_id, unite, quantite,"
                       " quantite_brute) VALUES ('s1', 'ail', NULL, 3, 3)")
    await base.commit()
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute("INSERT INTO ligne_courses (serie_id, ingredient_id, unite, quantite,"
                           " quantite_brute) VALUES ('s1', 'ail', NULL, 2, 2)")
    # une unite differente pour le meme ingredient reste permise (FR-029)
    await base.execute("INSERT INTO ligne_courses (serie_id, ingredient_id, unite, quantite,"
                       " quantite_brute) VALUES ('s1', 'ail', 'gousse', 2, 2)")
    await base.commit()


async def test_une_seule_campagne_en_cours_par_source(base):
    await base.execute("INSERT INTO campagne (id, type, source_slug, demarree_le, etat)"
                       " VALUES ('c1', 'amorcage', 'marmiton', 'x', 'en_cours')")
    await base.commit()
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute("INSERT INTO campagne (id, type, source_slug, demarree_le, etat)"
                           " VALUES ('c2', 'prechauffage', 'marmiton', 'x', 'en_cours')")
    await base.execute("INSERT INTO campagne (id, type, source_slug, demarree_le, etat)"
                       " VALUES ('c3', 'prechauffage', '750g', 'x', 'en_cours')")
    await base.commit()


async def test_campagne_terminee_exige_une_date_de_fin(base):
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute("INSERT INTO campagne (id, type, demarree_le, etat)"
                           " VALUES ('c9', 'amorcage', 'x', 'terminee')")


async def test_preference_une_seule_par_couple(base):
    await base.execute("INSERT INTO convive (slug, libelle) VALUES ('francis', 'Francis')")
    await base.execute(
        "INSERT INTO preference_convive (convive_slug, ingredient_id, sens, origine, pose_le)"
        " VALUES ('francis', 'coriandre', 'exclut', 'saisie', 'x')")
    await base.commit()
    with pytest.raises(sqlite3.IntegrityError):
        await base.execute(
            "INSERT INTO preference_convive (convive_slug, ingredient_id, sens, origine, pose_le)"
            " VALUES ('francis', 'coriandre', 'aime', 'saisie', 'x')")


async def test_compteurs_de_stock(base):
    await _recette(base, "r1", etat="resolue", resolue_le="x")
    await _recette(base, "r2", etat="en_consolidation")
    await base.execute("INSERT INTO ligne_ingredient (recette_id, rang, texte_source, analyse_par)"
                       " VALUES ('r2', 1, '1 beau bouquet de coriandre', 'regles')")
    await base.commit()
    c = await stockage.compteurs_stock(base)
    assert c["resolues"] == 1 and c["en_consolidation"] == 1
    assert c["lignes_en_attente"] == 1


# --- type de plat et migration ---------------------------------------------------------------

async def test_type_plat_hors_enum_refuse(base):
    with pytest.raises(sqlite3.IntegrityError):
        await _recette(base, type_plat="zorglub")


async def test_type_plat_nul_est_admis(base):
    """Sept fiches du catalogue n'ont aucun type : elles restent en stock, non eligibles."""
    await _recette(base, rid="sans_type", type_plat=None)


async def test_compteurs_distinguent_les_types_et_les_eligibles(base):
    await _recette(base, "p1", etat="resolue", resolue_le="x", type_plat="plat")
    await _recette(base, "p2", etat="resolue", resolue_le="x", type_plat="plat")
    await _recette(base, "d1", etat="resolue", resolue_le="x", type_plat="dessert")
    await _recette(base, "e1", etat="resolue", resolue_le="x", type_plat="entree")
    await _recette(base, "a1", etat="resolue", resolue_le="x", type_plat="accompagnement")
    await _recette(base, "x1", etat="resolue", resolue_le="x", type_plat=None)
    c = await stockage.compteurs_stock(base)
    assert c["resolues"] == 6
    assert c["par_type_plat"] == {"plat": 2, "dessert": 1, "entree": 1,
                                  "accompagnement": 1, "inconnu": 1}
    assert c["eligibles"] == 3, "plat et accompagnement seulement"


async def test_migration_d_une_base_en_service(tmp_path):
    """Une base deja installee doit recevoir la colonne par ALTER, sans perdre ses donnees.

    CREATE TABLE IF NOT EXISTS n'ajoute pas une colonne a une table existante : c'est tout
    l'objet de la machinerie de migration.
    """
    import aiosqlite

    chemin = str(tmp_path / "ancienne.db")
    cx = await aiosqlite.connect(chemin)
    # La forme de la version 1 est derivee du DDL courant moins la colonne ajoutee en version 2 :
    # le test reste fidele a la base reellement installee, sans recopier un schema figé.
    ddl_v1 = "\n".join(
        ligne for ligne in stockage.DDL[0].splitlines() if "type_plat" not in ligne
    ).replace("IF NOT EXISTS ", "")
    await cx.execute(ddl_v1)
    await cx.execute(
        "INSERT INTO recette (id, source_slug, url_canonique, titre, etapes, etat, recuperee_le)"
        " VALUES ('vieille', 'marmiton', 'https://x/1', 'Plat d avant', '[]', 'brute',"
        " '2026-12-01T00:00:00Z')")
    await cx.execute("PRAGMA user_version = 1")
    await cx.commit()

    assert await stockage.migrer(cx) == stockage.VERSION_SCHEMA
    async with cx.execute("PRAGMA user_version") as cur:
        assert (await cur.fetchone())[0] == stockage.VERSION_SCHEMA

    async with cx.execute("SELECT type_plat, titre FROM recette WHERE id = 'vieille'") as cur:
        ligne = await cur.fetchone()
    assert ligne[0] is None, "la colonne existe et vaut NULL sur l'ancienne ligne"
    assert ligne[1] == "Plat d avant", "la donnee existante survit"

    await cx.execute("UPDATE recette SET type_plat = 'plat' WHERE id = 'vieille'")
    with pytest.raises(sqlite3.IntegrityError):
        await cx.execute("UPDATE recette SET type_plat = 'zorglub' WHERE id = 'vieille'")
    await cx.close()


@pytest.mark.parametrize("depart", range(1, stockage.VERSION_SCHEMA))
async def test_migration_ajoute_la_force_des_exclusions_a_une_base_en_service(tmp_path, depart):
    """Un convive deja declare garde le comportement d'avant : exclusions strictes.

    Le parametrage couvre toutes les versions de depart, parce que la cle d'une migration est la
    version **cible** : une cle mal choisie ne s'applique qu'a certaines bases, et la version 5,
    celle de toute instance ayant tourne en 0.6.0, etait justement celle qui sautait.
    """
    import aiosqlite

    cx = await aiosqlite.connect(str(tmp_path / f"convives-{depart}.db"))
    # Les migrations ne s'appliquent qu'a une base en service, reconnue par la table `recette` :
    # la base du test en porte une, a jour, et un `convive` de la forme d'avant.
    await cx.execute(stockage.DDL[0].replace("IF NOT EXISTS ", ""))
    await cx.execute(
        "CREATE TABLE convive (slug TEXT PRIMARY KEY, libelle TEXT NOT NULL,"
        " person_entity TEXT,"
        " actif INTEGER NOT NULL DEFAULT 1 CHECK (actif IN (0, 1)))")
    await cx.execute("INSERT INTO convive (slug, libelle) VALUES ('francis', 'Francis')")
    await cx.execute(f"PRAGMA user_version = {depart:d}")
    await cx.commit()

    assert await stockage.migrer(cx) == stockage.VERSION_SCHEMA
    async with cx.execute(
        "SELECT exclusions_strictes FROM convive WHERE slug = 'francis'") as cur:
        assert (await cur.fetchone())[0] == 1
    await cx.close()


async def test_une_base_estampillee_trop_tot_est_rattrapee(tmp_path):
    """Le cas reel : la 0.7.0 a stampille la base en version 6 sans ajouter la colonne.

    `user_version` est ecrit a la fin de chaque demarrage, qu'une migration ait abouti ou non. Une
    migration mal indexee est donc enregistree comme faite et jamais rattrapee par le chemin
    indexe : la base reste sans sa colonne, demarrage apres demarrage. L'etat reel des colonnes
    doit l'emporter sur l'estampille.
    """
    import aiosqlite

    cx = await aiosqlite.connect(str(tmp_path / "estampillee.db"))
    await cx.execute(stockage.DDL[0].replace("IF NOT EXISTS ", ""))
    await cx.execute(
        "CREATE TABLE convive (slug TEXT PRIMARY KEY, libelle TEXT NOT NULL,"
        " person_entity TEXT,"
        " actif INTEGER NOT NULL DEFAULT 1 CHECK (actif IN (0, 1)))")
    await cx.execute("INSERT INTO convive (slug, libelle) VALUES ('foyer', 'Le foyer')")
    # Deja a la version cible, mais sans la colonne : aucun intervalle a parcourir.
    await cx.execute(f"PRAGMA user_version = {stockage.VERSION_SCHEMA:d}")
    await cx.commit()

    assert await stockage.migrer(cx) == stockage.VERSION_SCHEMA
    assert "exclusions_strictes" in await stockage._colonnes(cx, "convive")
    await stockage.ecrire_convive(cx, "elisa", "Elisa", True, None, False)
    async with cx.execute(
        "SELECT exclusions_strictes FROM convive WHERE slug = 'elisa'") as cur:
        assert (await cur.fetchone())[0] == 0
    # Un second demarrage ne rattrape plus rien.
    assert await stockage._rattraper_colonnes(cx) == 0
    await cx.close()


async def test_le_rattrapage_ne_rejoue_que_des_ajouts_de_colonne(tmp_path):
    """Une migration de donnees ne doit pas etre rejouee hors sequence."""
    assert all(stockage._est_ajout_de_colonne(instruction)
               for instructions in stockage.MIGRATIONS.values()
               for instruction in instructions), \
        "si une migration cesse d'etre un ADD COLUMN, verifier qu'elle reste hors du rattrapage"
    assert not stockage._est_ajout_de_colonne("UPDATE recette SET type_plat = 'plat'")


async def test_l_enum_de_type_plat_est_elargie_sans_perte(tmp_path):
    """Elargir une enumeration CHECK demande de reconstruire la table : rien ne doit disparaitre.

    La replique est la base de Francis : le DDL courant, mais l'enumeration `type_plat` d'avant
    `boisson`, des recettes, leurs lignes d'ingredients et un historique. Les filles sont liees par
    `ON DELETE CASCADE` : si les cles etrangeres restaient actives pendant le `DROP TABLE`, elles
    seraient effacees.
    """
    import aiosqlite

    ancien = ("CHECK (type_plat IS NULL OR type_plat IN"
              " ('plat', 'entree', 'dessert', 'accompagnement'))")
    cx = await aiosqlite.connect(str(tmp_path / "enum.db"))
    cx.row_factory = aiosqlite.Row
    ddl = stockage._ddl_de("recette").replace(
        stockage._enum("type_plat", stockage.TYPES_PLAT, True), ancien)
    assert ancien in ddl, "la substitution de l'enumeration a rate"
    await cx.execute(ddl.replace("IF NOT EXISTS ", ""))
    for instruction in stockage.DDL:
        if "CREATE TABLE IF NOT EXISTS recette " not in instruction:
            await cx.execute(instruction)
    await cx.executemany(
        "INSERT INTO appareil (slug, libelle, part_cible, actif) VALUES (?, ?, ?, ?)",
        [entree for entree in stockage.APPAREILS_DEFAUT if entree[0] != "sans_cuisson"])
    for i in range(3):
        await cx.execute(
            "INSERT INTO recette (id, source_slug, url_canonique, titre, etapes, parts, appareil,"
            " proteine, feculent, legume, frit, etat, type_plat, recuperee_le, resolue_le)"
            " VALUES (?, 'marmiton', ?, ?, '[]', 4, 'four', 'volaille', 'riz', 1, 0, 'resolue',"
            " 'plat', '2026-12-05T10:00:00Z', '2026-12-05T10:00:00Z')",
            (f"r{i}", f"https://m/{i}", f"Plat {i}"))
        await cx.execute(
            "INSERT INTO ligne_ingredient (recette_id, rang, texte_source, ingredient_id,"
            " quantite, unite, facultatif, analyse_par) VALUES (?, 1, '200 g de riz', 'riz',"
            " 200, 'gramme', 0, 'regles')", (f"r{i}",))
    await cx.execute(f"PRAGMA user_version = {stockage.VERSION_SCHEMA:d}")
    await cx.commit()

    assert await stockage.migrer(cx) == stockage.VERSION_SCHEMA
    async with cx.execute("SELECT count(*) FROM recette") as cur:
        assert (await cur.fetchone())[0] == 3
    async with cx.execute("SELECT count(*) FROM ligne_ingredient") as cur:
        assert (await cur.fetchone())[0] == 3, "les lignes ont ete effacees par la cascade"
    async with cx.execute("PRAGMA foreign_key_check") as cur:
        assert [tuple(entree) async for entree in cur] == []
    async with cx.execute("PRAGMA foreign_keys") as cur:
        assert (await cur.fetchone())[0] == 1, "les cles etrangeres doivent etre remises"
    await cx.execute("UPDATE recette SET type_plat = 'boisson' WHERE id = 'r0'")
    await cx.commit()
    # Rejoue : le schema stocke porte deja toutes les valeurs, plus rien a reconstruire.
    assert await stockage._rattraper_enum(
        cx, "recette", "type_plat", stockage.TYPES_PLAT) is False
    await cx.close()


async def test_les_appareils_livres_arrivent_sur_une_base_en_service(base):
    """`_semer_appareils` ne seme que sur une table vide : sans_cuisson n'arriverait jamais."""
    slugs = await stockage.appareils_connus(base)
    assert "sans_cuisson" in slugs
    await base.execute("DELETE FROM appareil WHERE slug = 'sans_cuisson'")
    await base.commit()
    assert await stockage._rattraper_appareils(base) == 1
    async with base.execute(
        "SELECT part_cible, actif FROM appareil WHERE slug = 'sans_cuisson'") as cur:
        assert tuple(await cur.fetchone()) == (0.0, 0), \
            "un appareil ajoute ne doit pas rompre la somme des parts actives"
    assert await stockage._rattraper_appareils(base) == 0


async def test_migration_rejouee_ne_casse_rien(tmp_path):
    import aiosqlite

    cx = await aiosqlite.connect(str(tmp_path / "b.db"))
    assert await stockage.migrer(cx) == stockage.VERSION_SCHEMA
    assert await stockage.migrer(cx) == stockage.VERSION_SCHEMA
    await cx.close()
