"""Schema SQLite, migrations et acces de base.

Les contraintes reprennent `specs/001-menus-semaine/data-model.md`. Deux points demandent une
attention particuliere, parce que SQLite ne les donne pas gratuitement :

- l'unicite de `ligne_courses` sur (serie_id, ingredient_id, unite) doit passer par un index sur
  `COALESCE(unite, '')`, puisque SQLite considere deux NULL comme distincts dans un UNIQUE ;
- l'unicite d'une seule serie ou campagne en cours passe par des index uniques partiels.
"""
from __future__ import annotations

import os
from typing import Any

import aiosqlite

from .journal import logger

_log = logger("stockage")

VERSION_SCHEMA = 2

PROTEINES = ("volaille", "viande_rouge", "porc", "poisson", "fruits_de_mer", "oeuf", "vegetal")
FECULENTS = ("pates", "riz", "pomme_de_terre", "legumineuse", "cereale", "pain", "aucun")
ETATS_RECETTE = ("brute", "resolue", "en_consolidation", "ecartee")
ETATS_SERIE = ("en_cours", "proposee", "validee", "abandonnee")
ETATS_REPAS = ("propose", "refuse", "retenu")
MOTIFS_REFUS = ("ingredient", "duree", "appareil", "deja_vu", "pas_envie")
ETATS_CAMPAGNE = ("en_cours", "terminee", "interrompue", "echouee")
TYPES_CAMPAGNE = ("amorcage", "prechauffage", "import_url")
ANALYSE_PAR = ("regles", "consolidation", "source")
TYPES_PLAT = ("plat", "entree", "dessert", "accompagnement")

#: Types de plat eligibles a la generation. Les entrees et les desserts restent en stock,
#: identifies mais non proposes comme repas (FR-016b). Reglage, pas constante metier.
TYPES_PLAT_ELIGIBLES = ("plat", "accompagnement")
SENS_PREFERENCE = ("aime", "exclut")
ORIGINES_PREFERENCE = ("saisie", "refus_motive")

APPAREILS_DEFAUT = [
    ("cookeo", "Cookeo", 0.40, 1),
    ("airfryer", "Airfryer", 0.30, 1),
    ("four", "Four", 0.20, 1),
    ("poele", "Poele et plaque", 0.10, 1),
    ("micro_ondes", "Micro-ondes", 0.00, 0),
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
        actif         INTEGER NOT NULL DEFAULT 1 CHECK (actif IN (0, 1))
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
        echecs_consecutifs  INTEGER NOT NULL DEFAULT 0 CHECK (echecs_consecutifs >= 0)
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
}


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
                await cx.execute(instruction)
                _log.info("Migration vers la version %d appliquee", cible)
    for instruction in DDL:
        await cx.execute(instruction)
    await _semer_appareils(cx)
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
    return {
        "eligibles": eligibles,
        "par_type_plat": par_type,
        "resolues": etats["resolue"],
        "brutes": etats["brute"],
        "en_consolidation": etats["en_consolidation"],
        "ecartees": etats["ecartee"],
        "par_appareil": par_appareil,
        "lignes_en_attente": lignes_en_attente,
    }
