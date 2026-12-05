# Cook Mission

Add-on Home Assistant qui compose des series de repas a partir d'un stock local de recettes
extraites de catalogues en ligne, sous contraintes de gouts par convive, de repartition sur les
appareils de cuisson, d'equilibre par categories et de non-repetition recente. La serie validee
alimente une liste de courses cochable de Home Assistant.

## Installation

`docs/initialisation.md` deroule la mise en route pas a pas, de l'installation a la premiere liste
de courses publiee, avec la verification de chaque etape. Le resume :

1. Ajouter ce depot comme depot d'add-ons dans la Boutique de Home Assistant, puis installer
   Cook Mission.
2. Renseigner `cookeo_apikey` dans les options. Sans elle, le catalogue Cookeo est inaccessible et
   l'add-on demarre quand meme : seuls les catalogues web repondent.
3. Demarrer, puis ouvrir la web UI depuis la barre laterale.
4. Depuis l'ecran Etat, lancer un amorcage. Comptez environ un quart d'heure pour 250 recettes :
   la cadence de 3 s par source est volontaire.
5. Facultatif : coller `homeassistant/packages/cook-mission.yaml` dans
   `/homeassistant/packages/`, et `homeassistant/dashboard-cook-mission.yaml` dans un tableau de
   bord en mode YAML.

Prerequis : Mosquitto en service avec l'integration MQTT configuree, et une liste de courses de
type `todo`. L'add-on n'en cree pas : il utilise celle qui existe.

## Usage

| Ecran | Ce qu'on y fait |
|---|---|
| Etat | compteurs du stock, amorcage, etat des sources |
| Stock | liste filtrable des recettes, fiche detaillee, ecart manuel |
| Generation | choix du nombre de repas et des convives, refus motive par repas, validation, liste de courses |
| Preferences | convives, gouts par convive, parts cibles des appareils, reglages generaux |
| Consolidation | categories de source a ranger, export d'un lot de lignes non comprises, reimport du lot traite |

La boucle de consolidation est le seul endroit ou une interpretation exterieure entre dans le
vocabulaire : l'add-on exporte un fichier, vous le traitez dans une session Claude, vous le
redeposez. Dans l'add-on installe, le vocabulaire vit sur `/data/vocabulaire`, hors de l'image :
les entrees ajoutees survivent aux mises a jour. Le dossier `cook_mission/vocabulaire/` du depot en
est la base, et une nouvelle version y verse ses ajouts sans ecraser les vôtres.

## Options

| Option | Role |
|---|---|
| `cookeo_apikey` | Cle d'acces au catalogue Cookeo. Voir `docs/api-cookeo-seb.md`. Jamais dans le depot. |
| `todo_entity_id` | Liste de courses cible. Defaut `todo.liste_dachats`, l'entite existante de l'instance. |
| `marge_restes` | Facteur applique aux quantites pour prevoir des restes. Entre 1,0 et 2,0. Defaut 1,0 : les restes ne sont pas geres. |
| `fenetre_non_repetition_jours` | Duree pendant laquelle une recette retenue n'est pas reproposee. |
| `fenetre_plancher_jours` | Plancher de cette fenetre, jamais relache. Defaut 7 jours. |
| `cadence_par_source` | Delai minimal entre deux requetes d'une meme source, en secondes. |
| `duree_confort_min` | Duree au dela de laquelle une recette recule dans l'ordre de preference. 0 desactive la penalite. |
| `log_level` | `debug`, `info`, `warning` ou `error`. |

La cle Cookeo ne figure jamais dans le depot, qui est public. Elle vit dans les options de l'add-on,
et dans la variable d'environnement `COOKEO_APIKEY` pour l'outillage de `tools/`.

## Mesures

`docs/mesures.md` tient les relevés : une generation de 7 repas sur 250 recettes prend 2 ms, et
l'add-on tient sous 80 Mo tout charge.

## Conception

Les documents de conception sont dans `specs/001-menus-semaine/` : specification, plan, modele de
donnees, contrats d'interface, guide de validation et liste de taches. Les principes du projet sont
dans `.specify/memory/constitution.md`.

## Developpement

```sh
pip install --user pytest pytest-timeout pytest-asyncio aiohttp aiomqtt aiosqlite \
    recipe-scrapers pint ruff
PYTHONDONTWRITEBYTECODE=1 PYTHONPYCACHEPREFIX=/tmp/cook-mission-pyc \
    python3 -m pytest -p no:cacheprovider tests
python3 -m ruff check cook_mission tests
```

La suite tourne sans reseau. Un test qui ouvre une connexion sortante est un defaut de conception.

`PYTHONPYCACHEPREFIX` deporte le bytecode hors du depot. Ce clone est dans OneDrive, et un fichier
que la synchronisation touche pendant un import rend un `PermissionError: Operation not permitted`
transitoire. Deplacer le clone hors de OneDrive, comme c'est fait pour `basket-live-addon`, reglerait
la cause plutot que le symptome.
