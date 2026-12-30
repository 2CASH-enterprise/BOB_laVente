"""
Lot 140 — Immo100 : trouver l'adresse e-mail de contact d'une agence, pour lui transmettre les demandes des clients.

1. Le site de l'agence : recherche Brave Search « nom + ville + agence immobilière » (plafond mensuel pour rester dans
   le crédit offert), ou saisie à la main dans le Super Admin. Les portails, annuaires et réseaux sociaux sont écartés.
2. La page d'accueil et au plus 2 pages « contact » / « mentions légales » du MÊME site sont lues (robots.txt
   respecté). Seul le site de l'agence est lu, jamais un portail d'annonces (règle du lot 81).
3. Adresse générique en priorité (contact@, agence@…) ; une adresse nominative n'est proposée que si elle est publiée
   sur le site ; JAMAIS d'adresse devinée ; si le site n'offre qu'un formulaire, aucune adresse n'est proposée.
4. Rien n'est utilisé avant la validation d'un membre de l'équipe dans le Super Admin (statut PROPOSED → VALIDATED).
"""
import logging
import re
from datetime import datetime, timezone
from html import unescape
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.immo100 import DirectoryAgency
from app.services.immo100_sirene import CITIES, plain

logger = logging.getLogger(__name__)

USER_AGENT = "AgencAI-Immo100/1.0 (+https://agenc-ai.com/immo100/)"
MAX_BYTES = 1_000_000
MAX_EXTRA_PAGES = 2
EXCLUDED_DOMAINS = (
    "seloger.com", "leboncoin.fr", "bienici.com", "logic-immo.com", "meilleursagents.com", "pap.fr", "paruvendu.fr",
    "etreproprio.com", "lesiteimmo.com", "immodvisor.com", "opinionsystem.fr", "pagesjaunes.fr", "bottin.fr",
    "societe.com", "pappers.fr", "infogreffe.fr", "verif.com", "annuaire-entreprises.data.gouv.fr", "manageo.fr",
    "societeinfo.com", "dataprospects.fr", "kompass.com", "sirene.fr", "insee.fr", "facebook.com", "instagram.com",
    "linkedin.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "pinterest.com", "google.com", "google.fr",
    "maps.google.com", "goo.gl", "waze.com", "tripadvisor.fr", "yelp.fr", "118712.fr", "118000.fr", "mappy.com",
    "proprietes-privees.com", "avendrealouer.fr", "superimmo.com", "ouestfrance-immo.com", "figaroimmo.fr",
    "lefigaro.fr", "wikipedia.org", "hellowork.com", "indeed.com", "indeed.fr", "welcometothejungle.com",
)
NAME_STOPWORDS = {"agence", "agences", "immobilier", "immobiliere", "immobilieres", "immo", "cabinet", "sarl", "sas",
                  "sasu", "eurl", "sa", "sci", "groupe", "conseil", "conseils", "transaction", "transactions", "gestion",
                  "les", "des", "and", "the", "lyon", "rennes", "france", "habitat", "patrimoine", "real", "estate"}
GENERIC_LOCALS = {"contact", "contacts", "agence", "accueil", "info", "infos", "information", "bonjour", "hello",
                  "immobilier", "immo", "transaction", "transactions", "location", "locations", "gestion", "vente",
                  "ventes", "secretariat", "direction", "commercial", "administration", "office", "syndic", "estimation"}
BAD_EMAIL_DOMAINS = ("example.com", "example.fr", "domain.com", "domaine.fr", "email.com", "sentry.io", "wixpress.com",
                     "sentry-next.wixpress.com", "votre-domaine.fr", "yourdomain.com", "mysite.com")
# Lot 163 — téléphone publié sur le site : liens tel: et numéros écrits (0X XX XX XX XX, +33 X XX XX XX XX).
PHONE_RE = re.compile(r"(?<![\d+])(?:\+33\s?\(?0?\)?\s?|0033\s?|0)[1-9](?:[\s.\-]?\d{2}){4}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
HREF_RE = re.compile(r"""<a\b[^>]*href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""", re.I | re.S)


# --- Le site de l'agence ----------------------------------------------------------------------------------------

def host_of(url: str | None) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _excluded(host: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in EXCLUDED_DOMAINS)


def name_tokens(name: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", plain(name)) if len(t) >= 3 and t not in NAME_STOPWORDS}


def pick_site(results: list[dict], name: str) -> str | None:
    """Le premier résultat dont l'adresse ou le titre porte un mot distinctif du nom de l'agence, hors portails."""
    tokens = name_tokens(name)
    if not tokens:
        return None  # nom trop commun (« Agence immobilière ») : on ne devine pas
    for result in results:
        host = host_of(result.get("url"))
        if not host or _excluded(host):
            continue
        haystack = plain(host) + " " + plain(result.get("title") or "")
        if any(token in haystack for token in tokens):
            return f"https://{host}/"
    return None


def normalize_site(url: str | None) -> str | None:
    text = (url or "").strip()
    if not text:
        return None
    if not re.match(r"^https?://", text, re.I):
        text = "https://" + text
    host = host_of(text)
    if not host or "." not in host or _excluded(host):
        return None
    return f"https://{host}/"


async def _brave(query: str) -> list[dict]:
    import httpx

    settings = get_settings()
    headers = {"X-Subscription-Token": settings.immo100_brave_api_key, "Accept": "application/json"}
    params = {"q": query, "country": "FR", "search_lang": "fr", "count": 8}
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(settings.immo100_brave_base_url, params=params, headers=headers)
    response.raise_for_status()
    return ((response.json().get("web") or {}).get("results")) or []


def search_query(agency: DirectoryAgency) -> str:
    return f"{agency.name} {CITIES.get(agency.city, {}).get('label', agency.commune or '')} agence immobilière".strip()


def month_start(now: datetime) -> datetime:
    return now.astimezone(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def searches_this_month(db, now: datetime) -> int:
    return (await db.execute(select(func.count()).select_from(DirectoryAgency).where(
        DirectoryAgency.site_searched_at >= month_start(now)))).scalar_one()


# --- Lecture des pages ------------------------------------------------------------------------------------------

async def _get(url: str) -> tuple[int, str]:
    import httpx

    async with httpx.AsyncClient(timeout=12, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        async with client.stream("GET", url) as response:
            if "html" not in response.headers.get("content-type", "html") and not url.endswith("robots.txt"):
                return response.status_code, ""
            chunks, size = [], 0
            async for chunk in response.aiter_bytes():
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_BYTES:
                    break
            return response.status_code, b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")


async def _allowed(site: str, fetch) -> bool:
    try:
        status, text = await fetch(urljoin(site, "/robots.txt"))
    except Exception:  # noqa: BLE001 — pas de robots.txt lisible : lecture permise
        return True
    if status >= 400 or not text:
        return True
    parser = RobotFileParser()
    parser.parse(text.splitlines())
    return parser.can_fetch(USER_AGENT, site)


def emails_in(html: str) -> list[str]:
    text = unescape(re.sub(r"%40", "@", html))
    found = []
    for raw in re.findall(r"mailto:([^\"'?>\s]+)", text, re.I) + EMAIL_RE.findall(text):
        email = raw.strip().strip(".,;:").lower()
        domain = email.rsplit("@", 1)[-1]
        if (not EMAIL_RE.fullmatch(email) or domain in BAD_EMAIL_DOMAINS
                or re.search(r"\.(png|jpe?g|gif|webp|svg|css|js)$", email)):
            continue
        if email not in found:
            found.append(email)
    return found


def phones_in(html: str) -> list[str]:
    """Numéros français trouvés dans la page, au format +33XXXXXXXXX, dans l'ordre d'apparition (sans doublon)."""
    from app.services import immo100

    text = unescape(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html or "", flags=re.S | re.I))
    raw = re.findall(r"href=[\"']tel:([^\"']+)", text, re.I) + PHONE_RE.findall(re.sub(r"<[^>]+>", " ", text))
    out = []
    for value in raw:
        phone = immo100.clean_phone(value.replace("(0)", ""))
        if phone and phone not in out:
            out.append(phone)
    return out


def phone_rank(phone: str) -> int:
    """Ligne fixe de l'agence d'abord (01 à 05, 09), puis 08 (jamais les numéros surtaxés 089), puis mobile."""
    first = phone[3:4]
    if first in "123459":
        return 0
    if first == "8":
        return 9 if phone[3:5] == "89" else 1
    return 2


def choose_phone(phones: list[str]) -> str | None:
    usable = [p for p in phones if phone_rank(p) < 9]
    return sorted(usable, key=phone_rank)[0] if usable else None


def contact_links(html: str, site: str) -> list[str]:
    host, links = host_of(site), []
    for href, label in HREF_RE.findall(html):
        words = plain(href + " " + re.sub(r"<[^>]+>", " ", label))
        if not re.search(r"contact|mentions", words):
            continue
        url = urljoin(site, unescape(href.strip()))
        if host_of(url) == host and url.startswith("http") and url not in links:
            links.append(url)
    links.sort(key=lambda u: 0 if "contact" in u.lower() else 1)
    return links[:MAX_EXTRA_PAGES]


def has_form(html: str) -> bool:
    return bool(re.search(r"<form\b", html, re.I) and re.search(r"<textarea\b|name=[\"']?message", html, re.I))


def kind_of(email: str, site: str) -> str:
    local = email.split("@", 1)[0]
    first = re.split(r"[._+-]", local)[0]
    if first in GENERIC_LOCALS:
        return "GENERIC"
    brand = {t for t in name_tokens(host_of(site).split(".")[0]) if t}
    if local in brand or plain(local) == plain(host_of(site).split(".")[0]):
        return "GENERIC"
    return "NOMINATIVE"


def choose(emails: list[str], site: str) -> tuple[str, str] | None:
    """(adresse, type) : celle du domaine du site d'abord, générique avant nominative."""
    if not emails:
        return None
    host = host_of(site)

    def rank(email):
        domain = email.rsplit("@", 1)[-1]
        same = domain == host or domain.endswith("." + host) or host.endswith("." + domain)
        return (0 if same else 1, 0 if kind_of(email, site) == "GENERIC" else 1)

    best = sorted(emails, key=rank)[0]
    return best, kind_of(best, site)


async def read_site(site: str, fetch=None) -> dict:
    """{status, kind, email, source_url, note} d'après le site (statut PROPOSED ou NO_EMAIL)."""
    fetch = fetch or _get
    if not await _allowed(site, fetch):
        return {"status": "NO_EMAIL", "kind": "NONE", "email": None, "source_url": None,
                "note": "Lecture refusée par le site (robots.txt)"}
    pages, form_seen = [site], False
    try:
        status, html = await fetch(site)
    except Exception:  # noqa: BLE001
        return {"status": "NO_EMAIL", "kind": "NONE", "email": None, "source_url": None, "note": "Site injoignable"}
    if status >= 400 or not html:
        return {"status": "NO_EMAIL", "kind": "NONE", "email": None, "source_url": None, "note": f"Site en erreur ({status})"}
    found = [(e, site) for e in emails_in(html)]
    phones = [(p, site) for p in phones_in(html)]
    form_seen = has_form(html)
    for url in contact_links(html, site):
        try:
            sub_status, sub_html = await fetch(url)
        except Exception:  # noqa: BLE001
            continue
        if sub_status >= 400:
            continue
        pages.append(url)
        found += [(e, url) for e in emails_in(sub_html) if e not in [f[0] for f in found]]
        phones += [(p, url) for p in phones_in(sub_html) if p not in [f[0] for f in phones]]
        form_seen = form_seen or has_form(sub_html)
    phone = choose_phone([p for p, _ in phones])
    tel = {"phone": phone, "phone_source_url": next((u for p, u in phones if p == phone), None)}
    return {**_email_result(found, form_seen, pages, site), **tel}


def _email_result(found: list, form_seen: bool, pages: list, site: str) -> dict:
    picked = choose([e for e, _ in found], site)
    if picked:
        email, kind = picked
        source = next(url for e, url in found if e == email)
        return {"status": "PROPOSED", "kind": kind, "email": email, "source_url": source, "note": None}
    if form_seen:
        return {"status": "NO_EMAIL", "kind": "FORM", "email": None, "source_url": pages[-1],
                "note": "Le site propose seulement un formulaire de contact"}
    return {"status": "NO_EMAIL", "kind": "NONE", "email": None, "source_url": None, "note": "Aucune adresse sur le site"}


def apply_phone(agency: DirectoryAgency, result: dict, now: datetime) -> None:
    """Lot 163 — le numéro lu reste « proposé » ; un numéro déjà validé ou refusé par l'équipe n'est jamais remplacé."""
    agency.phone_checked_at = now
    if agency.phone_status in ("VALIDATED", "REFUSED"):
        return
    phone = result.get("phone")
    agency.phone, agency.phone_source_url = phone, result.get("phone_source_url") if phone else None
    agency.phone_status = "PROPOSED" if phone else "NONE"
    agency.phone_decided_by = agency.phone_decided_at = None


def apply(agency: DirectoryAgency, result: dict, now: datetime) -> None:
    if "phone" in result:
        apply_phone(agency, result, now)
    agency.contact_status, agency.contact_kind = result["status"], result["kind"]
    agency.contact_email, agency.contact_source_url = result["email"], result["source_url"]
    agency.contact_note, agency.contact_checked_at = result["note"], now
    agency.contact_decided_by = agency.contact_decided_at = None


# --- Tâche quotidienne ------------------------------------------------------------------------------------------

def _visible():
    # Lot 179 : jamais de recherche web pour une agence de test.
    return (DirectoryAgency.closed_at.is_(None), DirectoryAgency.removed_at.is_(None), DirectoryAgency.siret.not_like("TEST%"))


async def run_batch(db, now: datetime | None = None, search=None, fetch=None, limit: int | None = None) -> dict:
    """Cherche le site des agences qui n'en ont pas (dans le plafond du mois), puis lit les sites non encore lus."""
    now = now or datetime.now(timezone.utc)
    settings = get_settings()
    limit = limit or settings.immo100_contacts_batch
    searched = read = 0
    if search is None and settings.immo100_brave_api_key:
        search = _brave
    if search is not None:
        room = max(0, settings.immo100_search_monthly_cap - await searches_this_month(db, now))
        todo = (await db.execute(select(DirectoryAgency).where(
            *_visible(), DirectoryAgency.website.is_(None), DirectoryAgency.site_searched_at.is_(None),
            DirectoryAgency.contact_status == "TODO").order_by(DirectoryAgency.city, DirectoryAgency.zone,
                                                               DirectoryAgency.name).limit(min(limit, room)))).scalars().all()
        for agency in todo:
            agency.site_searched_at = now
            try:
                site = pick_site(await search(search_query(agency)), agency.name)
            except Exception:  # noqa: BLE001 — recherche en panne : on réessaiera le mois prochain
                logger.warning("Immo100 : recherche du site impossible")
                agency.site_searched_at = None
                break
            searched += 1
            if site:
                agency.website, agency.website_source = site, "SEARCH"
            else:
                agency.contact_status, agency.contact_kind = "NO_EMAIL", "NONE"
                agency.contact_note, agency.contact_checked_at = "Site de l'agence non trouvé", now
            await db.commit()
    pending = (await db.execute(select(DirectoryAgency).where(
        *_visible(), DirectoryAgency.website.is_not(None), DirectoryAgency.contact_status == "TODO").limit(limit))).scalars().all()
    for agency in pending:
        apply(agency, await read_site(agency.website, fetch=fetch), now)
        read += 1
        await db.commit()
    # Lot 163 — sites déjà lus avant l'arrivée des numéros : on les relit une fois pour le téléphone seulement.
    phones = 0
    for agency in (await db.execute(select(DirectoryAgency).where(
            *_visible(), DirectoryAgency.website.is_not(None), DirectoryAgency.contact_status != "TODO",
            DirectoryAgency.phone_status == "TODO").limit(max(0, limit - read)))).scalars().all():
        apply_phone(agency, await read_site(agency.website, fetch=fetch), now)
        phones += 1
        await db.commit()
    return {"searched": searched, "read": read, "phones": phones}
