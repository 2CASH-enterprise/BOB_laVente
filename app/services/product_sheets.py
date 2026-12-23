"""
Lot 78 — fiches produits par catégorie (secteur Commerce, France d'abord ; décisions du 16/10).

- 7 catégories Bob FIXES (distinctes des catégories libres du commerçant). Une boutique peut en mélanger plusieurs.
- Obligatoires (inchangés) : nom, prix, stock — plus la catégorie Bob, proposée par mots-clés si absente.
- Tout le reste est FACULTATIF : des champs communs, puis 2 à 4 champs CLÉS par catégorie (comptés dans le taux
  de complétude) et des champs facultatifs.
- Chaque catégorie donne à Bob ses questions de qualification (le levier de conversion).
- Bob ne dit que ce qui est écrit : un champ vide = « je n'ai pas l'information », jamais une supposition.
- Les variantes (taille, couleur…) avec LEUR stock viennent de Shopify (`products.variants`) ; une boutique hors
  ligne les écrit dans le champ texte « Tailles / couleurs disponibles ».
- Aucune IA ici : la catégorie est proposée par mots-clés (décision du 16/10 : pas de coût supplémentaire).
"""
import re
import unicodedata

GENERAL = "GENERAL"
MAX_VALUE = 400       # caractères par champ
MAX_VARIANTS_FOR_AI = 40

# Champs communs, tous facultatifs. (clé, libellé, aide)
COMMON_FIELDS = [
    ("brand", "Marque", "Ex. Nike, Samsung, Shea Moisture"),
    ("variants_text", "Tailles / couleurs disponibles", "Ex. 38 à 44 ; noir, bleu (hors Shopify)"),
    ("compare_at_price", "Prix barré", "Prix avant remise, si le produit est en promotion"),
    ("highlights", "Points forts", "3 au plus, une ligne chacun : les arguments de vente"),
    ("delivery", "Livraison (ce produit)", "Seulement si différente de la règle de la boutique"),
    ("warranty", "Garantie (ce produit)", "Ex. 2 ans constructeur"),
    ("ean", "Code-barres (EAN)", ""),
]

CATEGORIES: dict[str, dict] = {
    "FASHION": {
        "label": "Mode, chaussures et accessoires",
        "key": [("sizes", "Tailles ou pointures", "Ex. S à XL, 38 à 44"), ("colors", "Couleurs", "Ex. noir, camel"),
                ("material", "Matière", "Ex. 100 % coton, cuir")],
        "optional": [("gender", "Pour", "Femme, homme, enfant, mixte"), ("fit", "Coupe", "Ajustée, droite, oversize"),
                     ("size_guide", "Guide des tailles", "Ex. taille normalement, prendre une taille au-dessus"),
                     ("care", "Entretien", "Ex. lavage 30 °C"), ("occasion", "Occasion", "Quotidien, soirée, cérémonie"),
                     ("dimensions", "Dimensions (sacs)", "L × l × H"), ("origin", "Origine", "Pays de fabrication")],
        "questions": ["Quelle taille ou pointure portez-vous ?", "C'est pour quelle occasion ?", "Plutôt quelle couleur ?"],
    },
    "BEAUTY": {
        "label": "Beauté, soins et cheveux",
        "key": [("product_kind", "Type de produit", "Sérum, crème, shampoing, perruque…"),
                ("usage_zone", "Usage / zone", "Visage, corps, cheveux"), ("volume", "Contenance", "Ex. 250 ml, 100 g")],
        "optional": [("skin_hair_type", "Type de peau ou de cheveux", "Sèche, grasse, sensible, crépus…"),
                     ("ingredients", "Ingrédients (INCI)", ""), ("how_to", "Mode d'emploi", ""),
                     ("precautions", "Précautions", ""), ("shade", "Teinte", ""), ("fragrance", "Parfum", "Parfumé ou non"),
                     ("hair_length", "Longueur (cheveux)", "Ex. 18 pouces"), ("hair_texture", "Texture (cheveux)", "Lisse, ondulé, bouclé"),
                     ("hair_material", "Cheveux naturels ou synthétiques", "")],
        "questions": ["Plutôt peau ou cheveux secs, gras, sensibles ?", "Quel résultat cherchez-vous ?",
                      "Pour les cheveux : quelle longueur et quelle texture ?"],
    },
    "ELECTRONICS": {
        "label": "Téléphonie, électronique et accessoires",
        "key": [("brand_model", "Marque et modèle", "Ex. Samsung Galaxy A15"),
                ("compatibility", "Compatibilité", "Appareils et connectique, ex. USB-C, iPhone 15"),
                ("condition", "État", "Neuf, reconditionné, occasion")],
        "optional": [("storage", "Stockage / mémoire", "Ex. 128 Go, 6 Go de RAM"), ("battery", "Batterie", "Ex. 5000 mAh"),
                     ("charging_power", "Puissance de charge", "Ex. 25 W"), ("box_contents", "Contenu de la boîte", ""),
                     ("refurb_grade", "Grade de reconditionnement", "Ex. très bon état")],
        "questions": ["Quel téléphone ou quel appareil avez-vous ?", "C'est pour quel usage ?", "Plutôt neuf ou reconditionné ?"],
    },
    "APPLIANCES": {
        "label": "Électroménager",
        "key": [("brand_model", "Marque et modèle", ""), ("dimensions", "Dimensions (H × L × P)", "Ex. 180 × 60 × 65 cm"),
                ("capacity", "Capacité", "Litres, kg, couverts")],
        "optional": [("energy_class", "Classe énergétique", "Ex. D"), ("power", "Puissance", "Ex. 1800 W"),
                     ("consumption", "Consommation", "Ex. 250 kWh/an"), ("noise", "Niveau sonore", "Ex. 39 dB"),
                     ("installation", "Installation / livraison à l'étage", ""), ("repairability", "Indice de réparabilité", "Ex. 7,2/10")],
        "questions": ["Quelle place avez-vous (dimensions) ?", "Pour combien de personnes ?", "Faut-il l'installation ?"],
    },
    "HOME": {
        "label": "Maison, meubles et décoration",
        "key": [("dimensions", "Dimensions (L × l × H)", "Ex. 200 × 90 × 80 cm"), ("material", "Matière", "Bois, métal, verre…"),
                ("finish", "Couleur / finition", "")],
        "optional": [("assembly", "Montage", "Livré monté ou à monter"), ("weight", "Poids", ""), ("max_load", "Charge maximale", ""),
                     ("care", "Entretien", ""), ("indoor_outdoor", "Intérieur / extérieur", ""), ("package_contents", "Contenu du colis", "")],
        "questions": ["C'est pour quelle pièce ?", "Quelle place avez-vous ?", "Plutôt quel style ?"],
    },
    "FOOD": {
        "label": "Alimentation et boissons",
        "key": [("quantity", "Contenance / poids", "Ex. 1 kg, 75 cl"), ("origin", "Origine", "Ex. Côte d'Ivoire"),
                ("shelf_life", "Date limite / durée de conservation", "")],
        "optional": [("allergens", "Allergènes", "Ex. contient : arachide, gluten"), ("ingredients", "Ingrédients", ""),
                     ("storage", "Conservation", "Frais, sec, surgelé"), ("labels", "Labels", "Halal, bio, végan — seulement si certifié"),
                     ("alcohol", "Degré d'alcool", "Ex. 12 % vol.")],
        "questions": ["C'est pour combien de personnes ?", "Une allergie ou un régime à respecter ?"],
    },
    GENERAL: {
        "label": "Général / autres produits",
        "key": [],
        "optional": [("features", "Caractéristiques", "Une par ligne, « nom : valeur » (6 au plus), ex. Compatible : Yamaha NMAX")],
        "questions": ["Qu'est-ce que vous cherchez exactement ?", "C'est pour quel usage ?"],
    },
}

# Lot 79 — agence immobilière : la catégorie est le TYPE DE BIEN ; vente ou location, ville et honoraires sont des
# champs clés de chaque bien (loi ALUR : les honoraires accompagnent toujours un prix). Le prix du produit est le prix
# de vente honoraires inclus, ou le loyer mensuel charges comprises.
_PROPERTY_BASE = [
    ("transaction", "Vente ou location", ""),
    ("city", "Ville", "Ex. Lyon 3e, Villeurbanne"),
    ("fees", "Honoraires", "Vente : ex. 5 % TTC à la charge de l'acquéreur. Location : ex. 12 €/m² à la charge du locataire"),
]
_DPE = ("dpe", "Classe énergie (DPE)", "")
_GES = ("ges", "Classe climat (GES)", "")
_ENERGY = ("energy_cost", "Dépenses d'énergie estimées", "Ex. entre 900 € et 1 300 € par an")
_LIVING = [
    ("bedrooms", "Chambres", ""), ("district", "Quartier / secteur", ""), ("outdoor", "Extérieur", "Balcon, terrasse, jardin"),
    ("parking", "Stationnement", "Ex. place en sous-sol"), ("heating", "Chauffage", "Ex. individuel gaz"),
    ("furnished", "Meublé", ""), ("charges", "Charges", "Location : charges mensuelles ; vente : charges de copropriété par an"),
    ("deposit", "Dépôt de garantie (location)", ""), _GES, _ENERGY, ("available_from", "Disponible à partir du", ""),
    # Lot 145 — mention obligatoire des annonces de location en zone à loyer encadré (Lyon, Villeurbanne…).
    ("rent_reference", "Loyer de référence majoré (zone encadrée)", "Location à Lyon : ex. 14,20 €/m²"),
]
PROPERTY_COMMON_FIELDS = [
    ("highlights", "Points forts", "3 au plus, une ligne chacun"),
    ("reference", "Référence du mandat", ""),
    ("visit_link", "Visite virtuelle (lien)", ""),
    # Lot 146 — suivi interne du mandat (jamais montré aux clients ni à l'IA) : relance avant la fin.
    ("mandate_type", "Mandat : type", ""),
    ("mandate_end", "Mandat : date de fin", "Ex. 08/01/2027"),
]
PRIVATE_FIELDS = frozenset({"mandate_type", "mandate_end"})
PROPERTY_CATEGORIES: dict[str, dict] = {
    "APPARTEMENT": {
        "label": "Appartement",
        "key": _PROPERTY_BASE + [("surface", "Surface habitable (m²)", ""), ("rooms", "Pièces", "Ex. 3 pour un T3"), _DPE],
        "optional": _LIVING[:1] + [("floor", "Étage", "Ex. 3e sur 5"), ("elevator", "Ascenseur", "")] + _LIVING[1:]
                    + [("condo", "Copropriété", "Nombre de lots, procédure en cours"),
                       # Lot 145 — mentions obligatoires d'une annonce de vente en copropriété (affiche du bien).
                       ("condo_lots", "Copropriété : nombre de lots", "Ex. 24"),
                       ("condo_procedure", "Procédure en cours sur la copropriété", "Ex. aucune")],
        "questions": [],
    },
    "MAISON": {
        "label": "Maison",
        "key": _PROPERTY_BASE + [("surface", "Surface habitable (m²)", ""), ("rooms", "Pièces", ""), _DPE],
        "optional": [("land_surface", "Surface du terrain (m²)", "")] + _LIVING,
        "questions": [],
    },
    "TERRAIN": {
        "label": "Terrain",
        "key": _PROPERTY_BASE + [("land_surface", "Surface du terrain (m²)", "")],
        "optional": [("district", "Quartier / secteur", ""), ("buildable", "Constructible / viabilisé", "Ex. constructible, viabilisé"),
                     ("available_from", "Disponible à partir du", "")],
        "questions": [],
    },
    "LOCAL": {
        "label": "Local commercial / bureau",
        "key": _PROPERTY_BASE + [("surface", "Surface (m²)", "")],
        "optional": [("district", "Quartier / secteur", ""), ("activity", "Activités autorisées", ""),
                     ("charges", "Charges", ""), ("deposit", "Dépôt de garantie (location)", ""), _DPE,
                     ("parking", "Stationnement", ""), ("available_from", "Disponible à partir du", "")],
        "questions": [],
    },
    "PARKING": {
        "label": "Parking / box",
        "key": list(_PROPERTY_BASE),
        "optional": [("district", "Quartier / secteur", ""), ("parking_kind", "Type", "Box fermé, place en sous-sol, extérieur"),
                     ("charges", "Charges", ""), ("available_from", "Disponible à partir du", "")],
        "questions": [],
    },
    "AUTRE": {
        "label": "Autre bien",
        "key": list(_PROPERTY_BASE),
        "optional": [("surface", "Surface (m²)", ""), ("district", "Quartier / secteur", ""),
                     ("features", "Caractéristiques", "Une par ligne, « nom : valeur » (6 au plus)")],
        "questions": [],
    },
}
_DPE_CLASSES = ["A", "B", "C", "D", "E", "F", "G", "DPE vierge", "Non soumis"]  # lot 154 : vierge et non soumis séparés
FIELD_OPTIONS = {  # lot 79 : valeurs imposées (listes dans le tableau de bord)
    "transaction": ["Vente", "Location"], "dpe": _DPE_CLASSES, "ges": _DPE_CLASSES[:7],
    "furnished": ["Meublé", "Vide"], "elevator": ["Oui", "Non"],
    "mandate_type": ["Simple", "Exclusif", "Semi-exclusif"],
}
# Lot 104 — statut d'un bien (à la place du « stock ») : seuls les biens disponibles sont proposés aux clients.
ESTATE_STATUSES = ("Disponible", "Sous compromis", "Vendu", "Loué")


def estate_status(product) -> str:
    """Le statut affiché : celui choisi dans le tableau de bord, sinon déduit du stock (0 = vendu ou loué)."""
    sheet = getattr(product, "sheet", None) or {}
    if sheet.get("status") in ESTATE_STATUSES:
        return sheet["status"]
    if (getattr(product, "stock_quantity", 0) or 0) > 0:
        return "Disponible"
    return "Loué" if _plain(sheet.get("transaction")) == _plain("Location") else "Vendu"


def clean_estate_status(value) -> str | None:
    return next((s for s in ESTATE_STATUSES if _plain(s) == _plain(value)), None)


# --- Lot 106 : restaurant — la carte (rubriques fixes, fiche d'un plat) ---------------------------------------------
# Les 14 allergènes à déclarer (règlement INCO, annexe II) ; « Aucun des 14 » distingue « vérifié » de « non renseigné ».
ALLERGENS = ["Gluten", "Crustacés", "Œufs", "Poissons", "Arachides", "Soja", "Lait", "Fruits à coque", "Céleri",
             "Moutarde", "Sésame", "Sulfites", "Lupin", "Mollusques"]
NO_ALLERGEN = "Aucun des 14"
_DISH_KEY = [("composition", "Composition", "Ex. poulet braisé, oignons, tomates"),
             ("sides", "Accompagnements au choix", "Ex. attiéké, alloco, riz"),
             ("allergens", "Allergènes", "")]
_DISH_OPTIONAL = [("extras", "Suppléments", "Ex. œuf + 200 F, piment à part"), ("spicy", "Piment", ""),
                  ("vegetarian", "Végétarien", ""), ("prep_time", "Temps de préparation", "Ex. 20 min"),
                  ("portion", "Portion", "Ex. pour 1 personne, pour 2")]
DISH_CATEGORIES: dict[str, dict] = {
    "ENTREE": {"label": "Entrées", "key": _DISH_KEY, "optional": _DISH_OPTIONAL, "questions": []},
    "PLAT": {"label": "Plats", "key": _DISH_KEY, "optional": _DISH_OPTIONAL, "questions": []},
    "GRILLADE": {"label": "Grillades", "key": _DISH_KEY, "optional": _DISH_OPTIONAL, "questions": []},
    "DESSERT": {"label": "Desserts", "key": _DISH_KEY[:1] + _DISH_KEY[2:], "optional": _DISH_OPTIONAL[:1] + _DISH_OPTIONAL[2:],
                "questions": []},
    "BOISSON": {"label": "Boissons", "key": [("volume", "Contenance", "Ex. 33 cl, 1 L"), _DISH_KEY[2]],
                "optional": [("alcohol", "Avec alcool", ""), ("served", "Servie", "Ex. fraîche, glacée")], "questions": []},
    "MENU": {"label": "Menus et formules", "key": [("menu_content", "Ce que comprend le menu", "Ex. plat + boisson + dessert"),
                                                   _DISH_KEY[1], _DISH_KEY[2]],
             "optional": _DISH_OPTIONAL[1:], "questions": []},
}
DISH_OPTIONS = {"spicy": ["Pas pimenté", "Un peu pimenté", "Pimenté", "Très pimenté"], "vegetarian": ["Oui", "Non"],
                "alcohol": ["Oui", "Non"]}
DISH_MULTI = {"allergens": ALLERGENS + [NO_ALLERGEN]}
DISH_KEYWORDS = {
    "BOISSON": ["jus", "bissap", "gnamakoudji", "soda", "coca", "biere", "vin", "eau", "the", "cafe", "cocktail", "boisson"],
    "DESSERT": ["dessert", "gateau", "glace", "salade de fruits", "degue", "creme", "tarte", "beignet"],
    "GRILLADE": ["grillade", "braise", "brochette", "choukouya", "poulet braise", "poisson braise", "soya"],
    "ENTREE": ["entree", "salade", "soupe", "nems", "accras"],
    "MENU": ["menu", "formule"],
}


def is_dish(code: str | None) -> bool:
    return code in DISH_CATEGORIES


def guess_dish(*texts: str | None) -> str:
    """Rubrique la plus probable d'après les mots ; PLAT si rien ne ressort."""
    plain = " " + " ".join(_plain(t) for t in texts if t) + " "
    best, best_score = "PLAT", 0
    for code, words in DISH_KEYWORDS.items():
        score = sum(1 for w in words if re.search(rf"(?<![a-z]){re.escape(w)}s?(?![a-z])", plain))
        if score > best_score:
            best, best_score = code, score
    return best


def clean_allergens(value) -> str | None:
    """« gluten, lait » → « Gluten, Lait » (seulement les 14) ; « Aucun des 14 » seul, jamais avec un allergène."""
    items = value if isinstance(value, list) else re.split(r"[,;/\n]", str(value or ""))
    wanted = {_plain(x).strip() for x in items if str(x).strip()}
    found = [a for a in ALLERGENS if _plain(a) in wanted]
    if found:
        return ", ".join(found)
    return NO_ALLERGEN if _plain(NO_ALLERGEN) in wanted else None


NUMERIC_FIELDS = frozenset({"surface", "rooms", "bedrooms", "land_surface"})  # lot 79 : filtrés par la recherche

# Lot 79 — type de bien proposé par mots-clés (nom, description).
PROPERTY_KEYWORDS = {
    "APPARTEMENT": ["appartement", "appart", "studio", "duplex", "loft", "t1", "t2", "t3", "t4", "t5", "f1", "f2", "f3",
                    "f4", "f5", "penthouse"],
    "MAISON": ["maison", "villa", "pavillon", "longere", "mas", "chalet", "corps de ferme", "maison de ville"],
    "TERRAIN": ["terrain", "parcelle", "lot a batir", "terrain a batir"],
    "LOCAL": ["local", "bureau", "bureaux", "boutique", "commerce", "entrepot", "fonds de commerce", "murs commerciaux"],
    "PARKING": ["parking", "box", "garage", "place de stationnement"],
}

# Lot 78 — catégorie proposée par mots-clés (nom, type de produit Shopify, étiquettes). Le commerçant corrige.
KEYWORDS = {
    "FASHION": ["robe", "jupe", "pantalon", "jean", "chemise", "t-shirt", "tee-shirt", "tshirt", "pull", "sweat", "veste",
                "manteau", "blouson", "chaussure", "basket", "sneaker", "sandale", "escarpin", "botte", "sac", "pochette",
                "ceinture", "bijou", "collier", "bracelet", "boucle d'oreille", "bague", "montre", "casquette", "chapeau",
                "foulard", "echarpe", "wax", "boubou", "pagne", "kente", "dress", "shirt", "shoe", "shoes", "bag",
                "jewelry", "jewellery", "apparel", "clothing", "vetement", "lingerie", "maillot", "short", "legging"],
    "BEAUTY": ["creme", "serum", "shampoing", "shampooing", "apres-shampoing", "savon", "maquillage", "rouge a levres",
               "mascara", "fond de teint", "parfum", "perruque", "meche", "tissage", "lace", "wig", "frontal", "closure",
               "cheveux", "karite", "lotion", "soin", "gommage", "deodorant", "vernis", "beauty", "skincare", "hair",
               "cosmetique", "huile capillaire", "masque capillaire"],
    "ELECTRONICS": ["telephone", "smartphone", "iphone", "samsung", "tecno", "infinix", "xiaomi", "chargeur", "cable",
                    "ecouteur", "ecouteurs", "airpods", "casque audio", "montre connectee", "tablette", "ipad", "ordinateur",
                    "laptop", "pc portable", "enceinte", "powerbank", "batterie externe", "coque", "protection ecran",
                    "phone", "charger", "headphones", "electronics", "console", "manette"],
    "APPLIANCES": ["refrigerateur", "frigo", "congelateur", "lave-linge", "machine a laver", "lave-vaisselle", "micro-ondes",
                   "four", "climatiseur", "ventilateur", "mixeur", "blender", "cuisiniere", "plaque de cuisson", "aspirateur",
                   "fer a repasser", "bouilloire", "cafetiere", "friteuse", "robot", "appliance"],
    "HOME": ["canape", "table", "chaise", "lit", "matelas", "armoire", "etagere", "lampe", "luminaire", "rideau", "tapis",
             "coussin", "decoration", "deco", "vase", "cadre", "meuble", "drap", "couette", "vaisselle", "assiette",
             "bougie", "miroir", "furniture", "home"],
    "FOOD": ["riz", "farine", "epice", "epices", "sauce", "boisson", "jus", "bissap", "gingembre", "cafe", "the", "chocolat",
             "biscuit", "attieke", "manioc", "igname", "plantain", "poisson", "viande", "poulet", "vin", "biere", "eau",
             "conserve", "pates", "huile de palme", "huile alimentaire", "fonio", "gari", "food", "drink", "epicerie"],
}


def _plain(text: str | None) -> str:
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", text.lower())


def is_category(code: str | None, real_estate: bool = False) -> bool:
    return code in (PROPERTY_CATEGORIES if real_estate else CATEGORIES)


def is_property(code: str | None) -> bool:
    """Lot 79 — catégorie d'un bien immobilier (type de bien)."""
    return code in PROPERTY_CATEGORIES


def _category(code: str | None) -> dict:
    if code in PROPERTY_CATEGORIES:
        return PROPERTY_CATEGORIES[code]
    if code in DISH_CATEGORIES:  # lot 106
        return DISH_CATEGORIES[code]
    return CATEGORIES.get(code or GENERAL, CATEGORIES[GENERAL])


def label(code: str | None) -> str:
    return _category(code)["label"]


def guess_property_type(*texts: str | None) -> str:
    """Lot 79 — type de bien le plus probable d'après les mots ; AUTRE si rien ne ressort."""
    plain = " " + " ".join(_plain(t) for t in texts if t) + " "
    best, best_score = "AUTRE", 0
    for code, words in PROPERTY_KEYWORDS.items():
        score = sum(1 for w in words if re.search(rf"(?<![a-z0-9]){re.escape(w)}s?(?![a-z0-9])", plain))
        if score > best_score:
            best, best_score = code, score
    return best


def guess_category(*texts: str | None) -> str:
    """Catégorie la plus probable d'après les mots ; GENERAL si rien ne ressort."""
    plain = " " + " ".join(_plain(t) for t in texts if t) + " "
    best, best_score = GENERAL, 0
    for code, words in KEYWORDS.items():
        score = sum(1 for w in words if re.search(rf"(?<![a-z]){re.escape(w)}s?(?![a-z])", plain))
        if score > best_score:
            best, best_score = code, score
    return best


def fields_of(code: str | None) -> list[tuple[str, str, str]]:
    cat = _category(code)
    if code in DISH_CATEGORIES:  # lot 106 : un plat n'a ni marque ni garantie
        return cat["key"] + cat["optional"] + [("highlights", "Points forts", "Ex. la spécialité de la maison")]
    common = PROPERTY_COMMON_FIELDS if code in PROPERTY_CATEGORIES else COMMON_FIELDS
    return cat["key"] + cat["optional"] + common if code in PROPERTY_CATEGORIES else common + cat["key"] + cat["optional"]


def mandate_end(sheet: dict | None):
    """Lot 146 — date de fin du mandat (« 08/01/2027 », « 8/1/27 », « 2027-01-08 ») ; None si illisible."""
    from datetime import date

    text = str((sheet or {}).get("mandate_end") or "").strip()
    match = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})", text)
    try:
        if match:
            day, month, year = (int(x) for x in match.groups())
            return date(year + 2000 if year < 100 else year, month, day)
        match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
        return date(*(int(x) for x in match.groups())) if match else None
    except ValueError:
        return None


def to_number(value) -> float | None:
    """« 68 », « 68,5 m² », « 3 pièces » → nombre ; None si ce n'est pas un nombre positif."""
    match = re.search(r"\d+(?:[.,]\d+)?", str(value or "").replace("\u202f", "").replace(" ", ""))
    if not match:
        return None
    result = float(match.group(0).replace(",", "."))
    return result if result > 0 else None


def normalize_sheet(code: str | None, raw: dict | None) -> dict | None:
    """Garde seulement les champs connus de la catégorie (et communs), textes nettoyés et bornés."""
    if not raw:
        return None
    allowed = {key for key, _, _ in fields_of(code)}
    sheet = {}
    typed: dict = {}
    if code in PROPERTY_CATEGORIES:  # lot 154 : mentions d'annonce en champs typés (contrat 1.11)
        from app.services import property_ad

        typed = property_ad.clean_ad_fields(raw)
        allowed -= set(property_ad.AD_FIELDS)
    for key, value in raw.items():
        if key not in allowed or value is None:
            continue
        if key in DISH_MULTI and code in DISH_CATEGORIES:  # lot 106 : les 14 allergènes, rien d'autre
            allergens = clean_allergens(value)
            if allergens:
                sheet[key] = allergens
            continue
        if key in DISH_OPTIONS and code in DISH_CATEGORIES:
            match = next((o for o in DISH_OPTIONS[key] if _plain(o) == _plain(value)), None)
            if match:
                sheet[key] = match
            continue
        if key in FIELD_OPTIONS and code in PROPERTY_CATEGORIES:  # lot 79 : seulement une valeur de la liste
            match = next((o for o in FIELD_OPTIONS[key] if _plain(o) == _plain(value)), None)
            if match:
                sheet[key] = match
            continue
        if key in NUMERIC_FIELDS and code in PROPERTY_CATEGORIES:
            figure = to_number(value)
            if figure is not None:
                sheet[key] = int(figure) if figure.is_integer() else figure
            continue
        if key == "compare_at_price":
            try:
                number = round(float(str(value).replace(",", ".").replace(" ", "")), 2)
            except ValueError:
                continue
            if number > 0:
                sheet[key] = number
            continue
        text = str(value).strip()[:MAX_VALUE]
        if text:
            sheet[key] = text
    sheet.update(typed)
    return sheet or None


def completeness(product) -> int | None:
    """Taux de remplissage de la fiche (0-100) : photo, description et champs clés de la catégorie."""
    code = getattr(product, "bob_category", None)
    if not code:
        return None
    sheet = getattr(product, "sheet", None) or {}
    keys = [key for key, _, _ in _category(code)["key"]] or ["features"]
    checks = [bool(getattr(product, "image_url", None)), bool((getattr(product, "description", None) or "").strip())]
    for key in keys:
        filled = bool(sheet.get(key))
        if key in ("sizes", "colors") and getattr(product, "variants", None):
            filled = True  # Shopify : les variantes disent déjà les tailles et couleurs
        checks.append(filled)
    return round(100 * sum(checks) / len(checks))


def _variant_label(variant: dict) -> str:
    options = variant.get("options") or {}
    return " / ".join(str(v) for v in options.values() if v) or (variant.get("title") or "Unique")


def variants_for_ai(variants: list | None) -> dict | None:
    """Variantes disponibles et épuisées, telles que Shopify les donne (jamais devinées)."""
    if not variants:
        return None
    if len(variants) == 1 and not (variants[0].get("options") or {}):
        return None
    available = [_variant_label(v) for v in variants if (v.get("stock") or 0) > 0]
    sold_out = [_variant_label(v) for v in variants if (v.get("stock") or 0) <= 0]
    out = {"disponibles": available[:MAX_VARIANTS_FOR_AI]}
    if sold_out:
        out["épuisées"] = sold_out[:MAX_VARIANTS_FOR_AI]
    return out


def sheet_for_ai(product) -> dict | None:
    """Ce que Bob reçoit : la catégorie, les champs remplis avec leur libellé, les variantes."""
    code = getattr(product, "bob_category", None)
    sheet = getattr(product, "sheet", None) or {}
    variants = variants_for_ai(getattr(product, "variants", None))
    if not code and not sheet and not variants:
        return None
    out: dict = {"catégorie": label(code)}
    for key, name, _ in fields_of(code):
        if key in PRIVATE_FIELDS:
            continue
        if sheet.get(key) not in (None, ""):
            out[name] = sheet[key]
    if variants:
        out["variantes"] = variants
    return out


def _pack(items, real_estate: bool = False, restaurant: bool = False) -> list[dict]:
    out = []
    for k, lab, hint in items:
        field = {"key": k, "label": lab, "hint": hint}
        if restaurant and k in DISH_OPTIONS:
            field["options"] = DISH_OPTIONS[k]
        if restaurant and k in DISH_MULTI:
            field["multi"] = DISH_MULTI[k]
        if real_estate and k in FIELD_OPTIONS:
            field["options"] = FIELD_OPTIONS[k]
        if real_estate and k in NUMERIC_FIELDS:
            field["numeric"] = True
        out.append(field)
    return out


def definitions(real_estate: bool = False, restaurant: bool = False) -> list[dict]:
    """Pour le formulaire du tableau de bord (lot 79 : types de bien ; lot 106 : rubriques de la carte)."""
    source = DISH_CATEGORIES if restaurant else PROPERTY_CATEGORIES if real_estate else CATEGORIES
    return [{"code": code, "label": cat["label"], "key_fields": _pack(cat["key"], real_estate, restaurant),
             "optional_fields": _pack(cat["optional"], real_estate, restaurant), "questions": cat["questions"]}
            for code, cat in source.items()]


def common_definitions(real_estate: bool = False, restaurant: bool = False) -> list[dict]:
    if restaurant:
        return _pack([("highlights", "Points forts", "Ex. la spécialité de la maison")])
    return _pack(PROPERTY_COMMON_FIELDS if real_estate else COMMON_FIELDS, real_estate)


def questions_block(codes: set[str]) -> str:
    """Questions de qualification des catégories présentes dans le catalogue (pour les consignes de Bob)."""
    lines = []
    for code, cat in CATEGORIES.items():
        if code in codes:
            lines.append(f"- {cat['label']} : " + " / ".join(cat["questions"]))
    if not lines:
        return ""
    return ("\n\nQUESTIONS UTILES PAR CATÉGORIE (une seule à la fois, seulement si le client n'a pas déjà répondu)\n\n"
            + "\n".join(lines))


# --- Lot 78 B : saisie en masse (modèle Excel par catégorie, import, export), recherche dans les fiches -------------

BASE_COLUMNS = ["SKU", "NAME", "DESCRIPTION", "PRICE", "CURRENCY", "STOCK", "IMAGE_URL", "ACTIVE"]
CATEGORY_HEADER = "CATEGORIE_BOB"
_CATEGORY_HEADERS = {"categorie_bob", "categorie bob", "bob category", "bob_category"}


def field_columns(codes: list[str] | None = None) -> list[tuple[str, str]]:
    """(en-tête, clé) des champs de fiche des catégories données (toutes sinon), une colonne par clé, champs clés d'abord."""
    seen, out = set(), []
    chosen = [c for c in (codes or list(CATEGORIES)) if c in CATEGORIES]
    groups = [CATEGORIES[c]["key"] for c in chosen] + [CATEGORIES[c]["optional"] for c in chosen] + [COMMON_FIELDS]
    for group in groups:
        for key, label, _ in group:
            if key not in seen:
                seen.add(key)
                out.append((label, key))
    return out


def _header_keys() -> dict[str, str]:
    mapping = {}
    for code in CATEGORIES:
        for key, label, _ in fields_of(code):
            mapping.setdefault(_plain(label), key)
            mapping.setdefault(_plain(key), key)
    return mapping


def is_category_header(header: str) -> bool:
    return _plain(header).replace("é", "e") in _CATEGORY_HEADERS


def is_sheet_header(header: str) -> bool:
    return _plain(header) in _header_keys()


def category_from_value(value: str | None) -> str | None:
    """« FASHION » ou « Mode, chaussures et accessoires » → FASHION ; None si inconnu."""
    plain = _plain(value)
    if not plain:
        return None
    for code, cat in CATEGORIES.items():
        if plain in (_plain(code), _plain(cat["label"])):
            return code
    return None


def sheet_from_row(row: dict, code: str | None) -> tuple[dict | None, bool]:
    """(fiche lue dans les colonnes de la ligne, le fichier avait-il des colonnes de fiche)."""
    mapping = _header_keys()
    raw, found = {}, False
    for header, value in row.items():
        key = mapping.get(_plain(header))
        if key is None:
            continue
        found = True
        if str(value or "").strip():
            raw[key] = str(value).strip()
    return normalize_sheet(code, raw), found


def flatten(sheet: dict | None, variants: list | None = None) -> str | None:
    """Texte à plat des valeurs de la fiche et des variantes, pour la recherche (« coton », « Samsung », « 42 »)."""
    parts = [str(v) for k, v in (sheet or {}).items() if v not in (None, "") and k not in PRIVATE_FIELDS]
    for variant in variants or []:
        parts += [str(v) for v in (variant.get("options") or {}).values() if v]
    text = " | ".join(dict.fromkeys(p.strip() for p in parts if p.strip()))
    return text[:4000] or None


# --- Lot 86 : « en stock dans sa taille » — filtre de taille ou de pointure pour search_products -------------------

_LETTER_SIZES = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "3XL", "4XL", "5XL"]
_SIZE_KEYS = re.compile(r"(?i)taille|size|pointure|tour")
_RANGE = re.compile(r"(?i)\b([0-9]{1,3}|xxs|xs|s|m|l|xl|xxl|[345]xl)\s*(?:à|a|-|–|au)\s*([0-9]{1,3}|xxs|xs|s|m|l|xl|xxl|[345]xl)\b")


def _size_token(value) -> str:
    text = str(value or "").strip().upper().replace(",", ".")
    return {"2XL": "XXL", "XXXL": "3XL"}.get(text, text)


def _in_range(size: str, low: str, high: str) -> bool:
    low, high = _size_token(low), _size_token(high)
    try:
        return float(low) <= float(size) <= float(high)
    except ValueError:
        pass
    if size in _LETTER_SIZES and low in _LETTER_SIZES and high in _LETTER_SIZES:
        return _LETTER_SIZES.index(low) <= _LETTER_SIZES.index(size) <= _LETTER_SIZES.index(high)
    return False


def fits_size(product, size) -> bool | None:
    """True : disponible dans cette taille ; False : la fiche dit le contraire ; None : la fiche ne le dit pas."""
    wanted = _size_token(size)
    if not wanted:
        return None
    variants = [v for v in (getattr(product, "variants", None) or []) if isinstance(v, dict)]
    sized = [v for v in variants if any(_SIZE_KEYS.search(str(k)) for k in (v.get("options") or {}))]
    if sized:
        return any((v.get("stock") or 0) > 0 and any(_SIZE_KEYS.search(str(k)) and _size_token(val) == wanted
                                                     for k, val in (v.get("options") or {}).items()) for v in sized)
    text = str((getattr(product, "sheet", None) or {}).get("sizes") or "").strip()
    if not text:
        return None
    for low, high in _RANGE.findall(text):
        if _in_range(wanted, low, high):
            return True
    tokens = {_size_token(t) for t in re.split(r"[\s,;/]+|\bet\b", text) if t.strip()}
    return wanted in tokens
