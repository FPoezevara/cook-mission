# Contract: Fichiers de vocabulaire versionnés

**Feature**: `specs/001-menus-semaine` | **Date**: 2026-12-04

Trois fichiers dans `cook_mission/vocabulaire/`, chargés au démarrage de l'add-on et validés avant
toute autre initialisation. Une erreur de validation est bloquante et journalisée avec le chemin
exact du défaut : un vocabulaire incohérent produirait des listes de courses fausses sans que ça se
voie.

## `unites.json`

```json
{
  "version": 1,
  "unites": [
    {
      "slug": "cuillere_a_soupe",
      "libelle": "cuillère à soupe",
      "abreviations": ["c. à s.", "c.à.s", "cas", "cuil. à soupe", "cuillere a soupe", "càs"],
      "dimension": "volume",
      "expression_pint": "15 * milliliter"
    },
    { "slug": "gousse", "libelle": "gousse", "abreviations": ["gousses"], "dimension": "denombrement", "expression_pint": null }
  ]
}
```

Règles : `slug` unique ; une abréviation n'appartient qu'à une seule unité, comparée après
suppression des accents et passage en minuscules ; `expression_pint` obligatoire si `dimension` vaut
`masse` ou `volume`, et interdite sinon.

## `ingredients.json`

```json
{
  "version": 1,
  "ingredients": [
    {
      "slug": "blanc_de_poulet",
      "cookeo_food_keys": ["M_FOOD_171"],
      "libelle": "blanc de poulet",
      "formulations": ["blanc de poulet", "blancs de poulet", "escalope de poulet", "filet de poulet"],
      "categorie": "viande",
      "proteine": "volaille",
      "rayon": "boucherie",
      "unite_achat": "gramme",
      "pas_achat": 100
    }
  ]
}
```

Règles : `slug` unique ; `categorie` parmi `viande`, `poisson`, `legume`, `fruit`, `feculent`,
`produit_laitier`, `epicerie`, `aromate`, `boisson` et `autre` ; chaque entrée de
`cookeo_food_keys` n'appartient qu'à un seul ingrédient, la liste étant vide pour un ingrédient
que le catalogue Cookeo ne connaît pas, et portant plusieurs clés quand le catalogue contient
des doublons ; le champ `cookeo_food_key` au singulier reste lu pour compatibilité ; une
formulation n'appartient qu'à un seul ingrédient, comparée après
normalisation (minuscules, accents supprimés, pluriels non normalisés, donc les deux formes
figurent) ; `pas_achat` exige `unite_achat` ; `proteine` n'est renseignée que pour les ingrédients
porteurs de protéine, et c'est elle qui détermine `Recette.proteine`.

**Ordre de résolution d'une ligne**: la formulation la plus longue qui correspond gagne. « blanc de
poulet » l'emporte donc sur « poulet », ce qui évite qu'un ingrédient générique capte les variantes
précises.

## `regles_tags.json`

```json
{
  "version": 1,
  "appareil": [
    { "slug": "cookeo", "priorite": 1, "mots_cles": ["cookeo", "multicuiseur", "autocuiseur", "cocotte-minute", "sous pression"], "champs": ["titre", "etapes"] },
    { "slug": "airfryer", "priorite": 2, "mots_cles": ["airfryer", "air fryer", "friteuse à air", "à air chaud", "ninja"], "champs": ["titre", "etapes"] },
    { "slug": "four", "priorite": 3, "mots_cles": ["four", "préchauffer le four", "th. ", "thermostat"], "champs": ["etapes"] },
    { "slug": "poele", "priorite": 4, "mots_cles": ["poêle", "sauteuse", "casserole", "faire revenir"], "champs": ["etapes"] }
  ],
  "feculent": [
    { "slug": "pates", "ingredients": ["pates", "spaghetti", "tagliatelles", "penne"] }
  ],
  "frit": { "mots_cles": ["frire", "friture", "bain d'huile"], "appareils": ["airfryer"] },
  "confiance": { "titre": 0.9, "etapes": 0.7, "plancher": 0.5 }
}
```

Règles : la déduction de l'appareil parcourt les règles par `priorite` croissante et retient la
première qui correspond ; la confiance vaut celle du champ où la correspondance a été trouvée ; une
confiance sous `plancher` laisse `appareil` à NULL, donc la recette part en consolidation. Aucune
affectation par défaut : classer une recette sur `poele` faute d'indice fausserait les quotas de
FR-017 silencieusement.

## Évolution

`version` est un entier incrémenté à chaque changement de structure, pas de contenu. L'add-on refuse
de démarrer sur une `version` supérieure à celle qu'il connaît, et migre en silence une version
inférieure. L'ajout d'un ingrédient ou d'une formulation ne change pas `version`.
