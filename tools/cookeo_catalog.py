#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Moissonne le catalogue Cookeo FR (API SEB) et le normalise pour une liste de courses.

Aucune authentification de compte : clé d'app + en-têtes d'app suffisent (prouve par
le projet HA-Cook4me). Deux etapes :
  1) search  : parcourt /common-api/v4/search/recipes, collecte les functionalId FR Cookeo
  2) detail  : pour chaque id, lit /common-api/v3/recipes/PRO/{id}/?format=mobile,
               met en cache le JSON brut, et produit un catalogue normalise.

Resumable : les fiches deja en cache ne sont pas re-telechargees.
Conçu pour tourner partout ou il y a Python 3 (y compris A-Shell sur iPhone), stdlib seule.

Usage :
  python3 cookeo_catalog.py ids                 # collecte tous les functionalId -> ids.json
  python3 cookeo_catalog.py fetch [N]           # telecharge les fiches (N max, defaut toutes)
  python3 cookeo_catalog.py build               # construit catalogue_normalise.json depuis le cache
  python3 cookeo_catalog.py foods               # extrait le dictionnaire food.key -> libelle
  python3 cookeo_catalog.py courses 243793 329790 ...   # liste de courses agregee pour ces grouping/fid
  python3 cookeo_catalog.py normalize fiche.json        # test : normalise une fiche locale

Repertoire de travail : ./cookeo_data (surchargeable via COOKEO_DIR).
Cle d'API : obligatoire dans COOKEO_APIKEY, jamais en dur (depot public).
"""
import json, os, sys, time, urllib.request, urllib.parse, urllib.error

BASE = "https://sebplatform.api.groupe-seb.com"
def _apikey():
    k = os.environ.get("COOKEO_APIKEY")
    if not k:
        sys.exit("COOKEO_APIKEY absente. Voir docs/api-cookeo-seb.md pour l'obtenir, puis :\n"
                 "  export COOKEO_APIKEY='...'")
    return k


# La plateforme est derriere Cloudflare, qui refuse par un 403 error_code 1010 la signature par
# defaut d'urllib. Un User-Agent qui identifie honnetement l'outil et son depot suffit : pas besoin
# d'imiter l'application mobile.
UA = "CookMission/0.1.0 (+https://github.com/FPoezevara/cook-mission)"

HEADERS = {
    "ApiKey": _apikey(),
    "Gseb-App-Version": "36.0.0-RC3",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": UA,
}
LANG = "fr"
MARKET = "GS_FR"
APPLIANCE_GROUP = "APPLIANCE_GROUP_15"   # Cookeo (couvre aussi les declinaisons via la fiche)
PAGE_SIZE = 20

DIR = os.environ.get("COOKEO_DIR", "cookeo_data")
CACHE = os.path.join(DIR, "cache")       # fiches brutes {fid}.json
IDS = os.path.join(DIR, "ids.json")
OUT = os.path.join(DIR, "catalogue_normalise.json")

PAUSE = 0.35   # politesse entre requetes


def _req(method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def search_page(page):
    params = urllib.parse.urlencode({
        "lang": LANG, "market": MARKET, "page": page, "size": PAGE_SIZE,
        "q": "", "myUniverse": "false", "myOwnRecipe": "false",
        "withAutomaticSpellcheck": "true",
    })
    body = {"fieldFilters": [
        {"field": "lang.key", "values": [LANG]},
        {"field": "market.key", "values": [MARKET]},
        {"field": "applianceGroups.reference.key", "values": [APPLIANCE_GROUP]},
        {"field": "topRecipe.type.key", "values": ["BRAND"]},
    ]}
    return _req("POST", BASE + "/common-api/v4/search/recipes?" + params, body)


def collect_ids():
    os.makedirs(DIR, exist_ok=True)
    first = search_page(0)
    total_pages = first["page"]["totalPages"]
    total = first["page"]["totalElements"]
    print("Total recettes annoncees : %d (%d pages)" % (total, total_pages))
    ids = []
    seen = set()

    def take(payload):
        for row in payload.get("content", []):
            fid = (row.get("identifier") or {}).get("functionalId")
            if fid and fid not in seen:
                seen.add(fid)
                ids.append(fid)

    take(first)
    for p in range(1, total_pages):
        try:
            take(search_page(p))
        except Exception as e:
            print("  page %d : erreur %s (on continue)" % (p, e))
        if p % 10 == 0:
            print("  page %d/%d, %d ids" % (p, total_pages, len(ids)))
            json.dump(ids, open(IDS, "w"), ensure_ascii=False)  # sauvegarde intermediaire
        time.sleep(PAUSE)
    json.dump(ids, open(IDS, "w"), ensure_ascii=False)
    print("Collecte terminee : %d functionalId -> %s" % (len(ids), IDS))
    return ids


def fetch_detail(fid):
    url = BASE + "/common-api/v3/recipes/PRO/" + urllib.parse.quote(str(fid)) + "/?format=mobile"
    return _req("GET", url)


def fetch_all(limit=None):
    os.makedirs(CACHE, exist_ok=True)
    ids = json.load(open(IDS)) if os.path.exists(IDS) else []
    if not ids:
        print("Pas d'ids.json. Lance d'abord : python3 cookeo_catalog.py ids")
        return
    done = {f[:-5] for f in os.listdir(CACHE) if f.endswith(".json")}
    todo = [i for i in ids if str(i) not in done]
    if limit:
        todo = todo[:int(limit)]
    print("%d fiches a telecharger (%d deja en cache)" % (len(todo), len(done)))
    for n, fid in enumerate(todo, 1):
        try:
            d = fetch_detail(fid)
            json.dump(d, open(os.path.join(CACHE, "%s.json" % fid), "w"), ensure_ascii=False)
        except urllib.error.HTTPError as e:
            print("  %s : HTTP %s" % (fid, e.code))
        except Exception as e:
            print("  %s : %s" % (fid, e))
        if n % 25 == 0:
            print("  %d/%d" % (n, len(todo)))
        time.sleep(PAUSE)
    print("Telechargement termine.")


def normalize(d):
    """Fiche brute -> recette normalisee, orientee liste de courses."""
    y = d.get("yield") or {}
    ings = []
    for ing in d.get("ingredients") or []:
        if not isinstance(ing, dict):
            continue
        food = ing.get("food") or {}
        unit = ing.get("unit") or {}
        weight = ing.get("weight") or {}
        ings.append({
            "food_key": food.get("key"),               # ex. M_FOOD_171 -> cle stable pour agreger
            "food": food.get("name"),                  # ex. Endive
            "quantity": ing.get("quantity"),
            "unit": unit.get("abbreviation"),          # cl, g, càc... (peut etre None)
            "grams": (weight or {}).get("quantity"),   # poids normalise en g, pour additionner
            "display": ing.get("applicationDescription"),
        })
    return {
        "fid": (d.get("fid") or {}).get("functionalId"),
        "grouping": (d.get("groupingId") or {}).get("functionalId"),
        "title": d.get("title"),
        "persons": y.get("quantity"),
        "total_min": (d.get("durations") or {}).get("totalTime"),
        "courses": [c.get("name") for c in d.get("courses") or []],
        "image": next((m["media"]["original"] for m in d.get("resourceMedias") or []
                       if m.get("isCover") and m.get("media")), None),
        "ingredients": ings,
        "steps": [s.get("applicationDescription") for s in d.get("steps") or []
                  if isinstance(s, dict) and s.get("applicationDescription")],
    }


def build():
    recipes = {}
    for f in sorted(os.listdir(CACHE)):
        if not f.endswith(".json"):
            continue
        try:
            d = json.load(open(os.path.join(CACHE, f)))
        except Exception:
            continue
        r = normalize(d)
        key = r["grouping"] or r["fid"]   # dedup des variantes (2/4/6 pers) par groupingId
        if key not in recipes:
            recipes[key] = r
    data = {"count": len(recipes), "updated": int(time.time()),
            "recipes": sorted(recipes.values(), key=lambda x: (x.get("title") or "").lower())}
    json.dump(data, open(OUT, "w"), ensure_ascii=False)
    print("Catalogue : %d recettes -> %s" % (len(recipes), OUT))


def courses(keys):
    """Liste de courses agregee pour une selection (grouping ou fid)."""
    data = json.load(open(OUT))
    by = {}
    for r in data["recipes"]:
        by[str(r.get("grouping"))] = r
        by[str(r.get("fid"))] = r
    agg = {}
    for k in keys:
        r = by.get(str(k))
        if not r:
            print("  introuvable : %s" % k); continue
        for ing in r["ingredients"]:
            fk = ing["food_key"] or ing["food"]
            slot = agg.setdefault(fk, {"food": ing["food"], "grams": 0.0, "lines": []})
            if ing["grams"]:
                slot["grams"] += ing["grams"]
            slot["lines"].append("%s (%s)" % (ing["display"], r["title"]))
    print("\n=== Liste de courses (%d recettes) ===" % len(keys))
    for slot in sorted(agg.values(), key=lambda x: (x["food"] or "").lower()):
        g = ("  ~%d g" % round(slot["grams"])) if slot["grams"] else ""
        print("- %s%s" % (slot["food"], g))


def foods():
    """Dictionnaire food.key -> libelle, pour amorcer le vocabulaire d'ingredients."""
    seen = {}
    for f in sorted(os.listdir(CACHE)):
        if not f.endswith(".json"):
            continue
        try:
            d = json.load(open(os.path.join(CACHE, f)))
        except Exception:
            continue
        for ing in d.get("ingredients") or []:
            if not isinstance(ing, dict):
                continue
            food = ing.get("food") or {}
            k, n = food.get("key"), food.get("name")
            if not k or not n:
                continue
            slot = seen.setdefault(k, {"cookeo_food_key": k, "libelle": n, "occurrences": 0,
                                       "unites": set()})
            slot["occurrences"] += 1
            u = (ing.get("unit") or {}).get("abbreviation")
            if u:
                slot["unites"].add(u)
    out = os.path.join(DIR, "foods.json")
    data = sorted(({**v, "unites": sorted(v["unites"])} for v in seen.values()),
                  key=lambda x: -x["occurrences"])
    json.dump({"count": len(data), "foods": data}, open(out, "w"), ensure_ascii=False)
    print("Dictionnaire : %d aliments -> %s" % (len(data), out))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "ids":
        collect_ids()
    elif cmd == "fetch":
        fetch_all(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd == "build":
        build()
    elif cmd == "foods":
        foods()
    elif cmd == "courses":
        courses(sys.argv[2:])
    elif cmd == "normalize":
        print(json.dumps(normalize(json.load(open(sys.argv[2]))), ensure_ascii=False, indent=2))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
