"""
Lot 154 (contrat Bob ↔ Naomy 1.11) — les mentions d'une annonce immobilière, en champs typés.

Règle de Thérèse du 23/12 : un post sur un bien précis à vendre ou à louer est une annonce immobilière (prix, honoraires,
DPE, mention Géorisques, copropriété, identité de l'agence). Le prix ne passe jamais par l'IA : Naomy construit un bloc
de mentions par programme à partir de l'objet `annonce` ; une mention manque = pas de post (« Biens sans post »).

Les anciens champs en texte libre (« 5 % TTC à la charge de l'acquéreur », « entre 900 € et 1 300 € par an ») ne sont
JAMAIS lus pour l'annonce : ils servent seulement à PRÉREMPLIR le formulaire (`suggestions`), et l'agence confirme.
"""
import re
import unicodedata
from datetime import date
from types import SimpleNamespace

from app.services import product_sheets

# --- Champs typés de la fiche (clés de `sheet`) ------------------------------------------------------------------
CHOICES = {
    "fees_payer": ["Acquéreur", "Vendeur"],
    "charges_kind": ["Provision", "Forfait"],
    "condo_yn": ["Oui", "Non"],
    "condo_procedure_yn": ["Non", "Oui"],
    "rent_zone_yn": ["Oui", "Non"],
}
# clé : (libellé, aide, genre) ; genre : money (euros), decimal, int, year, choice, text
AD_FIELDS = {
    "commune": ("Commune du bien", "Ex. Lyon 4e, Villeurbanne, Rennes", "text"),
    "fees_pct": ("Honoraires (% TTC du prix hors honoraires)", "Ex. 4", "decimal"),
    "fees_payer": ("Honoraires à la charge de", "", "choice"),
    "price_excl_fees": ("Prix hors honoraires (€)", "", "money"),
    "charges_amount": ("Charges (€ par mois)", "", "money"),
    "charges_kind": ("Les charges sont", "Provision : régularisation annuelle", "choice"),
    "deposit_amount": ("Dépôt de garantie (€)", "", "money"),
    "tenant_fees": ("Honoraires du locataire (€ TTC)", "Visite, dossier, bail et état des lieux", "money"),
    "inventory_fees": ("dont état des lieux (€ TTC)", "", "money"),
    "rent_zone_yn": ("Le logement est dans la zone à loyer encadré", "Commune encadrée en partie seulement", "choice"),
    "rent_ref_m2": ("Loyer de référence majoré (€ / m² / mois)", "Lu sur l'arrêté préfectoral pour ce logement", "decimal"),
    "rent_complement": ("Complément de loyer (€ par mois)", "0 ou vide : aucun", "money"),
    "energy_min": ("Dépenses d'énergie : minimum (€ par an)", "", "money"),
    "energy_max": ("Dépenses d'énergie : maximum (€ par an)", "", "money"),
    "energy_year": ("Année de référence des prix de l'énergie", "L'année indiquée sur le DPE, ex. 2025", "year"),
    "condo_yn": ("Bien en copropriété", "", "choice"),
    "condo_lots": ("Copropriété : nombre de lots", "Ex. 24", "int"),
    "condo_charges_year": ("Copropriété : charges annuelles (€)", "", "money"),
    "condo_procedure_yn": ("Copropriété : procédure en cours", "", "choice"),
}
DPE_CLASSES = ["A", "B", "C", "D", "E", "F", "G", "DPE vierge", "Non soumis"]
HOUSING = {"APPARTEMENT", "MAISON"}
WITH_SURFACE = {"APPARTEMENT", "MAISON", "LOCAL"}
WITH_DPE = {"APPARTEMENT", "MAISON", "LOCAL"}
TYPES = {"APPARTEMENT": "APPARTEMENT", "MAISON": "MAISON", "TERRAIN": "TERRAIN", "LOCAL": "LOCAL", "PARKING": "PARKING",
         "AUTRE": "AUTRE"}

# --- Encadrement du niveau des loyers (loi Élan, art. 140) ---------------------------------------------------------
# 68 communes de 9 territoires (décrets et arrêtés en vigueur au 23/12/2026 ; dispositif prolongé jusqu'en novembre
# 2028). Liste à faire relire par le juriste et à mettre à jour à chaque nouveau décret.
RENT_CONTROL_FULL = {
    "paris", "lille", "hellemmes", "lomme",
    "aubervilliers", "epinay-sur-seine", "la courneuve", "l'ile-saint-denis", "saint-denis", "saint-ouen-sur-seine",
    "stains", "villetaneuse",
    "bagnolet", "bobigny", "bondy", "les lilas", "montreuil", "noisy-le-sec", "pantin", "le pre-saint-gervais",
    "romainville",
    "lyon", "villeurbanne", "bordeaux", "montpellier",
    "bresson", "claix", "domene", "eybens", "gieres", "le fontanil-cornillon", "meylan", "murianette", "poisat",
    "la tronche", "seyssins", "varces-allieres-et-risset", "venon",
    "ahetze", "anglet", "arbonne", "arcangues", "ascain", "bassussarry", "bayonne", "biarritz", "bidart", "biriatou",
    "boucau", "ciboure", "guethary", "hendaye", "jatxou", "lahonce", "larressore", "mouguerre", "saint-jean-de-luz",
    "saint-pierre-d'irube", "urcuit", "urrugne", "ustaritz", "villefranque",
}
RENT_CONTROL_PARTIAL = {"echirolles", "fontaine", "grenoble", "le pont-de-claix", "saint-egreve", "saint-martin-d'heres",
                        "sassenage", "seyssinet-pariset"}
GEORISQUES = ("Les informations sur les risques auxquels ce bien est exposé sont disponibles sur le site Géorisques : "
              "www.georisques.gouv.fr")


def _plain(text) -> str:
    text = unicodedata.normalize("NFKD", str(text or "").replace("’", "'")).encode("ascii", "ignore").decode().lower()
    return " ".join(text.split())


def commune_of(text) -> tuple[str | None, str | None]:
    """« Lyon 4e », « Lyon 4ème », « 69004 Lyon » → (« Lyon », « Lyon 4e ») ; « Villeurbanne » → (« Villeurbanne », None)."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return None, None
    from app.services.immo100_sirene import all_zones

    plain = _plain(raw)
    for zone in all_zones().values():
        label = zone["label"]
        if _plain(label) == plain or zone.get("postal_code") and zone["postal_code"] in plain:
            return label.split(" ")[0], label
    match = re.fullmatch(r"lyon\s*(\d)\s*(?:e|er|eme|ieme)?", plain)
    if match and match.group(1) != "0":
        n = int(match.group(1))
        return "Lyon", "Lyon 1er" if n == 1 else f"Lyon {n}e"
    name = re.sub(r"^\d{5}\s+|\s+\d{5}$", "", raw).strip()
    return (name[:1].upper() + name[1:]) if name else None, None


def rent_control(commune: str | None) -> str:
    """« FULL » (toute la commune), « PARTIAL » (une partie : l'agence précise), « NONE »."""
    key = _plain(commune).replace(" - ", "-")
    if key in RENT_CONTROL_FULL:
        return "FULL"
    return "PARTIAL" if key in RENT_CONTROL_PARTIAL else "NONE"


# --- Lecture des valeurs saisies (jamais de devinette) -------------------------------------------------------------

def _number(value, integer: bool = False):
    text = str(value if value is not None else "").replace("\u202f", "").replace("\xa0", "").replace(" ", "")
    text = text.replace("€", "").replace(",", ".")
    if not re.fullmatch(r"\d+(\.\d+)?", text):
        return None
    number = float(text)
    if integer:
        return int(number) if number.is_integer() else None
    return number


def money(value, currency: str = "EUR") -> dict | None:
    number = _number(value)
    if number is None:
        return None
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return {"montant": text, "devise": currency}


def _choice(sheet, key) -> str | None:
    value = sheet.get(key)
    return next((o for o in CHOICES[key] if _plain(o) == _plain(value)), None)


def clean_ad_fields(raw: dict) -> dict:
    """Pour normalize_sheet : chaque champ typé gardé seulement s'il est lisible (sinon retiré, jamais deviné)."""
    out = {}
    for key, (_label, _hint, kind) in AD_FIELDS.items():
        value = raw.get(key)
        if value in (None, ""):
            continue
        if kind == "choice":
            match = _choice(raw, key)
            if match:
                out[key] = match
        elif kind == "text":
            text = " ".join(str(value).split())[:80]
            if text:
                out[key] = text
        elif kind == "int":
            number = _number(value, integer=True)
            if number and number < 100_000:
                out[key] = number
        elif kind == "year":
            year = _number(value, integer=True)
            if year and 2000 <= year <= 2100:
                out[key] = year
        else:
            number = _number(value)
            if number is not None and number < 100_000_000:
                out[key] = int(number) if number.is_integer() else round(number, 2)
    return out


def _is(sheet, key, value) -> bool:
    return _plain(sheet.get(key)) == _plain(value)


# Lot 166 — loi Climat et résilience : un logement trop énergivore est non décent et ne peut plus être loué
# (nouveau bail, renouvellement ou reconduction) : classe G depuis 2025, F à partir de 2028, E à partir de 2034.
RENTAL_BAN = {"G": date(2025, 1, 1), "F": date(2028, 1, 1), "E": date(2034, 1, 1)}


def rental_warning(product, today: date | None = None) -> dict | None:
    """Logement à louer classé E, F ou G : {"texte", "bloquant"} ; None sinon. Bloquant = la date est passée."""
    if getattr(product, "bob_category", None) not in HOUSING:
        return None
    sheet = getattr(product, "sheet", None) or {}
    if not _is(sheet, "transaction", "Location"):
        return None
    grade = (sheet.get("dpe") or "").strip().upper()
    start = RENTAL_BAN.get(grade)
    if start is None:
        return None
    today = today or date.today()
    if today >= start:
        return {"texte": f"Logement classé {grade} : il ne peut plus être loué depuis le {_day(start)} "
                         "(logement non décent).", "bloquant": True}
    if (start - today).days > 4 * 366:
        return None
    return {"texte": f"Classé {grade} : ce logement ne pourra plus être loué à partir du {_day(start)}.", "bloquant": False}


def rental_banned(product, today: date | None = None) -> bool:
    warning = rental_warning(product, today)
    return bool(warning and warning["bloquant"])


def _day(d: date) -> str:
    months = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
              "novembre", "décembre")
    return f"{'1er' if d.day == 1 else d.day} {months[d.month - 1]} {d.year}"


def build(product, currency: str | None = None) -> dict | None:
    """L'objet `annonce` du contrat 1.11 pour un bien immobilier (None pour tout autre produit)."""
    code = getattr(product, "bob_category", None)
    if code not in product_sheets.PROPERTY_CATEGORIES:
        return None
    sheet = getattr(product, "sheet", None) or {}
    cur = currency or getattr(product, "currency", None) or "EUR"
    missing: list[str] = []

    def need(ok, label):
        if not ok:
            missing.append(label)

    transaction = "VENTE" if _is(sheet, "transaction", "Vente") else "LOCATION" if _is(sheet, "transaction", "Location") else None
    need(transaction, "Vente ou location")
    commune, zone = commune_of(sheet.get("commune"))
    need(commune, "Commune du bien")
    surface = product_sheets.to_number(sheet.get("surface"))
    if code in WITH_SURFACE:
        need(surface, "Surface")
    rooms = product_sheets.to_number(sheet.get("rooms"))
    price = money(getattr(product, "price", None), cur) if (getattr(product, "price", None) or 0) > 0 else None
    need(price, "Prix" if transaction != "LOCATION" else "Loyer charges comprises")

    sale = rent = None
    if transaction == "VENTE":
        payer = _choice(sheet, "fees_payer")
        need(payer, "Honoraires : à la charge de l'acquéreur ou du vendeur")
        pct = sheet.get("fees_pct")
        excl = sheet.get("price_excl_fees")
        if payer == "Acquéreur":
            need(_number(pct) is not None, "Pourcentage des honoraires")
            need(_number(excl) is not None, "Prix hors honoraires")
            if price and _number(pct) is not None and _number(excl):
                expected = _number(excl) * (1 + _number(pct) / 100)
                need(abs(expected - _number(product.price)) <= max(2.0, 0.001 * _number(product.price)),
                     "Prix hors honoraires et pourcentage à vérifier (ils ne redonnent pas le prix affiché)")
        elif payer == "Vendeur":
            excl = excl if _number(excl) is not None else getattr(product, "price", None)
        sale = {"prix_honoraires_inclus": price, "prix_hors_honoraires": money(excl, cur),
                "honoraires_pourcentage": (f"{_number(pct):g}".replace(".", ",") if _number(pct) is not None else None),
                "honoraires_a_charge": {"Acquéreur": "ACQUEREUR", "Vendeur": "VENDEUR"}.get(payer)}
    elif transaction == "LOCATION":
        kind = _choice(sheet, "charges_kind")
        furnished = sheet.get("furnished")
        if code in HOUSING:
            need(furnished in ("Meublé", "Vide"), "Meublé ou vide")
        need(_number(sheet.get("charges_amount")) is not None, "Charges")
        need(kind, "Charges : provision ou forfait")
        need(_number(sheet.get("deposit_amount")) is not None, "Dépôt de garantie")
        need(_number(sheet.get("tenant_fees")) is not None, "Honoraires du locataire")
        need(_number(sheet.get("inventory_fees")) is not None, "Honoraires d'état des lieux")
        control = rent_control(commune) if code in HOUSING else "NONE"
        controlled = control == "FULL" or (control == "PARTIAL" and _choice(sheet, "rent_zone_yn") == "Oui")
        if control == "PARTIAL":
            need(_choice(sheet, "rent_zone_yn"), "Zone à loyer encadré : oui ou non")
        frame = None
        if controlled:
            ref = _number(sheet.get("rent_ref_m2"))
            need(ref is not None, "Loyer de référence majoré")
            complement = _number(sheet.get("rent_complement"))
            base = _number(getattr(product, "price", None))
            charges = _number(sheet.get("charges_amount"))
            if ref is not None and surface and base is not None and charges is not None and not complement:
                # loyer de base (hors charges) au-dessus du loyer de référence majoré sans complément : illégal
                need(base - charges <= ref * surface + 0.5,
                     "Loyer hors charges au-dessus du loyer de référence majoré : corrigez le loyer ou indiquez le complément de loyer")
            frame = {"loyer_reference_majore_m2": money(ref, cur) if ref is not None else None,
                     "loyer_reference_majore": money(round(ref * surface, 2), cur) if ref is not None and surface else None,
                     "complement_loyer": money(complement, cur) if complement else None}
        rent = {"loyer_charges_comprises": price, "charges": money(sheet.get("charges_amount"), cur),
                "charges_nature": (kind or "").upper() or None, "depot_garantie": money(sheet.get("deposit_amount"), cur),
                "honoraires_locataire": money(sheet.get("tenant_fees"), cur),
                "honoraires_etat_des_lieux": money(sheet.get("inventory_fees"), cur),
                "meuble": furnished == "Meublé" if furnished in ("Meublé", "Vide") else None, "encadrement": frame}

    dpe = None
    if code in WITH_DPE:
        energy = sheet.get("dpe")
        energy_code = {"DPE vierge": "VIERGE", "Non soumis": "NON_SOUMIS"}.get(energy, energy)
        need(energy_code in ("A", "B", "C", "D", "E", "F", "G", "VIERGE", "NON_SOUMIS"), "Classe énergie (DPE)")
        graded = energy_code in ("A", "B", "C", "D", "E", "F", "G")
        climate = sheet.get("ges") if sheet.get("ges") in ("A", "B", "C", "D", "E", "F", "G") else None
        if graded:
            need(climate, "Classe climat (GES)")
            need(_number(sheet.get("energy_min")) is not None and _number(sheet.get("energy_max")) is not None,
                 "Dépenses d'énergie (minimum et maximum)")
            need(sheet.get("energy_year"), "Année de référence des prix de l'énergie")
        dpe = {"classe_energie": energy_code if energy_code in ("A", "B", "C", "D", "E", "F", "G", "VIERGE", "NON_SOUMIS") else None,
               "classe_climat": climate if graded else None,
               "depenses_min": money(sheet.get("energy_min"), cur) if graded else None,
               "depenses_max": money(sheet.get("energy_max"), cur) if graded else None,
               "annee_reference": sheet.get("energy_year") if graded else None}

    warning = rental_warning(product)
    if warning and warning["bloquant"]:
        missing.append(warning["texte"])  # lot 166 : Naomy ne publie pas un logement qui ne peut plus être loué

    condo = None
    if transaction == "VENTE" and code in HOUSING:
        answer = _choice(sheet, "condo_yn")
        if code == "APPARTEMENT":
            need(answer, "Bien en copropriété : oui ou non")
        if answer == "Oui":
            lots = _number(sheet.get("condo_lots"), integer=True)
            need(lots, "Copropriété : nombre de lots")
            need(_number(sheet.get("condo_charges_year")) is not None, "Copropriété : charges annuelles")
            need(_choice(sheet, "condo_procedure_yn"), "Copropriété : procédure en cours, oui ou non")
            condo = {"lots": lots, "charges_annuelles": money(sheet.get("condo_charges_year"), cur),
                     "procedure_en_cours": {"Oui": True, "Non": False}.get(_choice(sheet, "condo_procedure_yn"))}

    return {"transaction": transaction, "type_bien": TYPES[code], "ville_libelle": commune, "zone_libelle": zone,
            "surface_m2": (int(surface) if surface and float(surface).is_integer() else surface),
            "pieces": int(rooms) if rooms and float(rooms).is_integer() else None,
            "vente": sale, "location": rent, "dpe": dpe, "copropriete": condo,
            "complete": not missing, "manquants": missing}


def is_complete(product) -> bool:
    ad = build(product)
    return bool(ad and ad["complete"])


# --- Aperçu du bloc de mentions (tableau de bord) ------------------------------------------------------------------

def _eur(m: dict | None) -> str:
    if not m:
        return "…"
    value = float(m["montant"])
    text = f"{value:,.2f}".replace(",", "\u202f").replace(".", ",")
    text = text[:-3] if text.endswith(",00") else text
    return f"{text} €"


def preview(ad: dict | None, agency_line: str | None) -> list[str]:
    """Le bloc de mentions tel que Naomy le construit : aperçu pour l'agence (Naomy garde sa propre mise en forme)."""
    if not ad:
        return []
    lines = []
    if ad["vente"]:
        v = ad["vente"]
        fees = {"ACQUEREUR": f"Honoraires : {v['honoraires_pourcentage'] or '…'} % TTC du prix hors honoraires, à la charge de "
                             "l'acquéreur.", "VENDEUR": "Honoraires à la charge du vendeur."}.get(v["honoraires_a_charge"],
                                                                                                  "Honoraires : …")
        lines.append(f"{_eur(v['prix_honoraires_inclus'])} honoraires inclus, soit {_eur(v['prix_hors_honoraires'])} hors "
                     f"honoraires. {fees}")
    if ad["location"]:
        r = ad["location"]
        nature = {"PROVISION": "de provision sur charges (régularisation annuelle)", "FORFAIT": "de charges forfaitaires"}
        lines.append(f"Loyer {_eur(r['loyer_charges_comprises'])} charges comprises par mois, dont {_eur(r['charges'])} "
                     f"{nature.get(r['charges_nature'], 'de charges')}." + (" Location meublée." if r["meuble"] else ""))
        lines.append(f"Dépôt de garantie : {_eur(r['depot_garantie'])}. Honoraires à la charge du locataire : "
                     f"{_eur(r['honoraires_locataire'])} TTC, dont {_eur(r['honoraires_etat_des_lieux'])} TTC pour l'état des lieux.")
        if r["encadrement"]:
            f = r["encadrement"]
            lines.append(f"Zone à loyer encadré : loyer de référence majoré {_eur(f['loyer_reference_majore_m2'])}/m², soit "
                         f"{_eur(f['loyer_reference_majore'])} par mois. "
                         + (f"Complément de loyer : {_eur(f['complement_loyer'])}." if f["complement_loyer"] else "Pas de complément de loyer."))
    if ad["dpe"]:
        d = ad["dpe"]
        if d["classe_energie"] in ("VIERGE", "NON_SOUMIS"):
            lines.append("DPE vierge." if d["classe_energie"] == "VIERGE" else "Bien non soumis au DPE.")
        else:
            lines.append(f"DPE : classe {d['classe_energie'] or '…'} · GES : classe {d['classe_climat'] or '…'}. Dépenses annuelles "
                         f"d'énergie estimées pour un usage standard : entre {_eur(d['depenses_min'])} et "
                         f"{_eur(d['depenses_max'])} (prix de l'énergie de {d['annee_reference'] or '…'}).")
    if ad["copropriete"]:
        c = ad["copropriete"]
        proc = {True: "procédure en cours", False: "aucune procédure en cours"}.get(c["procedure_en_cours"], "procédure : …")
        lines.append(f"Copropriété de {c['lots'] or '…'} lots · charges annuelles {_eur(c['charges_annuelles'])} · {proc}.")
    if ad["transaction"] in ("VENTE", "LOCATION"):
        lines.append(GEORISQUES)
    if agency_line:
        lines.append(agency_line)
    return lines


# --- Préremplissage depuis les anciens textes (proposé, jamais enregistré sans l'agence) -----------------------------

_AMOUNT = r"(\d[\d\s\u202f\xa0.]*(?:,\d+)?)\s*€"


def _amount(text) -> float | None:
    match = re.search(_AMOUNT, str(text or ""))
    if not match:
        return None
    return _number(match.group(1).replace(".", "").replace(" ", ""))


def suggestions(product) -> dict:
    """Valeurs proposées pour les champs typés VIDES, lues seulement quand la lecture est sûre."""
    code = getattr(product, "bob_category", None)
    if code not in product_sheets.PROPERTY_CATEGORIES:
        return {}
    sheet = getattr(product, "sheet", None) or {}
    out: dict = {}

    def offer(key, value):
        if value is not None and sheet.get(key) in (None, ""):
            out[key] = value

    commune, zone = commune_of(sheet.get("city"))
    if zone:
        offer("commune", zone)
    elif commune and len(commune.split()) <= 4:
        offer("commune", commune)
    fees = _plain(sheet.get("fees"))
    sale = _is(sheet, "transaction", "Vente")
    rent = _is(sheet, "transaction", "Location")
    if sale:
        pct = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*%\s*(?:ttc)?\s*(?:a la charge (?:de l'|du |de la )?(acquereur|vendeur))?", fees)
        if pct:
            value = _number(pct.group(1))
            payer = {"acquereur": "Acquéreur", "vendeur": "Vendeur"}.get(pct.group(2))
            offer("fees_pct", int(value) if value.is_integer() else value)
            offer("fees_payer", payer)
            if payer == "Acquéreur" and (getattr(product, "price", None) or 0) > 0:
                offer("price_excl_fees", round(float(product.price) / (1 + value / 100)))
        lots = _number(sheet.get("condo_lots"), integer=True)
        if lots:
            offer("condo_yn", "Oui")
        if _plain(sheet.get("condo_procedure")) in ("aucune", "non", "aucune procedure", "pas de procedure"):
            offer("condo_procedure_yn", "Non")
    if rent:
        offer("charges_amount", _amount(sheet.get("charges")))
        offer("deposit_amount", _amount(sheet.get("deposit")))
        ref = re.search(r"(\d+(?:[.,]\d+)?)\s*€\s*/\s*m", str(sheet.get("rent_reference") or ""))
        if ref:
            offer("rent_ref_m2", _number(ref.group(1)))
    energy = re.search(r"entre\s+" + _AMOUNT + r"\s+et\s+" + _AMOUNT, str(sheet.get("energy_cost") or ""), re.I)
    if energy:
        offer("energy_min", _amount(energy.group(1) + " €"))
        offer("energy_max", _amount(energy.group(2) + " €"))
    return {k: (int(v) if isinstance(v, float) and v.is_integer() else v) for k, v in out.items()}


def ad_definitions() -> list[dict]:
    """Pour le formulaire du tableau de bord : les champs typés, leurs listes et ce qu'ils concernent."""
    return [{"key": k, "label": lab, "hint": hint, "kind": kind, "options": CHOICES.get(k)}
            for k, (lab, hint, kind) in AD_FIELDS.items()]


def rent_control_lists() -> dict:
    return {"full": sorted(RENT_CONTROL_FULL), "partial": sorted(RENT_CONTROL_PARTIAL)}


def old_view(product, sheet: dict | None, price=None):
    """Copie légère d'un produit avec une autre fiche / un autre prix (pour comparer avant / après)."""
    return SimpleNamespace(bob_category=product.bob_category, sheet=sheet or {}, currency=product.currency,
                           price=product.price if price is None else price, stock_quantity=product.stock_quantity)


# --- Identité de l'agence (ligne au bas de chaque annonce ; GET /boutique.immo100, contrat 1.11) -------------------

async def agency_identity(db, tenant) -> dict:
    """Raison sociale et SIREN du registre Sirene (fiche Immo100), carte T et garant du profil de l'agence."""
    from app.services import immo100

    agency = await immo100.of_tenant(db, tenant.id)
    profile = getattr(tenant, "real_estate_profile", None) or {}
    identity = {"raison_sociale": agency.name if agency else None,
                "siren": agency.siren if agency and re.fullmatch(r"\d{9}", agency.siren or "") else None,
                "carte_professionnelle": profile.get("card") or None,
                "garant": profile.get("guarantor") or None}
    labels = {"raison_sociale": "Raison sociale (fiche Immo100)", "siren": "SIREN (fiche Immo100)",
              "carte_professionnelle": "Numéro de carte professionnelle", "garant": "Garant financier"}
    identity["manquants"] = [labels[k] for k in labels if not identity[k]]
    identity["complete"] = not identity["manquants"]
    siren = identity["siren"]
    parts = [identity["raison_sociale"] or tenant.name,
             f"SIREN {siren[:3]} {siren[3:6]} {siren[6:]}" if siren else None,
             f"carte professionnelle {identity['carte_professionnelle']}" if identity["carte_professionnelle"] else None,
             f"garantie : {identity['garant']}" if identity["garant"] else None]
    identity["ligne"] = " · ".join(p for p in parts if p)
    return identity
