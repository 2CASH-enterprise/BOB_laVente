"""Lot 139 — formations AgenC'AI : routes publiques de la page agenc-ai.com/formations/ (sans compte)."""
import html
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import RateLimiter
from app.core.rate_limit_dependency import get_rate_limiter
from app.services import trainings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/formations", tags=["formations"])


class RegistrationIn(BaseModel):
    full_name: str = Field("", max_length=200)
    whatsapp: str = Field("", max_length=40)
    email: str = Field("", max_length=320)
    country: str = Field("", max_length=60)
    profile: str = Field("", max_length=60)
    consent: bool = False
    website: str = Field("", max_length=200)  # piège à robots : champ caché, toujours vide pour une personne


class PaymentIn(BaseModel):
    reference: str = Field("", max_length=20)
    email: str = Field("", max_length=320)
    transaction: str = Field("", max_length=100)
    payer: str = Field("", max_length=40)
    website: str = Field("", max_length=200)


class BrochureIn(BaseModel):
    email: str = Field("", max_length=320)
    country: str = Field("", max_length=60)
    website: str = Field("", max_length=200)


def _bad(field: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"field": field, "message": message})


async def _limit(rate_limiter: RateLimiter, request: Request, name: str, per_ip: int) -> None:
    ip = request.client.host if request.client else "unknown"
    try:
        allowed = await rate_limiter.is_allowed(f"formations-{name}:ip:{ip}", limit=per_ip, window_seconds=3600) and \
            await rate_limiter.is_allowed(f"formations-{name}:all", limit=300, window_seconds=3600)
    except Exception:  # noqa: BLE001 — Redis indisponible : on refuse plutôt que d'ouvrir la porte aux robots
        allowed = False
    if not allowed:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            detail={"message": "Trop de demandes. Réessayez dans une heure."})


@router.get("/session")
async def session() -> dict:
    return trainings.session_view()


@router.post("/inscriptions", status_code=status.HTTP_201_CREATED)
async def register(payload: RegistrationIn, request: Request, db: AsyncSession = Depends(get_db),
                   rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    await _limit(rate_limiter, request, "inscription", 10)
    view = trainings.session_view()
    if payload.website:
        return {"reference": trainings.new_reference(), "created": True, "payment": view["payment"]}
    if not view["open"]:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"message": "Les inscriptions à cette masterclass sont closes."})
    name = trainings.clean_text(payload.full_name, 120)
    if not name or len(name) < 2:
        raise _bad("full_name", "Indiquez votre nom et votre prénom.")
    whatsapp = trainings.clean_phone(payload.whatsapp)
    if not whatsapp:
        raise _bad("whatsapp", "Indiquez votre numéro WhatsApp avec l'indicatif du pays (ex. +225 07 00 00 00 00).")
    email = trainings.clean_email(payload.email)
    if not email:
        raise _bad("email", "Indiquez une adresse e-mail valide.")
    if payload.country not in trainings.COUNTRIES:
        raise _bad("country", "Choisissez votre pays.")
    if payload.profile not in trainings.PROFILES:
        raise _bad("profile", "Choisissez votre profil.")
    if not payload.consent:
        raise _bad("consent", "Cochez la case pour accepter les conditions.")
    row, created = await trainings.register(db, full_name=name, whatsapp=whatsapp, email=email,
                                            country=payload.country, profile=payload.profile)
    return {"reference": row.reference, "created": created, "payment": view["payment"]}


@router.post("/inscriptions/paiement")
async def declare_payment(payload: PaymentIn, request: Request, db: AsyncSession = Depends(get_db),
                          rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    await _limit(rate_limiter, request, "paiement", 10)
    if payload.website:
        return {"declared": True}
    reference = (payload.reference or "").strip().upper()
    if not trainings.REFERENCE_RE.match(reference):
        raise _bad("reference", "Indiquez votre référence (ex. F-7K3QX).")
    email = trainings.clean_email(payload.email)
    if not email:
        raise _bad("email", "Indiquez l'adresse e-mail de votre inscription.")
    transaction = trainings.clean_text(payload.transaction, 60)
    if not transaction or len(transaction) < 4:
        raise _bad("transaction", "Indiquez le numéro de transaction reçu par SMS.")
    payer = trainings.clean_phone(payload.payer)
    if not payer:
        raise _bad("payer", "Indiquez le numéro qui a payé, avec l'indicatif du pays.")
    row = await trainings.declare_payment(db, reference=reference, email=email, transaction=transaction, payer=payer)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail={"message": "Aucune inscription ne correspond à cette référence et à cet e-mail."})
    return {"declared": True}


@router.post("/plaquette")
async def brochure(payload: BrochureIn, request: Request, db: AsyncSession = Depends(get_db),
                   rate_limiter: RateLimiter = Depends(get_rate_limiter)) -> dict:
    await _limit(rate_limiter, request, "plaquette", 10)
    if payload.website:
        return {"url": trainings.brochure_url()}
    email = trainings.clean_email(payload.email)
    if not email:
        raise _bad("email", "Indiquez une adresse e-mail valide.")
    if payload.country not in trainings.COUNTRIES:
        raise _bad("country", "Choisissez votre pays.")
    await trainings.request_brochure(db, email=email, country=payload.country)
    return {"url": trainings.brochure_url()}


@router.get("/desinscription/{token}", response_class=HTMLResponse)
async def unsubscribe(token: str, db: AsyncSession = Depends(get_db)) -> HTMLResponse:
    done = await trainings.unsubscribe(db, token)
    message = ("C'est noté : vous ne recevrez plus de messages d'AgenC'AI au sujet de nos formations."
               if done else "Ce lien n'est plus valable. Pour toute demande : contact@agenc-ai.com.")
    page = ('<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
            '<meta name="viewport" content="width=device-width, initial-scale=1"><title>Désinscription — AgenC\'AI</title>'
            '</head><body style="margin:0;font-family:system-ui,sans-serif;background:#F5FCF8;color:#111F18">'
            '<main style="max-width:520px;margin:64px auto;padding:0 20px"><h1 style="color:#075E54;font-size:26px">'
            f'AgenC\'AI</h1><p style="font-size:17px;line-height:1.6">{html.escape(message)}</p>'
            '<p><a href="/" style="color:#075E54">Retour au site</a></p></main></body></html>')
    return HTMLResponse(page, status_code=200 if done else 404)
