# Mesures

Relevés horodatés, à compléter à chaque version. Les mesures faites sur la VM de développement sont
indiquées comme telles : elles donnent un ordre de grandeur, pas le comportement de l'add-on dans
son conteneur sur le Beelink.

---

## 0.6.0, le 05/12/2026, VM de développement (Python 3.10, SQLite en mémoire)

### Génération (SC-001, cible sous 30 s)

Stock synthétique de 250 recettes, dérivées des trente fixtures écrites à la main, toutes résolues
et éligibles.

| Opération | Mesure |
|---|---|
| Chargement du vocabulaire (462 ingrédients, 1028 formulations) | 4 ms |
| Écriture de 250 recettes en base, extraction comprise | 0,11 s, soit 0,4 ms par recette |
| Lecture des 250 candidats et de leurs ingrédients | 2 ms |
| **Génération de 7 repas, médiane sur 20 graines** | **2 ms** |
| Génération de 7 repas, pire des 20 graines | 3 ms |
| Génération de 14 repas, médiane sur 10 graines | 6 ms |
| Liste de courses d'une série de 7 repas (31 apports, 25 lignes) | 143 ms |

La cible de 30 secondes est dépassée d'un facteur 15 000. Ce n'est pas un hasard : le problème est
minuscule, quelques centaines de candidats pour au plus quatorze places, et R9 avait écarté un
solveur de contraintes pour cette raison. La mesure confirme l'analyse.

Les 143 ms de la liste de courses sont presque entièrement l'import de `pint` et sa première
expression, soit 137 ms mesurées à part. L'import est tardif par conception : il ne coûte qu'à la
première série validée, et jamais à une génération.

### Empreinte mémoire (cible sous 256 Mo)

Mémoire résidente maximale du processus, cumulée par étape.

| Étape | RSS |
|---|---|
| Interpréteur Python nu | 8 Mo |
| + vocabulaire chargé | 13 Mo |
| + `aiohttp` et `aiosqlite` | 31 Mo |
| + `pint` et sa première expression | 53 Mo |
| + `recipe-scrapers` | 71 Mo |
| Après écriture de 250 recettes et 30 générations | 46 Mo (sans `recipe-scrapers`) |

Au repos avec tout chargé, l'add-on tient sous 80 Mo, soit moins d'un tiers de la cible. Les deux
postes lourds sont `pint` et `recipe-scrapers`, tous deux importés tardivement : un add-on qui ne
fait que générer et publier des courses ne charge jamais `recipe-scrapers`.

**À confirmer sur l'instance** : ces chiffres sont ceux de la VM de développement. Le conteneur de
l'add-on ajoute l'image de base et s6, et la mesure utile est celle du Superviseur, onglet Système.
Aucune raison attendue de dépasser 150 Mo.

### Catalogues et vocabulaire

Rappel des mesures des versions précédentes, pour mémoire.

| Mesure | Valeur | Version |
|---|---|---|
| Recettes distinctes du catalogue Cookeo | 877, dont 491 plats | 0.2.0 |
| Recettes Cookeo exploitables après enrichissement | 818, soit 93,3 % | 0.2.0 |
| Lignes d'ingrédients non résolues | 0,85 % | 0.2.0 |
| Fiches disponibles sur les catalogues web | environ 100 000 CuisineAZ, 45 000 Marmiton, 12 500 Recette Plus | 0.2.0 |
| Débit de moisson, cadence de 3 s par source | environ 1 200 fiches par heure sur quatre catalogues | estimation |
