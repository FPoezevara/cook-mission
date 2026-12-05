#!/usr/bin/with-contenv bashio
# Lit les options de l'add-on, les expose en variables d'environnement, puis lance l'application.
set -e

export COOK_MISSION_APIKEY_COOKEO="$(bashio::config 'cookeo_apikey')"
export COOK_MISSION_TODO_ENTITY="$(bashio::config 'todo_entity_id')"
export COOK_MISSION_MARGE_RESTES="$(bashio::config 'marge_restes')"
export COOK_MISSION_FENETRE_JOURS="$(bashio::config 'fenetre_non_repetition_jours')"
export COOK_MISSION_CADENCE="$(bashio::config 'cadence_par_source')"
export COOK_MISSION_LOG_LEVEL="$(bashio::config 'log_level')"

# MQTT : le service fourni par le Superviseur prime sur toute saisie manuelle.
if bashio::services.available "mqtt"; then
  export COOK_MISSION_MQTT_HOTE="$(bashio::services mqtt 'host')"
  export COOK_MISSION_MQTT_PORT="$(bashio::services mqtt 'port')"
  export COOK_MISSION_MQTT_UTILISATEUR="$(bashio::services mqtt 'username')"
  export COOK_MISSION_MQTT_MOTDEPASSE="$(bashio::services mqtt 'password')"
else
  bashio::exit.nok "Aucun service MQTT disponible. Installez et configurez Mosquitto."
fi

export COOK_MISSION_BASE="/data/cook-mission.db"
# Le vocabulaire vit sur /data, pas dans l'image : la consolidation ecrit dedans, et l'image est
# reconstruite a chaque mise a jour de l'add-on. Le dossier livre avec l'image sert de base, dont
# les entrees nouvelles sont versees dans la copie locale au demarrage.
export COOK_MISSION_VOCABULAIRE="/data/vocabulaire"
export COOK_MISSION_VOCABULAIRE_BASE="/opt/cook_mission/vocabulaire"
export COOK_MISSION_WEB="/opt/cook_mission/web"
export COOK_MISSION_CONSOLIDATION="/data/consolidation"
export PYTHONPATH="/opt/cook_mission"

bashio::log.info "Demarrage de Cook Mission ${__BASHIO_ADDON_VERSION:-0.1.0}"
exec python3 -m app.main
