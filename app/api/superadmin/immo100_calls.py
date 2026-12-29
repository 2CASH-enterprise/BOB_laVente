"""
Lot 163 — Immo100 · Appels dans le Super Admin : la file de chaque membre, la fiche d'appel, l'issue, le rappel,
« Ne plus appeler » et l'e-mail avec le lien de la fiche après l'appel. Agir : prospects.edit ; confier des agences
à un autre membre : team.manage (Propriétaire).
"""
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.dependency import get_llm_client
from app.core.database import get_db
from app.core.security import CurrentSuperAdmin, need
from app.models.immo100 import DirectoryAgency
from app.models.superadmin_user import SuperAdminUser
from app.services import immo100, immo100_call_results as results, immo100_calls as calls, sa_roles
from app.services.audit import log_audit_event
from app.services.immo100_sirene import CITIES, all_zones

router = APIRouter(prefix="/api/v1/superadmin/immo100/calls", tags=["superadmin"])
ACT = need("immo100.calls")  # lot 164
RESULTS = need("immo100.results")  # lot 177 : Propriétaire et chef des ventes
VIEWS, FILTERS = ("mine", "team", "free"), ("all", "today", "new", "bob")  # lot 173 : « Intéressées par Bob »


async def _me(db, admin: CurrentSuperAdmin) -> SuperAdminUser:
    me = await db.get(SuperAdminUser, admin.superadmin_user_id)
    if me is None or not me.active:
        raise HTTPException(status_code=401, detail="Non authentifié")
    return me


def _who(me: SuperAdminUser) -> str:
    return me.full_name or me.email


async def _agency(db, agency_id: UUID, admin: CurrentSuperAdmin | None = None) -> DirectoryAgency:
    agency = await db.get(DirectoryAgency, agency_id)
    if agency is None or agency.removed_at or agency.closed_at:
        raise HTTPException(404, detail="Agence introuvable")
    # Lot 164 — un commercial indépendant ne voit que les agences qui lui sont confiées.
    if admin is not None and admin.independent and agency.call_owner_id != admin.superadmin_user_id:
        raise HTTPException(404, detail="Agence introuvable")
    return agency


def _caller(u: SuperAdminUser) -> bool:
    return bool(u.active and sa_roles.can(u.roles, "immo100.calls", u.scopes, u.independent))


async def _names(db) -> dict:
    return {u.id: (u.full_name or u.email) for u in (await db.execute(select(SuperAdminUser))).scalars()}


def _row(a: DirectoryAgency, names: dict, context: str = "") -> dict:
    return {"id": str(a.id), "name": a.name, "city": a.city, "zone": a.zone,
            "place": all_zones().get(a.zone or "", {}).get("label") or immo100.city_label(a.city),
            "address": ", ".join(x for x in (a.address, f"{a.postal_code or ''} {a.commune or ''}".strip()) if x),
            "phone": a.phone, "phone_label": immo100.phone_label(a.phone), "phone_source_url": a.phone_source_url,
            "state": a.call_state, "state_label": calls.OUTCOMES.get(a.call_state or "", "À appeler"),
            "next_at": a.call_next_at.isoformat() if a.call_next_at else None, "attempts": a.call_attempts or 0,
            "owner_id": str(a.call_owner_id) if a.call_owner_id else None, "owner": names.get(a.call_owner_id),
            "context": context, "url": immo100.agency_url(a), "siren": a.siren, "staff_band": a.staff_band,
            "network": a.network, "email": a.contact_email if a.contact_status == "VALIDATED" else None,
            "opted_out": a.opted_out_at is not None, "verified": a.verified_at is not None,
            "views_month": a.views_month_count if a.views_month == immo100.month_of(immo100.now_utc()) else 0}


@router.get("")
async def call_queue(view: str = "mine", filter: str = "all", city: str = "", page: int = 1,
                     db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(ACT)) -> dict:
    if view not in VIEWS or filter not in FILTERS or (city and city not in CITIES):
        raise HTTPException(404, detail="Filtre inconnu")
    if admin.independent and view != "mine":
        raise HTTPException(403, detail="Vous voyez seulement votre file d'appels.")
    me = await _me(db, admin)
    q = await calls.queue(db, owner_id=me.id, view=view, filt=filter, city=city or None, page=page)
    names = await _names(db)
    manager = sa_roles.can(me.roles, "team.manage")
    members = [{"id": str(u.id), "name": u.full_name or u.email, "independent": bool(u.independent)}
               for u in (await db.execute(select(SuperAdminUser))).scalars() if _caller(u)]
    return {"total": q["total"], "page": q["page"], "pages": q["pages"],
            "rows": [_row(a, names, await calls.context_of(db, a)) for a in q["rows"]],
            "stats": await calls.stats(db, user_id=None if view == "team" else me.id),
            "hours": calls.ADVISED_HOURS, "outcomes": calls.OUTCOMES, "me": str(me.id), "manager": manager,
            "independent": admin.independent,
            "members": members if manager else [], "cities": [{"code": c, "label": v["label"]} for c, v in CITIES.items()],
            "zones": [{"slug": z["slug"], "label": z["label"], "city": z["city"]} for z in all_zones().values()]}


class AssignIn(BaseModel):
    city: str = Field(..., max_length=40)
    zones: list[str] = Field(default_factory=list, max_length=30)
    count: int = Field(20, ge=1, le=200)
    user_id: UUID


class TrainingIn(BaseModel):
    persona: str = Field(..., max_length=12)
    messages: list[dict] = Field(default_factory=list, max_length=40)


@router.post("/training/reply")
async def training_reply(payload: TrainingIn, admin: CurrentSuperAdmin = Depends(ACT), llm=Depends(get_llm_client)) -> dict:
    """Lot 176 — mode entraînement : la réplique du gérant joué par Bob. Rien n'est enregistré."""
    from app.services import call_training

    try:
        return {"text": await call_training.reply(llm, payload.persona, payload.messages)}
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from None


@router.post("/training/feedback")
async def training_feedback(payload: TrainingIn, admin: CurrentSuperAdmin = Depends(ACT), llm=Depends(get_llm_client)) -> dict:
    from app.services import call_training

    try:
        return await call_training.feedback(llm, payload.persona, payload.messages)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from None


@router.get("/results")
async def team_results(period: str = "7d", db: AsyncSession = Depends(get_db),
                       admin: CurrentSuperAdmin = Depends(RESULTS)) -> dict:
    """Lot 177 — résultats d'appels de chaque commercial sur la période (aujourd'hui, 7 ou 30 jours)."""
    if period not in results.PERIODS:
        raise HTTPException(404, detail="Période inconnue")
    return await results.team(db, period)


@router.get("/results/{user_id}")
async def member_results(user_id: UUID, period: str = "7d", db: AsyncSession = Depends(get_db),
                         admin: CurrentSuperAdmin = Depends(RESULTS)) -> dict:
    """Lot 177 — détail d'un commercial : jour par jour et ses derniers appels."""
    if period not in results.PERIODS:
        raise HTTPException(404, detail="Période inconnue")
    user = await db.get(SuperAdminUser, user_id)
    if user is None:
        raise HTTPException(404, detail="Membre introuvable")
    return await results.member(db, user, period)


@router.post("/assign")
async def assign(payload: AssignIn, db: AsyncSession = Depends(get_db),
                 admin: CurrentSuperAdmin = Depends(need("team.manage"))) -> dict:
    if payload.city not in CITIES or any(z not in all_zones() for z in payload.zones):
        raise HTTPException(404, detail="Ville ou quartier inconnu")
    target = await db.get(SuperAdminUser, payload.user_id)
    if target is None or not _caller(target):
        raise HTTPException(409, detail="Ce membre ne peut pas appeler (rôle Commercial ou Propriétaire nécessaire).")
    agencies = await calls.pick(db, city=payload.city, zones=payload.zones, count=payload.count)
    done = await calls.assign(db, agencies, target.id)
    return {"assigned": done, "to": target.full_name or target.email}


@router.get("/{agency_id}")
async def call_sheet(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(ACT)) -> dict:
    me = await _me(db, admin)
    agency = await _agency(db, agency_id, admin)
    names = await _names(db)
    history = await calls.history(db, agency)
    last = await calls.last_call(db, agency, me.id)
    return {"agency": _row(agency, names, await calls.context_of(db, agency)), "mine": agency.call_owner_id in (None, me.id),
            "facts": await calls.facts(db, agency),  # lot 176
            "history": [{"at": c.called_at.isoformat(), "who": c.user_name, "outcome": calls.OUTCOMES.get(c.outcome, c.outcome),
                         "note": c.note, "email_to": c.email_to, "email_sent_at": c.email_sent_at.isoformat() if c.email_sent_at else None,
                         "visited": c.email_visit_at is not None} for c in history],
            "can_email": bool(last and last.outcome not in ("NO_ANSWER", "OPT_OUT") and last.email_sent_at is None
                              and calls.aware(last.called_at) >= immo100.now_utc() - calls.EMAIL_WINDOW and not agency.opted_out_at),
            "callable": agency.phone_status == "VALIDATED" and not agency.opted_out_at and not agency.verified_at,
            "me_name": _who(me), "outcomes": calls.OUTCOMES}


class CallIn(BaseModel):
    outcome: str = Field(..., max_length=16)
    note: str = Field("", max_length=calls.NOTE_MAX)
    callback_at: datetime | None = None


@router.post("/{agency_id}")
async def record_call(agency_id: UUID, payload: CallIn, db: AsyncSession = Depends(get_db),
                      admin: CurrentSuperAdmin = Depends(ACT)) -> dict:
    me = await _me(db, admin)
    agency = await _agency(db, agency_id, admin)
    if agency.phone_status != "VALIDATED" or agency.verified_at or agency.tenant_id:
        raise HTTPException(409, detail="Cette agence n'est pas à appeler.")
    try:
        call = await calls.record(db, agency, user_id=me.id, user_name=_who(me), outcome=payload.outcome,
                                  note=payload.note, callback_at=payload.callback_at)
    except calls.CallError as exc:
        raise HTTPException(409, detail=str(exc)) from None
    await log_audit_event(db, actor=f"superadmin:{me.id}", action=f"IMMO100_CALL_{call.outcome}",
                          details={"siret": agency.siret, "by": _who(me)})
    await db.commit()
    return await call_sheet(agency_id, db, admin)


class EmailIn(BaseModel):
    email: str = Field("", max_length=320)
    consent: bool = False
    first_name: str = Field("", max_length=calls.FIRST_NAME_MAX)
    line: str = Field("", max_length=calls.LINE_MAX)


@router.post("/{agency_id}/email")
async def email_after_call(agency_id: UUID, payload: EmailIn, db: AsyncSession = Depends(get_db),
                           admin: CurrentSuperAdmin = Depends(ACT)) -> dict:
    me = await _me(db, admin)
    agency = await _agency(db, agency_id, admin)
    try:
        await calls.send_email(db, agency, user_id=me.id, user_name=_who(me), user_email=me.email, email=payload.email,
                               consent=payload.consent, first_name=payload.first_name, line=payload.line)
    except calls.CallError as exc:
        raise HTTPException(409, detail=str(exc)) from None
    except Exception:  # noqa: BLE001 — serveur d'envoi indisponible
        raise HTTPException(503, detail="Envoi impossible pour l'instant : réessayez dans quelques minutes.") from None
    await log_audit_event(db, actor=f"superadmin:{me.id}", action="IMMO100_CALL_EMAIL", details={"siret": agency.siret, "by": _who(me)})
    await db.commit()
    return await call_sheet(agency_id, db, admin)


@router.post("/{agency_id}/preview")
async def email_preview(agency_id: UUID, payload: EmailIn, db: AsyncSession = Depends(get_db),
                        admin: CurrentSuperAdmin = Depends(ACT)) -> dict:
    me = await _me(db, admin)
    agency = await _agency(db, agency_id, admin)
    subject, _, html = calls.email_parts(agency, first_name=" ".join(payload.first_name.split())[:calls.FIRST_NAME_MAX],
                                         line=" ".join(payload.line.split())[:calls.LINE_MAX], sender=_who(me),
                                         called_at=immo100.now_utc())
    return {"subject": subject, "html": html}


@router.post("/{agency_id}/take")
async def take(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(ACT)) -> dict:
    me = await _me(db, admin)
    agency = await _agency(db, agency_id, admin)
    if admin.independent:
        raise HTTPException(403, detail="Les agences de votre file vous sont confiées par l'équipe.")
    if agency.call_owner_id not in (None, me.id):
        raise HTTPException(409, detail="Cette agence est déjà dans la file d'un autre membre.")
    await calls.assign(db, [agency], me.id)
    return {"ok": True}


@router.post("/{agency_id}/release")
async def release(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(ACT)) -> dict:
    me = await _me(db, admin)
    agency = await _agency(db, agency_id, admin)
    if agency.call_owner_id not in (None, me.id) and not sa_roles.can(me.roles, "team.manage"):
        raise HTTPException(403, detail="Seul le Propriétaire peut retirer une agence de la file d'un autre membre.")
    agency.call_owner_id = None
    await db.commit()
    return {"ok": True}
