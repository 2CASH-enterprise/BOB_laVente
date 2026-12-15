"""
Lot 138 — secteurs ouverts (inscription ET prospection) et invitations, dans le Super Admin.
Tout le monde qui voit la prospection voit l'état ; seule la Propriétaire change un secteur ou invite.
"""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentSuperAdmin, need
from app.models.prospect import Prospect
from app.models.sector_invitation import SectorInvitation
from app.models.superadmin_user import SuperAdminUser
from app.services import sector_access
from app.services.audit import log_audit_event
from app.services.business_type import BUSINESS_TYPES

router = APIRouter(prefix="/api/v1/superadmin", tags=["superadmin"])
VIEW, MANAGE = need("prospects.view"), need("sectors.manage")
STATE_LABELS = {"ACTIVE": "Envoyée", "USED": "Utilisée", "EXPIRED": "Expirée", "REVOKED": "Désactivée"}


async def _name(db, admin: CurrentSuperAdmin) -> str:
    me = await db.get(SuperAdminUser, admin.superadmin_user_id)
    if me is None or not me.active:
        raise HTTPException(status_code=401, detail="Non authentifié")
    return me.full_name or me.email


def _invitation(inv, now) -> dict:
    state = sector_access.invitation_state(inv, now)
    return {"id": str(inv.id), "sector": inv.sector, "sector_label": BUSINESS_TYPES.get(inv.sector, {}).get("label", inv.sector),
            "company": inv.company, "note": inv.note, "created_by": inv.created_by,
            "created_at": inv.created_at.isoformat() if inv.created_at else None, "expires_at": inv.expires_at.isoformat(),
            "used_at": inv.used_at.isoformat() if inv.used_at else None, "state": state, "state_label": STATE_LABELS[state],
            "link": sector_access.invitation_link(inv.token) if state == "ACTIVE" else None}


async def _view(db) -> dict:
    opened = await sector_access.open_sectors(db)
    row = await sector_access.settings_row(db)
    now = datetime.now(timezone.utc)
    invitations = (await db.execute(select(SectorInvitation).order_by(SectorInvitation.created_at.desc()).limit(100))).scalars().all()
    return {"sectors": [{"code": c, "label": info["label"], "open": c in opened} for c, info in BUSINESS_TYPES.items()],
            "changed_at": row.sectors_changed_at.isoformat() if row.sectors_changed_at else None,
            "changed_by": row.sectors_changed_by, "invite_days": sector_access.INVITE_DAYS,
            "invitations": [_invitation(i, now) for i in invitations]}


@router.get("/sectors", dependencies=[Depends(VIEW)])
async def get_sectors(db: AsyncSession = Depends(get_db)) -> dict:
    data = await _view(db)
    await db.commit()
    return data


class SectorIn(BaseModel):
    open: bool


@router.put("/sectors/{code}")
async def put_sector(code: str, payload: SectorIn, admin: CurrentSuperAdmin = Depends(MANAGE),
                     db: AsyncSession = Depends(get_db)) -> dict:
    name = await _name(db, admin)
    try:
        await sector_access.set_open(db, code, payload.open, name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}",
                          action="SECTOR_OPENED" if payload.open else "SECTOR_CLOSED", details={"sector": code, "by": name})
    await db.commit()
    return await _view(db)


class InvitationIn(BaseModel):
    sector: str = Field(..., max_length=32)
    company: str = Field(..., max_length=120)
    note: str | None = Field(default=None, max_length=300)


@router.post("/sector-invitations", status_code=201)
async def create_invitation(payload: InvitationIn, admin: CurrentSuperAdmin = Depends(MANAGE),
                            db: AsyncSession = Depends(get_db)) -> dict:
    name = await _name(db, admin)
    try:
        inv = await sector_access.create_invitation(db, payload.sector, payload.company, payload.note, name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action="SECTOR_INVITATION_CREATED",
                          details={"sector": inv.sector, "company": inv.company, "by": name})
    await db.commit()
    return _invitation(inv, datetime.now(timezone.utc))


@router.delete("/sector-invitations/{invitation_id}")
async def revoke_invitation(invitation_id: UUID, admin: CurrentSuperAdmin = Depends(MANAGE),
                            db: AsyncSession = Depends(get_db)) -> dict:
    name = await _name(db, admin)
    inv = await db.get(SectorInvitation, invitation_id)
    if inv is None:
        raise HTTPException(status_code=404, detail="Invitation introuvable")
    if inv.used_at is None and inv.revoked_at is None:
        inv.revoked_at = datetime.now(timezone.utc)
        await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action="SECTOR_INVITATION_REVOKED",
                              details={"sector": inv.sector, "company": inv.company, "by": name})
    await db.commit()
    return _invitation(inv, datetime.now(timezone.utc))


class ProspectInviteIn(BaseModel):
    invited: bool


@router.put("/prospects/{prospect_id}/invite")
async def invite_prospect(prospect_id: UUID, payload: ProspectInviteIn, admin: CurrentSuperAdmin = Depends(MANAGE),
                          db: AsyncSession = Depends(get_db)) -> dict:
    """Invité malgré le secteur fermé : prospecté (liste du jour, e-mails) et autorisé à s'inscrire par son lien."""
    name = await _name(db, admin)
    prospect = await db.get(Prospect, prospect_id)
    if prospect is None:
        raise HTTPException(status_code=404, detail="Prospect introuvable")
    if payload.invited and prospect.invited_at is None:
        prospect.invited_at, prospect.invited_by = datetime.now(timezone.utc), name
    elif not payload.invited:
        prospect.invited_at = prospect.invited_by = None
    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}",
                          action="PROSPECT_INVITED" if payload.invited else "PROSPECT_INVITATION_REMOVED",
                          details={"prospect": str(prospect.id), "sector": prospect.sector, "by": name})
    await db.commit()
    return {"id": str(prospect.id), "invited_at": prospect.invited_at.isoformat() if prospect.invited_at else None,
            "invited_by": prospect.invited_by}
