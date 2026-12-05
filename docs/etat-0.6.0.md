# État de reprise, version 0.6.0 (05/12/2026)

## Où en est le projet

94 tâches sur 95 faites, 579 tests, ruff propre. Les cinq user stories fonctionnent : amorçage du
stock, génération d'une série, liste de courses, réglages et convives, entretien du stock.

Versions livrées : 0.1.0 socle, 0.2.0 amorçage et catalogues, 0.3.0 génération, 0.4.0 courses,
0.5.0 réglages, 0.6.0 consolidation et finitions.

## Ce qui reste

| Quoi | Pourquoi ce n'est pas fait |
|---|---|
| T094, quickstart V0 à V12 | demande l'instance de Francis |
| Arbitrage du garde-manger (R16) | décision de périmètre, lui appartient |
| Mesure de l'empreinte dans le conteneur | la mesure utile est celle du Superviseur |

## Où reprendre

1. Installer la 0.6.0 et dérouler `specs/001-menus-semaine/quickstart.md`. Les verrous de
   conception sont V2b, V3 et V4 : ingrédient inconnu qui part en consolidation, exclusion dure,
   et liste de courses agrégée.
2. Lancer un amorçage réel et regarder `stock_par_appareil`. Le risque connu est la part de
   l'airfryer, que les catalogues généralistes nourrissent mal (R14).
3. Trancher le garde-manger (R16), puis une première passe de consolidation sur les lignes
   réellement non comprises.

## Points de structure à connaître avant de toucher au code

- `contraintes.py` décide, `generateur.py` cherche, `series.py` écrit. Le générateur ne connaît pas
  la base : c'est ce qui le rend testable à graine fixée.
- `stockage.py` est le seul juge de l'état d'une recette (`etat_cible`), et le schéma est en
  version 5 avec des migrations rejouables.
- Les sources web n'énumèrent que par sitemap déclaré, et ne fabriquent jamais d'URL (R14).
- La consolidation est le seul point où une interprétation extérieure entre dans le vocabulaire,
  et elle écrit dans les fichiers de `cook_mission/vocabulaire/`, jamais en base.
- Les relevés de performance sont dans `docs/mesures.md`, les constats mesurés dans
  `specs/001-menus-semaine/research.md` (R13 à R16).
