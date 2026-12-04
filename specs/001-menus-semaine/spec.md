# Feature Specification: Génération de menus de la semaine

**Feature Branch**: `001-menus-semaine` (dépôt non encore initialisé en git, aucune branche créée)

**Created**: 2026-12-04

**Status**: Draft

**Input**: User description: "Une app Home Assistant pour aider à faire les menus des repas de la semaine. On paramètre les ingrédients qu'on aime et qu'on n'aime pas, je choisis un nombre de repas à générer, et ça génère les repas en répartissant sur mes équipements (en priorité cookeo et airfryer), en veillant à ce que ce soit varié et globalement équilibré. Ensuite je peux valider ou pas les propositions, et ça me sort la liste d'ingrédients."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Amorcer un stock de repas exploitables (Priority: P1)

Francis installe Cook Mission et déclenche un amorçage. Le système va chercher des recettes dans des
catalogues de recettes en ligne, en extrait les ingrédients et les caractéristiques nécessaires au
tri (appareil de cuisson, type de protéine, féculent, présence de légume, nombre de parts, durée),
et constitue un stock de recettes exploitables. Francis suit l'avancement et sait combien de
recettes sont exploitables à l'arrivée.

**Why this priority**: sans stock exploitable, aucune autre fonction ne rend de service. C'est la
seule tranche qui a de la valeur livrée seule, puisqu'elle donne déjà à Francis un catalogue
consultable et filtrable.

**Independent Test**: lancer un amorçage sur un dépôt vierge et vérifier qu'au terme le système
annonce un nombre de recettes exploitables non nul, chacune portant ses caractéristiques de tri et
sa liste d'ingrédients.

**Acceptance Scenarios**:

1. **Given** un stock vide, **When** Francis déclenche l'amorçage, **Then** le système affiche une
   progression et constitue un stock de 200 à 300 recettes exploitables.
2. **Given** un amorçage en cours, **When** une source cesse de répondre, **Then** le système
   poursuit sur les autres sources et signale la source défaillante sans interrompre l'amorçage.
3. **Given** un amorçage terminé, **When** Francis consulte le stock, **Then** chaque recette
   exploitable porte un appareil de cuisson, un type de protéine, une liste d'ingrédients
   quantifiés et un nombre de parts.
4. **Given** une recette dont une ligne d'ingrédient n'a pas pu être interprétée, **When**
   l'amorçage se termine, **Then** cette recette est comptée comme non exploitable et reste en
   attente de consolidation, sans bloquer les autres.

---

### User Story 2 - Générer une série de repas et la valider repas par repas (Priority: P1)

Francis indique combien de repas il veut et qui sera présent. Le système compose une série de repas
pris dans le stock exploitable, en respectant les goûts des convives présents, les cibles de
répartition par appareil, les règles d'équilibre et la non-répétition récente. Francis parcourt les
propositions, en refuse certaines en disant pourquoi, et obtient un remplaçant pour chacune. Il
valide la série quand elle lui convient.

**Why this priority**: c'est la fonction que Francis vient chercher. Elle est livrable dès qu'un
stock existe, même sans liste de courses.

**Independent Test**: demander 7 repas avec deux convives, refuser deux propositions avec un motif,
et vérifier que les remplaçants respectent toujours l'ensemble des contraintes et tiennent compte du
motif.

**Acceptance Scenarios**:

1. **Given** un stock exploitable suffisant, **When** Francis demande 7 repas pour 4 convives,
   **Then** le système propose 7 repas distincts respectant les cibles d'appareil, les règles
   d'équilibre et l'absence de répétition sur 4 semaines.
2. **Given** une série proposée, **When** Francis refuse un repas en indiquant un ingrédient comme
   motif, **Then** le système propose un remplaçant sans cet ingrédient, qui respecte les mêmes
   contraintes, et propose à Francis d'ajouter cet ingrédient aux exclusions de la personne
   concernée.
3. **Given** une série proposée, **When** Francis refuse un repas pour sa durée, **Then** le
   remplaçant a une durée inférieure.
4. **Given** un stock trop maigre pour tenir la fenêtre de non-répétition, **When** Francis lance
   une génération, **Then** le système assouplit la fenêtre, honore le nombre de repas demandé et
   indique explicitement qu'il a assoupli la contrainte et laquelle.
5. **Given** un stock qui ne permet pas d'atteindre le nombre de repas demandé sans violer une
   contrainte dure, **When** Francis lance une génération, **Then** le système livre le maximum
   possible et nomme la contrainte bloquante.
6. **Given** deux repas consécutifs dans la série, **When** la série est composée, **Then** ils ne
   sont pas affectés au même appareil de cuisson.
7. **Given** une génération en cours, **When** Francis quitte l'écran, **Then** la génération se
   poursuit et son résultat l'attend à son retour.

---

### User Story 3 - Obtenir la liste de courses de la série validée (Priority: P2)

Une fois la série validée, Francis récupère la liste des ingrédients à acheter, agrégée sur
l'ensemble des repas, mise à l'échelle du nombre de convives et majorée d'une marge pour les restes.
La liste est cochable au magasin et visible par Ilona.

**Why this priority**: c'est le rendu qui transforme la proposition en action, mais la validation a
déjà de la valeur sans lui.

**Independent Test**: valider une série de 5 repas comportant deux recettes utilisant de l'ail, et
vérifier que la liste produite ne contient qu'une seule ligne d'ail, avec la somme des quantités
mises à l'échelle.

**Acceptance Scenarios**:

1. **Given** une série validée, **When** la liste de courses est produite, **Then** les ingrédients
   identiques apparaissant dans plusieurs recettes sont fusionnés en une seule ligne avec leurs
   quantités additionnées.
2. **Given** des quantités dans des unités différentes pour un même ingrédient, **When** la liste
   est produite, **Then** les unités compatibles sont converties et sommées, et les unités
   incompatibles restent sur des lignes séparées sous le même ingrédient.
3. **Given** une recette prévue pour 4 parts et 2 convives déclarés, **When** la liste est produite,
   **Then** les quantités sont ramenées à 2 parts, majorées de la marge de restes configurée, puis
   arrondies à une quantité achetable.
4. **Given** une liste de courses déjà remplie par une série précédente, **When** une nouvelle
   série est validée, **Then** les nouveaux éléments s'ajoutent sans effacer les éléments non
   cochés.

---

### User Story 4 - Régler les goûts de chacun et déclarer les convives (Priority: P3)

Francis tient une liste d'ingrédients aimés et exclus pour chaque membre du foyer. Au lancement
d'une génération, il coche qui sera présent, et seules les contraintes des personnes présentes
s'appliquent.

**Why this priority**: les valeurs par défaut permettent de générer sans avoir rien réglé ; le
réglage améliore la pertinence.

**Independent Test**: exclure un ingrédient pour une personne, générer une série en la déclarant
présente puis absente, et vérifier que les repas contenant cet ingrédient sont écartés dans le
premier cas et admis dans le second.

**Acceptance Scenarios**:

1. **Given** un ingrédient exclu pour une personne, **When** une génération déclare cette personne
   présente, **Then** aucun repas proposé ne contient cet ingrédient.
2. **Given** le même ingrédient exclu, **When** la génération ne déclare pas cette personne
   présente, **Then** les repas contenant cet ingrédient redeviennent éligibles.
3. **Given** un ingrédient marqué comme aimé par plusieurs convives présents, **When** une série est
   composée, **Then** les recettes le contenant sont privilégiées à contraintes égales.
4. **Given** des exclusions qui ne laissent aucune recette éligible, **When** Francis lance une
   génération, **Then** le système nomme les exclusions responsables plutôt que de rendre une série
   vide sans explication.

---

### User Story 5 - Entretenir le stock (Priority: P3)

Le stock se complète tout seul en arrière-plan avec des recettes récupérées en ligne. Certaines
lignes d'ingrédients ne sont pas interprétables automatiquement : Francis déclenche périodiquement
une consolidation qui les lui présente en lot, et le résultat enrichit durablement le vocabulaire
d'ingrédients, si bien que les lots suivants rétrécissent.

**Why this priority**: le dispositif fonctionne sans, mais le stock exploitable s'épuise à l'usage
si la consolidation n'est jamais faite.

**Independent Test**: vérifier qu'après consolidation d'un lot de lignes en attente, les recettes
correspondantes passent à l'état exploitable et deviennent éligibles à la génération suivante.

**Acceptance Scenarios**:

1. **Given** des recettes en attente de consolidation, **When** Francis déclenche une consolidation,
   **Then** le système lui présente les lignes non interprétées regroupées, et non recette par
   recette.
2. **Given** une consolidation appliquée, **When** la génération suivante a lieu, **Then** les
   recettes concernées sont éligibles.
3. **Given** un vocabulaire d'ingrédients enrichi par une consolidation passée, **When** de
   nouvelles recettes arrivent, **Then** les lignes déjà rencontrées sont interprétées sans
   intervention.
4. **Given** aucune consolidation depuis longtemps et un stock exploitable en baisse, **When**
   Francis consulte Cook Mission, **Then** le système l'avertit avant que la fenêtre de
   non-répétition ne commence à être assouplie.

---

### Edge Cases

- Un seul convive déclaré : les quantités tombent à une part et la marge de restes doit rester
  utilisable.
- Nombre de repas demandé inférieur au nombre de règles d'équilibre exprimées en valeur absolue.
- Une recette sans nombre de parts indiqué : la mise à l'échelle n'a pas de base.
- Une recette dont l'appareil de cuisson n'a pu être déterminé.
- Tous les repas d'une série refusés les uns après les autres jusqu'à épuiser le stock éligible.
- Deux générations lancées en parallèle.
- La liste de courses cible indisponible au moment de la validation.
- Un ingrédient à la fois aimé par une personne présente et exclu par une autre.
- Une recette dont le nombre de parts est très éloigné du nombre de convives (recette pour 12).
- Un ingrédient exclu apparaissant dans une recette sous un libellé non encore rattaché au
  vocabulaire : l'exclusion passe à côté.

## Requirements *(mandatory)*

### Functional Requirements

**Stock de recettes**

- **FR-001**: Le système MUST constituer un stock de recettes à partir de catalogues de recettes
  en ligne, sans intervention de saisie manuelle recette par recette.
- **FR-002**: Le système MUST distinguer deux états de recette : exploitable (ingrédients
  interprétés et caractéristiques de tri connues) et en attente de consolidation.
- **FR-003**: Le système MUST n'utiliser que des recettes exploitables pour composer une série.
- **FR-004**: Le système MUST compléter son stock en arrière-plan, sans qu'une génération en cours
  dépende de cette complétion.
- **FR-005**: Le système MUST rester capable de générer une série même lorsqu'aucune source en
  ligne n'est joignable.
- **FR-006**: Le système MUST attacher à chaque recette exploitable un appareil de cuisson, un type
  de protéine, la présence ou l'absence de légume, un nombre de parts et une durée.
- **FR-006b**: Le système MUST attacher à chaque recette son type de plat, parmi plat, entrée,
  dessert et accompagnement, et conserver les recettes de tout type dans son stock.
- **FR-007**: Le système MUST permettre à Francis de déclencher un amorçage et de suivre son
  avancement.
- **FR-008**: Le système MUST permettre à Francis de déclencher une consolidation des lignes
  d'ingrédients non interprétées, présentées en lot.
- **FR-009**: Le système MUST conserver durablement le vocabulaire d'ingrédients issu des
  consolidations, de sorte qu'une même formulation ne soit traitée qu'une fois.
- **FR-010**: Le système MUST respecter les règles d'accès des sources qu'il interroge, limiter sa
  cadence de requêtes et ne tenter aucun contournement de protection.
- **FR-010b**: Le système MUST se procurer les recettes destinées à un appareil doté d'une source
  dédiée auprès de cette source en priorité, et ne recourir aux catalogues généralistes pour cet
  appareil qu'en cas de blocage de la source dédiée. Les appareils sans source dédiée sont servis
  par les catalogues généralistes.
- **FR-010c**: Le système MUST conserver, sans la compter dans l'objectif d'une campagne, une
  recette rapportée par un catalogue généraliste alors qu'elle relève d'un appareil à source
  dédiée, et MUST ne la retenir en génération que si la source dédiée est bloquée ou son stock
  insuffisant.

**Préférences et convives**

- **FR-011**: Les utilisateurs MUST pouvoir déclarer, pour chaque membre du foyer, une liste
  d'ingrédients aimés et une liste d'ingrédients exclus.
- **FR-012**: Le système MUST permettre de déclarer les convives présents au lancement de chaque
  génération.
- **FR-013**: Le système MUST écarter toute recette contenant un ingrédient exclu par au moins un
  convive déclaré présent.
- **FR-014**: Le système MUST privilégier, à contraintes égales, les recettes contenant des
  ingrédients aimés par les convives présents.
- **FR-015**: Le système MUST nommer les exclusions responsables lorsqu'elles rendent la génération
  impossible.

**Génération**

- **FR-016**: Francis MUST pouvoir choisir le nombre de repas à générer à chaque demande, sans
  calendrier imposé ; un repas généré occupe un seul créneau.
- **FR-016b**: Le système MUST ne composer une série qu'avec des recettes dont le type de plat est
  déclaré éligible, et MUST NOT proposer une entrée ou un dessert comme repas. La liste des types
  éligibles est un réglage, dont la valeur par défaut est plat et accompagnement.
- **FR-017**: Le système MUST répartir les repas sur les appareils de cuisson selon des cibles
  configurables, le multicuiseur et la friteuse à air étant prioritaires.
- **FR-018**: Le système MUST éviter d'affecter deux repas consécutifs d'une même série au même
  appareil de cuisson.
- **FR-019**: Le système MUST appliquer des règles d'équilibre portant sur la rotation des types de
  protéine, la présence de légume et des plafonds configurables, sans recourir à des données
  nutritionnelles chiffrées.
- **FR-020**: Le système MUST éviter de reproposer une recette déjà retenue dans les 4 semaines
  précédentes, et éviter le même type de protéine sur deux repas consécutifs.
- **FR-021**: Le système MUST assouplir automatiquement la fenêtre de non-répétition lorsque le
  stock exploitable ne permet pas de la tenir, et déclarer explicitement l'assouplissement opéré.
- **FR-022**: Le système MUST conduire la génération en arrière-plan, exposer son avancement, et
  conserver son résultat si Francis quitte l'écran.
- **FR-023**: Le système MUST refuser de lancer une seconde génération tant qu'une est en cours.

**Validation**

- **FR-024**: Francis MUST pouvoir refuser une proposition individuellement, en indiquant un motif
  parmi un jeu de motifs connus.
- **FR-025**: Le système MUST remplacer un repas refusé par un autre respectant l'ensemble des
  contraintes et tenant compte du motif invoqué.
- **FR-026**: Le système MUST proposer, lorsqu'un refus porte sur un ingrédient, une mise à jour des
  exclusions de la personne concernée, et ne l'appliquer qu'après confirmation de Francis.
- **FR-027**: Francis MUST pouvoir valider une série, ce qui fige sa composition et déclenche la
  production de la liste de courses.

**Liste de courses**

- **FR-028**: Le système MUST agréger les ingrédients de la série validée en une ligne par
  ingrédient, quantités additionnées.
- **FR-029**: Le système MUST convertir entre unités compatibles avant d'additionner, et séparer les
  lignes dont les unités sont incompatibles.
- **FR-030**: Le système MUST mettre les quantités à l'échelle du nombre de convives déclarés,
  appliquer une marge de restes configurable, puis arrondir à une quantité achetable.
- **FR-031**: Le système MUST publier la liste dans une liste de courses cochable de Home Assistant,
  accessible aux membres du foyer.
- **FR-032**: Le système MUST ajouter aux éléments existants de cette liste sans effacer les
  éléments non cochés.
- **FR-033**: Le système MUST conserver la trace des séries validées pour alimenter la fenêtre de
  non-répétition.

**Exploitation**

- **FR-034**: Chaque nouvelle version MUST présenter son changelog au moment de l'installation de
  la mise à jour.
- **FR-035**: Le système MUST avertir Francis lorsque le stock exploitable descend sous le seuil
  qui permet de tenir la fenêtre de non-répétition.

### Key Entities *(include if feature involves data)*

- **Recette**: un plat issu d'un catalogue en ligne, avec son titre, sa source, ses étapes, sa
  durée, son nombre de parts, ses lignes d'ingrédients d'origine, ses ingrédients interprétés, ses
  caractéristiques de tri et son état (exploitable ou en attente de consolidation).
- **Ingrédient canonique**: une entrée du vocabulaire d'ingrédients, qui rassemble les
  formulations rencontrées désignant la même chose, et porte le type de protéine ou la catégorie
  utile au tri.
- **Ligne d'ingrédient**: une quantité, une unité et un libellé issus d'une recette, rattachés ou
  non à un ingrédient canonique.
- **Convive**: un membre du foyer, avec ses ingrédients aimés et exclus.
- **Appareil de cuisson**: un équipement du foyer, avec sa part cible dans la répartition.
- **Série de repas**: une proposition datée, le nombre de repas demandé, les convives déclarés, les
  repas retenus, les refus et leurs motifs, et son état (proposée ou validée).
- **Liste de courses**: le résultat agrégé d'une série validée.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Francis obtient une série de 7 repas complète en moins de 30 secondes à partir d'un
  stock exploitable suffisant.
- **SC-002**: À l'issue de l'amorçage, au moins 200 recettes sont exploitables.
- **SC-003**: La part des repas affectés au multicuiseur et à la friteuse à air atteint la cible
  configurée à un repas près sur une série de 7.
- **SC-004**: Aucun plat ne se répète sur quatre semaines consécutives d'usage, hors assouplissement
  déclaré par le système.
- **SC-005**: La liste de courses d'une série ne comporte pas plus d'une ligne par ingrédient
  canonique et par unité.
- **SC-006**: Après un mois d'usage, Francis refuse moins d'un repas sur quatre propositions.
- **SC-007**: Francis passe moins de 5 minutes, du lancement de la génération à la liste de courses
  publiée, pour une semaine de repas.
- **SC-008**: Une consolidation mensuelle suffit à maintenir le stock exploitable au-dessus du seuil
  de la fenêtre de non-répétition.
- **SC-009**: L'indisponibilité de toutes les sources en ligne n'empêche aucune génération.

## Assumptions

- Les catalogues retenus pour la v1 sont le catalogue officiel du multicuiseur, qui sert
  exclusivement les recettes de cet appareil, puis Marmiton, 750g et CuisineAZ pour les autres
  appareils. Deux catalogues francophones supplémentaires sont disponibles en repli,
  cuisine.journaldesfemmes.fr et recette.plus. Les blogs anglophones spécialisés friteuse à air
  sont hors périmètre.
- Cibles de répartition retenues par défaut, modifiables : 40 % multicuiseur, 30 % friteuse à air,
  30 % four, poêle et plaque. La friteuse à air dispose de deux bacs, ce qui autorise un plat
  complet sur un seul repas.
- Plafonds d'équilibre retenus par défaut, modifiables et exprimés en proportion pour rester
  applicables aux petites séries : au moins deux repas de poisson et un repas sans viande ni
  poisson par semaine de sept, au plus deux repas frits.
- Les règles exprimées en valeur absolue ne s'appliquent qu'à partir de cinq repas demandés ;
  en dessous, seules la rotation des protéines et la non-répétition s'appliquent.
- Marge de restes retenue par défaut, modifiable : 25 % au-dessus du nombre de convives.
- Une recette sans nombre de parts indiqué est supposée prévue pour quatre parts, et l'hypothèse
  est signalée sur la recette.
- Le foyer compte quatre personnes au plus, et la présence des enfants varie d'une semaine à
  l'autre en garde alternée.
- L'envoi d'une recette vers le multicuiseur est hors périmètre, mais l'identifiant de la recette
  dans son catalogue d'origine est conservé pour garder la possibilité ouverte.
- Les données nutritionnelles chiffrées sont hors périmètre : elles sont absentes du catalogue du
  multicuiseur et inégales sur les autres sources.
- L'export vers une application de courses tierce est hors périmètre.
- Le contenu des recettes récupérées reste local et n'est jamais redistribué.
- Francis est le seul administrateur du système ; Ilona et les enfants accèdent à la liste de
  courses et aux préférences, pas à l'amorçage ni à la consolidation.
