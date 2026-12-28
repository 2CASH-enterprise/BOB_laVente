"""
Lot 170 — « Bob au téléphone ».

- /api/v1/voix/… : appelé par CallBoxAI pendant et après un appel (signature « voix-v1 », contrat v1).
- /api/v1/telephone/… : l'espace de l'agence (réglages, activation, essai, appels).
- /api/v1/superadmin/telephone : l'état de l'agent pour chaque agence.
"""
import json
import time as _time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentSuperAdmin, CurrentUser, get_current_user, need, require_role
from app.models.phone_agent import PhoneAgent, PhoneCall
from app.models.tenant import Tenant
from app.services import voice_agent as va
from app.services.business_type import only_real_estate

router = APIRouter(prefix="/api/v1/voix", tags=["voix"], include_in_schema=False)
space = APIRouter(prefix="/api/v1/telephone", tags=["telephone"], dependencies=[Depends(only_real_estate())])
admin = APIRouter(prefix="/api/v1/superadmin/telephone", tags=["superadmin"])


# --- CallBoxAI → Bob ------------------------------------------------------------------------------------------------

async def _signed(request: Request, db: AsyncSession) -> tuple[dict, Tenant]:
    body = await request.body()
    request.state.voix_start = _time.monotonic()
    if not va.verify(request.headers, body):
        await va.log_exchange("IN", "POST", request.url.path, None, 401, 0, _why_refused(request.headers))
        raise HTTPException(401, detail="Signature invalide")
    try:
        payload = json.loads(body or b"{}")
        tenant_id = uuid.UUID(str(payload.get("agence_id")))
    except (ValueError, TypeError):
        raise HTTPException(422, detail="Corps invalide")
    if not isinstance(payload, dict):
        raise HTTPException(422, detail="Corps invalide")
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(404, detail="Agence inconnue")
    request.state.voix_tenant = tenant.id  # lot 171 : lu avant tout commit (objet expiré ensuite)
    return payload, tenant


def _why_refused(headers) -> str:
    """Lot 171 — cause lisible d'un refus de signature, pour le journal (jamais la signature elle-même)."""
    if not va.get_settings().bob_callbox_secret:
        return "Secret absent côté Bob"
    if headers.get("x-voix-version") != va.VERSION:
        return "En-tête X-Voix-Version absent"
    ts = headers.get("x-voix-horodatage") or ""
    if not ts.isdigit():
        return "Horodatage absent"
    if abs(_time.time() - int(ts)) > va.TOLERANCE_S:
        return "Horloge décalée de plus de 5 minutes"
    return "Signature refusée (secret différent ?)"


async def _done(request: Request, tenant, status: int, error: str | None = None) -> None:
    start = getattr(request.state, "voix_start", None)
    ms = int((_time.monotonic() - start) * 1000) if start else None
    tenant_id = getattr(request.state, "voix_tenant", None)
    await va.log_exchange("IN", "POST", request.url.path, tenant_id, status, ms, error)


@router.post("/contexte")
async def voice_context(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    payload, tenant = await _signed(request, db)
    try:
        out = await va.context(db, tenant, caller=payload.get("appelant"))
    except LookupError:
        await _done(request, tenant, 404, "Agent coupé")
        raise HTTPException(404, detail="Agent coupé")
    await _done(request, tenant, 200)
    return out


@router.post("/outils/{name}")
async def voice_tool(name: str, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    if name not in va.TOOLS:
        raise HTTPException(404, detail="Outil inconnu")
    payload, tenant = await _signed(request, db)
    agent = await va.get_agent(db, tenant)
    if agent is None or not agent.active:
        await _done(request, tenant, 404, "Agent coupé")
        raise HTTPException(404, detail="Agent coupé")
    out = await va.run_tool(db, tenant, name, payload)
    await _done(request, tenant, 200, None if out["ok"] else f"Outil refusé : {out['erreur']}"[:160])
    return out


@router.post("/fin-appel")
async def voice_end(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    payload, tenant = await _signed(request, db)
    try:
        call = await va.end_call(db, tenant, payload)
    except va.VoiceError as exc:
        await _done(request, tenant, 422, str(exc))
        raise HTTPException(422, detail=str(exc))
    await _done(request, tenant, 200)
    return {"ok": True, "id": str(call.id)}


# --- Espace de l'agence --------------------------------------------------------------------------------------------

def _hours_in(raw) -> dict:
    from app.services import booking

    try:
        return booking.validate_opening_hours(raw)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc))


async def _state(db, tenant) -> dict:
    agent = await va.get_agent(db, tenant)
    used = await va.minutes_this_month(db, tenant)
    calls = (await db.execute(select(PhoneCall).where(PhoneCall.tenant_id == tenant.id,
                                                      PhoneCall.created_at >= va.month_start(tenant, va.now_utc())))).scalars().all()
    base = {"available": va.available(tenant), "minutes_used": round(used, 1),
            "calls_month": len(calls), "appointments_month": sum(1 for c in calls if c.outcome == "RDV_PRIS")}
    if agent is None:
        return {**base, "status": "OFF", "active": False, "minutes_cap": va.get_settings().phone_minutes_cap,
                "display_name": tenant.name, "hours": {}, "transfer_number": None, "transfer_name": None,
                "whatsapp_text": await va.default_whatsapp_text(db, tenant), "forward_number_text": None, "message": None}
    return {**base, "status": agent.status, "active": agent.active, "minutes_cap": agent.minutes_cap,
            "display_name": agent.display_name, "hours": agent.hours, "transfer_number": va.spoken(agent.transfer_number),
            "transfer_name": agent.transfer_name, "whatsapp_text": agent.whatsapp_text,
            "forward_number_text": agent.forward_number_text if agent.status == "ACTIF" else None,
            "message": agent.message, "sync_error": agent.sync_error}


async def _tenant(db, user: CurrentUser) -> Tenant:
    return await db.get(Tenant, user.tenant_id)


@space.get("")
async def phone_state(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    agent = await va.get_agent(db, tenant)
    if agent is not None and agent.active and agent.status in ("EN_PREPARATION", "ERREUR") and \
            (agent.synced_at is None or (va.now_utc() - va.call_consent.aware(agent.synced_at)).total_seconds() > 600):
        await va.sync(db, tenant, agent)  # le numéro attribué par CallBoxAI arrive ici
    return await _state(db, tenant)


class SettingsIn(BaseModel):
    display_name: str = Field("", max_length=80)
    hours: dict = Field(default_factory=dict)
    transfer_number: str = Field("", max_length=30)
    transfer_name: str = Field("", max_length=80)
    whatsapp_text: str = Field("", max_length=120)


@space.put("", dependencies=[Depends(require_role("ADMIN"))])
async def phone_settings(payload: SettingsIn, user: CurrentUser = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    transfer = None
    if payload.transfer_number.strip():
        transfer = va.fr_number(payload.transfer_number)
        if transfer is None:
            raise HTTPException(422, detail="Numéro du conseiller : un numéro français, par exemple 06 12 34 56 78.")
    agent = await va.get_agent(db, tenant, create=True)
    agent.display_name = payload.display_name.strip() or tenant.name[:80]
    agent.hours = _hours_in(payload.hours)
    agent.transfer_number, agent.transfer_name = transfer, (payload.transfer_name.strip() or None)
    agent.whatsapp_text = va.speakable(payload.whatsapp_text)  # lot 171 : « 07 44 17 74 30 », bien prononcé
    await db.commit()
    if agent.active:
        await va.sync(db, tenant, agent)
    return await _state(db, tenant)


@space.post("/activer", dependencies=[Depends(require_role("ADMIN"))])
async def phone_on(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    if not va.available(tenant):
        raise HTTPException(403, detail="Bob au téléphone est inclus dans l'abonnement Bob des agences en France.")
    agent = await va.get_agent(db, tenant, create=True)
    if not agent.hours:
        raise HTTPException(422, detail="Indiquez d'abord vos horaires d'ouverture.")
    agent.active, agent.status = True, "EN_PREPARATION"
    agent.activated_at = agent.activated_at or va.now_utc()
    await db.commit()
    await va.sync(db, tenant, agent)
    return await _state(db, tenant)


@space.post("/couper", dependencies=[Depends(require_role("ADMIN"))])
async def phone_off(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    agent = await va.get_agent(db, tenant)
    if agent is not None:
        agent.active, agent.status = False, "OFF"
        await db.commit()
        await va.sync(db, tenant, agent)
    return await _state(db, tenant)


@space.post("/essai", dependencies=[Depends(require_role("ADMIN"))])
async def phone_trial(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    agent = await va.get_agent(db, tenant)
    if not va.available(tenant) or agent is None or not agent.active:
        raise HTTPException(409, detail="Activez d'abord Bob au téléphone.")
    try:
        return {"url": await va.trial(tenant)}
    except va.VoiceError as exc:
        raise HTTPException(409, detail=str(exc))
    except Exception:  # noqa: BLE001
        raise HTTPException(503, detail="L'essai n'est pas disponible pour le moment.")


FILTERS = {"todo": lambda c: c.outcome in va.TO_TREAT or c.urgent, "rdv": lambda c: c.outcome in ("RDV_PRIS", "RDV_DEMANDE"),
           "messages": lambda c: bool(c.messages) or c.outcome == "MESSAGE",
           "transferes": lambda c: c.outcome in ("TRANSFERE", "TRANSFERT_ECHOUE")}


@space.get("/appels")
async def phone_calls(filtre: str = "", user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    rows = (await db.execute(select(PhoneCall).where(PhoneCall.tenant_id == user.tenant_id, PhoneCall.ended_at.is_not(None))
                             .order_by(PhoneCall.started_at.desc()).limit(300))).scalars().all()
    counts = {"all": len(rows), **{k: sum(1 for c in rows if f(c)) for k, f in FILTERS.items()}}
    if filtre in FILTERS:
        rows = [c for c in rows if FILTERS[filtre](c)]
    return {"calls": [va.call_view(c) for c in rows[:100]], "counts": counts}


@space.get("/client/{customer_id}")
async def phone_calls_of_customer(customer_id: uuid.UUID, user: CurrentUser = Depends(get_current_user),
                                  db: AsyncSession = Depends(get_db)) -> dict:
    """Lot 171 — fiche client multicanal : les appels décrochés par Bob pour ce client."""
    rows = (await db.execute(select(PhoneCall).where(PhoneCall.tenant_id == user.tenant_id, PhoneCall.customer_id == customer_id,
                                                     PhoneCall.ended_at.is_not(None)).order_by(PhoneCall.started_at.desc()).limit(50))).scalars().all()
    return {"calls": [va.call_view(c) for c in rows]}


@space.get("/appels/{call_id}")
async def phone_call(call_id: uuid.UUID, user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    call = await db.get(PhoneCall, call_id)
    if call is None or call.tenant_id != user.tenant_id:
        raise HTTPException(404, detail="Appel introuvable")
    return va.call_view(call, full=True)


# --- Super Admin -----------------------------------------------------------------------------------------------------

@admin.get("")
async def admin_list(_: CurrentSuperAdmin = Depends(need("shops.view")), db: AsyncSession = Depends(get_db)) -> dict:
    rows = (await db.execute(select(PhoneAgent, Tenant).join(Tenant, Tenant.id == PhoneAgent.tenant_id)
                             .order_by(PhoneAgent.created_at.desc()))).all()
    out = []
    for agent, tenant in rows:
        out.append({"tenant_id": str(tenant.id), "name": tenant.name, "status": agent.status, "active": agent.active,
                    "forward_number_text": agent.forward_number_text, "minutes_used": round(await va.minutes_this_month(db, tenant), 1),
                    "minutes_cap": agent.minutes_cap, "sync_error": agent.sync_error,
                    "synced_at": agent.synced_at.isoformat() if agent.synced_at else None})
    return {"agents": out, "connected": bool(va.get_settings().bob_callbox_secret)}


@admin.get("/journal")
async def admin_journal(_: CurrentSuperAdmin = Depends(need("tech.view")), db: AsyncSession = Depends(get_db)) -> dict:
    """Lot 171 — 200 derniers échanges Bob ↔ CallBoxAI (jamais de contenu, de numéro ni de secret)."""
    from app.models.phone_agent import CallboxExchange

    rows = (await db.execute(select(CallboxExchange).order_by(CallboxExchange.at.desc()).limit(va.LOG_KEEP))).scalars().all()
    names = {t.id: t.name for t in (await db.execute(select(Tenant).where(
        Tenant.id.in_({r.tenant_id for r in rows if r.tenant_id})))).scalars().all()} if rows else {}
    return {"rows": [{"at": r.at.isoformat() if r.at else None, "direction": r.direction, "method": r.method, "path": r.path,
                      "tenant": names.get(r.tenant_id), "status": r.status, "ms": r.ms, "error": r.error} for r in rows],
            "url": va.get_settings().callbox_api_url}


@admin.post("/sante")
async def admin_health(_: CurrentSuperAdmin = Depends(need("tech.view"))) -> dict:
    return await va.health()


@admin.post("/{tenant_id}/sync")
async def admin_sync(tenant_id: uuid.UUID, _: CurrentSuperAdmin = Depends(need("tech.edit")),
                     db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await db.get(Tenant, tenant_id)
    agent = await va.get_agent(db, tenant) if tenant is not None else None
    if agent is None:
        raise HTTPException(404, detail="Agent introuvable")
    await va.sync(db, tenant, agent)
    return {"status": agent.status, "forward_number_text": agent.forward_number_text, "sync_error": agent.sync_error}
