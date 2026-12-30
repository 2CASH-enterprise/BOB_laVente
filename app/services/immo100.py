"""
Lot 140 (20/12, validé par Thérèse) — Immo100, l'annuaire des agences immobilières (agenc-ai.com/immo100/).

- Fiches « non revendiquées » importées de Sirene (services/immo100_sirene). Une fiche est JOIGNABLE quand l'équipe a
  validé l'adresse e-mail trouvée sur le site de l'agence (services/immo100_contacts) et que l'agence n'a pas demandé
  à ne plus recevoir de messages. Sinon : « Cette agence n'est pas encore joignable via Immo100 » + agences proches.
- Demandes des clients (décisions du 20/12) : une seule demande transmise gratuitement par mois et par agence sans
  Bob, par e-mail seulement, avec l'accord du client ; au-delà, le client est prévenu tout de suite et l'agence reçoit
  au plus un message par mois, sans aucune donnée du client. Les demandes de VENDEURS sont réservées aux agences avec
  Bob : jamais transmises à une fiche non revendiquée (même message sans données).
- Classement des listes sans aucun critère payant : fiches joignables d'abord, puis rotation quotidienne.
- Prix médian DVF du quartier : information publique, jamais une estimation.
- Conservation : demandes effacées après 6 mois ; signalements traités effacés après 12 mois.
"""
import asyncio
import hashlib
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median, quantiles
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select

from app.core.config import get_settings
from app.models.immo100 import DirectoryAgency, DirectoryReport, DirectoryRequest
from app.models.pige import DvfDepartment, DvfSale
from app.services.immo100_sirene import CITIES, all_zones

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
PAGE_SIZE = 30
FREE_REQUESTS_PER_MONTH = 1
REQUEST_RETENTION = timedelta(days=183)
REPORT_RETENTION = timedelta(days=365)
PRICE_MONTHS = 24
MIN_SALES = 5
CALC_MIN_SALES = 10  # lot 161 : fourchette du simulateur à partir de 10 ventes
CALC_SURFACE = (9, 1000)
PROJECTS = {"ACHAT": "Acheter", "LOCATION": "Louer", "VENTE": "Vendre (estimation)", "AUTRE": "Autre question"}
REPORT_KINDS = {"ERROR": "Signaler une erreur", "REMOVAL": "Demander le retrait", "CLAIM": "C'est mon agence",
                "ILLEGAL": "Signaler un contenu illicite"}  # lot 169 : DSA, article 16
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[A-Za-z]{2,}$")
BOT_RE = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|whatsapp|curl|python|wget|headless", re.I)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def month_of(moment: datetime) -> str:
    return moment.astimezone(PARIS).strftime("%Y-%m")


# --- Adresses ------------------------------------------------------------------------------------------------------

def site_root() -> str:
    """https://agenc-ai.com quand Bob est servi sous /bob ; sinon l'adresse de Bob."""
    base = get_settings().public_base_url.rstrip("/")
    return base[:-4] if base.endswith("/bob") else base


def contact_email() -> str:
    """Lot 178 — adresse de contact affichée côté Immo100 (IMMO100_CONTACT_EMAIL ; à défaut l'adresse historique)."""
    return get_settings().immo100_contact_email.strip() or "contact@agenc-ai.com"


def legal_url() -> str:
    """Lot 178 — page des mentions légales d'Immo100 (l'éditeur n'est nommé que là)."""
    return url("mentions-legales/")


def own_site() -> str:
    """Le domaine propre d'Immo100 (lot 140 b), sans barre finale ; vide tant qu'il n'est pas en service."""
    return get_settings().immo100_site_url.strip().rstrip("/")


def url(path: str = "") -> str:
    site = own_site()
    return f"{site}/{path.lstrip('/')}" if site else f"{site_root()}/immo100/{path.lstrip('/')}"


def api_url(path: str = "") -> str:
    """Sur le domaine propre, nginx relaie /api/ vers /api/v1/immo100/ (même domaine que la page)."""
    site = own_site()
    if site:
        return f"{site}/api/{path.lstrip('/')}"
    return f"{get_settings().public_base_url.rstrip('/')}/api/v1/immo100/{path.lstrip('/')}"


def asset_url(name: str) -> str:
    return url(f"static/{name}")


def canonical_redirect(host: str | None, path_after_prefix: str, query: str = "") -> str | None:
    """Adresse du domaine propre si la page a été demandée ailleurs (agenc-ai.com/immo100/…, www.) ; sinon None."""
    site = own_site()
    if not site:
        return None
    from urllib.parse import urlparse

    if (host or "").split(":")[0].lower() == (urlparse(site).hostname or "").lower():
        return None
    target = url(path_after_prefix)
    return f"{target}?{query}" if query else target


def social_links() -> list[tuple[str, str]]:
    """Lot 158 — les pages d'Immo100 sur les réseaux sociaux (Facebook, puis Instagram quand il existera)."""
    settings = get_settings()
    return [(label, link.strip()) for label, link in (("Facebook", settings.immo100_facebook_url),
                                                      ("Instagram", settings.immo100_instagram_url))
            if link.strip().startswith("https://")]


def short_link(link: str) -> str:
    return link.replace("https://", "").replace("www.", "").rstrip("/")


def agency_url(agency: DirectoryAgency) -> str:
    return url(f"agence/{agency.slug}/")


def place_url(slug: str) -> str:
    return url(f"agences-immobilieres/{slug}/")


def opt_out_url(agency: DirectoryAgency) -> str:
    return api_url(f"desinscription/{agency.opt_out_token}")


# --- Lecture de l'annuaire -----------------------------------------------------------------------------------------

def visible():
    return (DirectoryAgency.closed_at.is_(None), DirectoryAgency.removed_at.is_(None))


DEMO = "DEMO"  # lot 148 b : fiche de démonstration de l'agence de test (jamais publique : removed_by = DEMO)


TEST_PREFIX = "TEST"  # lot 179 : agences de test (SIRET fictif « TEST… »), supprimées après les tests


def is_test(agency: DirectoryAgency | None) -> bool:
    return bool(agency is not None and (agency.siret or "").startswith(TEST_PREFIX))


def not_test():
    """Lot 179 — à ajouter aux comptes : une agence de test ne compte dans aucun chiffre."""
    return DirectoryAgency.siret.not_like(f"{TEST_PREFIX}%")


def is_demo(agency: DirectoryAgency) -> bool:
    return agency.removed_by == DEMO and agency.removed_at is not None


def reachable(agency: DirectoryAgency) -> bool:
    return bool(agency.contact_status == "VALIDATED" and agency.contact_email and agency.opted_out_at is None)


def verified(agency: DirectoryAgency) -> bool:
    """Lot 141 — fiche revendiquée et rattachée à l'espace de l'agence."""
    return agency.tenant_id is not None and agency.verified_at is not None


def claim_url(agency: DirectoryAgency) -> str:
    return url(f"revendiquer/{agency.slug}/")


def pitch_url(agency: DirectoryAgency) -> str:
    """Lot 150 — la page « Vous êtes une agence » qui s'adresse à cette agence (liens des e-mails et des lettres)."""
    return url(f"agences/?fiche={agency.slug}")


def rotation_key(agency: DirectoryAgency, day: str) -> str:
    return hashlib.sha256(f"{day}:{agency.siret}".encode()).hexdigest()


def ranked(agencies: list[DirectoryAgency], now: datetime | None = None) -> list[DirectoryAgency]:
    """Vérifiées, puis joignables (le client peut leur écrire), puis un ordre qui change chaque jour : aucun critère payant
    (lot 141 : la vérification est gratuite)."""
    day = (now or now_utc()).astimezone(PARIS).date().isoformat()
    # Lot 179 : les agences de test toujours en fin de liste, hors classement.
    return sorted(agencies, key=lambda a: (1 if is_test(a) else 0, 0 if verified(a) else 1 if reachable(a) else 2,
                                           rotation_key(a, day)))


async def agencies_of(db, city: str | None = None, zone: str | None = None) -> list[DirectoryAgency]:
    query = select(DirectoryAgency).where(*visible())
    if city:
        query = query.where(DirectoryAgency.city == city)
    if zone:
        query = query.where(DirectoryAgency.zone == zone)
    return list((await db.execute(query)).scalars())


async def counts_by_zone(db) -> dict:
    rows = await db.execute(select(DirectoryAgency.zone, func.count()).where(*visible(), not_test()).group_by(DirectoryAgency.zone))
    return {zone: count for zone, count in rows.all()}


async def counts_by_city(db) -> dict:
    rows = await db.execute(select(DirectoryAgency.city, func.count()).where(*visible(), not_test()).group_by(DirectoryAgency.city))
    return {city: count for city, count in rows.all()}


def page_of(items: list, page: int) -> tuple[list, int]:
    pages = max(1, -(-len(items) // PAGE_SIZE))
    page = min(max(1, page), pages)
    return items[(page - 1) * PAGE_SIZE: page * PAGE_SIZE], pages


async def by_slug(db, slug: str) -> DirectoryAgency | None:
    """La fiche d'après les 14 chiffres du SIRET en fin d'adresse (l'adresse reste valable si le nom change)."""
    match = re.search(r"(\d{14}|demo[0-9a-f]{10}|test\d{10})/?$", slug or "", re.I)  # lot 148 b démo ; lot 179 test
    if not match:
        return None
    return (await db.execute(select(DirectoryAgency).where(DirectoryAgency.siret == match.group(1).upper()))).scalar_one_or_none()


def distance(a: DirectoryAgency, b: DirectoryAgency) -> float | None:
    if None in (a.lambert_x, a.lambert_y, b.lambert_x, b.lambert_y):
        return None
    return ((a.lambert_x - b.lambert_x) ** 2 + (a.lambert_y - b.lambert_y) ** 2) ** 0.5


def distance_label(meters: float | None) -> str | None:
    if meters is None:
        return None
    if meters < 1000:
        return f"{int(round(meters / 50.0) * 50) or 50} m"
    return f"{meters / 1000:.1f} km".replace(".", ",")


async def nearby(db, agency: DirectoryAgency, limit: int = 3) -> list[tuple[DirectoryAgency, str | None]]:
    """Les agences joignables les plus proches (même ville) : pour un client qui ne peut pas écrire à celle-ci."""
    others = [a for a in await agencies_of(db, city=agency.city) if a.id != agency.id and reachable(a)
              and is_test(a) == is_test(agency)]  # lot 179 : jamais une agence de test à côté d'une vraie

    def key(other):
        d = distance(agency, other)
        if d is not None:
            return d
        return 5e4 if other.zone and other.zone == agency.zone else 1e9  # sans coordonnées : même quartier d'abord

    others.sort(key=key)
    return [(o, distance_label(distance(agency, o))) for o in others[:limit]]


async def count_view(db, agency: DirectoryAgency, user_agent: str | None, now: datetime | None = None) -> None:
    """Consultations réelles (robots exclus), pour dire à l'agence que sa fiche est vue."""
    if not user_agent or BOT_RE.search(user_agent):
        return
    month = month_of(now or now_utc())
    if agency.views_month != month:
        agency.views_month, agency.views_month_count = month, 0
    agency.views_month_count += 1
    agency.views_total += 1
    await db.commit()


# --- Prix DVF du quartier ------------------------------------------------------------------------------------------

_PRICE_CACHE: dict = {}
_PRICE_TTL = 12 * 3600


async def zone_prices(db, postal_code: str | None, now: datetime | None = None) -> dict | None:
    """Prix médian au m² des appartements et des maisons vendus (DVF, 24 derniers mois chargés), 5 ventes au moins."""
    if not postal_code:
        return None
    cached = _PRICE_CACHE.get(postal_code)
    if cached and time.monotonic() - cached[0] < _PRICE_TTL:
        return cached[1]
    department = postal_code[:2]
    loaded = await db.get(DvfDepartment, department)
    result = None
    if loaded is not None and loaded.loaded_at is not None:
        rows = (await db.execute(select(DvfSale.property_type, DvfSale.price, DvfSale.surface, DvfSale.sold_on).where(
            DvfSale.department == department, DvfSale.postal_code == postal_code))).all()
        if rows:
            last = max(r.sold_on for r in rows)
            since = last - timedelta(days=30 * PRICE_MONTHS)
            result = {}
            for kind in ("APPARTEMENT", "MAISON"):
                pool = [r for r in rows if r.property_type == kind and r.sold_on > since and r.surface]
                if len(pool) >= MIN_SALES:
                    per_m2 = [float(r.price) / r.surface for r in pool]
                    result[kind] = {"median_m2": round(median(per_m2)),
                                    "count": len(pool), "first": min(r.sold_on for r in pool),
                                    "last": max(r.sold_on for r in pool)}
                    if len(pool) >= CALC_MIN_SALES:  # la moitié centrale des ventes (1er et 3e quartiles)
                        low, _, high = quantiles(per_m2, n=4, method="inclusive")
                        result[kind].update(low_m2=int(low / 10 + 0.5) * 10, high_m2=int(high / 10 + 0.5) * 10)
            result = result or None
    _PRICE_CACHE[postal_code] = (time.monotonic(), result)
    return result


DVF_MENTION = "Prix médian des ventes passées (DVF). Ce n'est pas une estimation."
_KINDS = (("APPARTEMENT", "appartement"), ("MAISON", "maison"))
ESTIMATE_MENTION = ("Ordre de grandeur calculé à partir des ventes passées du quartier (DVF, données publiques). Ce n'est "
                    "pas une estimation de votre bien : l'état, l'étage, l'extérieur ou le DPE changent sa valeur. Seule "
                    "une agence peut l'estimer.")
MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
          "décembre")


def month_label(day) -> str:
    return f"{MONTHS[day.month - 1]} {day.year}"


def simulator_url(slug: str, kind: str = "APPARTEMENT") -> str:
    """Lot 161 — le simulateur de la page du quartier ; #estimer-maison présélectionne « Maison »."""
    return place_url(slug) + ("#estimer-maison" if kind == "MAISON" else "#estimer")


def has_range(figures: dict | None) -> bool:
    return bool(figures) and "low_m2" in figures


def clean_surface(value) -> int | None:
    try:
        surface = int(str(value).strip().replace(",", ".").split(".")[0])
    except (TypeError, ValueError):
        return None
    return surface if CALC_SURFACE[0] <= surface <= CALC_SURFACE[1] else None


def price_range(figures: dict | None, surface) -> tuple[int, int] | None:
    """Fourchette en euros (arrondie au millier) : quartiles du prix au m² × surface. Même calcul que le script de la page."""
    surface = clean_surface(surface)
    if not has_range(figures) or surface is None:
        return None
    def thousand(value: float) -> int:  # comme Math.round en JavaScript (pas l'arrondi bancaire de Python)
        return int(value / 1000 + 0.5) * 1000
    return thousand(figures["low_m2"] * surface), thousand(figures["high_m2"] * surface)


async def quarter_prices(db, city: str) -> dict:
    """Lot 159 — pour Naomy (cartes « Prix du quartier » de la Page Immo100) : les mêmes chiffres que les pages de
    quartier d'immo100.fr, une entrée par quartier et par type de bien ; prix null sous MIN_SALES ventes."""
    from app.services.immo100_sirene import CITIES

    conf = CITIES[city]
    zones = list(conf["zones"].values())
    departments = {z["postal_code"][:2] for z in zones}
    loaded = [d.loaded_at for d in [await db.get(DvfDepartment, code) for code in departments] if d and d.loaded_at]
    out = []
    for zone in zones:
        prices = await zone_prices(db, zone["postal_code"]) or {}
        for kind, label in _KINDS:
            figures = prices.get(kind)
            out.append({
                "id": f"{zone['slug']}-{label}", "quartier_id": zone["slug"], "quartier": zone["label"],
                "ville": conf["label"], "code_postal": zone["postal_code"], "type_bien": label,
                "prix_median_m2": figures["median_m2"] if figures else None,
                "ventes": figures["count"] if figures else None,
                "periode": {"du": figures["first"].isoformat(), "au": figures["last"].isoformat()} if figures else None,
                "source": "DVF", "url": place_url(zone["slug"]),
                "url_simulateur": simulator_url(zone["slug"], kind) if has_range(figures) else None,
            })
    return {"ville": city, "maj_le": min(loaded).date().isoformat() if loaded else None, "source": "DVF",
            "seuil_ventes": MIN_SALES, "seuil_simulateur": CALC_MIN_SALES, "periode_mois": PRICE_MONTHS,
            "mention": DVF_MENTION,
            "mise_a_jour": "Les ventes DVF sont publiées deux fois par an par l'État (avril et octobre) ; Bob les recharge "
                           "tous les 6 mois.", "quartiers": out}


def euros(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " €"


# --- Demandes des clients ------------------------------------------------------------------------------------------

def clean_email(value: str | None) -> str | None:
    text = (value or "").strip().lower()
    return text if EMAIL_RE.match(text) and len(text) <= 255 else None


def clean_phone(value: str | None) -> str | None:
    """Téléphone français (0X XX XX XX XX ou +33…), gardé au format +33XXXXXXXXX."""
    digits = re.sub(r"[^\d+]", "", value or "")
    if digits.startswith("0033"):
        digits = "+33" + digits[4:]
    if re.fullmatch(r"0[1-9]\d{8}", digits):
        digits = "+33" + digits[1:]
    return digits if re.fullmatch(r"\+33[1-9]\d{8}", digits) else None


def clean_text(value: str | None, limit: int) -> str | None:
    text = re.sub(r"[ \t]+", " ", (value or "").replace("\r", "")).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:limit] if text else None


async def sent_this_month(db, agency: DirectoryAgency, month: str) -> int:
    return (await db.execute(select(func.count()).select_from(DirectoryRequest).where(
        DirectoryRequest.agency_id == agency.id, DirectoryRequest.month == month,
        DirectoryRequest.outcome == "SENT"))).scalar_one()


async def _send(**kwargs) -> bool:
    """Un échec d'envoi ne bloque jamais la demande (aucune adresse dans les journaux)."""
    from app.services import email_service

    try:
        return bool(await asyncio.to_thread(email_service.send_email, **kwargs))
    except Exception:  # noqa: BLE001
        logger.warning("Immo100 : e-mail non envoyé (%s)", kwargs.get("subject", "")[:40])
        return False


def _footer(agency: DirectoryAgency) -> str:
    return (f"Vous recevez ce message car l'adresse {agency.contact_email} est publiée sur le site de votre agence. "
            f"Éditeur : {legal_url()}. Pour ne plus recevoir de messages d'Immo100 : {opt_out_url(agency)}")


def _manage_line(agency: DirectoryAgency) -> str:
    """Lot 141 — fiche vérifiée : son espace ; sinon, le lien direct « C'est mon agence »."""
    if verified(agency):
        from app.services import brand

        return f"Votre espace agence : {(brand.espace_base() if own_site() else brand.bob_base())}/dashboard/"
    return (f"Ce que votre agence gagne à revendiquer sa fiche (gratuit, 3 minutes) : {pitch_url(agency)}")


def agency_request_email(agency: DirectoryAgency, req: DirectoryRequest) -> tuple[str, str]:
    lines = [f"Projet : {PROJECTS[req.project]}", f"Message : {req.message}"]
    if req.client_name:
        lines.append(f"Nom : {req.client_name}")
    if req.client_email:
        lines.append(f"E-mail : {req.client_email}")
    if req.client_phone:
        lines.append(f"Téléphone : {req.client_phone}")
    reply = (" Un simple « Répondre » lui écrit directement." if req.client_email else "")
    body = (f"Bonjour,\n\nUn client a trouvé votre agence sur Immo100, l'annuaire des agences immobilières, et vous écrit :"
            f"\n\n" + "\n".join(lines) + f"\n\nMerci de lui répondre directement.{reply}\n\n"
            f"Cette demande vous est transmise gratuitement. Votre fiche Immo100 : {agency_url(agency)}\n"
            f"{_manage_line(agency)}\n\nL'équipe Immo100\n\n—\n{_footer(agency)}")
    return f"Immo100 : un client vous écrit ({PROJECTS[req.project].lower()})", body


def agency_notice_email(agency: DirectoryAgency, seller: bool) -> tuple[str, str]:
    what = ("un vendeur de votre quartier a voulu vous confier une demande d'estimation"
            if seller else "d'autres clients ont voulu contacter votre agence")
    rule = ("Les demandes d'estimation sont réservées aux agences qui ont revendiqué leur fiche (c'est gratuit)."
            if seller else "Immo100 transmet une demande par mois aux agences qui n'ont pas encore revendiqué leur "
                           "fiche ; une fois votre fiche revendiquée (c'est gratuit), vous les recevez toutes.")
    body = (f"Bonjour,\n\nCe mois-ci, {what} via Immo100, l'annuaire des agences immobilières. Sa demande ne vous a pas "
            f"été transmise : {rule} Nous ne vous communiquons aucune information sur ce client.\n\n"
            f"Votre fiche Immo100 : {agency_url(agency)}\n{_manage_line(agency)}\n\n"
            f"L'équipe Immo100\n\n—\n{_footer(agency)}")
    return "Immo100 : des clients cherchent votre agence", body


def client_confirmation_email(agency: DirectoryAgency, req: DirectoryRequest) -> tuple[str, str]:
    body = (f"Bonjour,\n\nVotre demande a été transmise par e-mail à l'agence {agency.name} ({agency.commune or ''}). "
            f"Elle vous répondra directement.\n\nVotre message : {req.message}\n\n"
            f"Immo100 transmet votre demande sans rien facturer, ni à vous ni à l'agence. Vos coordonnées ne servent "
            f"qu'à cette demande et sont effacées de nos serveurs après 6 mois.\n\nL'équipe Immo100")
    return f"Votre demande a été transmise à {agency.name}", body


def outcome_message(agency: DirectoryAgency, outcome: str) -> str:
    if outcome == "SENT":
        return f"Votre demande a été transmise à {agency.name}. L'agence vous répondra directement."
    if outcome == "SELLER":
        return (f"{agency.name} ne reçoit pas encore les demandes d'estimation via Immo100. Vous pouvez la contacter par "
                f"ses moyens habituels, ou choisir une agence proche ci-dessous.")
    return (f"{agency.name} a déjà reçu ce mois-ci la demande que Immo100 lui transmet gratuitement : la vôtre ne lui a "
            f"pas été envoyée. Vous pouvez la contacter par ses moyens habituels, ou choisir une agence proche ci-dessous.")


async def submit_request(db, agency: DirectoryAgency, *, project: str, message: str, name: str | None,
                         email: str | None, phone: str | None, now: datetime | None = None,
                         confirm_client: bool = True, qr_id=None) -> DirectoryRequest:
    """Enregistre la demande ; la transmet si l'agence est joignable, que ce n'est pas un vendeur et que le quota du
    mois n'est pas atteint ; sinon, au plus un message sans données par mois à l'agence."""
    now = now or now_utc()
    month = month_of(now)
    if project == "VENTE":
        # Lot 144 (décision du 21/12) : en attendant l'abonnement Bob, les demandes d'estimation vont aux agences
        # VÉRIFIÉES (gratuit, hors quota) ; jamais à une fiche non revendiquée.
        outcome = "SENT" if verified(agency) else "SELLER"
    elif not verified(agency) and await sent_this_month(db, agency, month) >= FREE_REQUESTS_PER_MONTH:
        # Lot 150 (décision du 23/12, « A ») : une agence vérifiée reçoit toutes les demandes, gratuitement.
        outcome = "QUOTA"
    else:
        outcome = "SENT"
    req = DirectoryRequest(agency_id=agency.id, month=month, project=project, message=message, client_name=name,
                           client_email=email, client_phone=phone, consent_at=now, outcome=outcome, qr_id=qr_id)
    db.add(req)
    notice = outcome != "SENT" and agency.notice_month != month
    if notice:
        agency.notice_month = month
    await db.commit()
    from app.services import email_layout

    if outcome == "SENT":
        subject, body = agency_request_email(agency, req)
        await _send(to=agency.contact_email, subject=subject, body=body, from_name="Immo100", reply_to=email,
                    html=email_layout.render_html(subject, body, "Immo100", True))
        if email and confirm_client:
            subject, body = client_confirmation_email(agency, req)
            await _send(to=email, subject=subject, body=body, from_name="Immo100",
                        reply_to=get_settings().immo100_notify_email,
                        html=email_layout.render_html(subject, body, "Immo100", True))
    elif notice:
        subject, body = agency_notice_email(agency, seller=outcome == "SELLER")
        await _send(to=agency.contact_email, subject=subject, body=body, from_name="Immo100",
                    reply_to=get_settings().immo100_notify_email,
                    html=email_layout.render_html(subject, body, "Immo100", True))
    return req


# --- Signalements, revendications, désinscription ------------------------------------------------------------------

async def submit_report(db, agency: DirectoryAgency, *, kind: str, email: str, message: str | None) -> DirectoryReport:
    report = DirectoryReport(agency_id=agency.id, kind=kind, email=email, message=message)
    db.add(report)
    await db.commit()
    body = (f"{REPORT_KINDS[kind]} — fiche Immo100 de {agency.name} (SIRET {agency.siret}).\n\n"
            f"E-mail : {email}\nMessage : {message or '—'}\nFiche : {agency_url(agency)}\n\n"
            f"À traiter dans le Super Admin, rubrique Immo100 · Annuaire.")
    await _send(to=get_settings().immo100_notify_email, subject=f"[Immo100] {REPORT_KINDS[kind]} — {agency.name}",
                body=body, reply_to=email)
    return report


async def opt_out(db, token: str, now: datetime | None = None) -> DirectoryAgency | None:
    agency = (await db.execute(select(DirectoryAgency).where(DirectoryAgency.opt_out_token == token))).scalar_one_or_none()
    if agency is not None and agency.opted_out_at is None:
        agency.opted_out_at = now or now_utc()
        await db.commit()
    return agency


async def purge(db, now: datetime | None = None) -> dict:
    now = now or now_utc()
    requests = (await db.execute(delete(DirectoryRequest).where(
        DirectoryRequest.created_at < now - REQUEST_RETENTION))).rowcount or 0
    reports = (await db.execute(delete(DirectoryReport).where(
        DirectoryReport.handled_at.is_not(None), DirectoryReport.handled_at < now - REPORT_RETENTION))).rowcount or 0
    await db.commit()
    from app.services import immo100_claims  # lot 141 : justificatifs et revendications

    from app.models.immo100 import AgencyWaitlist  # lot 182 : liste d'attente effacée après 24 mois

    waitlist = (await db.execute(delete(AgencyWaitlist).where(
        AgencyWaitlist.created_at < now - timedelta(days=730)))).rowcount or 0
    await db.commit()
    return {"requests": requests, "reports": reports, "claims": await immo100_claims.purge(db, now), "waitlist": waitlist}


def city_of_zone(zone: str | None) -> str | None:
    return all_zones().get(zone or "", {}).get("city")


def city_label(city: str) -> str:
    return CITIES.get(city, {}).get("label", city)


# --- Recherche (lot 140 b) -----------------------------------------------------------------------------------------

# Quartiers connus → arrondissement (Lyon). Un nom de quartier mène à la page de son arrondissement.
PLACE_ALIASES = {
    "terreaux": "lyon-1er", "pentes": "lyon-1er", "presqu ile": "lyon-2e", "bellecour": "lyon-2e",
    "confluence": "lyon-2e", "perrache": "lyon-2e", "ainay": "lyon-2e", "part dieu": "lyon-3e",
    "montchat": "lyon-3e", "croix rousse": "lyon-4e", "vieux lyon": "lyon-5e", "fourviere": "lyon-5e",
    "point du jour": "lyon-5e", "brotteaux": "lyon-6e", "tete d or": "lyon-6e", "guillotiere": "lyon-7e",
    "gerland": "lyon-7e", "jean mace": "lyon-7e", "monplaisir": "lyon-8e", "etats unis": "lyon-8e",
    "vaise": "lyon-9e", "la duchere": "lyon-9e",
}


def _words(text: str | None) -> str:
    from app.services.immo100_sirene import plain

    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain(text)).split())


def resolve_place(query: str | None) -> str | None:
    """« Lyon 3e », « lyon 3 », « 69003 », « Croix-Rousse », « Rennes 35200 », « Lyon » → slug de la page ; sinon None."""
    q = _words(query)
    if not q:
        return None
    zones = all_zones()
    for code in re.findall(r"\b\d{5}\b", q):
        for slug, zone in zones.items():
            if zone["postal_code"] == code:
                return slug
    match = re.search(r"\blyon\s*([1-9])\s*(?:e|er|eme|ieme|em)?\b", q) or re.fullmatch(r"([1-9])\s*(?:e|er|eme|ieme)", q)
    if match:
        n = match.group(1)
        return "lyon-1er" if n == "1" else f"lyon-{n}e"
    for alias, slug in PLACE_ALIASES.items():
        if re.search(rf"\b{alias}\b", q):
            return slug
    for city, conf in CITIES.items():
        if q == _words(conf["label"]):
            return city
    return None


async def search_agencies(db, query: str | None, limit: int = 40) -> list[DirectoryAgency]:
    """Agences dont le nom (ou la raison sociale) contient tous les mots cherchés, sans accents ni majuscules."""
    words = [w for w in _words(query).split() if len(w) >= 2]
    if not words:
        return []
    found = [a for a in await agencies_of(db)
             if all(w in _words(f"{a.name} {a.legal_name or ''}") for w in words)]
    return ranked(found)[:limit]


# --- Lot 141 : fiche vérifiée, complétée par l'agence ---------------------------------------------------------------

MEDIA_DIR = Path(__file__).resolve().parent.parent / "static" / "uploads" / "immo100"
MEDIA_RE = re.compile(r"[0-9a-f]{32}\.jpg")
DESCRIPTION_MAX = 600
HOURS_MAX = 200
MAX_LISTINGS = 6


def phone_label(phone: str | None) -> str | None:
    """+33412345678 → 04 12 34 56 78"""
    if not phone or not re.fullmatch(r"\+33[1-9]\d{8}", phone):
        return phone or None
    local = "0" + phone[3:]
    return " ".join(local[i:i + 2] for i in range(0, 10, 2))


def site_label(site: str | None) -> str | None:
    if not site:
        return None
    return re.sub(r"^https?://(www\.)?", "", site).rstrip("/") or None


def clean_site(value: str | None) -> str | None:
    """Adresse web publique (http ou https), sans espace ; « lumiere-immo.fr » devient https://lumiere-immo.fr."""
    text = (value or "").strip()
    if not text:
        return None
    if not re.match(r"^https?://", text, re.IGNORECASE):
        text = "https://" + text
    if len(text) > 300 or re.search(r"\s|[<>\"']", text) or not re.match(r"^https?://[^/]+\.[a-z]{2,}", text, re.IGNORECASE):
        return None
    return text


def media_url(name: str | None) -> str | None:
    return url(f"media/{name}") if name and MEDIA_RE.fullmatch(name) else None


def save_media(content: bytes, max_side: int) -> str:
    """Logo ou photo : toujours réencodé en JPEG (aucun fichier envoyé n'est servi tel quel), côté le plus long limité."""
    import io
    import secrets as _secrets

    from PIL import Image

    from app.services.photo_formats import to_jpeg

    with Image.open(io.BytesIO(to_jpeg(content))) as image:
        image.thumbnail((max_side, max_side))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=86, optimize=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{_secrets.token_hex(16)}.jpg"
    (MEDIA_DIR / name).write_bytes(out.getvalue())
    return name


def drop_media(name: str | None) -> None:
    if name and MEDIA_RE.fullmatch(name):
        (MEDIA_DIR / name).unlink(missing_ok=True)


async def of_tenant(db, tenant_id) -> DirectoryAgency | None:
    return (await db.execute(select(DirectoryAgency).where(DirectoryAgency.tenant_id == tenant_id))).scalar_one_or_none()


async def listings(db, agency: DirectoryAgency, limit: int = MAX_LISTINGS) -> list[dict]:
    """Les biens disponibles de l'agence (ses produits Bob) : un bien vendu ou loué disparaît aussitôt."""
    if agency.tenant_id is None:
        return []
    from app.models.product import Product
    from app.services.product_sheets import estate_status

    rows = (await db.execute(select(Product).where(Product.tenant_id == agency.tenant_id, Product.active.is_(True))
                             .order_by(Product.created_at.desc()).limit(60))).scalars().all()
    out = []
    for product in rows:
        if estate_status(product) != "Disponible":
            continue
        sheet = product.sheet or {}
        rent = str(sheet.get("transaction") or "").lower().startswith("loc")
        price = euros(int(product.price or 0)) + (" / mois" if rent else "")
        from app.services.real_estate import PROPERTY_TYPES

        kind = PROPERTY_TYPES.get(product.bob_category or "")
        rooms = f"{sheet['rooms']} pièces" if str(sheet.get("rooms") or "").strip().isdigit() and int(sheet["rooms"]) > 1 else None
        bits = [kind, rooms, f"{sheet['surface']} m²" if sheet.get("surface") else None,
                sheet.get("district") or sheet.get("city")]
        title = " · ".join(str(b) for b in bits if b) or product.name
        out.append({"title": title[:120], "price": price, "image": product.image_url})
        if len(out) >= limit:
            break
    return out


async def requests_this_month(db, agency: DirectoryAgency, now: datetime | None = None) -> dict:
    month = month_of(now or now_utc())
    rows = (await db.execute(select(DirectoryRequest.outcome, func.count()).where(
        DirectoryRequest.agency_id == agency.id, DirectoryRequest.month == month).group_by(DirectoryRequest.outcome))).all()
    counts = {outcome: n for outcome, n in rows}
    return {"received": counts.get("SENT", 0), "missed": counts.get("QUOTA", 0) + counts.get("SELLER", 0)}



# --- Lot 144 : demandes d'estimation (3 agences au plus) ---------------------------------------------------------

DELAYS = {"VITE": "dès que possible", "MOIS": "dans 3 à 6 mois", "INFO": "je me renseigne"}
MAX_SELLER_AGENCIES = 3


def seller_message(details: dict, message: str | None) -> str:
    from app.services.immo100_search import TYPES, zone_label

    parts = [TYPES.get(details.get("type"), "Bien"),
             f"{details['pieces']} pièce{'s' if details['pieces'] > 1 else ''}" if details.get("pieces") else None,
             f"{details['surface']} m²" if details.get("surface") else None, zone_label(details.get("zone")),
             f"projet : {DELAYS[details['delai']]}" if details.get("delai") in DELAYS else None]
    text = "Demande d'estimation — " + ", ".join(p for p in parts if p) + "."
    return text + (f"\n\n{message}" if message else "")


async def submit_estimation(db, agencies: list[DirectoryAgency], *, details: dict, message: str | None, name: str | None,
                            email: str | None, phone: str | None, now: datetime | None = None) -> list[DirectoryRequest]:
    """Une demande par agence vérifiée choisie (3 au plus) ; une seule confirmation au vendeur."""
    text = seller_message(details, message)
    sent = []
    for agency in agencies[:MAX_SELLER_AGENCIES]:
        sent.append(await submit_request(db, agency, project="VENTE", message=text, name=name, email=email, phone=phone,
                                         now=now, confirm_client=False))
    names = [a.name for a, r in zip(agencies, sent) if r.outcome == "SENT"]
    if email and names:
        from app.services import email_layout

        subject = "Votre demande d'estimation est transmise"
        body = (f"Bonjour{' ' + name if name else ''},\n\nVotre demande d'estimation a été transmise à : {', '.join(names)}.\n\n"
                f"Chaque agence vous répond directement. Le mandat se signe entre vous et l'agence ; Immo100 ne touche "
                f"aucune commission.\n\nVos coordonnées sont effacées de chez nous après 6 mois.\n\nL'équipe Immo100")
        await _send(to=email, subject=subject, body=body, from_name="Immo100", reply_to=get_settings().immo100_notify_email,
                    html=email_layout.render_html(subject, body, "Immo100", True))
    return sent
