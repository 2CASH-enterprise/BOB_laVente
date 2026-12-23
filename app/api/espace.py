"""Lot 152 — l'espace agence Immo100 réunit tous les agents : cartes « Votre équipe » et actions du jour des agents."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.tenant import Tenant
from app.services import espace_agents

router = APIRouter(prefix="/api/v1/tenants/me/espace", tags=["espace"])


@router.get("")
async def espace(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await db.get(Tenant, user.tenant_id)
    return await espace_agents.view(db, tenant, user.user_id, user.role)
