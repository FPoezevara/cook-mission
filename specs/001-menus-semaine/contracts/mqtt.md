# Contract: Découverte et entités MQTT

**Feature**: `specs/001-menus-semaine` | **Date**: 2026-12-04

Publication par découverte MQTT sur le broker Mosquitto de l'instance, sur le patron de Basket Live.
Préfixe de découverte `homeassistant`, préfixe d'état `cook_mission`.

## Disponibilité

Sujet `cook_mission/disponibilite`, charges `online` et `offline`, `retain: true`, testament MQTT à
`offline`. Toutes les entités déclarent ce sujet en `availability_topic`, ce qui les rend
`unavailable` quand l'add-on est arrêté, plutôt que figées sur une valeur périmée.

## Entités

| Entité | Type | État | Attributs |
|---|---|---|---|
| `sensor.cook_mission_stock` | sensor | nombre de recettes `resolue` | `brutes`, `en_consolidation`, `ecartees`, `par_appareil`, `seuil_non_repetition` |
| `sensor.cook_mission_serie` | sensor | `aucune`, `en_cours`, `proposee`, `validee` | `id`, `nb_repas_demande`, `convives`, `repas` (liste de titres avec appareil), `relachements`, `repartition`, `equilibre` |
| `sensor.cook_mission_campagne` | sensor | `aucune`, `en_cours`, `terminee`, `interrompue`, `echouee` | `type`, `cible`, `recuperees`, `resolues`, `sources`, `demarree_le` |
| `sensor.cook_mission_consolidation` | sensor | nombre de lignes en attente | `dernier_lot`, `dernier_lot_le`, `lignes_par_source` |
| `binary_sensor.cook_mission_alerte_stock` | binary_sensor | `ON` sous le seuil | `resolues`, `seuil_non_repetition`, `jours_avant_relachement` |
| `button.cook_mission_prechauffer` | button | - | déclenche une campagne de préchauffage |
| `button.cook_mission_exporter_lot` | button | - | déclenche un export de consolidation |

Sujets d'état : `cook_mission/<objet>/etat` pour la valeur, `cook_mission/<objet>/attributs` pour le
JSON d'attributs, les deux en `retain: true`. Sujets de configuration de découverte :
`homeassistant/<composant>/cook_mission/<objet>/config`, également en `retain: true`.

Chaque entité déclare `unique_id` préfixé `cook_mission_` et un `device` commun
(`identifiers: ["cook_mission"]`, `name: "Cook Mission"`, `manufacturer: "FPoezevara"`,
`sw_version` = version de l'add-on), de sorte que tout se regroupe sous un seul appareil HA.

## Commandes

Sujet unique `cook_mission/commande`, charge JSON.

```json
{ "action": "prechauffer", "cible": 50 }
{ "action": "exporter_lot" }
{ "action": "generer", "nb_repas": 7, "convives": ["francis", "ilona"] }
{ "action": "publier_courses", "serie_id": "01JF..." }
```

Une action inconnue est journalisée et ignorée, sans effet de bord. Les actions `generer` et
`prechauffer` sont rejetées si une série ou une campagne est déjà en cours, et le refus est publié
sur `cook_mission/evenement`.

## Événements

Sujet `cook_mission/evenement`, charge JSON, sans `retain`. Types : `serie_proposee`,
`serie_validee`, `courses_publiees`, `campagne_terminee`, `source_desactivee`,
`alerte_stock`, `commande_refusee`. Chaque événement porte `horodatage` et les champs utiles à une
automatisation HA, ce qui permet de notifier sans templater sur des attributs de capteur.

## Côté Home Assistant

Le package de référence (`homeassistant/packages/cook-mission.yaml`) contient :

- une automatisation sur `cook_mission/evenement` qui notifie Francis quand une série est proposée
  et quand une alerte de stock se lève ;
- les `input_number` de réglage exposés dans HA pour la marge de restes et la fenêtre de
  non-répétition, synchronisés vers l'add-on par `cook_mission/commande` ;
- un `input_text` portant l'`entity_id` de la liste de courses cible.

Tout template Jinja2 du package traite `unknown` et `unavailable` explicitement, par exemple
`{{ states('sensor.cook_mission_stock') | int(0) }}` et un test
`{{ states('sensor.cook_mission_serie') not in ['unknown', 'unavailable'] }}` avant de lire un
attribut.
