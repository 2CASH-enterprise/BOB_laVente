"""
Lot 146 — « Bob, l'assistant commercial de votre agence » : Aujourd'hui, Qualification, Relances, Avis de valeur
(la Chasse aux mandats reste l'API de la pige, /api/v1/pige). Agence immobilière seulement, formules payantes (comme
la pige) ; sans plafond et sans coût d'IA (décision du 21/12). Bob prépare, l'agent décide : rien ne part sans lui.
"""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_role
from app.models.appointment_request import STATUS_CONFIRMED, AppointmentRequest
from app.models.assistant import Valuation
from app.models.tenant import Tenant
from app.services import pige, relances, valuations
from app.services.business_type import only_real_estate

router = APIRouter(prefix="/api/v1/assistant", tags=["assistant"], dependencies=[Depends(only_real_estate())])
NOT_AVAILABLE = ("Bob, l'assistant commercial de votre agence, est inclus dans toutes les formules payantes : chasse aux "
                 "mandats, qualification, relances et avis de valeur.")
PREPARE_AHEAD = timedelta(days=7)


async def _tenant(db, user) -> Tenant:
    tenant = await db.get(Tenant, user.tenant_id)
    if not pige.available(tenant):
        raise HTTPException(status_code=403, detail=NOT_AVAILABLE)
    return tenant


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


# --- Qualification -------------------------------------------------------------------------------------------------

async def _fiches(db, tenant, limit: int = 50) -> list[dict]:
    from app.models.customer import Customer
    from app.models.prospect_profile import ProspectProfile
    from app.services import real_estate

    rows = (await db.execute(select(ProspectProfile, Customer).join(Customer, Customer.id == ProspectProfile.customer_id)
                             .where(ProspectProfile.tenant_id == tenant.id, ProspectProfile.real_estate.is_not(None))
                             )).all()
    order = {"CHAUD": 0, "TIEDE": 1, "FROID": 2, "VENDU": 3}
    out = []
    for _profile, customer in rows:
        fiche = await real_estate.build_fiche(db, tenant, customer)
        if fiche is None:
            continue
        projects = fiche["projects"]
        stamp = max((p.get("updated_at") or "" for p in projects.values()), default="")
        out.append({"customer_id": str(customer.id), "name": fiche["prospect"], "score": fiche["score"],
                    "score_label": fiche["score_label"], "reasons": fiche["reasons"], "updated_at": stamp or None,
                    "lines": [real_estate._project_line(p, projects[p]) for p in real_estate.PROJECTS if p in projects],
                    "seller": "VENTE" in projects})
    out.sort(key=lambda f: (order.get(f["score"], 9), -(datetime.fromisoformat(f["updated_at"]).timestamp()
                                                        if f["updated_at"] else 0)))
    return out[:limit]


@router.get("/qualification")
async def qualification(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    fiches = await _fiches(db, tenant)
    return {"contacts": fiches, "counts": {k: sum(1 for f in fiches if f["score"] == k) for k in ("CHAUD", "TIEDE", "FROID")}}


# --- Aujourd'hui ---------------------------------------------------------------------------------------------------

async def _to_prepare(db, tenant, now: datetime) -> list[AppointmentRequest]:
    done = select(Valuation.appointment_id).where(Valuation.tenant_id == tenant.id, Valuation.appointment_id.is_not(None))
    return (await db.execute(select(AppointmentRequest).where(
        AppointmentRequest.tenant_id == tenant.id, AppointmentRequest.kind == "ESTIMATION",
        AppointmentRequest.status == STATUS_CONFIRMED, AppointmentRequest.scheduled_at >= now - timedelta(hours=12),
        AppointmentRequest.scheduled_at <= now + PREPARE_AHEAD, AppointmentRequest.id.notin_(done))
        .order_by(AppointmentRequest.scheduled_at))).scalars().all()


@router.get("/today")
async def today(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    from app.models.pige import PigeListing
    from app.services.local_time import format_local, tenant_zone

    tenant = await db.get(Tenant, user.tenant_id)
    if not pige.available(tenant):
        return {"available": False, "message": NOT_AVAILABLE}
    now = datetime.now(timezone.utc)
    await relances.refresh(db, tenant, now)
    open_statuses = ("A_APPELER", "PAS_JOINT", "A_RAPPELER")
    listings = (await db.execute(select(PigeListing).where(
        PigeListing.tenant_id == tenant.id, PigeListing.status.in_(open_statuses)))).scalars().all()
    end_of_day = now.replace(hour=23, minute=59)
    callable_ = [l for l in listings if (l.analysis or {}).get("priority") != "NE_PAS_APPELER"]
    from app.services import call_consent  # lot 165 : « à appeler » = seulement les vendeurs qui ont donné leur accord

    agreed = {l.id for l in callable_ if await call_consent.active(db, tenant.id, l.owner_phone, now) is not None}
    to_call = [l for l in callable_ if l.id in agreed and ((l.status == "A_APPELER" and l.next_call_at is None)
               or (l.next_call_at is not None and _aware(l.next_call_at) <= end_of_day))]
    drops = [l for l in callable_ if (l.changes or {}).get("price_drop")
             and (now.date() - datetime.fromisoformat(l.changes["price_drop"]["on"]).date()).days <= 30]
    recheck = [l for l in callable_ if l.recheck_on is not None and l.recheck_on <= now.date()]
    fiches = await _fiches(db, tenant, limit=500)
    week = (now - timedelta(days=7)).isoformat()
    recent = [f for f in fiches if (f["updated_at"] or "") >= week]
    rel = await relances.proposals(db, tenant, now)
    prepare = await _to_prepare(db, tenant, now)
    todo = []
    for l in drops[:3]:
        d = l.changes["price_drop"]
        todo.append({"action": "Appeler" if l.id in agreed else "Voir", "mission": "PIGE", "tone": "CHAUD",
                     "text": f"{l.title or 'Annonce'} : prix baissé de {pige._euros(d['amount'])} le {pige._short_date(d['on'])}"})
    for r in rel[:4]:
        todo.append({"action": "Valider" if r["channel"] != "CALL" else "Appeler", "mission": "RELANCES",
                     "text": f"{r['kind_label']} : {r['who']}", "tone": None})
    for a in prepare[:3]:
        todo.append({"action": "Préparer", "mission": "AVIS", "appointment_id": str(a.id), "tone": "CHAUD",
                     "text": f"Avis de valeur : rendez-vous d'estimation le {format_local(a.scheduled_at, tenant_zone(tenant))}"
                             + (f" · {a.vehicle_label}" if a.vehicle_label else "")})
    for l in recheck[:2]:
        todo.append({"action": "Relire", "mission": "PIGE", "tone": None,
                     "text": f"{l.title or 'Annonce'} : recollez-la pour voir si le prix ou le texte ont changé"})
    return {"available": True,
            "pige": {"to_call": len(to_call), "drops": len(drops), "recheck": len(recheck)},
            "qualification": {"hot": sum(1 for f in recent if f["score"] == "CHAUD"),
                              "warm": sum(1 for f in recent if f["score"] == "TIEDE")},
            "relances": len(rel), "to_prepare": len(prepare), "todo": todo}


# --- Relances ------------------------------------------------------------------------------------------------------

class RelanceSend(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@router.get("/relances")
async def list_relances(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> list[dict]:
    tenant = await _tenant(db, user)
    await relances.refresh(db, tenant)
    return await relances.proposals(db, tenant)


@router.post("/relances/{item_id}/send", dependencies=[Depends(require_role("MANAGER"))])
async def send_relance(item_id: UUID, payload: RelanceSend, user: CurrentUser = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    try:
        channel = await relances.send(db, tenant, item_id, payload.text, str(user.user_id))
    except relances.RelanceError as exc:
        raise HTTPException(status_code=404 if str(exc) == "introuvable" else 409, detail=str(exc)) from None
    return {"channel": channel}


@router.post("/relances/{item_id}/{action}", dependencies=[Depends(require_role("MANAGER"))])
async def mark_relance(item_id: UUID, action: str, user: CurrentUser = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    if action not in ("done", "snooze", "dismiss"):
        raise HTTPException(status_code=404, detail="Action inconnue")
    try:
        await relances.mark(db, tenant, item_id, action, str(user.user_id))
    except relances.RelanceError as exc:
        raise HTTPException(status_code=404 if str(exc) == "introuvable" else 409, detail=str(exc)) from None
    return {"ok": True}


# --- Lot 165 : accord d'appel d'un client (fiche contact, relances) -----------------------------------------------

async def _customer(db, tenant, customer_id: UUID):
    from app.models.customer import Customer

    customer = await db.get(Customer, customer_id)
    if customer is None or customer.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Client introuvable")
    return customer


@router.get("/call-consent/{customer_id}")
async def get_call_consent(customer_id: UUID, user: CurrentUser = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)) -> dict:
    from app.services import call_consent

    tenant = await _tenant(db, user)
    customer = await _customer(db, tenant, customer_id)
    return {"consent": call_consent.view(await call_consent.active(db, tenant.id, customer.whatsapp_number)),
            "sources": {k: call_consent.SOURCES[k] for k in call_consent.MANUAL_SOURCES}}


class CallConsentIn(BaseModel):
    source: str = Field(..., max_length=16)
    given_on: datetime | None = None
    detail: str = Field("", max_length=300)
    confirm: bool = False


@router.post("/call-consent/{customer_id}", dependencies=[Depends(require_role("MANAGER"))])
async def add_call_consent(customer_id: UUID, payload: CallConsentIn, user: CurrentUser = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)) -> dict:
    from app.services import call_consent
    from app.services.audit import log_audit_event

    tenant = await _tenant(db, user)
    customer = await _customer(db, tenant, customer_id)
    if not payload.confirm:
        raise HTTPException(status_code=422, detail="Cochez : le client a accepté que votre agence l'appelle.")
    if payload.source not in call_consent.MANUAL_SOURCES:
        raise HTTPException(status_code=422, detail="Indiquez comment le client a donné son accord.")
    try:
        await call_consent.record(db, tenant.id, customer.whatsapp_number, accepted=True, source=payload.source,
                                  recorded_by=str(user.user_id), customer_id=customer.id, detail=payload.detail,
                                  given_at=payload.given_on)
    except call_consent.ConsentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    await log_audit_event(db, actor=str(user.user_id), action="CALL_CONSENT_RECORDED", tenant_id=tenant.id,
                          details={"customer_id": str(customer.id), "source": payload.source})
    await db.commit()
    return await get_call_consent(customer_id, user, db)


@router.delete("/call-consent/{customer_id}", dependencies=[Depends(require_role("MANAGER"))])
async def remove_call_consent(customer_id: UUID, user: CurrentUser = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)) -> dict:
    from app.services import call_consent
    from app.services.audit import log_audit_event

    tenant = await _tenant(db, user)
    customer = await _customer(db, tenant, customer_id)
    await call_consent.withdraw(db, tenant.id, customer.whatsapp_number, "AGENT")
    await log_audit_event(db, actor=str(user.user_id), action="CALL_CONSENT_WITHDRAWN", tenant_id=tenant.id,
                          details={"customer_id": str(customer.id)})
    await db.commit()
    return await get_call_consent(customer_id, user, db)


# --- Avis de valeur ------------------------------------------------------------------------------------------------

class ValuationIn(BaseModel):
    appointment_id: UUID | None = None
    pige_id: UUID | None = None
    client_name: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=200)
    property_type: str
    postal_code: str = Field(pattern=r"^\d{5}$")
    city: str | None = Field(default=None, max_length=100)
    surface: int = Field(ge=8, le=2000)
    rooms: int | None = Field(default=None, ge=1, le=50)
    land_surface: int | None = Field(default=None, ge=1, le=1_000_000)
    dpe: str | None = Field(default=None, pattern=r"^[A-G]$")


class ValuationUpdate(BaseModel):
    kept: list[bool] | None = None
    adjustments: list[dict] | None = None
    value_low: float | None = None
    value_mid: float | None = None
    value_high: float | None = None
    argument: str | None = Field(default=None, max_length=4000)
    client_name: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=200)
    finalize: bool = False


async def _valuation(db, tenant, valuation_id: UUID) -> Valuation:
    v = await db.get(Valuation, valuation_id)
    if v is None or v.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Avis de valeur introuvable")
    return v


async def _signature(db, user) -> str | None:
    from app.models.user import User

    me = await db.get(User, user.user_id)
    return (me.full_name or "").strip()[:120] or None if me else None


@router.get("/valuations")
async def list_valuations(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    now = datetime.now(timezone.utc)
    rows = (await db.execute(select(Valuation).where(Valuation.tenant_id == tenant.id)
                             .order_by(Valuation.created_at.desc()).limit(100))).scalars().all()
    prepare = await _to_prepare(db, tenant, now)
    return {"valuations": [valuations.to_dict(v) for v in rows],
            "to_prepare": [{"appointment_id": str(a.id), "at": _aware(a.scheduled_at).isoformat(), "label": a.vehicle_label}
                           for a in prepare]}


@router.get("/valuations/prefill")
async def prefill(appointment_id: UUID | None = None, pige_id: UUID | None = None, customer_id: UUID | None = None,
                  user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Ce que Bob sait déjà du bien (projet de vente du client, ou annonce de la pige)."""
    from app.models.customer import Customer
    from app.models.pige import PigeListing
    from app.services import prospect as prospect_service

    tenant = await _tenant(db, user)
    out: dict = {}
    if appointment_id is not None or customer_id is not None:
        a = None
        if appointment_id is not None:
            a = await db.get(AppointmentRequest, appointment_id)
            if a is None or a.tenant_id != tenant.id:
                raise HTTPException(status_code=404, detail="Rendez-vous introuvable")
            customer_id = a.customer_id
        customer = await db.get(Customer, customer_id)
        if customer is None or customer.tenant_id != tenant.id:
            raise HTTPException(status_code=404, detail="Client introuvable")
        profile = await prospect_service.load(db, tenant.id, customer_id)
        vente = (((profile.real_estate or {}).get("projects") or {}).get("VENTE") or {}) if profile else {}
        address = vente.get("address") or (a.vehicle_label if a is not None else None)
        out = {"appointment_id": str(a.id) if a is not None else None,
               "client_name": " ".join(x for x in (customer.first_name, customer.last_name) if x) or None,
               "address": address, "postal_code": valuations.postal_from(address),
               "property_type": vente.get("property_type") if vente.get("property_type") in valuations.TYPES else None,
               "surface": vente.get("surface"), "rooms": vente.get("rooms"), "dpe": vente.get("dpe"),
               "city": customer.city}
    elif pige_id is not None:
        listing = await db.get(PigeListing, pige_id)
        if listing is None or listing.tenant_id != tenant.id:
            raise HTTPException(status_code=404, detail="Annonce introuvable")
        out = {"pige_id": str(listing.id), "client_name": listing.owner_name, "postal_code": listing.postal_code,
               "city": listing.city, "property_type": listing.property_type if listing.property_type in valuations.TYPES else None,
               "surface": int(listing.surface) if listing.surface else None, "rooms": listing.rooms, "dpe": listing.dpe}
    return out


@router.post("/valuations", status_code=201, dependencies=[Depends(require_role("MANAGER"))])
async def create_valuation(payload: ValuationIn, user: CurrentUser = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)) -> dict:
    from app.models.pige import PigeListing

    tenant = await _tenant(db, user)
    if payload.property_type not in valuations.TYPES:
        raise HTTPException(status_code=422, detail="L'avis de valeur porte sur un appartement ou une maison.")
    if payload.appointment_id is not None:
        a = await db.get(AppointmentRequest, payload.appointment_id)
        if a is None or a.tenant_id != tenant.id:
            raise HTTPException(status_code=404, detail="Rendez-vous introuvable")
    if payload.pige_id is not None:
        listing = await db.get(PigeListing, payload.pige_id)
        if listing is None or listing.tenant_id != tenant.id:
            raise HTTPException(status_code=404, detail="Annonce introuvable")
    v = Valuation(tenant_id=tenant.id, created_by=str(user.user_id), status="DRAFT",
                  customer_id=(await db.get(AppointmentRequest, payload.appointment_id)).customer_id
                  if payload.appointment_id else None,
                  **payload.model_dump(exclude={"dpe"}), dpe=payload.dpe)
    v.comparables = await valuations.comparables(db, v.property_type, v.postal_code, v.surface)
    v.adjustments = []
    f = valuations.figures(v)
    if f:
        v.value_low, v.value_mid, v.value_high = f["suggest_low"], f["base"], f["suggest_high"]
    v.argument = valuations.argument(v, tenant.name)
    v.signed_by = await _signature(db, user)
    db.add(v)
    await db.commit()
    await db.refresh(v)
    return valuations.to_dict(v)


@router.get("/valuations/{valuation_id}")
async def get_valuation(valuation_id: UUID, user: CurrentUser = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    return valuations.to_dict(await _valuation(db, tenant, valuation_id))


@router.put("/valuations/{valuation_id}", dependencies=[Depends(require_role("MANAGER"))])
async def update_valuation(valuation_id: UUID, payload: ValuationUpdate, user: CurrentUser = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    v = await _valuation(db, tenant, valuation_id)
    sent = payload.model_dump(exclude_unset=True)
    try:
        if "kept" in sent and sent["kept"] is not None:
            comps = [dict(c) for c in v.comparables or []]
            if len(sent["kept"]) != len(comps):
                raise valuations.ValuationError("La liste des ventes a changé : rechargez la page.")
            for c, kept in zip(comps, sent["kept"]):
                c["kept"] = bool(kept)
            v.comparables = comps
        if "adjustments" in sent and sent["adjustments"] is not None:
            v.adjustments = valuations.clean_adjustments(sent["adjustments"])
        if all(sent.get(k) is not None for k in ("value_low", "value_mid", "value_high")):
            v.value_low, v.value_mid, v.value_high = valuations.clean_values(
                sent["value_low"], sent["value_mid"], sent["value_high"])
        for key in ("argument", "client_name", "address"):
            if key in sent:
                setattr(v, key, (sent[key] or "").strip() or None)
        if payload.finalize:
            if None in (v.value_low, v.value_mid, v.value_high):
                raise valuations.ValuationError("Fixez les trois valeurs avant de créer le document.")
            valuations.clean_values(v.value_low, v.value_mid, v.value_high)
            v.status, v.finalized_at = "FINAL", datetime.now(timezone.utc)
            v.signed_by = await _signature(db, user) or v.signed_by
    except valuations.ValuationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    v.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(v)
    return valuations.to_dict(v)


@router.post("/valuations/{valuation_id}/argument", dependencies=[Depends(require_role("MANAGER"))])
async def rewrite_argument(valuation_id: UUID, user: CurrentUser = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await _tenant(db, user)
    v = await _valuation(db, tenant, valuation_id)
    return {"argument": valuations.argument(v, tenant.name)}


@router.get("/valuations/{valuation_id}/document", response_class=HTMLResponse)
async def valuation_document(valuation_id: UUID, user: CurrentUser = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)) -> HTMLResponse:
    tenant = await _tenant(db, user)
    v = await _valuation(db, tenant, valuation_id)
    return HTMLResponse(valuations.document(v, tenant, tenant.real_estate_profile or {}),
                        headers={"Cache-Control": "no-store"})


@router.delete("/valuations/{valuation_id}", status_code=204, dependencies=[Depends(require_role("MANAGER"))])
async def delete_valuation(valuation_id: UUID, user: CurrentUser = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)) -> None:
    tenant = await _tenant(db, user)
    await db.delete(await _valuation(db, tenant, valuation_id))
    await db.commit()
