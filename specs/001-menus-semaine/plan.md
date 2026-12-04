# Implementation Plan: Génération de menus de la semaine

**Branch**: `001-menus-semaine` | **Date**: 2026-12-04 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/001-menus-semaine/spec.md`

## Summary

Cook Mission est un add-on Home Assistant qui compose des séries de repas à partir d'un stock local
de recettes extraites de catalogues en ligne, sous contraintes de goûts par convive, de répartition
sur les appareils de cuisson du foyer, d'équilibre par catégories et de non-répétition récente.
Francis valide les propositions repas par repas, et la série validée alimente une liste de courses
cochable de Home Assistant.

L'approche technique repose sur une séparation stricte entre un runtime déterministe et hors ligne,
qui ne lit que des recettes déjà résolues, et des campagnes réseau en tâche de fond qui alimentent ce
stock. L'interprétation des lignes d'ingrédients se fait par règles en runtime ; le reliquat part en
file de consolidation, traitée hors runtime par lots, et le vocabulaire qui en résulte est versionné
dans le dépôt, si bien que la charge manuelle décroît à mesure que le vocabulaire se remplit.

## Technical Context

**Language/Version**: Python 3.14 dans l'image de base `ghcr.io/home-assistant/base-python`, mais le code reste
compatible 3.10, plancher de la VM Linux de developpement ou tourne la suite de tests ; ruff est
cale sur py310 pour cette raison. JavaScript sans framework pour la web UI.

**Primary Dependencies**: `aiohttp` (client HTTP et serveur ingress), `aiomqtt` 2.x (découverte
MQTT), `aiosqlite` (stockage), `recipe-scrapers` (extraction, MIT), `pint` (conversion
d'unités). Versions déclarées en planchers et non en épingles : l'image de base suit une
version récente de Python, et une épingle sans roue binaire pour elle casse la construction.

**Storage**: SQLite dans `/data/cook-mission.db` pour les recettes, l'historique et les séries.
Vocabulaire d'ingrédients, table d'unités et règles de tags versionnés en JSON dans le dépôt,
chargés au démarrage.

**Testing**: `pytest` et `pytest-timeout`. Fixtures HTML réduites au bloc JSON-LD par source,
fixtures de recettes écrites à la main pour le générateur, graine aléatoire fixée, aucun accès réseau
dans la suite.

**Target Platform**: HAOS 18.x sur Beelink MINI S12 Pro (Intel N100), add-on en ingress, instance en
Wi-Fi seul

**Project Type**: add-on Home Assistant, service unique avec une web UI servie par le même processus

**Performance Goals**: série de 7 repas rendue en moins de 30 secondes à stock suffisant (SC-001) ;
une campagne réseau ne doit pas saturer un cœur du N100 ni dépasser 1 requête toutes les 3 secondes
par source

**Constraints**: aucun accès réseau sur le chemin critique d'une génération ; aucun appel LLM en
runtime ; aucune dépendance facturée ; aucun contenu moissonné commité ; empreinte mémoire visée
sous 256 Mo pour l'add-on

**Scale/Scope**: environ 3157 recettes Cookeo disponibles au catalogue, 200 à 300 visées à
l'amorçage, quelques milliers à terme ; 4 convives au plus ;
1 à 14 repas par génération ; 5 écrans de web UI

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

### Avant Phase 0

| Principe | Portée pour cette feature | Verdict |
|---|---|---|
| I. Non-intervention sur HA | L'add-on parle au Core par le proxy du Superviseur. Claude ne se connecte pas à l'instance : il produit le code, le YAML et les commandes ; Francis committe et installe. | PASS |
| II. Coût d'exploitation nul | Aucune source payante retenue. Les appels LLM sortent du runtime (R10). | PASS |
| III. Runtime déterministe et hors ligne | Le générateur ne lit que le stock résolu (FR-003) et fonctionne sans réseau (FR-005). | PASS |
| IV. Respect des sources | Cadence par source, `robots.txt` respecté pour les sources web, aucun contournement (R11). L'API privée Cookeo et le routage par appareil sont couverts par la v1.1.0 du principe. Les catalogues web n'énumèrent que par sitemap déclaré, sans jamais fabriquer d'URL (R14). | PASS |
| V. Intégration HA native | Entités par découverte MQTT, web UI en ingress, courses en entité `todo` native (FR-031). | PASS |

### Après Phase 1

| Principe | Vérification sur la conception livrée | Verdict |
|---|---|---|
| I | Aucun artefact de conception ne suppose un accès direct à l'instance. `quickstart.md` est un mode opératoire que Francis exécute. | PASS |
| II | Le contrat de consolidation (`contracts/consolidation.md`) passe par un fichier que Francis traite hors de l'add-on. Aucun secret d'API LLM dans les options de `config.yaml`. | PASS |
| III | `contracts/http-api.md` sépare les routes de génération, qui ne touchent pas au réseau, des routes de campagne, qui sont asynchrones. Le modèle de données porte l'état `resolue`, qui conditionne l'éligibilité. | PASS |
| IV | La moisson Cookeo entre dans le régime des API privées autorisé par la v1.1.0 : cadence de 0,35 s, lecture seule, clé hors du dépôt. Vérifié le 04/12/2026 qu'un `User-Agent` identifiant l'add-on suffit à passer le filtrage Cloudflare de la plateforme, donc sans imiter l'application mobile et sans contournement (R2). Le routage exclusif par appareil est porté par FR-010b, FR-010c et le contrat de campagne. Les fixtures web sont écrites à la main, celles du Cookeo sont des fiches réelles réduites. | PASS |
| V | Le contrat MQTT et le package HA de référence sont posés. Aucun template Jinja2 sans traitement de `unknown` et `unavailable`. | PASS |

### Constitution v1.1.0

Le principe IV a été amendé le 04/12/2026 pour couvrir deux cas que la v1.0.0 laissait hors champ :
la lecture d'une API privée non documentée pour un usage personnel, à cadence limitée et sans
authentification de compte détournée, et le routage par appareil entre source dédiée et catalogues
généralistes. La moisson du catalogue Cookeo entre désormais dans le régime autorisé, et n'est plus
un écart. L'entrée correspondante du Complexity Tracking est conservée pour mémoire des
atténuations, non comme justification d'une violation.

## Project Structure

### Documentation (this feature)

```text
specs/001-menus-semaine/
├── plan.md              # Ce fichier
├── spec.md              # Spécification fonctionnelle
├── research.md          # Phase 0
├── data-model.md        # Phase 1
├── quickstart.md        # Phase 1
├── contracts/           # Phase 1
│   ├── http-api.md
│   ├── mqtt.md
│   ├── vocabulaire.md
│   └── consolidation.md
├── checklists/
│   └── requirements.md
└── tasks.md             # Phase 2, produit par /speckit-tasks
```

### Source Code (repository root)

```text
repository.yaml                  # dépôt d'add-ons Home Assistant
cook_mission/                    # l'add-on
├── config.yaml                  # slug, options, ingress, homeassistant_api
├── Dockerfile
├── run.sh
├── CHANGELOG.md                 # affiché à l'installation de la mise à jour
├── requirements.txt
├── app/
│   ├── main.py                  # orchestration, boucle de fond, cycle de vie
│   ├── web.py                   # API HTTP et service des fichiers statiques en ingress
│   ├── bus.py                   # publication MQTT et découverte
│   ├── stockage.py              # schéma SQLite, requêtes, migrations
│   ├── extraction.py            # récupération des pages et appel de recipe-scrapers
│   ├── ingredients.py           # analyseur par règles, vocabulaire, conversion pint
│   ├── tags.py                  # déduction appareil, protéine, féculent, légume
│   ├── generateur.py            # recherche sous contraintes, ordre de relâchement
│   ├── courses.py               # agrégation, mise à l'échelle, écriture dans todo
│   ├── consolidation.py         # export des lots, réimport, enrichissement du vocabulaire
│   └── sources/
│       ├── base.py              # contrat d'adaptateur, cadence, robots.txt, coupe-circuit
│       ├── marmiton.py
│       ├── sept_cent_cinquante_g.py
│       ├── cuisineaz.py
│       ├── journaldesfemmes.py
│       ├── recette_plus.py
│       └── cookeo.py            # API SEB : recherche paginée, détail, dédup par groupingId
├── vocabulaire/
│   ├── unites.json              # unités et abréviations françaises
│   ├── ingredients.json         # vocabulaire canonique, enrichi par consolidation
│   └── regles_tags.json         # mots-clés appareil, protéine, féculent, légume
└── web/
    ├── index.html
    ├── app.js
    └── style.css

tools/
└── cookeo_catalog.py            # moisson et normalisation du catalogue Cookeo, stdlib seule
docs/
└── api-cookeo-seb.md            # note de passation sur l'API SEB, clé non reproduite

homeassistant/                   # référence à recopier dans /homeassistant
├── packages/cook-mission.yaml
└── dashboard-cook-mission.yaml

tests/
├── unit/                        # ingredients, tags, conversion, agrégation
├── contract/                    # API HTTP, découverte MQTT, formats de vocabulaire
├── integration/                 # générateur sur fixtures, graine fixée, hors réseau
└── fixtures/
    ├── sources/                 # blocs JSON-LD réduits, une par source
    └── recettes/               # recettes écrites par Francis
```

**Structure Decision**: dépôt d'add-ons Home Assistant à add-on unique, sur le patron de
`FPoezevara/basket-live-addon`. Le code de l'add-on est sous `cook_mission/`, la partie Home
Assistant à recopier manuellement sous `homeassistant/`, les tests à la racine. La web UI est servie
par le même processus `aiohttp` que l'API, donc pas de séparation front et back : le découpage en
projets de l'option « web application » n'apporterait rien pour cinq écrans sans chaîne de build.
Les fichiers de `vocabulaire/` sont dans l'add-on et versionnés ; la base SQLite vit dans `/data`,
hors du dépôt, conformément au principe IV.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| ~~Fixtures HTML de sources commitées dans un dépôt public~~ **Écart refermé le 04/12/2026** | — | Les fixtures web du dépôt (`tests/fixtures/web/`) sont **écrites à la main** : un sitemap conforme à sitemaps.org 0.9 et une page portant un JSON-LD `schema.org/Recipe` valide, avec un hôte `exemple.test`. Aucun contenu de source n'est redistribué, et il n'y a donc plus de tension avec le principe IV. La contrepartie assumée est qu'une fixture synthétique ne détecte pas un changement de structure chez une source réelle : c'est `tools/sitemap_sonde.py`, lancé depuis une machine qui a le réseau, qui joue ce rôle. Les fixtures Cookeo restent des fiches réelles réduites, et leur entrée ci-dessous les couvre. |
| Moisson d'une API privée non documentée (Cookeo), avec une clé d'application ; autorisée par le principe IV depuis la v1.1.0, entrée conservée pour mémoire des atténuations | C'est la seule source dont les ingrédients arrivent structurés, avec un identifiant stable et un poids en grammes : elle supprime l'analyse de lignes et la consolidation sur sa portion du stock, et amorce le vocabulaire canonique | Les sources web ne fournissent que du texte libre, donc chaque recette y coûte une passe d'analyse et, en cas d'échec, une passe manuelle. Atténuations : cadence de 0,35 s, lecture seule, aucune authentification de compte, clé hors du dépôt, aucune redistribution du contenu. Un amendement de constitution est proposé pour couvrir ce cas explicitement. |
| Deux dépôts de persistance (SQLite dans `/data`, JSON versionné dans le dépôt) | Le vocabulaire issu de la consolidation est le seul produit durable de l'effort manuel de Francis, et doit survivre à une réinstallation de l'add-on ; le contenu moissonné ne doit pas être commité | Tout mettre en SQLite perdrait le vocabulaire à chaque réinstallation et à chaque changement de machine. Tout mettre en JSON versionné commiterait le contenu moissonné, ce que le principe IV interdit. |
