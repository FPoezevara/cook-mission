# Cook Mission — Dossier de transmission UI/UX

**Statut : conception en cours, charte graphique non validée.**  
**Référence :** captures de Cook Mission v0.8.0, schéma 6, du 5 décembre 2026.  
**Destinataire :** session disposant de l'accès au dossier `cook-mission`.

## 1. Mandat et garde-fous

L'utilisateur souhaite une refonte exclusivement graphique et ergonomique de son application Home Assistant Cook Mission, moderne, ludique, familiale et efficace, cohérente avec son dashboard principal, ManoirQuest et Basket Live.

**Ne pas coder ni modifier le dépôt avant validation explicite de la charte et des maquettes finales par l'utilisateur.** Les choix A/B ci-dessous sont acquis, mais ne constituent pas une autorisation de développer.

Une fois autorisé : intervenir exclusivement sur la présentation et la navigation existante. Ne pas modifier le moteur, les règles de génération, les algorithmes, les sources, les classifications, les données, le vocabulaire, les schémas, les API ou les traitements d'import/export. Ne pas introduire de fonctionnalités métier, de gamification persistante, de dépendances externes ou de récupération de photos sans accord. Conserver les commandes, états, permissions et comportements existants. Ne jamais corriger silencieusement les incohérences apparentes des données.

La première session n'a pas eu accès au dossier source. Les spécifications sont basées sur les captures et les décisions de design. La session destinataire doit commencer par une inspection en lecture seule des vues, composants, styles, thèmes, ressources et interactions réelles, notamment des parties non visibles dans les captures. Signaler les différences avant implémentation.

## 2. Décisions utilisateur

| Onglet | Variante retenue | Intention |
|---|---|---|
| État | A — Centre de contrôle | Vue compacte et opérationnelle |
| Stock | A — Bibliothèque de recettes | Liste dense, recherche et filtres |
| Génération | B — À table ! | Cartes de repas chaleureuses et familiales |
| Préférences | A — Paramétrage centralisé | Réglages structurés, efficaces |
| Consolidation | A — Administration technique | Actions de maintenance accessibles |

**Exigence explicite : police blanche lorsque le fond est sombre.** Employer du blanc pour tout texte sur ces surfaces, y compris les libellés, métadonnées, valeurs, états, liens, onglets inactifs et textes d'aide. Différencier la hiérarchie par la taille, la graisse, les espacements et les pictogrammes, non par du texte gris peu lisible. Réserver les couleurs aux accents, pictogrammes, fonds, barres et bordures. Sur un bouton clair ambre, le texte sombre est acceptable pour le contraste. Sur une surface sombre, le texte reste blanc même pour un statut coloré ; associer une icône et un libellé explicite. Les états désactivés doivent rester lisibles et distincts.

## 3. Charte proposée (à faire valider)

### Références et identité

- Dashboard Home Assistant : fond multicolore sombre violet/prune, halos bleu pétrole et rouge bordeaux, surfaces sombres translucides, coins arrondis.
- ManoirQuest : cartes de tâches, bordures fonctionnelles colorées, densité maîtrisée, pictogrammes.
- Basket Live : bandeau thématique en dégradé, tracés décoratifs discrets, titres blancs gras, sections cohérentes.
- Cook Mission : identité culinaire ambrée et terracotta, vert sauge pour les validations. Nom proposé du bandeau : « COOK MISSION », sous-titre facultatif « La cuisine du Manoir » ; signature facultative « Planifier · Cuisiner · Se régaler ». Le sous-titre et la signature ne sont pas validés. Décor de toque, assiette et ustensiles en tracés discrets ; pas de photos obligatoires.
- Réutiliser le véritable fond/thème Home Assistant si disponible plutôt que recréer un fond approximatif ; conserver le chrome et le comportement de navigation HA. Si l'application est dans un iframe ou une vue distincte, vérifier les possibilités réelles d'héritage du thème.

### Palette proposée

| Rôle | Couleur indicative | Usage |
|---|---|---|
| Texte sur fond sombre | #FFFFFF | Tous les textes sur surfaces sombres |
| Ambre gourmand | #EAA54D | Actions principales, onglet sélectionné (bordure/icône) |
| Terracotta | #C96A38 | Bandeau et identité |
| Vert profond | #152F29 | Surfaces de section |
| Vert sauge | #82C5A0 | Icônes de validation, indicateurs positifs |
| Prune nocturne | #241B32 | Cartes, surfaces, panneaux |
| Bleu | #60CFF0 | Icônes d'information, traitement |
| Rouge | #EF6666 | Icônes et bordures d'erreur, exclusion, refus |
| Gris | #A49BAF | Pictogrammes neutres, bordures, pas le texte sur fond sombre |
| Texte sur bouton clair | #20160B | Contraste sur ambre |

Bandeau proposé : dégradé chaud du terracotta foncé vers brun puis vert/noir, titre blanc ; motifs culinaires à faible opacité. Vérifier le contraste réel du blanc sur tout le dégradé. Objectif WCAG AA : 4,5:1 pour texte courant, 3:1 pour grand texte ; surfaces suffisamment opaques pour garantir le contraste quel que soit le fond. Ne jamais transmettre un état uniquement par sa couleur.

### Typographie et composants

- Roboto ou police réellement héritée de Home Assistant ; texte blanc pur sur fonds sombres. Titre d'application 28–32 px, titres d'écran 24–28 px, titres de carte 16–18 px, texte 14–16 px, métadonnées 12–14 px. Valeurs chiffrées en gras, chiffres tabulaires si disponibles.
- Cartes : rayon 16–20 px ; champs et boutons 8–12 px ; espacement courant 8/12/16/24 px ; bordures discrètes et peu d'ombres. Surfaces sombres translucides mais contraste garanti.
- Bouton primaire : ambre, libellé sombre contrasté ; secondaire : surface sombre avec bordure et texte blanc ; refus : surface sombre, bordure/icône rouge, libellé blanc.
- Navigation : cinq onglets conservés (État, Stock, Génération, Préférences, Consolidation), icône Material Design si déjà disponible, texte blanc, actif signalé par soulignement ambre et graisse. Sur mobile, éviter troncature et débordement ; utiliser une disposition adaptée au conteneur réellement disponible.
- Icônes culinaires cohérentes ; quelques pictogrammes illustratifs pour les repas, pas de photographie trompeuse. Profils avec initiales, sans avatars inventés.
- Cibles tactiles idéalement 44 × 44 px ou plus, focus clavier visible, contrôles accessibles avec labels. Pas d'animation envahissante ; respecter la réduction de mouvement.
- Desktop/tablette : exploiter la largeur sans étirer les lignes de lecture ; mobile : une colonne, sauf cartes assez larges pour rester lisibles. Vérifier à 360, 768, 1024 et 1440 px, et dans le véritable conteneur HA. Valeurs indicatives à adapter.

## 4. Maquettes retenues — spécifications de composition

Les wireframes suivants représentent la structure, non un rendu pixel-perfect. Les données chiffrées et les titres sont des exemples issus des captures ; utiliser les valeurs réelles dynamiques et les titres complets dans l'application. Aucun élément de maquette ne doit devenir une valeur codée en dur.

### 4.1 État — A : Centre de contrôle

```text
┌────────────── COOK MISSION ──────────────┐
│ État | Stock | Génération | Préf. | Cons. │
├ État du catalogue ───────────────────────┤
│ 135 Exploitables │ 85 Éligibles │ 115 En │
│                  │              │ consol.│
│ 0 Écartées │ 0 Lignes à consol. │ 1 Cat. │
├ Stock par appareil ──────────────────────┤
│ Airfryer   ███                       15  │
│ Cookeo     ████████████              66  │
│ Four       ████                      18  │
│ Poêle      ███████                   36  │
├ Sources de recettes ─────────────────────┤
│ Cookeo — source dédiée           ● Active│
│ Marmiton / CuisineAZ / JDF / Recette Plus│
├ Paramètre de génération ─────────────────┤
│ Seuil de non-répétition                3 │
├ Amorçage ────────────────────────────────┤
│ Explication existante                     │
│ Recettes visées [250]           [Lancer] │
└ Version · schéma · vocabulaire ──────────┘
```

Six compteurs en grille : exploitables, éligibles à la génération, en consolidation, écartées, lignes à consolider, catégories à traduire. Sur petit écran, deux colonnes. Stock par appareil : conserver les valeurs, barres proportionnelles au total des recettes exploitables si confirmé par le code ; exemple 15+66+18+36=135. Ne pas inventer d'indicateur de santé agrégé. Afficher chaque source et son état réel. Seuil de non-répétition 3 en lecture seule si tel est le comportement actuel. Amorçage : conserver le champ numérique, l'explication complète, le bouton Lancer et les états de traitement. Version 0.8.0, schéma 6 et 462 ingrédients sont des exemples affichés dans les captures, pas des constantes UI à créer.

### 4.2 Stock — A : Bibliothèque de recettes

```text
┌────────────── COOK MISSION ──────────────┐
│ Navigation commune                      │
├ Stock de recettes                  250 ─┤
│ [Chercher un titre             ][Chercher]│
│ [Tous les états ▼] [Tous les appareils ▼]│
│ [Toutes protéines▼] [Tous les types ▼]  │
│ □ Éligibles seulement       1 à 50 / 250 │
├ Catalogue ───────────────────────────────┤
│ [🍆] Aubergine à la milanaise            │
│     Poêle · Œuf · Aucun · Accomp. · Frit │
├──────────────────────────────────────────┤
│ [🍆] Aubergines panées à l'Airfryer      │
│     Airfryer · Œuf · Aucun · Accomp.     │
├──────────────────────────────────────────┤
│ [🥘] Aubergines rôties au Pecorino Sardo │
│     Four · Végétal · Aucun · Plat        │
│     [En consolidation — bordure ambre]  │
└ Pagination existante (à vérifier) ───────┘
```

Conserver la liste dense, l'ordre réel, tous les intitulés, la recherche par titre et son déclenchement actuel, les quatre filtres, la case Éligibles seulement, le compteur de résultats et la pagination si existante. Ligne de recette : pictogramme discret, titre complet, attributs en capsules sobres à texte blanc (appareil, protéine, féculent, type, friture si présente, statut si présent). Ne pas afficher un statut positif pour une recette dont l'état ne le justifie pas. Les libellés techniques peuvent être rendus plus lisibles (ex. `en_consolidation` → « En consolidation ») uniquement en présentation, sans changer les valeurs internes. Pas de nouvelle fiche détail cliquable si elle n'existe pas. Exemples des captures : Bouillon zéro déchet, Boudin noir aux pommes et à la choucroute, biscuits bicolores, etc. Prévoir état vide et chargement conformes au fonctionnement réel.

### 4.3 Génération — B : À table !

```text
┌────────────── COOK MISSION ──────────────┐
│ Navigation commune                      │
├ À table ! ──────────────────────── ♨ ───┤
│ Pour qui cuisine-t-on ?                  │
│ [É Élisa ✓][F Francis ✓][I Ilona ✓][R…✓] │
│ Nombre de repas [7]                     │
│ [✦ Générer mes repas]                   │
│ ● Génération en cours… (si réel)        │
├ Votre proposition ───────────────────────┤
│ 7 repas                                 │
│ Airfryer 1 · Cookeo 4 · Poêle 2          │
│ 1 poisson · 3 sans viande · 2 fritures   │
├─────────────────────┬────────────────────┤
│       🦪            │       🍟           │
│ REPAS 1             │ REPAS 2            │
│ Coques et courgettes│ Frites croustill.  │
│ Cookeo · 12 min…    │ Poêle · 37 min…    │
│ [Pas envie ▼]       │ [Pas envie ▼]      │
│ [Refuser]           │ [Refuser]          │
├─────────────────────┼────────────────────┤
│ Poulet épicé…       │ Saint-Jacques…     │
│ …                   │ …                  │
└─────────────────────┴────────────────────┘
```

Écran principal à l'identité plus chaleureuse : bandeau vert profond « À table ! », profils sélectionnables (initiales et nom), nombre de repas, bouton principal ambre, état de génération exact. Résumé de proposition avec toutes les statistiques actuelles. Cartes de repas indépendantes, illustration générique par pictogramme si possible sans dépendance, numéro, titre complet, appareil, protéine, féculent, type, durée, indicateur de friture s'il est présent. Deux colonnes sur largeur suffisante, une sur téléphone si nécessaire. Chaque carte conserve le sélecteur de motif de refus (ex. Pas envie) et le bouton Refuser. Tous les motifs et le comportement de refus existants doivent rester identiques. Ne pas transformer les accompagnements en plats, ni corriger les protéines de la capture. Afficher tous les repas réels (la capture n'en montre que les premiers). Vérifier dans le code les autres actions non visibles, notamment toute validation, régénération, persistance ou navigation déjà existante ; les préserver, ne pas les inventer. Les photos ne sont pas requises.

### 4.4 Préférences — A : Paramétrage centralisé

```text
┌────────────── COOK MISSION ──────────────┐
│ Navigation commune                      │
├ Préférences ─────────────────────────────┤
│ Convives          Actif  Excl. strictes  │
│ Élisa               ●          ☑        │
│ Le foyer            ○          ☑        │
│ Francis             ●          ☑        │
│ Ilona               ●          ☑        │
│ Renaud              ●          ☑        │
│ [Prénom à ajouter] [Ajouter]            │
├ Goûts et exclusions ──────────────────────┤
│ [Élisa ▼] [Chercher un ingrédient]        │
│ [♥ Aime] [× Exclut]                     │
│ Aime : aucun     │ Exclut : aucun       │
├ Appareils de cuisson ────────────────────┤
│ Somme des parts des actifs : 1 attendu  │
│ Airfryer      [0,3 ]   ● Actif          │
│ ██████                                  │
│ Cookeo        [0,3 ]   ● Actif          │
│ ██████                                  │
│ Four          [0,15]   ● Actif          │
│ ███                                     │
│ Poêle/plaque  [0,15]   ● Actif          │
│ ███                                     │
└ Autres réglages réels à recenser ───────┘
```

Trois blocs : convives, goûts et exclusions, appareils. Tableau/ligne compacte, colonne actif et exclusions strictes correctement alignées et nommées ; conserver leur indépendance (Le foyer est inactif mais exclusions strictes cochées dans la capture). Ajout de convive. Choix du convive pour les goûts, recherche d'ingrédient, Aime, Exclut, deux listes distinctes, autres actions existantes de gestion des goûts. Appareils : champ numérique de part inchangé, activation indépendante, barre visuelle non interactive représentant la valeur ; ne pas convertir le format interne en pourcentage ni normaliser automatiquement les parts. La capture montre quatre parts totalisant 0,9 ; la page est tronquée, donc ne pas conclure à une erreur ni modifier les parts. Reprendre tous les appareils et réglages réellement présents et les règles de validation actuelles. Préserver la sauvegarde telle qu'implémentée.

### 4.5 Consolidation — A : Administration technique

```text
┌────────────── COOK MISSION ──────────────┐
│ Navigation commune                      │
├ Consolidation ────────────────────────────┤
│ 0 Lignes    │ 1 Catégorie │ 115 Recettes │
├ Exporter un lot ─────────────────────────┤
│ Explication du traitement et vocabulaire│
│ [↓ Exporter un lot]                     │
├ Catégories à ranger ─────────────────────┤
│ Petit déjeuner · 2 recettes · recette_plus│
│ [Plat] [Entrée] [Accompagnement]         │
│ [Dessert] [Boisson]                      │
├ Lots ────────────────────────────────────┤
│ lot-20261205-1342 · 147 lignes           │
│ En attente             [↓ Télécharger]  │
├ Déposer un lot traité ───────────────────┤
│ [Choisir un fichier]                    │
│ [↑ Importer]                            │
└──────────────────────────────────────────┘
```

Compteurs : lignes à consolider, catégories à traduire, recettes en consolidation. Séparer export, traduction de catégories, liste des lots et import. Reprendre les explications actuelles : lignes d'ingrédients non comprises exportées en lot, traitement dans une session Claude, dépôt du fichier complété ; nouvelles entrées écrites dans les fichiers du vocabulaire et conservées après réinstallation. Les catégories inconnues restent hors menus selon le fonctionnement actuel. Conserver les cinq choix de catégorie, le nom source, le nombre de recettes et leur logique de persistance. Liste des lots : identifiant, nombre de lignes, état exact, téléchargement. Import : vrai sélecteur de fichier, bouton et retours existants. Ne pas désactiver l'export sur la seule base du compteur zéro sans vérifier le comportement. Les chiffres 0, 1, 115 et lot de 147 lignes en attente sont issus de la capture et ne doivent pas être réconciliés arbitrairement.

## 5. Procédure de reprise et critères d'acceptation

1. Vérifier l'accès au dépôt et recenser les vues, le thème HA et les composants en lecture seule. Déterminer le périmètre exact des changements visuels et les contraintes de l'architecture.
2. Présenter à l'utilisateur la charte corrigée (texte blanc) et les cinq maquettes finales avec ses choix A/A/B/A/A. Demander sa validation explicite avant toute modification. Le présent fichier ne vaut pas validation.
3. Après autorisation seulement, implémenter les styles et composants de présentation, réutiliser les ressources existantes, éviter une réécriture du moteur et limiter les différences de code. Ne pas créer de données de démonstration en production.
4. Comparer les cinq vues avant/après, vérifier l'intégralité des commandes et interactions, états chargement/vide/erreur, navigation clavier et responsive. Vérifier contraste du texte blanc sur chaque fond, y compris les surfaces translucides, et l'absence de débordements. Vérifier que les classifications, préférences, génération, refus, import/export et données n'ont subi aucun changement fonctionnel.
5. Montrer les rendus et signaler toute divergence, décision non validée ou limitation. Ne pas déployer sur Home Assistant sans autorisation si le déploiement n'a pas été demandé.

## 6. Points encore ouverts

- Validation des couleurs de la palette, du bandeau, de la police et des composants après application de l'exigence texte blanc.
- Sous-titre « La cuisine du Manoir » et signature : suggestions non validées.
- Héritage effectif du fond et du thème Home Assistant, largeur réelle du conteneur, disponibilité des icônes et ressources : non vérifiés.
- Éléments situés sous les zones visibles des captures et autres états de l'application : à recenser dans le dépôt.
- Les maquettes ci-dessus sont des schémas textuels transférables, pas des fichiers source ni des rendus haute fidélité. Ils décrivent les compositions retenues et les exigences, avec une liberté de mise en page limitée à la présentation.

**Résumé impératif pour la session destinataire : lire et vérifier, finaliser le design avec l'utilisateur, attendre son accord, puis seulement coder la présentation.**
