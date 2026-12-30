"""Lot 171 — « Mes canaux » : canaux de Bob compris dans l'abonnement, activation par l'agence, demandes."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_role
from app.models.tenant import Tenant
from app.services import brand, channels

router = APIRouter(prefix="/api/v1/tenants/me/channels", tags=["tenants"])


async def _view(db, tenant) -> dict:
    from app.services import voice_agent

    agent = await voice_agent.get_agent(db, tenant)
    return channels.view(tenant, bool(agent and agent.active))


@router.get("")
async def my_channels(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    return await _view(db, await db.get(Tenant, user.tenant_id))


class ToggleIn(BaseModel):
    on: bool


@router.put("/{code}", dependencies=[Depends(require_role("ADMIN"))])
async def toggle_channel(code: str, payload: ToggleIn, user: CurrentUser = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await db.get(Tenant, user.tenant_id)
    if code not in channels.TOGGLABLE:
        raise HTTPException(422, detail="Ce canal se règle dans sa propre rubrique.")
    if code not in channels.included(tenant):
        raise HTTPException(403, detail="Ce canal n'est pas compris dans votre abonnement.")
    off = [c for c in (tenant.channels_off or []) if c != code]
    tenant.channels_off = off if payload.on else [*off, code]
    from app.services.audit import log_audit_event

    await log_audit_event(db, actor=f"user:{user.user_id}", action="CHANNEL_ON" if payload.on else "CHANNEL_OFF",
                          tenant_id=tenant.id, details={"channel": code})
    await db.commit()
    return await _view(db, tenant)


class RequestIn(BaseModel):
    channel: str = Field(..., max_length=10)


@router.post("/request", dependencies=[Depends(require_role("ADMIN"))])
async def request_channel(payload: RequestIn, user: CurrentUser = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)) -> dict:
    """« Ajouter à mon abonnement » (canal non compris) ou « Être prévenu » (canal bientôt) : e-mail à l'équipe."""
    tenant = await db.get(Tenant, user.tenant_id)
    if payload.channel not in channels.CHANNELS:
        raise HTTPException(422, detail="Canal inconnu.")
    soon = payload.channel not in channels.LIVE
    if not soon and payload.channel in channels.included(tenant):
        raise HTTPException(409, detail="Ce canal est déjà compris dans votre abonnement.")
    label = channels.CHANNELS[payload.channel][0]
    what = f"veut être prévenu(e) du lancement de « {label} »" if soon else f"demande à ajouter « {label} » à son abonnement"
    from app.services.email_service import send_email

    try:
        send_email(to=get_settings().immo100_notify_email, reply_to=tenant.email,
                   subject=f"[Bob] {tenant.name} : {'être prévenu' if soon else 'ajout de canal'} — {label}",
                   body=f"{tenant.name} ({tenant.email}) {what}.\nAbonnement actuel : {channels.plan_label(tenant)}.\n\n"
                        "À traiter dans le Super Admin, fiche de la boutique (Canaux de Bob).")
    except Exception:  # noqa: BLE001
        raise HTTPException(503, detail="Demande non envoyée : réessayez dans un instant.")
    team = "Immo100" if brand.of(tenant) == brand.IMMO100 else "AgenC'AI"  # lot 178
    return {"message": "C'est noté : nous vous préviendrons dès le lancement." if soon
            else f"Demande envoyée : l'équipe {team} vous recontacte. Rien n'est facturé sans votre accord."}
