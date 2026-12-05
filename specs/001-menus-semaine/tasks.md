# Tasks: Génération de menus de la semaine

**Input**: Design documents from `/specs/001-menus-semaine/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: inclus. Le workflow de développement de la constitution (v1.1.0) impose une couverture
unitaire du parsing d'ingrédients et du générateur sous contraintes, à données fixes et sans réseau.

**Organization**: tâches groupées par user story, pour que chacune soit implémentable, testable et
livrable indépendamment.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: parallélisable (fichiers différents, aucune dépendance sur une tâche non terminée)
- **[Story]**: user story de rattachement (US1 à US5)
- Chemins de fichiers exacts dans chaque description

## Path Conventions

Dépôt d'add-ons Home Assistant à add-on unique, selon `plan.md` : code sous `cook_mission/`,
vocabulaire versionné sous `cook_mission/vocabulaire/`, YAML de référence sous `homeassistant/`,
tests sous `tests/`, outillage sous `tools/`.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: squelette du dépôt d'add-ons et outillage de développement

- [X] T001 Créer `repository.yaml` à la racine (nom, url, maintainer) pour que le dépôt soit ajoutable comme dépôt d'add-ons HA
- [X] T002 Créer l'arborescence `cook_mission/app/`, `cook_mission/app/sources/`, `cook_mission/vocabulaire/`, `cook_mission/web/`, `homeassistant/packages/`, `tests/unit/`, `tests/contract/`, `tests/integration/`, `tests/fixtures/sources/`, `tests/fixtures/recettes/`
- [X] T003 Créer `cook_mission/requirements.txt` avec aiohttp, aiomqtt 2.x, aiosqlite, recipe-scrapers, pint
- [X] T004 [P] Créer `cook_mission/Dockerfile` sur l'image de base Home Assistant, installation des requirements, `USER` non root
- [X] T005 [P] Créer `cook_mission/CHANGELOG.md` avec l'entrée 0.1.0, affiché à l'installation de la mise à jour (exigence de la constitution, section Contraintes techniques)
- [X] T006 [P] Créer `pyproject.toml` à la racine avec la configuration pytest (`timeout`, `testpaths`) et ruff
- [X] T007 [P] Compléter `.gitignore` pour `cookeo_data/`, `data/`, `*.db`, `.env` (déjà posé, à vérifier)
- [X] T008 [P] Créer `README.md` à la racine : objet de l'add-on, installation, options, renvoi vers `specs/001-menus-semaine/`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: socle dont dépendent toutes les user stories

**⚠️ CRITICAL**: aucune user story ne démarre avant la fin de cette phase

- [X] T009 Créer `cook_mission/config.yaml` : slug `cook_mission`, `ingress: true`, `homeassistant_api: true`, `services: ["mqtt:need"]`, `map: ["addon_config:rw"]`, et les options `cookeo_apikey` (secret, jamais de valeur par défaut), `todo_entity_id`, `marge_restes`, `fenetre_non_repetition_jours`, `cadence_par_source`, `log_level`
- [X] T010 Créer `cook_mission/run.sh` : lecture des options par bashio, export en variables d'environnement, lancement de `app/main.py`
- [X] T011 Implémenter le schéma SQLite et les migrations dans `cook_mission/app/stockage.py` : les 14 tables de `data-model.md`, avec les contraintes de `Recette.etat`, `Recette.parts`, `Recette.appareil_confiance`, `Recette.appareil_secondaire`, `LigneIngredient.analyse_par`, `SerieRepas.etat`, `SerieRepas.nb_repas_demande`, `RepasPropose.etat`, `Refus.motif` et `Campagne.etat` telles que `data-model.md` les définit
- [X] T012 [P] Implémenter l'index unique partiel garantissant une seule `SerieRepas.etat = 'en_cours'` et une seule `Campagne.etat = 'en_cours'` par `Campagne.source_slug`, dans `cook_mission/app/stockage.py` (FR-023, data-model.md §8 et §13)
- [X] T013 [P] Implémenter la clé fonctionnelle unique de `LigneCourses` sur (`serie_id`, `ingredient_id`, `unite`) dans `cook_mission/app/stockage.py`, qui porte l'unicité exigée par SC-005 (data-model.md §11)
- [X] T014 Écrire les trois fichiers de vocabulaire initiaux `cook_mission/vocabulaire/unites.json`, `ingredients.json` et `regles_tags.json` au format de `contracts/vocabulaire.md`, avec les unités françaises courantes et les mots-clés d'appareil
- [X] T015 Implémenter le chargement et la validation bloquante du vocabulaire dans `cook_mission/app/ingredients.py` : unicité de `Unite.slug` et des abréviations, unicité de `IngredientCanonique.slug` et de `IngredientCanonique.cookeo_food_key`, `Unite.expression_pint` obligatoire si `Unite.dimension` vaut masse ou volume et interdite sinon, `IngredientCanonique.pas_achat` exigeant `unite_achat` (data-model.md §3 et §4)
- [X] T016 [P] Implémenter la résolution d'une formulation vers un ingrédient canonique dans `cook_mission/app/ingredients.py`, par normalisation sans accent ni casse et correspondance la plus longue d'abord (contracts/vocabulaire.md)
- [X] T017 [P] Implémenter le bus MQTT dans `cook_mission/app/bus.py` : connexion aiomqtt, sujet de disponibilité avec testament, publication de découverte retenue, `device` commun et `unique_id` préfixés (contracts/mqtt.md)
- [X] T018 [P] Implémenter le client du Core HA dans `cook_mission/app/ha.py` : appel d'action par `http://supervisor/core/api/services/<domaine>/<action>` avec le bearer `SUPERVISOR_TOKEN`, et lecture par le proxy WebSocket `ws://supervisor/core/websocket` avec `return_response` (research.md R6)
- [X] T019 [P] Implémenter le serveur web ingress dans `cook_mission/app/web.py` : application aiohttp, service des statiques de `cook_mission/web/`, prise en compte de `X-Ingress-Path`, format d'erreur unique `{erreur, message, details}` et codes 400, 404, 409, 422, 503 (contracts/http-api.md)
- [X] T020 [P] Implémenter la journalisation structurée et le niveau configurable dans `cook_mission/app/journal.py`
- [X] T021 Implémenter l'orchestration dans `cook_mission/app/main.py` : démarrage, chargement du vocabulaire avant tout le reste, ouverture de la base, connexion MQTT, démarrage du serveur web, boucle de fond, arrêt propre avec publication de `offline`
- [X] T022 [P] Créer le squelette de la web UI `cook_mission/web/index.html`, `app.js` et `style.css` : navigation entre les cinq écrans (état, stock, génération, préférences, consolidation), sans logique métier
- [X] T023 [P] Écrire le test de contrat du format de vocabulaire dans `tests/contract/test_vocabulaire.py` : un doublon d'abréviation, un doublon de `cookeo_food_key` et une `expression_pint` manquante doivent faire échouer le chargement
- [X] T024 [P] Écrire le test de contrat de la découverte MQTT dans `tests/contract/test_mqtt.py` : présence des sept entités de `contracts/mqtt.md`, du sujet de disponibilité et du `device` commun

**Checkpoint**: socle prêt, les user stories peuvent démarrer

---

## Phase 3: User Story 1 - Amorcer un stock de recettes exploitables (Priority: P1) 🎯 MVP

**Goal**: constituer un stock de recettes exploitables à partir des catalogues en ligne, et le rendre
consultable.

**Independent Test**: lancer un amorçage sur une base vierge et vérifier qu'au terme le système
annonce un nombre de recettes `resolue` non nul, chacune portant ses tags de tri et ses ingrédients
quantifiés.

### Tests for User Story 1

- [X] T025 [P] [US1] Écrire les fixtures de source dans `tests/fixtures/sources/` : un bloc JSON-LD réduit par source web, et une fiche Cookeo brute anonymisée, jamais la page entière (plan.md, Complexity Tracking)
- [X] T026 [P] [US1] Écrire le test unitaire de l'analyseur de lignes dans `tests/unit/test_ingredients.py` : patron `[quantité] [unité] [de] [libellé]`, fractions unicode, intervalles alimentant `LigneIngredient.quantite_max` avec sa contrainte `> quantite`, lignes facultatives, et mise en file de consolidation d'une ligne non reconnue (data-model.md §2)
- [X] T027 [P] [US1] Écrire le test unitaire de la déduction des tags dans `tests/unit/test_tags.py` : priorité des règles, `Recette.appareil_confiance` dans 0 à 1, valeur nulle de `Recette.appareil` sous le plancher de confiance, et valeurs admises de `Recette.proteine`, `Recette.feculent` et `Recette.legume` (data-model.md §1)
- [x] T028 [P] [US1] Écrire le test de contrat des routes de campagne et de stock dans `tests/contract/test_api_stock.py` : `GET /api/etat`, `POST /api/campagnes` et son 409, `GET /api/recettes` et sa pagination, `POST /api/import`

### Implementation for User Story 1

- [X] T029 [US1] Implémenter le contrat d'adaptateur de source dans `cook_mission/app/sources/base.py` : cadence par source, lecture du `robots.txt` au démarrage de campagne, respect de `Retry-After`, en-tête `User-Agent` identifiant l'add-on, et coupe-circuit à `Campagne.echecs_consecutifs = 3` (research.md R11, data-model.md §13)
- [X] T030 [P] [US1] Implémenter l'adaptateur Cookeo dans `cook_mission/app/sources/cookeo.py` : recherche paginée, détail par `functionalId`, déduplication par `Recette.cookeo_grouping_id`, lecture de `Recette.parts` depuis `yield.quantity` avec `Recette.parts_supposees` à 0, et lignes marquées `LigneIngredient.analyse_par = 'source'` avec `LigneIngredient.grammes` renseigné (research.md R2, data-model.md §1 et §2)
- [x] T031 [P] [US1] Implémenter les adaptateurs web dans `cook_mission/app/sources/marmiton.py`, `sept_cent_cinquante_g.py`, `cuisineaz.py`, `journaldesfemmes.py` et `recette_plus.py`, chacun délégant l'analyse à `recipe-scrapers` sur du HTML récupéré par l'adaptateur de base
- [x] T032 [US1] Implémenter l'extraction dans `cook_mission/app/extraction.py` : appel de `recipe-scrapers` sur le HTML, mapping vers `Recette`, et hypothèse de quatre parts avec `Recette.parts_supposees = 1` quand la source ne donne pas `yields()` (data-model.md §1)
- [X] T033 [US1] Implémenter l'analyseur de lignes par règles dans `cook_mission/app/ingredients.py` : table d'unités, fractions, intervalles, lignes facultatives, et immuabilité de `LigneIngredient.texte_source` (data-model.md §2)
- [X] T034 [US1] Implémenter la déduction des tags dans `cook_mission/app/tags.py` : parcours des règles de `regles_tags.json` par priorité, calcul de `Recette.appareil_confiance`, aucune affectation par défaut sous le plancher, et dérivation de `Recette.proteine` depuis `IngredientCanonique.proteine` (research.md R5, data-model.md §1 et §3)
- [x] T035 [US1] Implémenter la machine à états de `Recette.etat` dans `cook_mission/app/stockage.py` : les cinq transitions de `data-model.md` §1, le passage à `resolue` sous condition de tags et de lignes toutes rattachées, et l'écart d'une recette sans ingrédient avec `Recette.motif_ecart = 'aucun_ingredient'`
- [x] T036 [US1] Implémenter le routage de campagne par appareil dans `cook_mission/app/campagnes.py` : répartition de l'objectif selon `Appareil.part_cible`, interrogation de la source dédiée en priorité, marquage `Recette.appareil_secondaire = 1` d'une recette d'appareil à source dédiée rapportée par un catalogue généraliste sans décompte de l'objectif, et report de l'objectif sur les généralistes si la source dédiée est coupée (FR-010b, FR-010c, contracts/http-api.md)
- [x] T037 [US1] Implémenter les routes de campagne dans `cook_mission/app/web.py` : `POST /api/campagnes` avec 409 si une campagne tourne, `GET /api/campagnes/{id}`, `DELETE /api/campagnes/{id}` conservant les recettes déjà récupérées, et `POST /api/import` par URL ou `cookeo_uuid`
- [x] T038 [P] [US1] Implémenter les routes de stock dans `cook_mission/app/web.py` : `GET /api/recettes` avec filtres `etat`, `appareil`, `proteine`, `q` et pagination plafonnée à 200, `GET /api/recettes/{id}`, et `POST /api/recettes/{id}/ecarter`
- [x] T039 [P] [US1] Implémenter `GET /api/etat` dans `cook_mission/app/web.py` : compteurs par état, par appareil, `seuil_non_repetition`, `alerte_stock`, campagne et série en cours, lignes en attente, état des sources
- [x] T040 [P] [US1] Publier `sensor.cook_mission_stock` et `sensor.cook_mission_campagne` dans `cook_mission/app/bus.py` avec leurs attributs de `contracts/mqtt.md`
- [x] T041 [US1] Implémenter les écrans État et Stock dans `cook_mission/web/app.js` : compteurs, bouton d'amorçage avec progression, liste filtrable du stock, fiche de recette montrant les lignes non rattachées
- [x] T042 [P] [US1] Écrire le test d'intégration d'amorçage dans `tests/integration/test_amorcage.py` : campagne sur fixtures locales, sans réseau, vérifiant le routage par appareil et le marquage `Recette.appareil_secondaire`

**Checkpoint**: US1 fonctionnelle et testable seule, le stock est consultable

---

## Phase 4: User Story 2 - Générer une série et la valider repas par repas (Priority: P1)

**Goal**: composer une série de repas sous contraintes et permettre son affinage par refus motivés.

**Independent Test**: demander 7 repas pour deux convives, refuser deux propositions avec un motif,
et vérifier que les remplaçants respectent toutes les contraintes et tiennent compte du motif.

### Tests for User Story 2

- [x] T043 [P] [US2] Écrire les fixtures de recettes dans `tests/fixtures/recettes/` : une trentaine de recettes écrites à la main, couvrant tous les appareils et toutes les protéines
- [x] T044 [P] [US2] Écrire le test unitaire du générateur dans `tests/unit/test_generateur.py` : à `SerieRepas.graine` fixée la série est reproductible, les exclusions sont des contraintes dures, et l'ordre de relâchement est respecté (data-model.md §8, research.md R9)
- [x] T045 [P] [US2] Écrire le test unitaire des contraintes dans `tests/unit/test_contraintes.py` : cibles d'appareil, interdiction de deux `RepasPropose.etat = 'retenu'` consécutifs sur le même `Recette.appareil`, unicité d'une recette par série, plafonds d'équilibre et seuil d'application à cinq repas (data-model.md §9)
- [x] T046 [P] [US2] Écrire le test de contrat des routes de série dans `tests/contract/test_api_series.py` : bornes 1 à 14 de `SerieRepas.nb_repas_demande`, 409 si une série est en cours, motifs admis de `Refus.motif`, et non-écriture de la préférence avant confirmation

### Implementation for User Story 2

- [x] T047 [US2] Implémenter le filtre d'éligibilité dans `cook_mission/app/generateur.py` : `Recette.etat = 'resolue'` seul éligible, exclusion par `PreferenceConvive.sens = 'exclut'` des convives déclarés, fenêtre de non-répétition sur `HistoriqueRepas.retenu_le`, et éligibilité conditionnelle des recettes `Recette.appareil_secondaire = 1` (data-model.md invariants 1 et 2)
- [x] T048 [US2] Implémenter la recherche gloutonne avec retour arrière et redémarrages à graine fixée dans `cook_mission/app/generateur.py` (research.md R9)
- [x] T049 [US2] Implémenter le score des contraintes souples dans `cook_mission/app/generateur.py` : atteinte des `Appareil.part_cible`, plafonds d'équilibre, et bonus pour `PreferenceConvive.sens = 'aime'`
- [x] T050 [US2] Implémenter l'ordre de relâchement stable dans `cook_mission/app/generateur.py` : fenêtre de non-répétition, puis plafonds d'équilibre, puis quotas d'appareil, jamais les exclusions, avec alimentation de `SerieRepas.relachements` (FR-021, contracts/http-api.md)
- [x] T051 [US2] Implémenter l'exécution en tâche de fond d'une génération (faite dans `cook_mission/app/web.py` et `cook_mission/app/series.py`, par symétrie avec les campagnes, et non dans `main.py`) : `SerieRepas.etat` passant de `en_cours` à `proposee`, résultat conservé si l'écran est quitté, et refus de lancement concurrent (FR-022, FR-023)
- [x] T052 [US2] Implémenter `POST /api/series` et `GET /api/series/{id}` dans `cook_mission/app/web.py` : validation de `SerieRepas.nb_repas_demande` entre 1 et 14, de `SerieRepas.marge_restes` entre 1,0 et 2,0, convives non vides et tous `Convive.actif = 1`, tirage et restitution de `SerieRepas.graine` (data-model.md §8)
- [x] T053 [US2] Implémenter le remplacement sur refus dans `cook_mission/app/generateur.py` : écriture de `Refus.motif` et de `Refus.ingredient_id` obligatoire pour le motif ingrédient, choix d'un remplaçant tenant compte du motif, et chaînage par `RepasPropose.remplace_id` (data-model.md §9 et §10)
- [x] T054 [US2] Implémenter `POST /api/series/{id}/repas/{rang}/refus` et `POST /api/series/{id}/preferences/confirmer` dans `cook_mission/app/web.py` : la première route renvoie `preference_proposee` sans rien écrire, la seconde est la seule à écrire une `PreferenceConvive.origine = 'refus_motive'` (FR-026, data-model.md §6)
- [x] T055 [P] [US2] Publier `sensor.cook_mission_serie` et les événements `serie_proposee` et `commande_refusee` dans `cook_mission/app/bus.py` (contracts/mqtt.md)
- [x] T056 [P] [US2] Implémenter les commandes MQTT `generer` et `prechauffer` dans `cook_mission/app/bus.py`, avec refus publié sur `cook_mission/evenement` si une série ou une campagne tourne
- [x] T057 [US2] Implémenter l'écran Génération dans `cook_mission/web/app.js` : choix du nombre de repas et des convives, progression, liste des propositions, refus par repas avec choix du motif, affichage des relâchements déclarés
- [x] T058 [P] [US2] Écrire le test d'intégration de bout en bout de la génération dans `tests/integration/test_generation.py` : fixtures, graine fixée, réseau coupé, série complète puis deux refus motivés

**Checkpoint**: US1 et US2 fonctionnent indépendamment

---

## Phase 5: User Story 3 - Obtenir la liste de courses (Priority: P2)

**Goal**: transformer une série validée en liste de courses agrégée, mise à l'échelle et cochable
dans Home Assistant.

**Independent Test**: valider une série de 5 repas comportant deux recettes utilisant de l'ail et
vérifier que la liste produite ne contient qu'une seule ligne d'ail, avec la somme des quantités
mises à l'échelle.

### Tests for User Story 3

- [x] T059 [P] [US3] Écrire le test unitaire de conversion et d'agrégation dans `tests/unit/test_courses.py` : somme dans une même dimension via `Unite.expression_pint`, refus de sommer deux `Unite.dimension` différentes, lignes séparées pour les unités de dénombrement distinctes, priorité donnée à `LigneIngredient.grammes` quand il est présent (data-model.md §2, §4 et §11)
- [x] T060 [P] [US3] Écrire le test unitaire de mise à l'échelle dans `tests/unit/test_echelle.py` : division par `Recette.parts`, application de `SerieRepas.marge_restes`, arrondi au `IngredientCanonique.pas_achat`, et cas d'un seul convive (FR-030)
- [x] T061 [P] [US3] Écrire le test de contrat de publication dans `tests/contract/test_courses.py` : charge utile de `todo.add_item`, lecture préalable par `todo.get_items`, et rejeu de la publication après échec

### Implementation for User Story 3

- [x] T062 [US3] Implémenter l'agrégation dans `cook_mission/app/courses.py` : regroupement par `LigneCourses.ingredient_id` et `LigneCourses.unite`, conservation de `LigneCourses.quantite_brute` pour traçabilité, exclusion des lignes `LigneIngredient.facultatif = 1` du calcul tout en les signalant (data-model.md §11)
- [x] T063 [US3] Implémenter la mise à l'échelle et l'arrondi dans `cook_mission/app/courses.py`, en utilisant `IngredientCanonique.unite_achat` et `IngredientCanonique.pas_achat` (data-model.md §3)
- [x] T064 [US3] Implémenter `POST /api/series/{id}/valider` dans `cook_mission/app/web.py` : passage de `SerieRepas.etat` à `validee` et immuabilité ensuite, écriture de `HistoriqueRepas`, production des `LigneCourses`, puis publication (data-model.md §8 et §12)
- [x] T065 [US3] Implémenter la publication vers l'entité todo dans `cook_mission/app/courses.py` : lecture des éléments existants, ajout sans écrasement des éléments non cochés, passage de `LigneCourses.publiee` à 1 par ligne réussie (FR-032, research.md R6)
- [x] T066 [P] [US3] Implémenter `POST /api/series/{id}/courses/publier` et `GET /api/series/{id}/courses` dans `cook_mission/app/web.py`, la première rejouant une publication partiellement échouée, la seconde triant par `IngredientCanonique.rayon` puis libellé
- [x] T067 [P] [US3] Publier les événements `serie_validee` et `courses_publiees` dans `cook_mission/app/bus.py`
- [x] T068 [US3] Afficher la liste de courses produite dans l'écran Génération de `cook_mission/web/app.js`, avec l'état de publication de chaque ligne
- [x] T069 [P] [US3] Écrire le test d'intégration de validation dans `tests/integration/test_validation.py` : série validée, liste agrégée, et reprise après échec de publication simulé

**Checkpoint**: US1, US2 et US3 fonctionnent indépendamment

---

## Phase 6: User Story 4 - Régler les goûts et déclarer les convives (Priority: P3)

**Goal**: rendre les préférences individuelles modifiables et les faire porter sur la génération.

**Independent Test**: exclure un ingrédient pour une personne, générer en la déclarant présente puis
absente, et vérifier que les repas contenant cet ingrédient sont écartés puis admis.

### Tests for User Story 4

- [x] T070 [P] [US4] Écrire le test de contrat des réglages dans `tests/contract/test_api_reglages.py` : rejet d'un slug d'ingrédient inconnu, exclusion mutuelle des deux valeurs de `PreferenceConvive.sens` pour un même couple, et 422 si la somme des `Appareil.part_cible` actifs ne vaut pas 1 (data-model.md §6 et §7)

### Implementation for User Story 4

- [x] T071 [P] [US4] Implémenter les routes `GET /api/convives` et `PUT /api/convives/{slug}/preferences` dans `cook_mission/app/web.py`, en slugs canoniques, avec remplacement d'une préférence de sens contraire et `PreferenceConvive.origine = 'saisie'` (data-model.md §6)
- [x] T072 [P] [US4] Implémenter `GET /api/appareils` et `PUT /api/appareils` dans `cook_mission/app/web.py`, avec la vérification de somme des `Appareil.part_cible` à 0,01 près et l'exclusion des appareils `Appareil.actif = 0` (data-model.md §7)
- [x] T073 [P] [US4] Implémenter `GET /api/reglages` et `PUT /api/reglages` dans `cook_mission/app/web.py` : `marge_restes`, `fenetre_non_repetition_jours`, plafonds et leur seuil d'application, `todo_entity_id`, `cadence_par_source`
- [x] T074 [US4] Implémenter le diagnostic d'exclusions bloquantes dans `cook_mission/app/generateur.py` : nommer les exclusions responsables plutôt que de rendre une série vide (FR-015)
- [x] T075 [US4] Implémenter l'écran Préférences dans `cook_mission/web/app.js` : listes par convive avec autocomplétion sur le vocabulaire, parts cibles par appareil, réglages généraux
- [x] T076 [P] [US4] Créer `homeassistant/packages/cook-mission.yaml` : `input_number` de marge et de fenêtre synchronisés par `cook_mission/commande`, `input_text` de l'entité de courses, automatisation sur `cook_mission/evenement` notifiant Francis, tous les templates Jinja2 traitant `unknown` et `unavailable` (contracts/mqtt.md)
- [x] T077 [P] [US4] Créer `homeassistant/dashboard-cook-mission.yaml` : vue d'état, vue de la dernière série, vue des courses

**Checkpoint**: les quatre premières stories fonctionnent indépendamment

---

## Phase 7: User Story 5 - Entretenir le stock (Priority: P3)

**Goal**: faire décroître la charge manuelle par une boucle de consolidation groupée et un
préchauffage automatique.

**Independent Test**: vérifier qu'après consolidation d'un lot, les recettes correspondantes passent
à `resolue` et deviennent éligibles à la génération suivante.

### Tests for User Story 5

- [x] T078 [P] [US5] Écrire le test de contrat du lot dans `tests/contract/test_consolidation.py` : format d'export, regroupement des lignes identiques avec toutes leurs `ref`, application partielle d'un lot dont une entrée est invalide, et idempotence du rejeu (contracts/consolidation.md)

### Implementation for User Story 5

- [x] T079 [US5] Implémenter l'export de lot dans `cook_mission/app/consolidation.py` : `LotConsolidation` horodaté, regroupement des `LigneIngredient.texte_source` identiques, codes d'échec, et fourniture des slugs connus (data-model.md §14, FR-008)
- [x] T080 [US5] Implémenter le réimport dans `cook_mission/app/consolidation.py` : validation contre `contracts/vocabulaire.md`, application partielle avec rejets motivés, fusion des formulations sans écrasement, rejet d'une formulation déjà attribuée, `Recette.appareil_confiance = 1.0` pour un tag humain, et idempotence
- [x] T081 [US5] Implémenter l'écriture des entrées nouvelles dans `cook_mission/vocabulaire/` plutôt qu'en base, pour qu'elles soient commitables et survivent à une réinstallation (contracts/consolidation.md règle 3)
- [x] T082 [P] [US5] Implémenter les routes de consolidation dans `cook_mission/app/web.py` : export, liste des lots, téléchargement du fichier, import
- [x] T083 [US5] Implémenter le préchauffage de fond dans `cook_mission/app/main.py` : campagne lente entre deux usages, à cadence respectée, interrompue par toute action de l'utilisateur
- [x] T084 [US5] Implémenter le calcul de `seuil_non_repetition` et l'alerte dans `cook_mission/app/stockage.py` : seuil déduit du rythme d'usage observé, publication de `binary_sensor.cook_mission_alerte_stock` et de l'événement `alerte_stock` avant que la fenêtre ne commence à être relâchée (FR-035, SC-008)
- [x] T085 [P] [US5] Publier `sensor.cook_mission_consolidation`, `button.cook_mission_prechauffer` et `button.cook_mission_exporter_lot` dans `cook_mission/app/bus.py`
- [x] T086 [US5] Implémenter l'écran Consolidation dans `cook_mission/web/app.js` : compteur de lignes en attente, export, téléchargement, dépôt du fichier complété, compte rendu des rejets
- [x] T087 [P] [US5] Écrire le test d'intégration de consolidation dans `tests/integration/test_consolidation.py` : export, réimport, passage à `resolue`, puis rejeu sans doublon

**Checkpoint**: les cinq stories sont indépendamment fonctionnelles

---

## Phase 8: Polish & Cross-Cutting Concerns

- [x] T088 [P] Écrire le test de non-régression « aucun accès réseau pendant une génération » dans `tests/integration/test_hors_ligne.py`, en interdisant la résolution de noms dans le test (principe III, SC-009)
- [x] T089 [P] Vérifier l'absence de tout secret dans le dépôt par un test `tests/unit/test_pas_de_secret.py` qui échoue sur un motif de clé dans les fichiers versionnés
- [x] T090 [P] Mesurer le temps d'une génération de 7 repas sur stock de 250 recettes, cible sous 30 secondes, et consigner le relevé dans `docs/mesures.md`, releve date plutot que fige a une version (SC-001)
- [x] T091 [P] Mesurer l'empreinte mémoire de l'add-on au repos et pendant une campagne, cible sous 256 Mo, et consigner le relevé dans `docs/mesures.md` (plan.md, Constraints)
- [x] T092 [P] Compléter `cook_mission/CHANGELOG.md` pour la 0.1.0 : contenu fonctionnel livré, options à renseigner, prérequis MQTT et entité todo
- [x] T093 [P] Compléter `README.md` : installation, options, obtention de la clé Cookeo par renvoi vers `docs/api-cookeo-seb.md`, et rappel que la clé ne va pas dans le dépôt
- [ ] T094 **Demande l'instance de Francis.** Exécuter le quickstart complet de `specs/001-menus-semaine/quickstart.md`, V0 à V12, et consigner les résultats de V2b, V3 et V4, qui sont les verrous de conception
- [x] T095 Rédiger la fiche d'état de reprise dans `docs/etat-0.6.0.md` (versions livrées, points ouverts, où reprendre) et la verser au projet « Maison connectée », sur le modèle de `basket-live/etat-2026-11-20.md`

---

## Dependencies

```text
Phase 1 (Setup) ──> Phase 2 (Foundational) ──┬──> Phase 3 (US1) ──> Phase 4 (US2) ──> Phase 5 (US3)
                                             │                                   │
                                             ├──> Phase 6 (US4) ─────────────────┘
                                             └──> Phase 7 (US5)
                                                           └──> Phase 8 (Polish)
```

- **US1 ne dépend que du socle.** C'est le MVP : sans stock, rien d'autre n'a de sens.
- **US2 dépend de US1** par les données, pas par le code : le générateur a besoin d'un stock
  résolu. Sur fixtures, il se développe et se teste en parallèle de US1.
- **US3 dépend de US2** : la liste de courses part d'une série validée.
- **US4 est indépendante** de US2 et US3 au niveau du code, et n'influe sur la génération que par
  les données. Elle peut être développée en parallèle de US2.
- **US5 est indépendante** et peut être développée dès la fin du socle, puisque la file de
  consolidation se remplit dès US1.
- T011 bloque T012, T013 et T035. T015 bloque T016, T033 et T034. T029 bloque T030 et T031.
  T047 bloque T048, puis T049 et T050.

## Parallel Execution Examples

**Phase 2**: T017, T018, T019, T020, T022, T023 et T024 touchent des fichiers disjoints et partent
ensemble une fois T011 et T015 terminées.

**US1**: les quatre tâches de test T025 à T028 partent ensemble avant l'implémentation. Côté
implémentation, T030 et T031 sont parallèles dès que T029 est posée, et T038, T039, T040 et T042
sont parallèles entre elles.

**US2**: T043, T044, T045 et T046 ensemble. Puis T055, T056 et T058 en parallèle du travail sur
`generateur.py`.

**US3**: T059, T060 et T061 ensemble, puis T066, T067 et T069 en parallèle.

**Inter-stories**: une fois le socle livré, un développeur sur US1 et un autre sur US5 ne se
croisent pas, puisque US5 ne touche que `consolidation.py`, ses routes et son écran.

## Implementation Strategy

**MVP** = Phase 1, Phase 2 et Phase 3 (US1). À ce stade, Francis dispose d'un catalogue de recettes
consultable et filtrable, alimenté automatiquement, ce qui a déjà de la valeur sans générateur.

**Incrément 2** = Phase 4 (US2). La génération devient utilisable, les menus se composent, la liste
de courses reste à faire à la main.

**Incrément 3** = Phase 5 (US3). La boucle est complète, de la demande à la liste cochable.

**Incrément 4** = Phases 6 et 7, dans l'ordre que l'usage dictera. Si les refus sont fréquents, US4
passe devant ; si le stock résolu s'épuise, US5 passe devant.

**Verrous de conception**: V2b, V3 et V4 du quickstart sont à jouer à la fin de la Phase 3 et avant
d'engager la Phase 4. Un échec de V3, c'est-à-dire un taux de reconnaissance sous 85 %, renvoie à
`research.md` R3 et non à une correction de code.

## Task Count

| Phase | Tâches | Portée |
|---|---|---|
| 1. Setup | T001 à T008 (8) | squelette du dépôt |
| 2. Foundational | T009 à T024 (16) | socle bloquant |
| 3. US1 Amorçage | T025 à T042 (18) | MVP |
| 4. US2 Génération | T043 à T058 (16) | cœur fonctionnel |
| 5. US3 Courses | T059 à T069 (11) | rendu actionnable |
| 6. US4 Préférences | T070 à T077 (8) | réglages et partie HA |
| 7. US5 Entretien | T078 à T087 (10) | soutenabilité |
| 8. Polish | T088 à T095 (8) | vérification et traçabilité |
| **Total** | **95** | |
