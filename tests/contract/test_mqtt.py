"""Contrat de decouverte MQTT (contracts/mqtt.md), sans broker."""
from __future__ import annotations

import json

from app.bus import (
    ENTITES,
    EVENEMENTS,
    SUJET_COMMANDE,
    SUJET_DISPONIBILITE,
    payloads_decouverte,
    sujet_attributs,
    sujet_etat,
)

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
