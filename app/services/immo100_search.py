"""
Lot 144 (21/12, validé par Thérèse) — Immo100, « Que cherchez-vous ? » : le visiteur écrit son projet en langage
courant ; il est traduit en critères (projet, type de bien, quartier, budget, pièces, surface, options) affichés en
pastilles que le visiteur corrige. L'IA sert SEULEMENT à comprendre la phrase (Mistral, JSON, critères vérifiés un à
un) : elle ne répond jamais elle-même et n'invente aucun bien ; une lecture par règles prend le relais sans IA.
Les biens montrés sont uniquement ceux, disponibles, des agences vérifiées.
"""
import hashlib
import json
import logging
import re
import time
from urllib.parse import urlencode

from sqlalchemy import select

from app.core.config import get_settings
from app.models.immo100 import DirectoryAgency
from app.services import immo100
from app.services.immo100_sirene import CITIES, all_zones, plain

logger = logging.getLogger(__name__)

PROJECTS = {"ACHAT": "Acheter", "LOCATION": "Louer"}
TYPES = {"APPARTEMENT": "Appartement", "MAISON": "Maison", "TERRAIN": "Terrain", "LOCAL": "Local", "PARKING": "Parking"}
OPTIONS = {"balcon": "Balcon ou terrasse", "jardin": "Jardin", "parking": "Parking ou garage", "ascenseur": "Ascenseur",
           "meuble": "Meublé"}
OPTION_WORDS = {"balcon": ("balcon", "terrasse", "loggia"), "jardin": ("jardin",), "parking": ("parking", "garage", "box"),
                "ascenseur": ("ascenseur",), "meuble": ("meuble",)}
MAX_TEXT = 300
MAX_RESULTS = 24
_CACHE: dict[str, tuple[float, dict]] = {}
CACHE_TTL = 3600


def _w(text: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9€]+", " ", plain(text or "")).split())


# --- Lecture de la phrase --------------------------------------------------------------------------------------------

def _number(raw: str, unit: str | None) -> int | None:
    digits = re.sub(r"[\s\u202f\u00a0.]", "", raw).replace(",", ".")
    try:
        value = float(digits)
    except ValueError:
        return None
    unit = (unit or "").lower()
    if unit in ("k", "k€", "ke", "mille"):
        value *= 1000
    elif unit in ("m", "m€", "million", "millions"):
        value *= 1_000_000
    return int(value)


def parse_rules(text: str, projet: str | None = None) -> dict:
    """Lecture simple, sans IA : quartier, type, pièces (« T3 », « 3 pièces »), surface, budget, options."""
    raw = (text or "")[:MAX_TEXT]
    w = _w(raw)
    out: dict = {"projet": projet if projet in PROJECTS else None}
    if re.search(r"\b(louer|location|loyer|locataire)\b", w):
        out["projet"] = out["projet"] or "LOCATION"
    elif re.search(r"\b(acheter|achat|acquerir)\b", w):
        out["projet"] = out["projet"] or "ACHAT"
    if re.search(r"\b(maison|villa|pavillon)\b", w):
        out["type"] = "MAISON"
    elif re.search(r"\b(appartement|appart|studio|duplex|loft|t[1-9]|f[1-9])\b", w):
        out["type"] = "APPARTEMENT"
    elif re.search(r"\b(terrain)\b", w):
        out["type"] = "TERRAIN"
    elif re.search(r"\b(parking|garage|box)\b", w) and not re.search(r"\bavec\b", w):
        out["type"] = "PARKING"
    rooms = re.search(r"\b[tf]([1-9])\b", w) or re.search(r"\b([1-9])\s*(?:pieces?|p)\b", w)
    if rooms:
        out["pieces"] = int(rooms.group(1))
    elif re.search(r"\bstudio\b", w):
        out["pieces"] = 1
    surface = re.search(r"(\d{2,4})\s*(?:m2|m²|m\b|metres? carres?)", raw.lower().replace(" ", " "))
    if surface:
        out["surface"] = int(surface.group(1))
    money = re.sub(r"\b(?:lyon|paris)\s*[1-9]\s*(?:e|er|eme|ème)?\b|\b\d{5}\b", " ", raw.lower())  # « Lyon 7 », codes postaux
    budget = re.search(r"(\d{1,3}(?:[ \u202f\u00a0.]\d{3})+|\d+(?:[.,]\d+)?)\s*(k€|k|ke|m€|millions?|mille|€|euros?)", money)
    if budget:
        value = _number(budget.group(1), budget.group(2) if budget.group(2) not in ("€", "euro", "euros") else None)
        if value and 100 <= value <= 20_000_000 and not (surface and value == out.get("surface")):
            out["budget"] = value
    zone = immo100.resolve_place(raw)
    if not zone:
        for city, conf in CITIES.items():
            if re.search(rf"\b{_w(conf['label'])}\b", w):
                zone = city
    if zone:
        out["zone"] = zone
    opts = [key for key, words in OPTION_WORDS.items() if any(re.search(rf"\b{x}s?\b", w) for x in words)
            and not (key == "parking" and out.get("type") == "PARKING")]
    if opts:
        out["options"] = opts
    return clean(out)


AI_PROMPT = """Tu lis la recherche immobilière d'un particulier (Lyon ou Rennes) et tu réponds UNIQUEMENT par un objet JSON :
{"projet": "ACHAT" | "LOCATION" | null, "type": "APPARTEMENT" | "MAISON" | "TERRAIN" | "LOCAL" | "PARKING" | null,
 "lieu": "quartier, arrondissement ou ville tels qu'écrits, sinon null", "budget": nombre en euros ou null,
 "pieces": nombre de pièces minimum ou null (un T3 = 3), "surface": surface minimum en m² ou null,
 "options": liste parmi ["balcon", "jardin", "parking", "ascenseur", "meuble"]}
N'invente rien : un critère absent de la phrase vaut null."""


async def parse_ai(text: str) -> dict | None:
    settings = get_settings()
    if settings.llm_provider != "mistral" or not settings.mistral_api_key:
        return None
    try:
        from mistralai.client.sdk import Mistral

        response = await Mistral(api_key=settings.mistral_api_key).chat.complete_async(
            model=settings.mistral_classifier_model, messages=[{"role": "system", "content": AI_PROMPT},
                                                               {"role": "user", "content": text[:MAX_TEXT]}],
            response_format={"type": "json_object"}, temperature=0, max_tokens=200)
        content = response.choices[0].message.content
        if isinstance(content, list):
            content = "".join(getattr(chunk, "text", "") for chunk in content)
        raw = json.loads(content or "{}")
        return raw if isinstance(raw, dict) else None
    except Exception as exc:  # noqa: BLE001
        from app.services import watchdog

        watchdog.note_ai_failure(exc)
        logger.warning("Immo100 : recherche lue sans IA (%s)", type(exc).__name__)
        return None


def _int(value, low: int, high: int) -> int | None:
    try:
        number = int(float(str(value).replace(" ", "").replace(",", ".")))
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def clean(c: dict) -> dict:
    """Seules des valeurs connues et plausibles passent ; le reste est ignoré."""
    out = {}
    if c.get("projet") in PROJECTS:
        out["projet"] = c["projet"]
    if c.get("type") in TYPES:
        out["type"] = c["type"]
    zone = c.get("zone")
    if zone in all_zones() or zone in CITIES:
        out["zone"] = zone
    for key, low, high in (("budget", 100, 20_000_000), ("pieces", 1, 9), ("surface", 5, 2000)):
        value = _int(c.get(key), low, high)
        if value is not None:
            out[key] = value
    opts = [o for o in (c.get("options") or []) if o in OPTIONS]
    if opts:
        out["options"] = list(dict.fromkeys(opts))
    return out


async def understand(text: str, projet: str | None = None, ai=None) -> dict:
    """Règles d'abord ; l'IA complète ce que les règles n'ont pas trouvé (jamais l'inverse : les règles sont sûres)."""
    text = " ".join((text or "").split())[:MAX_TEXT]
    rules = parse_rules(text, projet)
    if not text:
        return rules
    key = hashlib.sha256(f"{projet}|{text}".encode()).hexdigest()
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_TTL:
        return hit[1]
    raw = await (ai or parse_ai)(text)
    merged = dict(rules)
    if raw:
        extra = {k: raw.get(k) for k in ("projet", "type", "budget", "pieces", "surface", "options")}
        if raw.get("lieu"):
            extra["zone"] = immo100.resolve_place(str(raw["lieu"])[:80]) or next(
                (c for c, conf in CITIES.items() if _w(conf["label"]) in _w(str(raw["lieu"]))), None)
        for key2, value in clean(extra).items():
            merged.setdefault(key2, value)
        if projet in PROJECTS:
            merged["projet"] = projet
    merged = clean(merged)
    if len(_CACHE) > 2000:
        _CACHE.clear()
    _CACHE[key] = (time.monotonic(), merged)
    return merged


# --- Critères ↔ adresse de la page -----------------------------------------------------------------------------------

def from_query(params) -> dict:
    c = {k: params.get(k) for k in ("projet", "type", "zone", "budget", "pieces", "surface")}
    c["options"] = [o for o in (params.get("options") or "").split(",") if o]
    return clean(c)


def to_query(c: dict, q: str | None = None) -> str:
    pairs = [(k, c[k]) for k in ("projet", "type", "zone", "budget", "pieces", "surface") if c.get(k)]
    if c.get("options"):
        pairs.append(("options", ",".join(c["options"])))
    if q:
        pairs.append(("q", q[:MAX_TEXT]))
    return urlencode(pairs)


def zone_label(slug: str | None) -> str | None:
    if not slug:
        return None
    if slug in CITIES:
        return CITIES[slug]["label"]
    return all_zones().get(slug, {}).get("label")


def chips(c: dict) -> list[tuple[str, str, str]]:
    """(clé, libellé, valeur) de chaque critère compris, pour les pastilles."""
    out = []
    if c.get("projet"):
        out.append(("projet", PROJECTS[c["projet"]], c["projet"]))
    if c.get("type"):
        out.append(("type", TYPES[c["type"]], c["type"]))
    if c.get("pieces"):
        out.append(("pieces", f"{c['pieces']} pièce{'s' if c['pieces'] > 1 else ''} et plus" if c["pieces"] > 1 else "Studio et plus", str(c["pieces"])))
    if c.get("zone"):
        out.append(("zone", zone_label(c["zone"]), c["zone"]))
    if c.get("budget"):
        out.append(("budget", f"{immo100.euros(c['budget'])}{' / mois' if c.get('projet') == 'LOCATION' else ''} max", str(c["budget"])))
    if c.get("surface"):
        out.append(("surface", f"{c['surface']} m² et plus", str(c["surface"])))
    for o in c.get("options") or []:
        out.append(("options", OPTIONS[o], o))
    return out


def without(c: dict, key: str, value: str) -> dict:
    d = {k: (list(v) if isinstance(v, list) else v) for k, v in c.items()}
    if key == "options":
        d["options"] = [o for o in d.get("options", []) if o != value]
    else:
        d.pop(key, None)
    return d


# --- Les biens ----------------------------------------------------------------------------------------------------

def _num(value) -> float | None:
    m = re.search(r"\d+(?:[.,]\d+)?", str(value or "").replace(" ", ""))
    return float(m.group(0).replace(",", ".")) if m else None


def listing_zone(product, agency: DirectoryAgency) -> str | None:
    sheet = product.sheet or {}
    for text in (sheet.get("district"), sheet.get("city")):
        zone = immo100.resolve_place(str(text)[:80]) if text else None
        if zone and zone in all_zones():
            return zone
    return agency.zone


def matches(product, agency: DirectoryAgency, c: dict) -> bool:
    sheet = product.sheet or {}
    rent = plain(str(sheet.get("transaction") or "")).startswith("loc")
    if c.get("projet") == "LOCATION" and not rent:
        return False
    if c.get("projet") == "ACHAT" and rent:
        return False
    if c.get("type") and product.bob_category != c["type"]:
        return False
    zone = c.get("zone")
    if zone:
        where = listing_zone(product, agency)
        if zone in CITIES:
            if agency.city != zone:
                return False
        elif where != zone:
            return False
    if c.get("budget") and float(product.price or 0) > c["budget"]:
        return False
    if c.get("pieces") and (_num(sheet.get("rooms")) or 0) < c["pieces"]:
        return False
    if c.get("surface") and (_num(sheet.get("surface")) or 0) < c["surface"]:
        return False
    if c.get("options"):
        text = _w(" ".join(str(v) for v in sheet.values()) + " " + (product.description or "") + " " + product.name)
        for o in c["options"]:
            if not any(re.search(rf"\b{x}s?\b", text) for x in OPTION_WORDS[o]):
                return False
    return True


async def search(db, c: dict, limit: int = MAX_RESULTS) -> list[dict]:
    """Biens disponibles des agences vérifiées qui correspondent, les plus récents d'abord."""
    from app.models.product import Product
    from app.services.product_sheets import estate_status

    agencies = {a.tenant_id: a for a in (await db.execute(select(DirectoryAgency).where(
        DirectoryAgency.tenant_id.is_not(None), DirectoryAgency.verified_at.is_not(None), *immo100.visible()))).scalars()}
    if not agencies:
        return []
    rows = (await db.execute(select(Product).where(Product.tenant_id.in_(list(agencies)), Product.active.is_(True))
                             .order_by(Product.created_at.desc()).limit(2000))).scalars().all()
    out = []
    for product in rows:
        agency = agencies[product.tenant_id]
        if estate_status(product) != "Disponible" or not matches(product, agency, c):
            continue
        out.append(card(product, agency))
        if len(out) >= limit:
            break
    return out


def card(product, agency: DirectoryAgency) -> dict:
    from app.services.real_estate import PROPERTY_TYPES

    sheet = product.sheet or {}
    rent = plain(str(sheet.get("transaction") or "")).startswith("loc")
    rooms = _num(sheet.get("rooms"))
    bits = [PROPERTY_TYPES.get(product.bob_category or ""),
            (f"T{int(rooms)}" if rooms and product.bob_category == "APPARTEMENT" else f"{int(rooms)} pièces" if rooms else None),
            f"{sheet['surface']} m²" if sheet.get("surface") else None, sheet.get("district") or sheet.get("city")]
    return {"id": str(product.id), "price": immo100.euros(int(product.price or 0)) + (" / mois" if rent else ""),
            "title": " · ".join(str(b) for b in bits if b) or product.name, "image": product.image_url,
            "agency": agency.name, "agency_url": immo100.agency_url(agency),
            "visit_url": f"{immo100.agency_url(agency)}?bien={product.id}#ask", "created_at": product.created_at}
