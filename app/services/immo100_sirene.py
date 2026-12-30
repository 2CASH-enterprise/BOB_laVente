"""
Lot 140 — Immo100 : import des agences immobilières depuis l'API Sirene de l'Insee (licence ouverte 2.0).

- Établissements ouverts dont l'activité principale est « Agences immobilières » : 68.31Z (NAF rév. 2) ou 68.31Y
  (NAF 2025, en vigueur au 1er janvier 2027). Villes pilotes : Lyon (9 arrondissements) et Rennes.
- Ne sont JAMAIS importés : les unités en diffusion partielle (statut « P » de l'unité ou de l'établissement : leurs
  informations ne doivent pas être rediffusées) et les entrepreneurs individuels (catégorie juridique 1000 : souvent
  des mandataires dont l'adresse est le domicile ; décision de Thérèse du 20/12).
- Une agence absente d'un import complet est fermée (fiche masquée) ; une fiche retirée à la demande de l'agence le
  reste, même si l'agence revient dans Sirene. Quota de l'API : 30 requêtes par minute (pages de 1 000).
"""
import asyncio
import logging
import re
import secrets
import unicodedata
from datetime import date, datetime, timezone

from sqlalchemy import select, update

from app.core.config import get_settings
from app.models.immo100 import DirectoryAgency, DirectoryImport

logger = logging.getLogger(__name__)

NAF_CODES = ("68.31Z", "68.31Y")
INDIVIDUAL = "1000"
PAGE_SIZE = 1000
PAUSE_SECONDS = 2.2


def _lyon() -> dict:
    zones = {}
    for n in range(1, 10):
        label = "Lyon 1er" if n == 1 else f"Lyon {n}e"
        zones[f"6938{n}"] = {"slug": "lyon-1er" if n == 1 else f"lyon-{n}e", "label": label, "postal_code": f"6900{n}"}
    return zones


# Une ville = ses communes Sirene ; une zone = un arrondissement (Lyon) ou un code postal (Rennes).
CITIES = {
    "lyon": {"label": "Lyon", "department": "69", "region": "Auvergne-Rhône-Alpes", "department_label": "Rhône",
             "communes": tuple(f"6938{n}" for n in range(1, 10)), "zones_by": "commune", "zones": _lyon()},
    "rennes": {"label": "Rennes", "department": "35", "region": "Bretagne", "department_label": "Ille-et-Vilaine",
               "communes": ("35238",), "zones_by": "postal_code",
               "zones": {"35000": {"slug": "rennes-35000", "label": "Rennes 35000", "postal_code": "35000"},
                         "35200": {"slug": "rennes-35200", "label": "Rennes 35200", "postal_code": "35200"},
                         "35700": {"slug": "rennes-35700", "label": "Rennes 35700", "postal_code": "35700"}}},
}


def zone_of(city: str, commune_code: str | None, postal_code: str | None) -> str | None:
    conf = CITIES[city]
    key = commune_code if conf["zones_by"] == "commune" else postal_code
    zone = conf["zones"].get(key or "")
    return zone["slug"] if zone else None


def all_zones() -> dict:
    """slug de zone → {city, label, postal_code}."""
    return {z["slug"]: {"city": city, **z} for city, conf in CITIES.items() for z in conf["zones"].values()}


# --- Mise en forme ------------------------------------------------------------------------------------------------

_SMALL = {"de", "du", "des", "la", "le", "les", "et", "en", "au", "aux", "sur", "sous", "a"}
_UPPER = {"SARL", "SAS", "SASU", "EURL", "SCI", "SA", "SNC", "SCP", "SELARL", "II", "III", "IV", "ERA", "CIF"}
_VOIES = {"RUE": "rue", "AV": "avenue", "BD": "boulevard", "PL": "place", "CRS": "cours", "QUAI": "quai", "QU": "quai",
          "RTE": "route", "CHE": "chemin", "IMP": "impasse", "ALL": "allée", "SQ": "square", "PAS": "passage",
          "MTE": "montée", "PROM": "promenade", "FG": "faubourg", "GR": "grande rue", "ESP": "esplanade", "PARV": "parvis",
          "RPT": "rond-point", "VLA": "villa", "CITE": "cité", "SEN": "sentier", "PRV": "parvis", "ZA": "ZA", "ZI": "ZI"}


def nice_name(raw: str | None) -> str:
    """« LUMIERE IMMOBILIER » → « Lumiere Immobilier » ; garde les sigles connus et les noms déjà en minuscules."""
    text = " ".join((raw or "").split())
    if not text or text != text.upper():
        return text
    words = []
    for i, word in enumerate(text.split(" ")):
        if word in _UPPER:
            words.append(word)
        elif i and word.lower() in _SMALL:
            words.append(word.lower())
        elif re.match(r"^[DL]'.", word):  # D'ORSAY → d'Orsay (L'ADRESSE en tête → L'Adresse)
            words.append((word[0] if i == 0 else word[0].lower()) + "'" + word[2:3] + word[3:].lower())
        else:
            words.append("-".join(part[:1] + part[1:].lower() for part in word.split("-")))
    return " ".join(words)


def plain(text: str | None) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()


def slugify(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", plain(text)).strip("-")[:90] or "agence"


def _value(raw) -> str | None:
    text = str(raw).strip() if raw is not None else ""
    return None if not text or text == "[ND]" else text


def address_of(a: dict) -> str | None:
    number = " ".join(filter(None, [_value(a.get("numeroVoieEtablissement")), _value(a.get("indiceRepetitionEtablissement"))]))
    kind = _value(a.get("typeVoieEtablissement"))
    street = _value(a.get("libelleVoieEtablissement"))
    if not street:
        return None
    kind_label = _VOIES.get(kind.upper(), kind.lower()) if kind else ""
    return " ".join(filter(None, [number, kind_label, nice_name(street) if street.isupper() else street])) or None


def commune_label(city: str, raw: str | None) -> str | None:
    """« LYON 3E ARRONDISSEMENT » → « Lyon » (le quartier est donné par la zone) ; sinon le nom de la commune."""
    if raw and plain(raw).startswith(plain(CITIES[city]["label"])):
        return CITIES[city]["label"]
    return nice_name(raw)[:100] if raw else None


def _coordinate(raw) -> float | None:
    try:
        value = float(str(raw))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _current_period(etab: dict) -> dict:
    periods = etab.get("periodesEtablissement") or []
    return next((p for p in periods if not p.get("dateFin")), periods[0] if periods else {})


def parse(etab: dict, city: str) -> tuple[str, dict | None]:
    """(raison, fiche) : raison = « ok », « individual » (entrepreneur individuel) ou « partial » (diffusion partielle)."""
    unit = etab.get("uniteLegale") or {}
    if (etab.get("statutDiffusionEtablissement") or "O") != "O" or (unit.get("statutDiffusionUniteLegale") or "O") != "O":
        return "partial", None
    if (unit.get("categorieJuridiqueUniteLegale") or "") == INDIVIDUAL:
        return "individual", None
    period = _current_period(etab)
    if (period.get("etatAdministratifEtablissement") or "A") != "A":
        return "closed", None
    address = etab.get("adresseEtablissement") or {}
    legal = _value(unit.get("denominationUniteLegale"))
    name = (_value(period.get("enseigne1Etablissement")) or _value(period.get("denominationUsuelleEtablissement"))
            or _value(unit.get("denominationUsuelle1UniteLegale")) or legal)
    if not name or not etab.get("siret"):
        return "partial", None
    postal = _value(address.get("codePostalEtablissement"))
    commune_code = _value(address.get("codeCommuneEtablissement"))
    try:
        created_on = date.fromisoformat(etab.get("dateCreationEtablissement") or "")
    except ValueError:
        created_on = None
    return "ok", {
        "siret": str(etab["siret"]), "siren": str(etab.get("siren") or str(etab["siret"])[:9]),
        "name": nice_name(name)[:160], "legal_name": nice_name(legal)[:200] if legal else None,
        "legal_form": _value(unit.get("categorieJuridiqueUniteLegale")),
        "naf": _value(period.get("activitePrincipaleEtablissement")), "created_on": created_on,
        "address": address_of(address), "postal_code": postal,
        "commune": commune_label(city, _value(address.get("libelleCommuneEtablissement"))),
        "commune_code": commune_code, "city": city, "zone": zone_of(city, commune_code, postal),
        "lambert_x": _coordinate(address.get("coordonneeLambertAbscisseEtablissement")),
        "lambert_y": _coordinate(address.get("coordonneeLambertOrdonneeEtablissement")),
        "staff_band": (_value(etab.get("trancheEffectifsEtablissement")) or None),
        "company_staff_band": (_value(unit.get("trancheEffectifsUniteLegale")) or None),
    }


# --- Lot 156 : taille et réseau -----------------------------------------------------------------------------------

# Tranches d'effectif Sirene : NN = pas de salarié (ou non publiée), 00 = 0, 01 = 1-2, 02 = 3-5, 03 = 6-9, 11 = 10-19…
SMALL_BANDS = {None, "NN", "00", "01", "02", "03"}

# Réseaux et grandes enseignes reconnus au nom (enseigne ou raison sociale). Liste corrigeable agence par agence dans le
# Super Admin (réglage manuel, jamais écrasé par l'import).
NETWORKS = {
    "orpi": "Orpi", "century 21": "Century 21", "century21": "Century 21", "laforet": "Laforêt", "guy hoquet": "Guy Hoquet",
    "era": "ERA", "stephane plaza": "Stéphane Plaza", "nestenn": "Nestenn", "foncia": "Foncia", "citya": "Citya",
    "nexity": "Nexity", "square habitat": "Square Habitat", "arthurimmo": "Arthurimmo", "arthur immo": "Arthurimmo",
    "l adresse": "L'Adresse", "coldwell banker": "Coldwell Banker", "keller williams": "Keller Williams",
    "engel volkers": "Engel & Völkers", "barnes": "Barnes", "sotheby": "Sotheby's", "iad": "iad", "safti": "Safti",
    "capifrance": "Capifrance", "efficity": "Efficity", "optimhome": "Optimhome", "proprietes privees": "Propriétés Privées",
    "sergic": "Sergic", "oralia": "Oralia", "immobiliere des particuliers": "L'Immobilière des Particuliers",
    "vaneau": "Vaneau", "junot": "Junot", "daniel feau": "Daniel Féau", "cimm": "Cimm Immobilier",
    "tagerim": "Tagerim", "lamy": "Lamy", "gestrim": "Gestrim",
}


def network_of(*names: str | None) -> str | None:
    """Le réseau reconnu dans le nom (mots entiers, sans accents ni ponctuation) ; None = indépendante."""
    text = " " + re.sub(r"[^a-z0-9]+", " ", plain(" ".join(n for n in names if n))) + " "
    for key, label in sorted(NETWORKS.items(), key=lambda kv: -len(kv[0])):
        if f" {key} " in text:
            return label
    return None


def query_for(city: str) -> str:
    naf = " OR ".join(f"activitePrincipaleEtablissement:{code}" for code in NAF_CODES)
    communes = " OR ".join(f"codeCommuneEtablissement:{code}" for code in CITIES[city]["communes"])
    return f"periode(etatAdministratifEtablissement:A AND ({naf})) AND ({communes})"


async def _fetch_page(params: dict) -> dict:
    import httpx

    settings = get_settings()
    headers = {"X-INSEE-Api-Key-Integration": settings.immo100_insee_api_key, "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.get(f"{settings.immo100_insee_base_url.rstrip('/')}/siret", params=params, headers=headers)
    if response.status_code == 404:  # aucun établissement
        return {"header": {"curseur": params.get("curseur"), "curseurSuivant": params.get("curseur")}, "etablissements": []}
    response.raise_for_status()
    return response.json()


async def fetch_city(city: str, fetch=None, pause=None) -> list[dict]:
    """Tous les établissements de la ville (pagination par curseur), sans filtre de diffusion."""
    fetch = fetch or _fetch_page
    pause = asyncio.sleep if pause is None else pause
    cursor, rows = "*", []
    for page in range(200):
        data = await fetch({"q": query_for(city), "nombre": PAGE_SIZE, "curseur": cursor})
        rows += data.get("etablissements") or []
        following = (data.get("header") or {}).get("curseurSuivant")
        if not following or following == cursor:
            break
        cursor = following
        await pause(PAUSE_SECONDS)
    return rows


def slug_for(name: str, siret: str) -> str:
    """Le SIRET rend l'adresse unique et stable, même si l'agence change de nom."""
    return f"{slugify(name)}-{siret}"


async def import_city(db, city: str, now: datetime | None = None, fetch=None, pause=None) -> DirectoryImport:
    """Met l'annuaire de la ville à jour. Une erreur réseau laisse les fiches telles quelles."""
    now = now or datetime.now(timezone.utc)
    run = DirectoryImport(city=city, started_at=now)
    db.add(run)
    await db.commit()
    try:
        rows = await fetch_city(city, fetch=fetch, pause=pause)
    except Exception as exc:  # noqa: BLE001 — réseau, clé refusée, quota : on garde l'annuaire actuel
        run.error = f"Import impossible : {type(exc).__name__}"[:300]
        run.finished_at = datetime.now(timezone.utc)
        await db.commit()
        logger.warning("Immo100 : import Sirene impossible (%s)", city)
        return run
    existing = {a.siret: a for a in (await db.execute(select(DirectoryAgency).where(DirectoryAgency.city == city))).scalars()}
    seen = set()
    for etab in rows:
        reason, data = parse(etab, city)
        if reason == "individual":
            run.skipped_individual += 1
            continue
        if reason == "partial":
            run.skipped_partial += 1
            continue
        if reason != "ok" or data["siret"] in seen:
            continue
        seen.add(data["siret"])
        agency = existing.get(data["siret"])
        if agency is None:
            agency = DirectoryAgency(slug=slug_for(data["name"], data["siret"]),
                                     opt_out_token=secrets.token_hex(16), contact_status="TODO")
            db.add(agency)
            run.created += 1
        for key, value in data.items():
            setattr(agency, key, value)
        if agency.network_source != "MANUAL":  # lot 156 : réseau reconnu au nom, sauf correction à la main
            agency.network, agency.network_source = network_of(data["name"], data["legal_name"]), "AUTO"
        agency.seen_at, agency.closed_at = now, None
        run.kept += 1
    gone = [s for s, a in existing.items() if s not in seen and a.closed_at is None and a.removed_by != "DEMO"
            and not s.startswith("TEST")]  # lot 148 b ; lot 179 : agences de test
    if gone:
        await db.execute(update(DirectoryAgency).where(DirectoryAgency.siret.in_(gone)).values(closed_at=now))
    run.closed = len(gone)
    run.finished_at = datetime.now(timezone.utc)
    await db.commit()
    return run


async def import_all(db, now: datetime | None = None, fetch=None, pause=None) -> list[DirectoryImport]:
    if not get_settings().immo100_insee_api_key and fetch is None:
        logger.info("Immo100 : clé Sirene absente, import non lancé")
        return []
    return [await import_city(db, city, now=now, fetch=fetch, pause=pause) for city in CITIES]
