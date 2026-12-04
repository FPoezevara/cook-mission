# Quickstart: validation de bout en bout

**Feature**: `specs/001-menus-semaine` | **Date**: 2026-12-04

Mode opératoire de validation, à exécuter par Francis. Chaque scénario indique où il s'exécute, ce
qu'on attend, et l'exigence ou le critère de succès qu'il couvre. Les scénarios V2 à V5 lèvent les
incertitudes laissées ouvertes par `research.md` : ils passent avant tout développement de la
génération.

## Prérequis

- Add-on installé depuis le dépôt `FPoezevara/cook-mission` ajouté comme dépôt d'add-ons dans la
  Boutique, puis mis à jour par le menu ⋮, « Rechercher des mises à jour ».
- Mosquitto en service, intégration MQTT configurée.
- Une liste de courses existante, par exemple `todo.courses`, et son `entity_id` renseigné dans les
  options de l'add-on ou dans `input_text.cook_mission_liste_courses`.
- `config.yaml` de l'add-on avec `ingress: true`, `homeassistant_api: true`, et le mappage MQTT.
- Package de référence copié dans `/homeassistant/packages/cook-mission.yaml`, puis
  `ha core check && ha core restart`.

## V0. Suite de tests, hors instance

Dans le shell du Mac (VM Linux), depuis le clone du dépôt :

```sh
pip install --user pytest pytest-timeout aiohttp aiomqtt aiosqlite recipe-scrapers pint
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider tests
```

**Attendu**: suite verte, aucun accès réseau. Un test qui ouvre une connexion sortante est un défaut
de conception, pas un test fragile : la suite doit tourner avec le réseau coupé.

## V1. L'add-on démarre et l'ingress répond

Démarrer l'add-on, ouvrir « Open Web UI ».

**Attendu**: l'écran d'état s'affiche avec un stock à zéro. Le journal de l'add-on ne contient aucune
erreur de chargement de vocabulaire. Si un fichier de `vocabulaire/` est invalide, le démarrage
échoue avec le chemin exact du défaut : c'est le comportement voulu
(`contracts/vocabulaire.md`).

**Couvre**: chargement et validation du vocabulaire, principe V (ingress).

## V2. Accessibilité des sources depuis le Beelink

Depuis l'add-on, lancer un import ponctuel d'une URL de chaque source :
`POST /api/import` avec une URL Marmiton, puis 750g, CuisineAZ, journaldesfemmes, recette.plus.

**Attendu**: pour chaque source, soit la recette est récupérée, soit l'échec est explicite dans le
journal avec le code HTTP. C'est le test qui tranche la question laissée ouverte en `research.md`
R11 : les mandataires des environnements de développement ne disent rien de ce que voit l'instance.

**Décision à prendre à l'issue**: si Marmiton refuse, la source est désactivée dans les réglages et
le volume vient des quatre autres, conformément au repli arrêté pendant le cadrage. Aucun
contournement n'est tenté (principe IV).

## V2b. Clé et moisson du catalogue Cookeo

Depuis le shell du Mac ou de l'hôte, avec la clé en variable d'environnement :

```sh
export COOKEO_APIKEY='...'
python3 tools/cookeo_catalog.py ids          # doit annoncer ~3157 recettes sur ~158 pages
python3 tools/cookeo_catalog.py fetch 20     # 20 fiches, pour juger avant la moisson complète
python3 tools/cookeo_catalog.py build
python3 tools/cookeo_catalog.py foods        # dictionnaire food.key, amorce du vocabulaire
```

**Attendu**: `ids` annonce un total du même ordre que les 3157 de la note de passation. Chaque fiche
téléchargée porte `yield.quantity` non nul, des ingrédients avec `food.key` et `weight.quantity`, et
des étapes. `foods` produit un dictionnaire d'aliments exploitable comme amorce de
`vocabulaire/ingredients.json`.

**Signaux d'échec à reconnaître**, par ordre de probabilité :

- `403` avec `error_code 1010` dans le corps : filtrage Cloudflare sur la signature du client, pas
  un problème de clé. Le script envoie un `User-Agent` identifiant l'add-on, ce qui suffit ; si la
  règle se durcit, le corps de la réponse le dira.
- `403` avec `Access is forbidden` et sans `error_code 1010` : la clé a été révoquée. Il faut en
  réextraire une, selon `docs/api-cookeo-seb.md`.
- `415` : le `Content-Type: application/json` manque, y compris sur un GET.

Constaté le 04/12/2026, moisson complète effectuée : 3157 annoncées, 2900 identifiants collectés,
2211 fiches, 877 recettes distinctes dont 491 plats, 499 aliments. Détail et conséquences en
`research.md` R13. Un écart de ce type entre le total annoncé et le nombre de fiches obtenues est
normal : 24 % des identifiants de recherche ne sont pas résolubles.

**Couvre**: `research.md` R2, qui n'a pas pu être vérifié de première main, FR-001, FR-006, et
l'amorçage du vocabulaire dont dépend le seuil de V3.

## V3. Taux de reconnaissance de l'analyseur d'ingrédients

Importer vingt recettes réparties sur les sources accessibles, puis
`GET /api/etat` et `GET /api/consolidation/export`.

**Attendu**: au moins 85 % des lignes d'ingrédients rattachées à un ingrédient canonique et à une
unité, en partant du vocabulaire initial du dépôt.

**Seuil de décision**: sous 85 %, la table d'unités ou le patron d'analyse est revu avant d'aller
plus loin. C'est ce taux qui détermine la charge de la boucle manuelle, donc la viabilité du
dispositif arrêté en `research.md` R10.

**Couvre**: R3, FR-002, SC-008.

## V4. Fiabilité du tag appareil

Sur les mêmes vingt recettes, comparer `Recette.appareil` à un étiquetage fait à la main.

**Attendu**: aucun faux positif sur `cookeo` ni sur `airfryer` ; les recettes sans indice restent à
NULL et partent en consolidation, plutôt que d'être classées par défaut.

**Couvre**: R5, FR-006, et indirectement SC-003, puisqu'un tag faux fausse les quotas sans que ça se
voie.

## V5. Amorçage

Depuis la web UI, lancer une campagne d'amorçage de 250 recettes, puis suivre
`GET /api/campagnes/{id}` et `sensor.cook_mission_campagne`.

**Attendu**: campagne terminée sans désactivation de source, au moins 200 recettes à l'état
`resolue` (SC-002). La cadence observée dans le journal ne descend pas sous 3 secondes entre deux
requêtes d'une même source. La charge CPU de l'hôte reste compatible avec la domotique : aucun
retard perceptible sur une commande Zigbee pendant la campagne.

Vérifier aussi le routage : aucune recette taguée `cookeo` et provenant d'un catalogue généraliste
ne doit compter dans l'objectif de la campagne, et toutes doivent porter `appareil_secondaire = 1`
(`GET /api/recettes?appareil=cookeo`). Désactiver ensuite la source Cookeo et relancer une petite
campagne : l'objectif de l'appareil doit être reporté sur les sources généralistes, et l'état de la
campagne doit le signaler.

**Couvre**: US1, FR-001, FR-007, FR-010, FR-010b, FR-010c, SC-002, et la contrainte CPU du plan.

## V6. Génération

```text
POST /api/series  { "nb_repas": 7, "convives": ["francis", "ilona", "elisa", "renaud"] }
```

**Attendu**: série `proposee` en moins de 30 secondes (SC-001). La répartition par appareil atteint
la cible à un repas près (SC-003). Deux repas consécutifs ne partagent pas le même appareil
(FR-018). Le bloc `equilibre` indique au moins 2 poissons et 1 repas sans viande ni poisson.
`relachements` est vide, ou nomme précisément ce qui a été relâché (FR-021).

Relancer avec la même `graine` : la série doit être identique. C'est ce qui rend le générateur
testable.

**Couvre**: US2, FR-016 à FR-022, SC-001, SC-003.

## V7. Génération réseau coupé

Désactiver toutes les sources dans les réglages, ou couper l'accès sortant de l'hôte, puis relancer
une génération.

**Attendu**: la génération aboutit normalement (SC-009, FR-005). Aucune entrée de journal relative à
une requête sortante pendant la génération.

**Couvre**: principe III, le point le plus structurant du plan.

## V8. Refus motivé

Refuser le repas de rang 3 avec `{ "motif": "ingredient", "ingredient_id": "<un ingrédient de ce repas>", "convive_slug": "elisa" }`.

**Attendu**: un remplaçant au même rang, sans cet ingrédient, respectant les mêmes contraintes, et
une `preference_proposee` dans la réponse. Vérifier ensuite que la préférence n'est **pas**
enregistrée tant que `POST /api/series/{id}/preferences/confirmer` n'a pas été appelé (FR-026).

**Couvre**: US2 scénario 2, FR-024 à FR-026.

## V9. Validation et liste de courses

Valider la série, puis ouvrir la liste `todo.courses` dans l'app HA.

**Attendu**: une ligne par ingrédient canonique et par unité, jamais deux lignes pour le même
ingrédient dans la même unité (SC-005). Les quantités correspondent au nombre de convives déclarés,
majorées de la marge de restes, arrondies au `pas_achat`. Les éléments déjà présents dans la liste
et non cochés sont intacts (FR-032).

Vérifier aussi le cas d'échec : arrêter brièvement le Core pendant la validation. La série doit
rester `validee` avec des lignes `publiee = 0`, et
`POST /api/series/{id}/courses/publier` doit rattraper la publication.

**Couvre**: US3, FR-028 à FR-032, SC-005.

## V10. Non-répétition

Valider trois séries de 7 repas à quelques minutes d'intervalle.

**Attendu**: aucune recette commune aux trois séries (FR-020). Sur un stock de 200 recettes et
21 repas, aucun relâchement ne doit être déclaré. Pour vérifier le relâchement lui-même, réduire
temporairement la fenêtre à 180 jours dans les réglages et observer que `relachements` le nomme
(FR-021, SC-004).

## V11. Consolidation

`POST /api/consolidation/export`, télécharger le lot, le traiter dans une session Claude, réimporter.

**Attendu**: les lignes identiques présentes dans plusieurs recettes apparaissent regroupées avec
toutes leurs `ref` (FR-008). Après réimport, les recettes concernées passent à `resolue` et le
compteur `sensor.cook_mission_consolidation` baisse. Rejouer le même fichier ne crée aucun doublon
(idempotence, `contracts/consolidation.md` règle 6). Les nouvelles entrées apparaissent dans
`cook_mission/vocabulaire/`, prêtes à être commitées.

**Couvre**: US5, FR-008, FR-009.

## V12. Entités et alerte de stock

Dans les outils de développement de HA, vérifier la présence des sept entités de
`contracts/mqtt.md` sous un appareil unique « Cook Mission », puis arrêter l'add-on.

**Attendu**: toutes les entités passent à `unavailable`, et non à une valeur figée. Baisser ensuite
le seuil dans les réglages pour forcer `binary_sensor.cook_mission_alerte_stock` à `ON` et vérifier
que la notification de FR-035 arrive sur le téléphone de Francis.

**Couvre**: principe V, FR-035.

## Ordre d'exécution conseillé

V0, V1, puis V2, V2b, V3 et V4, qui lèvent les incertitudes de conception, puis V5, puis V6 à V12. Un échec en
V3 ou V4 renvoie au plan, pas à l'implémentation : ces deux scénarios mesurent des hypothèses dont
dépend l'architecture retenue.
