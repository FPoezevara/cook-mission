"""Deduction des tags de tri d'une recette : appareil, proteine, feculent, legume, friture.

Regle cardinale, posee en research.md R5 : aucune affectation par defaut. Une recette dont aucun
indice d'appareil ne ressort reste non taguee et part en consolidation. Classer une recette sur
« poele » faute de mieux fausserait les quotas de FR-017 silencieusement, ce qui est pire qu'une
recette en attente.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from .ingredients import Vocabulaire, normaliser


@dataclass(frozen=True)
class Tags:
    """Tags deduits. `manque` nomme ce qui empeche la recette d'etre exploitable."""

    appareil: str | None
    appareil_confiance: float | None
    proteine: str | None
    feculent: str | None
    legume: int | None
    frit: int | None
    manque: list[str] = field(default_factory=list)

    @property
    def complet(self) -> bool:
        return not self.manque


def _appareil(titre: str, etapes: Iterable[str],
              voc: Vocabulaire) -> tuple[str | None, float | None]:
    """Parcourt les regles par priorite croissante et retient la premiere correspondance.

    La confiance vaut celle du champ ou la correspondance a ete trouvee. Les mots-cles du
    vocabulaire gardent leurs accents pour rester lisibles : la comparaison normalise les deux
    cotes.
    """
    confiances = voc.regles["confiance"]
    champs = {
        "titre": normaliser(titre or ""),
        "etapes": normaliser(" \n ".join(etapes or ())),
    }
    for regle in sorted(voc.regles["appareil"], key=lambda r: r["priorite"]):
        for champ in regle.get("champs") or ("titre", "etapes"):
            texte = champs.get(champ, "")
            if not texte:
                continue
            if any(normaliser(mot) in texte for mot in regle["mots_cles"]):
                confiance = float(confiances[champ])
                if confiance < float(confiances["plancher"]):
                    continue
                return regle["slug"], confiance
    return None, None


def _proteine(slugs: Iterable[str], voc: Vocabulaire) -> str:
    """Rend la proteine dominante selon l'ordre declare dans le vocabulaire.

    Un plat sans aucun ingredient porteur de proteine est vegetal, ce qui le rend eligible au
    plafond « au moins un repas sans viande ni poisson » des regles d'equilibre.
    """
    presentes = {
        voc.ingredients[s].proteine
        for s in slugs
        if s in voc.ingredients and voc.ingredients[s].proteine
    }
    for candidate in voc.regles["proteine_priorite"]:
        if candidate in presentes:
            return candidate
    return "vegetal"


def _feculent(slugs: Iterable[str], voc: Vocabulaire) -> str:
    presents = set(slugs)
    for regle in voc.regles.get("feculent") or ():
        if presents & set(regle.get("ingredients") or ()):
            return regle["slug"]
    return "aucun"


def _legume(slugs: Iterable[str], voc: Vocabulaire) -> int:
    return int(any(
        s in voc.ingredients and voc.ingredients[s].categorie == "legume" for s in slugs))


def _frit(titre: str, etapes: Iterable[str], appareil: str | None, voc: Vocabulaire) -> int:
    """Le titre compte autant que les etapes : « Nuggets de poulet » ne dit pas « paner ».

    La liste `appareils` de la regle reste lue, vide par defaut : marquer tout l'airfryer comme
    friture mettait le plafond `frits_max` en collision avec sa part cible (FR-017).
    """
    regle = voc.regles.get("frit") or {}
    texte = normaliser(" \n ".join([titre or "", *(etapes or ())]))
    if any(normaliser(mot) in texte for mot in regle.get("mots_cles") or ()):
        return 1
    return int(appareil is not None and appareil in (regle.get("appareils") or ()))


def deduire(titre: str, etapes: Iterable[str], ingredients_resolus: Iterable[str],
            voc: Vocabulaire, appareil_connu: str | None = None) -> Tags:
    """Deduit les tags d'une recette a partir de son titre, de ses etapes et de ses ingredients.

    `ingredients_resolus` ne contient que des slugs canoniques : une ligne non resolue n'apporte
    rien ici, et c'est deja la file de consolidation qui la prend en charge.

    `appareil_connu` court-circuite la deduction par mot-cle. Une source dediee connait l'appareil
    par construction : le catalogue Cookeo ne sert que le multicuiseur, et la plupart de ses
    recettes ne nomment pas l'appareil dans leur titre ni dans leurs etapes. Rededuire par
    mot-cle y perdrait l'information, ce qui est pire que de ne pas deduire du tout.
    """
    etapes = list(etapes or ())
    slugs = [s for s in (ingredients_resolus or ()) if s]
    if appareil_connu:
        appareil, confiance = appareil_connu, 1.0
    else:
        appareil, confiance = _appareil(titre, etapes, voc)

    manque: list[str] = []
    if appareil is None:
        manque.append("appareil")
    if not slugs:
        manque.append("ingredients")

    if not slugs:
        return Tags(appareil, confiance, None, None, None, None, manque)

    return Tags(
        appareil=appareil,
        appareil_confiance=confiance,
        proteine=_proteine(slugs, voc),
        feculent=_feculent(slugs, voc),
        legume=_legume(slugs, voc),
        frit=_frit(titre, etapes, appareil, voc),
        manque=manque,
    )
