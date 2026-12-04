# Journal des versions

## 0.2.0

Amorçage du stock de recettes, de bout en bout.

- Extraction d'une fiche de source vers la base : catalogue Cookeo structuré, ou page web lue par
  `recipe-scrapers`. Quatre parts supposées quand la source ne donne pas son rendement, et c'est
  tracé par `parts_supposees`.
- Machine à états de `Recette` : `brute`, `resolue`, `en_consolidation`, `ecartee`. Une recette
  sans ingrédient est écartée, une recette écartée n'est jamais récupérée de nouveau, et une
  variante d'un groupe Cookeo déjà connu ne crée pas de doublon.
- Quatre catalogues web : Marmiton, CuisineAZ, Cuisine du Journal des femmes et Recette Plus.
  750g est déclaré mais écarté : il ne publie aucun plan de site, donc il n'est pas énumérable
  sans fabriquer des URL. Son import ponctuel par URL reste possible.
  L'énumération passe par les sitemaps que chaque site déclare dans son `robots.txt` : l'add-on ne
  fabrique jamais une URL de recette. L'analyse est déléguée à `recipe-scrapers`, avec repli
  générique schema.org pour le Journal des femmes, qui n'a pas de scraper dédié.
- Type de plat des recettes web lu dans `recipeCategory` de schema.org, traduit par une table de
  cent libellés dans le vocabulaire versionné. La catégorie brute est conservée en base et comptée
  quand elle n'est pas traduisible, comme les lignes d'ingrédients non rattachées : la recette
  entre alors en stock sans être proposée en repas.
- Schéma de base en version 4 : colonne `categorie_source` sur `recette`. Les migrations sont
  rejouables, une colonne déjà présente est ignorée.
- `tools/sitemap_sonde.py` vérifie, depuis une machine qui a le réseau, les motifs d'URL de
  recette et la part de pages qui déclarent une catégorie.
- Campagnes de collecte : objectif réparti par appareil selon les parts cibles, Cookeo servi par
  son catalogue dédié, autres appareils par les catalogues généralistes, alternance entre sources.
  Une recette Cookeo rapportée par un généraliste est conservée marquée `appareil_secondaire` et
  ne décompte pas l'objectif.
- Routes `POST /api/campagnes`, `GET` et `DELETE /api/campagnes/{id}`, `POST /api/import`,
  `GET /api/recettes` avec filtres et pagination, `GET /api/recettes/{id}`,
  `POST /api/recettes/{id}/ecarter`, `GET /api/etat`.
- Écrans État et Stock de la web UI : compteurs, amorçage avec progression et interruption, liste
  filtrable, fiche de recette montrant les lignes non rattachées.
- Capteurs MQTT `stock`, `campagne` et `alerte_stock` avec leurs attributs ; le bouton
  « Préchauffer » lance une campagne.
- Schéma de base en version 3 : colonne `detail` sur `campagne`, qui conserve le rapport complet
  d'une campagne après sa clôture.

## 0.1.0

Première installation : add-on en ingress, base SQLite, vocabulaire d'ingrédients, adaptateur du
catalogue Cookeo, publication MQTT des entités.
