# Cook Mission Constitution

## Core Principles

### I. Non-intervention sur Home Assistant (NON NÉGOCIABLE)

Francis est le seul à intervenir sur son instance Home Assistant. L'agent NE DOIT JAMAIS s'y
connecter, ni par l'API, ni par SSH, ni par un navigateur. L'agent produit du code, des blocs YAML
à coller et des commandes à passer, et pour chaque étape il indique l'emplacement exact du
changement et le moyen de vérifier qu'il a pris effet. Francis committe, pousse et installe
lui-même.

Rationale: l'instance porte la domotique du foyer en production ; une intervention non tracée y est
plus coûteuse à diagnostiquer qu'un aller-retour de plus.

### II. Coût d'exploitation nul

Aucune dépendance payante NE DOIT entrer dans le projet : ni source de données sous abonnement, ni
API facturée à l'usage. Le plan Claude de Francis est un plan Pro, qui n'ouvre pas l'accès à l'API,
donc tout appel LLM se fait hors runtime, par lots, dans une session Claude, et son résultat est
persisté dans le dépôt. Le runtime de l'add-on NE DOIT JAMAIS dépendre d'un appel LLM pour
fonctionner.

Rationale: une dépendance facturée au jeton dans une boucle automatique transforme un usage
domestique en coût non borné.

### III. Runtime déterministe et hors ligne

Une génération de menus NE DOIT lire que la base locale de recettes résolues, c'est-à-dire
normalisées et taguées. Aucun accès réseau sur le chemin critique d'une génération. Le réseau sert
au préchauffage et à l'enrichissement de la base, en tâche de fond, et son indisponibilité NE DOIT
PAS empêcher une génération.

Rationale: la contrainte rend le générateur testable à données fixes et insensible aux pannes de
source.

### IV. Respect des sources

Aucun contournement de protection anti-bot. Le `robots.txt` et les conditions d'utilisation de
chaque source sont respectés, et la cadence des requêtes est limitée. Le contenu moissonné reste
strictement local : il NE DOIT PAS être commité ni redistribué, le dépôt étant public. Seules des
recettes écrites par Francis servent de fixtures de test.

La lecture d'une API privée non documentée est admise pour un usage personnel, à cadence limitée et
sans authentification de compte détournée. Elle n'autorise ni le contournement d'une protection
anti-bot, ni la redistribution du contenu obtenu, ni la publication de la clé utilisée.

Lorsqu'un appareil de cuisson dispose d'une source dédiée, les recettes destinées à cet appareil en
proviennent prioritairement. Une source généraliste n'est mobilisée pour cet appareil qu'en cas de
blocage de la source dédiée. Les appareils sans source dédiée sont servis par les sources
généralistes.

Rationale: le projet copie du contenu protégé pour un usage privé ; le publier en changerait la
nature juridique. La règle de routage évite de solliciter plusieurs sources pour un même besoin,
ce qui est à la fois la sollicitation la plus économe et la qualité la meilleure, puisqu'une source
dédiée livre des étapes calibrées pour l'appareil.

### V. Intégration Home Assistant native

Les entités sont publiées par MQTT discovery, la web UI est servie en ingress, et les sorties sont
exposées comme des entités HA standard (`todo`, `sensor`). Le YAML est indenté à 2 espaces, les
blocs non évidents sont commentés, et tout template Jinja2 traite explicitement `unknown` et
`unavailable`. Les automatisations restent natives HA, sans AppDaemon ni Node-RED sauf demande
explicite.

Rationale: l'add-on doit se comporter comme un citoyen ordinaire de l'installation, interchangeable
et diagnosticable avec les outils de HA.

## Contraintes techniques

- Add-on Home Assistant en Python, sur le modèle de ManoirQuest et Basket Live, publiant par MQTT.
- Stockage local persistant pour la base de recettes et le dictionnaire d'ingrédients.
- Chaque nouvelle version DOIT porter un changelog visible au moment de l'installation de la mise
  à jour.
- Pas de progression d'installation : elle supposerait des images préconstruites sur ghcr.io, ce
  que le projet ne fait pas.
- Dépôt public, cache de recettes hors git via `.gitignore`.
- Cible de déploiement : HAOS sur Beelink MINI S12 Pro (Intel N100), instance en Wi-Fi seul. Toute
  charge CPU soutenue DOIT être évitée, l'hôte servant aussi la domotique.

## Workflow de développement

- Le projet suit spec-kit dans l'ordre : `constitution`, `specify`, `clarify`, `plan`, `tasks`,
  `implement`, `converge`. Chaque étape est validée par Francis avant la suivante.
- Les décisions de conception appartiennent à Francis. L'agent propose, chiffre et signale les
  risques ; il ne tranche pas un silence.
- Le parsing d'ingrédients et le générateur sous contraintes DOIVENT être couverts par des tests
  unitaires à données fixes, sans réseau.
- Après toute modification de fichiers dans le dépôt, l'agent fournit la commande
  `git add … && git commit` correspondante.

## Governance

Cette constitution prime sur toute autre pratique du projet. Un amendement DOIT être daté, versionné
selon le versionnement sémantique (MAJOR pour un retrait ou une redéfinition incompatible d'un
principe, MINOR pour un ajout ou un élargissement substantiel, PATCH pour une clarification), et
accompagné de son Sync Impact Report. Chaque `plan` DOIT vérifier sa conformité aux cinq principes
et justifier explicitement tout écart. Un écart non justifié invalide le plan.

**Version**: 1.1.0 | **Ratified**: 2026-12-04 | **Last Amended**: 2026-12-04
