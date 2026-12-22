"""
Lot 141 — « Ma fiche Immo100 » dans l'espace de l'agence : ce que voient les clients sur la fiche publique.
Les informations professionnelles (carte, garantie, médiateur, barème) restent dans le profil d'agence de Bob
(une seule saisie : elles servent aussi à Bob quand il répond). Les biens viennent des produits de l'agence.
"""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_role
from app.services import immo100

router = APIRouter(prefix="/api/v1/tenants/me/immo100", tags=["immo100"])

MAX_IMAGE_BYTES = 8 * 1024 * 1024
KINDS = {"logo": ("logo_url", 512), "photo": ("photo_url", 1800)}


class FicheIn(BaseModel):
    public_phone: str = Field("", max_length=40)
    public_website: str = Field("", max_length=400)
    hours: str = Field("", max_length=400)
    description: str = Field("", max_length=1200)


def _bad(field: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message)  # texte simple : le tableau de bord l'affiche tel quel


async def _mine(db, user: CurrentUser):
    agency = await immo100.of_tenant(db, user.tenant_id)
    if agency is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Aucune fiche Immo100 n'est rattachée à votre espace.")
    return agency


async def _out(db, agency) -> dict:
    from app.models.tenant import Tenant

    tenant = await db.get(Tenant, agency.tenant_id)
    profile = (tenant.real_estate_profile or {}) if tenant else {}
    ads = await immo100.listings(db, agency)
    return {
        "linked": True, "name": agency.name, "url": immo100.agency_url(agency), "siren": agency.siren,
        "address": ", ".join(filter(None, [agency.address, f"{agency.postal_code or ''} {agency.commune or ''}".strip()])),
        "verified_at": agency.verified_at.isoformat() if agency.verified_at else None,
        "public_phone": immo100.phone_label(agency.public_phone) or "", "public_website": agency.public_website or "",
        "hours": agency.hours or "", "description": agency.description or "",
        "logo": immo100.media_url(agency.logo_url), "photo": immo100.media_url(agency.photo_url),
        "pro": {k: profile.get(k) or "" for k in ("card", "guarantee", "mediator", "fees_url")},
        "listings": ads, "listings_count": len(ads),
        "views_month": agency.views_month_count if agency.views_month == immo100.month_of(immo100.now_utc()) else 0,
        "views_total": agency.views_total, "requests": await immo100.requests_this_month(db, agency),
        "reachable": immo100.reachable(agency),
    }


@router.get("/home")
async def home(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Lot 148 — accueil de l'espace agence Immo100 : chiffres du mois et dernières demandes (sans données du client)."""
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models.immo100 import AgencyQrCode, DirectoryRequest
    from app.services import immo100_kit as kit

    agency = await immo100.of_tenant(db, user.tenant_id)
    if agency is None:
        return {"linked": False}
    now = datetime.now(timezone.utc)
    first, end = kit.month_bounds(now.astimezone(immo100.PARIS).date())
    month = immo100.month_of(now)
    rows = (await db.execute(select(DirectoryRequest.project, DirectoryRequest.created_at, AgencyQrCode.support)
                             .outerjoin(AgencyQrCode, AgencyQrCode.id == DirectoryRequest.qr_id)
                             .where(DirectoryRequest.agency_id == agency.id, DirectoryRequest.outcome == "SENT")
                             .order_by(DirectoryRequest.created_at.desc()).limit(5))).all()
    sellers = (await db.execute(select(DirectoryRequest.id).where(
        DirectoryRequest.agency_id == agency.id, DirectoryRequest.month == month, DirectoryRequest.outcome == "SENT",
        DirectoryRequest.project == "VENTE"))).all()
    scans = (await kit.stats(db, agency, first, end))["scans"] if kit.available() and immo100.verified(agency) else None
    return {"linked": True, "name": agency.name, "url": immo100.agency_url(agency), "verified": immo100.verified(agency),
            "views_month": agency.views_month_count if agency.views_month == month else 0,
            "requests_month": (await immo100.requests_this_month(db, agency))["received"], "sellers_month": len(sellers),
            "scans_month": scans,
            "recent": [{"project": immo100.PROJECTS.get(p, p), "seller": p == "VENTE",
                        "origin": kit.SUPPORTS[sup][0] if sup in kit.SUPPORTS else "Votre fiche Immo100",
                        "at": at.isoformat() if at else None} for p, at, sup in rows]}


@router.get("")
async def get_fiche(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    agency = await immo100.of_tenant(db, user.tenant_id)
    if agency is None:
        return {"linked": False}
    return await _out(db, agency)


@router.put("", dependencies=[Depends(require_role("ADMIN"))])
async def put_fiche(payload: FicheIn, user: CurrentUser = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)) -> dict:
    agency = await _mine(db, user)
    phone = immo100.clean_phone(payload.public_phone) if payload.public_phone.strip() else None
    if payload.public_phone.strip() and not phone:
        raise _bad("public_phone", "Indiquez un numéro français, par exemple 04 12 34 56 78.")
    site = immo100.clean_site(payload.public_website)
    if payload.public_website.strip() and not site:
        raise _bad("public_website", "Cette adresse web ne semble pas valide, par exemple lumiere-immo.fr.")
    hours = immo100.clean_text(payload.hours, immo100.HOURS_MAX + 1)
    if hours and len(hours) > immo100.HOURS_MAX:
        raise _bad("hours", f"Horaires : {immo100.HOURS_MAX} caractères au plus.")
    description = immo100.clean_text(payload.description, immo100.DESCRIPTION_MAX + 1)
    if description and len(description) > immo100.DESCRIPTION_MAX:
        raise _bad("description", f"Présentation : {immo100.DESCRIPTION_MAX} caractères au plus.")
    agency.public_phone, agency.public_website, agency.hours, agency.description = phone, site, hours, description
    await db.commit()
    return await _out(db, agency)


@router.post("/{kind}", dependencies=[Depends(require_role("ADMIN"))])
async def upload_image(kind: str, file: UploadFile = File(...), user: CurrentUser = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> dict:
    if kind not in KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    agency = await _mine(db, user)
    content = await file.read(MAX_IMAGE_BYTES + 1)
    if not content:
        raise _bad("file", "Ajoutez une image.")
    if len(content) > MAX_IMAGE_BYTES:
        raise _bad("file", "Image trop lourde : 8 Mo au plus.")
    field, side = KINDS[kind]
    try:
        name = immo100.save_media(content, side)
    except Exception:  # noqa: BLE001 — fichier illisible
        raise _bad("file", "Cette image n'a pas pu être lue. Envoyez un JPEG ou un PNG.") from None
    immo100.drop_media(getattr(agency, field))
    setattr(agency, field, name)
    await db.commit()
    return await _out(db, agency)


@router.delete("/{kind}", dependencies=[Depends(require_role("ADMIN"))])
async def delete_image(kind: str, user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    if kind not in KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    agency = await _mine(db, user)
    field = KINDS[kind][0]
    immo100.drop_media(getattr(agency, field))
    setattr(agency, field, None)
    await db.commit()
    return await _out(db, agency)


# --- Lot 145 : « Mon kit Immo100 » ---------------------------------------------------------------------------------

KIT_SUPPORTS = ("VITRINE", "AUTOCOLLANT", "CARTE", "ENTETE", "SIGNATURE", "BADGE", "RESEAUX", "QR")


async def _kit_agency(db, user: CurrentUser):
    from app.services import immo100_kit

    agency = await _mine(db, user)
    if not immo100.verified(agency):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Le kit est réservé aux agences vérifiées.")
    if not immo100_kit.available():
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Votre kit sera disponible dès l'ouverture d'immo100.fr.")
    return agency


async def _profile(db, agency) -> dict:
    from app.models.tenant import Tenant

    tenant = await db.get(Tenant, agency.tenant_id)
    return (tenant.real_estate_profile or {}) if tenant else {}


@router.get("/kit")
async def kit(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    from datetime import timedelta

    from sqlalchemy import select

    from app.models.product import Product
    from app.services import immo100_kit as k
    from app.services.product_sheets import estate_status

    agency = await _mine(db, user)
    if not k.available() or not immo100.verified(agency):
        return {"available": False}
    supports = []
    today = k.now_utc().astimezone(immo100.PARIS).date()
    first, end = k.month_bounds(today)
    prev_first, prev_end = k.month_bounds(first - timedelta(days=1))
    for code in KIT_SUPPORTS:
        qr = await k.qr_for(db, agency, code)
        label, desc = k.SUPPORTS[code]
        supports.append({"support": code, "label": label, "description": desc, "url": k.short_label(qr)})
    rows = (await db.execute(select(Product).where(Product.tenant_id == agency.tenant_id, Product.active.is_(True))
                             .order_by(Product.created_at.desc()).limit(100))).scalars().all()
    listings = [{"id": str(p.id), "title": p.name, "missing": k.compliance(p)} for p in rows if estate_status(p) == "Disponible"]
    month = await k.stats(db, agency, first, end)
    return {"available": True, "supports": supports, "listings": listings, "site": await _site(db, agency, month),
            "month": month, "previous": await k.stats(db, agency, prev_first, prev_end)}


async def _site(db, agency, month: dict) -> dict:
    """Lot 149 — le bouton WhatsApp pour le site de l'agence (seulement une fois son WhatsApp relié)."""
    from app.services import immo100_kit as k

    cp, account = await k.site_contact_point(db, agency)
    if cp is None:
        return {"connected": False}
    qr = await k.qr_for(db, agency, "SITEWA")
    clicks = next((s["scans"] for s in month["supports"] if s["support"] == "SITEWA"), 0)
    return {"connected": True, "url": k.short_label(qr), "message": cp.greeting, "clicks_month": clicks,
            "snippets": {shape: k.site_snippet(qr, shape) for shape in k.SITE_SHAPES}}


class SiteButtonIn(BaseModel):
    message: str = Field(default="", max_length=300)


@router.put("/kit/site", dependencies=[Depends(require_role("ADMIN"))])
async def kit_site(payload: SiteButtonIn, user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Lot 149 — change le message déjà écrit pour le visiteur (le code collé sur le site ne change pas)."""
    from app.services import immo100_kit as k

    agency = await _kit_agency(db, user)
    cp, _ = await k.site_contact_point(db, agency)
    if cp is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Connectez d'abord votre WhatsApp pour que Bob réponde aux visiteurs de votre site.")
    cp.greeting = k.clean_greeting(payload.message)
    await db.commit()
    return {"message": cp.greeting}


@router.get("/kit/bien/{product_id}")
async def kit_bien(product_id: str, taille: str = "A4", user: CurrentUser = Depends(get_current_user),
                   db: AsyncSession = Depends(get_db)):
    import uuid as _uuid

    from fastapi.responses import HTMLResponse

    from app.models.product import Product
    from app.services import immo100_kit as k

    agency = await _kit_agency(db, user)
    try:
        product = await db.get(Product, _uuid.UUID(product_id[:36]))
    except ValueError:
        product = None
    if product is None or product.tenant_id != agency.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Bien introuvable.")
    qr = await k.qr_for(db, agency, "BIEN", product)
    return HTMLResponse(k.bien(agency, product, qr, await _profile(db, agency), "A3" if taille == "A3" else "A4"),
                        headers={"Cache-Control": "no-store"})


@router.get("/kit/{support}")
async def kit_support(support: str, taille: str = "A4", format: str = "png", user: CurrentUser = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    from fastapi.responses import HTMLResponse, Response

    from app.models.user import User
    from app.services import immo100_kit as k

    if support not in KIT_SUPPORTS:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    agency = await _kit_agency(db, user)
    qr = await k.qr_for(db, agency, support)
    no_store = {"Cache-Control": "no-store"}
    if support == "VITRINE":
        return HTMLResponse(k.vitrine(agency, qr, "A3" if taille == "A3" else "A4"), headers=no_store)
    if support == "AUTOCOLLANT":
        return HTMLResponse(k.autocollant(agency, qr), headers=no_store)
    if support == "CARTE":
        return HTMLResponse(k.carte(agency, qr), headers=no_store)
    if support == "ENTETE":
        return Response(k.entete_png(agency, qr, await _profile(db, agency)), media_type="image/png", headers=no_store)
    if support == "RESEAUX":
        return Response(k.reseaux_png(agency, qr), media_type="image/png", headers=no_store)
    if support == "QR":
        if format == "svg":
            return Response(k.qr_svg(k.short_url(qr)), media_type="image/svg+xml", headers=no_store)
        return Response(k.qr_png(k.short_url(qr)), media_type="image/png", headers=no_store)
    if support == "SIGNATURE":
        me = await db.get(User, user.user_id)
        return {"html": k.signature_html(agency, qr, me.full_name if me else None, None)}
    return {"html": k.badge_snippet(qr)}
