"""Contrat des reglages, convives et appareils (T070, data-model.md §6 et §7).

Trois regles y sont verifiees, et chacune protege une incoherence silencieuse. Un slug d'ingredient
inconnu rejete, sinon une faute de frappe devient une preference qui n'ecarte rien. L'exclusion
mutuelle des deux sens pour un meme couple, sinon la generation aurait a arbitrer entre aimer et
exclure. Et la somme des parts cibles a 1, sinon la repartition par appareil ne veut plus rien dire.
"""
from __future__ import annotations

from pathlib import Path

import aiohttp
import pytest
from app import stockage, web
from app.ingredients import charger

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture
async def service(tmp_path):
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    base = await stockage.ouvrir(str(tmp_path / "t.db"))
    await base.execute("INSERT INTO convive (slug, libelle, actif) VALUES"
                       " ('francis', 'Francis', 1), ('invite', 'Invite', 0)")
    await base.commit()
    contexte = {"version": "0.4.0", "vocabulaire": voc, "base": base,
                "web": str(RACINE / "cook_mission" / "web"),
                "transport": None, "sources": [], "campagne": None, "serie": None,
                "bus": None, "core": None,
                "options": {"marge_restes": 1.25, "fenetre_non_repetition_jours": 28,
                            "cadence_par_source": 3.0,
                            "todo_entity_id": "todo.liste_dachats"}}
    coureur = await web.demarrer(contexte, port=0)
    async with aiohttp.ClientSession(
            base_url=f"http://127.0.0.1:{contexte['port']}") as session:
        session.contexte = contexte
        yield session
    await coureur.cleanup()
    await base.close()


# --- preferences ---

async def test_preferences_en_slugs_canoniques(service):
    async with service.put("/api/convives/francis/preferences",
                           json={"aime": ["ail", "citron"], "exclut": ["coriandre"]}) as r:
        assert r.status == 200
        corps = await r.json()
    assert corps["origine"] == "saisie"
    async with service.get("/api/convives") as r:
        francis = next(c for c in await r.json() if c["slug"] == "francis")
    assert francis["aime"] == ["ail", "citron"]
    assert francis["exclut"] == ["coriandre"]


async def test_un_slug_inconnu_est_rejete_et_nomme(service):
    async with service.put("/api/convives/francis/preferences",
                           json={"exclut": ["coriandre", "zorglub", "brouzouf"]}) as r:
        assert r.status == 400
        corps = await r.json()
    assert set(corps["details"]["rejetes"]) == {"zorglub", "brouzouf"}
    async with service.contexte["base"].execute(
            "SELECT count(*) FROM preference_convive") as cur:
        assert (await cur.fetchone())[0] == 0, "rien n'est ecrit quand une partie est rejetee"


async def test_les_deux_sens_sont_exclusifs_pour_un_meme_ingredient(service):
    async with service.put("/api/convives/francis/preferences",
                           json={"aime": ["ail"], "exclut": ["ail"]}) as r:
        assert r.status == 400
        assert (await r.json())["details"]["doublons"] == ["ail"]


async def test_une_saisie_contraire_remplace_la_precedente(service):
    async with service.put("/api/convives/francis/preferences", json={"aime": ["ail"]}):
        pass
    async with service.put("/api/convives/francis/preferences", json={"exclut": ["ail"]}):
        pass
    async with service.contexte["base"].execute(
            "SELECT sens, origine FROM preference_convive WHERE ingredient_id = 'ail'") as cur:
        lignes = [tuple(ligne) async for ligne in cur]
    assert lignes == [("exclut", "saisie")], "un seul couple, dans le dernier sens saisi"


async def test_une_saisie_remplace_une_preference_issue_d_un_refus(service):
    await service.contexte["base"].execute(
        "INSERT INTO preference_convive (convive_slug, ingredient_id, sens, origine, pose_le)"
        " VALUES ('francis', 'coriandre', 'exclut', 'refus_motive', '2026-12-01T10:00:00Z')")
    await service.contexte["base"].commit()
    async with service.put("/api/convives/francis/preferences", json={"aime": ["coriandre"]}):
        pass
    async with service.contexte["base"].execute(
            "SELECT sens, origine FROM preference_convive") as cur:
        assert [tuple(ligne) async for ligne in cur] == [("aime", "saisie")]


async def test_preferences_d_un_convive_inconnu(service):
    async with service.put("/api/convives/fantome/preferences", json={"aime": []}) as r:
        assert r.status == 404


async def test_preferences_d_un_convive_inactif(service):
    async with service.put("/api/convives/invite/preferences", json={"aime": []}) as r:
        assert r.status == 400


# --- convives ---

async def test_declaration_d_un_convive(service):
    async with service.put("/api/convives/ilona",
                           json={"libelle": "Ilona", "person_entity": "person.ilona"}) as r:
        assert r.status == 200
        assert (await r.json())["libelle"] == "Ilona"
    async with service.get("/api/convives") as r:
        slugs = {c["slug"] for c in await r.json()}
    assert "ilona" in slugs


async def test_desactivation_d_un_convive(service):
    async with service.put("/api/convives/francis",
                           json={"libelle": "Francis", "actif": False}) as r:
        assert r.status == 200
    async with service.get("/api/convives") as r:
        francis = next(c for c in await r.json() if c["slug"] == "francis")
    assert francis["actif"] == 0


@pytest.mark.parametrize("slug", ["Francis Poezevara", "franc!s", ""])
async def test_slug_de_convive_invalide(service, slug):
    async with service.put(f"/api/convives/{slug}", json={"libelle": "x"}) as r:
        assert r.status in (400, 404), slug


async def test_entite_person_mal_formee(service):
    async with service.put("/api/convives/ada",
                           json={"libelle": "Ada", "person_entity": "sensor.ada"}) as r:
        assert r.status == 400


# --- appareils ---

async def test_lecture_des_appareils_par_defaut(service):
    async with service.get("/api/appareils") as r:
        appareils = await r.json()
    par_slug = {a["slug"]: a for a in appareils}
    assert par_slug["cookeo"]["part_cible"] == pytest.approx(0.40)
    assert par_slug["micro_ondes"]["actif"] == 0
    actifs = sum(a["part_cible"] for a in appareils if a["actif"])
    assert actifs == pytest.approx(1.0, abs=0.01)


async def test_parts_cibles_modifiables(service):
    async with service.put("/api/appareils", json=[
        {"slug": "cookeo", "part_cible": 0.5, "actif": True},
        {"slug": "airfryer", "part_cible": 0.3, "actif": True},
        {"slug": "four", "part_cible": 0.2, "actif": True},
        {"slug": "poele", "part_cible": 0.0, "actif": False},
    ]) as r:
        assert r.status == 200, await r.text()
        par_slug = {a["slug"]: a for a in await r.json()}
    assert par_slug["cookeo"]["part_cible"] == pytest.approx(0.5)
    assert par_slug["poele"]["actif"] == 0


async def test_422_si_la_somme_des_parts_actives_ne_vaut_pas_un(service):
    async with service.put("/api/appareils", json=[
        {"slug": "cookeo", "part_cible": 0.5, "actif": True},
        {"slug": "airfryer", "part_cible": 0.3, "actif": True},
        {"slug": "four", "part_cible": 0.2, "actif": True},
        {"slug": "poele", "part_cible": 0.1, "actif": True},
    ]) as r:
        assert r.status == 422
        assert "1,00" in (await r.json())["message"]
    async with service.get("/api/appareils") as r:
        par_slug = {a["slug"]: a for a in await r.json()}
    assert par_slug["cookeo"]["part_cible"] == pytest.approx(0.40), \
        "un refus ne laisse pas la base a moitie modifiee"


async def test_un_appareil_inactif_peut_garder_une_part_nulle(service):
    async with service.put("/api/appareils", json=[
        {"slug": "micro_ondes", "part_cible": 0.0, "actif": False}]) as r:
        assert r.status == 200


async def test_appareil_inconnu_refuse(service):
    async with service.put("/api/appareils",
                           json=[{"slug": "plancha", "part_cible": 1.0}]) as r:
        assert r.status == 400


async def test_part_cible_hors_bornes(service):
    async with service.put("/api/appareils",
                           json=[{"slug": "cookeo", "part_cible": 1.5}]) as r:
        assert r.status == 400


async def test_corps_non_liste_refuse(service):
    async with service.put("/api/appareils", json={"cookeo": 1.0}) as r:
        assert r.status == 400


# --- reglages ---

async def test_lecture_des_reglages_effectifs(service):
    async with service.get("/api/reglages") as r:
        reglages = await r.json()
    assert reglages["marge_restes"] == pytest.approx(1.25)
    assert reglages["fenetre_non_repetition_jours"] == 28
    assert reglages["todo_entity_id"] == "todo.liste_dachats"
    assert reglages["plafonds"] == {}
    assert reglages["types_plat_eligibles"] == ["plat", "accompagnement"]
    assert reglages["bornes"]["marge_restes"] == [1.0, 2.0]


async def test_ecriture_d_un_reglage_et_sa_persistance(service):
    async with service.put("/api/reglages", json={"marge_restes": 1.5}) as r:
        assert r.status == 200
        assert (await r.json())["marge_restes"] == pytest.approx(1.5)
    async with service.get("/api/reglages") as r:
        assert (await r.json())["marge_restes"] == pytest.approx(1.5)
    assert service.contexte["reglages"]["marge_restes"] == pytest.approx(1.5)


async def test_un_reglage_jamais_touche_suit_les_options_de_l_add_on(service):
    async with service.put("/api/reglages", json={"marge_restes": 1.5}):
        pass
    service.contexte["options"]["fenetre_non_repetition_jours"] = 14
    async with service.get("/api/reglages") as r:
        reglages = await r.json()
    assert reglages["fenetre_non_repetition_jours"] == 14, "l'option suit encore"
    assert reglages["marge_restes"] == pytest.approx(1.5), "le reglage modifie, non"


async def test_les_plafonds_se_rangent_a_plat_et_ressortent_groupes(service):
    async with service.put("/api/reglages",
                           json={"plafonds": {"frits_max": 3, "seuil_application": 6}}) as r:
        assert r.status == 200
        reglages = await r.json()
    assert reglages["plafonds"] == {"frits_max": 3, "seuil_application": 6}


@pytest.mark.parametrize(("charge", "attendu"), [
    ({"marge_restes": 0.5}, 400),
    ({"marge_restes": 2.5}, 400),
    ({"fenetre_non_repetition_jours": 400}, 400),
    ({"plafonds": {"frits_max": 99}}, 400),
    ({"todo_entity_id": "sensor.courses"}, 400),
    ({"types_plat_eligibles": []}, 400),
    ({"types_plat_eligibles": ["boisson"]}, 400),
    ({"reglage_invente": 1}, 400),
])
async def test_reglages_hors_bornes_ou_inconnus(service, charge, attendu):
    async with service.put("/api/reglages", json=charge) as r:
        assert r.status == attendu, await r.text()


async def test_les_types_de_plat_eligibles_sont_modifiables(service):
    async with service.put("/api/reglages",
                           json={"types_plat_eligibles": ["plat"]}) as r:
        assert r.status == 200
        assert (await r.json())["types_plat_eligibles"] == ["plat"]


# --- autocompletion du vocabulaire (T075) ---

async def test_autocompletion_sur_le_libelle(service):
    async with service.get("/api/ingredients?q=courg") as r:
        trouves = await r.json()
    assert any(i["slug"] == "courgette" for i in trouves)
    assert all({"slug", "libelle", "categorie", "rayon"} <= set(i) for i in trouves)


async def test_autocompletion_sur_une_formulation(service):
    """« Escalope » est une formulation du blanc de poulet : la recherche doit la trouver."""
    async with service.get("/api/ingredients?q=escalope") as r:
        trouves = await r.json()
    assert "blanc_de_poulet" in {i["slug"] for i in trouves}


async def test_autocompletion_ignore_accents_et_casse(service):
    async with service.get("/api/ingredients?q=Crème") as r:
        assert {i["slug"] for i in await r.json()} & {"creme_fraiche", "creme_liquide"}


async def test_autocompletion_vide_sans_terme(service):
    async with service.get("/api/ingredients") as r:
        assert await r.json() == []


async def test_autocompletion_plafonnee(service):
    async with service.get("/api/ingredients?q=e&limit=5") as r:
        assert len(await r.json()) <= 5
    async with service.get("/api/ingredients?q=e&limit=500") as r:
        assert r.status == 400
