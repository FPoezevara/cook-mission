"""Adaptateurs des catalogues web (T031) : enumeration par sitemap et analyse par recipe-scrapers.

Aucune requete ne sort : le transport rend les fixtures de `tests/fixtures/web/`. La propriete de
fond verifiee ici est qu'aucune URL n'est fabriquee : tout ce que la source rend vient d'un
sitemap que le site declare.
"""
from __future__ import annotations

import gzip
from pathlib import Path

import pytest
from app import extraction
from app.ingredients import charger
from app.sources import (
    cuisineaz,
    journaldesfemmes,
    marmiton,
    recette_plus,
    sept_cent_cinquante_g,
)
from app.sources.base import Reponse, Transport
from app.sources.web import Catalogue, SourceWeb, lire_sitemap

RACINE = Path(__file__).resolve().parents[2]
FIXTURES = RACINE / "tests" / "fixtures" / "web"

ROBOTS = b"User-agent: *\nAllow: /\nSitemap: https://exemple.test/sitemapindex.xml\n"
ROBOTS_SANS_SITEMAP = b"User-agent: *\nAllow: /\n"


async def _ne_dort_pas(_):
    return None


def fixture(nom):
    return (FIXTURES / nom).read_bytes()


class Reseau:
    """Executeur hors ligne : rend une reponse programmee par motif d'URL."""

    def __init__(self, reponses, robots=ROBOTS):
        self.reponses = dict(reponses)
        self.robots = robots
        self.appels = []

    async def __call__(self, methode, url, entetes, corps):
        self.appels.append(url)
        assert entetes.get("User-Agent", "").startswith("CookMission/")
        if url.endswith("/robots.txt"):
            return Reponse(200, self.robots, {})
        for motif, reponse in self.reponses.items():
            if motif in url:
                return reponse
        return Reponse(404, b"", {})


def transport(reseau):
    return Transport(reseau, horloge=lambda: 0.0, dormir=_ne_dort_pas)


CATALOGUE_TEST = Catalogue(slug="exemple", hote="exemple.test",
                           motif_recette=r"/recettes/recette[_-]", scraper_dedie=False)


def source_test():
    return SourceWeb(CATALOGUE_TEST)


# --- lecture d'un sitemap ---

def test_index_et_urlset_distingues():
    enfants, pages = lire_sitemap(fixture("sitemapindex.xml").decode())
    assert len(enfants) == 2
    assert pages == []
    enfants, pages = lire_sitemap(fixture("urlset.xml").decode())
    assert enfants == []
    assert len(pages) == 5


def test_sitemap_illisible_ne_leve_pas():
    assert lire_sitemap("<pas du xml") == ([], [])
    assert lire_sitemap("") == ([], [])


# --- enumeration ---

async def test_enumeration_suit_l_index_puis_filtre_par_motif():
    reseau = Reseau({"sitemapindex.xml": Reponse(200, fixture("sitemapindex.xml"), {}),
                     "sitemap-recettes-1.xml": Reponse(200, fixture("urlset.xml"), {})})
    urls = [u async for u in source_test().identifiants(transport(reseau))]
    assert urls == [
        "https://exemple.test/recettes/recette_poulet-au-curry_1.aspx",
        "https://exemple.test/recettes/recette_gratin-de-courgettes_2.aspx",
        "https://exemple.test/recettes/recette_tarte-aux-pommes_3.aspx",
    ]
    # La page de magazine est ecartee, le doublon n'est rendu qu'une fois.
    assert all("/recettes/recette" in u for u in urls)
    # Rien n'est fabrique : chaque URL rendue figurait dans le sitemap.
    assert all(u.encode() in fixture("urlset.xml") for u in urls)


async def test_cible_arrete_l_enumeration():
    reseau = Reseau({"sitemapindex.xml": Reponse(200, fixture("sitemapindex.xml"), {}),
                     "sitemap-recettes-1.xml": Reponse(200, fixture("urlset.xml"), {})})
    urls = [u async for u in source_test().identifiants(transport(reseau), cible=2)]
    assert len(urls) == 2


async def test_sitemap_gzip_accepte():
    reseau = Reseau({"sitemapindex.xml": Reponse(200, fixture("sitemapindex.xml"), {}),
                     "sitemap-recettes-1.xml": Reponse(
                         200, gzip.compress(fixture("urlset.xml")), {})})
    urls = [u async for u in source_test().identifiants(transport(reseau))]
    assert len(urls) == 3


async def test_sans_sitemap_declare_essai_de_la_racine():
    reseau = Reseau({"/sitemap.xml": Reponse(200, fixture("urlset.xml"), {})},
                    robots=ROBOTS_SANS_SITEMAP)
    urls = [u async for u in source_test().identifiants(transport(reseau))]
    assert len(urls) == 3
    assert "https://exemple.test/sitemap.xml" in reseau.appels


async def test_sitemaps_connus_utilises_avant_le_nom_conventionnel():
    """Une URL de plan observee sur le site passe devant /sitemap.xml, et robots.txt devant tout."""
    catalogue = Catalogue(slug="exemple", hote="exemple.test",
                          motif_recette=r"/recettes/recette[_-]",
                          sitemaps=("https://exemple.test/plan/recettes.xml",))
    reseau = Reseau({"/plan/recettes.xml": Reponse(200, fixture("urlset.xml"), {})},
                    robots=ROBOTS_SANS_SITEMAP)
    urls = [u async for u in SourceWeb(catalogue).identifiants(transport(reseau))]
    assert len(urls) == 3
    assert "https://exemple.test/plan/recettes.xml" in reseau.appels
    assert not any(u.endswith("/sitemap.xml") for u in reseau.appels)


async def test_sitemap_inaccessible_n_arrete_pas():
    reseau = Reseau({"sitemapindex.xml": Reponse(200, fixture("sitemapindex.xml"), {})})
    # Les deux sitemaps enfants repondent 404 : l'enumeration se termine sans rien rendre.
    assert [u async for u in source_test().identifiants(transport(reseau))] == []


async def test_motif_faux_ne_rend_rien_et_se_voit(caplog):
    catalogue = Catalogue(slug="exemple", hote="exemple.test", motif_recette=r"/introuvable/")
    reseau = Reseau({"sitemapindex.xml": Reponse(200, fixture("sitemapindex.xml"), {}),
                     "sitemap-recettes-1.xml": Reponse(200, fixture("urlset.xml"), {})})
    with caplog.at_level("WARNING"):
        urls = [u async for u in SourceWeb(catalogue).identifiants(transport(reseau))]
    assert urls == []
    assert any("motif de recette est" in m for m in caplog.messages)


# --- fiche ---

async def test_recette_delegue_l_analyse(monkeypatch):
    reseau = Reseau({"/recettes/recette_x_1": Reponse(200, fixture("recette.html"), {})})
    vus = {}

    def faux_normaliser(html, url, slug, scraper_dedie=True):
        vus.update(html=html, url=url, slug=slug, dedie=scraper_dedie)
        return {"source_slug": slug, "url_canonique": url, "titre": "T", "lignes": []}

    monkeypatch.setattr(extraction, "normaliser_html", faux_normaliser)
    brute = await source_test().recette(transport(reseau),
                                        "https://exemple.test/recettes/recette_x_1.aspx")
    assert brute["url_canonique"].endswith("recette_x_1.aspx")
    assert vus["slug"] == "exemple"
    assert vus["dedie"] is False
    assert "schema.org" in vus["html"]


async def test_chaine_complete_jusqu_a_la_recette_extraite():
    """Chemin reel : HTML -> recipe-scrapers -> extraction -> tags deduits."""
    pytest.importorskip("recipe_scrapers")
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    reseau = Reseau({"/recettes/recette_poulet": Reponse(200, fixture("recette.html"), {})})
    brute = await source_test().recette(
        transport(reseau), "https://exemple.test/recettes/recette_poulet-au-curry_1.aspx")
    extraite = extraction.extraire(brute, voc)
    assert extraite.titre.startswith("Poulet au curry")
    assert extraite.parts == 4
    assert extraite.parts_supposees == 0
    assert extraite.duree_min == 35
    assert len(extraite.lignes) == 5
    assert extraite.appareil == "poele"
    assert extraite.proteine == "volaille"
    assert extraite.feculent == "riz"
    assert extraite.lignes_non_resolues == 0
    assert extraite.type_plat == "plat", "la categorie schema.org alimente le type de plat"
    assert all(ligne.analyse_par == "regles" for ligne in extraite.lignes)


async def test_page_sans_categorie_reste_hors_generation():
    """Sans categorie declaree, `type_plat` reste NULL : la recette est en stock, pas eligible.

    C'est le choix conservateur de FR-016b. Il a un cout, et il est mesurable : une source qui ne
    declare jamais de categorie ne nourrit pas la generation, seulement le stock.
    """
    pytest.importorskip("recipe_scrapers")
    voc = charger(RACINE / "cook_mission" / "vocabulaire")
    reseau = Reseau({"/recettes/recette_mousse": Reponse(
        200, fixture("recette-sans-categorie.html"), {})})
    brute = await source_test().recette(
        transport(reseau), "https://exemple.test/recettes/recette_mousse_9.aspx")
    extraite = extraction.extraire(brute, voc)
    assert extraite.type_plat is None
    assert extraite.lignes_non_resolues == 0


async def test_page_sans_balisage_de_recette_refusee():
    pytest.importorskip("recipe_scrapers")
    reseau = Reseau({"/recettes/recette_vide": Reponse(
        200, b"<html><body><p>rien a voir</p></body></html>", {})})
    with pytest.raises(extraction.FicheInexploitable):
        await source_test().recette(transport(reseau),
                                    "https://exemple.test/recettes/recette_vide_1.aspx")


# --- motifs mesures sur les sites reels ---

#: URL observees le 04/12/2026 par `tools/sitemap_sonde.py` dans les sitemaps des sites, avec le
#: verdict attendu. Ce sont des mesures, pas des hypotheses : les faux positifs listes ici ont
#: reellement ete retenus par les motifs d'origine, et c'est ce qui les a fait corriger.
URLS_MESUREES = [
    (marmiton, "https://www.marmiton.org/recettes/recette_la-vraie-tartiflette_17634.aspx", True),
    # Relevees dans wsitemap_recipes_1.xml le 04/12/2026 : 5 000 URL, 5 000 retenues.
    (marmiton,
     "https://www.marmiton.org/recettes/recette_buche-vanille-noix-de-pecan_540450.aspx", True),
    (marmiton, "https://www.marmiton.org/recettes/"
               "recette_ecrase-de-pommes-de-terre-aux-coques-et-beurre-citronne_540413.aspx",
     True),
    # Article editorial publie sous /recettes/ : retenu a tort par le motif d'origine.
    (marmiton, "https://www.marmiton.org/recettes/recette-de-courgette-bluffe-toujours-mes-"
               "invites-voici-comment-preparer-un-tiramisu-sale-bis-s4115723.html", False),
    (marmiton, "https://www.marmiton.org/accompagnements-plats-noel/fini-le-gratin-dauphinois-"
               "je-prepare-depuis-3-ans-ce-tian-d-hiver-s4141780.html", False),
    (marmiton, "https://www.marmiton.org/restaurants/un-nouveau-menu-debarque-s4141794.html",
     False),
    (cuisineaz, "https://www.cuisineaz.com/recettes/charly-royal-le-royal-chocolat-revisite-"
                "facon-buche-vu-dans-le-meilleur-patissier-126969.aspx", True),
    (cuisineaz, "https://www.cuisineaz.com/magazine/dossier-de-noel.aspx", False),
    (journaldesfemmes, "https://cuisine.journaldesfemmes.fr/recette/"
                       "3282497-escalope-a-la-creme-facon-laurent-mariotte", True),
    (journaldesfemmes, "https://cuisine.journaldesfemmes.fr/magazine/un-article", False),
    (journaldesfemmes, "https://cuisine.journaldesfemmes.fr/recette/", False),
    # Pages de categories de recette.plus : retenues a tort par le motif d'origine.
    (recette_plus, "https://www.recette.plus/recettes/", False),
    (recette_plus, "https://www.recette.plus/recettes/aperitifs/amuse-bouche/", False),
    (recette_plus, "https://www.recette.plus/menu-de-la-semaine.html", False),
    (recette_plus, "https://www.recette.plus/recettes/aperitifs/amuse-bouche/"
                   "mini-quiches-lorraines.html", True),
]


@pytest.mark.parametrize(("module", "url", "attendu"), URLS_MESUREES,
                         ids=[f"{m.CATALOGUE.slug}-{i}"
                              for i, (m, _, _) in enumerate(URLS_MESUREES)])
def test_motif_de_recette_sur_des_url_reelles(module, url, attendu):
    import re
    assert bool(re.search(module.CATALOGUE.motif_recette, url)) is attendu


#: Noms de plan **releves** le 04/12/2026 par `tools/sitemap_sonde.py`, et ce que le filtre doit
#: en faire. Les noms sont ceux des sites, pas des suppositions : chez Marmiton le plan des
#: recettes s'appelle `wsitemap_recipes_index.xml`, en anglais, ce qu'un filtre cherchant
#: « recette » aurait manque.
SITEMAPS_MESURES = [
    (marmiton, "https://www.marmiton.org/wsitemap_recipes_index.xml", True),
    (marmiton, "https://www.marmiton.org/wsitemap_recipes_7.xml", True),
    (marmiton, "https://www.marmiton.org/wsitemap_news_1.xml?v=3", False),
    (marmiton, "https://www.marmiton.org/wsitemap_articles_index.xml", False),
    (marmiton, "https://www.marmiton.org/wsitemap_images_index.xml", False),
    (marmiton, "https://www.marmiton.org/wsitemap_videos_index.xml", False),
    (marmiton, "https://www.marmiton.org/wsitemap_tags_index.xml", False),
    (marmiton, "https://www.marmiton.org/wsitemap_sections_index.xml", False),
    (marmiton, "https://www.marmiton.org/sitemap-410-deleted.xml", False),
    (marmiton, "https://www.marmiton.org/forum/sitemap_new", False),
    (cuisineaz, "https://www.cuisineaz.com/xml/sitemap.xml", True),
    (cuisineaz, "https://www.cuisineaz.com/xml/sitemap-cuisineaz-recette-1.xml", True),
    (cuisineaz, "https://www.cuisineaz.com/xml/sitemap-cuisineaz-recette-10.xml", True),
    (cuisineaz, "https://www.cuisineaz.com/xml/sitemap-cuisineaz-article-2.xml", False),
    (cuisineaz, "https://www.cuisineaz.com/xml/sitemap-cuisineaz-categories-1.xml", False),
    (cuisineaz, "https://www.cuisineaz.com/xml/sitemap-cuisineaz-diaporama-1.xml", False),
    (cuisineaz, "https://www.cuisineaz.com/xml/sitemap-cuisineaz-video-1.xml", False),
    (cuisineaz, "https://www.cuisineaz.com/xml/google.xml", False),
    (journaldesfemmes, "https://cuisine.journaldesfemmes.fr/sitemap/", True),
    (journaldesfemmes,
     "https://cuisine.journaldesfemmes.fr/sitemap/?code=cuisine_jdf_recipe&type=last", True),
    (journaldesfemmes,
     "https://cuisine.journaldesfemmes.fr/sitemap/?code=cuisine_jdf_recipe&page=2", True),
    (journaldesfemmes,
     "https://cuisine.journaldesfemmes.fr/sitemap/?code=jdf_content&type=last", False),
    (journaldesfemmes, "https://cuisine.journaldesfemmes.fr/sitemap/?code=jdf_tag", False),
    (recette_plus, "https://www.recette.plus/sitemap.xml", True),
    (recette_plus, "https://www.recette.plus/news_pages.xml", True),
    (recette_plus, "https://www.recette.plus/static_pages.xml", False),
    (recette_plus, "https://www.recette.plus/category_pages.xml", False),
]


def test_750g_ecarte_faute_de_plan_de_site():
    """Mesure du 04/12/2026 : robots.txt sans directive Sitemap, quatre noms usuels en 404."""
    assert sept_cent_cinquante_g.CATALOGUE.actif is False


def test_seuls_les_catalogues_actifs_entrent_en_campagne():
    from app import sources as registre
    slugs = [s.slug for s in registre.toutes()]
    assert slugs[0] == "cookeo", "la source dediee passe en tete (FR-010b)"
    assert "750g" not in slugs
    assert {"marmiton", "cuisineaz", "journaldesfemmes", "recette_plus"} <= set(slugs)


# --- declarations par site ---

@pytest.mark.parametrize("module", [marmiton, sept_cent_cinquante_g, cuisineaz,
                                    journaldesfemmes, recette_plus])
def test_chaque_catalogue_est_declare_correctement(module):
    source = module.source()
    assert source.appareil_dedie is None, "aucun catalogue web n'est source dediee (FR-010b)"
    assert source.respecte_robots is True
    assert source.racine.startswith("https://")
    assert source.slug and " " not in source.slug


def test_slugs_des_catalogues_distincts():
    slugs = [m.source().slug for m in (marmiton, sept_cent_cinquante_g, cuisineaz,
                                       journaldesfemmes, recette_plus)]
    assert len(set(slugs)) == len(slugs)
    assert "750g" in slugs


def test_hotes_couverts_par_recipe_scrapers():
    """Constat verifie : le Journal des femmes n'a pas de scraper dedie, les quatre autres oui."""
    scrapers = pytest.importorskip("recipe_scrapers")
    from recipe_scrapers._utils import get_host_name
    for module in (marmiton, sept_cent_cinquante_g, cuisineaz, recette_plus):
        catalogue = module.CATALOGUE
        hote = get_host_name(f"https://{catalogue.hote}/x")
        assert hote in scrapers.SCRAPERS, f"{hote} n'est plus couvert"
        assert catalogue.scraper_dedie is True
    hote = get_host_name(f"https://{journaldesfemmes.CATALOGUE.hote}/x")
    assert hote not in scrapers.SCRAPERS
    assert journaldesfemmes.CATALOGUE.scraper_dedie is False
