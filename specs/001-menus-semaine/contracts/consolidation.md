# Contract: Lot de consolidation

**Feature**: `specs/001-menus-semaine` | **Date**: 2026-12-04

Format d'échange entre l'add-on et une session Claude, pour l'interprétation des lignes que
l'analyseur par règles n'a pas résolues. Aucun appel LLM n'intervient dans l'add-on : le lot sort en
fichier, Francis le traite, puis le réimporte.

## Export

`GET /api/consolidation/lots/{id}/fichier`

```json
{
  "lot": "lot-20261204-0912",
  "exporte_le": "2026-12-04T09:12:33Z",
  "vocabulaire_version": 1,
  "ingredients_connus": ["ail", "blanc_de_poulet", "carotte", "..."],
  "unites_connues": ["gramme", "cuillere_a_soupe", "gousse", "..."],
  "lignes": [
    {
      "ref": "a1b2:3",
      "texte_source": "1 beau bouquet de coriandre fraîche ciselée",
      "source_slug": "marmiton",
      "recette_titre": "Poulet au citron confit",
      "echec": "unite_inconnue"
    }
  ],
  "tags_manquants": [
    {
      "recette_id": "c3d4",
      "titre": "Gratin de courgettes",
      "etapes_extrait": ["Préchauffer à 200 °C", "..."],
      "manque": ["appareil"]
    }
  ]
}
```

`ref` vaut `<recette_id>:<rang de la ligne>`. `echec` prend `unite_inconnue`,
`ingredient_inconnu`, `quantite_illisible` ou `structure_non_reconnue`, ce qui indique où regarder
sans présumer de la correction. `ingredients_connus` et `unites_connues` sont fournis pour que le
traitement rattache aux slugs existants plutôt que d'en créer des doublons.

Les lignes identiques sur plusieurs recettes sont regroupées en une seule entrée, avec toutes leurs
`ref` : c'est ce qui fait décroître la charge d'un lot à l'autre (FR-009).

## Réimport

`POST /api/consolidation/lots/{id}/import`

```json
{
  "lot": "lot-20261204-0912",
  "lignes": [
    {
      "ref": "a1b2:3",
      "ingredient_id": "coriandre",
      "quantite": 1,
      "unite": "bouquet",
      "facultatif": false
    }
  ],
  "ingredients_nouveaux": [
    {
      "slug": "coriandre",
      "libelle": "coriandre",
      "formulations": ["coriandre", "coriandre fraiche", "bouquet de coriandre"],
      "categorie": "aromate",
      "proteine": null,
      "rayon": "fruits_legumes",
      "unite_achat": "bouquet",
      "pas_achat": 1
    }
  ],
  "unites_nouvelles": [
    { "slug": "bouquet", "libelle": "bouquet", "abreviations": ["bouquets"], "dimension": "denombrement", "expression_pint": null }
  ],
  "tags": [
    { "recette_id": "c3d4", "appareil": "four", "appareil_confiance": 1.0 }
  ]
}
```

## Règles de traitement à l'import

1. Les entrées de `ingredients_nouveaux` et `unites_nouvelles` sont validées contre
   `vocabulaire.md` avant toute écriture. Un lot dont une seule entrée est invalide est appliqué
   partiellement : les entrées valides passent, les autres sont renvoyées dans `rejets` avec leur
   raison. Un lot n'est jamais rejeté en bloc, sinon une coquille coûterait une passe entière.
2. Un `slug` déjà connu voit ses `formulations` fusionnées, sans écraser les champs existants. Une
   formulation déjà attribuée à un autre ingrédient est rejetée : le conflit appartient à Francis.
3. Les nouvelles entrées de vocabulaire sont écrites dans les fichiers du vocabulaire, pas en
   base. Dans l'add-on installé, ces fichiers vivent sur `/data/vocabulaire`, hors de l'image, qui
   est reconstruite à chaque mise à jour : le dossier `cook_mission/vocabulaire/` du dépôt n'en est
   que la base, dont les entrées nouvelles sont versées dans la copie locale au démarrage sans
   jamais l'écraser.
4. Une recette dont toutes les lignes sont rattachées et tous les tags connus passe à `resolue` et
   devient éligible à la génération suivante (FR-002, US5 scénario 2).
5. `appareil_confiance` fourni à l'import vaut 1,0 : une interprétation humaine n'est pas repassée au
   plancher de confiance des règles.
6. L'import est idempotent : rejouer le même fichier ne crée ni doublon ni seconde résolution.

## Invariant

Ce contrat est le seul point du système où une interprétation extérieure entre dans le vocabulaire.
Rien d'autre que ce réimport ne modifie les fichiers de `vocabulaire/`, ce qui garantit que l'état
du vocabulaire est toujours explicable par un commit.
