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

**Point de vigilance**: une fixture HTML figée est une copie d'une page de la source. Elle reste
dans le dépôt public, ce qui touche au principe IV. Les fixtures doivent être réduites au seul bloc
JSON-LD nécessaire au test, et non à la page entière.
