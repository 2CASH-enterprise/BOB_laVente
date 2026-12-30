"""
Lot 140 — Immo100 : pages publiques de l'annuaire (servies sous agenc-ai.com/immo100/ par nginx) et formulaires
(demande d'un client, signalement / retrait / « C'est mon agence », désinscription d'une agence). Sans compte.
"""
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pathlib import Path

from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import RateLimiter
from app.core.rate_limit_dependency import get_rate_limiter
from app.models.immo100 import DirectoryAgency, DirectoryImport
from app.services import immo100, immo100_pages as pages
from app.services.immo100_sirene import CITIES, all_zones

logger = logging.getLogger(__name__)
router = APIRouter(tags=["immo100"])
HTML_HEADERS = {"Cache-Control": "public, max-age=300"}
STATIC_DIR = Path(__file__).resolve().parent.parent / "static" / "immo100"
ASSETS = {"espace-agence.jpg": "image/jpeg", "icone.svg": "image/svg+xml", "icone-32.png": "image/png", "icone-512.png": "image/png",
          "apple-touch-icon.png": "image/png", "immo100-logo.jpg": "image/jpeg",
          "mail-espace.jpg": "image/jpeg",  # lot 162 : image des e-mails de prospection
          # Lot 167 : polices hébergées par Immo100 (licence OFL), plus aucune requête vers Google.
          "polices.css": "text/css", "bricolage-grotesque-latin-standard-normal.woff2": "font/woff2",
          "bricolage-grotesque-latin-ext-standard-normal.woff2": "font/woff2",
          "instrument-sans-latin-wght-normal.woff2": "font/woff2", "instrument-sans-latin-ext-wght-normal.woff2": "font/woff2"}


def _moved(request: Request) -> RedirectResponse | None:
    """Lot 140 b : une page demandée ailleurs que sur le domaine d'Immo100 y est redirigée (301), à la même adresse."""
    path = request.url.path
    after = path.split("/immo100/", 1)[1] if "/immo100/" in path else ""
    target = immo100.canonical_redirect(request.headers.get("host"), after, request.url.query)
    return RedirectResponse(target, status_code=301) if target else None


def _html(content: str, code: int = 200) -> HTMLResponse:
    return HTMLResponse(content, status_code=code, headers=HTML_HEADERS if code == 200 else None)


def _page_number(request: Request) -> int:
    try:
        return max(1, int(request.query_params.get("page", "1")))
    except ValueError:
        return 1


async def _last_import(db, city: str) -> str | None:
    finished = (await db.execute(select(func.max(DirectoryImport.finished_at)).where(
        DirectoryImport.city == city, DirectoryImport.error.is_(None)))).scalar_one_or_none()
    return finished.astimezone(immo100.PARIS).strftime("%d/%m/%Y") if finished else None


# --- Pages ---------------------------------------------------------------------------------------------------------

@router.get("/immo100/", response_class=HTMLResponse, include_in_schema=False)
async def home(request: Request, db: AsyncSession = Depends(get_db)):
    if moved := _moved(request):
        return moved
    return _html(pages.home_page(await immo100.counts_by_city(db), await immo100.counts_by_zone(db)))


@router.get("/immo100/agences/", response_class=HTMLResponse, include_in_schema=False)
async def for_agencies(request: Request, fiche: str = "", o: str = "", db: AsyncSession = Depends(get_db)):
    """Lot 150 — page des agences ; ?fiche=<adresse de la fiche> (lien des e-mails et des lettres) : la page s'adresse à elle."""
    if moved := _moved(request):
        return moved
    agency = await immo100.by_slug(db, fiche[:200]) if fiche else None
    if agency is not None and (agency.removed_at or agency.closed_at):
        agency = None
    if agency is not None and o:  # lot 156 : visite depuis un e-mail ou la lettre d'une vague (aucun pixel de suivi)
        from app.services import immo100_calls, immo100_campaigns

        if o == "c":  # lot 163 : e-mail envoyé après un appel
            await immo100_calls.count_visit(db, agency, request.headers.get("user-agent"))
        else:
            await immo100_campaigns.count_visit(db, agency, o[:4], request.headers.get("user-agent"))
    return _html(pages.agencies_page(agency))


@router.get("/immo100/recherche/", response_class=HTMLResponse, include_in_schema=False)
async def search(request: Request, q: str = "", db: AsyncSession = Depends(get_db)):
    """Un quartier, un arrondissement, un code postal ou une ville mènent à leur page ; sinon les agences par nom."""
    if moved := _moved(request):
        return moved
    query = " ".join(q.split())[:80]
    place_slug = immo100.resolve_place(query)
    if place_slug:
        return RedirectResponse(immo100.place_url(place_slug), status_code=303)
    return HTMLResponse(pages.search_page(query, await immo100.search_agencies(db, query)))


@router.get("/immo100/robots.txt", include_in_schema=False)
async def robots() -> PlainTextResponse:
    return PlainTextResponse(pages.robots_txt())


@router.get("/immo100/static/{name}", include_in_schema=False)
async def asset(name: str):
    if name not in ASSETS:
        return Response(status_code=404)
    return FileResponse(STATIC_DIR / name, media_type=ASSETS[name], headers={"Cache-Control": "public, max-age=604800"})


@router.get("/immo100", include_in_schema=False)
async def home_slash() -> RedirectResponse:
    return RedirectResponse(immo100.url(), status_code=301)


@router.get("/immo100/classement/", response_class=HTMLResponse, include_in_schema=False)
async def ranking(request: Request):
    return _moved(request) or _html(pages.ranking_page())


@router.get("/immo100/mentions-legales/", response_class=HTMLResponse, include_in_schema=False)
async def legal_notice(request: Request):  # lot 157 : pages légales propres à Immo100
    from app.services import immo100_legal

    return _moved(request) or _html(immo100_legal.page("mentions-legales"))


@router.get("/immo100/cgu/", response_class=HTMLResponse, include_in_schema=False)
async def legal_terms(request: Request):
    from app.services import immo100_legal

    return _moved(request) or _html(immo100_legal.page("cgu"))


@router.get("/immo100/confidentialite/", response_class=HTMLResponse, include_in_schema=False)
async def legal_privacy(request: Request):
    from app.services import immo100_legal

    return _moved(request) or _html(immo100_legal.page("confidentialite"))


@router.get("/immo100/agences-immobilieres/{slug}/", response_class=HTMLResponse, include_in_schema=False)
async def place(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    if moved := _moved(request):
        return moved
    zone = all_zones().get(slug)
    city = zone["city"] if zone else (slug if slug in CITIES else None)
    if city is None:
        return _html(pages.message_page("Page introuvable", "Cette ville n'est pas encore dans l'annuaire Immo100."), 404)
    items = immo100.ranked(await immo100.agencies_of(db, city=city, zone=zone["slug"] if zone else None))
    shown, pages_count = immo100.page_of(items, _page_number(request))
    page = min(_page_number(request), pages_count)
    prices = await immo100.zone_prices(db, zone["postal_code"]) if zone else None
    real = [a for a in items if not immo100.is_test(a)]  # lot 179 : les agences de test ne comptent pas
    return _html(pages.place_page(city=city, zone=zone, agencies=shown, total=len(real),
                                  reachable_count=sum(1 for a in real if immo100.reachable(a)), page=page,
                                  pages=pages_count, zone_counts=await immo100.counts_by_zone(db), prices=prices))


@router.get("/immo100/prix-m2/", response_class=HTMLResponse, include_in_schema=False)
async def prices_index(request: Request, db: AsyncSession = Depends(get_db)):
    """Lot 181 — prix au m² (DVF) de toutes les villes."""
    from app.services import immo100_price_pages as price_pages, immo100_prices

    if moved := _moved(request):
        return moved
    cities = [d for d in [await immo100_prices.city_data(db, c) for c in CITIES] if d]
    regions = [(r, deps) for r in immo100_prices.REGIONS if (deps := await _region_deps(db, r))]  # lot 182
    return _html(price_pages.index_page(cities, regions))


async def _region_deps(db, region: str) -> list[dict]:
    from app.services import immo100_prices

    return [d for d in [await immo100_prices.department_data(db, code)
                        for code in immo100_prices.REGIONS[region]["departments"]] if d]


@router.get("/immo100/prix-m2/{slug}/", response_class=HTMLResponse, include_in_schema=False)
async def prices_place(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Lot 181 — prix au m² d'une ville (tableau des quartiers) ou d'un quartier."""
    from app.services import immo100_journal, immo100_price_pages as price_pages, immo100_prices

    if moved := _moved(request):
        return moved
    zone = all_zones().get(slug)
    city = zone["city"] if zone else (slug if slug in CITIES else None)
    if city is None:
        return await _prices_region_level(slug, db)  # lot 182 : région, département ou commune
    data = await immo100_prices.city_data(db, city)
    if data is None:
        return _html(pages.message_page("Prix en cours de chargement",
                                        "Les ventes publiées par l'État sont en cours de chargement. Revenez dans quelques heures."), 503)
    if zone is None:
        return _html(price_pages.city_page(data))
    agencies = [a for a in immo100.ranked(await immo100.agencies_of(db, city=city, zone=slug)) if not immo100.is_test(a)]
    articles = [a for a in await immo100_journal.published(db, limit=40) if a.zone == slug]
    return _html(price_pages.zone_page(zone, data, agencies, articles))


LOADING = ("Prix en cours de chargement", "Les ventes publiées par l'État sont en cours de chargement. Revenez dans quelques heures.")


async def _prices_region_level(slug: str, db):
    """Lot 182 — /prix-m2/bretagne/, /prix-m2/ille-et-vilaine/, /prix-m2/saint-malo-35288/."""
    from app.services import immo100_price_pages as price_pages, immo100_prices

    missing = _html(pages.message_page("Page introuvable", "Cette page de prix n'existe pas ou n'a pas assez de ventes."), 404)
    if slug in immo100_prices.REGIONS:
        deps = await _region_deps(db, slug)
        if not deps:
            return _html(pages.message_page(*LOADING), 503)
        featured = []
        for code in immo100_prices.FEATURED.get(slug, ()):
            city = immo100_prices.city_of_commune(code)
            dep = next((d for d in deps if d["code"] == code[:2]), None)
            commune = next((c for c in dep["communes"] if c["code"] == code), None) if dep else None
            if city:
                featured.append((f"{CITIES[city]['label']} (par secteur)", price_pages.url(city)))
            elif commune:
                featured.append((commune["label"], price_pages.url(commune["slug"])))
        return _html(price_pages.region_page(slug, deps, featured))
    found = immo100_prices.department_by_slug(slug)
    if found:
        data = await immo100_prices.department_data(db, found[1])
        return _html(price_pages.department_page(data)) if data else _html(pages.message_page(*LOADING), 503)
    hit = await immo100_prices.commune_by_slug(db, slug)
    if hit is None:
        return missing
    commune, data = hit
    if commune["city"]:  # Rennes : la page découpée par secteur
        return RedirectResponse(price_pages.url(commune["city"]), status_code=301)
    if commune["slug"] != slug:  # nom changé : adresse unique
        return RedirectResponse(price_pages.url(commune["slug"]), status_code=301)
    others = [c for c in data["communes"] if c["code"] != commune["code"] and not c["city"]]
    return _html(price_pages.commune_page(commune, data, others))


class WaitlistIn(BaseModel):
    commune: str = Field("", max_length=5)
    agency_name: str = Field("", max_length=200)
    email: str = Field("", max_length=320)
    consent: bool = False
    website: str = Field("", max_length=200)


@router.post("/api/v1/immo100/liste-attente", status_code=status.HTTP_201_CREATED)
async def join_waitlist(payload: WaitlistIn, request: Request, db: AsyncSession = Depends(get_db),
                        rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    """Lot 182 — « Être prévenue à l'ouverture » (agence d'une commune pas encore dans l'annuaire)."""
    from app.models.immo100 import AgencyWaitlist
    from app.services import immo100_prices

    await _limit(rate_limiter, request, "attente", 10)
    thanks = "Merci, c'est noté : nous vous écrirons le jour où votre ville ouvre sur Immo100."
    if payload.website:
        return {"message": thanks}
    dep = await immo100_prices.department_data(db, payload.commune[:2]) if len(payload.commune) == 5 else None
    commune = next((c for c in dep["communes"] if c["code"] == payload.commune), None) if dep else None
    if commune is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"message": "Commune inconnue."})
    name = immo100.clean_text(payload.agency_name, 120)
    if not name or len(name) < 2:
        raise _bad("agency_name", "Indiquez le nom de votre agence.")
    email = immo100.clean_email(payload.email)
    if not email:
        raise _bad("email", "Indiquez une adresse e-mail valide.")
    if not payload.consent:
        raise _bad("consent", "Cochez la case pour être prévenue par e-mail.")
    exists = (await db.execute(select(AgencyWaitlist.id).where(AgencyWaitlist.email == email,
                                                               AgencyWaitlist.commune_code == commune["code"]))).first()
    if exists is None:
        db.add(AgencyWaitlist(commune_code=commune["code"], commune=commune["label"], agency_name=name, email=email))
        await db.commit()
        from app.core.config import get_settings
        from app.services.email_service import send_email

        send_email(to=get_settings().immo100_notify_email, subject=f"Liste d'attente Immo100 : {commune['label']}",
                   body=(f"Bonjour,\n\nUne agence veut être prévenue de l'ouverture d'Immo100 à {commune['label']} "
                         f"({commune['code']}) :\n\n{name}\n{email}\n\nElle a laissé ses coordonnées sur la page "
                         f"« Prix au m² » de la commune.\n\nBob"), house="IMMO100")
    return {"message": thanks}


@router.get("/immo100/agence/{slug}/", response_class=HTMLResponse, include_in_schema=False)
async def agency(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    if moved := _moved(request):
        return moved
    found = await immo100.by_slug(db, slug)
    if found is None:
        return _html(pages.message_page("Fiche introuvable", "Cette agence n'est pas dans l'annuaire Immo100."), 404)
    if immo100.is_demo(found):  # lot 148 b : la fiche de démonstration de l'agence de test n'est jamais publiée
        return _html(pages.message_page("Fiche de démonstration", "Cette fiche sert à essayer l'espace agence : elle n'est "
                                        "pas publiée dans l'annuaire Immo100."), 404)
    if found.removed_at or found.closed_at:
        return _html(pages.message_page("Fiche retirée", "Cette fiche n'est plus disponible dans l'annuaire Immo100."), 410)
    if slug != found.slug:
        return RedirectResponse(immo100.agency_url(found), status_code=301)
    await immo100.count_view(db, found, request.headers.get("user-agent"))
    near = [] if immo100.reachable(found) else await immo100.nearby(db, found)
    ads = await immo100.listings(db, found) if immo100.verified(found) else []
    listing = await _listing_of(db, found, request.query_params.get("bien"))
    src = (request.query_params.get("src") or "")[:10].upper()
    bob_key = None
    if immo100.verified(found):  # lot 175 : « Discuter avec Bob », seulement pour une fiche vérifiée avec le canal Site
        from app.services import site_chat

        bob_key = await site_chat.immo100_key(db, found.tenant_id)
    return _html(pages.agency_page(found, near, await _last_import(db, found.city), ads, listing,
                                   src if src.isalnum() else "", bob_key))


async def _listing_of(db, agency, product_id: str | None) -> dict | None:
    """Lot 144 — « Demander une visite » depuis les résultats : le bien choisi, s'il est bien à cette agence et disponible."""
    import uuid as _uuid

    from app.models.product import Product
    from app.services import immo100_search
    from app.services.product_sheets import estate_status

    if not product_id or not immo100.verified(agency):
        return None
    try:
        product = await db.get(Product, _uuid.UUID(product_id[:36]))
    except ValueError:
        return None
    if product is None or product.tenant_id != agency.tenant_id or not product.active or estate_status(product) != "Disponible":
        return None
    return immo100_search.card(product, agency)


@router.get("/immo100/revendiquer/{slug}/", response_class=HTMLResponse, include_in_schema=False)
async def claim_page(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Lot 141 — « C'est mon agence » en 3 étapes."""
    if moved := _moved(request):
        return moved
    found = await immo100.by_slug(db, slug)
    if found is None or found.removed_at or found.closed_at:
        return _html(pages.message_page("Fiche introuvable", "Cette agence n'est pas dans l'annuaire Immo100."), 404)
    return _html(pages.claim_page(found))


@router.get("/immo100/media/{name}", include_in_schema=False)
async def media(name: str):
    """Lot 141 — logos et photos des fiches vérifiées (JPEG réencodés par Immo100)."""
    if not immo100.MEDIA_RE.fullmatch(name) or not (immo100.MEDIA_DIR / name).is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return FileResponse(immo100.MEDIA_DIR / name, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=2592000, immutable"})


@router.get("/immo100/sitemap.xml", include_in_schema=False)
async def sitemap(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    from app.services import immo100_journal

    if moved := _moved(request):
        return moved
    agencies = [a for a in await immo100.agencies_of(db) if not immo100.is_test(a)]  # lot 179
    from app.services import immo100_price_pages as price_pages, immo100_prices

    extra = []  # lot 182 : prix au m² des régions, départements et communes (20 ventes au moins)
    for region in immo100_prices.REGIONS:
        deps = await _region_deps(db, region)
        if deps:
            extra.append(price_pages.url(region))
        for d in deps:
            extra.append(price_pages.url(d["slug"]))
            extra += [price_pages.url(c["slug"]) for c in d["communes"] if not c["city"]]
    return Response(pages.sitemap(agencies, list(all_zones()), await immo100_journal.published(db), extra=extra),
                    media_type="application/xml")


# --- Lot 142 : le journal ---------------------------------------------------------------------------------------------

JOURNAL_PAGE = 12


@router.get("/immo100/journal/", response_class=HTMLResponse, include_in_schema=False)
async def journal(request: Request, rubrique: str = "", db: AsyncSession = Depends(get_db)):
    from app.services import immo100_journal, immo100_journal_pages as jpages

    if moved := _moved(request):
        return moved
    current = rubrique if rubrique in jpages.FILTER_KIND else ""
    if current:
        items = await immo100_journal.published(db, jpages.FILTER_KIND[current], limit=60)
        return _html(jpages.index_page(items, current, 1, 1))
    every = await immo100_journal.published(db)
    pages_count = max(1, -(-len(every) // JOURNAL_PAGE))
    page = min(_page_number(request), pages_count)
    return _html(jpages.index_page(every[(page - 1) * JOURNAL_PAGE:page * JOURNAL_PAGE], "", page, pages_count))


@router.get("/immo100/journal", include_in_schema=False)
async def journal_slash() -> RedirectResponse:
    return RedirectResponse(immo100.url("journal/"), status_code=301)


@router.get("/immo100/journal/rss.xml", include_in_schema=False)
async def journal_rss(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    from app.services import immo100_journal, immo100_journal_pages as jpages

    if moved := _moved(request):
        return moved
    return Response(jpages.rss(await immo100_journal.published(db, limit=30)), media_type="application/rss+xml")


@router.get("/immo100/journal/partage/{name}", include_in_schema=False)
async def journal_image(name: str, db: AsyncSession = Depends(get_db)) -> Response:
    """Les 2 images carrées d'un article publié (publications de Naomy)."""
    import re

    from app.services import immo100_journal, immo100_journal_images

    match = re.fullmatch(r"([a-z0-9-]{1,140})-([12])\.png", name)
    article = await immo100_journal.by_slug(db, match.group(1)) if match else None
    if article is None or article.status != "PUBLISHED":
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    png = immo100_journal_images.render(article, int(match.group(2)), immo100.site_label(immo100.url()))
    return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/immo100/journal/{slug}/", response_class=HTMLResponse, include_in_schema=False)
async def journal_article(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    from app.services import immo100_journal

    if moved := _moved(request):
        return moved
    article = await immo100_journal.by_slug(db, slug)
    if article is None or article.status != "PUBLISHED":
        return _html(pages.message_page("Article introuvable", "Cet article n'est pas (ou plus) dans le journal Immo100."), 404)
    return _html(await render_article(db, article))


async def render_article(db, article, preview: bool = False) -> str:
    from app.services import immo100_journal, immo100_journal_pages as jpages

    related = [a for a in await immo100_journal.published(db, limit=4) if a.id != article.id][:3]
    agencies = immo100.ranked(await immo100.agencies_of(db, city=article.city, zone=article.zone)) if article.zone else None
    counts = await immo100.counts_by_zone(db) if article.kind == "PRIX" else None
    return jpages.article_page(article, related=related, agencies=agencies, zone_counts=counts, preview=preview)


@router.get("/api/v1/immo100/quartiers/prix", include_in_schema=False)
async def naomy_quarter_prices(request: Request, ville: str = "lyon", db: AsyncSession = Depends(get_db)) -> dict:
    """Lot 159 (contrat 1.12) — pour Naomy : prix médians DVF par quartier, signés comme le flux du journal."""
    from app.core.config import get_settings
    from app.services import naomy_bridge
    from app.services.immo100_sirene import CITIES

    secret = get_settings().naomy_platform_secret
    if not naomy_bridge.platform_signature_ok(secret, request.headers.get("x-platform-timestamp"),
                                              request.headers.get("x-platform-signature"), b""):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Signature invalide")
    if ville not in CITIES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Ville inconnue")
    return await immo100.quarter_prices(db, ville)


@router.get("/api/v1/immo100/journal/partages", include_in_schema=False)
async def naomy_shares(request: Request, ville: str | None = None, zone: str | None = None,
                       db: AsyncSession = Depends(get_db)) -> dict:
    """Pour Naomy : les 2 publications de chaque article publié depuis 30 jours (requête signée avec le secret partagé)."""
    from datetime import timedelta

    from app.core.config import get_settings
    from app.models.immo100 import JournalArticle
    from app.services import immo100_journal, naomy_bridge

    secret = get_settings().naomy_platform_secret
    if not naomy_bridge.platform_signature_ok(secret, request.headers.get("x-platform-timestamp"),
                                              request.headers.get("x-platform-signature"), b""):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Signature invalide")
    since = immo100_journal.today_paris() - timedelta(days=30)
    rows = (await db.execute(select(JournalArticle).where(JournalArticle.status == "PUBLISHED", JournalArticle.publish_on >= since)
                             .order_by(JournalArticle.publish_on))).scalars().all()
    # Contrat 1.10 (lot 153) : pour une agence, seulement les articles de sa ville (et les guides, valables partout),
    # ceux de son quartier d'abord.
    return {"publications": immo100_journal.naomy_feed(immo100_journal.for_place(list(rows), ville, zone))}


# --- Formulaires ---------------------------------------------------------------------------------------------------

class RequestIn(BaseModel):
    agency: str = Field("", max_length=140)
    project: str = Field("", max_length=12)
    message: str = Field("", max_length=4000)
    name: str = Field("", max_length=200)
    email: str = Field("", max_length=320)
    phone: str = Field("", max_length=40)
    consent: bool = False
    website: str = Field("", max_length=200)  # piège à robots
    src: str = Field("", max_length=12)  # lot 145 : QR code d'origine


class ReportIn(BaseModel):
    agency: str = Field("", max_length=140)
    kind: str = Field("", max_length=10)
    email: str = Field("", max_length=320)
    message: str = Field("", max_length=4000)
    website: str = Field("", max_length=200)
    # Lot 169 — contenu illicite (DSA, article 16) : page visée, nom, déclaration de bonne foi.
    page: str = Field("", max_length=600)
    name: str = Field("", max_length=200)
    good_faith: bool = False


def _bad(field: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"field": field, "message": message})


async def _limit(rate_limiter: RateLimiter, request: Request, name: str, per_ip: int) -> None:
    ip = request.client.host if request.client else "unknown"
    try:
        allowed = await rate_limiter.is_allowed(f"immo100-{name}:ip:{ip}", limit=per_ip, window_seconds=3600) and \
            await rate_limiter.is_allowed(f"immo100-{name}:all", limit=300, window_seconds=3600)
    except Exception:  # noqa: BLE001 — Redis indisponible : on refuse plutôt que d'ouvrir la porte aux robots
        allowed = False
    if not allowed:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail={"message": "Trop de demandes. Réessayez dans une heure."})


async def _visible_agency(db, slug: str) -> DirectoryAgency:
    found = await immo100.by_slug(db, slug)
    if found is None or found.removed_at or found.closed_at:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"message": "Cette fiche n'est plus disponible."})
    return found


@router.post("/api/v1/immo100/demandes", status_code=status.HTTP_201_CREATED)
async def create_request(payload: RequestIn, request: Request, db: AsyncSession = Depends(get_db),
                         rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    await _limit(rate_limiter, request, "demande", 10)
    agency = await _visible_agency(db, payload.agency)
    if payload.website:  # robot : on fait comme si
        return {"outcome": "SENT", "message": immo100.outcome_message(agency, "SENT"), "nearby_html": ""}
    if not immo100.reachable(agency):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail={"message": "Cette agence n'est pas encore joignable via Immo100."})
    if payload.project not in immo100.PROJECTS:
        raise _bad("project", "Choisissez votre projet.")
    message = immo100.clean_text(payload.message, 1500)
    if not message or len(message) < 10:
        raise _bad("message", "Décrivez votre demande en quelques mots.")
    email = immo100.clean_email(payload.email) if payload.email.strip() else None
    if payload.email.strip() and not email:
        raise _bad("email", "Cette adresse e-mail ne semble pas valide.")
    phone = immo100.clean_phone(payload.phone) if payload.phone.strip() else None
    if payload.phone.strip() and not phone:
        raise _bad("phone", "Indiquez un numéro français, par exemple 06 12 34 56 78.")
    if not email and not phone:
        raise _bad("email", "Indiquez votre e-mail ou votre téléphone, pour que l'agence puisse vous répondre.")
    if not payload.consent:
        raise _bad("consent", "Cochez la case pour accepter que vos coordonnées soient transmises à l'agence.")
    from app.services import immo100_kit

    origin = await immo100_kit.source_of(db, agency, payload.src) if payload.src else None
    req = await immo100.submit_request(db, agency, project=payload.project, message=message, qr_id=origin.id if origin else None,
                                       name=immo100.clean_text(payload.name, 80), email=email, phone=phone)
    near_html = "" if req.outcome == "SENT" else pages.nearby_html(await immo100.nearby(db, agency))
    return {"outcome": req.outcome, "message": immo100.outcome_message(agency, req.outcome), "nearby_html": near_html}


@router.post("/api/v1/immo100/signalements", status_code=status.HTTP_201_CREATED)
async def create_report(payload: ReportIn, request: Request, db: AsyncSession = Depends(get_db),
                        rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    await _limit(rate_limiter, request, "signalement", 5)
    if payload.kind == "ILLEGAL":
        return await _illegal_content(payload, db)
    agency = await _visible_agency(db, payload.agency)
    thanks = {"CLAIM": "Merci. L'équipe Immo100 vous contacte pour vérifier que vous êtes bien cette agence.",
              "REMOVAL": "Merci. Votre demande de retrait est transmise à l'équipe Immo100, qui vous répond par e-mail.",
              "ERROR": "Merci. Votre signalement est transmis à l'équipe Immo100."}
    if payload.website:
        return {"message": thanks.get(payload.kind, thanks["ERROR"])}
    if payload.kind not in immo100.REPORT_KINDS:
        raise _bad("kind", "Choisissez votre demande.")
    email = immo100.clean_email(payload.email)
    if not email:
        raise _bad("email", "Indiquez une adresse e-mail valide, pour que l'équipe puisse vous répondre.")
    await immo100.submit_report(db, agency, kind=payload.kind, email=email,
                                message=immo100.clean_text(payload.message, 1000))
    return {"message": thanks[payload.kind]}


async def _illegal_content(payload: ReportIn, db: AsyncSession) -> dict:
    """Lot 169 — DSA, article 16 : signalement précis et motivé, accusé de réception par e-mail."""
    from app.services import immo100_notices as notices

    done = {"message": "Merci. Votre signalement est enregistré : vous recevez un accusé de réception par e-mail, "
                       "puis la décision de l'équipe Immo100."}
    if payload.website:
        return done
    agency = await immo100.by_slug(db, payload.agency) if payload.agency.strip() else None
    page = notices.clean_page(payload.page) or (immo100.agency_url(agency) if agency is not None else None)
    if page is None:
        raise _bad("page", "Indiquez l'adresse de la page d'Immo100 concernée (elle commence par " + immo100.url() + ").")
    if agency is None:
        agency = await notices.agency_of_page(db, page)
    explanation = immo100.clean_text(payload.message, 2000)
    if not explanation or len(explanation) < 20:
        raise _bad("message", "Expliquez pourquoi ce contenu est illicite (20 caractères au moins).")
    name = immo100.clean_text(payload.name, 120)
    if not name:
        raise _bad("name", "Indiquez votre nom.")
    email = immo100.clean_email(payload.email)
    if not email:
        raise _bad("email", "Indiquez une adresse e-mail valide, pour recevoir la décision.")
    if not payload.good_faith:
        raise _bad("good_faith", "Cochez la déclaration de bonne foi.")
    report = await notices.submit(db, page_url=page, agency=agency, explanation=explanation, name=name, email=email)
    return {**done, "reference": report.reference}


@router.get("/immo100/signaler/", response_class=HTMLResponse, include_in_schema=False)
async def report_page(request: Request, page: str = ""):
    """Lot 169 — « Signaler un contenu » : lien en bas de toutes les pages d'Immo100 (page préremplie)."""
    from app.services import immo100_notices as notices

    return _moved(request) or _html(pages.report_page(notices.clean_page(page) or ""))


@router.get("/api/v1/immo100/desinscription/{token}", response_class=HTMLResponse, include_in_schema=False)
async def unsubscribe(token: str, db: AsyncSession = Depends(get_db)) -> HTMLResponse:
    agency = await immo100.opt_out(db, token[:64])
    if agency is None:
        return _html(pages.message_page("Lien inconnu", "Ce lien de désinscription n'est pas valide."), 404)
    return _html(pages.message_page(
        "Désinscription enregistrée", f"{agency.name} ne recevra plus de messages d'Immo100. Sa fiche reste dans "
                                      f"l'annuaire, sans formulaire de contact. Pour la retirer, utilisez « Signaler une "
                                      f"erreur ou demander le retrait » sur la fiche."))


# --- Lot 141 : revendication d'une fiche --------------------------------------------------------------------------

class ClaimIn(BaseModel):
    agency: str = Field("", max_length=140)
    first_name: str = Field("", max_length=120)
    last_name: str = Field("", max_length=120)
    role: str = Field("", max_length=80)
    email: str = Field("", max_length=320)
    phone: str = Field("", max_length=40)
    consent: bool = False
    website: str = Field("", max_length=200)  # piège à robots


class CodeIn(BaseModel):
    method: str = Field("", max_length=20)


class VerifyIn(BaseModel):
    code: str = Field("", max_length=12)
    password: str = Field("", max_length=200)


def _claim_error(exc) -> HTTPException:
    detail = {"message": exc.message}
    if exc.field:
        detail["field"] = exc.field
    return HTTPException(exc.status, detail=detail)


async def _open_claim(db, token: str):
    from app.services import immo100_claims

    claim = await immo100_claims.by_token(db, token)
    if claim is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"message": "Cette demande n'existe plus. Recommencez depuis la fiche."})
    agency = await db.get(DirectoryAgency, claim.agency_id)
    if agency is None or agency.removed_at or agency.closed_at:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"message": "Cette fiche n'est plus disponible."})
    return claim, agency


@router.post("/api/v1/immo100/revendications", status_code=status.HTTP_201_CREATED)
async def start_claim(payload: ClaimIn, request: Request, db: AsyncSession = Depends(get_db),
                      rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    from app.services import immo100_claims

    await _limit(rate_limiter, request, "revendication", 10)
    agency = await _visible_agency(db, payload.agency)
    if payload.website:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"message": "Envoi impossible."})
    first, last = immo100.clean_text(payload.first_name, 60), immo100.clean_text(payload.last_name, 60)
    if not first:
        raise _bad("first_name", "Indiquez votre prénom.")
    if not last:
        raise _bad("last_name", "Indiquez votre nom.")
    if payload.role not in immo100_claims.ROLES:
        raise _bad("role", "Choisissez votre fonction.")
    email = immo100.clean_email(payload.email)
    if not email:
        raise _bad("email", "Indiquez une adresse e-mail valide.")
    phone = immo100.clean_phone(payload.phone) if payload.phone.strip() else None
    if payload.phone.strip() and not phone:
        raise _bad("phone", "Indiquez un numéro français, par exemple 06 12 34 56 78.")
    if not payload.consent:
        raise _bad("consent", "Cochez la case pour certifier que vous représentez cette agence.")
    try:
        claim, token = await immo100_claims.start(db, agency, first_name=first, last_name=last, role=payload.role,
                                                  email=email, phone=phone)
    except immo100_claims.ClaimError as exc:
        raise _claim_error(exc) from None
    return {"token": token, "methods": immo100_claims.methods(agency, claim.email)}


@router.post("/api/v1/immo100/revendications/{token}/code")
async def claim_code(token: str, payload: CodeIn, request: Request, db: AsyncSession = Depends(get_db),
                     rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    from app.services import immo100_claims

    await _limit(rate_limiter, request, "code", 20)
    claim, agency = await _open_claim(db, token)
    try:
        target = await immo100_claims.send_code(db, claim, agency, payload.method)
    except immo100_claims.ClaimError as exc:
        raise _claim_error(exc) from None
    return {"target": target}


@router.post("/api/v1/immo100/revendications/{token}/verifier")
async def claim_verify(token: str, payload: VerifyIn, request: Request, db: AsyncSession = Depends(get_db),
                       rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    from app.services import immo100_claims

    await _limit(rate_limiter, request, "verifier", 30)
    claim, agency = await _open_claim(db, token)
    try:
        return await immo100_claims.verify(db, claim, agency, payload.code, payload.password)
    except immo100_claims.ClaimError as exc:
        raise _claim_error(exc) from None


@router.post("/api/v1/immo100/revendications/{token}/justificatif")
async def claim_document(token: str, request: Request, file: UploadFile = File(...), doc_type: str = Form(""),
                         db: AsyncSession = Depends(get_db), rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    from app.services import immo100_claims

    await _limit(rate_limiter, request, "justificatif", 10)
    claim, agency = await _open_claim(db, token)
    content = await file.read(immo100_claims.MAX_DOC_BYTES + 1)
    try:
        await immo100_claims.attach_document(db, claim, agency, content, doc_type)
    except immo100_claims.ClaimError as exc:
        raise _claim_error(exc) from None
    return {"message": f"L'équipe Immo100 vérifie votre document sous 48 heures ouvrées et vous écrit à {claim.email}. "
                       f"Une fois vérifiée, vous recevrez un lien pour ouvrir votre espace."}



# --- Lot 144 : « Que cherchez-vous ? », vendeurs, alertes, recherche d'agence ------------------------------------

@router.get("/immo100/chercher/", include_in_schema=False)
async def understand_search(request: Request, q: str = "", projet: str = "ACHAT",
                            rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> RedirectResponse:
    """La phrase du visiteur devient des critères (pastilles) ; vendre ou faire estimer mène au parcours vendeur."""
    from urllib.parse import urlencode

    from app.services import immo100_search

    text = " ".join(q.split())[:immo100_search.MAX_TEXT]
    ip = request.client.host if request.client else "unknown"
    try:
        ai_ok = await rate_limiter.is_allowed(f"immo100-ai:ip:{ip}", limit=30, window_seconds=3600)
    except Exception:  # noqa: BLE001
        ai_ok = False

    async def no_ai(_text):
        return None
    if projet in ("VENTE", "ESTIMER"):
        c = await immo100_search.understand(text, None, None if ai_ok else no_ai)
        params = {k: c[k] for k in ("type", "zone", "surface", "pieces") if c.get(k) and (k != "zone" or c[k] in all_zones())}
        if projet == "ESTIMER":
            params["objectif"] = "estimer"
        return RedirectResponse(immo100.url("vendre/") + ("?" + urlencode(params) if params else ""), status_code=303)
    c = await immo100_search.understand(text, projet, None if ai_ok else no_ai)
    return RedirectResponse(immo100.url("biens/") + "?" + immo100_search.to_query(c, text), status_code=303)


@router.get("/immo100/biens/", response_class=HTMLResponse, include_in_schema=False)
async def listings_page(request: Request, db: AsyncSession = Depends(get_db)):
    from app.services import immo100_find_pages, immo100_search

    if moved := _moved(request):
        return moved
    c = immo100_search.from_query(request.query_params)
    q = " ".join((request.query_params.get("q") or "").split())[:immo100_search.MAX_TEXT]
    items = await immo100_search.search(db, c)
    zone = c.get("zone")
    zone_conf = all_zones().get(zone or "")
    prices = await immo100.zone_prices(db, zone_conf["postal_code"]) if zone_conf else None
    agencies = []
    if zone:
        agencies = immo100.ranked(await immo100.agencies_of(db, city=zone_conf["city"] if zone_conf else zone,
                                                            zone=zone if zone_conf else None))
    return _html(immo100_find_pages.results_page(c, q, items, prices, agencies, len(agencies)))


@router.get("/immo100/vendre/", response_class=HTMLResponse, include_in_schema=False)
async def seller_page(request: Request, db: AsyncSession = Depends(get_db)):
    from app.services import immo100_find_pages, immo100_search

    if moved := _moved(request):
        return moved
    p = request.query_params
    details = immo100_search.clean({"type": p.get("type"), "zone": p.get("zone"), "surface": p.get("surface"),
                                    "pieces": p.get("pieces")})
    if p.get("type") == "AUTRE":
        details["type"] = "AUTRE"
    if p.get("delai") in immo100.DELAYS:
        details["delai"] = p.get("delai")
    zone = details.get("zone") if details.get("zone") in all_zones() else None
    details.pop("zone", None)
    if zone:
        details["zone"] = zone
    verified, others, prices = [], [], None
    if zone:
        conf = all_zones()[zone]
        prices = await immo100.zone_prices(db, conf["postal_code"])
        here = immo100.ranked(await immo100.agencies_of(db, city=conf["city"], zone=zone))
        verified = [(a, None) for a in here if immo100.verified(a) and immo100.reachable(a)]
        if len(verified) < 3:
            city = [a for a in immo100.ranked(await immo100.agencies_of(db, city=conf["city"]))
                    if immo100.verified(a) and immo100.reachable(a) and a.zone != zone]
            verified += [(a, f"proche, {all_zones().get(a.zone or '', {}).get('label', '')}") for a in city[:3 - len(verified)]]
        others = [a for a in here if not immo100.verified(a)]
    return _html(immo100_find_pages.seller_page(details, p.get("objectif") == "estimer", prices, verified, others))


class EstimateIn(BaseModel):
    agencies: list[str] = Field(default_factory=list, max_length=10)
    details: dict = Field(default_factory=dict)
    name: str = Field("", max_length=200)
    email: str = Field("", max_length=320)
    phone: str = Field("", max_length=40)
    message: str = Field("", max_length=2000)
    consent: bool = False
    website: str = Field("", max_length=200)


@router.post("/api/v1/immo100/estimations", status_code=status.HTTP_201_CREATED)
async def create_estimation(payload: EstimateIn, request: Request, db: AsyncSession = Depends(get_db),
                            rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    """Lot 144 — demande d'estimation à 3 agences vérifiées au plus (décision du 21/12, en attendant l'abonnement Bob)."""
    from app.services import immo100_search

    await _limit(rate_limiter, request, "estimation", 5)
    if payload.website:
        return {"message": "Votre demande a été transmise."}
    slugs = list(dict.fromkeys(payload.agencies))
    if not slugs:
        raise _bad("agency", "Choisissez au moins une agence.")
    if len(slugs) > immo100.MAX_SELLER_AGENCIES:
        raise _bad("agency", "Choisissez 3 agences au plus.")
    agencies = []
    for slug in slugs:
        agency = await _visible_agency(db, slug)
        if not (immo100.verified(agency) and immo100.reachable(agency)):
            raise HTTPException(status.HTTP_409_CONFLICT,
                                detail={"message": f"{agency.name} ne reçoit pas les demandes d'estimation via Immo100."})
        agencies.append(agency)
    details = immo100_search.clean({k: payload.details.get(k) for k in ("type", "zone", "surface", "pieces")})
    if payload.details.get("type") == "AUTRE":
        details["type"] = "AUTRE"
    if payload.details.get("delai") in immo100.DELAYS:
        details["delai"] = payload.details["delai"]
    email = immo100.clean_email(payload.email) if payload.email.strip() else None
    if payload.email.strip() and not email:
        raise _bad("email", "Cette adresse e-mail ne semble pas valide.")
    phone = immo100.clean_phone(payload.phone) if payload.phone.strip() else None
    if payload.phone.strip() and not phone:
        raise _bad("phone", "Indiquez un numéro français, par exemple 06 12 34 56 78.")
    if not email and not phone:
        raise _bad("email", "Indiquez votre e-mail ou votre téléphone, pour que les agences puissent vous répondre.")
    if not payload.consent:
        raise _bad("consent", "Cochez la case pour accepter que vos coordonnées soient transmises aux agences choisies.")
    sent = await immo100.submit_estimation(db, agencies, details=details, message=immo100.clean_text(payload.message, 1000),
                                           name=immo100.clean_text(payload.name, 80), email=email, phone=phone)
    names = [a.name for a, r in zip(agencies, sent) if r.outcome == "SENT"]
    return {"message": f"Votre demande a été transmise à {', '.join(names)}. Chaque agence vous répond directement."}


class AlertIn(BaseModel):
    criteria: dict = Field(default_factory=dict)
    email: str = Field("", max_length=320)
    consent: bool = False
    website: str = Field("", max_length=200)


@router.post("/api/v1/immo100/alertes", status_code=status.HTTP_201_CREATED)
async def create_alert(payload: AlertIn, request: Request, db: AsyncSession = Depends(get_db),
                       rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    from app.services import immo100_alerts

    await _limit(rate_limiter, request, "alerte", 5)
    done = {"message": "C'est presque fini : ouvrez l'e-mail que nous venons de vous envoyer pour confirmer l'alerte."}
    if payload.website:
        return done
    email = immo100.clean_email(payload.email)
    if not email:
        raise _bad("email", "Indiquez une adresse e-mail valide.")
    if not payload.consent:
        raise _bad("consent", "Cochez la case pour accepter de recevoir ces e-mails.")
    try:
        await immo100_alerts.create(db, email, payload.criteria)
    except immo100_alerts.AlertError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"message": str(exc)}) from None
    return done


@router.get("/api/v1/immo100/alertes/{token}/confirmer", response_class=HTMLResponse, include_in_schema=False)
async def confirm_alert(token: str, db: AsyncSession = Depends(get_db)) -> HTMLResponse:
    from app.services import immo100_alerts

    alert = await immo100_alerts.by_token(db, token)
    if alert is None:
        return _html(pages.message_page("Lien inconnu", "Cette alerte n'existe plus. Vous pouvez en créer une nouvelle depuis une recherche."), 404)
    await immo100_alerts.confirm(db, alert)
    return _html(pages.message_page("Alerte confirmée", f"Vous recevrez un e-mail quand un nouveau bien d'une agence vérifiée "
                                                       f"correspondra à votre recherche ({immo100_alerts.summary(alert.criteria)}). "
                                                       f"Chaque e-mail permet d'arrêter l'alerte en un clic."))


@router.get("/api/v1/immo100/alertes/{token}/arreter", response_class=HTMLResponse, include_in_schema=False)
async def stop_alert(token: str, db: AsyncSession = Depends(get_db)) -> HTMLResponse:
    from app.services import immo100_alerts

    alert = await immo100_alerts.by_token(db, token)
    if alert is not None:
        await immo100_alerts.stop(db, alert)
    return _html(pages.message_page("Alerte arrêtée", "Vous ne recevrez plus d'e-mail pour cette recherche. Votre adresse a été effacée."))


@router.get("/api/v1/immo100/agences")
async def find_agency(request: Request, nom: str = "", db: AsyncSession = Depends(get_db),
                      rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    """Lot 144 — « Vous êtes une agence ? » : suggestions pendant la frappe (6 au plus)."""
    await _limit(rate_limiter, request, "agences", 300)
    query = " ".join(nom.split())[:80]
    if len(query) < 2:
        return {"agences": []}
    found = await immo100.search_agencies(db, query, limit=6)
    zones = all_zones()
    return {"agences": [{"name": a.name, "place": zones.get(a.zone or "", {}).get("label") or a.commune or "",
                         "url": immo100.agency_url(a), "claim_url": immo100.claim_url(a), "verified": immo100.verified(a)}
                        for a in found]}



# --- Lot 145 : kit QR ---------------------------------------------------------------------------------------------

@router.get("/immo100/q/{code}", include_in_schema=False)
async def short_link(code: str, request: Request, db: AsyncSession = Depends(get_db)) -> RedirectResponse:
    """L'adresse courte d'un QR code : un scan compté (jamais de donnée personnelle), puis la destination du moment."""
    from app.services import immo100_kit

    qr = await immo100_kit.by_code(db, code)
    if qr is None:
        return RedirectResponse(immo100.url(), status_code=302)
    await immo100_kit.scan(db, qr, request.headers.get("user-agent"))
    return RedirectResponse(await immo100_kit.target(db, qr), status_code=302)  # 302 : la destination peut changer


@router.get("/immo100/badge.svg", include_in_schema=False)
async def badge_svg() -> Response:
    from app.services import immo100_kit

    return Response(immo100_kit.badge_svg(), media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=604800"})


@router.get("/immo100/badge.png", include_in_schema=False)
async def badge_png() -> Response:
    from app.services import immo100_kit

    return Response(immo100_kit.badge_png(), media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})
