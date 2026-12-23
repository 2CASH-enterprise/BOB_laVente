"""Lot 152 — l'espace agence Immo100 réunit tous les agents : cartes « Votre équipe » et actions du jour des agents."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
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


# Lot 153 (contrat 1.10) : Naomy prévient Bob quand ses actions à valider changent (signature « espace-v1 »).
events_router = APIRouter(tags=["espace"])


@events_router.post(espace_agents.EVENT_PATH, include_in_schema=False)
async def espace_event(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request.body()
    target = espace_agents.public_target(request.url.path, request.url.query)
    try:
        result = await espace_agents.receive_event(db, request.headers, target, body)
    except espace_agents.EventError as exc:
        return JSONResponse(status_code=exc.status, content=exc.body(), headers={"X-Espace-Version": espace_agents.VERSION})
    return JSONResponse(content={"ok": bool(result.get("ok"))}, headers={"X-Espace-Version": espace_agents.VERSION})
