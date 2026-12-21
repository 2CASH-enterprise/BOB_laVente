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
