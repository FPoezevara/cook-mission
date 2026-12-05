# Cook Mission : mise en route pas a pas

Ce guide part d'un add-on fraichement installe et s'arrete a la premiere liste de courses
publiee. Compter une heure, dont un quart d'heure d'attente pendant l'amorcage.

Chaque etape dit ou cliquer et comment verifier qu'elle a pris.

---

## 1. Installer l'add-on

1. Parametres, Modules complementaires, Boutique, menu en haut a droite, Depots.
2. Ajouter `https://github.com/FPoezevara/cook-mission`, puis fermer.
3. Rafraichir la page, ouvrir Cook Mission, Installer.
4. Onglet Configuration : coller la cle Cookeo dans `cookeo_apikey`, laisser le reste.
5. Onglet Informations : activer Demarrer au demarrage et Watchdog, puis Demarrer.

**Verification** : l'onglet Journal affiche `Serveur web demarre` et aucune ligne `ERROR`. Le
panneau Cook Mission apparait dans la barre laterale.

Sans la cle Cookeo l'add-on demarre quand meme, mais seuls les quatre catalogues web repondent, et
le Cookeo est l'appareil le plus represente dans tes cibles.

---

## 2. Declarer les convives

Ecran **Preferences**, section Convives.

1. Un convive « Le foyer » existe deja : il est la pour qu'une generation soit possible des le
   premier demarrage.
2. Saisir chaque prenom reel dans le champ, puis Ajouter.
3. Decocher « actif » sur Le foyer.
4. Decocher « exclusions strictes » pour les enfants.

**Verification** : les prenoms ajoutes sont coches, Le foyer ne l'est plus.

La case « exclusions strictes » decide de la force de ce que tu saisiras a l'etape suivante. Cochee
(le defaut), une exclusion ecarte la recette, sans appel. Decochee, elle la fait fortement reculer
sans l'interdire : c'est le reglage des enfants, dont les refus ne sont pas des regles.

Un convive inactif ne contraint aucune serie. C'est le bon etat pour quelqu'un qui ne mange pas la
semaine en question, sans perdre ses gouts.

---

## 3. Saisir les gouts et les exclusions

Meme ecran, section Gouts.

1. Choisir un convive dans la liste deroulante.
2. Taper un ingredient dans le champ de recherche : l'autocompletion ne propose que des
   ingredients du vocabulaire, donc pas de faute de frappe possible.
3. Aime ou Exclut. Recommencer pour chaque ingredient, puis passer au convive suivant.

**Verification** : les deux colonnes se remplissent sous le champ.

Pour un convive strict, une exclusion est une contrainte dure, jamais relachee : une recette qui
contient l'ingredient ne sera pas proposee, meme si le stock est au bord de la rupture. Pour un
convive non strict, elle pese lourd dans l'ordre de preference, plus lourd que tous les bonus
reunis, mais la recette reste possible quand il n'y a rien d'autre.

Un gout ne fait que remonter la recette. En cas de conflit entre deux convives, l'exclusion
stricte gagne sur tout le reste.

---

## 4. Regler les parts d'appareils

Meme ecran, section Appareils. Les valeurs de depart sont Cookeo 30 %, airfryer 30 %, poele et
plaque 15 %, micro-ondes 15 %, four 10 %. Les cinq sont actifs.

1. Ajuster si la repartition ne te va pas.
2. La somme des appareils actifs doit valoir 100 %, l'ecran refuse autre chose.
3. Enregistrer les appareils.

**Verification** : le message de confirmation s'affiche, et l'ecran Etat montre la meme
repartition.

C'est une cible, pas une obligation : elle pese lourd dans l'ordre de preference, mais n'ecarte
aucune recette.

---

## 5. Verifier les reglages generaux

Meme ecran, section Reglages generaux.

| Reglage | Defaut | A quoi il sert |
| - | - | - |
| Marge de restes | 1,0 | aucune inflation des quantites : les restes ne sont pas geres |
| Fenetre de non-repetition | 28 jours | une recette servie recemment ne revient pas |
| Plancher non relache | 7 jours | la fenetre peut ceder, jamais en dessous de ce plancher |
| Cadence par source | 3 s | respect des sites moissonnes, ne pas descendre |
| Duree de confort | 30 min | au dela, une recette recule dans l'ordre de preference |

La liste de courses cible est `todo.liste_dachats`, celle qui existe deja dans ton instance.

**Verification** : Enregistrer les reglages, puis recharger la page ; les valeurs tiennent.

Une valeur jamais touchee ici continue de suivre les options de l'add-on. Une valeur modifiee ici
gagne sur les options, c'est le comportement habituel d'un add-on.

---

## 6. Lancer l'amorcage

Ecran **Etat**, section Amorcage.

1. Laisser 250 recettes visees pour un premier essai.
2. Lancer.
3. Laisser tourner : environ un quart d'heure. La barre d'avancement se met a jour, et le
   bouton Interrompre reste disponible.

**Verification** : a la fin, l'ecran Etat affiche un stock non nul et une repartition par
appareil.

Regarder la part de l'airfryer. Les catalogues web parlent surtout de four et de poele : si
l'airfryer est famelique face a sa cible de 30 %, c'est la premiere chose a corriger, et on en
reparlera.

---

## 7. Ranger les categories inconnues

Ecran **Consolidation**, section Categories a ranger.

1. Chaque libelle non traduit s'affiche avec son nombre de recettes et sa source.
2. Cliquer Plat, Entree, Dessert, Accompagnement ou Boisson. Les cocktails et les citronnades
   vont dans Boisson : en stock, jamais au dinner.
3. Recommencer. Le choix est ecrit dans le vocabulaire du depot, donc il vaut pour toutes les
   recettes concernees et survit a une reinstallation.

**Verification** : le compteur « Categories a traduire » de l'ecran Etat descend a zero, et le
nombre de recettes eligibles monte.

Tant qu'une categorie n'est pas rangee, ses recettes restent en stock mais hors des menus. C'est
volontaire : mieux vaut une recette en attente qu'un dessert servi comme plat.

---

## 8. Traiter le premier lot de consolidation

Meme ecran.

1. Exporter un lot. Le fichier se telecharge.
2. Ouvrir une session avec moi, deposer le fichier, le traiter ensemble.
3. Revenir ici, Choisir un fichier, Importer.

**Verification** : le compte rendu affiche le nombre de lignes rattachees et de recettes
resolues, et le compteur « Lignes a consolider » descend.

La charge decroit d'une passe a l'autre : un mot appris vaut pour toutes les recettes qui
l'emploient. Le premier lot est le plus gros.

Le vocabulaire enrichi vit sur `/data/vocabulaire`, hors de l'image : il survit aux mises a jour de
l'add-on, et une nouvelle version y verse ses propres ajouts sans ecraser les tiens.

---

## 9. Generer la premiere serie

Ecran **Generation**.

1. Cocher les convives de la semaine.
2. Choisir le nombre de repas, 7 par defaut.
3. Generer.
4. Parcourir la proposition. Un repas qui ne va pas se refuse, avec un motif ; l'add-on propose un
   remplacant qui respecte les memes regles.
5. Si le refus porte sur un ingredient, l'add-on propose d'en faire une exclusion permanente pour
   ce convive. Rien n'est ecrit avant ta confirmation.
6. Valider et produire la liste.

**Verification** : la liste de courses s'affiche, et les lignes apparaissent dans
`todo.liste_dachats`. La notification aux deux parents n'arrive qu'une fois l'etape 11 faite.

Si la proposition annonce des contraintes relachees, c'est que le stock ne permettait pas de tout
tenir. L'ordre de relachement est toujours le meme : la fenetre de non-repetition, puis les
plafonds d'equilibre, puis les regles de succession.

---

## 10. Le garde-manger

Sous la liste de courses, un bloc Garde-manger.

Les produits d'epicerie et les aromates secs ne sont pas publies : tu les as deja, et le
conditionnement du magasin faisait acheter 500 ml d'huile pour un besoin de 9 ml. Ils apparaissent
la avec leur besoin reel.

Si tu sais qu'il n'y en a plus, cliquer Ajouter sur la ligne : elle part dans la liste, cette
fois au conditionnement.

Les aromates frais, le tofu, les laits vegetaux et le vin ne sont pas du garde-manger : ils
s'achetent et restent dans la liste principale.

---

## 11. Coller les fichiers Home Assistant

Optionnel, pour piloter l'add-on depuis un tableau de bord.

1. `homeassistant/packages/cook-mission.yaml` va dans `/homeassistant/packages/`. Prerequis dans
   `configuration.yaml` :
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
2. Outils de developpement, YAML, Verifier la configuration, puis recharger les entites d'aide et
   les automatisations.
3. `homeassistant/dashboard-cook-mission.yaml` se colle dans un nouveau tableau de bord, en mode
   edition YAML brut.

**Verification** : les capteurs `sensor.cook_mission_stock`, `_serie`, `_campagne`,
`_consolidation`, `binary_sensor.cook_mission_alerte_stock` et les deux boutons existent. Ils
arrivent par la decouverte MQTT, le package ne les declare pas.

Deux notifications seulement : la liste de courses publiee, aux deux parents via
`script.notifier_les_parents`, et le stock bas, a toi. Le reste des evenements alimente les
capteurs sans reveiller personne.

---

## Ensuite

Derouler `specs/001-menus-semaine/quickstart.md`, le guide de validation. Les trois points qui
comptent sont V2b, V3 et V4.
