# Phase 1 Data Model: Génération de menus de la semaine

**Feature**: `specs/001-menus-semaine` | **Date**: 2026-12-04

Base SQLite dans `/data/cook-mission.db`. Les tables marquées « versionné » ne sont pas en base :
elles viennent des fichiers JSON de `cook_mission/vocabulaire/`, chargés au démarrage, et leur
format est contractualisé dans [contracts/vocabulaire.md](./contracts/vocabulaire.md).

Convention : `TEXT` pour les identifiants et les énumérations, horodatages en ISO 8601 UTC,
quantités en `REAL`.

---

## 1. Recette

Un plat extrait d'une source en ligne.

| Champ | Type | Contrainte |
|---|---|---|
| `id` | TEXT | PK, `sha256(source_slug + ':' + url_canonique)` tronqué à 16 caractères |
| `source_slug` | TEXT | NOT NULL, référence une source déclarée |
| `url_canonique` | TEXT | NOT NULL, UNIQUE avec `source_slug` |
| `titre` | TEXT | NOT NULL, non vide |
| `etapes` | TEXT | NOT NULL, JSON, liste de chaînes |
| `duree_min` | INTEGER | NULL si la source ne la donne pas |
| `parts` | INTEGER | > 0 ; NULL si absente de la source |
| `parts_supposees` | INTEGER | 0 ou 1 ; à 1 quand `parts` a été posé par défaut à 4 |
| `image_url` | TEXT | NULL |
| `appareil` | TEXT | FK `Appareil.slug` ; NULL tant que non déduit |
| `appareil_confiance` | REAL | 0 à 1 ; NULL si `appareil` est NULL |
| `appareil_secondaire` | INTEGER | 0 ou 1 ; à 1 quand la recette relève d'un appareil à source dédiée mais vient d'un catalogue généraliste |
| `proteine` | TEXT | `volaille`, `viande_rouge`, `porc`, `poisson`, `fruits_de_mer`, `oeuf`, `vegetal` ; NULL tant que non déduite |
| `feculent` | TEXT | `pates`, `riz`, `pomme_de_terre`, `legumineuse`, `cereale`, `pain`, `aucun` ; NULL tant que non déduit |
| `legume` | INTEGER | 0 ou 1 ; NULL tant que non déduit |
| `frit` | INTEGER | 0 ou 1 ; NULL tant que non déduit |
| `type_plat` | TEXT | `plat`, `entree`, `dessert`, `accompagnement` ; NULL quand la source ne le dit pas |
| `etat` | TEXT | `brute`, `resolue`, `en_consolidation`, `ecartee` |
| `motif_ecart` | TEXT | NULL sauf si `etat = 'ecartee'` |
| `cookeo_uuid` | TEXT | NULL ; uuid SEB conservé pour l'envoi futur vers l'appareil, hors périmètre v1 |
| `cookeo_grouping_id` | TEXT | NULL ; `groupingId.functionalId`, clé de déduplication des variantes 2, 4 et 6 personnes |
| `recuperee_le` | TEXT | NOT NULL |
| `resolue_le` | TEXT | NULL tant que `etat != 'resolue'` |

**Règles de validation**

- `etat = 'resolue'` exige `appareil`, `proteine`, `feculent`, `legume`, `frit` et `parts` non nuls,
  et aucune `LigneIngredient` de la recette sans `ingredient_id`.
- `etat = 'resolue'` est la seule valeur éligible à la génération (FR-003).
- Une recette sans ligne d'ingrédient est `ecartee` avec `motif_ecart = 'aucun_ingredient'`.
- Pour une recette du catalogue Cookeo, `parts` vient de `yield.quantity` et `parts_supposees`
  vaut 0 ; deux recettes partageant un `cookeo_grouping_id` ne sont conservées qu'une fois.

**Transitions d'état**

```text
brute ──(toutes les lignes analysées + tags déduits)──> resolue
brute ──(au moins une ligne non analysée ou tag manquant)──> en_consolidation
en_consolidation ──(réimport d'un lot consolidé)──> resolue
en_consolidation ──(Francis écarte la recette)──> ecartee
resolue ──(vocabulaire corrigé, ligne invalidée)──> en_consolidation
```

Une recette `ecartee` n'est jamais re-récupérée ; son `url_canonique` sert de liste de refus.

---

## 2. LigneIngredient

Une ligne d'ingrédient telle que la source l'écrit, et son interprétation.

| Champ | Type | Contrainte |
|---|---|---|
| `id` | INTEGER | PK auto |
| `recette_id` | TEXT | FK `Recette.id`, ON DELETE CASCADE |
| `rang` | INTEGER | NOT NULL, ordre d'origine dans la recette |
| `texte_source` | TEXT | NOT NULL, la ligne brute, jamais modifiée |
| `quantite` | REAL | NULL si non reconnue |
| `quantite_max` | REAL | NULL ; renseignée pour un intervalle (« 2 à 3 ») |
| `unite` | TEXT | FK `Unite.slug` (versionné) ; NULL pour un dénombrement sans unité |
| `ingredient_id` | TEXT | FK `IngredientCanonique.slug` (versionné) ; NULL tant que non rattachée |
| `facultatif` | INTEGER | 0 ou 1 ; à 1 sur « facultatif », « si vous aimez », « pour servir » |
| `grammes` | REAL | NULL ; poids normalisé fourni par la source, additionnable tel quel |
| `analyse_par` | TEXT | `regles`, `consolidation` ou `source` |

**Règles de validation**

- `texte_source` est immuable : une correction porte sur l'interprétation, jamais sur la source.
- `ingredient_id` NULL place la recette en `en_consolidation`, sauf si `facultatif = 1`, auquel cas
  la ligne est ignorée pour l'éligibilité mais signalée dans la liste de courses.
- `quantite_max` exige `quantite` non nul et `quantite_max > quantite`.
- `analyse_par = 'source'` désigne une ligne livrée déjà structurée par la source, aujourd'hui
  le seul catalogue Cookeo : `grammes` est alors renseigné et l'agrégation des courses s'en sert
  en priorité, sans passer par `pint`.

---

## 3. IngredientCanonique *(versionné)*

Entrée du vocabulaire : une chose achetable, et toutes les formulations qui la désignent.

| Champ | Type | Contrainte |
|---|---|---|
| `slug` | TEXT | PK, en minuscules sans accent, ex. `blanc_de_poulet` |
| `cookeo_food_keys` | liste de TEXT | Clés `food.key` du catalogue Cookeo, ex. `M_FOOD_171`. Plusieurs clés peuvent désigner le même ingrédient : le catalogue contient de vrais doublons, « Maïs » y figure deux fois. Une clé n'appartient qu'à un seul ingrédient |
| `libelle` | TEXT | NOT NULL, forme affichée, ex. « blanc de poulet » |
| `formulations` | liste de TEXT | NOT NULL, non vide ; normalisées sans accent ni casse |
| `categorie` | TEXT | `viande`, `poisson`, `legume`, `fruit`, `feculent`, `produit_laitier`, `epicerie`, `aromate`, `boisson`, `autre` |
| `proteine` | TEXT | NULL sauf pour les ingrédients porteurs de protéine ; alimente `Recette.proteine` |
| `rayon` | TEXT | ordre de parcours en magasin, pour le tri de la liste de courses |
| `unite_achat` | TEXT | unité dans laquelle on achète cet ingrédient, pour l'arrondi (FR-030) |
| `pas_achat` | REAL | incrément d'arrondi, ex. 1 pour une gousse, 250 pour un pack de 250 g |

**Règles de validation**

- Une formulation n'appartient qu'à un seul ingrédient canonique. Un doublon est une erreur de
  chargement, signalée au démarrage et bloquante.
- `pas_achat` exige `unite_achat`.
- `cookeo_food_keys` fait le pont entre les deux espaces de noms d'ingrédients : celui du
  catalogue Cookeo, stable et fourni, et celui des formulations libres des sources web. Une
  ligne Cookeo se rattache par sa clé sans passer par les `formulations`, qui restent la
  seule voie pour les sources web. Une ligne Cookeo que la source n'a pas taguée retombe sur
  l'analyseur par règles, qui est fait pour le texte libre.

---

## 4. Unite *(versionné)*

| Champ | Type | Contrainte |
|---|---|---|
| `slug` | TEXT | PK, ex. `cuillere_a_soupe` |
| `libelle` | TEXT | NOT NULL |
| `abreviations` | liste de TEXT | formes rencontrées dans les sources, ex. `c. à s.`, `cas`, `cuil. à soupe` |
| `dimension` | TEXT | `masse`, `volume`, `denombrement` |
| `expression_pint` | TEXT | NULL si `dimension = 'denombrement'` ; ex. `15 * milliliter` |

**Règle de validation**: deux unités de dimensions différentes ne sont jamais additionnées
(FR-029). Deux unités de `denombrement` ne sont additionnées que si leur `slug` est identique.

---

## 5. Convive

| Champ | Type | Contrainte |
|---|---|---|
| `slug` | TEXT | PK, ex. `francis`, `ilona`, `elisa`, `renaud` |
| `libelle` | TEXT | NOT NULL |
| `person_entity` | TEXT | NULL ; entité `person.*` associée, pour affichage seulement |
| `actif` | INTEGER | 0 ou 1 |

## 6. PreferenceConvive

| Champ | Type | Contrainte |
|---|---|---|
| `convive_slug` | TEXT | FK `Convive.slug` |
| `ingredient_id` | TEXT | FK `IngredientCanonique.slug` |
| `sens` | TEXT | `aime` ou `exclut` |
| `origine` | TEXT | `saisie` ou `refus_motive` |
| `pose_le` | TEXT | NOT NULL |

PK composite (`convive_slug`, `ingredient_id`). Un même couple ne peut porter les deux sens : une
saisie contraire remplace la précédente. `origine = 'refus_motive'` n'est écrit qu'après
confirmation explicite de Francis (FR-026).

---

## 7. Appareil

| Champ | Type | Contrainte |
|---|---|---|
| `slug` | TEXT | PK : `cookeo`, `airfryer`, `four`, `poele`, `micro_ondes` |
| `libelle` | TEXT | NOT NULL |
| `part_cible` | REAL | 0 à 1 ; la somme des `part_cible` vaut 1, vérifiée au chargement |
| `actif` | INTEGER | 0 ou 1 ; un appareil inactif n'est jamais retenu |

Valeurs par défaut : `cookeo` 0,40, `airfryer` 0,30, `four` 0,20, `poele` 0,10, `micro_ondes` 0.

---

## 8. SerieRepas

| Champ | Type | Contrainte |
|---|---|---|
| `id` | TEXT | PK, ULID |
| `demandee_le` | TEXT | NOT NULL |
| `nb_repas_demande` | INTEGER | 1 à 14 |
| `convives` | TEXT | NOT NULL, JSON, liste de `Convive.slug`, non vide |
| `graine` | INTEGER | NOT NULL, graine aléatoire, pour reproduire une série |
| `etat` | TEXT | `en_cours`, `proposee`, `validee`, `abandonnee` |
| `relachements` | TEXT | JSON, liste de contraintes relâchées, vide si aucune (FR-021) |
| `validee_le` | TEXT | NULL tant que `etat != 'validee'` |
| `marge_restes` | REAL | NOT NULL, ex. 1,25 |

**Transitions d'état**

```text
en_cours ──(composition terminée)──> proposee
en_cours ──(échec, contrainte dure bloquante)──> proposee  (partielle, avec motif)
proposee ──(Francis valide)──> validee
proposee ──(nouvelle génération lancée)──> abandonnee
```

**Règles de validation**

- Une seule série `en_cours` à la fois (FR-023), garantie par un index unique partiel.
- `etat = 'validee'` est immuable : une correction passe par une nouvelle série.
- `convives` ne contient que des `Convive.actif = 1`.

## 9. RepasPropose

| Champ | Type | Contrainte |
|---|---|---|
| `id` | INTEGER | PK auto |
| `serie_id` | TEXT | FK `SerieRepas.id`, ON DELETE CASCADE |
| `rang` | INTEGER | NOT NULL, position dans la série, 1..n |
| `recette_id` | TEXT | FK `Recette.id` |
| `etat` | TEXT | `propose`, `refuse`, `retenu` |
| `remplace_id` | INTEGER | NULL ; le `RepasPropose.id` refusé que celui-ci remplace |

**Règles de validation**

- Deux `etat = 'retenu'` consécutifs par `rang` n'ont pas le même `Recette.appareil` (FR-018).
- Une `recette_id` n'apparaît qu'une fois en `retenu` dans une même série.
- Au plus un `retenu` par `rang`.

## 10. Refus

| Champ | Type | Contrainte |
|---|---|---|
| `repas_id` | INTEGER | PK, FK `RepasPropose.id` |
| `motif` | TEXT | `ingredient`, `duree`, `appareil`, `deja_vu`, `pas_envie` |
| `ingredient_id` | TEXT | NOT NULL si `motif = 'ingredient'`, NULL sinon |
| `convive_slug` | TEXT | NULL ; la personne concernée quand le motif est un ingrédient |
| `refuse_le` | TEXT | NOT NULL |

---

## 11. LigneCourses

Produit d'une série validée, avant écriture dans l'entité `todo`.

| Champ | Type | Contrainte |
|---|---|---|
| `id` | INTEGER | PK auto |
| `serie_id` | TEXT | FK `SerieRepas.id` |
| `ingredient_id` | TEXT | FK `IngredientCanonique.slug` |
| `unite` | TEXT | FK `Unite.slug` ; NULL pour un dénombrement sans unité |
| `quantite` | REAL | NOT NULL, somme mise à l'échelle, majorée et arrondie |
| `quantite_brute` | REAL | NOT NULL, somme avant mise à l'échelle, pour traçabilité |
| `facultatif` | INTEGER | 0 ou 1 |
| `publiee` | INTEGER | 0 ou 1 ; passe à 1 après écriture réussie dans l'entité `todo` |

**Règle de validation**: PK fonctionnelle (`serie_id`, `ingredient_id`, `unite`), ce qui impose
l'unicité exigée par SC-005, une ligne par ingrédient canonique et par unité.

---

## 12. HistoriqueRepas

Alimente la fenêtre de non-répétition (FR-020, FR-033).

| Champ | Type | Contrainte |
|---|---|---|
| `recette_id` | TEXT | FK `Recette.id` |
| `serie_id` | TEXT | FK `SerieRepas.id` |
| `retenu_le` | TEXT | NOT NULL, date de validation de la série |

PK composite (`recette_id`, `serie_id`). Écrit à la validation d'une série, jamais avant. Index sur
`retenu_le` pour la requête de fenêtre glissante.

---

## 13. Campagne

Une exécution de récupération réseau, d'amorçage ou de préchauffage.

| Champ | Type | Contrainte |
|---|---|---|
| `id` | TEXT | PK, ULID |
| `type` | TEXT | `amorcage`, `prechauffage`, `import_url` |
| `source_slug` | TEXT | NULL pour une campagne multi-sources |
| `demarree_le` | TEXT | NOT NULL |
| `terminee_le` | TEXT | NULL tant qu'elle tourne |
| `etat` | TEXT | `en_cours`, `terminee`, `interrompue`, `echouee` |
| `cible` | INTEGER | nombre de recettes visé ; NULL pour un import à l'unité |
| `recuperees` | INTEGER | compteur |
| `resolues` | INTEGER | compteur |
| `echecs_consecutifs` | INTEGER | remis à zéro à chaque succès ; à 3, la source est désactivée (R11) |
| `detail` | TEXT | NULL ; JSON du rapport complet : `secondaires`, `doublons`, `par_appareil`, `par_source`, `reports` |

**Règle de validation**: une seule campagne `en_cours` par `source_slug`.

`detail` existe parce que les compteurs colonne par colonne ne survivent pas à la clôture : une
campagne terminée doit encore pouvoir dire combien de recettes elle a marquées
`appareil_secondaire`, combien de variantes elle a écartées et quels objectifs ont été reportés.

## 14. LotConsolidation

| Champ | Type | Contrainte |
|---|---|---|
| `id` | TEXT | PK, `lot-YYYYMMDD-HHMM` |
| `exporte_le` | TEXT | NOT NULL |
| `nb_lignes` | INTEGER | NOT NULL |
| `reimporte_le` | TEXT | NULL tant que le lot n'est pas revenu |
| `nb_resolues` | INTEGER | NULL ; recettes passées à `resolue` grâce à ce lot |

Format d'échange dans [contracts/consolidation.md](./contracts/consolidation.md).

---

## Relations

```text
Recette 1──n LigneIngredient n──1 IngredientCanonique (versionné)
                        └──1 Unite (versionné)
Recette n──1 Appareil
Recette 1──n RepasPropose n──1 SerieRepas
RepasPropose 1──0..1 Refus
SerieRepas 1──n LigneCourses n──1 IngredientCanonique
SerieRepas 1──n HistoriqueRepas n──1 Recette
Convive 1──n PreferenceConvive n──1 IngredientCanonique
Campagne 1──n Recette (par recuperee_le, relation logique non contrainte)
```

## Invariants transverses

1. Une recette n'est éligible que si `etat = 'resolue'` (principe III).
2. Une recette `appareil_secondaire = 1` n'est éligible que si la source dédiée de son appareil est
   désactivée, ou si le stock issu de cette source ne suffit pas au quota de l'appareil
   (principe IV, v1.1.0).
3. Une recette n'est éligible que si son `type_plat` figure parmi les types éligibles, par défaut
   `plat` et `accompagnement` (FR-016b). Les entrées et les desserts restent en stock, identifiés
   mais jamais proposés comme repas.
4. Aucune table ne stocke de secret. Les options de l'add-on portent la configuration, pas de clé.
5. `texte_source` et `url_canonique` sont les seules données issues des sources qui soient
   conservées intégralement ; `etapes` l'est aussi, et la base reste donc hors du dépôt
   (principe IV).
6. Toute requête du générateur est servie par des index locaux, sans accès réseau.
