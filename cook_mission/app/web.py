"""Serveur de la web UI, servie en ingress par le Superviseur.

L'authentification est faite par Home Assistant en amont : aucune gestion de jeton ici. Le chemin
de base arrive dans l'en-tete `X-Ingress-Path` et est restitue au client, qui prefixe ses appels.
Format d'erreur et codes : contracts/http-api.md.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
from pathlib import Path
from typing import Any

from aiohttp import web

from . import bus as bus_mod
from . import campagnes as campagnes_mod
from . import courses as courses_mod
from . import extraction, generateur, stockage
from . import series as series_mod
from .journal import logger

_log = logger("web")

PORT = 8099

#: Cle typee du contexte applicatif (aiohttp recommande AppKey plutot qu'une chaine).
CONTEXTE = web.AppKey("contexte", dict)


class ErreurMetier(Exception):
    """Erreur metier portant un code machine. Le middleware la rend au format du contrat."""

    def __init__(self, erreur: str, message: str, statut: int = 422,
                 details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.erreur = erreur
        self.message_metier = message
        self.statut = statut
        self.details = details or {}


_CODES = {400: "requete_invalide", 404: "introuvable", 405: "methode_refusee",
          409: "conflit", 422: "contrainte_metier", 503: "indisponible"}


def _reponse_erreur(erreur: str, message: str, statut: int,
                    details: dict[str, Any] | None = None) -> web.Response:
    return web.json_response(
        {"erreur": erreur, "message": message, "details": details or {}}, status=statut)


@web.middleware
async def middleware_erreurs(request: web.Request, handler: Any) -> web.StreamResponse:
    """Uniformise toute sortie d'erreur sur le format {erreur, message, details}.

    Le second parametre doit s'appeler `handler` : aiohttp le passe en argument nomme.
    """
    try:
        return await handler(request)
    except ErreurMetier as e:
        return _reponse_erreur(e.erreur, e.message_metier, e.statut, e.details)
    except web.HTTPException as e:
        if e.status < 400:
            raise
        return _reponse_erreur(_CODES.get(e.status, "erreur"), e.reason or "erreur", e.status)
    except Exception as e:
        _log.exception("Erreur non geree sur %s %s", request.method, request.path)
        return _reponse_erreur("erreur_interne", str(e), 500)


async def _sante(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    compteurs = await stockage.compteurs_stock(contexte["base"])
    return web.json_response({
        "version": contexte["version"],
        "version_schema": stockage.VERSION_SCHEMA,
        "vocabulaire": {
            "unites": len(contexte["vocabulaire"].unites),
            "ingredients": len(contexte["vocabulaire"].ingredients),
        },
        "stock": compteurs,
        "ingress_path": request.headers.get("X-Ingress-Path", ""),
    })


async def _index(request: web.Request) -> web.StreamResponse:
    fichier = Path(request.app[CONTEXTE]["web"]) / "index.html"
    if not fichier.exists():
        raise ErreurMetier("web_absent", "Fichiers de la web UI introuvables", 503,
                           {"chemin": str(fichier)})
    return web.FileResponse(fichier)


async def _api_introuvable(request: web.Request) -> web.StreamResponse:
    """Attrape-tout des routes d'API inconnues.

    Sans lui, le service statique monte sur `/` repondrait a la place et rendrait un 404
    hors contrat, en `application/octet-stream`.
    """
    raise ErreurMetier("introuvable", f"Route d'API inconnue : {request.path}", 404,
                       {"chemin": request.path})


# ---------------------------------------------------------------------------
# Lecture du corps et des parametres
# ---------------------------------------------------------------------------

async def _corps(request: web.Request) -> dict[str, Any]:
    if not request.can_read_body:
        return {}
    try:
        charge = await request.json()
    except ValueError as e:
        raise ErreurMetier("requete_invalide", f"corps JSON illisible : {e}", 400) from e
    if not isinstance(charge, dict):
        raise ErreurMetier("requete_invalide", "le corps attendu est un objet JSON", 400)
    return charge


def _entier(valeur: Any, nom: str, mini: int, maxi: int, defaut: int | None = None) -> int:
    if valeur is None and defaut is not None:
        return defaut
    try:
        entier = int(valeur)
    except (TypeError, ValueError) as e:
        raise ErreurMetier("requete_invalide", f"{nom} doit etre un entier", 400,
                           {"recu": valeur}) from e
    if not mini <= entier <= maxi:
        raise ErreurMetier("requete_invalide", f"{nom} attendu entre {mini} et {maxi}", 400,
                           {"recu": entier})
    return entier


def _sources(contexte: dict[str, Any], slugs: Any = None) -> list[Any]:
    """Sources demandees, ou toutes celles declarees. Un slug inconnu est un 400."""
    declarees = {source.slug: source for source in contexte.get("sources") or []}
    if not slugs:
        return list(declarees.values())
    if not isinstance(slugs, list):
        raise ErreurMetier("requete_invalide", "sources attendu sous forme de liste", 400)
    inconnues = [slug for slug in slugs if slug not in declarees]
    if inconnues:
        raise ErreurMetier("source_inconnue", "sources inconnues : " + ", ".join(inconnues),
                           400, {"inconnues": inconnues, "connues": sorted(declarees)})
    return [declarees[slug] for slug in slugs]


# ---------------------------------------------------------------------------
# Campagnes (T037)
# ---------------------------------------------------------------------------

def etat_campagne(contexte: dict[str, Any]) -> dict[str, Any] | None:
    """Vue de la campagne en cours dans ce processus, telle que la rend l'API."""
    courante = contexte.get("campagne")
    if not courante:
        return None
    return {"id": courante["id"], "type": courante["type"], "etat": "en_cours",
            "plan": {"par_appareil": courante["plan"].par_appareil,
                     "dediees": courante["plan"].dediees,
                     "generalistes": courante["plan"].generalistes,
                     "reports": courante["plan"].reports},
            **courante["avancement"].en_dict()}


async def _derouler_campagne(contexte: dict[str, Any], sources: list[Any]) -> None:
    """Corps de la tache de campagne. Clot la campagne quoi qu'il arrive."""
    courante = contexte["campagne"]
    base, bus = contexte["base"], contexte.get("bus")
    avancement = courante["avancement"]
    dernier_report = 0

    async def progres(av: campagnes_mod.Avancement) -> None:
        nonlocal dernier_report
        # Un report par tranche de dix recettes : la base est deja ecrite a chaque recette,
        # inutile d'y ajouter un commit de compteurs par fiche.
        if av.recuperees - dernier_report < 10:
            return
        dernier_report = av.recuperees
        await campagnes_mod.avancer(base, courante["id"], av)
        if bus is not None:
            await bus.publier_etat("campagne", "en_cours",
                                   bus_mod.attributs_campagne(etat_campagne(contexte)))

    collecteur = campagnes_mod.Collecteur(
        base, contexte["vocabulaire"], contexte["transport"], sources,
        arret=courante["arret"], progres=progres)
    collecteur_avancement = avancement
    etat_final = "terminee"
    try:
        collecteur_avancement = await collecteur.executer(courante["plan"])
        etat_final = "interrompue" if collecteur_avancement.interrompue else "terminee"
    except asyncio.CancelledError:
        etat_final = "interrompue"
        raise
    except Exception:
        etat_final = "echouee"
        _log.exception("Campagne %s en echec", courante["id"])
    finally:
        courante["avancement"] = collecteur_avancement
        with contextlib.suppress(Exception):
            await campagnes_mod.cloturer(base, courante["id"], etat_final,
                                         collecteur_avancement)
        if bus is not None:
            with contextlib.suppress(Exception):
                await bus.publier_etat(
                    "campagne", etat_final,
                    bus_mod.attributs_campagne({"type": courante["type"],
                                                **collecteur_avancement.en_dict()}))
                await bus.publier_evenement(
                    "campagne_terminee", id=courante["id"], etat=etat_final,
                    **{cle: collecteur_avancement.en_dict()[cle]
                       for cle in ("recuperees", "resolues", "secondaires", "echecs")})
                compteurs = await stockage.compteurs_stock(base)
                await bus.publier_etat("stock", compteurs["resolues"], compteurs)
        contexte["campagne"] = None
        _log.info("Campagne %s %s : %d recuperees, %d resolues, %d secondaires",
                  courante["id"], etat_final, collecteur_avancement.recuperees,
                  collecteur_avancement.resolues, collecteur_avancement.secondaires)


async def lancer_campagne(contexte: dict[str, Any], type_campagne: str, cible: int,
                          slugs: Any = None) -> dict[str, Any]:
    """Prepare et lance une campagne en tache de fond. Partage avec les commandes MQTT."""
    if type_campagne not in ("amorcage", "prechauffage"):
        raise ErreurMetier("requete_invalide",
                           "type attendu : amorcage ou prechauffage", 400,
                           {"recu": type_campagne})
    if contexte.get("campagne") or await campagnes_mod.en_cours(contexte["base"]):
        courante = etat_campagne(contexte) or await campagnes_mod.en_cours(contexte["base"])
        raise ErreurMetier("campagne_en_cours", "une campagne est deja en cours", 409,
                           {"id": courante.get("id")})
    sources = _sources(contexte, slugs)
    if not sources:
        raise ErreurMetier("aucune_source", "aucune source declaree", 503)

    parts = await stockage.parts_cibles(contexte["base"])
    plan = campagnes_mod.planifier(parts, cible, sources, contexte["transport"])
    campagne_id = await campagnes_mod.ouvrir(contexte["base"], type_campagne, cible)
    contexte["campagne"] = {
        "id": campagne_id, "type": type_campagne, "plan": plan,
        "arret": asyncio.Event(),
        "avancement": campagnes_mod.Avancement(cible=cible, reports=list(plan.reports)),
    }
    contexte["campagne"]["tache"] = asyncio.create_task(
        _derouler_campagne(contexte, sources), name=f"campagne-{campagne_id}")
    _log.info("Campagne %s lancee : %s, cible %d, plan %s",
              campagne_id, type_campagne, cible, plan.par_appareil)
    return etat_campagne(contexte) or {}


async def _poster_campagne(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    cible = _entier(corps.get("cible"), "cible", 1, 5000, defaut=250)
    vue = await lancer_campagne(contexte, corps.get("type") or "amorcage", cible,
                               corps.get("sources"))
    return web.json_response(vue, status=202)


async def _lire_campagne(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    identifiant = request.match_info["id"]
    vue = etat_campagne(contexte)
    if vue and vue["id"] == identifiant:
        vue["sources"] = _etat_sources(contexte)
        return web.json_response(vue)
    async with contexte["base"].execute(
        "SELECT * FROM campagne WHERE id = ?", (identifiant,)) as cur:
        ligne = await cur.fetchone()
    if ligne is None:
        raise ErreurMetier("introuvable", f"campagne {identifiant} inconnue", 404)
    return web.json_response(_vue_campagne_persistee(ligne))


def _vue_campagne_persistee(ligne: Any) -> dict[str, Any]:
    """Ligne de la table `campagne` vers la vue de l'API, rapport complet deplie."""
    vue = dict(ligne)
    detail = vue.pop("detail", None)
    if detail:
        with contextlib.suppress(ValueError):
            vue.update(json.loads(detail))
    return vue


async def _interrompre_campagne(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    identifiant = request.match_info["id"]
    courante = contexte.get("campagne")
    if not courante or courante["id"] != identifiant:
        raise ErreurMetier("introuvable", f"aucune campagne {identifiant} en cours", 404)
    courante["arret"].set()
    tache = courante.get("tache")
    if tache is not None:
        with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
            await asyncio.wait_for(asyncio.shield(tache), timeout=30)
    async with contexte["base"].execute(
        "SELECT * FROM campagne WHERE id = ?", (identifiant,)) as cur:
        ligne = await cur.fetchone()
    return web.json_response(_vue_campagne_persistee(ligne) if ligne
                             else {"id": identifiant, "etat": "interrompue"})


async def _importer(request: web.Request) -> web.Response:
    """Import ponctuel d'une recette, par URL ou par identifiant Cookeo."""
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    url, cookeo = (corps.get("url") or "").strip(), (corps.get("cookeo_uuid") or "").strip()
    if bool(url) == bool(cookeo):
        raise ErreurMetier("requete_invalide", "fournir url ou cookeo_uuid, pas les deux", 400)

    if cookeo:
        source = next((s for s in contexte.get("sources") or []
                       if getattr(s, "appareil_dedie", None) == "cookeo"), None)
        if source is None:
            raise ErreurMetier("source_inconnue", "source Cookeo non declaree", 503)
        identifiant = cookeo
    else:
        source = next((s for s in contexte.get("sources") or []
                       if not getattr(s, "appareil_dedie", None) and s.slug in url), None)
        if source is None:
            raise ErreurMetier("source_inconnue",
                               "aucune source declaree ne couvre cette URL", 400,
                               {"url": url})
        identifiant = url

    try:
        brute = await source.recette(contexte["transport"], identifiant)
        extraite = extraction.extraire(brute, contexte["vocabulaire"])
    except extraction.FicheInexploitable as e:
        raise ErreurMetier("fiche_inexploitable", str(e), 422) from e
    except Exception as e:
        raise ErreurMetier("source_indisponible", str(e), 503) from e

    statut, etat = await stockage.enregistrer(contexte["base"], extraite)
    return web.json_response({"id": extraite.id, "statut": statut, "etat": etat,
                              "titre": extraite.titre,
                              "lignes_non_resolues": extraite.lignes_non_resolues})


# ---------------------------------------------------------------------------
# Generation d'une serie (T051, T052, T054)
# ---------------------------------------------------------------------------

#: Bornes du contrat. Elles sont aussi en CHECK dans le schema : la route refuse avant d'ecrire,
#: la base refuserait de toute facon.
NB_REPAS_MIN, NB_REPAS_MAX = 1, 14
MARGE_MIN, MARGE_MAX = 1.0, 2.0


def etat_serie(contexte: dict[str, Any]) -> dict[str, Any] | None:
    courante = contexte.get("serie")
    if not courante:
        return None
    return {"id": courante["id"], "etat": "en_cours",
            "nb_repas_demande": courante["nb_repas"], "convives": courante["convives"]}


def _reel(valeur: Any, nom: str, mini: float, maxi: float, defaut: float) -> float:
    if valeur is None:
        return defaut
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        raise ErreurMetier("requete_invalide", f"{nom} doit etre un nombre", 400,
                           {"recu": valeur})
    if not mini <= float(valeur) <= maxi:
        raise ErreurMetier("requete_invalide", f"{nom} attendu entre {mini} et {maxi}", 400,
                           {"recu": valeur})
    return float(valeur)


async def _derouler_serie(contexte: dict[str, Any]) -> None:
    """Corps de la tache de generation. La serie finit toujours `proposee`, meme partielle."""
    courante = contexte["serie"]
    base, bus = contexte["base"], contexte.get("bus")
    try:
        reglages = await generateur.reglages_depuis_base(
            base, courante["nb_repas"], courante["convives"],
            int((contexte.get("reglages") or {}).get("fenetre_non_repetition_jours", 28)))
        candidats = await generateur.candidats_depuis_base(base, reglages)
        resultat = generateur.composer(candidats, reglages, courante["graine"])
        await series_mod.enregistrer_proposition(base, courante["id"], resultat)
        courante["resultat"] = resultat
        if bus is not None:
            vue = await series_mod.lire(base, courante["id"], resultat.motif)
            await bus.publier_etat("serie", "proposee", bus_mod.attributs_serie(vue))
            await bus.publier_evenement("serie_proposee", id=courante["id"],
                                        repas=len(resultat.repas),
                                        complete=resultat.complete,
                                        relachements=[r["contrainte"]
                                                      for r in resultat.relachements])
    except Exception:
        _log.exception("Generation de la serie %s en echec", courante["id"])
        with contextlib.suppress(Exception):
            await series_mod.abandonner_en_cours(base)
    finally:
        contexte["motifs_series"][courante["id"]] = (
            courante.get("resultat").motif if courante.get("resultat") else "echec")
        contexte["serie"] = None


async def lancer_serie(contexte: dict[str, Any], nb_repas: Any, convives: Any = None,
                       graine: Any = None, marge_restes: Any = None) -> dict[str, Any]:
    """Valide, cree et lance une generation en tache de fond. Partage avec les commandes MQTT."""
    if contexte.get("serie") or await series_mod.en_cours(contexte["base"]):
        courante = etat_serie(contexte) or await series_mod.en_cours(contexte["base"])
        raise ErreurMetier("serie_en_cours", "une generation est deja en cours", 409,
                           {"id": courante.get("id")})
    if contexte.get("campagne"):
        raise ErreurMetier("campagne_en_cours",
                           "une campagne de collecte tourne, le stock bouge encore", 409,
                           {"id": contexte["campagne"]["id"]})

    nb_repas = _entier(nb_repas, "nb_repas", NB_REPAS_MIN, NB_REPAS_MAX)
    marge = _reel(marge_restes, "marge_restes", MARGE_MIN, MARGE_MAX,
                  float((contexte.get("reglages") or {}).get("marge_restes", 1.25)))
    if convives is None:
        convives = await series_mod.convives_actifs(contexte["base"])
    if not isinstance(convives, list) or not convives:
        raise ErreurMetier("requete_invalide", "au moins un convive est requis", 400)
    inconnus = await series_mod.convives_inconnus(contexte["base"], convives)
    if inconnus:
        raise ErreurMetier("convive_inconnu",
                           "convives inconnus ou inactifs : " + ", ".join(inconnus), 400,
                           {"inconnus": inconnus})
    if graine is None:
        graine = secrets.randbelow(1_000_000)
    graine = _entier(graine, "graine", 0, 2 ** 31 - 1)

    serie_id = await series_mod.ouvrir(contexte["base"], nb_repas, convives, graine, marge)
    contexte["serie"] = {"id": serie_id, "nb_repas": nb_repas, "convives": list(convives),
                         "graine": graine, "marge_restes": marge, "resultat": None}
    contexte["serie"]["tache"] = asyncio.create_task(
        _derouler_serie(contexte), name=f"serie-{serie_id}")
    _log.info("Serie %s lancee : %d repas, convives %s, graine %d",
              serie_id, nb_repas, ", ".join(convives), graine)
    return {"id": serie_id, "etat": "en_cours", "graine": graine,
            "nb_repas_demande": nb_repas, "convives": list(convives)}


async def _poster_serie(request: web.Request) -> web.Response:
    corps = await _corps(request)
    vue = await lancer_serie(request.app[CONTEXTE], corps.get("nb_repas"),
                             corps.get("convives"), corps.get("graine"),
                             corps.get("marge_restes"))
    return web.json_response(vue, status=202)


async def _lire_serie(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    identifiant = request.match_info["id"]
    vue = await series_mod.lire(contexte["base"], identifiant,
                                contexte["motifs_series"].get(identifiant))
    if vue is None:
        raise ErreurMetier("introuvable", f"serie {identifiant} inconnue", 404)
    return web.json_response(vue)


async def _refuser_repas(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    identifiant = request.match_info["id"]
    # Un rang hors serie est une ressource absente, pas une requete malformee : le client ne
    # poste que des rangs qu'on lui a donnes. Seul un rang non numerique ou nul est un 400.
    rang = _entier(request.match_info["rang"], "rang", 1, 10 ** 6)

    motif = corps.get("motif")
    if motif not in series_mod.MOTIFS_REFUS:
        raise ErreurMetier("requete_invalide", f"motif de refus inconnu : {motif!r}", 400,
                           {"admis": list(series_mod.MOTIFS_REFUS)})
    ingredient_id = (corps.get("ingredient_id") or "").strip() or None
    if motif == "ingredient" and not ingredient_id:
        raise ErreurMetier("requete_invalide",
                           "le motif 'ingredient' exige un ingredient_id", 400)
    if ingredient_id and ingredient_id not in contexte["vocabulaire"].ingredients:
        raise ErreurMetier("requete_invalide", f"ingredient inconnu : {ingredient_id}", 400,
                           {"ingredient_id": ingredient_id})

    serie = await series_mod.lire(contexte["base"], identifiant)
    if serie is None:
        raise ErreurMetier("introuvable", f"serie {identifiant} inconnue", 404)
    if serie["etat"] != "proposee":
        raise ErreurMetier("etat_invalide",
                           f"une serie {serie['etat']} ne se refuse pas", 409,
                           {"etat": serie["etat"]})

    reglages = await generateur.reglages_depuis_base(
        contexte["base"], serie["nb_repas_demande"], serie["convives"],
        int((contexte.get("reglages") or {}).get("fenetre_non_repetition_jours", 28)))
    candidats = await generateur.candidats_depuis_base(contexte["base"], reglages)
    try:
        repas = await series_mod.refuser(
            contexte["base"], identifiant, rang, motif, ingredient_id,
            (corps.get("convive_slug") or "").strip() or None, reglages, candidats)
    except LookupError as e:
        raise ErreurMetier("introuvable", str(e), 404) from e
    except series_mod.RefusImpossible as e:
        raise ErreurMetier("aucun_remplacant", str(e), 422) from e

    return web.json_response({
        "repas": repas,
        "preference_proposee": series_mod.preference_proposee(
            motif, ingredient_id, (corps.get("convive_slug") or "").strip() or None),
    })


# ---------------------------------------------------------------------------
# Liste de courses (T064, T066)
# ---------------------------------------------------------------------------

def _entite_todo(contexte: dict[str, Any]) -> str:
    return str((contexte.get("reglages") or {}).get("todo_entity_id") or "todo.liste_dachats")


async def _publier_courses(contexte: dict[str, Any], serie_id: str,
                           lignes: list[Any]) -> dict[str, Any]:
    """Publie dans l'entite todo si le Core est joignable. Sans Core, les lignes restent en base.

    C'est le cas d'un add-on demarre hors Superviseur, et celui des tests : la liste existe, elle
    attend juste sa publication, que `POST /api/series/{id}/courses/publier` rejoue.
    """
    core = contexte.get("core")
    if core is None:
        _log.info("Aucun acces au Core : %d lignes de courses restent a publier", len(lignes))
        return {"publiees": 0, "deja_presentes": 0,
                "echecs": [{"ingredient_id": None, "item": None,
                            "motif": "Core de Home Assistant injoignable"}]}
    resultat = await courses_mod.publier(core, _entite_todo(contexte), lignes,
                                        contexte["vocabulaire"])
    await courses_mod.marquer_publiees(contexte["base"], serie_id, lignes)
    bus = contexte.get("bus")
    if bus is not None:
        with contextlib.suppress(Exception):
            await bus.publier_evenement("courses_publiees", serie=serie_id,
                                        publiees=resultat.publiees,
                                        echecs=len(resultat.echecs),
                                        entite=_entite_todo(contexte))
    return resultat.en_dict()


async def _valider_serie(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    identifiant = request.match_info["id"]
    try:
        recettes = await series_mod.valider(contexte["base"], identifiant)
    except LookupError as e:
        raise ErreurMetier("introuvable", str(e), 404) from e
    except series_mod.EtatInvalide as e:
        raise ErreurMetier("etat_invalide", str(e), 409) from e

    apports = await courses_mod.apports_de_la_serie(contexte["base"], identifiant)
    lignes = courses_mod.agreger(apports, contexte["vocabulaire"])
    await courses_mod.enregistrer_lignes(contexte["base"], identifiant, lignes)

    bus = contexte.get("bus")
    if bus is not None:
        with contextlib.suppress(Exception):
            await bus.publier_evenement("serie_validee", id=identifiant,
                                        repas=len(recettes), lignes=len(lignes))
            vue = await series_mod.lire(contexte["base"], identifiant)
            await bus.publier_etat("serie", "validee", bus_mod.attributs_serie(vue))

    publication = await _publier_courses(contexte, identifiant, lignes)
    return web.json_response({
        "etat": "validee", "repas": len(recettes),
        "courses": [ligne.en_dict() for ligne in lignes],
        **publication,
    })


async def _lire_courses(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    identifiant = request.match_info["id"]
    async with contexte["base"].execute(
        "SELECT etat FROM serie_repas WHERE id = ?", (identifiant,)) as cur:
        if await cur.fetchone() is None:
            raise ErreurMetier("introuvable", f"serie {identifiant} inconnue", 404)
    lignes = await courses_mod.lignes_de_la_serie(contexte["base"], identifiant,
                                                 contexte["vocabulaire"])
    return web.json_response({
        "serie": identifiant, "entite": _entite_todo(contexte),
        "a_publier": sum(1 for ligne in lignes if not ligne.publiee),
        "courses": [ligne.en_dict() for ligne in lignes],
    })


async def _republier_courses(request: web.Request) -> web.Response:
    """Rejoue une publication partiellement echouee : seules les lignes non publiees repassent."""
    contexte = request.app[CONTEXTE]
    identifiant = request.match_info["id"]
    lignes = await courses_mod.lignes_de_la_serie(contexte["base"], identifiant,
                                                 contexte["vocabulaire"])
    if not lignes:
        raise ErreurMetier("introuvable",
                           f"aucune liste de courses pour la serie {identifiant}", 404)
    restantes = [ligne for ligne in lignes if not ligne.publiee]
    if not restantes:
        return web.json_response({"publiees": 0, "deja_presentes": len(lignes), "echecs": [],
                                  "a_publier": 0})
    publication = await _publier_courses(contexte, identifiant, restantes)
    return web.json_response({**publication,
                              "a_publier": sum(1 for ligne in restantes if not ligne.publiee)})


async def _lister_convives(request: web.Request) -> web.Response:
    """Convives et leurs preferences. L'ecran Generation en a besoin des maintenant ; le PUT des
    preferences arrive avec les reglages (T072)."""
    contexte = request.app[CONTEXTE]
    async with contexte["base"].execute(
        "SELECT slug, libelle, person_entity, actif FROM convive ORDER BY slug") as cur:
        convives = [dict(ligne) async for ligne in cur]
    par_slug = {convive["slug"]: {**convive, "aime": [], "exclut": []}
                for convive in convives}
    async with contexte["base"].execute(
        "SELECT convive_slug, ingredient_id, sens FROM preference_convive"
        " ORDER BY ingredient_id") as cur:
        async for slug, ingredient_id, sens in cur:
            if slug in par_slug:
                par_slug[slug]["aime" if sens == "aime" else "exclut"].append(ingredient_id)
    return web.json_response(list(par_slug.values()))


async def _confirmer_preference(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    convive = (corps.get("convive_slug") or "").strip()
    ingredient = (corps.get("ingredient_id") or "").strip()
    sens = (corps.get("sens") or "").strip()
    if sens not in stockage.SENS_PREFERENCE:
        raise ErreurMetier("requete_invalide", f"sens inconnu : {sens!r}", 400,
                           {"admis": list(stockage.SENS_PREFERENCE)})
    if ingredient not in contexte["vocabulaire"].ingredients:
        raise ErreurMetier("requete_invalide", f"ingredient inconnu : {ingredient}", 400,
                           {"rejetes": [ingredient]})
    if await series_mod.convives_inconnus(contexte["base"], [convive]):
        raise ErreurMetier("requete_invalide", f"convive inconnu ou inactif : {convive}", 400,
                           {"rejetes": [convive]})
    await series_mod.confirmer_preference(contexte["base"], convive, ingredient, sens)
    return web.json_response({"convive_slug": convive, "ingredient_id": ingredient,
                              "sens": sens, "origine": "refus_motive"})


# ---------------------------------------------------------------------------
# Stock (T038)
# ---------------------------------------------------------------------------

def _enum_parametre(request: web.Request, nom: str, admis: tuple[str, ...]) -> str | None:
    valeur = request.query.get(nom)
    if valeur in (None, ""):
        return None
    if valeur not in admis:
        raise ErreurMetier("requete_invalide", f"{nom} inconnu", 400,
                           {"recu": valeur, "admis": list(admis)})
    return valeur


async def _lister_recettes(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    filtres = {
        "etat": _enum_parametre(request, "etat", stockage.ETATS_RECETTE),
        "proteine": _enum_parametre(request, "proteine", stockage.PROTEINES),
        "type_plat": _enum_parametre(request, "type_plat", stockage.TYPES_PLAT),
        "appareil": request.query.get("appareil") or None,
        "q": request.query.get("q") or None,
        "eligible": request.query.get("eligible") in ("1", "true", "vrai"),
    }
    limite = _entier(request.query.get("limit"), "limit", 1, stockage.LIMITE_MAX, defaut=50)
    decalage = _entier(request.query.get("offset"), "offset", 0, 10 ** 9, defaut=0)
    return web.json_response(
        await stockage.lister_recettes(contexte["base"], filtres, limite, decalage))


async def _lire_recette(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    recette = await stockage.recette_complete(contexte["base"], request.match_info["id"])
    if recette is None:
        raise ErreurMetier("introuvable", f"recette {request.match_info['id']} inconnue", 404)
    return web.json_response(recette)


async def _ecarter_recette(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    motif = (corps.get("motif") or "").strip()
    if not motif:
        raise ErreurMetier("requete_invalide", "un ecart exige un motif", 400)
    if not await stockage.ecarter(contexte["base"], request.match_info["id"], motif):
        raise ErreurMetier("introuvable", f"recette {request.match_info['id']} inconnue", 404)
    return web.json_response({"id": request.match_info["id"], "etat": "ecartee",
                              "motif": motif})


# ---------------------------------------------------------------------------
# Etat general (T039)
# ---------------------------------------------------------------------------

def _etat_sources(contexte: dict[str, Any]) -> list[dict[str, Any]]:
    transport = contexte.get("transport")
    sorties = []
    for source in contexte.get("sources") or []:
        etat = transport.etat(source.slug) if transport is not None else None
        sorties.append({
            "slug": source.slug,
            "appareil_dedie": getattr(source, "appareil_dedie", None),
            "active": bool(etat.active) if etat else True,
            "echecs_consecutifs": etat.echecs_consecutifs if etat else 0,
            "dernier_motif": etat.dernier_motif if etat else None,
        })
    return sorties


async def _etat(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    base = contexte["base"]
    reglages = contexte.get("reglages") or {}
    fenetre = int(reglages.get("fenetre_non_repetition_jours", 28))
    compteurs = await stockage.compteurs_stock(base)
    seuil = await stockage.seuil_non_repetition(base, fenetre)
    async with base.execute(
        "SELECT id, etat, nb_repas_demande FROM serie_repas WHERE etat = 'en_cours'"
        " LIMIT 1") as cur:
        serie = await cur.fetchone()
    campagne = etat_campagne(contexte) or await campagnes_mod.en_cours(base)
    return web.json_response({
        "stock": {cle: compteurs[cle] for cle in
                  ("resolues", "brutes", "en_consolidation", "ecartees", "eligibles",
                   "par_type_plat")},
        "stock_par_appareil": compteurs["par_appareil"],
        "seuil_non_repetition": seuil,
        "alerte_stock": compteurs["eligibles"] < seuil,
        "campagne_en_cours": campagne,
        "serie_en_cours": etat_serie(contexte) or (dict(serie) if serie else None),
        "lignes_en_attente": compteurs["lignes_en_attente"],
        "categories_en_attente": compteurs["categories_en_attente"],
        "sources": _etat_sources(contexte),
        "reglages": {"fenetre_non_repetition_jours": fenetre,
                     "marge_restes": reglages.get("marge_restes", 1.25),
                     "types_plat_eligibles": list(stockage.TYPES_PLAT_ELIGIBLES)},
    })


def construire(contexte: dict[str, Any]) -> web.Application:
    # Les motifs de serie sont en memoire : `stock_insuffisant` qualifie une generation, pas la
    # serie elle-meme, qui reste `proposee` au modele. Un redemarrage les perd, et c'est sans
    # consequence : la serie et ses repas, eux, sont en base.
    contexte.setdefault("motifs_series", {})
    contexte.setdefault("serie", None)
    app = web.Application(middlewares=[middleware_erreurs])
    app[CONTEXTE] = contexte
    app.router.add_get("/api/sante", _sante)
    app.router.add_get("/api/etat", _etat)
    app.router.add_post("/api/campagnes", _poster_campagne)
    app.router.add_get("/api/campagnes/{id}", _lire_campagne)
    app.router.add_delete("/api/campagnes/{id}", _interrompre_campagne)
    app.router.add_post("/api/import", _importer)
    app.router.add_get("/api/recettes", _lister_recettes)
    app.router.add_get("/api/recettes/{id}", _lire_recette)
    app.router.add_post("/api/recettes/{id}/ecarter", _ecarter_recette)
    app.router.add_get("/api/convives", _lister_convives)
    app.router.add_post("/api/series", _poster_serie)
    app.router.add_get("/api/series/{id}", _lire_serie)
    app.router.add_post("/api/series/{id}/repas/{rang}/refus", _refuser_repas)
    app.router.add_post("/api/series/{id}/preferences/confirmer", _confirmer_preference)
    app.router.add_post("/api/series/{id}/valider", _valider_serie)
    app.router.add_get("/api/series/{id}/courses", _lire_courses)
    app.router.add_post("/api/series/{id}/courses/publier", _republier_courses)
    # L'attrape-tout d'API precede le service statique : l'ordre d'enregistrement decide.
    app.router.add_route("*", "/api/{reste:.*}", _api_introuvable)
    app.router.add_get("/", _index)
    racine = Path(contexte["web"])
    if racine.exists():
        app.router.add_static("/", racine, show_index=False)
    return app


async def demarrer(contexte: dict[str, Any], port: int | None = None) -> web.AppRunner:
    """Demarre le site. `port` a 0 fait choisir un port libre, ce qu'utilisent les tests."""
    app = construire(contexte)
    coureur = web.AppRunner(app, access_log=None)
    await coureur.setup()
    if port is None:
        port = int(os.environ.get("COOK_MISSION_PORT", PORT))
    site = web.TCPSite(coureur, "0.0.0.0", port)
    await site.start()
    effectif = site._server.sockets[0].getsockname()[1] if site._server else port
    contexte["port"] = effectif
    _log.info("Web UI en ecoute sur le port %s", effectif)
    return coureur
