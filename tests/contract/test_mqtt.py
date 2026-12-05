"""Contrat de decouverte MQTT (contracts/mqtt.md), sans broker."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from app.bus import (
    ACTIONS,
    ENTITES,
    EVENEMENTS,
    SUJET_COMMANDE,
    SUJET_DISPONIBILITE,
    attributs_alerte,
    attributs_campagne,
    attributs_stock,
    payloads_decouverte,
    sujet_attributs,
    sujet_etat,
)
from app.stockage import REGLAGES_CONNUS

ATTENDUES = {
    "homeassistant/sensor/cook_mission/stock/config",
    "homeassistant/sensor/cook_mission/serie/config",
    "homeassistant/sensor/cook_mission/campagne/config",
    "homeassistant/sensor/cook_mission/consolidation/config",
    "homeassistant/binary_sensor/cook_mission/alerte_stock/config",
    "homeassistant/button/cook_mission/prechauffer/config",
    "homeassistant/button/cook_mission/exporter_lot/config",
}


def test_les_sept_entites_du_contrat_sont_publiees():
    assert set(payloads_decouverte()) == ATTENDUES
    assert len(ENTITES) == 7


def test_chaque_entite_declare_la_disponibilite_et_un_unique_id():
    for sujet, charge in payloads_decouverte().items():
        assert charge["availability_topic"] == SUJET_DISPONIBILITE, sujet
        assert charge["payload_available"] == "online"
        assert charge["payload_not_available"] == "offline"
        assert charge["unique_id"].startswith("cook_mission_"), sujet


def test_appareil_commun_a_toutes_les_entites():
    appareils = {json.dumps(c["device"], sort_keys=True)
                 for c in payloads_decouverte("1.2.3").values()}
    assert len(appareils) == 1
    dev = json.loads(appareils.pop())
    assert dev["identifiers"] == ["cook_mission"]
    assert dev["name"] == "Cook Mission"
    assert dev["sw_version"] == "1.2.3"


def test_capteurs_ont_etat_et_attributs_les_boutons_une_commande():
    for sujet, charge in payloads_decouverte().items():
        objet = sujet.split("/")[3]
        if "/button/" in sujet:
            assert charge["command_topic"] == SUJET_COMMANDE, sujet
            assert json.loads(charge["payload_press"])["action"] == objet
            assert "state_topic" not in charge
        else:
            assert charge["state_topic"] == sujet_etat(objet), sujet
            assert charge["json_attributes_topic"] == sujet_attributs(objet), sujet


def test_binary_sensor_declare_ses_charges_et_sa_classe():
    charge = payloads_decouverte()["homeassistant/binary_sensor/cook_mission/alerte_stock/config"]
    assert charge["payload_on"] == "ON" and charge["payload_off"] == "OFF"
    assert charge["device_class"] == "problem"


def test_les_sept_types_d_evenements_du_contrat():
    assert set(EVENEMENTS) == {
        "serie_proposee", "serie_validee", "courses_publiees", "campagne_terminee",
        "source_desactivee", "alerte_stock", "commande_refusee",
    }


# --- attributs des capteurs (T040, contracts/mqtt.md) ---

def test_attributs_du_capteur_stock():
    compteurs = {"resolues": 243, "brutes": 0, "en_consolidation": 31, "ecartees": 7,
                 "eligibles": 198, "par_appareil": {"cookeo": 88}, "lignes_en_attente": 46}
    attributs = attributs_stock(compteurs, 180)
    assert attributs["brutes"] == 0
    assert attributs["en_consolidation"] == 31
    assert attributs["ecartees"] == 7
    assert attributs["par_appareil"] == {"cookeo": 88}
    assert attributs["seuil_non_repetition"] == 180


def test_attributs_du_capteur_campagne_au_repos():
    attributs = attributs_campagne(None)
    assert attributs["type"] is None
    assert attributs["recuperees"] == 0
    assert attributs["sources"] == []


def test_attributs_du_capteur_campagne_en_cours():
    vue = {"type": "amorcage", "cible": 250, "recuperees": 42, "resolues": 38,
           "secondaires": 4, "reports": ["cookeo"],
           "plan": {"dediees": {}, "generalistes": ["marmiton", "750g"], "reports": ["cookeo"]}}
    attributs = attributs_campagne(vue)
    assert attributs["type"] == "amorcage"
    assert attributs["cible"] == 250
    assert attributs["recuperees"] == 42
    assert attributs["sources"] == ["750g", "marmiton"]
    assert attributs["reports"] == ["cookeo"]


def test_attributs_de_l_alerte_de_stock():
    attributs = attributs_alerte({"resolues": 120, "eligibles": 90}, 180)
    assert attributs == {"resolues": 120, "eligibles": 90, "seuil_non_repetition": 180}


def test_l_action_de_reglage_est_admise():
    """Un `input_number` de Home Assistant pilote les reglages par le sujet de commande."""
    assert "regler" in ACTIONS


# --- YAML livre pour Home Assistant (T076, T077) ---

RACINE = Path(__file__).resolve().parents[2]
HOMEASSISTANT = RACINE / "homeassistant"


def _charger_yaml(chemin):
    return yaml.safe_load((RACINE / chemin).read_text(encoding="utf-8"))


def _source(chemin):
    return (RACINE / chemin).read_text(encoding="utf-8")


def test_le_package_ne_publie_que_sur_des_sujets_connus():
    """Une faute de frappe dans un sujet MQTT ne se voit nulle part ailleurs."""
    source = _source("homeassistant/packages/cook-mission.yaml")
    sujets = set(re.findall(r"topic: (\S+)", source))
    assert sujets <= {SUJET_COMMANDE, "cook_mission/evenement"}, sujets


def test_le_package_n_envoie_que_des_actions_admises():
    source = _source("homeassistant/packages/cook-mission.yaml")
    actions = set(re.findall(r"'action': '(\w+)'", source))
    assert actions <= set(ACTIONS), actions
    assert actions, "le package doit piloter au moins une action"


def test_le_package_ne_regle_que_des_cles_connues():
    source = _source("homeassistant/packages/cook-mission.yaml")
    cles = set(re.findall(r"'cle': '(\w+)'", source))
    assert cles <= set(REGLAGES_CONNUS), cles


def test_le_package_est_un_yaml_valide_et_complet():
    package = _charger_yaml("homeassistant/packages/cook-mission.yaml")
    assert set(package) == {"input_number", "input_text", "script", "automation"}
    assert len(package["automation"]) >= 4
    assert all("id" in automatisation for automatisation in package["automation"]), \
        "un id stable, sinon une automatisation renommee perd son historique"


def test_le_package_ne_notifie_que_deux_evenements():
    """Decision 1.3 : liste de courses publiee et stock bas, rien d'autre ne reveille un telephone.

    Les autres evenements continuent de partir sur le sujet MQTT, ils ne declenchent plus de
    notification. Le test lit les conditions des automatisations, c'est la ou le filtre vit.
    """
    package = _charger_yaml("homeassistant/packages/cook-mission.yaml")
    source = _source("homeassistant/packages/cook-mission.yaml")
    notifiantes = [a for a in package["automation"]
                   if any(str(action.get("action", "")).startswith(("notify.", "script.notifier"))
                          for action in a["actions"])]
    assert len(notifiantes) == 2, [a["id"] for a in notifiantes]
    filtres = set(re.findall(r"charge\.type \| default\('\'\) == '(\w+)'", source))
    assert filtres == {"courses_publiees", "alerte_stock"}, filtres
    assert filtres <= set(EVENEMENTS)


def test_la_liste_de_courses_passe_par_le_script_des_parents():
    """La liste des destinataires vit dans le script de Francis, pas dans ce package."""
    package = _charger_yaml("homeassistant/packages/cook-mission.yaml")
    courses = [a for a in package["automation"] if a["id"] == "cook_mission_notifier_courses"][0]
    assert [action["action"] for action in courses["actions"]] == \
        ["script.notifier_les_parents"]
    assert set(courses["actions"][0]["data"]) == {"title", "message"}


def test_l_alerte_de_stock_ne_notifie_que_francis():
    package = _charger_yaml("homeassistant/packages/cook-mission.yaml")
    stock = [a for a in package["automation"] if a["id"] == "cook_mission_notifier_stock"][0]
    assert len(stock["actions"]) == 1


def test_les_entites_du_tableau_de_bord_existent_cote_add_on():
    """Chaque sensor.cook_mission_* du tableau de bord doit etre publie par la decouverte."""
    source = _source("homeassistant/dashboard-cook-mission.yaml")
    citees = set(re.findall(r"(?:sensor|binary_sensor|button)\.cook_mission_(\w+)", source))
    assert citees <= set(ENTITES), citees - set(ENTITES)


def test_les_aides_citees_par_le_tableau_de_bord_sont_declarees_par_le_package():
    """Un input_number cite sans etre declare donne une carte vide, et rien ne le signale."""
    package = _charger_yaml("homeassistant/packages/cook-mission.yaml")
    source = _source("homeassistant/dashboard-cook-mission.yaml")
    citees = set(re.findall(r"(input_number|input_text)\.(\w+)", source))
    declarees = {(domaine, nom) for domaine in ("input_number", "input_text")
                 for nom in package.get(domaine, {})}
    assert citees <= declarees, citees - declarees


def test_le_tableau_de_bord_a_ses_trois_vues():
    tableau = _charger_yaml("homeassistant/dashboard-cook-mission.yaml")
    assert [vue["title"] for vue in tableau["views"]] == ["Etat", "Menus", "Courses"]
    assert all(vue.get("cards") for vue in tableau["views"])
