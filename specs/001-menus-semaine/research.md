# Phase 0 Research: Génération de menus de la semaine

**Feature**: `specs/001-menus-semaine` | **Date**: 2026-12-04

Chaque entrée suit le format Décision / Rationale / Alternatives écartées. Les constats vérifiés sont
distingués des hypothèses à confirmer sur l'instance.

---

## R1. Extraction des recettes depuis les sources en ligne

**Décision**: utiliser `recipe-scrapers` (Python, licence MIT) comme couche d'extraction, avec un
client HTTP maison (`aiohttp`) pour la récupération des pages.

**Rationale**: la bibliothèque sépare explicitement la récupération réseau de l'analyse : elle prend
du HTML déjà téléchargé via `scrape_html(html, url)`, ce qui laisse à l'add-on la maîtrise complète
de la cadence, des en-têtes et des délais, exigée par le principe IV. Vérifié en version installée :
750 sites pris en charge, dont `marmiton.org`, `750g.com`, `cuisineaz.com`, et deux sources
francophones non identifiées pendant le cadrage, `cuisine.journaldesfemmes.fr` et `recette.plus`.
L'API exposée couvre tout ce dont le générateur a besoin : `title()`, `total_time()`,
`ingredients()`, `ingredient_groups()`, `instructions()`, `instructions_list()`, `yields()`,
`image()`, `canonical_url()`, et de façon non garantie `nutrients()`, `equipment()` et
`cooking_method()`. La bibliothèque annonce ne contourner aucune protection anti-bot, ce qui est
conforme au principe IV.

**Alternatives écartées**: écrire des parsers maison par site (coût de maintenance à chaque refonte
de page, pour un gain nul puisque les sources exposent du JSON-LD schema.org) ; passer par une API
de recettes commerciale (exclue par le principe II).

**À confirmer sur l'instance**: `equipment()` et `cooking_method()` ne sont pas garantis par source.
Le plan ne doit pas en dépendre : l'appareil de cuisson se déduit des étapes (R5).

**Correction au 04/12/2026**, mesurée sur `recipe-scrapers` 15.12.0 installée :

- 725 scrapers, et non 750. Couverts : `marmiton.org`, `750g.com`, `cuisineaz.com`,
  `recette.plus`.
- `cuisine.journaldesfemmes.fr` n'a **pas** de scraper dédié, contrairement à ce qu'annonçait
  l'entrée d'origine. L'hôte complet est la clé de correspondance, et il n'est pas dans la table.
  Cette source passe donc par le repli générique `supported_only=False`, qui lit le balisage
  schema.org et lève `NoSchemaFoundInWildMode` si la page n'en porte pas. C'est le seul des cinq
  catalogues dans ce cas, et le premier à vérifier à l'usage.
- La signature est `scrape_html(html, org_url, *, supported_only=...)`. Le paramètre `wild_mode`
  est déprécié.

---

## R2. Catalogue Cookeo (Groupe SEB) : source principale

**Constat révisé au 04/12/2026**, à partir de la note de passation et du script de référence fournis
par Francis (`docs/api-cookeo-seb.md`, `tools/cookeo_catalog.py`), qui corrigent le constat
défavorable établi en première analyse.

- Un endpoint de recherche paginé existe, `POST /common-api/v4/search/recipes`, filtrable sur
  `lang`, `market=GS_FR` et `applianceGroups.reference.key=APPLIANCE_GROUP_15`. Il annonce environ
  3157 recettes Cookeo FR sur 158 pages. Aucun échantillonnage d'identifiants n'est nécessaire.
- La réponse de recherche est légère : elle ne porte que `identifier.functionalId` et `groupSize`.
  Un second appel par recette reste donc obligatoire, sur
  `GET /common-api/v3/recipes/PRO/{functionalId}/?format=mobile`.
- La fiche porte `yield.quantity`, donc le nombre de parts, `durations.totalTime`,
  `groupingId.functionalId` qui déduplique les variantes 2, 4 et 6 personnes, `courses[].name`,
  `steps[]` et `instructions[]` avec programme et durée, et `nutrition` de façon optionnelle.
- Les ingrédients sont **structurés**, et non en texte libre : `food.key` (identifiant stable, par
  exemple `M_FOOD_171`), `food.name`, `quantity`, `unit.abbreviation`, et surtout
  `weight.quantity`, le poids normalisé en grammes, directement additionnable.
- L'accès ne demande aucune authentification de compte : une clé d'app et deux en-têtes suffisent.
  Le `Content-Type: application/json` est obligatoire même sur un GET, sous peine de 415.

**Décision**: le catalogue Cookeo devient la source principale d'amorçage, et non une source
d'import ponctuel. Le routage est exclusif par appareil : une recette destinée au multicuiseur vient
du catalogue Cookeo, et des catalogues généralistes seulement si celui-ci est bloqué ; la friteuse à
air, le four et la poêle sont servis par les catalogues généralistes (principe IV, v1.1.0).

Une recette rapportée par un catalogue généraliste alors qu'elle relève du multicuiseur n'est pas
jetée, mais marquée `appareil_secondaire` : elle ne compte pas dans l'objectif de la campagne et
n'est retenue en génération que si le catalogue Cookeo est bloqué ou son stock insuffisant. Jeter
une recette déjà récupérée coûterait une requête pour rien, ce que le principe IV n'encourage pas.

**Rationale**: trois conséquences, par ordre d'importance.

1. Une recette Cookeo arrive **déjà résolue** : ses ingrédients portent un identifiant stable et un
   poids en grammes, donc elle ne passe ni par l'analyseur de lignes (R3) ni par la file de
   consolidation (R10). La boucle manuelle, seul point de fragilité du dispositif, se réduit ainsi à
   la portion web du stock.
2. Le dictionnaire `food.key` vers `food.name` du catalogue amorce gratuitement le vocabulaire
   canonique d'ingrédients, qui était le poste de travail manuel le plus lourd du projet. La
   commande `foods` de `tools/cookeo_catalog.py` l'extrait du cache, avec le compte d'occurrences et
   les unités rencontrées pour chaque aliment.
3. `yield.quantity` supprime l'hypothèse par défaut de quatre parts sur toute la portion Cookeo du
   stock : la mise à l'échelle des quantités (FR-030) y devient exacte là où elle était
   approximative.

**Réserve, de gouvernance et non de technique**: la clé utilisée est la clé de secours générique du
projet HA-Cook4me, pas une clé officielle pérenne. Un `403 "Access is forbidden"` signale sa
révocation, et il faut alors en réextraire une de l'application. C'est donc une API privée non
documentée, lue avec une clé extraite d'une application mobile. Il n'y a ni contournement de
protection anti-bot, ni authentification de compte détournée, et l'usage reste personnel, à la
cadence de 0,35 s entre appels, soit environ 18 minutes pour le catalogue complet. Mais le
principe IV, tel qu'il est ratifié en v1.0.0, ne parle que de `robots.txt` et de protections
anti-bot : il ne couvrait pas ce cas. Le principe a été amendé en v1.1.0 le 04/12/2026 et l'admet
désormais explicitement, pour un usage personnel, en lecture, à cadence limitée et sans
authentification de compte détournée.

**Contrainte de sécurité, non négociable**: la clé ne figure ni dans le script ni dans la note de
passation versionnés. Elle vit dans l'option `cookeo_apikey` de l'add-on et dans la variable
d'environnement `COOKEO_APIKEY` pour le script, conformément à la règle de projet qui interdit tout
secret dans un dépôt public.

**Vérifié de première main le 04/12/2026**, depuis le Mac de Francis : l'endpoint de recherche
répond et annonce **3157 recettes**, chiffre identique à celui de la note de passation. La clé de
l'application est donc toujours valide à cette date.

**Blocage Cloudflare 1010, et sa résolution**: la plateforme est derrière Cloudflare, qui refuse par
un 403 `error_code 1010` (« blocked access based on your browser's signature ») toute requête portant
la signature par défaut d'une bibliothèque, par exemple `Python-urllib/3.9`. Trois agents
utilisateurs ont été essayés après ce refus : un en-tête identifiant honnêtement l'add-on et son
dépôt passe, une forme courte passe, et un agent de navigateur générique passe aussi. La règle ne
porte donc pas sur le fait d'être un client non applicatif, seulement sur les signatures de
bibliothèques connues.

**Décision qui en découle**: l'adaptateur s'annonce
`CookMission/<version> (+https://github.com/FPoezevara/cook-mission)`, ce que R11 exigeait déjà de
toutes les sources. Aucune imitation de l'application mobile, donc aucun contournement de protection
anti-bot au sens du principe IV : le point a été vérifié avant d'écrire l'adaptateur, précisément
parce qu'une imitation aurait violé la constitution.

**Alternatives écartées**: import ponctuel par uuid seulement (laisserait de côté 3157 recettes déjà
structurées, pour aucun gain) ; abandon de la source (perdrait à la fois les étapes calibrées pour
l'appareil et l'amorçage du vocabulaire).

**Piste non vérifiée, gardée en réserve**: le paramètre `groupBy` de l'endpoint de recherche
pourrait collapser les variantes côté serveur et réduire le nombre d'appels de détail. La
déduplication par `groupingId` à l'import rend ce gain facultatif.

## R13. Mesures sur le catalogue Cookeo réel (04/12/2026)

Moisson complète effectuée depuis le Mac : 2900 identifiants collectés sur 158 pages de recherche,
2211 fiches téléchargées, 877 recettes distinctes après déduplication par `groupingId`, soit
2,5 variantes par recette. Les chiffres ci-dessous sont mesurés, pas estimés.

**Composition par type de plat**, et c'est le constat qui a le plus de conséquences : 491 plats
distincts, 195 entrées, 185 desserts, 2 accompagnements et 7 sans type. La spécification ne portait
aucune notion de type de plat, ce qui aurait permis au générateur de proposer un dessert comme
dîner. Corrigé par FR-006b et FR-016b, avec la colonne `Recette.type_plat` et la décision de
conserver entrées et desserts en stock sans les rendre éligibles. Le stock utile pour la génération
est donc de 493 recettes, toujours très au-dessus de la cible d'amorçage de 200 à 300.

**Structure des ingrédients**: 19 276 lignes, dont 98,7 % portent un `food.key` et 98,5 % un poids
normalisé en grammes. Aucune fiche sans `yield.quantity`, donc l'hypothèse par défaut de quatre
parts ne s'appliquera jamais à la portion Cookeo du stock. 499 aliments distincts et 55 unités.

**Nutrition présente sur 100 % des fiches**, et non « de façon optionnelle » comme l'indiquait la
note de passation. La décision d'un équilibre par catégories (R2, FR-019) n'est pas revue pour
autant : la nutrition n'existe que sur la portion Cookeo, et calculer l'équilibre sur deux bases
différentes selon la source le rendrait incohérent. Mais l'option « nutrition réelle via Ciqual »,
reportée dans la spécification, serait désormais à moitié acquise si elle était reprise.

**24 % des identifiants de recherche sont inexploitables**: 689 des 2900 entrées portent un
`identifier.functionalId` en forme de chemin de ressource, par exemple `/v1/variants/50531/`, et non
un identifiant numérique. Quatre variantes d'URL ont été essayées sur trois de ces identifiants,
toutes en 404, avec un identifiant numérique en témoin qui répond 200. Ces entrées sont donc
abandonnées : l'adaptateur les reconnaît par leur forme et les saute sans compter d'échec. Le gain
potentiel, environ 270 recettes distinctes, ne justifie pas de creuser davantage au regard des 491
plats déjà disponibles.

**Qualité des données, deux garde-fous nécessaires**: 61 valeurs aberrantes relevées. Une recette de
riz annonce 600 parts ; des durées valent 0 minute ; d'autres atteignent 741 à 780 minutes parce
qu'elles incluent un repos de terrine. L'adaptateur doit donc ignorer un nombre de parts supérieur à
20 et convertir une durée nulle en valeur absente, plutôt que de propager des valeurs qui
fausseraient la mise à l'échelle des quantités et le motif de refus « durée ».

**Unités du catalogue**: 55 formes distinctes, dont une poignée sont des erreurs de saisie (`h`,
`pers`, `nombre`, `tas`, `capsule`). Elles ne sont volontairement pas reprises au vocabulaire : la
ligne gardera une unité vide, et l'agrégation des courses se fera sur le poids en grammes, présent
sur 98,5 % des lignes Cookeo. Le vocabulaire est passé de 25 à 50 unités avec les formes
légitimes. Une unité a été écartée après coup : « dé » se normalise en « de », identique à l'article
français, et l'ajouter faisait reconnaître l'article comme une unité.

### Enrichissement du vocabulaire par le catalogue, mesuré le 04/12/2026

La seconde promesse de R2 est tenue et chiffrée. Le vocabulaire est passé de 78 à 461 ingrédients
et de 239 à 1028 formulations, avec les 499 clés du catalogue attachées. L'outil qui produit cet
enrichissement est versionné en `tools/vocabulaire_depuis_cookeo.py` : il porte la classification
par catégorie et par protéine, rejouable et relisible, et c'est lui le produit de la passe de
consolidation décrite en R10.

**Règle de sûreté retenue**: l'appariement avec le vocabulaire existant exige une correspondance
exacte de libellé ou de formulation, à la tolérance de nombre près. Le résolveur par sous-chaîne
n'est pas utilisé, parce qu'il produisait des faux positifs coûteux en courses : « Huile de sésame »
tombait sur l'huile de tournesol, « Haricot beurre » sur le beurre, « Patate douce » sur la pomme de
terre. Un aliment non apparié devient sa propre entrée canonique, ce qui est juste pour une liste
d'achats.

**Résultat sur le catalogue entier**: 818 recettes exploitables sur 877, soit 93,3 %, dont
458 éligibles à la génération. 0,85 % des lignes d'ingrédients restent non résolues, et les
blocages résiduels sont de vrais ingrédients de queue de distribution, sumac, charbon activé,
flocons de céréales, soit exactement la matière de la boucle de consolidation.

**Deux règles tirées des données.** Une ligne que la source n'a pas taguée, et il y en a 243 dans le
catalogue, retombe sur l'analyseur par règles : une partie désigne de vrais ingrédients comme
« 80 g de pépites de chocolat » ou « 150 g de pâtes tortiglioni ». Et le matériel de cuisine comme
le papier sulfurisé, ainsi que les en-têtes de section comme « Sauce : », sont marqués facultatifs,
sinon une feuille de papier bloquait une recette entière. Ces deux règles ont fait passer le taux
d'exploitabilité de 89,9 % à 93,3 %.

**Un défaut de conception trouvé par la mesure**: la déduction des tags re-déduisait l'appareil par
mot-clé même quand la source le connaît avec certitude. La plupart des recettes Cookeo ne nomment
pas l'appareil dans leur titre ni dans leurs étapes, donc 210 recettes perdaient leur appareil et
partaient en consolidation pour rien. `deduire` accepte désormais un `appareil_connu`, et une source
dédiée le fournit avec une confiance de 1,0.

**La ligature `œ` n'était pas normalisée**: NFD ne la décompose pas, donc « Œuf », deuxième aliment
le plus fréquent du catalogue avec 517 occurrences, et « Bœuf » ne pouvaient jamais correspondre à
« oeuf » ni « boeuf ». Corrigé dans `normaliser`.

---

## R3. Interprétation des lignes d'ingrédients en français

**Portée**: l'analyseur ne traite que les sources web. Les recettes du catalogue Cookeo
portent des ingrédients déjà structurés et un poids en grammes (R2) et ne passent pas par
lui.

**Constat vérifié**: il n'existe pas de bibliothèque Python mûre pour analyser une ligne
d'ingrédient en français. `ingredient-slicer` est à base de règles, mais anglophone. Les deux
implémentations francophones trouvées sont en JavaScript : `@magrinj/parse-ingredients`, qui gère
une locale `fr` et restitue quantité, unité, ingrédient et article pour une ligne comme
« 1 c. à café de basilic », et `recipes-parser`, à base de grammaire PEG.

**Décision**: écrire l'analyseur en Python, à base de règles, sur le patron dominant des sources
francophones `[quantité] [unité] [de|d'] [libellé]`, avec une table d'unités et d'abréviations
françaises maintenue dans le dépôt (`c. à soupe`, `c. à café`, `cl`, `pincée`, `gousse`, `botte`,
`sachet`, `tranche`, et les quantités sans unité). Les fractions unicode et les intervalles
(« 2 à 3 ») sont traités explicitement. Toute ligne non reconnue part en file de consolidation
(FR-002, FR-008) plutôt que d'être devinée.

**Rationale**: le principe III interdit un LLM sur le chemin critique, et le principe II interdit un
coût au jeton en runtime ; un analyseur par règles est donc la seule option de runtime. Le patron
français est beaucoup plus régulier que l'anglais, ce qui rend les règles viables. Un pont Node vers
`@magrinj/parse-ingredients` ajouterait un runtime entier à l'image de l'add-on pour une table
d'unités que l'on peut porter.

**Alternatives écartées**: pont Node (poids de l'image, deuxième runtime à maintenir sur un N100) ;
modèle local de type Ollama sur le Beelink (principe technique acceptable mais CPU partagé avec la
domotique, voir contrainte du plan) ; appel LLM en runtime (principes II et III).

**À vérifier au premier jet**: le taux de reconnaissance sur un échantillon de vingt recettes
réelles par source. C'est ce taux qui détermine le volume de la boucle de consolidation, donc la
charge manuelle réelle du dispositif. En dessous de 85 %, la table d'unités ou le patron doit être
revu avant d'aller plus loin.

---

## R4. Conversion et agrégation des unités

**Décision**: convertir avec `pint` à l'intérieur des familles dimensionnelles (masse, volume), et
refuser toute conversion entre familles ou vers les unités de dénombrement (`gousse`, `pincée`,
`tranche`, `sachet`), qui restent sur des lignes distinctes du même ingrédient canonique (FR-029).

**Rationale**: `pint` porte déjà le système d'unités et la vérification dimensionnelle ; écrire une
table de conversion maison reviendrait à le réimplémenter en moins sûr. Convertir un volume en masse
exige une densité par ingrédient, donnée que le projet n'a pas et qui n'est pas dans son périmètre.

**Alternatives écartées**: table de conversion maison ; densités par ingrédient (hors périmètre,
proche du chantier nutritionnel déjà exclu).

---

## R5. Détermination de l'appareil de cuisson

**Décision**: déduire l'appareil par règles sur les étapes et le titre, dans un ordre de priorité
fixe, avec un score de confiance. Mots-clés du multicuiseur (`cookeo`, `autocuiseur`,
`multicuiseur`, `cocotte-minute`, `sous pression`), de la friteuse à air (`airfryer`,
`air fryer`, `friteuse à air`, `à air chaud`), du four (`four`, `préchauffer`, `th.`, `180 °C`),
et de la poêle ou de la plaque par défaut. Une recette dont aucun indice ne ressort part en file de
consolidation plutôt que d'être classée par défaut.

**Rationale**: `equipment()` et `cooking_method()` de `recipe-scrapers` ne sont pas garantis par
source (R1), donc le plan ne peut pas s'y adosser. Le vocabulaire est petit et stable, ce qui rend
les règles fiables là où elles s'appliquent, et le reste part en consolidation, conformément au
principe III qui veut que seules des recettes résolues alimentent la génération.

**Alternatives écartées**: s'appuyer sur `equipment()` seul (couverture non garantie) ; classement
par défaut sur « poêle » en l'absence d'indice (fausserait les quotas de FR-017 sans que ça se voie).

**À vérifier au premier jet**: la fiabilité du classement sur un échantillon étiqueté à la main.
Critère de succès SC-003 : la cible de répartition tenue à un repas près sur sept.

---

## R6. Écriture dans la liste de courses de Home Assistant

**Décision**: l'add-on appelle l'API Core via le proxy du Superviseur, sur
`http://supervisor/core/api/services/todo/add_item`, avec l'en-tête
`Authorization: Bearer ${SUPERVISOR_TOKEN}`, et `homeassistant_api: true` dans son `config.yaml`.
La lecture des éléments existants (nécessaire à FR-032, l'ajout sans écrasement) passe par le proxy
WebSocket `ws://supervisor/core/websocket`, avec `todo.get_items` et `return_response: true`.

**Rationale**: c'est le mécanisme documenté de communication add-on vers Core, déjà utilisé par
Basket Live. L'action `todo.add_item` prend `item`, et optionnellement `description`, `due_date` ou
`due_datetime`.

**À vérifier sur l'instance**: `todo.get_items` est une action à réponse. Le proxy REST du
Superviseur accepte en principe une réponse d'action, mais Basket Live n'en fait pas usage : le
chemin WebSocket est retenu comme chemin principal, et un repli REST sera testé au premier jet.

**Alternatives écartées**: créer un jeton d'accès longue durée dédié (un secret de plus dans les
options de l'add-on, alors que `SUPERVISOR_TOKEN` est fourni) ; publier la liste de courses comme
entité MQTT maison (perdrait le cochage natif et l'intégration dans l'app HA, exigés par FR-031).

---

## R7. Pile technique de l'add-on

**Décision**: Python asyncio, `aiohttp` pour le client HTTP et pour le serveur de la web UI en
ingress, `aiomqtt` 2.x pour la publication des entités, image de base Home Assistant, état persistant
dans `/data`. Modules séparés sur le patron de Basket Live : `main.py` (orchestration), `web.py`
(API et ingress), `sources/` (un adaptateur par source), `extraction.py`, `ingredients.py`
(analyseur et vocabulaire), `tags.py`, `generateur.py`, `courses.py`, `bus.py` (MQTT), `stockage.py`.

**Rationale**: identique à Basket Live, qui tourne en production sur la même instance. Une seconde
pile (FastAPI, uvicorn) n'apporterait rien ici et ajouterait des dépendances sur un N100 qui sert
aussi la domotique.

**Alternatives écartées**: FastAPI et uvicorn (validation de schémas gratuite, mais poids et
dissonance avec l'add-on existant) ; front en framework compilé (chaîne de build à maintenir pour
cinq écrans).

---

## R8. Stockage

**Décision**: SQLite dans `/data/cook-mission.db`, accès par `aiosqlite`. Le vocabulaire
d'ingrédients et les tables de règles sont par ailleurs versionnés en JSON dans le dépôt, et chargés
au démarrage ; la base ne contient que ce qui vient des sources et l'historique d'usage. Le vocabulaire
initial est amorcé par le dictionnaire `food.key` du catalogue Cookeo (R2), ce qui évite de le
construire à la main.

**Rationale**: la séparation répond au principe IV (le contenu moissonné reste hors git) tout en
gardant dans le dépôt ce que la consolidation produit et qui a de la valeur durable, à savoir le
vocabulaire. Les requêtes du générateur (filtres par tag, exclusions, fenêtre de non-répétition) sont
des requêtes relationnelles simples, bien servies par SQL et mal servies par un fichier JSON unique
comme celui de Basket Live, dont le volume est d'un ordre de grandeur inférieur.

**Alternatives écartées**: `etat.json` sur le patron de Basket Live (relecture intégrale à chaque
requête pour quelques centaines de recettes et un historique) ; base externe (dépendance de plus sur
l'hôte).

---

## R9. Algorithme de génération sous contraintes

**Décision**: recherche gloutonne avec retour arrière et redémarrages aléatoires à graine fixable.
Contraintes dures appliquées en filtre d'éligibilité (exclusions des convives présents, état
exploitable, non-répétition, pas deux fois le même appareil d'affilée). Contraintes souples traitées
par score (atteinte des quotas par appareil, plafonds d'équilibre, ingrédients aimés). En cas
d'échec, relâchement dans un ordre déclaré et stable : d'abord la fenêtre de non-répétition, puis
les plafonds d'équilibre, puis les quotas d'appareil, jamais les exclusions.

**Rationale**: le problème est de taille minuscule (quelques centaines de candidats, sept places),
donc un solveur de programmation par contraintes comme OR-Tools serait disproportionné et pèserait
sur l'image et le CPU. La graine fixable rend le générateur testable à données constantes, ce que le
workflow de développement exige.

**Alternatives écartées**: OR-Tools ou `python-constraint` (poids, surdimensionnement) ; tirage
aléatoire simple avec rejet (aucune garantie de terminaison utile quand le stock est juste).

**Point de conception à retenir**: l'ordre de relâchement est une donnée du contrat, pas un détail
d'implémentation, parce que FR-021 oblige le système à déclarer ce qu'il a relâché.

---

## R10. Boucle de consolidation hors runtime

**Décision**: l'add-on expose les lignes non résolues sous forme d'un fichier d'export groupé
(`/data/consolidation/lot-<date>.json`, également téléchargeable depuis la web UI), que Francis
traite dans une session Claude, et dont il réimporte le résultat par la web UI. Le résultat enrichit
le vocabulaire versionné du dépôt (R8), donc une formulation n'est traitée qu'une fois (FR-009).

**Rationale**: c'est la seule forme qui respecte à la fois le principe II (aucun coût au jeton) et
le principe III (aucun LLM en runtime), tout en gardant le résultat durable. Le regroupement par
lot répond à l'exigence de FR-008 de ne pas présenter les lignes recette par recette.

**Alternatives écartées**: appel API direct depuis l'add-on (principe II, plan Pro sans API
incluse) ; `conversation.process` de HA (aucun agent conversation configuré sur l'instance au
04/12/2026) ; modèle local sur le Beelink (CPU partagé avec la domotique).

**Risque assumé**: le dispositif dépend d'un geste humain périodique, dont le volume est
toutefois limité à la portion web du stock depuis la révision de R2. FR-035 impose l'alerte avant
épuisement, et SC-008 fixe la cible d'une consolidation mensuelle suffisante.

---

## R11. Cadence et robustesse face aux protections anti-bot

**Décision**: un adaptateur par source, chacun avec sa propre cadence configurable, un en-tête
`User-Agent` identifiant l'add-on et son dépôt, le respect du `robots.txt` vérifié au démarrage de
chaque campagne, un `Retry-After` honoré, et une désactivation automatique de la source après trois
échecs consécutifs, signalée dans la web UI. Aucun contournement, aucune rotation d'adresse, aucun
navigateur piloté.

**Rationale**: principe IV, sans aménagement, pour les sources web. Le catalogue Cookeo est une
API privée et non un site moissonné : aucun `robots.txt` ne s'y applique, et son adaptateur se
règle sur la cadence de 0,35 s retenue par `tools/cookeo_catalog.py`.

**Constat du 04/12/2026**: l'en-tête `User-Agent` identifiant n'est pas seulement une exigence du
principe IV, c'est aussi ce qui débloque la plateforme SEB, derrière Cloudflare (voir R2). Les deux
contraintes pointent dans le même sens, ce qui est confortable mais fortuit : la règle Cloudflare
pourrait changer sans préavis, et le coupe-circuit à trois échecs consécutifs est là pour ça.

**Constat non résolu**: l'accessibilité de Marmiton depuis le Beelink n'a pas pu être établie. Les
requêtes émises depuis les environnements de cette session, qui passent par des mandataires, sont
refusées, ce qui ne dit rien de ce que verra l'instance. Le test appartient au premier jet, et le
repli décidé pendant le cadrage s'applique si la source refuse : bascule sur 750g et CuisineAZ,
étendue à `cuisine.journaldesfemmes.fr` et `recette.plus` découvertes en R1.

---

## R14. Énumération des recettes sur un catalogue web (04/12/2026)

**Décision**: énumérer par les **sitemaps que le site déclare dans son `robots.txt`**, et ne
retenir que les URL qui y figurent, filtrées par un motif de page de recette propre à chaque site.
L'add-on ne fabrique jamais une URL de recette. Un site qui ne déclare aucun sitemap voit
`/sitemap.xml` essayé une fois, puis n'est pas moissonnable, et la source le dit.

**Rationale**: un sitemap est publié par le site à destination des robots, c'est donc le canal
prévu pour ce qu'on fait, et `RobotFileParser.site_maps()` le donne déjà puisque le `robots.txt`
est lu de toute façon (principe IV). Les deux alternatives supposaient d'écrire un parseur de pages
de listing par site, ce que R1 a écarté pour coût de maintenance, ou d'interroger le moteur de
recherche interne de chaque site, qui n'est ni documenté ni stable. Construire des URL par motif
reviendrait à frapper au hasard chez un tiers et à produire du bruit de 404 : exclu par le
principe IV.

Les fichiers sitemap sont souvent servis en `.xml.gz`, et un `sitemapindex` renvoie vers des
sitemaps enfants : les deux cas sont traités. Le parcours est borné à 200 fichiers, et la campagne
ferme le générateur dès son objectif atteint, donc la charge imposée au site reste proportionnelle
au besoin.

**Non vérifié depuis l'environnement de développement**: les motifs d'URL de recette des cinq
sites. Ni la VM de développement ni les outils de récupération de pages n'atteignent ces hôtes
d'ici. Les motifs sont donc déclarés comme **données** dans `cook_mission/app/sources/<site>.py`,
chaque source journalise le nombre d'URL retenues et rejetées, et un motif qui ne retient rien
émet un avertissement nommant le fichier à corriger. `tools/sitemap_sonde.py` fait la vérification
en une commande depuis une machine qui a le réseau.

**Alternatives écartées**: parseurs de pages de listing par site (coût de maintenance, R1) ;
moteur de recherche interne par appareil (non documenté, instable, et le ciblage par appareil n'est
pas exigé des catalogues généralistes, qui servent un objectif commun) ; construction d'URL par
motif (principe IV).

### Mesure du 04/12/2026 sur les cinq sites

Relevé par `tools/sitemap_sonde.py`, agent `CookMission/0.2.0`, cadence 3 s. Les `robots.txt` des
cinq sites répondent 200 : aucun ne nous refuse.

| Source | Plan des recettes | Volume observé | Verdict |
|---|---|---|---|
| CuisineAZ | `/xml/sitemap.xml` → 10 plans `sitemap-cuisineaz-recette-1..10.xml` | 10 000 URL par plan, 10 000 retenues, 0 rejetée | le mieux structuré et le plus volumineux |
| Recette Plus | `news_pages.xml` | 12 849 URL, 12 513 retenues | catégorise par moment du repas, et porte des recettes airfryer |
| Marmiton | `wsitemap_recipes_index.xml` → 9 plans `wsitemap_recipes_1..9.xml` | 5 000 URL par plan, 5 000 retenues, 0 rejetée | motif et filtre corrigés, puis vérifiés |
| Journal des femmes | `?code=cuisine_jdf_recipe` en `type=last`, `page=1`, `page=2` | 6 URL sur `type=last` | fonctionne, pas de scraper dédié |
| 750g | aucun | — | **écarté**, `actif=False` |

Quatre corrections en découlent, et trois d'entre elles portaient sur des suppositions fausses.

**Le filtre de plans est devenu une liste blanche, et il est obligatoire.** Chez Marmiton, le plan
des recettes s'appelle `wsitemap_recipes_index.xml`, en anglais : une liste noire écartant
`news`, `articles`, `images` et `videos` laissait passer les plans de tags, de sections, de pages
supprimées en 410 et du forum. La sonde a ainsi lu le plan des tags, n'y a trouvé aucune recette,
et conclu à tort que le motif était faux. Un test vérifie désormais que chaque catalogue actif
déclare un filtre.

**Marmiton**: `recette[_-]` retenait des articles éditoriaux publiés sous `/recettes/`, de la forme
`recette-de-courgette-...-s4115723.html`. Les fiches sont servies sous `recette_<titre>_<id>.aspx`.

**Recette Plus**: le plan est publié sur `www.recette.plus` et non sur l'apex, et les 132 URL
« retenues » étaient des listes de catégories. Le motif exige un segment de fichier sous
`/recettes/`, et le filtre écarte `static_pages.xml` et `category_pages.xml`.

**750g**: le site n'est pas énumérable par la seule voie que l'add-on s'autorise. Les deux façons
d'y arriver quand même seraient de parcourir ses pages de listing, écarté par R1 pour coût de
maintenance, ou de fabriquer des URL par motif, interdit par le principe IV. Le catalogue reste
déclaré avec `actif=False` et la mesure qui l'écarte ; son scraper dédié existe, donc un import
ponctuel par `POST /api/import` fonctionne toujours. Il reste quatre catalogues web, et c'est la
raison pour laquelle il y en avait cinq.

Les URL et les noms de plan mesurés, faux positifs compris, sont figés dans
`tests/unit/test_source_web.py` : une régression d'un motif ou d'un filtre se voit sans accès au
réseau.

**Volume disponible, une fois les quatre catalogues validés** : environ 100 000 fiches chez
CuisineAZ (10 plans de 10 000), 45 000 chez Marmiton (9 plans de 5 000), 12 500 chez Recette Plus,
et un volume modeste au Journal des femmes, auxquelles s'ajoutent les 877 recettes distinctes du
catalogue Cookeo (R13). L'objectif d'amorçage de 200 à 300 recettes est donc très loin d'être une
contrainte de disponibilité : le facteur limitant est la cadence de 3 s par source, soit environ
1 200 fiches par heure sur quatre catalogues en alternance.

**Risque restant, à mesurer après la première campagne réelle**: la part de l'airfryer. Les
catalogues généralistes parlent surtout de four et de poêle, et l'appareil se déduit des étapes
(R5). Si `stock_par_appareil` montre un airfryer famélique face à sa part cible de 0,30, les deux
réponses possibles sont de prioriser les URL dont le slug nomme l'appareil, ce que
`SourceWeb` peut faire sans requête supplémentaire puisque le slug est dans le sitemap, ou de
revoir la part cible. Recette Plus porte des recettes explicitement airfryer, ce qui aide.

---

## R15. Type de plat d'une recette web, et son coût (04/12/2026)

**Constat**: une recette web n'a pas de type de plat natif, là où le catalogue Cookeo le donne par
`courses[].key`. Avec `types_plat_eligibles` à `plat` et `accompagnement` (FR-016b), un
`type_plat` NULL exclut la recette de la génération. Sans traitement, **aucune recette des cinq
catalogues web n'aurait été éligible**, et les quotas de l'airfryer, du four et de la poêle
auraient rempli le stock de recettes inutilisables. Le défaut a été trouvé par le test
d'intégration de l'amorçage web, pas par relecture.

**Décision**: lire `category()` de `recipe-scrapers`, qui expose `recipeCategory` de schema.org, et
la projeter sur l'énumération par une table de libellés francophones comparés sans accent ni casse
(`plat principal`, `entrée`, `apéritif`, `dessert`, `gâteaux`, `accompagnement`, `légumes`...).
Une catégorie absente ou non reconnue laisse `type_plat` à NULL : la recette entre en stock mais
n'est pas proposée en repas.

**Rationale**: `recipeCategory` est du balisage que les sites publient pour les moteurs, donc déjà
là et gratuit. Le repli conservateur sur NULL est cohérent avec FR-016b : une recette de moins vaut
mieux qu'un dessert servi au dîner. Déduire le type de plat des tags (protéine plus féculent égale
plat) serait une inférence que la source n'autorise pas, et c'est exactement le genre de devinette
que la file de consolidation existe pour éviter.

**Mesuré le 04/12/2026** sur trois pages par source, et le résultat a déplacé la conception.

| Source | Pages avec un type de plat exploitable | Libellés rencontrés |
|---|---|---|
| Marmiton | 3/3 | « Dessert », « Plat principal » |
| Recette Plus | 3/3 | « Plat principal » |
| CuisineAZ | 2/3 | « Desserts », « Gateaux Au Yaourt », « Feuilletes » |
| Journal des femmes | 1/3 | « Autre légume rôti au four », « Escalope de veau », « Ravioli » |

Les deux plus gros gisements se comportent donc de deux façons opposées : Marmiton catégorise par
moment du repas, CuisineAZ par type de préparation. Le dispositif doit tenir les deux, et c'est ce
qui a tranché en faveur du vocabulaire plutôt que d'une table dans le code.

Le constat n'est pas que la catégorie manque, c'est que **CuisineAZ et le Journal des femmes
catégorisent par type de préparation, pas par moment du repas**. Une table d'une quinzaine de
libellés génériques ne pouvait pas couvrir cela, et elle n'aurait jamais fini de s'allonger dans
le code.

**Décision révisée**: la table sort du code et entre dans le vocabulaire versionné,
`vocabulaire/regles_tags.json`, section `types_plat` : une centaine de libellés aujourd'hui,
comparés sans accent ni casse, du plus long au plus court, l'ordre de déclaration des types
tranchant à longueur égale. Et surtout, la catégorie brute est désormais **conservée en base**,
`Recette.categorie_source`, même quand elle n'est pas traduisible, avec un compteur
`categories_en_attente` dans `/api/etat` et sur l'écran État.

**Rationale**: c'est exactement le dispositif des lignes d'ingrédients, qui a fait passer le
vocabulaire de 78 à 461 entrées hors runtime. Le texte de la source est immuable et conservé, son
interprétation est du vocabulaire, et ce qui n'est pas interprété est compté et visible plutôt que
deviné. Une catégorie comme « Feuilletés » est d'ailleurs un bon exemple de ce qu'il ne faut pas
trancher à la machine : un vol-au-vent est un plat en Belgique, une bouchée à la reine une entrée
ailleurs. L'espace des libellés de catégorie est bien plus petit que celui des formulations
d'ingrédients, donc la convergence sera rapide.

**Alternative écartée**: déduire le type de plat des tags, par exemple protéine plus féculent égale
plat. C'est une inférence que la source n'autorise pas, et elle produirait silencieusement des
desserts servis au dîner, ce que FR-016b existe pour empêcher.

---

## R16. Arrondi d'achat et garde-manger (mesuré le 05/12/2026)

**Constat**, sur une série de cinq repas servie à un convive, marge 1,25, les trente recettes de
fixture. Rapport entre la quantité achetée après arrondi au `pas_achat` et le besoin réel :

| Ingrédient | Besoin | Achat | Rapport | Catégorie |
|---|---|---|---|---|
| huile d'olive | 9 ml | 500 ml | ×53 | épicerie |
| sauce soja | 9 ml | 250 ml | ×27 | épicerie |
| crème fraîche | 63 ml | 200 ml | ×3,2 | produit laitier |
| boulgour | 78 g | 250 g | ×3,2 | féculent |
| champignon | 141 g | 250 g | ×1,8 | légume |
| poulet | 313 g | 400 g | ×1,3 | viande |
| bœuf | 188 g | 200 g | ×1,1 | viande |

Quatre lignes sur seize gonflent le besoin d'un facteur 3 ou plus, et les deux pires sont des
produits d'épicerie. Les viandes et les légumes se comportent exactement comme l'arrondi le veut,
entre ×1,1 et ×1,8 : le mécanisme n'est pas en cause, FR-030 est correctement implémenté.

Deux cas voisins apparaissent aussi : « miel 9,4 ml » et « paprika 1,6 ml », mesurés en volume
parce que la recette dit « 2 cuillères à soupe ». Leur `unite_achat` étant le gramme, aucun arrondi
ne s'applique et la liste affiche un volume que personne ne va acheter.

**Le problème n'est pas l'arrondi, c'est que ces ingrédients sont déjà dans le placard.** Une
liste de courses hebdomadaire qui demande une bouteille d'huile d'olive parce qu'un plat en
réclame deux cuillères est juste au sens du contrat et fausse au sens de l'usage.

**Arbitrage en attente de Francis.** Proposition : un drapeau `garde_manger` dans le vocabulaire,
vrai par défaut pour les catégories `epicerie` et `aromate`, qui fait figurer ces lignes sur la
liste **sans arrondi et marquées à vérifier**, avec le besoin réel plutôt qu'un conditionnement.
Elles restent visibles, parce qu'un placard se vide, mais elles ne dictent plus un achat. La
variante est de les exclure complètement de la publication, au risque d'oublier le jour où il n'y
a plus de sauce soja.

C'est une modification du périmètre de FR-030, donc elle ne sera pas faite sans arbitrage.

---

## R12. Tests

**Décision**: `pytest` avec `pytest-timeout`, sur le patron de Basket Live. Trois niveaux :
unitaires sur l'analyseur d'ingrédients, le classement par tags, la conversion d'unités et
l'agrégation des courses ; contractuels sur l'API HTTP de la web UI et sur la découverte MQTT ;
intégration sur le générateur, à base de recettes de fixture écrites à la main, avec graine fixée et
sans réseau. Les fixtures HTML par source sont figées dans le dépôt pour tester les adaptateurs sans
requête.

**Rationale**: le workflow de la constitution exige une couverture de l'analyseur et du générateur à
données fixes et sans réseau. Les fixtures HTML figées sont la seule façon de tester un adaptateur
sans solliciter la source, donc sans entrer en tension avec le principe IV.

**Révision au 04/12/2026**: les fixtures web ne sont pas des copies de pages. Elles sont écrites à
la main sous un hôte `exemple.test` : un `sitemapindex` et un `urlset` conformes à sitemaps.org
0.9, et une page portant un JSON-LD `schema.org/Recipe` valide, avec et sans `recipeCategory`.
C'est ce balisage que les cinq catalogues exposent, donc le test porte sur le contrat réel sans
redistribuer le contenu de personne, et la tension avec le principe IV disparaît. Les fixtures du
catalogue Cookeo restent des fiches réelles réduites aux champs lus par l'adaptateur.

La contrepartie est assumée : une fixture synthétique ne détecte pas un changement de structure
chez une source réelle. C'est le rôle de `tools/sitemap_sonde.py`, lancé à la demande depuis une
machine qui a accès au réseau, et non celui de la suite de tests, qui doit rester hors ligne.
