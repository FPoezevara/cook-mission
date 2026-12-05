"""Coherence entre la web UI et le serveur (T041).

La web UI est du JavaScript sans test unitaire : les deux fautes qu'elle peut faire sans que rien
ne s'en apercoive sont d'appeler une route qui n'existe pas et de viser un identifiant de balise
absent de la page. Les deux se verifient statiquement, et c'est ce que fait ce fichier.
"""
from __future__ import annotations

import re
from pathlib import Path

from app import web

RACINE = Path(__file__).resolve().parents[2]
WEB = RACINE / "cook_mission" / "web"

#: Balises construites par le script lui-meme, donc absentes de index.html.
IDS_DYNAMIQUES = {"ecarter"}

#: Routes servies par l'add-on, par prefixe litteral tel qu'il apparait dans app.js.
PREFIXES_SERVIS = {
    "/api/sante": "/api/sante",
    "/api/etat": "/api/etat",
    "/api/campagnes": "/api/campagnes",
    "/api/categories": "/api/categories",
    "/api/campagnes/": "/api/campagnes/{id}",
    "/api/recettes": "/api/recettes",
    "/api/recettes/": "/api/recettes/{id}",
    "/api/convives": "/api/convives",
    "/api/convives/": "/api/convives/{slug}",
    "/api/appareils": "/api/appareils",
    "/api/reglages": "/api/reglages",
    "/api/ingredients": "/api/ingredients",
    "/api/consolidation/export": "/api/consolidation/export",
    "/api/consolidation/lots": "/api/consolidation/lots",
    "/api/consolidation/lots/": "/api/consolidation/lots/{id}/import",
    "/api/series": "/api/series",
    "/api/series/": "/api/series/{id}",
    "/api/series/{id}/valider": "/api/series/{id}/valider",
    "/api/series/{id}/courses": "/api/series/{id}/courses",
}


def _script() -> str:
    return (WEB / "app.js").read_text(encoding="utf-8")


def _page() -> str:
    return (WEB / "index.html").read_text(encoding="utf-8")


def test_identifiants_vises_par_le_script_existent_dans_la_page():
    page = _page()
    vises = set(re.findall(r'el\("([\w-]+)"\)', _script())) - IDS_DYNAMIQUES
    absents = sorted(i for i in vises if f'id="{i}"' not in page)
    assert not absents, f"identifiants absents de index.html : {absents}"


def test_selecteurs_du_script_existent_dans_la_page():
    page = _page()
    for selecteur in re.findall(r'querySelectorAll\("#([\w-]+)', _script()):
        assert f'id="{selecteur}"' in page, selecteur


def test_routes_appelees_par_le_script_sont_servies():
    canoniques = {ressource.canonical for ressource in web.construire({
        "version": "0.1.0", "base": None, "vocabulaire": None, "web": str(WEB),
    }).router.resources()}
    appelees = set(re.findall(r'api\("(/api/[\w/]*)', _script()))
    assert appelees, "aucun appel d'API detecte, l'extraction est a revoir"
    for chemin in appelees:
        attendue = PREFIXES_SERVIS.get(chemin)
        assert attendue, f"la web UI appelle {chemin}, qui n'est pas une route declaree"
        assert attendue in canoniques, f"{attendue} absente du routeur"


def test_la_route_du_garde_manger_est_appelee_et_servie():
    """Le chemin est concatene dans app.js : l'extraction par prefixe ne le voit pas."""
    canoniques = {ressource.canonical for ressource in web.construire({
        "version": "0.1.0", "base": None, "vocabulaire": None, "web": str(WEB),
    }).router.resources()}
    assert "/api/series/{id}/courses/garde-manger" in canoniques
    assert '"/courses/garde-manger"' in _script()


def test_aucun_appel_de_cdn_dans_la_page():
    """En ingress, rien d'exterieur n'est joignable : la page doit tenir sur ses trois fichiers."""
    page = _page()
    assert "http://" not in page
    assert "https://" not in page
    assert set(re.findall(r'(?:src|href)="([^"]+)"', page)) == {"style.css", "app.js"}
