# Cook Mission

Add-on Home Assistant qui compose des series de repas a partir d'un stock local de recettes
extraites de catalogues en ligne, sous contraintes de gouts par convive, de repartition sur les
appareils de cuisson, d'equilibre par categories et de non-repetition recente. La serie validee
alimente une liste de courses cochable de Home Assistant.

## Installation

1. Ajouter ce depot comme depot d'add-ons dans la Boutique de Home Assistant.
2. Installer Cook Mission, renseigner les options, demarrer, puis ouvrir la web UI.

Mosquitto doit etre en service et l'integration MQTT configuree. Une liste de courses de type
`todo` doit exister.

## Options

| Option | Role |
|---|---|
| `cookeo_apikey` | Cle d'acces au catalogue Cookeo. Voir `docs/api-cookeo-seb.md`. Jamais dans le depot. |
| `todo_entity_id` | Liste de courses cible. Defaut `todo.liste_dachats`, l'entite existante de l'instance. |
| `marge_restes` | Facteur applique aux quantites pour prevoir des restes. Entre 1,0 et 2,0. |
| `fenetre_non_repetition_jours` | Duree pendant laquelle une recette retenue n'est pas reproposee. |
| `cadence_par_source` | Delai minimal entre deux requetes d'une meme source, en secondes. |
| `log_level` | `debug`, `info`, `warning` ou `error`. |

La cle Cookeo ne figure jamais dans le depot, qui est public. Elle vit dans les options de l'add-on,
et dans la variable d'environnement `COOKEO_APIKEY` pour l'outillage de `tools/`.

## Conception

Les documents de conception sont dans `specs/001-menus-semaine/` : specification, plan, modele de
donnees, contrats d'interface, guide de validation et liste de taches. Les principes du projet sont
dans `.specify/memory/constitution.md`.

## Developpement

```sh
pip install --user pytest pytest-timeout aiohttp aiomqtt aiosqlite recipe-scrapers pint
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider tests
```

La suite tourne sans reseau. Un test qui ouvre une connexion sortante est un defaut de conception.
