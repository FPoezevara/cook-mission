# Changelog

Toutes les versions de l'add-on Cook Mission. Le contenu de la version installee est affiche au
moment de la mise a jour.

## 0.1.0

Premiere version. Socle technique uniquement : l'add-on demarre, sert sa web UI en ingress, publie
ses entites par decouverte MQTT et tient sa base locale. La composition de menus n'est pas encore
implementee.

- Base SQLite locale dans `/data/cook-mission.db`, avec les contraintes du modele de donnees.
- Vocabulaire d'ingredients, table d'unites et regles de tags charges et valides au demarrage.
  Un vocabulaire invalide empeche le demarrage, avec le chemin exact du defaut dans le journal.
- Entites publiees par decouverte MQTT sous un appareil unique, avec sujet de disponibilite.
- Web UI en ingress, cinq ecrans de navigation sans logique metier.

### A renseigner avant de demarrer

- `cookeo_apikey` : voir `docs/api-cookeo-seb.md`. Jamais stockee dans le depot.
- `todo_entity_id` : la liste de courses cible. Par defaut `todo.liste_dachats`.

### Construction

Image de base `ghcr.io/home-assistant/base-python:3.14-alpine3.24`, avec un `FROM` fixe : depuis
Supervisor 2026.04.0 la variable `BUILD_FROM` n'est plus fournie par le Superviseur.

### Prerequis

Mosquitto en service et integration MQTT configuree. Une liste de courses existante.
