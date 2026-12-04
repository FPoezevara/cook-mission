# Fixtures des catalogues web

Ces trois fichiers sont **ecrits a la main**, et non recuperes sur un site : aucun contenu de
source n'est redistribue dans ce depot (principe IV, Complexity Tracking du plan).

- `sitemapindex.xml` et `urlset.xml` suivent le schema sitemaps.org 0.9. Le `urlset` melange
  volontairement trois URL de recettes, un doublon et une page de magazine, pour exercer le filtre
  par motif et la deduplication.
- `recette.html` porte un balisage JSON-LD `schema.org/Recipe` conforme, celui que
  `recipe-scrapers` lit sur les cinq catalogues. L'hote `exemple.test` n'a pas de scraper dedie :
  la fixture exerce donc le repli generique, ce qui est aussi le chemin du Journal des femmes.
- `recette-sans-categorie.html` est la meme page privee de `recipeCategory`. Elle exerce le cas
  conservateur : sans categorie, `type_plat` reste NULL et la recette n'est pas eligible a la
  generation, meme resolue.
