"""Persistance d'une serie de repas et conduite de sa generation.

Le module tient trois choses : l'ecriture d'une serie et de ses propositions, la vue restituee par
`GET /api/series/{id}` telle que le contrat la decrit, et le remplacement d'un repas refuse.

La composition elle-meme est dans `generateur.py`, qui ne connait pas la base : c'est ce qui la
rend testable a donnees constantes. Ici on fait l'inverse, on ne decide rien et on ecrit tout.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from . import contraintes, generateur, stockage
from .contraintes import Candidat
from .journal import logger

_log = logger("series")

MOTIFS_REFUS = stockage.MOTIFS_REFUS

#: Champs de recette que la vue d'une serie restitue. La selection est explicite et aliasee :
#: un `r.*` joint a `repas_propose` ferait collisionner les deux colonnes `id`, et c'est l'id du
#: repas qui gagnerait silencieusement la place de celui de la recette.
_CHAMPS_RECETTE = ("titre", "appareil", "proteine", "feculent", "legume", "frit", "type_plat",
                   "duree_min", "parts", "image_url", "appareil_secondaire")


def _selection(prefixe: str = "r") -> str:
    return ", ".join(f"{prefixe}.{champ}" for champ in _CHAMPS_RECETTE)


async def en_cours(base: Any) -> dict[str, Any] | None:
    """Serie active, s'il y en a une. Le 409 de `POST /api/series` s'appuie sur elle."""
    async with base.execute(
        "SELECT * FROM serie_repas WHERE etat = 'en_cours' ORDER BY id DESC LIMIT 1") as cur:
        ligne = await cur.fetchone()
    return dict(ligne) if ligne else None


async def convives_inconnus(base: Any, convives: Sequence[str]) -> list[str]:
    """Slugs qui ne correspondent a aucun convive actif (data-model.md §8)."""
    if not convives:
        return []
    trous = ", ".join("?" * len(convives))
    async with base.execute(
        f"SELECT slug FROM convive WHERE actif = 1 AND slug IN ({trous})",
        tuple(convives)) as cur:
        connus = {ligne[0] async for ligne in cur}
    return [slug for slug in convives if slug not in connus]


async def convives_actifs(base: Any) -> list[str]:
    """Tous les convives actifs. Defaut d'une generation lancee sans liste, par bouton MQTT."""
    async with base.execute("SELECT slug FROM convive WHERE actif = 1 ORDER BY slug") as cur:
        return [ligne[0] async for ligne in cur]


async def ouvrir(base: Any, nb_repas: int, convives: Sequence[str], graine: int,
                 marge_restes: float) -> str:
    """Cree la serie en etat `en_cours`. Leve si une serie tourne deja (index unique partiel)."""
    serie_id = stockage.nouvel_id()
    await base.execute(
        "INSERT INTO serie_repas (id, demandee_le, nb_repas_demande, convives, graine, etat,"
        " marge_restes) VALUES (?, ?, ?, ?, ?, 'en_cours', ?)",
        (serie_id, stockage.maintenant(), nb_repas,
         json.dumps(list(convives), ensure_ascii=False), graine, marge_restes))
    await base.commit()
    return serie_id


async def enregistrer_proposition(base: Any, serie_id: str, resultat: Any) -> None:
    """Ecrit les repas proposes et fait passer la serie en `proposee`.

    Une serie partielle passe elle aussi en `proposee`, avec son motif : le modele prevoit
    explicitement cette transition, parce qu'une serie vide sans explication serait pire.
    """
    await base.executemany(
        "INSERT INTO repas_propose (serie_id, rang, recette_id, etat)"
        " VALUES (?, ?, ?, 'retenu')",
        [(serie_id, rang, repas.id) for rang, repas in enumerate(resultat.repas, start=1)])
    await base.execute(
        "UPDATE serie_repas SET etat = 'proposee', relachements = ? WHERE id = ?",
        (json.dumps(resultat.relachements, ensure_ascii=False), serie_id))
    await base.commit()
    _log.info("Serie %s proposee : %d repas, %d relachement(s)", serie_id,
              len(resultat.repas), len(resultat.relachements))


async def abandonner_en_cours(base: Any) -> str | None:
    """Abandonne la serie en cours, s'il en reste une d'une execution interrompue."""
    courante = await en_cours(base)
    if courante is None:
        return None
    await base.execute("UPDATE serie_repas SET etat = 'abandonnee' WHERE id = ?",
                       (courante["id"],))
    await base.commit()
    _log.warning("Serie %s abandonnee", courante["id"])
    return courante["id"]


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------

def _candidat_depuis_ligne(ligne: dict[str, Any], recette_id: str,
                           ingredients: frozenset[str]) -> Candidat:
    return Candidat(
        id=recette_id, titre=ligne["titre"], appareil=ligne["appareil"],
        proteine=ligne["proteine"], feculent=ligne["feculent"], legume=ligne["legume"],
        frit=ligne["frit"], type_plat=ligne["type_plat"], duree_min=ligne["duree_min"],
        appareil_secondaire=ligne["appareil_secondaire"], ingredients=ingredients)


async def _ingredients(base: Any, recette_id: str) -> frozenset[str]:
    async with base.execute(
        "SELECT ingredient_id FROM ligne_ingredient"
        " WHERE recette_id = ? AND ingredient_id IS NOT NULL", (recette_id,)) as cur:
        return frozenset([valeur async for (valeur,) in cur])


def _vue_recette(ligne: dict[str, Any]) -> dict[str, Any]:
    vue = {champ: ligne[champ] for champ in _CHAMPS_RECETTE}
    vue["id"] = ligne["recette_id"]
    return vue


async def lire(base: Any, serie_id: str,
               diagnostic: dict[str, Any] | str | None = None) -> dict[str, Any] | None:
    """Vue complete d'une serie, dans la forme de `contracts/http-api.md`.

    `diagnostic` porte ce qui n'est pas en base : le motif d'une serie partielle et les exclusions
    mises en cause. Il vient du contexte du processus, pas du modele, parce qu'une serie partielle
    reste `proposee` au sens du modele (data-model.md §8).
    """
    async with base.execute("SELECT * FROM serie_repas WHERE id = ?", (serie_id,)) as cur:
        ligne = await cur.fetchone()
    if ligne is None:
        return None
    serie = dict(ligne)
    serie["convives"] = json.loads(serie["convives"])
    serie["relachements"] = json.loads(serie["relachements"] or "[]")

    async with base.execute(
        f"SELECT p.id AS repas_id, p.rang, p.etat, p.remplace_id, r.id AS recette_id,"
        f" {_selection()} FROM repas_propose p JOIN recette r ON r.id = p.recette_id"
        f" WHERE p.serie_id = ? ORDER BY p.rang, p.id", (serie_id,)) as cur:
        lignes = [dict(entree) async for entree in cur]

    repas = []
    retenus: list[Candidat] = []
    for entree in lignes:
        repas.append({"id": entree["repas_id"], "rang": entree["rang"], "etat": entree["etat"],
                      "remplace_id": entree["remplace_id"],
                      "recette": _vue_recette(entree)})
        if entree["etat"] == "retenu":
            retenus.append(_candidat_depuis_ligne(entree, entree["recette_id"], frozenset()))

    serie["repas"] = repas
    serie["equilibre"] = contraintes.mesures(
        retenus, contraintes.Reglages(nb_repas=serie["nb_repas_demande"], cibles={}))
    serie["repartition"] = contraintes.repartition(retenus)
    if isinstance(diagnostic, str) or diagnostic is None:
        serie["motif"] = diagnostic
        serie["exclusions_bloquantes"] = []
    else:
        serie["motif"] = diagnostic.get("motif")
        serie["exclusions_bloquantes"] = diagnostic.get("exclusions_bloquantes") or []
    return serie


async def refus_enregistres(base: Any, serie_id: str) -> list[dict[str, Any]]:
    async with base.execute(
        "SELECT f.repas_id, f.motif, f.ingredient_id, f.convive_slug, f.refuse_le, p.rang"
        " FROM refus f JOIN repas_propose p ON p.id = f.repas_id"
        " WHERE p.serie_id = ? ORDER BY p.rang", (serie_id,)) as cur:
        return [dict(ligne) async for ligne in cur]


# ---------------------------------------------------------------------------
# Refus et remplacement (FR-024 a FR-026)
# ---------------------------------------------------------------------------

class RefusImpossible(RuntimeError):
    """Levee quand aucun remplacant ne satisfait le motif du refus."""


async def refuser(base: Any, serie_id: str, rang: int, motif: str,
                  ingredient_id: str | None, convive_slug: str | None,
                  reglages: Any, candidats: Sequence[Candidat]) -> dict[str, Any]:
    """Refuse le repas de ce rang et le remplace. Rend la vue du nouveau repas.

    La preference eventuelle est seulement **proposee** : `POST .../preferences/confirmer` est le
    seul appel qui l'ecrit (FR-026).
    """
    async with base.execute(
        "SELECT id, recette_id FROM repas_propose"
        " WHERE serie_id = ? AND rang = ? AND etat = 'retenu'", (serie_id, rang)) as cur:
        ligne = await cur.fetchone()
    if ligne is None:
        raise LookupError(f"aucun repas retenu au rang {rang}")
    repas_id, recette_id = ligne["id"], ligne["recette_id"]

    serie_actuelle = await _serie_retenue(base, serie_id)
    position = next(i for i, (r, _) in enumerate(serie_actuelle) if r == rang)
    candidats_serie = [c for _, c in serie_actuelle]

    remplacant = generateur.remplacer(
        candidats_serie, position, candidats, reglages,
        graine=abs(hash((serie_id, rang))) % 1_000_000, motif=motif,
        ingredient_id=ingredient_id)
    if remplacant is None:
        raise RefusImpossible(
            f"aucune recette ne remplace le repas {rang} avec le motif '{motif}'")

    await base.execute("UPDATE repas_propose SET etat = 'refuse' WHERE id = ?", (repas_id,))
    await base.execute(
        "INSERT INTO refus (repas_id, motif, ingredient_id, convive_slug, refuse_le)"
        " VALUES (?, ?, ?, ?, ?)",
        (repas_id, motif, ingredient_id, convive_slug, stockage.maintenant()))
    curseur = await base.execute(
        "INSERT INTO repas_propose (serie_id, rang, recette_id, etat, remplace_id)"
        " VALUES (?, ?, ?, 'retenu', ?)", (serie_id, rang, remplacant.id, repas_id))
    await base.commit()
    _log.info("Repas %d de la serie %s refuse (%s), remplace par %s",
              rang, serie_id, motif, remplacant.titre)

    async with base.execute(
        f"SELECT id AS recette_id, {_selection('recette')} FROM recette WHERE id = ?",
        (remplacant.id,)) as cur:
        recette = dict(await cur.fetchone())
    return {"id": curseur.lastrowid, "rang": rang, "etat": "retenu",
            "remplace_id": repas_id, "recette": _vue_recette(recette),
            "recette_refusee": recette_id}


async def _serie_retenue(base: Any, serie_id: str) -> list[tuple[int, Candidat]]:
    """Serie courante sous forme de candidats, pour que le remplacement voie ses voisins."""
    async with base.execute(
        f"SELECT p.rang, r.id AS recette_id, {_selection()} FROM repas_propose p"
        f" JOIN recette r ON r.id = p.recette_id"
        f" WHERE p.serie_id = ? AND p.etat = 'retenu' ORDER BY p.rang", (serie_id,)) as cur:
        lignes = [dict(entree) async for entree in cur]
    sortie = []
    for entree in lignes:
        ingredients = await _ingredients(base, entree["recette_id"])
        sortie.append((entree["rang"],
                       _candidat_depuis_ligne(entree, entree["recette_id"], ingredients)))
    return sortie


def preference_proposee(motif: str, ingredient_id: str | None,
                        convive_slug: str | None) -> dict[str, Any] | None:
    """Preference suggeree par un refus d'ingredient. Rien n'est ecrit ici (FR-026)."""
    if motif != "ingredient" or not ingredient_id or not convive_slug:
        return None
    return {"convive_slug": convive_slug, "ingredient_id": ingredient_id, "sens": "exclut"}


async def confirmer_preference(base: Any, convive_slug: str, ingredient_id: str,
                               sens: str) -> None:
    """Ecrit la preference d'origine `refus_motive`. Seul appel qui le fait (FR-026)."""
    await base.execute(
        "INSERT INTO preference_convive (convive_slug, ingredient_id, sens, origine, pose_le)"
        " VALUES (?, ?, ?, 'refus_motive', ?)"
        " ON CONFLICT(convive_slug, ingredient_id) DO UPDATE SET"
        " sens = excluded.sens, origine = excluded.origine, pose_le = excluded.pose_le",
        (convive_slug, ingredient_id, sens, stockage.maintenant()))
    await base.commit()


# ---------------------------------------------------------------------------
# Validation (T064, FR-027, FR-033)
# ---------------------------------------------------------------------------

class EtatInvalide(RuntimeError):
    """Levee quand l'etat de la serie interdit l'operation demandee."""


async def valider(base: Any, serie_id: str) -> list[str]:
    """Fige la serie et ecrit l'historique. Rend les identifiants de recettes retenues.

    `etat = 'validee'` est immuable (data-model.md §8) : une correction passe par une nouvelle
    serie, pas par une re-validation. L'historique est ce qui alimente la fenetre de
    non-repetition (FR-033), donc il s'ecrit ici et nulle part ailleurs.
    """
    async with base.execute("SELECT etat FROM serie_repas WHERE id = ?", (serie_id,)) as cur:
        ligne = await cur.fetchone()
    if ligne is None:
        raise LookupError(f"serie {serie_id} inconnue")
    if ligne["etat"] == "validee":
        raise EtatInvalide("cette serie est deja validee, et une serie validee est immuable")
    if ligne["etat"] != "proposee":
        raise EtatInvalide(f"une serie {ligne['etat']} ne se valide pas")

    async with base.execute(
        "SELECT recette_id FROM repas_propose WHERE serie_id = ? AND etat = 'retenu'"
        " ORDER BY rang", (serie_id,)) as cur:
        recettes = [valeur async for (valeur,) in cur]
    if not recettes:
        raise EtatInvalide("une serie sans repas retenu ne se valide pas")

    horodatage = stockage.maintenant()
    await base.executemany(
        "INSERT OR IGNORE INTO historique_repas (recette_id, serie_id, retenu_le)"
        " VALUES (?, ?, ?)", [(r, serie_id, horodatage) for r in recettes])
    await base.execute(
        "UPDATE serie_repas SET etat = 'validee', validee_le = ? WHERE id = ?",
        (horodatage, serie_id))
    await base.commit()
    _log.info("Serie %s validee : %d repas entres en historique", serie_id, len(recettes))
    return recettes
