# Contract: API HTTP de la web UI

**Feature**: `specs/001-menus-semaine` | **Date**: 2026-12-04

Servie par l'add-on en ingress. L'authentification est assurée par Home Assistant en amont : l'API
ne gère aucun jeton. Le chemin de base est fourni par l'en-tête `X-Ingress-Path` ; toute URL
construite côté client la préfixe.

Toutes les réponses sont en `application/json; charset=utf-8`. Les routes marquées **hors ligne**
n'émettent aucune requête réseau sortante (principe III).

## Format d'erreur

```json
{ "erreur": "stock_insuffisant", "message": "14 repas demandés, 9 recettes éligibles", "details": { "eligibles": 9 } }
```

Codes HTTP : `400` requête invalide, `404` ressource absente, `409` conflit d'état (campagne ou
série déjà en cours), `422` contrainte métier bloquante, `503` source indisponible.

## État général

`GET /api/etat` **hors ligne**

```json
{
  "stock": { "resolues": 243, "brutes": 0, "en_consolidation": 31, "ecartees": 7,
             "eligibles": 198, "par_type_plat": { "plat": 191, "entree": 28, "dessert": 17,
                                                  "accompagnement": 7, "inconnu": 0 } },
  "stock_par_appareil": { "cookeo": 88, "airfryer": 54, "four": 61, "poele": 40 },
  "seuil_non_repetition": 180,
  "alerte_stock": false,
  "campagne_en_cours": null,
  "serie_en_cours": null,
  "lignes_en_attente": 46,
  "sources": [ { "slug": "marmiton", "appareil_dedie": null, "active": true,
                 "echecs_consecutifs": 0, "dernier_motif": null } ],
  "reglages": { "fenetre_non_repetition_jours": 28, "marge_restes": 1.25,
                "types_plat_eligibles": ["plat", "accompagnement"] }
}
```

`seuil_non_repetition` est le nombre de recettes résolues en dessous duquel la fenêtre de 4 semaines
ne peut plus être tenue sur le rythme d'usage observé. `alerte_stock` à `true` déclenche FR-035.

## Campagnes réseau

- `POST /api/campagnes` → `202`. Corps : `{ "type": "amorcage" | "prechauffage", "cible": 250, "sources": ["marmiton", "750g"] }`. `sources` optionnel, toutes les sources actives par défaut. `409` si une campagne tourne déjà.
- `GET /api/campagnes/{id}` → état, compteurs, `echecs_consecutifs` par source. Les compteurs
  portent le rapport complet, conservé après la clôture : `recuperees`, `resolues`,
  `en_consolidation`, `ecartees`, `secondaires` (FR-010c), `doublons`, `mises_a_jour`, `echecs`,
  `par_appareil`, `par_source` et `reports`. Tant que la campagne tourne, la réponse porte en
  plus son `plan` : `par_appareil`, `dediees`, `generalistes`, `reports`.
  Une campagne ne décompte son objectif que sur une recette qui fait croître le stock : une
  recette déjà connue, une variante d'un groupe déjà enregistré et une recette secondaire sont
  conservées sans compter.
- `DELETE /api/campagnes/{id}` → `200`, interrompt proprement ; les recettes déjà récupérées sont conservées.
**Routage des campagnes**: une campagne d'amorçage ou de préchauffage répartit son objectif par
appareil, selon les `part_cible` des appareils actifs, puis interroge pour chaque appareil sa source
dédiée si elle existe, sinon les sources généralistes. Aujourd'hui seul `cookeo` a une source
dédiée. Une recette rapportée par une source généraliste et taguée pour un appareil à source dédiée
est enregistrée avec `appareil_secondaire = 1` et ne décompte pas l'objectif. Si la source dédiée
est désactivée par son coupe-circuit, l'objectif de son appareil est reporté sur les sources
généralistes pour la campagne en cours, et l'état de la campagne le signale.

- `POST /api/import` → `200` ou `202`. Corps : `{ "url": "https://..." }` ou `{ "cookeo_uuid": "..." }`. Import ponctuel d'une recette, y compris pour la source Cookeo (variante A de research.md R2).

## Stock

- `GET /api/recettes` **hors ligne**. Paramètres : `etat`, `appareil`, `proteine`, `type_plat`, `eligible` (booléen), `q`, `limit` (défaut 50, max 200), `offset`. Renvoie `{ "total": n, "recettes": [...] }`.
- `GET /api/recettes/{id}` **hors ligne**. Recette complète, lignes d'ingrédients avec leur interprétation, et pour chaque ligne non rattachée le `texte_source`.
- `POST /api/recettes/{id}/ecarter` **hors ligne**. Corps : `{ "motif": "..." }`. Passe la recette en `ecartee`.

## Réglages

- `PUT /api/convives/{slug}` **hors ligne**. Corps : `{ "libelle": "Ilona", "actif": true, "person_entity": "person.ilona" }`. Crée ou met à jour un convive. Hors contrat d'origine, mais déclarer le foyer l'exige : les préférences portent sur des convives qu'il faut bien pouvoir créer.
- `GET /api/ingredients?q=…&limit=…` **hors ligne**. Autocomplétion du vocabulaire, sur le libellé comme sur les formulations, pour que l'écran des préférences n'échange que des slugs canoniques (invariant 3).
- `GET /api/convives` et `PUT /api/convives/{slug}/preferences` **hors ligne**. Corps du PUT : `{ "aime": ["ail", "citron"], "exclut": ["coriandre"] }`, en slugs d'ingrédients canoniques. Un slug inconnu renvoie `400` avec la liste des slugs rejetés.
- `GET /api/appareils` et `PUT /api/appareils` **hors ligne**. Corps : `[ { "slug": "cookeo", "part_cible": 0.4, "actif": true }, ... ]`. `422` si la somme des `part_cible` des appareils actifs ne vaut pas 1 à 0,01 près.
- `GET /api/reglages` et `PUT /api/reglages` **hors ligne**. Les options de `config.yaml` servent de valeur initiale, et la base ne porte que les réglages explicitement modifiés : une option jamais touchée dans l'interface continue de suivre la configuration de l'add-on. `GET` rend en plus les bornes de chaque réglage. Champs : `marge_restes` (1,0 à 2,0), `fenetre_non_repetition_jours` (0 à 180), `plafonds` (`poissons_min`, `sans_viande_min`, `frits_max`, `seuil_application`), `types_plat_eligibles` (sous-ensemble non vide de plat, entree, dessert, accompagnement), `todo_entity_id`, `cadence_par_source`.

## Génération

`POST /api/series` → `202 Accepted` **hors ligne**

```json
{ "nb_repas": 7, "convives": ["francis", "ilona", "elisa", "renaud"], "marge_restes": 1.25, "graine": null }
```

Réponse : `{ "id": "01JF...", "etat": "en_cours" }`. `409` si une série est déjà `en_cours`.
`graine` à `null` est tirée au sort et renvoyée dans la série, ce qui permet de rejouer exactement
la même génération.

`GET /api/series/{id}` **hors ligne**

```json
{
  "id": "01JF...",
  "etat": "proposee",
  "nb_repas_demande": 7,
  "convives": ["francis", "ilona"],
  "graine": 849213,
  "marge_restes": 1.25,
  "relachements": [
    { "contrainte": "fenetre_non_repetition", "de": 28, "a": 14, "motif": "stock_insuffisant" }
  ],
  "equilibre": { "poissons": 2, "sans_viande": 1, "frits": 1, "respecte": true },
  "repartition": { "cookeo": 3, "airfryer": 2, "four": 1, "poele": 1 },
  "repas": [
    { "rang": 1, "etat": "retenu", "recette": { "id": "a1b2", "titre": "...", "appareil": "cookeo", "proteine": "volaille", "duree_min": 25 } }
  ]
}
```

`relachements` est vide quand aucune contrainte n'a été relâchée. L'ordre de relâchement est stable
et contractuel : `fenetre_non_repetition`, puis `plafonds_equilibre`, puis `quotas_appareil`. Les
exclusions de convives ne sont jamais relâchées.

`POST /api/series/{id}/repas/{rang}/refus` **hors ligne**

```json
{ "motif": "ingredient", "ingredient_id": "coriandre", "convive_slug": "elisa" }
```

Réponse : le nouveau `RepasPropose` du même rang, plus
`{ "preference_proposee": { "convive_slug": "elisa", "ingredient_id": "coriandre", "sens": "exclut" } }`
quand le motif est un ingrédient. La préférence n'est pas enregistrée par cet appel.

`POST /api/series/{id}/preferences/confirmer` **hors ligne**. Corps :
`{ "convive_slug": "elisa", "ingredient_id": "coriandre", "sens": "exclut" }`. Seul appel qui écrit
une préférence d'origine `refus_motive` (FR-026).

`POST /api/series/{id}/valider` **hors ligne pour le calcul, un appel au Core pour la publication**.
Fige la série, écrit l'historique et produit les lignes de courses, puis les pousse vers l'entité
`todo`. Réponse : `{ "etat": "validee", "courses": [...], "publiees": 23, "echecs": [] }`. Si
l'écriture dans le Core échoue, la série reste `validee` et les lignes restent `publiee = 0` ; un
`POST /api/series/{id}/courses/publier` rejoue la publication.

`GET /api/series/{id}/courses` **hors ligne**. Lignes triées par `rayon` puis `libelle`.

## Consolidation

- `POST /api/consolidation/export` **hors ligne** → `{ "id": "lot-20261204-0912", "nb_lignes": 46, "url": "/api/consolidation/lots/lot-20261204-0912/fichier" }`.
- `GET /api/consolidation/lots` **hors ligne** → historique des lots.
- `GET /api/consolidation/lots/{id}/fichier` **hors ligne** → le JSON décrit dans `consolidation.md`.
- `POST /api/consolidation/lots/{id}/import` **hors ligne**. Corps : le JSON complété. Réponse : `{ "lignes_rattachees": 44, "ingredients_crees": 12, "recettes_resolues": 9, "rejets": [...] }`. Les rejets nomment la ligne et la raison, et ne bloquent pas le reste du lot.

## Invariants du contrat

1. Aucune route de génération, de validation ou de réglage n'émet de requête sortante.
2. Une seule campagne et une seule série peuvent être `en_cours` : le `409` est le comportement
   attendu, pas une erreur à contourner côté client.
3. Les identifiants d'ingrédients échangés sont toujours des slugs canoniques, jamais du texte
   libre.
