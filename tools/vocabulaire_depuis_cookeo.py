#!/usr/bin/env python3
"""Enrichit le vocabulaire d'ingredients a partir du dictionnaire d'aliments du catalogue Cookeo.

Ce fichier EST le produit de la passe de consolidation decrite en research.md R10, versionne pour
etre relisible et rejouable. Il n'appelle aucun service : il classe, puis fusionne.

Principe de surete : l'appariement avec le vocabulaire existant exige une correspondance EXACTE de
libelle ou de formulation. Le resolveur par sous-chaine n'est pas utilise ici, parce qu'il produit
de faux positifs qui coutent cher en courses : « Huile de sesame » tombait sur l'huile de
tournesol, « Haricot beurre » sur le beurre. Un aliment non apparie devient sa propre entree
canonique, ce qui est juste pour une liste d'achats.

Usage : python3 tools/vocabulaire_depuis_cookeo.py [--ecrire]
Sans --ecrire, affiche seulement ce qui serait fait.
"""
import json
import os
import sys
import unicodedata

DIR = os.environ.get("COOKEO_DIR", "cookeo_data")
FOODS = os.path.join(DIR, "foods.json")
VOCABULAIRE = "cook_mission/vocabulaire/ingredients.json"

# --- classification, etablie a la main sur les 499 aliments du catalogue ---------------------

PROTEINES = {
    "volaille": """Volaille|Filet de volaille|Pilon de volaille|Foie de volaille|Coquelet|Canard|
        Magret de canard|Cuisse de canard|Foie gras|Aile de poulet|Aiguillette de poulet|
        Filet de dinde""",
    "viande_rouge": """Boeuf|Boeuf hache|Rumsteck|Joue de boeuf|Steak de boeuf|Boulette de boeuf|
        Veau|Roti de veau|Escalope de veau|Jarret de veau|Noix de veau|Epaule de veau|
        Filet de veau|Paupiette de veau|Lapin|Cuisse de lapin|Boudin noir|Merguez|
        Paleron de boeuf""",
    "porc": """Chorizo|Bacon|Pancetta|Lard|Saucisson|Andouillette|Mortadelle|Boudin blanc|
        Lardon fume|Jambon cru|Chair a saucisse|Filet de porc|Poitrine de porc|
        Saucisse de Morteau|Saucisse de Montbeliard|Saucisse fumee|Saucisse de Francfort""",
    "poisson": """Poisson|Poisson blanc|Truite|Haddock|Lotte|Lieu|Merlu|Sole|Raie|Maquereau|
        Anchois|Rouget|Lingue|Surimi""",
    "fruits_de_mer": """Saint-Jacques|Coque|Palourde|Crabe|Homard|Poulpe|Encornet|Fruit de mer""",
    "oeuf": "Oeuf|Jaune d'oeuf|Blanc d'oeuf",
    "vegetal": """Seitan|Soja|Pousse de soja|Haricot blanc|Haricots noirs|Pois casse|Feve|
        Flageolet|Azuki|Amande|Noix|Noisette|Pistache|Cacahuete|Noix de cajou|Pignon|
        Noix de pecan|Tahini|Poudre d'amande|Saucisse vegetarienne""",
}

CATEGORIES = {
    "fruit": """Pomme|Poire|Banane|Orange|Ananas|Mangue|Peche|Fraise|Framboise|Myrtille|Cerise|
        Abricot|Abricot sec|Prune|Mirabelle|Rhubarbe|Melon|Pasteque|Kiwi|Litchi|Papaye|Grenade|
        Figue|Datte|Pruneau|Raisin|Raisin sec|Coing|Clementine|Mandarine|Pamplemousse|Pomelo|
        Canneberge|Mure|Fruit de la passion|Fruit rouge|Fruit sec|Fruit confit|Avocat|
        Zeste d'orange""",
    "legume": """Fenouil|Celeri|Celeri rave|Navet|Panais|Betterave|Radis|Concombre|Asperge|
        Asperge verte|Asperge blanche|Artichaut|Coeur d'artichaut|Laitue|Roquette|Cresson|Mesclun|
        Salade|Chou|Chou rouge|Chou blanc|Chou vert|Chou chinois|Chou romanesco|
        Chou de Bruxelles|Chou rave|Courge|Courge butternut|Potimarron|Potiron|Citrouille|
        Topinambour|Rutabaga|Pois gourmand|Haricot|Haricot plat|Mais|Olive|Olive noire|
        Olive verte|Capre|Cornichon|Shiitake|Chanterelle|Pousse de soja|Algue|Macedoine|
        Legumes melanges|Legume cuisine|Ratatouille|Frite|Ciboule|Coeur de palmier""",
    "viande": """Volaille|Filet de volaille|Pilon de volaille|Foie de volaille|Coquelet|Canard|
        Magret de canard|Cuisse de canard|Foie gras|Boeuf|Boeuf hache|Rumsteck|Joue de boeuf|
        Steak de boeuf|Boulette de boeuf|Veau|Roti de veau|Escalope de veau|Jarret de veau|
        Noix de veau|Epaule de veau|Filet de veau|Paupiette de veau|Lapin|Cuisse de lapin|
        Boudin noir|Merguez|Chorizo|Bacon|Pancetta|Lard|Saucisson|Andouillette|Mortadelle|
        Boudin blanc|Lardon fume|Jambon cru|Chair a saucisse|Filet de porc|Poitrine de porc|
        Saucisse de Morteau|Saucisse de Montbeliard|Saucisse fumee|Saucisse de Francfort|
        Paleron de boeuf|Aile de poulet|Aiguillette de poulet|Filet de dinde""",
    "poisson": """Poisson|Poisson blanc|Truite|Haddock|Lotte|Lieu|Merlu|Sole|Raie|Maquereau|
        Anchois|Rouget|Lingue|Surimi|Saint-Jacques|Coque|Palourde|Crabe|Homard|Poulpe|Encornet|
        Fruit de mer""",
    "produit_laitier": """Oeuf|Jaune d'oeuf|Blanc d'oeuf|Fromage|Fromage frais|Cheddar|Feta|
        Ricotta|Mascarpone|Emmental|Comte|Camembert|Roquefort|Beaufort|Gruyere|Morbier|Mimolette|
        Reblochon|Tome|Gorgonzola|Philadelphia|Chevre frais|Buche de chevre|Petit-suisse|
        Chantilly|Glace vanille|Bechamel""",
    "feculent": """Polenta|Millet|Ble|Sarrasin|Flocon d'avoine|Coquillette|Linguine|Ravioli|
        Gnocchi|Nouille de ble|Nouilles vapeur chinoises|Vermicelle|Tortilla|Crouton|Biscotte|
        Brioche|Pate brisee|Pate feuilletee|Feuilles de brick|Pate|Puree|Amidon|Maizena|Fecule|
        Fecule de mais|Pois casse|Haricot blanc|Haricots noirs|Feve|Flageolet|Azuki|Soja|Seitan""",
    "aromate": """Gingembre|Piment|Cannelle|Menthe|Ciboulette|Aneth|Origan|Sauge|Romarin|Estragon|
        Cerfeuil|Citronnelle|Safran|Noix de muscade|Badiane|Cardamome|Clou de girofle|Anis|
        Garam masala|Ras el hanout|Piment d'Espelette|Herbe de provence|Bouquet garni|Epices|
        Vanille|Gousse de vanille|Verveine|Graine de pavot|Graine de lin|Graine de tournesol|
        Graine de sesame|Graine de chia|Graine de courge|Sesame|Harissa|Wasabi|Miso|Gochujang|
        Chili|Fleur d'oranger""",
    "epicerie": """Saucisse vegetarienne|Eau|Nuoc mam|Mayonnaise|Bicarbonate de soude|
        Chataigne|Pesto|Tahini|Tabasco|Pralin|Ketchup|Bonbon|Agar agar|Margarine|Compote|
        Colorant alimentaire|Coulis de fruits|Soupe deshydratee|Truffe|Sorbet|Creme de marron|
        Lait de soja|Lait d'amande|Lait de noisette""",
    "aromate_bis": "Graine de coriandre",
    "legume_bis": "Haricot beurre",
    "produit_laitier_bis": "Creme fouettee",
    "boisson": """Biere|Cola|Vin rouge|Rhum|Cognac|Whisky|Sake|Calvados|Kirsch|Amaretto|Vermouth|
        Liqueur|Cidre|Jus de fruits|Jus d'orange|Jus de pomme|The|Cafe""",
}

#: rayon, unite d'achat, pas d'arrondi, par categorie.
DEFAUTS = {
    "viande": ("boucherie", "gramme", 100),
    "poisson": ("poissonnerie", "gramme", 100),
    "legume": ("fruits_legumes", "gramme", 250),
    "fruit": ("fruits_legumes", "piece", 1),
    "feculent": ("epicerie", "gramme", 250),
    "produit_laitier": ("cremerie", "gramme", 100),
    "epicerie": ("epicerie", "gramme", 100),
    "aromate": ("epicerie", "gramme", 50),
    "boisson": ("boissons", "millilitre", 250),
    "autre": ("epicerie", "gramme", 100),
}
#: Repli par mot-cle, applique apres les listes explicites. L'ordre compte : la premiere regle
#: qui correspond gagne, donc les termes les plus specifiques sont en tete.
MOTS_CLES = [
    ("produit_laitier", ["creme fraiche", "creme liquide", "creme epaisse", "lait concentre",
                         "fromage", "chevre", "mozzarella", "yaourt", "beurre demi"]),
    ("feculent", ["lentille", "riz ", "riz_", "nouille", "vermicelle", "pate ", "pates",
                  "semoule", "boulgour", "quinoa", "polenta", "mie de pain", "biscuit",
                  "sable", "madeleine", "speculoos", "brioche", "pain", "farine", "fecule",
                  "haricot blanc", "haricot noir", "pois casse", "flageolet"]),
    ("legume", ["tomate", "poivron", "champignon", "oignon", "poireau", "patate douce",
                "courgette", "aubergine", "epinard", "endive", "brocoli", "chou", "haricot vert",
                "petit pois", "salade", "asperge", "celeri", "radis", "navet", "betterave",
                "concombre", "olive", "mais"]),
    ("fruit", ["citron", "orange", "pomme", "poire", "banane", "ananas", "mangue", "fraise",
               "framboise", "raisin", "abricot", "peche", "cerise", "figue", "datte"]),
    ("boisson", ["jus de", "vin ", "biere", "rhum", "whisky", "sirop"]),
    ("viande", ["saucisse", "jambon", "lardon", " porc", "porc ", "boeuf", "poulet", "dinde",
                "veau", "agneau", "canard", "volaille", "paleron", "aiguillette", "aile de",
                "poitrine", "merguez", "chorizo"]),
    ("poisson", ["saumon", "cabillaud", "colin", "thon", "crevette", "moule", "truite",
                 "poisson", "coquille"]),
    ("epicerie", ["huile", "vinaigre", "sauce", "bouillon", "fond de", "fumet", "sucre",
                  "chocolat", "cacao", "levure", "gelatine", "amande", "noix", "noisette",
                  "pistache", "cacahuete", "pignon", "caramel", "confiture", "miel"]),
]
CATEGORIE_DEFAUT = "epicerie"


def categorie_par_mot_cle(nom):
    for categorie, motifs in MOTS_CLES:
        if any(motif in nom for motif in motifs):
            return categorie
    return None


def normaliser(texte):
    sortie = "".join(c for c in unicodedata.normalize("NFD", texte.lower())
                     if unicodedata.category(c) != "Mn")
    sortie = sortie.replace("’", "'").replace("ʼ", "'")
    sortie = sortie.replace("œ", "oe").replace("æ", "ae")
    return " ".join(sortie.split())


def _index(table):
    """Developpe les listes multi-lignes en index normalise -> valeur.

    Un suffixe « _bis » sur la cle permet de completer une categorie deja declaree plus haut
    sans avoir a fusionner les blocs : « legume_bis » verse dans « legume ».
    """
    index = {}
    for valeur, brut in table.items():
        valeur = valeur.replace("_bis", "")
        for nom in brut.replace("\n", "").split("|"):
            nom = nom.strip()
            if nom:
                index[normaliser(nom)] = valeur
    return index


PROTEINE_PAR_NOM = _index(PROTEINES)
CATEGORIE_PAR_NOM = _index(CATEGORIES)


def variantes(nom):
    """Le nom, son pluriel et son singulier. Le catalogue dit « Bouillon de legume » la ou le
    vocabulaire dit « bouillon de legumes » : un simple ecart de nombre ne doit pas creer un
    doublon. Ce n'est pas une recherche par sous-chaine, seulement une tolerance au nombre."""
    formes = [nom, nom + "s"]
    if nom.endswith("s"):
        formes.append(nom[:-1])
    return formes


def slug_depuis(libelle):
    base = normaliser(libelle)
    sortie = "".join(c if c.isalnum() else "_" for c in base)
    while "__" in sortie:
        sortie = sortie.replace("__", "_")
    return sortie.strip("_")


def main():
    ecrire = "--ecrire" in sys.argv
    voc = json.load(open(VOCABULAIRE))
    ingredients = voc["ingredients"]
    for i in ingredients:
        if "cookeo_food_key" in i:
            cle = i.pop("cookeo_food_key")
            i.setdefault("cookeo_food_keys", [cle] if cle else [])
    par_slug = {i["slug"]: i for i in ingredients}
    # Index de correspondance EXACTE : libelle et formulations, rien d'autre.
    exact = {}
    for i in ingredients:
        for forme in [i["libelle"], *i.get("formulations", [])]:
            exact.setdefault(normaliser(forme), i["slug"])

    foods = json.load(open(FOODS))["foods"]
    apparies = crees = deja = 0
    non_classes = []
    for aliment in sorted(foods, key=lambda a: -a["occurrences"]):
        libelle = aliment["libelle"]
        cle = aliment["cookeo_food_key"]
        slug = next((exact[v] for v in variantes(normaliser(libelle)) if v in exact), None)
        if slug:
            entree = par_slug[slug]
            cles = entree.setdefault("cookeo_food_keys", [])
            if cle in cles:
                deja += 1
            else:
                cles.append(cle)
                apparies += 1
            continue
        nom = normaliser(libelle)
        categorie = CATEGORIE_PAR_NOM.get(nom) or categorie_par_mot_cle(nom)
        if categorie is None:
            categorie = CATEGORIE_DEFAUT
            non_classes.append((libelle, aliment["occurrences"]))
        rayon, unite, pas = DEFAUTS[categorie]
        slug = slug_depuis(libelle)
        if slug in par_slug:
            slug = slug + "_cookeo"
        nouvelle = {
            "slug": slug,
            "cookeo_food_keys": [cle],
            "libelle": libelle,
            # On ne declare que les formes encore libres : la validation du vocabulaire refuse
            # qu'une formulation appartienne a deux ingredients, et elle a raison.
            "formulations": sorted({f for f in variantes(normaliser(libelle))
                                    if f not in exact}),
            "categorie": categorie,
            "proteine": PROTEINE_PAR_NOM.get(normaliser(libelle)),
            "rayon": rayon,
            "unite_achat": unite,
            "pas_achat": pas,
        }
        ingredients.append(nouvelle)
        par_slug[slug] = nouvelle
        if not nouvelle["formulations"]:
            nouvelle["formulations"] = [normaliser(libelle)]
        for forme in nouvelle["formulations"]:
            exact.setdefault(forme, slug)
        crees += 1

    print("aliments du catalogue : %d" % len(foods))
    print("  cles attachees a un ingredient existant : %d" % apparies)
    print("  deja attachees                          : %d" % deja)
    print("  nouveaux ingredients crees              : %d" % crees)
    print("  vocabulaire : %d entrees" % len(ingredients))
    print("  dont avec au moins une cle Cookeo : %d"
          % sum(1 for i in ingredients if i.get("cookeo_food_keys")))
    print("  cles attachees au total : %d"
          % sum(len(i.get("cookeo_food_keys") or []) for i in ingredients))
    if non_classes:
        print("\n  %d aliments non classes, verses en '%s' :"
              % (len(non_classes), CATEGORIE_DEFAUT))
        for libelle, occ in non_classes[:60]:
            print("     %-34s %4d" % (libelle[:34], occ))
    if ecrire:
        json.dump(voc, open(VOCABULAIRE, "w"), ensure_ascii=False, indent=2)
        open(VOCABULAIRE, "a").write("\n")
        print("\n  ecrit dans %s" % VOCABULAIRE)
    else:
        print("\n  (essai a blanc, --ecrire pour appliquer)")


if __name__ == "__main__":
    main()
