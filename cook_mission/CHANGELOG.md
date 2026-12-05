# Changelog

Toutes les versions de l'add-on Cook Mission. Le contenu de la version installee est affiche par
le Superviseur au moment de la mise a jour. Ce fichier suit le `CHANGELOG.md` de la racine ; un
test de contrat verifie que les deux documentent la version en cours.

### A renseigner avant de demarrer

- `cookeo_apikey` : voir `docs/api-cookeo-seb.md`. Jamais stockee dans le depot.
- `todo_entity_id` : la liste de courses cible. Par defaut `todo.liste_dachats`.

### Prerequis

Mosquitto en service et integration MQTT configuree. Une liste de courses existante de type
`todo`. Image de base `ghcr.io/home-assistant/base-python:3.14-alpine3.24`, avec un `FROM` fixe :
depuis Supervisor 2026.04.0 la variable `BUILD_FROM` n'est plus fournie par le Superviseur.

## 0.9.0

- Refonte des cinq onglets de Cook Mission avec une mise en page adaptée à la largeur de l'écran,
  du texte blanc sur fond sombre et un focus clavier visible.
- L'écran Génération présente les convives et les repas proposés sous forme de cartes.

## 0.8.0

Le vocabulaire survit enfin aux mises à jour, et deux catégories manquaient.

- **Le vocabulaire ne vit plus dans l'image.** Il était écrit dans
  `/opt/cook_mission/vocabulaire`, à l'intérieur de l'image de l'add-on : chaque mise à jour
  reconstruit l'image, donc effaçait tout le travail de consolidation. Le README, le contrat et le
  guide d'initialisation affirmaient le contraire. Il vit maintenant sur `/data/vocabulaire`, et le
  dossier livré avec l'image n'en est plus que la base : au démarrage, les entrées livrées qui
  manquent à la copie locale y sont versées, et aucune entrée locale n'est jamais écrasée. Un
  libellé de catégorie déjà attribué localement à un autre type est laissé où il est.
- **Type de plat `boisson`**, pour les cocktails et les citronnades que les catalogues publient.
  Élargir une énumération `CHECK` demande de reconstruire la table : la reconstruction se décide
  sur le schéma réellement stocké, coupe les clés étrangères le temps de l'opération, sans quoi le
  `DROP TABLE` déclencherait les `ON DELETE CASCADE` des lignes d'ingrédients et de l'historique,
  et vérifie `foreign_key_check` avant de valider. Éprouvée sur une réplique de 250 recettes.
- **Appareil `sans_cuisson`**, part nulle et inactif, pour les salades composées, tartares et
  carpaccios : sans appareil une recette n'est pas composable, et ces plats n'en ont pas. Les
  appareils livrés par une nouvelle version sont désormais ajoutés aux bases déjà installées, à
  part nulle, pour ne pas rompre la somme à 1 des parts actives.
- **Les tags d'un lot sont validés avant écriture.** Un appareil ou un type de plat hors
  énumération levait une `IntegrityError` non rattrapée et faisait échouer l'import entier ; il est
  maintenant rejeté ligne à ligne, avec les valeurs admises dans la raison, et le reste du lot
  passe.
- Le drapeau `garde_manger` fourni dans un lot est écrit dans le vocabulaire quand il contredit le
  défaut de sa catégorie.
- Au démarrage, les libellés de catégorie livrés avec la version sont appliqués aux recettes déjà
  en stock : une recette ne reste pas « à traduire » alors que le vocabulaire sait la classer.
- Libellés de `boisson` livrés : cocktail, mocktail, smoothie, limonade, citronnade, milkshake,
  infusion, thé glacé, punch, sangria, sirop, jus de fruits, liqueur, apéritif sans alcool.

## 0.7.2

Rattrapage des bases estampillees trop tot.

- `user_version` etait ecrit a `VERSION_SCHEMA` a la fin de chaque demarrage, qu'une migration ait
  abouti ou non. La 0.7.0 a donc enregistre les bases en version 6 sans leur avoir ajoute
  `convive.exclusions_strictes`, et la 0.7.1, corrigee, ne trouvait plus aucun intervalle a
  parcourir : la colonne restait absente demarrage apres demarrage.
- Une passe de rattrapage rejoue maintenant tous les `ALTER TABLE ... ADD COLUMN` encore
  manquants, quelle que soit l'estampille. L'etat reel des colonnes l'emporte sur `user_version`,
  qui redevient une optimisation. Les instructions qui ne sont pas des ajouts de colonne restent
  hors de cette passe, ou les rejouer serait faux.
- Rien a faire sur une base touchee : la colonne est ajoutee au demarrage suivant, avec une ligne
  d'avertissement dans le journal.

## 0.7.1

Correction d'une migration qui ne s'appliquait pas.

- La migration qui ajoute `convive.exclusions_strictes` etait indexee sur la version 5 au lieu de
  la version 6. Les cles de `MIGRATIONS` sont des versions **cibles** : une base deja en version
  5, c'est-a-dire toute instance ayant tourne en 0.6.0, sautait l'`ALTER TABLE` et echouait sur
  « table convive has no column named exclusions_strictes ». Le test de migration couvre
  maintenant toutes les versions de depart, et non la seule qui passait.

## 0.7.0

Les décisions du 5 décembre, après relecture des règles par Francis.

- **Garde-manger hors de la liste de courses.** Les ingrédients d'épicerie et les aromates ne sont
  plus publiés : ils apparaissent à part dans l'écran, avec leur besoin réel et un bouton
  « ajouter » par ligne. La liste demandait 500 ml d'huile d'olive pour un besoin de 200 ml,
  puisqu'elle arrondissait au conditionnement du magasin un produit déjà dans le placard. Un
  ingrédient peut contredire sa catégorie par le drapeau `garde_manger` : les aromates frais, le
  tofu, les laits végétaux et le vin restent des achats.
- **Un poisson par semaine au maximum.** Le plafond `poissons_max` encadre par le haut ce que
  `poissons_min` encadrait par le bas. Le repas sans viande garde son minimum et n'a pas de
  plafond haut, il peut arriver aussi souvent que le stock le permet.
- **Les plafonds réglés atteignent enfin la composition.** Ils étaient écrits en base et exposés
  dans l'écran, mais les deux points d'entrée de la génération ne les lisaient pas : une valeur
  changée dans l'écran ne changeait rien. `_parametres_de_composition` est maintenant la seule
  source des plafonds, des types de plat admis et de la fenêtre, pour le lancement comme pour le
  remplacement d'un repas refusé.
- **Pénalité de durée.** Au delà de la durée de confort (30 min par défaut, réglable, 0 pour
  désactiver), une recette recule dans l'ordre de préférence, proportionnellement au dépassement
  et au plus du poids d'une protéine neuve. Contrainte souple et non plafond dur : un plafond
  aurait vidé le stock éligible sans le dire. Une durée inconnue ne vaut aucune pénalité.
- **Classement des catégories de source depuis l'écran.** Les libellés que le vocabulaire ne sait
  pas traduire s'affichent dans l'écran Consolidation avec quatre boutons. Le choix est écrit dans
  `vocabulaire/regles_tags.json`, le vocabulaire du processus est rechargé, et les recettes qui
  attendaient cette traduction sont classées sur le champ, sous-chaînes comprises. Un libellé déjà
  pris par un autre type est refusé, un rejeu ne change rien.
- **Notifications réduites à deux.** La liste de courses publiée part aux deux parents via
  `script.notifier_les_parents`, le stock bas à Francis seul. Les autres événements continuent d'alimenter les capteurs sans réveiller
  personne.
- **Deux tags structurants au lieu de cinq.** Seuls l'appareil et la protéine conditionnent la
  composition : ils portent la répartition par appareil et les règles de succession. Le féculent,
  le légume et la friture ne pèsent que dans l'ordre de préférence, où leur absence ne vaut
  simplement aucun point. Les exiger mettait en consolidation des recettes parfaitement
  composables.
- **Plancher de la fenêtre de non-répétition**, 7 jours par défaut, réglable. La fenêtre de 28
  jours cède au premier relâchement, le plancher ne cède jamais : « on peut assouplir, mais pas
  dans la semaine. »
- **Exclusions non strictes.** Un convive peut porter `exclusions_strictes = 0` : ses exclusions
  font alors reculer fortement la recette dans l'ordre de préférence sans l'écarter. C'est le
  réglage des enfants. Une exclusion stricte d'un autre convive sur le même ingrédient reprend le
  dessus. Schéma en version 6, migration par `ALTER TABLE`, les convives existants restent
  stricts.
- **Parts cibles par défaut révisées** : Cookeo 30 %, airfryer 30 %, poêle et plaque 15 %,
  micro-ondes 15 %, four 10 %. Le micro-ondes devient actif.
- **Les restes ne sont plus gérés** : `marge_restes` vaut 1,0 par défaut. Le mécanisme reste là,
  réglable jusqu'à 2,0, mais la liste de courses n'inflate plus les quantités.
- `docs/initialisation.md` : la mise en route pas à pas, de l'installation à la première liste
  publiée, avec la vérification de chaque étape.
- Pilotage HA : `input_number.cook_mission_duree_confort` et son automatisation de réglage.

## 0.6.0

Entretien du stock, et finitions.

- Boucle de consolidation : export d'un lot des lignes que les règles n'ont pas comprises, avec
  les lignes identiques regroupées en une entrée portant toutes leurs références. C'est ce qui fait
  décroître la charge : une formulation ne se traite qu'une fois pour toutes les recettes qui
  l'emploient.
- Réimport d'un lot traité : les nouvelles entrées sont écrites dans les fichiers de
  `cook_mission/vocabulaire/`, donc commitables et survivant à une réinstallation. Un lot dont une
  entrée est invalide est appliqué partiellement, les autres passent. Une formulation déjà
  attribuée à un autre ingrédient est rejetée sans arbitrage. Le rejeu du même fichier ne crée ni
  doublon ni seconde résolution. Un tag humain porte une confiance pleine.
- Préchauffage de fond : complète le stock entre deux usages, seulement quand le stock éligible est
  sous le confort, et **cède la main** à toute action. Une génération demandée pendant un
  préchauffage l'interrompt au lieu de recevoir un 409.
- Alerte de stock : l'événement `alerte_stock` part quand le stock passe sous le seuil, au moment
  où le stock bouge, et pas à chaque reconnexion MQTT.
- Écran Consolidation : compteurs en attente, export, téléchargement, dépôt du fichier complété,
  compte rendu des rejets.
- Test de non-régression hors ligne : la résolution de noms est coupée pendant une génération, une
  validation et une publication. Une seule tentative de sortie fait échouer le test.
- Test d'absence de secret : un motif de clé dans un fichier versionné fait échouer la suite.
- `docs/mesures.md` : génération de 7 repas sur 250 recettes en 2 ms, add-on sous 80 Mo tout
  chargé. Les cibles de 30 s et de 256 Mo sont dépassées de deux ordres de grandeur.
- README complété : installation pas à pas, usage par écran, prérequis.

## 0.5.0

Réglages, convives et pilotage depuis Home Assistant.

- Préférences par convive en slugs canoniques, avec autocomplétion sur le vocabulaire : taper
  « escalope » trouve le blanc de poulet. Un slug inconnu est rejeté et nommé, et rien n'est écrit
  quand une partie de la saisie est rejetée. Un même ingrédient ne peut être à la fois aimé et
  exclu, et une saisie remplace une préférence issue d'un refus.
- Déclaration des convives : `PUT /api/convives/{slug}`, hors contrat d'origine mais nécessaire
  pour qu'il y ait des convives dont régler les goûts.
- Parts cibles des appareils modifiables, avec refus en 422 si la somme des actifs ne vaut pas 1.
  Un refus ne laisse pas la base à moitié modifiée.
- Réglages persistés : les options de `config.yaml` servent de valeur initiale, la base ne porte
  que ce qui a été changé dans l'interface, et une option jamais touchée continue de suivre la
  configuration de l'add-on. Schéma de base en version 5.
- Diagnostic des exclusions bloquantes : quand la série n'aboutit pas, l'add-on nomme les
  exclusions responsables et combien de recettes chacune écarte, au lieu de dire « stock
  insuffisant » (FR-015).
- Écran Préférences : convives, goûts, parts cibles, réglages généraux.
- `homeassistant/packages/cook-mission.yaml` : aides de réglage synchronisées vers l'add-on par
  le sujet de commande, script de génération, et une automatisation qui notifie Francis sur chaque
  événement de l'add-on. Le sens des réglages est unique, de Home Assistant vers l'add-on, pour
  qu'aucune boucle de retour ne s'installe.
- `homeassistant/dashboard-cook-mission.yaml` : vues État, Menus et Courses, tous les templates
  traitant `unknown` et `unavailable`.

## 0.4.0

Liste de courses, de la série validée à la liste cochable dans Home Assistant.

- Agrégation par ingrédient canonique et par unité, avec conversion `pint` à l'intérieur d'une
  famille dimensionnelle. Masses et volumes ne se mélangent pas, faute de densité par ingrédient,
  et un dénombrement ne se convertit jamais : une gousse d'ail n'est ni un gramme ni un millilitre.
- Mise à l'échelle dans l'ordre : division par le rendement de la recette, multiplication par les
  convives et la marge de restes, puis arrondi au pas d'achat. L'arrondi vient après l'agrégation,
  sinon deux apports de 300 g de riz feraient acheter un kilo au lieu de 750 g.
- Le poids normalisé fourni par le catalogue Cookeo prime sur quantité et unité.
- `POST /api/series/{id}/valider` : fige la série, écrit l'historique qui alimente la fenêtre de
  non-répétition, produit les lignes de courses et les publie. Une série validée est immuable.
- Publication dans l'entité `todo` sans effacer ni redoubler : la liste est lue avant d'être
  écrite, un élément déjà présent et non coché est laissé tel quel, un élément coché est republié.
  Une ligne en échec n'arrête pas les autres, et `POST /api/series/{id}/courses/publier` rejoue ce
  qui manque.
- `GET /api/series/{id}/courses`, trié par rayon de magasin puis libellé.
- Écran Génération : validation, liste de courses par rayon, état de publication par ligne.
- Événements `serie_validee` et `courses_publiees`.
- Vocabulaire : la chapelure n'est plus une formulation du pain, elle a son entrée propre. Une
  liste qui demandait « Pain 25 g » pour de la panure.

## 0.3.0

Génération de séries de repas.

- Générateur sous contraintes : recherche gloutonne avec retour arrière et redémarrages à graine
  fixée, donc une série est reproductible. Contraintes dures en filtre (exclusions des convives,
  type de plat éligible, fenêtre de non-répétition, pas deux fois le même appareil ni la même
  protéine d'affilée), contraintes souples par score (parts cibles des appareils, plafonds
  d'équilibre, ingrédients aimés).
- Relâchement par niveaux dans l'ordre contractuel : fenêtre de non-répétition, puis plafonds
  d'équilibre, puis règles de succession. Les exclusions ne sont jamais relâchées, et seuls les
  relâchements qui ont servi sont déclarés.
- Routes `POST /api/series`, `GET /api/series/{id}`, `POST /api/series/{id}/repas/{rang}/refus`,
  `POST /api/series/{id}/preferences/confirmer`, `GET /api/convives`.
- Refus par repas avec motif ; le remplaçant répond au motif invoqué et tient face à ses deux
  voisins. Un refus d'ingrédient propose une exclusion pour le convive concerné, et seule la
  confirmation l'écrit.
- Écran Génération : choix du nombre de repas et des convives, proposition avec appareil,
  protéine et durée, refus motivé par repas, relâchements affichés.
- Capteur `sensor.cook_mission_serie` avec ses attributs, et commande MQTT `generer`.
- Convive « Le foyer » semé à la première installation, sans quoi aucune génération n'était
  possible avant d'avoir déclaré des personnes.
- Le tag `frit` porte sur l'aliment et non sur l'appareil : une friteuse à air n'est pas une
  friture, et le plafond de fritures entrait en collision avec sa part cible.
- Correction de l'analyseur d'ingrédients : « 1 bouillon cube » perdait son ingrédient, le mot
  « cube » étant lu comme unité.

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
