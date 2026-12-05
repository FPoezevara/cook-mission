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
from . import consolidation, extraction, generateur, stockage
from . import courses as courses_mod
from . import ingredients as ingredients_mod
from . import series as series_mod
from .ingredients import normaliser as normaliser_terme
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
                # Le stock vient de bouger : c'est le moment ou l'alerte a un sens (FR-035).
                await bus_mod.publier_etats(
                    bus, base,
                    int((contexte.get("reglages") or {}).get("fenetre_non_repetition_jours", 28)),
                    alerter=True)
        contexte["campagne"] = None
        _log.info("Campagne %s %s : %d recuperees, %d resolues, %d secondaires",
                  courante["id"], etat_final, collecteur_avancement.recuperees,
                  collecteur_avancement.resolues, collecteur_avancement.secondaires)


async def ceder_le_fond(contexte: dict[str, Any], motif: str) -> bool:
    """Interrompt une campagne de fond pour laisser la main a l'utilisateur (T083).

    Le prechauffage tourne entre deux usages : il ne doit jamais faire attendre Francis ni lui
    opposer un 409. Une campagne lancee par l'utilisateur, elle, n'est pas interrompue.
    """
    courante = contexte.get("campagne")
    if not courante or not courante.get("fond"):
        return False
    _log.info("Prechauffage interrompu : %s", motif)
    courante["arret"].set()
    tache = courante.get("tache")
    if tache is not None:
        with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError, Exception):
            await asyncio.wait_for(asyncio.shield(tache), timeout=20)
    contexte["campagne"] = None
    return True


async def lancer_campagne(contexte: dict[str, Any], type_campagne: str, cible: int,
                          slugs: Any = None, fond: bool = False) -> dict[str, Any]:
    """Prepare et lance une campagne en tache de fond. Partage avec les commandes MQTT."""
    if type_campagne not in ("amorcage", "prechauffage"):
        raise ErreurMetier("requete_invalide",
                           "type attendu : amorcage ou prechauffage", 400,
                           {"recu": type_campagne})
    if not fond:
        await ceder_le_fond(contexte, "campagne demandee par l'utilisateur")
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
        "id": campagne_id, "type": type_campagne, "plan": plan, "fond": fond,
        "arret": asyncio.Event(),
        "avancement": campagnes_mod.Avancement(cible=cible, reports=list(plan.reports)),
    }
    contexte["campagne"]["tache"] = asyncio.create_task(
        _derouler_campagne(contexte, sources), name=f"campagne-{campagne_id}")
    _log.info("Campagne %s lancee%s : %s, cible %d, plan %s",
              campagne_id, " en fond" if fond else "", type_campagne, cible,
              plan.par_appareil)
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


def _parametres_de_composition(contexte: dict[str, Any]) -> dict[str, Any]:
    """Ce que les reglages apportent a une composition : fenetre, plafonds, types de plat admis.

    Les deux entrees de la generation, le lancement et le refus d'un repas, passent par ici : sans
    ca un remplacant obeirait a d'autres regles que la serie dans laquelle il entre. Une cle
    absente des reglages reste au defaut de `contraintes.PLAFONDS_DEFAUT`.
    """
    reglages = contexte.get("reglages") or {}
    plafonds = reglages.get("plafonds") or None
    types = reglages.get("types_plat_eligibles") or None
    return {
        "fenetre_jours": int(reglages.get("fenetre_non_repetition_jours", 28)),
        "plafonds": {cle: int(valeur) for cle, valeur in plafonds.items()} if plafonds else None,
        "types_eligibles": list(types) if types else None,
        "duree_confort": reglages.get("duree_confort_min"),
        "plancher_jours": reglages.get("fenetre_plancher_jours"),
    }


async def _derouler_serie(contexte: dict[str, Any]) -> None:
    """Corps de la tache de generation. La serie finit toujours `proposee`, meme partielle."""
    courante = contexte["serie"]
    base, bus = contexte["base"], contexte.get("bus")
    try:
        reglages = await generateur.reglages_depuis_base(
            base, courante["nb_repas"], courante["convives"],
            **_parametres_de_composition(contexte))
        candidats = await generateur.candidats_depuis_base(base, reglages)
        resultat = generateur.composer(candidats, reglages, courante["graine"])
        await series_mod.enregistrer_proposition(base, courante["id"], resultat)
        courante["resultat"] = resultat
        if bus is not None:
            vue = await series_mod.lire(base, courante["id"], resultat.diagnostic())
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
        resultat = courante.get("resultat")
        contexte["motifs_series"][courante["id"]] = (
            resultat.diagnostic() if resultat else {"motif": "echec", "complete": False})
        contexte["serie"] = None


async def lancer_serie(contexte: dict[str, Any], nb_repas: Any, convives: Any = None,
                       graine: Any = None, marge_restes: Any = None) -> dict[str, Any]:
    """Valide, cree et lance une generation en tache de fond. Partage avec les commandes MQTT."""
    if contexte.get("serie") or await series_mod.en_cours(contexte["base"]):
        courante = etat_serie(contexte) or await series_mod.en_cours(contexte["base"])
        raise ErreurMetier("serie_en_cours", "une generation est deja en cours", 409,
                           {"id": courante.get("id")})
    await ceder_le_fond(contexte, "generation demandee par l'utilisateur")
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
        **_parametres_de_composition(contexte))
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
                           lignes: list[Any], evenement: bool = True) -> dict[str, Any]:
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
    if bus is not None and evenement:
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

    a_publier, reserve = courses_mod.partager(lignes)
    publication = await _publier_courses(contexte, identifiant, a_publier)
    return web.json_response({
        "etat": "validee", "repas": len(recettes),
        "courses": [ligne.en_dict() for ligne in a_publier],
        "garde_manger": [ligne.en_dict() for ligne in reserve],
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
    liste, reserve = courses_mod.partager(lignes)
    return web.json_response({
        "serie": identifiant, "entite": _entite_todo(contexte),
        "a_publier": sum(1 for ligne in liste if not ligne.publiee),
        "courses": [ligne.en_dict() for ligne in liste],
        "garde_manger": [ligne.en_dict() for ligne in reserve],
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
    liste, _ = courses_mod.partager(lignes)
    restantes = [ligne for ligne in liste if not ligne.publiee]
    if not restantes:
        return web.json_response({"publiees": 0, "deja_presentes": len(liste), "echecs": [],
                                  "a_publier": 0})
    publication = await _publier_courses(contexte, identifiant, restantes)
    return web.json_response({**publication,
                              "a_publier": sum(1 for ligne in restantes if not ligne.publiee)})


async def _ajouter_garde_manger(request: web.Request) -> web.Response:
    """Bascule une ligne de garde-manger en achat (decision 1.1).

    Le corps nomme l'ingredient et, s'il y en a plusieurs unites, laquelle. La quantite publiee
    est celle du conditionnement : qui clique ici n'en a plus.
    """
    contexte = request.app[CONTEXTE]
    identifiant = request.match_info["id"]
    corps = await _corps(request)
    ingredient_id = str(corps.get("ingredient_id") or "").strip()
    if not ingredient_id:
        raise ErreurMetier("champ_manquant", "'ingredient_id' est obligatoire", 400)
    unite = corps.get("unite")
    unite = str(unite) if unite else None

    lignes = await courses_mod.lignes_de_la_serie(contexte["base"], identifiant,
                                                 contexte["vocabulaire"])
    _, reserve = courses_mod.partager(lignes)
    trouvees = [ligne for ligne in reserve if ligne.ingredient_id == ingredient_id
                and (unite is None or ligne.unite == unite)]
    if not trouvees:
        raise ErreurMetier("introuvable",
                           f"aucune ligne de garde-manger '{ingredient_id}'"
                           f" dans la serie {identifiant}", 404)
    if len(trouvees) > 1:
        raise ErreurMetier("ambigu",
                           f"'{ingredient_id}' porte {len(trouvees)} unites,"
                           " precisez 'unite'", 409)

    ligne = courses_mod.pour_achat(trouvees[0], contexte["vocabulaire"])
    publication = await _publier_courses(contexte, identifiant, [ligne], evenement=False)
    await courses_mod.enregistrer_achat(contexte["base"], identifiant, ligne)
    return web.json_response({"ligne": ligne.en_dict(), **publication})


# ---------------------------------------------------------------------------
# Reglages, convives et appareils (T071, T072, T073)
# ---------------------------------------------------------------------------

def _liste_de_slugs(corps: dict[str, Any], champ: str,
                    contexte: dict[str, Any]) -> list[str]:
    """Valide une liste de slugs d'ingredients canoniques. Un slug inconnu est un 400 nomme.

    Les identifiants echanges sont toujours des slugs canoniques, jamais du texte libre : c'est
    l'invariant 3 du contrat, et c'est ce qui evite qu'une faute de frappe devienne une preference.
    """
    valeurs = corps.get(champ) or []
    if not isinstance(valeurs, list) or any(not isinstance(v, str) for v in valeurs):
        raise ErreurMetier("requete_invalide", f"{champ} attendu sous forme de liste de slugs",
                           400)
    propres = [v.strip() for v in valeurs if v.strip()]
    rejetes = [v for v in propres if v not in contexte["vocabulaire"].ingredients]
    if rejetes:
        raise ErreurMetier("ingredient_inconnu",
                           "slugs inconnus du vocabulaire : " + ", ".join(rejetes), 400,
                           {"rejetes": rejetes, "champ": champ})
    return propres


async def _reglages_effectifs(contexte: dict[str, Any]) -> dict[str, Any]:
    """Options de l'add-on, completees par ce que l'interface a change.

    `options` porte les valeurs de `config.yaml`, qui servent de defaut ; la base ne contient que
    les reglages explicitement modifies. Une option jamais touchee dans l'interface continue donc
    de suivre la configuration de l'add-on, ce qui est le comportement attendu d'un add-on HA.
    """
    defauts = contexte.get("options") or contexte.get("reglages") or {}
    persistes = await stockage.reglages_persistes(contexte["base"])
    return stockage.fusionner_reglages(defauts, persistes)


async def _rafraichir_reglages(contexte: dict[str, Any]) -> dict[str, Any]:
    """Recharge les reglages effectifs dans le contexte, apres une ecriture."""
    contexte["reglages"] = await _reglages_effectifs(contexte)
    return contexte["reglages"]


async def _lire_reglages(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    reglages = await _reglages_effectifs(contexte)
    return web.json_response({
        **reglages,
        "types_plat_eligibles": list(reglages.get("types_plat_eligibles")
                                     or stockage.TYPES_PLAT_ELIGIBLES),
        "bornes": {cle: list(bornes) for cle, bornes in stockage.BORNES_REGLAGES.items()},
    })


async def _ecrire_reglages(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    # Les plafonds arrivent groupes dans le contrat, mais se rangent a plat en base.
    valeurs = {cle: valeur for cle, valeur in corps.items() if cle != "plafonds"}
    valeurs.update(corps.get("plafonds") or {})

    for cle, valeur in list(valeurs.items()):
        if cle in stockage.BORNES_REGLAGES:
            mini, maxi = stockage.BORNES_REGLAGES[cle]
            valeurs[cle] = _reel(valeur, cle, mini, maxi, float(mini))
            if cle != "marge_restes" and float(valeurs[cle]).is_integer():
                valeurs[cle] = int(valeurs[cle])
    if "todo_entity_id" in valeurs:
        entite = str(valeurs["todo_entity_id"]).strip()
        if not entite.startswith("todo."):
            raise ErreurMetier("requete_invalide",
                               "todo_entity_id doit designer une entite du domaine todo", 400,
                               {"recu": entite})
        valeurs["todo_entity_id"] = entite
    if "types_plat_eligibles" in valeurs:
        types = valeurs["types_plat_eligibles"]
        if (not isinstance(types, list) or not types
                or any(t not in stockage.TYPES_PLAT for t in types)):
            raise ErreurMetier("requete_invalide",
                               "types_plat_eligibles doit etre un sous-ensemble non vide", 400,
                               {"admis": list(stockage.TYPES_PLAT)})

    try:
        await stockage.ecrire_reglages(contexte["base"], valeurs)
    except ValueError as e:
        raise ErreurMetier("requete_invalide", str(e), 400) from e
    reglages = await _rafraichir_reglages(contexte)
    _log.info("Reglages mis a jour : %s", ", ".join(sorted(valeurs)))
    return web.json_response(reglages)


async def _chercher_ingredients(request: web.Request) -> web.Response:
    """Autocompletion du vocabulaire, pour que l'ecran Preferences n'echange que des slugs.

    La recherche porte sur les formulations autant que sur le libelle : taper « escalope » doit
    trouver le blanc de poulet, puisque c'est une de ses formulations.
    """
    contexte = request.app[CONTEXTE]
    terme = normaliser_terme(request.query.get("q") or "")
    limite = _entier(request.query.get("limit"), "limit", 1, 50, defaut=15)
    if not terme:
        return web.json_response([])
    trouves = []
    for ingredient in contexte["vocabulaire"].ingredients.values():
        formes = (ingredient.slug, normaliser_terme(ingredient.libelle), *ingredient.formulations)
        rang = next((i for i, forme in enumerate(formes) if terme in forme), None)
        if rang is None:
            continue
        trouves.append((0 if any(forme.startswith(terme) for forme in formes) else 1,
                        len(ingredient.libelle), ingredient))
    trouves.sort(key=lambda entree: (entree[0], entree[1], entree[2].slug))
    return web.json_response([
        {"slug": ingredient.slug, "libelle": ingredient.libelle,
         "categorie": ingredient.categorie, "rayon": ingredient.rayon}
        for _, _, ingredient in trouves[:limite]])


async def _lire_appareils(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    return web.json_response(await stockage.appareils(contexte["base"]))


async def _ecrire_appareils(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    if not request.can_read_body:
        raise ErreurMetier("requete_invalide", "corps attendu : une liste d'appareils", 400)
    try:
        corps = await request.json()
    except ValueError as e:
        raise ErreurMetier("requete_invalide", f"corps JSON illisible : {e}", 400) from e
    if not isinstance(corps, list) or not corps:
        raise ErreurMetier("requete_invalide", "corps attendu : une liste d'appareils", 400)
    try:
        await stockage.ecrire_appareils(contexte["base"], corps)
    except ValueError as e:
        # La somme des parts cibles est une contrainte metier, pas une faute de syntaxe.
        statut = 422 if "somme des parts" in str(e) else 400
        raise ErreurMetier("parts_cibles" if statut == 422 else "requete_invalide",
                           str(e), statut) from e
    return web.json_response(await stockage.appareils(contexte["base"]))


async def _ecrire_convive(request: web.Request) -> web.Response:
    """Cree ou met a jour un convive. Hors contrat d'origine, mais declarer le foyer l'exige."""
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    slug = request.match_info["slug"].strip()
    if not slug or not slug.replace("_", "").replace("-", "").isalnum():
        raise ErreurMetier("requete_invalide",
                           "slug de convive attendu en minuscules sans espace", 400,
                           {"recu": slug})
    libelle = (corps.get("libelle") or slug).strip()
    entite = (corps.get("person_entity") or "").strip() or None
    if entite and not entite.startswith("person."):
        raise ErreurMetier("requete_invalide",
                           "person_entity doit designer une entite du domaine person", 400,
                           {"recu": entite})
    strictes = bool(corps.get("exclusions_strictes", True))
    await stockage.ecrire_convive(contexte["base"], slug, libelle,
                                  bool(corps.get("actif", True)), entite, strictes)
    return web.json_response({"slug": slug, "libelle": libelle, "actif":
                              1 if corps.get("actif", True) else 0,
                              "person_entity": entite,
                              "exclusions_strictes": 1 if strictes else 0})


async def _ecrire_preferences(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    slug = request.match_info["slug"]
    if await series_mod.convives_inconnus(contexte["base"], [slug]):
        async with contexte["base"].execute(
            "SELECT 1 FROM convive WHERE slug = ?", (slug,)) as cur:
            existe = await cur.fetchone() is not None
        raise ErreurMetier("introuvable" if not existe else "convive_inactif",
                           f"convive inconnu ou inactif : {slug}", 404 if not existe else 400)
    aime = _liste_de_slugs(corps, "aime", contexte)
    exclut = _liste_de_slugs(corps, "exclut", contexte)
    try:
        await stockage.ecrire_preferences(contexte["base"], slug, aime, exclut)
    except ValueError as e:
        raise ErreurMetier("requete_invalide", str(e), 400,
                           {"doublons": sorted(set(aime) & set(exclut))}) from e
    _log.info("Preferences de '%s' : %d aimes, %d exclus", slug, len(aime), len(exclut))
    return web.json_response({"convive_slug": slug, "aime": aime, "exclut": exclut,
                              "origine": "saisie"})


async def _lister_convives(request: web.Request) -> web.Response:
    """Convives et leurs preferences, en slugs canoniques."""
    contexte = request.app[CONTEXTE]
    async with contexte["base"].execute(
        "SELECT slug, libelle, person_entity, actif, exclusions_strictes"
        " FROM convive ORDER BY slug") as cur:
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
# Consolidation (T082)
# ---------------------------------------------------------------------------

def _dossier_consolidation(contexte: dict[str, Any]) -> Path:
    chemin = Path(os.environ.get("COOK_MISSION_CONSOLIDATION", "/data/consolidation"))
    chemin.mkdir(parents=True, exist_ok=True)
    _ = contexte
    return chemin


def _dossier_vocabulaire() -> Path:
    defaut = Path(__file__).resolve().parent.parent / "vocabulaire"
    return Path(os.environ.get("COOK_MISSION_VOCABULAIRE", str(defaut)))


async def _lister_categories(request: web.Request) -> web.Response:
    """File des categories de source que le vocabulaire ne sait pas encore traduire."""
    contexte = request.app[CONTEXTE]
    attente = await stockage.categories_en_attente(contexte["base"])
    return web.json_response({
        "en_attente": attente,
        "types_plat": list(ingredients_mod.TYPES_PLAT),
    })


async def _classer_categorie(request: web.Request) -> web.Response:
    """Range un libelle de categorie dans un type de plat (decision 1.4).

    Le choix est ecrit dans le vocabulaire du depot, le vocabulaire du processus est recharge, et
    les recettes qui attendaient cette traduction sont classees sur le champ.
    """
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    categorie = str(corps.get("categorie_source") or "").strip()
    type_plat = str(corps.get("type_plat") or "").strip()
    if not categorie or not type_plat:
        raise ErreurMetier("champ_manquant",
                           "'categorie_source' et 'type_plat' sont obligatoires", 400)
    try:
        libelle, modifie = consolidation.classer_categorie(
            _dossier_vocabulaire(), contexte["vocabulaire"], categorie, type_plat)
    except consolidation.CategorieDejaClassee as e:
        raise ErreurMetier("deja_classee", str(e), 409) from e
    except ValueError as e:
        raise ErreurMetier("requete_invalide", str(e), 400,
                           {"admis": list(ingredients_mod.TYPES_PLAT)}) from e

    if modifie:
        contexte["vocabulaire"] = ingredients_mod.charger(_dossier_vocabulaire())
    classees = await stockage.appliquer_types_plat(contexte["base"], contexte["vocabulaire"])
    attente = await stockage.categories_en_attente(contexte["base"])

    bus = contexte.get("bus")
    if bus is not None and classees:
        with contextlib.suppress(Exception):
            await bus.publier_evenement("categorie_classee", libelle=libelle,
                                        type_plat=type_plat, recettes=classees)
    return web.json_response({"libelle": libelle, "type_plat": type_plat,
                              "vocabulaire_recharge": modifie,
                              "recettes_classees": classees, "en_attente": attente})


async def _exporter_lot(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    lot = await consolidation.exporter(contexte["base"], contexte["vocabulaire"])
    if not lot["lignes"] and not lot["tags_manquants"]:
        raise ErreurMetier("rien_a_consolider",
                           "aucune ligne ni tag en attente de consolidation", 422)
    await consolidation.enregistrer_lot(contexte["base"], lot)
    fichier = _dossier_consolidation(contexte) / f"{lot['lot']}.json"
    fichier.write_text(json.dumps(lot, ensure_ascii=False, indent=2), encoding="utf-8")
    _log.info("Lot %s exporte : %d lignes, %d tags manquants, %s",
              lot["lot"], len(lot["lignes"]), len(lot["tags_manquants"]), fichier)
    return web.json_response({
        "id": lot["lot"], "nb_lignes": len(lot["lignes"]),
        "nb_tags_manquants": len(lot["tags_manquants"]),
        "url": f"/api/consolidation/lots/{lot['lot']}/fichier",
    })


async def _lister_lots(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    return web.json_response(await consolidation.lots(contexte["base"]))


async def _fichier_du_lot(request: web.Request) -> web.StreamResponse:
    contexte = request.app[CONTEXTE]
    identifiant = request.match_info["id"]
    fichier = _dossier_consolidation(contexte) / f"{identifiant}.json"
    if not fichier.exists():
        raise ErreurMetier("introuvable", f"lot {identifiant} introuvable sur disque", 404)
    return web.FileResponse(fichier, headers={
        "Content-Disposition": f'attachment; filename="{identifiant}.json"'})


async def _importer_lot(request: web.Request) -> web.Response:
    contexte = request.app[CONTEXTE]
    corps = await _corps(request)
    identifiant = request.match_info["id"]
    if corps.get("lot") and corps["lot"] != identifiant:
        raise ErreurMetier("requete_invalide",
                           f"le fichier porte le lot {corps['lot']}, pas {identifiant}", 400)
    corps.setdefault("lot", identifiant)
    resultat, vocabulaire_modifie = await consolidation.importer(
        contexte["base"], corps, _dossier_vocabulaire(), contexte["vocabulaire"])
    if vocabulaire_modifie:
        # Le vocabulaire du processus est remplace : les prochaines analyses doivent voir les
        # entrees tout juste ecrites, sans attendre un redemarrage de l'add-on.
        contexte["vocabulaire"] = ingredients_mod.charger(_dossier_vocabulaire())
        _log.info("Vocabulaire recharge : %d ingredients",
                  len(contexte["vocabulaire"].ingredients))
    bus = contexte.get("bus")
    if bus is not None:
        with contextlib.suppress(Exception):
            compteurs = await stockage.compteurs_stock(contexte["base"])
            await bus.publier_etat("consolidation", compteurs["lignes_en_attente"],
                                   {"dernier_lot": identifiant,
                                    "dernier_lot_le": stockage.maintenant()})
    return web.json_response({**resultat.en_dict(),
                              "vocabulaire_recharge": vocabulaire_modifie})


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
    app.router.add_put("/api/convives/{slug}", _ecrire_convive)
    app.router.add_put("/api/convives/{slug}/preferences", _ecrire_preferences)
    app.router.add_get("/api/ingredients", _chercher_ingredients)
    app.router.add_get("/api/appareils", _lire_appareils)
    app.router.add_put("/api/appareils", _ecrire_appareils)
    app.router.add_post("/api/consolidation/export", _exporter_lot)
    app.router.add_get("/api/categories", _lister_categories)
    app.router.add_put("/api/categories", _classer_categorie)
    app.router.add_get("/api/consolidation/lots", _lister_lots)
    app.router.add_get("/api/consolidation/lots/{id}/fichier", _fichier_du_lot)
    app.router.add_post("/api/consolidation/lots/{id}/import", _importer_lot)
    app.router.add_get("/api/reglages", _lire_reglages)
    app.router.add_put("/api/reglages", _ecrire_reglages)
    app.router.add_post("/api/series", _poster_serie)
    app.router.add_get("/api/series/{id}", _lire_serie)
    app.router.add_post("/api/series/{id}/repas/{rang}/refus", _refuser_repas)
    app.router.add_post("/api/series/{id}/preferences/confirmer", _confirmer_preference)
    app.router.add_post("/api/series/{id}/valider", _valider_serie)
    app.router.add_get("/api/series/{id}/courses", _lire_courses)
    app.router.add_post("/api/series/{id}/courses/publier", _republier_courses)
    app.router.add_post("/api/series/{id}/courses/garde-manger", _ajouter_garde_manger)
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
