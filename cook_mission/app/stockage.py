"""Schema SQLite, migrations et acces de base.

Les contraintes reprennent `specs/001-menus-semaine/data-model.md`. Deux points demandent une
attention particuliere, parce que SQLite ne les donne pas gratuitement :

- l'unicite de `ligne_courses` sur (serie_id, ingredient_id, unite) doit passer par un index sur
  `COALESCE(unite, '')`, puisque SQLite considere deux NULL comme distincts dans un UNIQUE ;
- l'unicite d'une seule serie ou campagne en cours passe par des index uniques partiels.
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

import aiosqlite

from .journal import logger

_log = logger("stockage")

VERSION_SCHEMA = 6

PROTEINES = ("volaille", "viande_rouge", "porc", "poisson", "fruits_de_mer", "oeuf", "vegetal")
FECULENTS = ("pates", "riz", "pomme_de_terre", "legumineuse", "cereale", "pain", "aucun")
ETATS_RECETTE = ("brute", "resolue", "en_consolidation", "ecartee")
ETATS_SERIE = ("en_cours", "proposee", "validee", "abandonnee")
ETATS_REPAS = ("propose", "refuse", "retenu")
MOTIFS_REFUS = ("ingredient", "duree", "appareil", "deja_vu", "pas_envie")
ETATS_CAMPAGNE = ("en_cours", "terminee", "interrompue", "echouee")
TYPES_CAMPAGNE = ("amorcage", "prechauffage", "import_url")
ANALYSE_PAR = ("regles", "consolidation", "source")
TYPES_PLAT = ("plat", "entree", "dessert", "accompagnement", "boisson")

#: Types de plat eligibles a la generation. Les entrees et les desserts restent en stock,
#: identifies mais non proposes comme repas (FR-016b). Reglage, pas constante metier.
TYPES_PLAT_ELIGIBLES = ("plat", "accompagnement")
SENS_PREFERENCE = ("aime", "exclut")
ORIGINES_PREFERENCE = ("saisie", "refus_motive")

#: Convive par defaut. Sans au moins un convive, `POST /api/series` refuse toute generation :
#: l'add-on serait inutilisable a l'installation. Le foyer vaut pour tout le monde tant que
#: Francis n'a pas declare les personnes (US4), et il ne presume aucun prenom.
CONVIVE_DEFAUT = ("foyer", "Le foyer")

#: Parts cibles au premier demarrage, telles que Francis les a fixees le 5 decembre. Modifiables
#: dans l'ecran Preferences ; la somme des appareils actifs doit valoir 1.
APPAREILS_DEFAUT = [
    ("cookeo", "Cookeo", 0.30, 1),
    ("airfryer", "Airfryer", 0.30, 1),
    ("poele", "Poele et plaque", 0.15, 1),
    ("micro_ondes", "Micro-ondes", 0.15, 1),
    ("four", "Four", 0.10, 1),
    # Salades composees, tartares, carpaccios : un plat sans cuisson n'a pas d'appareil, mais il
    # lui en faut un pour etre composable. Part nulle et inactif : admis au dinner, jamais vise.
    ("sans_cuisson", "Sans cuisson", 0.00, 0),
]


def _enum(colonne: str, valeurs: tuple[str, ...], nullable: bool = False) -> str:
    liste = ", ".join(f"'{v}'" for v in valeurs)
    nul = f"{colonne} IS NULL OR " if nullable else ""
    return f"CHECK ({nul}{colonne} IN ({liste}))"


DDL = [
    """
    CREATE TABLE IF NOT EXISTS recette (
        id                  TEXT PRIMARY KEY,
        source_slug         TEXT NOT NULL,
        url_canonique       TEXT NOT NULL,
        titre               TEXT NOT NULL CHECK (length(trim(titre)) > 0),
        etapes              TEXT NOT NULL,
        duree_min           INTEGER,
        parts               INTEGER CHECK (parts IS NULL OR parts > 0),
        parts_supposees     INTEGER NOT NULL DEFAULT 0 CHECK (parts_supposees IN (0, 1)),
        image_url           TEXT,
        appareil            TEXT REFERENCES appareil(slug),
        appareil_confiance  REAL CHECK (appareil_confiance IS NULL
                                        OR (appareil_confiance >= 0 AND appareil_confiance <= 1)),
        appareil_secondaire INTEGER NOT NULL DEFAULT 0 CHECK (appareil_secondaire IN (0, 1)),
        proteine            TEXT {proteine},
        feculent            TEXT {feculent},
        legume              INTEGER CHECK (legume IS NULL OR legume IN (0, 1)),
        frit                INTEGER CHECK (frit IS NULL OR frit IN (0, 1)),
        etat                TEXT NOT NULL {etat},
        motif_ecart         TEXT CHECK ((etat = 'ecartee') = (motif_ecart IS NOT NULL)),
        type_plat           TEXT {type_plat},
        categorie_source    TEXT,
        cookeo_uuid         TEXT,
        cookeo_grouping_id  TEXT,
        recuperee_le        TEXT NOT NULL,
        resolue_le          TEXT CHECK (etat <> 'resolue' OR resolue_le IS NOT NULL),
        UNIQUE (source_slug, url_canonique),
        CHECK (appareil IS NOT NULL OR appareil_confiance IS NULL)
    )
    """.format(
           proteine=_enum("proteine", PROTEINES, True),
           feculent=_enum("feculent", FECULENTS, True),
           type_plat=_enum("type_plat", TYPES_PLAT, True),
           etat=_enum("etat", ETATS_RECETTE),
       ),
    "CREATE INDEX IF NOT EXISTS idx_recette_etat ON recette(etat)",
    "CREATE INDEX IF NOT EXISTS idx_recette_appareil ON recette(appareil, etat)",
    "CREATE INDEX IF NOT EXISTS idx_recette_grouping ON recette(cookeo_grouping_id)",
    # Index de la requete d'eligibilite du generateur : etat resolu et type de plat admis.
    "CREATE INDEX IF NOT EXISTS idx_recette_eligible ON recette(etat, type_plat, appareil)",
    """
    CREATE TABLE IF NOT EXISTS ligne_ingredient (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        recette_id    TEXT NOT NULL REFERENCES recette(id) ON DELETE CASCADE,
        rang          INTEGER NOT NULL,
        texte_source  TEXT NOT NULL,
        quantite      REAL,
        quantite_max  REAL,
        unite         TEXT,
        ingredient_id TEXT,
        grammes       REAL,
        facultatif    INTEGER NOT NULL DEFAULT 0 CHECK (facultatif IN (0, 1)),
        analyse_par   TEXT NOT NULL {analyse},
        UNIQUE (recette_id, rang),
        CHECK (quantite_max IS NULL
               OR (quantite IS NOT NULL AND quantite_max > quantite))
    )
    """.format(analyse=_enum("analyse_par", ANALYSE_PAR)),
    "CREATE INDEX IF NOT EXISTS idx_ligne_ingredient ON ligne_ingredient(ingredient_id)",
    "CREATE INDEX IF NOT EXISTS idx_ligne_non_resolue ON ligne_ingredient(recette_id)"
    " WHERE ingredient_id IS NULL",
    """
    CREATE TABLE IF NOT EXISTS convive (
        slug          TEXT PRIMARY KEY,
        libelle       TEXT NOT NULL,
        person_entity TEXT,
        actif         INTEGER NOT NULL DEFAULT 1 CHECK (actif IN (0, 1)),
        -- Decision du 5 decembre : pour les enfants, une exclusion n'est pas une regle stricte.
        -- A 1, l'exclusion ecarte la recette ; a 0, elle la fait seulement reculer.
        exclusions_strictes INTEGER NOT NULL DEFAULT 1
                            CHECK (exclusions_strictes IN (0, 1))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS preference_convive (
        convive_slug  TEXT NOT NULL REFERENCES convive(slug) ON DELETE CASCADE,
        ingredient_id TEXT NOT NULL,
        sens          TEXT NOT NULL {sens},
        origine       TEXT NOT NULL {origine},
        pose_le       TEXT NOT NULL,
        PRIMARY KEY (convive_slug, ingredient_id)
    )
    """.format(
           sens=_enum("sens", SENS_PREFERENCE),
           origine=_enum("origine", ORIGINES_PREFERENCE),
       ),
    """
    CREATE TABLE IF NOT EXISTS appareil (
        slug       TEXT PRIMARY KEY,
        libelle    TEXT NOT NULL,
        part_cible REAL NOT NULL CHECK (part_cible >= 0 AND part_cible <= 1),
        actif      INTEGER NOT NULL DEFAULT 1 CHECK (actif IN (0, 1))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS serie_repas (
        id                TEXT PRIMARY KEY,
        demandee_le       TEXT NOT NULL,
        nb_repas_demande  INTEGER NOT NULL CHECK (nb_repas_demande BETWEEN 1 AND 14),
        convives          TEXT NOT NULL,
        graine            INTEGER NOT NULL,
        etat              TEXT NOT NULL {etat},
        relachements      TEXT NOT NULL DEFAULT '[]',
        validee_le        TEXT CHECK (etat <> 'validee' OR validee_le IS NOT NULL),
        marge_restes      REAL NOT NULL CHECK (marge_restes >= 1.0 AND marge_restes <= 2.0)
    )
    """.format(etat=_enum("etat", ETATS_SERIE)),
    # Une seule serie en cours a la fois (FR-023).
    "CREATE UNIQUE INDEX IF NOT EXISTS uniq_serie_en_cours ON serie_repas(etat)"
    " WHERE etat = 'en_cours'",
    "CREATE INDEX IF NOT EXISTS idx_serie_etat ON serie_repas(etat, demandee_le)",
    """
    CREATE TABLE IF NOT EXISTS repas_propose (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        serie_id    TEXT NOT NULL REFERENCES serie_repas(id) ON DELETE CASCADE,
        rang        INTEGER NOT NULL CHECK (rang >= 1),
        recette_id  TEXT NOT NULL REFERENCES recette(id),
        etat        TEXT NOT NULL {etat},
        remplace_id INTEGER REFERENCES repas_propose(id)
    )
    """.format(etat=_enum("etat", ETATS_REPAS)),
    # Au plus un repas retenu par rang, et une recette retenue une seule fois par serie.
    "CREATE UNIQUE INDEX IF NOT EXISTS uniq_repas_retenu_rang ON repas_propose(serie_id, rang)"
    " WHERE etat = 'retenu'",
    "CREATE UNIQUE INDEX IF NOT EXISTS uniq_repas_retenu_recette"
    " ON repas_propose(serie_id, recette_id) WHERE etat = 'retenu'",
    """
    CREATE TABLE IF NOT EXISTS refus (
        repas_id      INTEGER PRIMARY KEY REFERENCES repas_propose(id) ON DELETE CASCADE,
        motif         TEXT NOT NULL {motif},
        ingredient_id TEXT,
        convive_slug  TEXT REFERENCES convive(slug),
        refuse_le     TEXT NOT NULL,
        CHECK ((motif = 'ingredient') = (ingredient_id IS NOT NULL))
    )
    """.format(motif=_enum("motif", MOTIFS_REFUS)),
    """
    CREATE TABLE IF NOT EXISTS ligne_courses (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        serie_id        TEXT NOT NULL REFERENCES serie_repas(id) ON DELETE CASCADE,
        ingredient_id   TEXT NOT NULL,
        unite           TEXT,
        quantite        REAL NOT NULL,
        quantite_brute  REAL NOT NULL,
        facultatif      INTEGER NOT NULL DEFAULT 0 CHECK (facultatif IN (0, 1)),
        publiee         INTEGER NOT NULL DEFAULT 0 CHECK (publiee IN (0, 1))
    )
    """,
    # SC-005 : une ligne par ingredient canonique et par unite. COALESCE, sinon deux NULL
    # passeraient pour distincts.
    "CREATE UNIQUE INDEX IF NOT EXISTS uniq_ligne_courses"
    " ON ligne_courses(serie_id, ingredient_id, COALESCE(unite, ''))",
    """
    CREATE TABLE IF NOT EXISTS historique_repas (
        recette_id TEXT NOT NULL REFERENCES recette(id) ON DELETE CASCADE,
        serie_id   TEXT NOT NULL REFERENCES serie_repas(id) ON DELETE CASCADE,
        retenu_le  TEXT NOT NULL,
        PRIMARY KEY (recette_id, serie_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_historique_date ON historique_repas(retenu_le)",
    """
    CREATE TABLE IF NOT EXISTS campagne (
        id                  TEXT PRIMARY KEY,
        type                TEXT NOT NULL {type},
        source_slug         TEXT,
        demarree_le         TEXT NOT NULL,
        terminee_le         TEXT CHECK (etat = 'en_cours' OR terminee_le IS NOT NULL),
        etat                TEXT NOT NULL {etat},
        cible               INTEGER,
        recuperees          INTEGER NOT NULL DEFAULT 0,
        resolues            INTEGER NOT NULL DEFAULT 0,
        echecs_consecutifs  INTEGER NOT NULL DEFAULT 0 CHECK (echecs_consecutifs >= 0),
        detail              TEXT
    )
    """.format(type=_enum("type", TYPES_CAMPAGNE), etat=_enum("etat", ETATS_CAMPAGNE)),
    # Une seule campagne en cours par source. COALESCE pour la campagne multi-sources.
    "CREATE UNIQUE INDEX IF NOT EXISTS uniq_campagne_en_cours"
    " ON campagne(COALESCE(source_slug, '')) WHERE etat = 'en_cours'",
    """
    CREATE TABLE IF NOT EXISTS lot_consolidation (
        id            TEXT PRIMARY KEY,
        exporte_le    TEXT NOT NULL,
        nb_lignes     INTEGER NOT NULL CHECK (nb_lignes >= 0),
        reimporte_le  TEXT,
        nb_resolues   INTEGER CHECK (reimporte_le IS NOT NULL OR nb_resolues IS NULL)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reglage (
        cle     TEXT PRIMARY KEY,
        valeur  TEXT NOT NULL,
        pose_le TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS source_etat (
        slug               TEXT PRIMARY KEY,
        active             INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
        echecs_consecutifs INTEGER NOT NULL DEFAULT 0 CHECK (echecs_consecutifs >= 0),
        derniere_requete   TEXT,
        dernier_motif      TEXT
    )
    """,
]


async def ouvrir(chemin: str | None = None) -> aiosqlite.Connection:
    """Ouvre la base, applique le schema et les valeurs par defaut."""
    chemin = chemin or os.environ.get("COOK_MISSION_BASE", "/data/cook-mission.db")
    if chemin != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(chemin)), exist_ok=True)
    cx = await aiosqlite.connect(chemin)
    cx.row_factory = aiosqlite.Row
    await cx.execute("PRAGMA foreign_keys = ON")
    await cx.execute("PRAGMA journal_mode = WAL")
    await migrer(cx)
    return cx


#: Migrations d'une base existante, par version cible. Une base neuve recoit directement le DDL,
#: qui est a jour : ces instructions ne servent qu'a rattraper une base deja en service.
MIGRATIONS: dict[int, list[str]] = {
    2: [
        "ALTER TABLE recette ADD COLUMN type_plat TEXT "
        + _enum("type_plat", TYPES_PLAT, True),
    ],
    # Le rapport complet d'une campagne (secondaires, doublons, repartition par appareil,
    # reports) survit a sa cloture : sans lui, l'ecran ne peut plus rien montrer de la campagne
    # qui vient de tourner des que le processus redemarre.
    3: ["ALTER TABLE campagne ADD COLUMN detail TEXT"],
    # La categorie telle que la source l'ecrit, conservee meme quand le vocabulaire ne sait pas la
    # traduire : c'est elle qui part en consolidation, comme `texte_source` d'une ligne.
    4: ["ALTER TABLE recette ADD COLUMN categorie_source TEXT"],
    # Les exclusions d'un convive peuvent n'etre qu'une forte preference : c'est le cas des
    # enfants. La valeur par defaut garde le comportement d'avant pour les convives existants.
    #
    # La cle est la version **cible**, pas la version de depart : une base en version 5 applique
    # la cle 6 pour passer en 6. Une cle 5 ici n'aurait jamais ete executee sur une base deja en
    # version 5, c'est-a-dire sur toute instance ayant tourne en 0.6.0.
    6: ["ALTER TABLE convive ADD COLUMN exclusions_strictes INTEGER NOT NULL DEFAULT 1"
        " CHECK (exclusions_strictes IN (0, 1))"],
}


_RE_ALTER = re.compile(r"ALTER\s+TABLE\s+(\w+)", re.IGNORECASE)
_RE_ADD_COLONNE = re.compile(r"ADD\s+COLUMN\s+(\w+)", re.IGNORECASE)


def _est_ajout_de_colonne(instruction: str) -> bool:
    return bool(_RE_ALTER.search(instruction) and _RE_ADD_COLONNE.search(instruction))


async def _colonnes(cx: aiosqlite.Connection, table: str) -> set[str]:
    async with cx.execute(f"PRAGMA table_info({table})") as cur:
        return {ligne[1] async for ligne in cur}


async def _migration_applicable(cx: aiosqlite.Connection, instruction: str) -> bool:
    """Ecarte une migration qui n'a plus rien a faire sur cette base.

    Deux cas. La table cible n'existe pas : les migrations passent avant le DDL, qui la creera
    dans sa forme a jour, donc l'alterer serait inutile autant qu'echouer. Ou la colonne est deja
    la : c'est ce qui rend les migrations rejouables, et une base creee par un DDL plus recent que
    son `user_version` ne doit pas echouer au demarrage.
    """
    cible = _RE_ALTER.search(instruction)
    if cible is None:
        return True
    table = cible.group(1)
    if not await _table_existe(cx, table):
        return False
    colonne = _RE_ADD_COLONNE.search(instruction)
    if colonne is None:
        return True
    return colonne.group(1) not in await _colonnes(cx, table)


async def _rattraper_appareils(cx: aiosqlite.Connection) -> int:
    """Insere les appareils livres absents de la table, a part nulle et inactifs.

    `_semer_appareils` ne seme que sur une table vide : un appareil ajoute par une nouvelle
    version n'arriverait jamais sur une instance deja installee. L'insertion se fait a part nulle
    et inactive, quelle que soit la valeur livree, pour ne pas rompre la somme a 1 des parts
    actives que Francis a reglees.
    """
    async with cx.execute("SELECT slug FROM appareil") as cur:
        connus = {ligne[0] async for ligne in cur}
    manquants = [(slug, libelle) for slug, libelle, _, _ in APPAREILS_DEFAUT
                 if slug not in connus]
    if not manquants:
        return 0
    await cx.executemany(
        "INSERT INTO appareil (slug, libelle, part_cible, actif) VALUES (?, ?, 0.0, 0)",
        manquants)
    _log.warning("Appareils livres ajoutes, a part nulle et inactifs : %s",
                 ", ".join(slug for slug, _ in manquants))
    return len(manquants)


def _ddl_de(table: str) -> str:
    """Instruction de creation de `table` telle que le DDL courant la declare."""
    for instruction in DDL:
        if f"CREATE TABLE IF NOT EXISTS {table} " in instruction:
            return instruction
    raise KeyError(f"aucun DDL pour la table '{table}'")


async def _rattraper_enum(cx: aiosqlite.Connection, table: str, colonne: str,
                          valeurs: tuple[str, ...]) -> bool:
    """Reconstruit `table` quand la contrainte CHECK de `colonne` ignore des valeurs admises.

    SQLite ne sait pas modifier une contrainte CHECK : elargir une enumeration demande de
    reconstruire la table. La decision se prend sur le schema reellement stocke et non sur
    `user_version`, pour la meme raison que `_rattraper_colonnes`.

    Les cles etrangeres sont coupees le temps de l'operation : `DROP TABLE` declenche sinon les
    `ON DELETE CASCADE` des tables filles, ce qui effacerait les lignes d'ingredients, l'historique
    et les repas proposes. Les index sont recrees juste apres par la passe de DDL.
    """
    async with cx.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)) as cur:
        ligne = await cur.fetchone()
    if ligne is None or not ligne[0]:
        return False
    stocke = ligne[0]
    if all(f"'{valeur}'" in stocke for valeur in valeurs):
        return False

    colonnes_existantes = await _colonnes(cx, table)
    temporaire = f"{table}_migration"
    creation = _ddl_de(table).replace(f"IF NOT EXISTS {table} ", f"{temporaire} ")
    await cx.commit()
    await cx.execute("PRAGMA foreign_keys = OFF")
    try:
        await cx.execute(f"DROP TABLE IF EXISTS {temporaire}")
        await cx.execute(creation)
        communes = [c for c in await _colonnes(cx, temporaire) if c in colonnes_existantes]
        liste = ", ".join(communes)
        await cx.execute(
            f"INSERT INTO {temporaire} ({liste}) SELECT {liste} FROM {table}")
        await cx.execute(f"DROP TABLE {table}")
        await cx.execute(f"ALTER TABLE {temporaire} RENAME TO {table}")
        async with cx.execute("PRAGMA foreign_key_check") as cur:
            violations = [tuple(entree) async for entree in cur]
        if violations:
            raise RuntimeError(
                f"reconstruction de '{table}' abandonnee, cles etrangeres rompues : "
                f"{violations[:3]}")
        await cx.commit()
    except Exception:
        await cx.rollback()
        await cx.execute("PRAGMA foreign_keys = ON")
        raise
    await cx.execute("PRAGMA foreign_keys = ON")
    _log.warning("Table '%s' reconstruite pour elargir l'enumeration de '%s' a %s",
                 table, colonne, ", ".join(valeurs))
    return True


async def _rattraper_colonnes(cx: aiosqlite.Connection) -> int:
    """Rejoue tous les ajouts de colonne encore manquants, quel que soit `user_version`.

    `user_version` est estampille a `VERSION_SCHEMA` a la fin de chaque demarrage, qu'une
    migration ait abouti ou non. Une migration mal indexee est donc enregistree comme faite, et la
    version suivante ne la rattrape jamais : la base reste durablement sans sa colonne. C'est
    arrive avec `convive.exclusions_strictes`, indexee sur 5 au lieu de 6.

    Cette passe fait de `user_version` une optimisation et non une source de verite : l'etat reel
    des colonnes decide. Elle ne rejoue que les `ALTER TABLE ... ADD COLUMN`, qui sont idempotents
    par construction via `_migration_applicable` ; toute autre instruction, une reecriture de
    donnees par exemple, reste du ressort du chemin indexe, ou la rejouer serait faux.
    """
    rattrapees = 0
    for cible, instructions in sorted(MIGRATIONS.items()):
        for instruction in instructions:
            if not _est_ajout_de_colonne(instruction):
                continue
            if not await _migration_applicable(cx, instruction):
                continue
            await cx.execute(instruction)
            rattrapees += 1
            _log.warning("Colonne de la version %d rattrapee hors sequence : %s",
                         cible, instruction.split("ADD COLUMN")[1].split()[0])
    return rattrapees


async def _table_existe(cx: aiosqlite.Connection, nom: str) -> bool:
    async with cx.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (nom,)
    ) as cur:
        return await cur.fetchone() is not None


async def migrer(cx: aiosqlite.Connection) -> int:
    """Applique le schema et les migrations. Rend la version en vigueur apres migration."""
    async with cx.execute("PRAGMA user_version") as cur:
        version = (await cur.fetchone())[0]
    if version > VERSION_SCHEMA:
        raise RuntimeError(
            f"Base en version {version}, cet add-on connait la version {VERSION_SCHEMA}."
            " Mise a jour requise.")
    # Une base neuve prend le DDL tel quel ; une base en service passe par les migrations, car
    # CREATE TABLE IF NOT EXISTS n'ajoute pas une colonne a une table qui existe deja.
    if await _table_existe(cx, "recette"):
        for cible in range(version + 1, VERSION_SCHEMA + 1):
            for instruction in MIGRATIONS.get(cible, []):
                if not await _migration_applicable(cx, instruction):
                    continue
                await cx.execute(instruction)
                _log.info("Migration vers la version %d appliquee", cible)
        await _rattraper_colonnes(cx)
        await _rattraper_enum(cx, "recette", "type_plat", TYPES_PLAT)
    for instruction in DDL:
        await cx.execute(instruction)
    await _semer_appareils(cx)
    await _rattraper_appareils(cx)
    await _semer_convive(cx)
    await cx.execute(f"PRAGMA user_version = {VERSION_SCHEMA:d}")
    await cx.commit()
    if version != VERSION_SCHEMA:
        _log.info("Schema applique, version %d -> %d", version, VERSION_SCHEMA)
    return VERSION_SCHEMA


async def _semer_appareils(cx: aiosqlite.Connection) -> None:
    async with cx.execute("SELECT count(*) FROM appareil") as cur:
        if (await cur.fetchone())[0]:
            return
    await cx.executemany(
        "INSERT INTO appareil (slug, libelle, part_cible, actif) VALUES (?, ?, ?, ?)",
        APPAREILS_DEFAUT)
    _log.info("Appareils par defaut semes : %d", len(APPAREILS_DEFAUT))


async def _semer_convive(cx: aiosqlite.Connection) -> None:
    async with cx.execute("SELECT count(*) FROM convive") as cur:
        if (await cur.fetchone())[0]:
            return
    await cx.execute("INSERT INTO convive (slug, libelle, actif) VALUES (?, ?, 1)",
                     CONVIVE_DEFAUT)
    _log.info("Convive par defaut seme : %s", CONVIVE_DEFAUT[0])


async def somme_parts_cibles(cx: aiosqlite.Connection) -> float:
    async with cx.execute("SELECT coalesce(sum(part_cible), 0) FROM appareil WHERE actif = 1") as c:
        return float((await c.fetchone())[0])


async def compteurs_stock(cx: aiosqlite.Connection) -> dict[str, Any]:
    """Compteurs du stock, pour /api/etat et le capteur MQTT."""
    etats = dict.fromkeys(ETATS_RECETTE, 0)
    async with cx.execute("SELECT etat, count(*) FROM recette GROUP BY etat") as cur:
        async for etat, n in cur:
            etats[etat] = n
    par_appareil: dict[str, int] = {}
    async with cx.execute(
        "SELECT appareil, count(*) FROM recette WHERE etat = 'resolue' AND appareil IS NOT NULL"
        " GROUP BY appareil"
    ) as cur:
        async for appareil, n in cur:
            par_appareil[appareil] = n
    async with cx.execute(
        "SELECT count(*) FROM ligne_ingredient li JOIN recette r ON r.id = li.recette_id"
        " WHERE li.ingredient_id IS NULL AND li.facultatif = 0 AND r.etat <> 'ecartee'"
    ) as cur:
        lignes_en_attente = (await cur.fetchone())[0]
    par_type: dict[str, int] = {}
    async with cx.execute(
        "SELECT coalesce(type_plat, 'inconnu'), count(*) FROM recette WHERE etat = 'resolue'"
        " GROUP BY 1"
    ) as cur:
        async for type_plat, n in cur:
            par_type[type_plat] = n
    trous = ", ".join("?" * len(TYPES_PLAT_ELIGIBLES))
    async with cx.execute(
        f"SELECT count(*) FROM recette WHERE etat = 'resolue' AND type_plat IN ({trous})",
        TYPES_PLAT_ELIGIBLES,
    ) as cur:
        eligibles = (await cur.fetchone())[0]
    async with cx.execute(
        "SELECT count(DISTINCT categorie_source) FROM recette"
        " WHERE type_plat IS NULL AND categorie_source IS NOT NULL AND etat <> 'ecartee'"
    ) as cur:
        categories_en_attente = (await cur.fetchone())[0]
    return {
        "eligibles": eligibles,
        "par_type_plat": par_type,
        "categories_en_attente": categories_en_attente,
        "resolues": etats["resolue"],
        "brutes": etats["brute"],
        "en_consolidation": etats["en_consolidation"],
        "ecartees": etats["ecartee"],
        "par_appareil": par_appareil,
        "lignes_en_attente": lignes_en_attente,
    }


# ---------------------------------------------------------------------------
# Machine a etats de Recette et ecriture (data-model.md §1, T035)
# ---------------------------------------------------------------------------

#: Motifs d'ecart poses par le programme. Un ecart decide par Francis porte son propre texte.
MOTIF_AUCUN_INGREDIENT = "aucun_ingredient"
MOTIF_DOUBLON = "doublon_variante"

#: Champs de tag exiges par `etat = 'resolue'`.
TAGS_REQUIS = ("appareil", "proteine", "feculent", "legume", "frit")

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def maintenant() -> str:
    """Horodatage ISO 8601 UTC, la seule forme ecrite en base."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_dernier_id = ""


def _incrementer(identifiant: str) -> str:
    """Successeur immediat d'un identifiant dans l'ordre lexicographique."""
    rangs = [_ALPHABET.index(c) for c in identifiant]
    for position in range(len(rangs) - 1, -1, -1):
        if rangs[position] < len(_ALPHABET) - 1:
            rangs[position] += 1
            break
        rangs[position] = 0
    return "".join(_ALPHABET[r] for r in rangs)


def nouvel_id() -> str:
    """Identifiant trie par date de creation, forme ULID : 10 caracteres de temps, 6 d'alea.

    Le tri lexicographique suit le tri chronologique, ce qui evite un ORDER BY sur l'horodatage
    pour retrouver la derniere campagne ou la derniere serie. La generation est monotone : deux
    appels dans la meme milliseconde partagent le prefixe de temps, et l'alea ne suffirait pas a
    les ordonner, alors le second prend le successeur immediat du premier.
    """
    global _dernier_id
    ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    temps = ""
    for _ in range(10):
        temps = _ALPHABET[ms % 32] + temps
        ms //= 32
    candidat = temps + "".join(secrets.choice(_ALPHABET) for _ in range(6))
    if candidat <= _dernier_id:
        candidat = _incrementer(_dernier_id)
    _dernier_id = candidat
    return candidat


def etat_cible(appareil: str | None, proteine: str | None, feculent: str | None,
               legume: int | None, frit: int | None, parts: int | None,
               nb_lignes: int, nb_non_resolues: int) -> tuple[str, str | None]:
    """Etat d'une recette au vu de ses tags et de ses lignes. Rend (etat, motif_ecart).

    C'est l'unique endroit ou l'etat est decide : l'extraction, le reimport d'un lot consolide et
    une correction du vocabulaire passent tous par ici, sinon les trois divergeraient.
    """
    if nb_lignes == 0:
        return "ecartee", MOTIF_AUCUN_INGREDIENT
    if nb_non_resolues:
        return "en_consolidation", None
    # Decision du 5 decembre : seuls l'appareil et la proteine conditionnent la composition, parce
    # qu'ils portent la repartition par appareil et les regles de succession. Le feculent, le
    # legume et la friture ne pesent que dans l'ordre de preference : absents, ils ne rapportent
    # rien, ils n'ecartent plus la recette.
    if parts is None or any(v is None for v in (appareil, proteine)):
        return "en_consolidation", None
    return "resolue", None


_INSERT_RECETTE = """
INSERT INTO recette (id, source_slug, url_canonique, titre, etapes, duree_min, parts,
                     parts_supposees, image_url, appareil, appareil_confiance,
                     appareil_secondaire, proteine, feculent, legume, frit, etat, motif_ecart,
                     type_plat, categorie_source, cookeo_uuid, cookeo_grouping_id,
                     recuperee_le, resolue_le)
VALUES (:id, :source_slug, :url_canonique, :titre, :etapes, :duree_min, :parts,
        :parts_supposees, :image_url, :appareil, :appareil_confiance,
        :appareil_secondaire, :proteine, :feculent, :legume, :frit, :etat, :motif_ecart,
        :type_plat, :categorie_source, :cookeo_uuid, :cookeo_grouping_id,
        :recuperee_le, :resolue_le)
ON CONFLICT(id) DO UPDATE SET
    titre = excluded.titre, etapes = excluded.etapes, duree_min = excluded.duree_min,
    parts = excluded.parts, parts_supposees = excluded.parts_supposees,
    image_url = excluded.image_url, appareil = excluded.appareil,
    appareil_confiance = excluded.appareil_confiance,
    appareil_secondaire = excluded.appareil_secondaire, proteine = excluded.proteine,
    feculent = excluded.feculent, legume = excluded.legume, frit = excluded.frit,
    etat = excluded.etat, motif_ecart = excluded.motif_ecart, type_plat = excluded.type_plat,
    categorie_source = excluded.categorie_source,
    cookeo_uuid = excluded.cookeo_uuid, cookeo_grouping_id = excluded.cookeo_grouping_id,
    resolue_le = excluded.resolue_le
"""


async def recette_ecartee(cx: aiosqlite.Connection, source_slug: str, url: str) -> bool:
    """Une recette ecartee n'est jamais re-recuperee : son URL sert de liste de refus."""
    async with cx.execute(
        "SELECT 1 FROM recette WHERE source_slug = ? AND url_canonique = ? AND etat = 'ecartee'",
        (source_slug, url),
    ) as cur:
        return await cur.fetchone() is not None


async def grouping_connu(cx: aiosqlite.Connection, grouping_id: str,
                         sauf_id: str | None = None) -> str | None:
    """Rend l'id de la recette deja enregistree pour ce `cookeo_grouping_id`, s'il y en a une.

    Les variantes 2, 4 et 6 personnes du catalogue Cookeo partagent ce groupe : une seule est
    conservee (data-model.md §1).
    """
    async with cx.execute(
        "SELECT id FROM recette WHERE cookeo_grouping_id = ? AND id <> coalesce(?, '')"
        " LIMIT 1", (grouping_id, sauf_id),
    ) as cur:
        trouve = await cur.fetchone()
    return trouve[0] if trouve else None


async def enregistrer(cx: aiosqlite.Connection, extraite: Any,
                      valider: bool = True) -> tuple[str, str]:
    """Ecrit une recette extraite et ses lignes. Rend (statut, etat).

    Statuts : `creee`, `mise_a_jour`, `ignoree_ecartee`, `ignoree_doublon`. Les deux derniers
    n'ecrivent rien : une recette ecartee ne revient pas, et une variante d'un groupe deja connu
    n'apporte que du bruit dans le stock.
    """
    if await recette_ecartee(cx, extraite.source_slug, extraite.url_canonique):
        return "ignoree_ecartee", "ecartee"
    if extraite.cookeo_grouping_id and await grouping_connu(
            cx, extraite.cookeo_grouping_id, extraite.id):
        return "ignoree_doublon", "ecartee"

    etat, motif = etat_cible(
        extraite.appareil, extraite.proteine, extraite.feculent, extraite.legume,
        extraite.frit, extraite.parts, len(extraite.lignes), extraite.lignes_non_resolues)
    horodatage = maintenant()

    async with cx.execute("SELECT etat FROM recette WHERE id = ?", (extraite.id,)) as cur:
        existante = await cur.fetchone()
    statut = "mise_a_jour" if existante else "creee"

    await cx.execute(_INSERT_RECETTE, {
        "id": extraite.id,
        "source_slug": extraite.source_slug,
        "url_canonique": extraite.url_canonique,
        "titre": extraite.titre,
        "etapes": extraite.etapes_json,
        "duree_min": extraite.duree_min,
        "parts": extraite.parts,
        "parts_supposees": extraite.parts_supposees,
        "image_url": extraite.image_url,
        "appareil": extraite.appareil,
        "appareil_confiance": extraite.appareil_confiance,
        "appareil_secondaire": extraite.appareil_secondaire,
        "proteine": extraite.proteine,
        "feculent": extraite.feculent,
        "legume": extraite.legume,
        "frit": extraite.frit,
        "etat": etat,
        "motif_ecart": motif,
        "type_plat": extraite.type_plat,
        "categorie_source": extraite.categorie_source,
        "cookeo_uuid": extraite.cookeo_uuid,
        "cookeo_grouping_id": extraite.cookeo_grouping_id,
        "recuperee_le": horodatage,
        "resolue_le": horodatage if etat == "resolue" else None,
    })
    # Les lignes sont remplacees en bloc : leur rang vient de la source, et une reimportation
    # peut en changer le nombre. `texte_source` reste immuable au sens du contrat parce qu'il
    # vient toujours de la source, jamais d'une correction.
    await cx.execute("DELETE FROM ligne_ingredient WHERE recette_id = ?", (extraite.id,))
    await cx.executemany(
        "INSERT INTO ligne_ingredient (recette_id, rang, texte_source, quantite, quantite_max,"
        " unite, ingredient_id, grammes, facultatif, analyse_par)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(extraite.id, rang, ligne.texte_source, ligne.quantite, ligne.quantite_max,
          ligne.unite, ligne.ingredient_id, ligne.grammes, int(ligne.facultatif),
          ligne.analyse_par)
         for rang, ligne in enumerate(extraite.lignes, start=1)])
    if valider:
        await cx.commit()
    return statut, etat


async def ecarter(cx: aiosqlite.Connection, recette_id: str, motif: str,
                  valider: bool = True) -> bool:
    """Passe une recette en `ecartee`. Rend False si la recette est inconnue."""
    if not (motif or "").strip():
        raise ValueError("un ecart exige un motif")
    curseur = await cx.execute(
        "UPDATE recette SET etat = 'ecartee', motif_ecart = ?, resolue_le = NULL WHERE id = ?",
        (motif.strip(), recette_id))
    if valider:
        await cx.commit()
    return curseur.rowcount > 0


async def reevaluer(cx: aiosqlite.Connection, recette_id: str,
                    valider: bool = True) -> str | None:
    """Recalcule l'etat d'une recette depuis la base. Rend le nouvel etat, ou None si inconnue.

    Couvre les deux transitions qui ne passent pas par l'extraction : le reimport d'un lot
    consolide, qui rattache des lignes et fait passer `en_consolidation` a `resolue`, et une
    correction du vocabulaire qui invalide une ligne et ramene `resolue` a `en_consolidation`.
    Une recette `ecartee` n'est pas touchee : l'ecart est une decision, pas un etat calcule.
    """
    async with cx.execute(
        "SELECT appareil, proteine, feculent, legume, frit, parts, etat FROM recette"
        " WHERE id = ?", (recette_id,)) as cur:
        recette = await cur.fetchone()
    if recette is None:
        return None
    if recette["etat"] == "ecartee":
        return "ecartee"
    async with cx.execute(
        "SELECT count(*), coalesce(sum(ingredient_id IS NULL AND facultatif = 0), 0)"
        " FROM ligne_ingredient WHERE recette_id = ?", (recette_id,)) as cur:
        nb_lignes, nb_non_resolues = await cur.fetchone()

    etat, motif = etat_cible(
        recette["appareil"], recette["proteine"], recette["feculent"], recette["legume"],
        recette["frit"], recette["parts"], nb_lignes, nb_non_resolues)
    if etat == recette["etat"] and etat != "resolue":
        return etat
    await cx.execute(
        "UPDATE recette SET etat = ?, motif_ecart = ?,"
        " resolue_le = CASE WHEN ? = 'resolue' THEN coalesce(resolue_le, ?) ELSE NULL END"
        " WHERE id = ?",
        (etat, motif, etat, maintenant(), recette_id))
    if valider:
        await cx.commit()
    return etat


# ---------------------------------------------------------------------------
# Lectures de la web UI (T038, T039)
# ---------------------------------------------------------------------------

#: Rythme suppose tant qu'aucun historique n'existe : sept repas generes par semaine.
RYTHME_DEFAUT = 7.0

#: Plafond de pagination du stock (contracts/http-api.md).
LIMITE_MAX = 200


async def parts_cibles(cx: aiosqlite.Connection) -> dict[str, float]:
    """Parts cibles des appareils actifs, base de la repartition d'une campagne."""
    async with cx.execute(
        "SELECT slug, part_cible FROM appareil WHERE actif = 1 ORDER BY slug") as cur:
        return {slug: float(part) async for slug, part in cur}


async def rythme_hebdomadaire(cx: aiosqlite.Connection, jours: int = 90) -> float:
    """Repas retenus par semaine sur la periode observee. `RYTHME_DEFAUT` sans historique."""
    async with cx.execute(
        "SELECT count(*) FROM historique_repas"
        " WHERE retenu_le >= datetime('now', ?)", (f"-{int(jours)} days",)) as cur:
        retenus = (await cur.fetchone())[0]
    if not retenus:
        return RYTHME_DEFAUT
    return retenus * 7.0 / max(jours, 7)


async def seuil_non_repetition(cx: aiosqlite.Connection, fenetre_jours: int) -> int:
    """Nombre de recettes eligibles sous lequel la fenetre de non-repetition cede.

    C'est le rythme observe projete sur la fenetre : en dessous, il devient impossible de servir
    la fenetre sans relacher la contrainte. La publication de l'alerte reste a faire (T084) ;
    seul le calcul est ici, parce que `/api/etat` en a besoin des maintenant.
    """
    rythme = await rythme_hebdomadaire(cx)
    return max(1, math.ceil(rythme * max(fenetre_jours, 0) / 7))


def _filtres_recettes(filtres: dict[str, Any]) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    valeurs: list[Any] = []
    for colonne in ("etat", "appareil", "proteine", "type_plat"):
        valeur = filtres.get(colonne)
        if valeur:
            clauses.append(f"{colonne} = ?")
            valeurs.append(valeur)
    if filtres.get("q"):
        clauses.append("titre LIKE ?")
        valeurs.append(f"%{filtres['q']}%")
    if filtres.get("eligible"):
        trous = ", ".join("?" * len(TYPES_PLAT_ELIGIBLES))
        clauses.append(
            f"etat = 'resolue' AND appareil_secondaire = 0 AND type_plat IN ({trous})")
        valeurs.extend(TYPES_PLAT_ELIGIBLES)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, valeurs


COLONNES_LISTE = ("id, titre, appareil, appareil_secondaire, proteine, feculent, legume, frit,"
                  " type_plat, duree_min, parts, parts_supposees, etat, source_slug, image_url")


async def lister_recettes(cx: aiosqlite.Connection, filtres: dict[str, Any] | None = None,
                          limite: int = 50, decalage: int = 0) -> dict[str, Any]:
    """Liste paginee du stock. Rend `{total, recettes}` (contracts/http-api.md)."""
    where, valeurs = _filtres_recettes(filtres or {})
    async with cx.execute(f"SELECT count(*) FROM recette{where}", valeurs) as cur:
        total = (await cur.fetchone())[0]
    limite = max(1, min(int(limite), LIMITE_MAX))
    async with cx.execute(
        f"SELECT {COLONNES_LISTE} FROM recette{where} ORDER BY titre LIMIT ? OFFSET ?",
        [*valeurs, limite, max(int(decalage), 0)]) as cur:
        recettes = [dict(ligne) async for ligne in cur]
    return {"total": total, "recettes": recettes, "limit": limite, "offset": max(decalage, 0)}


async def recette_complete(cx: aiosqlite.Connection, recette_id: str) -> dict[str, Any] | None:
    """Recette entiere avec ses lignes et leur interpretation. None si inconnue."""
    async with cx.execute("SELECT * FROM recette WHERE id = ?", (recette_id,)) as cur:
        ligne = await cur.fetchone()
    if ligne is None:
        return None
    recette = dict(ligne)
    try:
        recette["etapes"] = json.loads(recette["etapes"])
    except ValueError:
        recette["etapes"] = []
    async with cx.execute(
        "SELECT rang, texte_source, quantite, quantite_max, unite, ingredient_id, grammes,"
        " facultatif, analyse_par FROM ligne_ingredient WHERE recette_id = ? ORDER BY rang",
        (recette_id,)) as cur:
        recette["lignes"] = [dict(li) async for li in cur]
    recette["lignes_non_rattachees"] = [li["texte_source"] for li in recette["lignes"]
                                        if li["ingredient_id"] is None and not li["facultatif"]]
    return recette


async def categories_en_attente(cx: aiosqlite.Connection,
                                limite: int = 50) -> list[dict[str, Any]]:
    """Categories de source que le vocabulaire ne sait pas traduire, les plus frequentes d'abord.

    C'est la file d'attente de `types_plat` du vocabulaire, exactement comme les lignes non
    rattachees sont celle des ingredients : une recette dont la categorie n'est pas traduite entre
    en stock mais reste hors generation (FR-016b, R15).
    """
    async with cx.execute(
        "SELECT categorie_source, source_slug, count(*) AS n FROM recette"
        " WHERE type_plat IS NULL AND categorie_source IS NOT NULL AND etat <> 'ecartee'"
        " GROUP BY categorie_source, source_slug ORDER BY n DESC, categorie_source LIMIT ?",
        (max(1, min(int(limite), 500)),)) as cur:
        return [dict(ligne) async for ligne in cur]


async def appliquer_types_plat(cx: aiosqlite.Connection, voc: Any) -> int:
    """Renseigne `type_plat` des recettes dont la categorie vient d'etre traduite.

    Le vocabulaire reste l'unique juge : chaque categorie en attente lui est resoumise, plutot que
    de comparer les libelles ici. Un nouveau libelle profite donc aussi aux categories qui le
    contiennent, « feuilletes aux legumes » suivant « feuilletes ». Rend le nombre de recettes
    classees.
    """
    async with cx.execute(
        "SELECT id, categorie_source FROM recette"
        " WHERE type_plat IS NULL AND categorie_source IS NOT NULL AND etat <> 'ecartee'"
    ) as cur:
        attente = [(ligne["id"], ligne["categorie_source"]) async for ligne in cur]

    resolues = [(voc.type_plat(categorie), recette_id) for recette_id, categorie in attente]
    a_ecrire = [(type_plat, recette_id) for type_plat, recette_id in resolues if type_plat]
    if not a_ecrire:
        return 0
    await cx.executemany("UPDATE recette SET type_plat = ? WHERE id = ?", a_ecrire)
    await cx.commit()
    _log.info("Types de plat renseignes apres classement : %d recettes", len(a_ecrire))
    return len(a_ecrire)


# ---------------------------------------------------------------------------
# Reglages persistes (T073)
# ---------------------------------------------------------------------------

#: Reglages modifiables depuis la web UI, avec leurs bornes. Les options de l'add-on servent de
#: valeur initiale ; la base ne porte que ce que Francis a change dans l'interface, de sorte qu'une
#: option jamais touchee continue de suivre la configuration de l'add-on.
BORNES_REGLAGES: dict[str, tuple[float, float]] = {
    "marge_restes": (1.0, 2.0),
    "fenetre_non_repetition_jours": (0, 180),
    "fenetre_plancher_jours": (0, 60),
    "cadence_par_source": (0.2, 60.0),
    "duree_confort_min": (0, 240),
    "poissons_min": (0, 14),
    "poissons_max": (0, 14),
    "sans_viande_min": (0, 14),
    "frits_max": (0, 14),
    "seuil_application": (1, 14),
}

#: Reglages a valeur libre, validee par la route et non par une borne.
REGLAGES_TEXTE = ("todo_entity_id",)
REGLAGES_LISTE = ("types_plat_eligibles",)

REGLAGES_CONNUS = (*BORNES_REGLAGES, *REGLAGES_TEXTE, *REGLAGES_LISTE)


async def reglages_persistes(cx: aiosqlite.Connection) -> dict[str, Any]:
    """Reglages explicitement modifies, deserialises. Les autres restent aux options."""
    async with cx.execute("SELECT cle, valeur FROM reglage") as cur:
        brut = {cle: valeur async for cle, valeur in cur}
    sortie: dict[str, Any] = {}
    for cle, valeur in brut.items():
        try:
            sortie[cle] = json.loads(valeur)
        except ValueError:
            sortie[cle] = valeur
    return sortie


async def ecrire_reglages(cx: aiosqlite.Connection, valeurs: dict[str, Any],
                          valider: bool = True) -> None:
    """Enregistre les reglages fournis. Une cle inconnue est refusee, pas ignoree en silence."""
    inconnues = [cle for cle in valeurs if cle not in REGLAGES_CONNUS]
    if inconnues:
        raise ValueError(f"reglages inconnus : {', '.join(sorted(inconnues))}")
    await cx.executemany(
        "INSERT INTO reglage (cle, valeur, pose_le) VALUES (?, ?, ?)"
        " ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur, pose_le = excluded.pose_le",
        [(cle, json.dumps(valeur, ensure_ascii=False), maintenant())
         for cle, valeur in valeurs.items()])
    if valider:
        await cx.commit()


def fusionner_reglages(defauts: dict[str, Any], persistes: dict[str, Any]) -> dict[str, Any]:
    """Options de l'add-on completees par ce qui a ete change dans l'interface."""
    fusion = dict(defauts)
    fusion.update(persistes)
    fusion.setdefault("plafonds", {})
    plafonds = dict(fusion["plafonds"])
    for cle in ("poissons_min", "poissons_max", "sans_viande_min", "frits_max",
                "seuil_application"):
        if cle in fusion:
            plafonds[cle] = fusion.pop(cle)
    fusion["plafonds"] = plafonds
    return fusion


async def appareils_connus(cx: aiosqlite.Connection) -> tuple[str, ...]:
    """Slugs d'appareils declares, actifs ou non.

    C'est l'enumeration que la cle etrangere de `recette.appareil` impose.
    """
    async with cx.execute("SELECT slug FROM appareil ORDER BY slug") as cur:
        return tuple([ligne[0] async for ligne in cur])


async def appareils(cx: aiosqlite.Connection) -> list[dict[str, Any]]:
    async with cx.execute(
        "SELECT slug, libelle, part_cible, actif FROM appareil ORDER BY part_cible DESC, slug"
    ) as cur:
        return [dict(ligne) async for ligne in cur]


async def ecrire_appareils(cx: aiosqlite.Connection,
                           valeurs: Sequence[dict[str, Any]]) -> None:
    """Met a jour parts cibles et activite. La somme des actifs doit valoir 1 a 0,01 pres."""
    async with cx.execute("SELECT slug FROM appareil") as cur:
        connus = {ligne[0] async for ligne in cur}
    inconnus = [v.get("slug") for v in valeurs if v.get("slug") not in connus]
    if inconnus:
        raise ValueError(f"appareils inconnus : {', '.join(str(s) for s in inconnus)}")
    for entree in valeurs:
        part = float(entree.get("part_cible", 0.0))
        if not 0.0 <= part <= 1.0:
            raise ValueError(f"part_cible de '{entree['slug']}' hors de 0 a 1 : {part}")
    await cx.executemany(
        "UPDATE appareil SET part_cible = ?, actif = ? WHERE slug = ?",
        [(float(v.get("part_cible", 0.0)), 1 if v.get("actif", True) else 0, v["slug"])
         for v in valeurs])
    somme = await somme_parts_cibles(cx)
    if abs(somme - 1.0) > 0.01:
        await cx.rollback()
        raise ValueError(
            f"somme des parts cibles des appareils actifs : {somme:.2f}, attendu 1,00")
    await cx.commit()


async def ecrire_preferences(cx: aiosqlite.Connection, convive_slug: str,
                             aime: Sequence[str], exclut: Sequence[str]) -> None:
    """Remplace les preferences saisies d'un convive.

    Un meme ingredient ne peut porter les deux sens.

    Les preferences d'origine `refus_motive` sont remplacees elles aussi : une saisie explicite est
    plus recente et plus intentionnelle qu'une confirmation donnee au fil d'un refus.
    """
    doublons = sorted(set(aime) & set(exclut))
    if doublons:
        raise ValueError(
            f"un ingredient ne peut etre a la fois aime et exclu : {', '.join(doublons)}")
    await cx.execute("DELETE FROM preference_convive WHERE convive_slug = ?", (convive_slug,))
    horodatage = maintenant()
    await cx.executemany(
        "INSERT INTO preference_convive (convive_slug, ingredient_id, sens, origine, pose_le)"
        " VALUES (?, ?, ?, 'saisie', ?)",
        [(convive_slug, ingredient, sens, horodatage)
         for sens, liste in (("aime", aime), ("exclut", exclut)) for ingredient in liste])
    await cx.commit()


async def ecrire_convive(cx: aiosqlite.Connection, slug: str, libelle: str,
                         actif: bool = True, person_entity: str | None = None,
                         exclusions_strictes: bool = True) -> None:
    """Cree ou met a jour un convive. Le slug est l'identite, le libelle est l'affichage.

    `exclusions_strictes` a 0 fait de ses exclusions de fortes preferences : la recette recule
    beaucoup dans l'ordre, elle n'est pas ecartee. C'est le reglage des enfants.
    """
    await cx.execute(
        "INSERT INTO convive (slug, libelle, person_entity, actif, exclusions_strictes)"
        " VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(slug) DO UPDATE SET libelle = excluded.libelle,"
        " person_entity = excluded.person_entity, actif = excluded.actif,"
        " exclusions_strictes = excluded.exclusions_strictes",
        (slug, libelle, person_entity, 1 if actif else 0, 1 if exclusions_strictes else 0))
    await cx.commit()
