# API recettes Cookeo (SEB) — note de passation

Objectif : récupérer le catalogue officiel des recettes Cookeo FR (titre, ingrédients avec
quantités, étapes, nutrition) pour alimenter une appli de liste de courses. Backend = plateforme
Groupe SEB. Aucune authentification de compte requise pour la lecture : une clé d'app et les
en-têtes d'app suffisent (établi via le projet `Chreece/HA-Cook4me`, qui l'a prouvé en processus
autonome sans jeton de login).

## Accès

- Hôte : `https://sebplatform.api.groupe-seb.com`
- En-têtes sur **tous** les appels (le `Content-Type` est obligatoire même en GET, sinon 415) :
  - `ApiKey: <valeur dans COOKEO_APIKEY, jamais en dur dans le dépôt>`
  - `Gseb-App-Version: 36.0.0-RC3`
  - `Accept: application/json`
  - `Content-Type: application/json`
- Marché FR : `market=GS_FR`, `lang=fr`, groupe appareil Cookeo `APPLIANCE_GROUP_15`.

Nuance : la clé utilisée est la clé de secours générique de HA-Cook4me, pas une clé officielle
pérenne. Elle fonctionnait au 2026-12-04 selon la note d'origine ; non vérifiée depuis. Elle n'est
pas reproduite ici : ce dépôt est public, et la règle du projet interdit tout secret dans le dépôt.
Elle vit dans l'option `cookeo_apikey` de l'add-on et dans la variable `COOKEO_APIKEY` pour le
script. Un `403 "Access is forbidden"` signifie qu'elle a été
révoquée : il faudra en réextraire une de l'app (interception du trafic ou `assets/domain.json`
de l'APK, domaine `PRO_COO` ou `PRO_KRU`). Prévoir une surcharge par variable d'environnement.

## 1. Lister les recettes — endpoint de recherche

`POST /common-api/v4/search/recipes`

Query : `lang=fr&market=GS_FR&page=0&size=20&q=&myUniverse=false&myOwnRecipe=false&withAutomaticSpellcheck=true`

Corps JSON :
```json
{"fieldFilters":[
  {"field":"lang.key","values":["fr"]},
  {"field":"market.key","values":["GS_FR"]},
  {"field":"applianceGroups.reference.key","values":["APPLIANCE_GROUP_15"]},
  {"field":"topRecipe.type.key","values":["BRAND"]}
]}
```

Réponse : `page.totalElements` (~3157), `page.totalPages` (~158), et `content[]` où chaque ligne
ne porte que `identifier.functionalId` et `groupSize`. C'est une réponse **légère** : ni titre ni
ingrédients. Il faut un second appel par recette. Paginer sur `page` de 0 à `totalPages-1`.

Piste d'optimisation non vérifiée : le paramètre `groupBy` (laissé vide ici) pourrait collapser
les variantes côté serveur et réduire le nombre d'appels. À tester.

## 2. Fiche complète — endpoint détail

`GET /common-api/v3/recipes/PRO/{functionalId}/?format=mobile`

(le `functionalId` vient du `content[]` de la recherche). Champs utiles :

- `title`, `yield.quantity` (nombre de personnes), `durations.totalTime` (min)
- `groupingId.functionalId` : **clé de déduplication**. Une recette existe en variantes 2/4/6
  personnes qui partagent le même `groupingId` ; en dédupliquer pour un catalogue logique.
- `courses[].name` (Plat, Entrée, Dessert), `resourceMedias[].media.original` (photo, isCover)
- `instructions[]` et `steps[]` (étapes, avec programme/durée Cookeo par groupe d'appareil)
- `nutrition` (optionnel) si besoin un jour.
- `ingredients[]` : le cœur pour la liste de courses. Chaque entrée :
  - `food.key` (ex. `M_FOOD_171`) : identifiant stable, idéal pour agréger entre recettes
  - `food.name` (ex. `Endive`) : libellé canonique
  - `quantity` (nombre) et `unit.abbreviation` (`cl`, `g`, `càc`... peut être absent)
  - `weight.quantity` : **poids normalisé en grammes**, uniforme, additionnable
  - `applicationDescription` : texte d'affichage (« 1 kg Endives émincées et lavées »)

Les quantités sont donc structurées, pas du texte libre. Pour une liste de courses : agréger par
`food.key`, sommer les `weight.quantity` en grammes.

## 3. Images et binaires

- Images : `https://sebplatform.api.groupe-seb.com/statics/{size}/{uuid}` (size : `original`,
  `thumb`, `medium`), publiques sans auth. Les uuid sont dans `resourceMedias`.
- Binaire `.cok` (recette pour l'appareil) : `https://sebplatform.api.groupe-seb.com/statics/original/{uuid}.cok`,
  public mais inutile pour une liste de courses.

## Script de référence

`cookeo_catalog.py` (stdlib Python seule, reprenable via cache) : commandes `ids`, `fetch`,
`build`, `courses`, `normalize`. Sert de base ou de spécification exécutable.

## Statut de vérification

Vérifié le 2026-12-04 depuis le Mac : l'endpoint de recherche répond et annonce 3157 recettes, soit
le chiffre de la note d'origine. La clé de l'application est valide à cette date.

**Filtrage Cloudflare, à connaître avant de débugger un 403.** La plateforme est derrière
Cloudflare, qui refuse par un `403` avec `error_code 1010` (« blocked access based on your browser's
signature ») toute requête portant la signature par défaut d'une bibliothèque, `Python-urllib/3.9`
comprise. Un en-tête `User-Agent` identifiant l'outil suffit à passer, sans imiter l'application
mobile. Le script envoie
`CookMission/0.1.0 (+https://github.com/FPoezevara/cook-mission)`.

Un `403` sans `error_code 1010`, portant `Access is forbidden`, signifie en revanche que la clé a
bien été révoquée.

## Précautions

- Pause de politesse entre appels (0,3 à 0,5 s) ; ~3157 appels détail pour le catalogue complet.
- Mettre en cache les fiches brutes pour rendre les reprises gratuites.
- Projet non officiel, non affilié au Groupe SEB, usage personnel. L'API peut changer sans préavis.
