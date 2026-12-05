"""Boucle de consolidation : export d'un lot, reimport du lot traite.

C'est le seul point du systeme ou une interpretation exterieure entre dans le vocabulaire
(contracts/consolidation.md). Trois regles en decoulent, et elles ne sont pas negociables :

1. les nouvelles entrees de vocabulaire sont ecrites dans les fichiers de
   `cook_mission/vocabulaire/` et non en base, pour etre commitables et survivre a une
   reinstallation ;
2. un lot dont une entree est invalide est applique **partiellement**, les autres entrees passant :
   une coquille ne doit pas couter une passe entiere ;
3. le reimport est idempotent, rejouer le meme fichier ne cree ni doublon ni seconde resolution.

Aucun appel LLM n'intervient ici : le lot sort en fichier, Francis le traite dans une session
Claude, puis le reimporte (principes II et III).
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import ingredients as vocabulaire_mod
from . import stockage
from .journal import logger

_log = logger("consolidation")

#: Plafond de lignes par lot. Au-dela, une passe devient indigeste et la charge n'est plus
#: decroissante mais decourageante.
LIGNES_MAX = 400

#: Extrait d'etapes joint a une recette dont un tag manque, pour que l'appareil soit devinable.
ETAPES_EXTRAIT = 4


@dataclass
class Rejet:
    """Une entree refusee, avec sa raison. Le reste du lot passe quand meme."""

    quoi: str
    reference: str
    raison: str

    def en_dict(self) -> dict[str, Any]:
        return {"quoi": self.quoi, "ref": self.reference, "raison": self.raison}


@dataclass
class ResultatImport:
    lignes_rattachees: int = 0
    ingredients_crees: int = 0
    ingredients_fusionnes: int = 0
    unites_creees: int = 0
    tags_appliques: int = 0
    recettes_resolues: int = 0
    rejets: list[Rejet] = field(default_factory=list)

    def en_dict(self) -> dict[str, Any]:
        return {"lignes_rattachees": self.lignes_rattachees,
                "ingredients_crees": self.ingredients_crees,
                "ingredients_fusionnes": self.ingredients_fusionnes,
                "unites_creees": self.unites_creees,
                "tags_appliques": self.tags_appliques,
                "recettes_resolues": self.recettes_resolues,
                "rejets": [rejet.en_dict() for rejet in self.rejets]}


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def _identifiant_lot(horodatage: str) -> str:
    """`lot-YYYYMMDD-HHMM`, lisible et triable (data-model.md §14)."""
    compact = horodatage.replace("-", "").replace(":", "")
    return f"lot-{compact[:8]}-{compact[9:13]}"


async def exporter(base: Any, voc: vocabulaire_mod.Vocabulaire,
                   limite: int = LIGNES_MAX) -> dict[str, Any]:
    """Construit un lot : lignes non rattachees regroupees, et recettes dont un tag manque.

    Les lignes identiques sur plusieurs recettes sont regroupees en une seule entree portant
    toutes leurs `ref`. C'est ce qui fait decroitre la charge d'un lot a l'autre (FR-009) : une
    formulation traitee une fois l'est pour toutes les recettes qui l'emploient.
    """
    async with base.execute(
        "SELECT li.recette_id, li.rang, li.texte_source, r.source_slug, r.titre"
        " FROM ligne_ingredient li JOIN recette r ON r.id = li.recette_id"
        " WHERE li.ingredient_id IS NULL AND li.facultatif = 0 AND r.etat <> 'ecartee'"
        " ORDER BY li.texte_source, li.recette_id, li.rang") as cur:
        brutes = [dict(ligne) async for ligne in cur]

    groupes: dict[str, dict[str, Any]] = {}
    for brute in brutes:
        texte = brute["texte_source"]
        entree = groupes.setdefault(texte, {
            "ref": [], "texte_source": texte, "source_slug": brute["source_slug"],
            "recette_titre": brute["titre"],
            "echec": vocabulaire_mod.analyser(texte, voc).echec or "ingredient_inconnu"})
        entree["ref"].append(f"{brute['recette_id']}:{brute['rang']}")
        if len(groupes) >= limite and texte not in groupes:
            break

    lignes = sorted(groupes.values(), key=lambda e: (-len(e["ref"]), e["texte_source"]))[:limite]

    async with base.execute(
        "SELECT id, titre, etapes FROM recette"
        " WHERE etat = 'en_consolidation' AND (appareil IS NULL OR proteine IS NULL"
        " OR feculent IS NULL OR legume IS NULL OR frit IS NULL)"
        " ORDER BY titre LIMIT ?", (limite,)) as cur:
        candidates = [dict(ligne) async for ligne in cur]

    tags_manquants = []
    for recette in candidates:
        try:
            etapes = json.loads(recette["etapes"])[:ETAPES_EXTRAIT]
        except ValueError:
            etapes = []
        tags_manquants.append({"recette_id": recette["id"], "titre": recette["titre"],
                               "etapes_extrait": etapes, "manque": ["appareil"]})

    horodatage = stockage.maintenant()
    return {
        "lot": _identifiant_lot(horodatage),
        "exporte_le": horodatage,
        "vocabulaire_version": vocabulaire_mod.VERSION_CONNUE,
        "ingredients_connus": sorted(voc.ingredients),
        "unites_connues": sorted(voc.unites),
        "lignes": lignes,
        "tags_manquants": tags_manquants,
    }


async def enregistrer_lot(base: Any, lot: dict[str, Any]) -> None:
    await base.execute(
        "INSERT INTO lot_consolidation (id, exporte_le, nb_lignes) VALUES (?, ?, ?)"
        " ON CONFLICT(id) DO UPDATE SET exporte_le = excluded.exporte_le,"
        " nb_lignes = excluded.nb_lignes",
        (lot["lot"], lot["exporte_le"], len(lot["lignes"])))
    await base.commit()


async def lots(base: Any) -> list[dict[str, Any]]:
    async with base.execute(
        "SELECT id, exporte_le, nb_lignes, reimporte_le, nb_resolues FROM lot_consolidation"
        " ORDER BY id DESC") as cur:
        return [dict(ligne) async for ligne in cur]


# ---------------------------------------------------------------------------
# Reimport : vocabulaire
# ---------------------------------------------------------------------------

def _valider_ingredient(entree: dict[str, Any],
                        voc: vocabulaire_mod.Vocabulaire) -> str | None:
    """Rend la raison du rejet, ou None si l'entree est valide (contracts/vocabulaire.md)."""
    slug = (entree.get("slug") or "").strip()
    if not slug or slug != vocabulaire_mod.normaliser(slug).replace(" ", "_"):
        return "slug attendu en minuscules sans accent ni espace"
    if not entree.get("formulations"):
        return "formulations vide"
    categorie = entree.get("categorie")
    if categorie not in vocabulaire_mod.CATEGORIES:
        return f"categorie '{categorie}' hors de {list(vocabulaire_mod.CATEGORIES)}"
    proteine = entree.get("proteine")
    if proteine is not None and proteine not in vocabulaire_mod.PROTEINES:
        return f"proteine '{proteine}' hors enumeration"
    if entree.get("pas_achat") is not None and not entree.get("unite_achat"):
        return "pas_achat exige unite_achat"
    for formulation in entree["formulations"]:
        forme = vocabulaire_mod.normaliser(str(formulation))
        proprietaire = voc._ingredients_par_forme.get(forme)
        if proprietaire and proprietaire != slug:
            # Regle 2 du contrat : le conflit appartient a Francis, on ne tranche pas.
            return f"formulation '{forme}' deja attribuee a '{proprietaire}'"
    return None


def _valider_unite(entree: dict[str, Any], voc: vocabulaire_mod.Vocabulaire) -> str | None:
    slug = (entree.get("slug") or "").strip()
    if not slug:
        return "slug vide"
    if entree.get("dimension") not in vocabulaire_mod.DIMENSIONS:
        return f"dimension '{entree.get('dimension')}' hors de {list(vocabulaire_mod.DIMENSIONS)}"
    expression = entree.get("expression_pint")
    if entree["dimension"] == "denombrement" and expression:
        return "un denombrement ne porte pas d'expression pint"
    if entree["dimension"] != "denombrement" and not expression:
        return "une unite convertible exige une expression pint"
    for abreviation in entree.get("abreviations") or ():
        forme = vocabulaire_mod.normaliser(str(abreviation))
        proprietaire = voc._unites_par_forme.get(forme)
        if proprietaire and proprietaire != slug:
            return f"abreviation '{forme}' deja attribuee a '{proprietaire}'"
    return None


def _fusionner_ingredient(existant: dict[str, Any], entree: dict[str, Any]) -> bool:
    """Ajoute les formulations manquantes sans ecraser les champs existants (regle 2).

    Rend True si quelque chose a change. Les champs deja renseignes ne sont pas touches : une
    passe de consolidation complete le vocabulaire, elle ne le refait pas.
    """
    avant = list(existant.get("formulations") or [])
    connues = {vocabulaire_mod.normaliser(f) for f in avant}
    for formulation in entree.get("formulations") or ():
        forme = vocabulaire_mod.normaliser(str(formulation))
        if forme and forme not in connues:
            avant.append(forme)
            connues.add(forme)
    change = avant != list(existant.get("formulations") or [])
    existant["formulations"] = avant
    for champ in ("rayon", "unite_achat", "pas_achat", "proteine"):
        if existant.get(champ) in (None, "") and entree.get(champ) not in (None, ""):
            existant[champ] = entree[champ]
            change = True
    return change


def ecrire_vocabulaire(dossier: Path, ingredients_nouveaux: Sequence[dict[str, Any]],
                       unites_nouvelles: Sequence[dict[str, Any]],
                       voc: vocabulaire_mod.Vocabulaire) -> tuple[int, int, int, list[Rejet]]:
    """Ecrit les entrees valides dans les fichiers du vocabulaire (regle 3).

    Rend (ingredients crees, ingredients fusionnes, unites creees, rejets). Les fichiers sont
    reecrits tries par slug, pour qu'un diff git reste lisible d'une passe a l'autre.
    """
    rejets: list[Rejet] = []
    crees = fusionnes = unites = 0

    chemin_ingredients = dossier / "ingredients.json"
    donnees = json.loads(chemin_ingredients.read_text(encoding="utf-8"))
    par_slug = {entree["slug"]: entree for entree in donnees["ingredients"]}
    for entree in ingredients_nouveaux or ():
        raison = _valider_ingredient(entree, voc)
        if raison:
            rejets.append(Rejet("ingredient", str(entree.get("slug") or "?"), raison))
            continue
        slug = entree["slug"].strip()
        if slug in par_slug:
            if _fusionner_ingredient(par_slug[slug], entree):
                fusionnes += 1
            continue
        par_slug[slug] = {
            "slug": slug,
            "libelle": entree.get("libelle") or slug.replace("_", " "),
            "formulations": [vocabulaire_mod.normaliser(str(f))
                             for f in entree["formulations"]],
            "categorie": entree["categorie"],
            "proteine": entree.get("proteine"),
            "rayon": entree.get("rayon"),
            "unite_achat": entree.get("unite_achat"),
            "pas_achat": entree.get("pas_achat"),
            "cookeo_food_keys": entree.get("cookeo_food_keys") or [],
        }
        # Le drapeau de garde-manger n'est ecrit que s'il contredit le defaut de la categorie :
        # un fichier sans la cle reste lisible, et le defaut continue de s'appliquer.
        if "garde_manger" in entree and entree["garde_manger"] is not None:
            defaut = entree["categorie"] in vocabulaire_mod.CATEGORIES_GARDE_MANGER
            if bool(entree["garde_manger"]) != defaut:
                par_slug[slug]["garde_manger"] = bool(entree["garde_manger"])
        crees += 1

    chemin_unites = dossier / "unites.json"
    donnees_unites = json.loads(chemin_unites.read_text(encoding="utf-8"))
    unites_par_slug = {entree["slug"]: entree for entree in donnees_unites["unites"]}
    for entree in unites_nouvelles or ():
        raison = _valider_unite(entree, voc)
        if raison:
            rejets.append(Rejet("unite", str(entree.get("slug") or "?"), raison))
            continue
        slug = entree["slug"].strip()
        if slug in unites_par_slug:
            continue
        unites_par_slug[slug] = {
            "slug": slug,
            "libelle": entree.get("libelle") or slug.replace("_", " "),
            "abreviations": [vocabulaire_mod.normaliser(str(a))
                             for a in entree.get("abreviations") or ()],
            "dimension": entree["dimension"],
            "expression_pint": entree.get("expression_pint"),
        }
        unites += 1

    if crees or fusionnes:
        donnees["ingredients"] = [par_slug[slug] for slug in sorted(par_slug)]
        chemin_ingredients.write_text(
            json.dumps(donnees, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if unites:
        donnees_unites["unites"] = [unites_par_slug[slug] for slug in sorted(unites_par_slug)]
        chemin_unites.write_text(
            json.dumps(donnees_unites, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if crees or fusionnes or unites:
        _log.info("Vocabulaire enrichi : %d ingredients crees, %d fusionnes, %d unites",
                  crees, fusionnes, unites)
    return crees, fusionnes, unites, rejets


# ---------------------------------------------------------------------------
# Reimport : lignes et tags
# ---------------------------------------------------------------------------

async def importer(base: Any, lot: dict[str, Any], dossier_vocabulaire: Path,
                   voc: vocabulaire_mod.Vocabulaire) -> tuple[ResultatImport, bool]:
    """Applique un lot traite. Rend (resultat, vocabulaire modifie).

    Quand le vocabulaire a change, l'appelant doit le recharger : les lignes rattachees a un
    ingredient tout juste cree ne seraient pas resolues autrement.
    """
    resultat = ResultatImport()
    crees, fusionnes, unites, rejets = ecrire_vocabulaire(
        dossier_vocabulaire, lot.get("ingredients_nouveaux") or [],
        lot.get("unites_nouvelles") or [], voc)
    resultat.ingredients_crees = crees
    resultat.ingredients_fusionnes = fusionnes
    resultat.unites_creees = unites
    resultat.rejets.extend(rejets)
    vocabulaire_modifie = bool(crees or fusionnes or unites)
    if vocabulaire_modifie:
        voc = vocabulaire_mod.charger(dossier_vocabulaire)

    recettes_touchees: set[str] = set()
    for entree in lot.get("lignes") or []:
        reference = str(entree.get("ref") or "")
        if ":" not in reference:
            resultat.rejets.append(Rejet("ligne", reference, "ref attendue sous la forme id:rang"))
            continue
        recette_id, _, rang = reference.partition(":")
        ingredient = (entree.get("ingredient_id") or "").strip()
        facultatif = 1 if entree.get("facultatif") else 0
        if not ingredient and not facultatif:
            resultat.rejets.append(
                Rejet("ligne", reference, "ni ingredient_id ni facultatif"))
            continue
        if ingredient and ingredient not in voc.ingredients:
            resultat.rejets.append(
                Rejet("ligne", reference, f"ingredient '{ingredient}' inconnu du vocabulaire"))
            continue
        unite = (entree.get("unite") or "").strip() or None
        if unite and unite not in voc.unites:
            resultat.rejets.append(
                Rejet("ligne", reference, f"unite '{unite}' inconnue du vocabulaire"))
            continue
        curseur = await base.execute(
            "UPDATE ligne_ingredient SET ingredient_id = ?, quantite = coalesce(?, quantite),"
            " unite = coalesce(?, unite), facultatif = ?, analyse_par = 'consolidation'"
            " WHERE recette_id = ? AND rang = ?",
            (ingredient or None, entree.get("quantite"), unite, facultatif,
             recette_id, int(rang) if rang.isdigit() else -1))
        if not curseur.rowcount:
            resultat.rejets.append(Rejet("ligne", reference, "ligne introuvable"))
            continue
        resultat.lignes_rattachees += 1
        recettes_touchees.add(recette_id)

    appareils_connus = await stockage.appareils_connus(base)
    valeurs_admises: dict[str, tuple[str, ...]] = {
        "appareil": appareils_connus,
        "proteine": stockage.PROTEINES,
        "feculent": stockage.FECULENTS,
        "type_plat": stockage.TYPES_PLAT,
        "legume": ("0", "1"),
        "frit": ("0", "1"),
    }
    for tag in lot.get("tags") or []:
        recette_id = str(tag.get("recette_id") or "")
        champs = {cle: tag[cle] for cle in
                  ("appareil", "proteine", "feculent", "legume", "frit", "type_plat")
                  if cle in tag and tag[cle] is not None}
        if not recette_id or not champs:
            resultat.rejets.append(Rejet("tag", recette_id or "?", "aucun tag exploitable"))
            continue
        # Une valeur hors enumeration leverait une IntegrityError non rattrapee et ferait echouer
        # tout l'import : elle est rejetee ici, avec les valeurs admises dans la raison.
        hors_enum = [(cle, valeur) for cle, valeur in champs.items()
                     if str(int(valeur) if cle in ("legume", "frit") else valeur)
                     not in valeurs_admises[cle]]
        if hors_enum:
            cle, valeur = hors_enum[0]
            resultat.rejets.append(Rejet(
                "tag", recette_id,
                f"{cle} '{valeur}' hors de {list(valeurs_admises[cle])}"))
            continue
        # Regle 5 : une interpretation humaine ne repasse pas au plancher de confiance des regles.
        affectations = ", ".join(f"{cle} = :{cle}" for cle in champs)
        curseur = await base.execute(
            f"UPDATE recette SET {affectations}, appareil_confiance = 1.0 WHERE id = :id",
            {**champs, "id": recette_id})
        if not curseur.rowcount:
            resultat.rejets.append(Rejet("tag", recette_id, "recette introuvable"))
            continue
        resultat.tags_appliques += 1
        recettes_touchees.add(recette_id)

    await base.commit()

    for recette_id in sorted(recettes_touchees):
        if await stockage.reevaluer(base, recette_id, valider=False) == "resolue":
            resultat.recettes_resolues += 1
    await base.commit()

    if lot.get("lot"):
        await base.execute(
            "UPDATE lot_consolidation SET reimporte_le = ?, nb_resolues = ? WHERE id = ?",
            (stockage.maintenant(), resultat.recettes_resolues, lot["lot"]))
        await base.commit()

    _log.info("Lot %s reimporte : %d lignes, %d tags, %d recettes resolues, %d rejets",
              lot.get("lot"), resultat.lignes_rattachees, resultat.tags_appliques,
              resultat.recettes_resolues, len(resultat.rejets))
    return resultat, vocabulaire_modifie


# ---------------------------------------------------------------------------
# Classement des categories de source (decision 1.4 du 5 decembre)
# ---------------------------------------------------------------------------

class CategorieDejaClassee(RuntimeError):
    """Le libelle est deja declare pour un autre type de plat."""


def classer_categorie(dossier: Path, voc: vocabulaire_mod.Vocabulaire,
                      categorie_source: str, type_plat: str) -> tuple[str, bool]:
    """Declare un libelle de categorie de source pour un type de plat.

    Rend (libelle normalise, fichier modifie). Le libelle est ecrit dans `regles_tags.json`, donc
    le choix vaut pour toutes les recettes a venir et survit a une reinstallation. Rejouer le meme
    classement ne change rien, le declarer pour un autre type leve `CategorieDejaClassee` : un
    libelle qui vaudrait deux types rendrait la resolution imprevisible, et le chargement du
    vocabulaire le refuserait de toute facon.
    """
    if type_plat not in vocabulaire_mod.TYPES_PLAT:
        raise ValueError(f"type de plat '{type_plat}' hors de {list(vocabulaire_mod.TYPES_PLAT)}")
    libelle = vocabulaire_mod.normaliser(str(categorie_source))
    if not libelle:
        raise ValueError("libelle de categorie vide")

    deja = voc.type_plat_declare(libelle)
    if deja == type_plat:
        return libelle, False
    if deja is not None:
        raise CategorieDejaClassee(
            f"'{libelle}' est deja declare pour '{deja}'")

    chemin = dossier / "regles_tags.json"
    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    table = donnees.setdefault("types_plat", {})
    libelles = table.setdefault(type_plat, [])
    if libelle not in libelles:
        libelles.append(libelle)
    chemin.write_text(json.dumps(donnees, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    _log.info("Categorie '%s' classee en '%s'", libelle, type_plat)
    return libelle, True
