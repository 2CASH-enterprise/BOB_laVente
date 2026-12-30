"""
Lot 181 (30/12, validé par Thérèse, maquette « Lot AA ») — pages « Prix au m² » d'Immo100 (/prix-m2/…).

Chiffres calculés par le programme à partir des ventes DVF déjà chargées (lot 81, table dvf_sales : ventes simples
d'UN logement, surface connue) — jamais par l'IA, jamais une estimation :
- 12 derniers mois disponibles (la DGFiP publie avec environ un semestre de retard) ; évolution = médiane des 12 mois
  précédents ; fourchette = la moitié centrale des ventes (1er et 3e quartiles) ; prix selon le nombre de pièces ;
  médiane par année civile (années incomplètes signalées).
- AUCUN chiffre sous 20 ventes (décision de Thérèse) : « pas assez de ventes pour un chiffre fiable ».
- Seulement des agrégats par quartier ou par ville : jamais une vente, une adresse ou une parcelle (art. R112 A-3 du
  LPF, CGU DVF). Prix au m² au-delà de 100 000 € écartés (même seuil que les statistiques DVF d'Etalab).
"""
import time
from datetime import date, timedelta
from statistics import median, quantiles

from sqlalchemy import select

from app.models.pige import DvfDepartment, DvfSale
from app.services.immo100_sirene import CITIES, all_zones

MIN_SALES = 20
MAX_M2 = 100_000
KINDS = ("APPARTEMENT", "MAISON")
ROOMS = ((1, "Studio et 1 pièce"), (2, "2 pièces"), (3, "3 pièces"), (4, "4 pièces"), (5, "5 pièces et plus"))
MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
          "décembre")
_CACHE: dict = {}
_TTL = 6 * 3600


def month_label(day: date) -> str:
    return f"{MONTHS[day.month - 1]} {day.year}"


def r10(value: float) -> int:
    return int(value / 10 + 0.5) * 10


def _stats(values: list[float]) -> dict:
    n = len(values)
    out = {"count": n, "median": None}
    if n >= MIN_SALES:
        q1, _, q3 = quantiles(values, n=4, method="inclusive")
        out.update(median=r10(median(values)), q1=r10(q1), q3=r10(q3))
    return out


def _block(rows: list, start12: date, start24: date, end: date) -> dict:
    out = {}
    for kind in KINDS:
        cur = [m for k, m, _, d in rows if k == kind and start12 < d <= end]
        prev = [m for k, m, _, d in rows if k == kind and start24 < d <= start12]
        s, p = _stats(cur), _stats(prev)
        s["trend"] = round((s["median"] - p["median"]) / p["median"] * 100, 1) if s["median"] and p["median"] else None
        out[kind] = s
    out["rooms"] = []
    for n, label in ROOMS:
        values = [m for k, m, rooms, d in rows if k == "APPARTEMENT" and start12 < d <= end and rooms
                  and (rooms >= 5 if n == 5 else rooms == n)]
        out["rooms"].append({"rooms": n, "label": label, **_stats(values)})
    return out


def _years(rows: list, first: date, end: date) -> list[dict]:
    out = []
    for year in range(first.year, end.year + 1):
        partial = (year == first.year and first > date(year, 1, 31)) or (year == end.year and end < date(year, 12, 1))
        item = {"year": year, "partial": partial}
        for kind in KINDS:
            values = [m for k, m, _, d in rows if k == kind and d.year == year]
            item[kind] = {"count": len(values), "median": r10(median(values)) if len(values) >= MIN_SALES else None}
        out.append(item)
    return out


async def city_data(db, city: str) -> dict | None:
    """Tous les chiffres d'une ville et de ses quartiers ; None si les ventes ne sont pas chargées."""
    conf = CITIES.get(city)
    if conf is None:
        return None
    loaded = await db.get(DvfDepartment, conf["department"])
    if loaded is None or loaded.loaded_at is None:
        return None
    key = (city, loaded.loaded_at.isoformat())
    cached = _CACHE.get(city)
    if cached and cached[0] == key and time.monotonic() - cached[1] < _TTL:
        return cached[2]
    zones = [z for z in all_zones().values() if z["city"] == city]
    codes = [z["postal_code"] for z in zones]
    raw = (await db.execute(select(DvfSale.postal_code, DvfSale.property_type, DvfSale.price, DvfSale.surface,
                                   DvfSale.rooms, DvfSale.sold_on).where(
        DvfSale.department == conf["department"], DvfSale.postal_code.in_(codes), DvfSale.surface > 0))).all()
    rows_by_code: dict = {}
    for r in raw:
        per_m2 = float(r.price) / r.surface
        if per_m2 <= MAX_M2:
            rows_by_code.setdefault(r.postal_code, []).append((r.property_type, per_m2, r.rooms, r.sold_on))
    every = [row for rows in rows_by_code.values() for row in rows]
    if not every:
        _CACHE[city] = (key, time.monotonic(), None)
        return None
    end = max(d for *_, d in every)
    first = min(d for *_, d in every)
    start12, start24 = end - timedelta(days=365), end - timedelta(days=730)
    period_from = start12 + timedelta(days=1)
    data = {
        "city": city, "label": conf["label"], "updated": loaded.loaded_at.date(), "end": end, "first": first,
        "period": {"from": period_from, "to": end, "label": f"de {month_label(period_from)} à {month_label(end)}"},
        "all": {**_block(every, start12, start24, end), "years": _years(every, first, end)},
        "zones": [],
    }
    for z in zones:
        rows = rows_by_code.get(z["postal_code"], [])
        data["zones"].append({"slug": z["slug"], "label": z["label"], "postal_code": z["postal_code"],
                              **_block(rows, start12, start24, end), "years": _years(rows, first, end) if rows else []})
    _CACHE[city] = (key, time.monotonic(), data)
    return data


def zone_of(data: dict, slug: str) -> dict | None:
    return next((z for z in data["zones"] if z["slug"] == slug), None)


def compare_sentence(zone: dict, data: dict) -> str | None:
    """« À Lyon 3e, le prix médian des appartements est 3 % au-dessus de celui de l'ensemble de Lyon. »"""
    mine, all_ = zone["APPARTEMENT"]["median"], data["all"]["APPARTEMENT"]["median"]
    if not mine or not all_:
        return None
    gap = round((mine - all_) / all_ * 100)
    if gap == 0:
        return f"À {zone['label']}, le prix médian des appartements est au niveau de celui de l'ensemble de {data['label']}."
    side = "au-dessus" if gap > 0 else "en dessous"
    return (f"À {zone['label']}, le prix médian des appartements est {abs(gap)} % {side} de celui de l'ensemble "
            f"de {data['label']}.")


# --- Lot 182 : régions, départements et communes (Bretagne d'abord) --------------------------------------------------

REGIONS = {
    "bretagne": {"label": "Bretagne", "departments": {
        "35": {"slug": "ille-et-vilaine", "label": "Ille-et-Vilaine"},
        "29": {"slug": "finistere", "label": "Finistère"},
        "56": {"slug": "morbihan", "label": "Morbihan"},
        "22": {"slug": "cotes-d-armor", "label": "Côtes-d'Armor"},
    }},
}
FEATURED = {"bretagne": ("35238", "35288", "29019", "56260", "29232", "56121")}  # Rennes, Saint-Malo, Brest, Vannes, Quimper, Lorient
COMMUNE_SLUG = r"^(?P<name>[a-z0-9-]+)-(?P<code>\d[0-9AB]\d{3})$"


def department_by_slug(slug: str) -> tuple[str, str, dict] | None:
    for region, conf in REGIONS.items():
        for code, dep in conf["departments"].items():
            if dep["slug"] == slug:
                return region, code, dep
    return None


def department_conf(code: str) -> tuple[str, dict] | None:
    for region, conf in REGIONS.items():
        if code in conf["departments"]:
            return region, conf["departments"][code]
    return None


def city_of_commune(code: str) -> str | None:
    """La ville de l'annuaire qui contient cette commune (Rennes : 35238), sinon None."""
    return next((slug for slug, c in CITIES.items() if code in c["communes"]), None)


def commune_slug(name: str, code: str) -> str:
    from app.services.immo100_sirene import slugify

    return f"{slugify(name)}-{code}"


def has_page(block: dict) -> bool:
    return bool(block["APPARTEMENT"]["median"] or block["MAISON"]["median"])


async def department_data(db, code: str) -> dict | None:
    """Chiffres d'un département et de chacune de ses communes (code INSEE) ; None si les ventes ne sont pas chargées
    ou n'ont pas encore de code commune (rechargement après le lot 182)."""
    found = department_conf(code)
    if found is None:
        return None
    region, dep = found
    loaded = await db.get(DvfDepartment, code)
    if loaded is None or loaded.loaded_at is None:
        return None
    key = (f"dep-{code}", loaded.loaded_at.isoformat())
    cached = _CACHE.get(key[0])
    if cached and cached[0] == key and time.monotonic() - cached[1] < _TTL:
        return cached[2]
    raw = (await db.execute(select(DvfSale.commune_code, DvfSale.commune, DvfSale.postal_code, DvfSale.property_type,
                                   DvfSale.price, DvfSale.surface, DvfSale.rooms, DvfSale.sold_on).where(
        DvfSale.department == code, DvfSale.commune_code.is_not(None), DvfSale.surface > 0))).all()
    by_code: dict = {}
    names: dict = {}
    postals: dict = {}
    for r in raw:
        per_m2 = float(r.price) / r.surface
        if per_m2 > MAX_M2:
            continue
        by_code.setdefault(r.commune_code, []).append((r.property_type, per_m2, r.rooms, r.sold_on))
        names.setdefault(r.commune_code, {}).setdefault(r.commune or "", 0)
        names[r.commune_code][r.commune or ""] += 1
        if r.postal_code:
            postals.setdefault(r.commune_code, {}).setdefault(r.postal_code, 0)
            postals[r.commune_code][r.postal_code] += 1
    every = [row for rows in by_code.values() for row in rows]
    if not every:
        _CACHE[key[0]] = (key, time.monotonic(), None)
        return None
    end, first = max(d for *_, d in every), min(d for *_, d in every)
    start12, start24 = end - timedelta(days=365), end - timedelta(days=730)
    period_from = start12 + timedelta(days=1)
    communes = []
    for insee, rows in by_code.items():
        name = max(names[insee].items(), key=lambda kv: kv[1])[0] or insee
        block = _block(rows, start12, start24, end)
        if not has_page(block):
            continue
        postal = max(postals.get(insee, {"": 0}).items(), key=lambda kv: kv[1])[0]
        communes.append({"code": insee, "label": name, "postal_code": postal, "slug": commune_slug(name, insee),
                         "city": city_of_commune(insee), **block, "years": _years(rows, first, end)})
    communes.sort(key=lambda c: -(c["APPARTEMENT"]["count"] + c["MAISON"]["count"]))
    data = {"code": code, "slug": dep["slug"], "label": dep["label"], "region": region,
            "region_label": REGIONS[region]["label"], "updated": loaded.loaded_at.date(), "end": end, "first": first,
            "period": {"from": period_from, "to": end, "label": f"de {month_label(period_from)} à {month_label(end)}"},
            "all": {**_block(every, start12, start24, end), "years": _years(every, first, end)},
            "communes": communes, "without_page": len(by_code) - len(communes)}
    _CACHE[key[0]] = (key, time.monotonic(), data)
    return data


async def commune_by_slug(db, slug: str) -> tuple[dict, dict] | None:
    import re

    match = re.match(COMMUNE_SLUG, slug or "")
    if not match:
        return None
    code = match["code"]
    department = code[:2]
    data = await department_data(db, department)
    if data is None:
        return None
    commune = next((c for c in data["communes"] if c["code"] == code), None)
    return (commune, data) if commune else None


def commune_sentence(commune: dict, data: dict) -> str | None:
    for kind, what in (("APPARTEMENT", "appartements"), ("MAISON", "maisons")):
        mine, all_ = commune[kind]["median"], data["all"][kind]["median"]
        if mine and all_:
            gap = round((mine - all_) / all_ * 100)
            if gap == 0:
                return (f"À {commune['label']}, le prix médian des {what} est au niveau de celui du département "
                        f"({data['label']}).")
            side = "au-dessus" if gap > 0 else "en dessous"
            return (f"À {commune['label']}, le prix médian des {what} est {abs(gap)} % {side} de celui du département "
                    f"({data['label']}).")
    return None
