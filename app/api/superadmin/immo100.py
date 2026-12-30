"""
Lot 140 — Immo100 dans le Super Admin : contacts des agences à valider (rien n'est utilisé avant), saisie du site ou
de l'adresse à la main, agences à contacter par courrier, signalements (erreur, retrait, « C'est mon agence »),
lancement de l'import Sirene et de la recherche des contacts. Voir : prospection ; agir : prospects.edit.
"""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentSuperAdmin, need
from app.models.immo100 import AgencyQrCode, DirectoryAgency, DirectoryClaim, DirectoryImport, DirectoryReport
from app.models.superadmin_user import SuperAdminUser
from app.services import immo100, immo100_contacts
from app.services.audit import log_audit_event
from app.services.immo100_sirene import CITIES, all_zones

router = APIRouter(prefix="/api/v1/superadmin/immo100", tags=["superadmin"])
VIEW, EDIT = need("immo100.view"), need("immo100.edit")  # lot 164 : périmètre Immo100
CAMPAIGNS = need("immo100.campaigns")
STATUSES = ("PROPOSED", "NO_EMAIL", "VALIDATED", "REFUSED", "POSTAL", "IGNORED", "TODO", "PHONES")  # lot 163 : PHONES
PAGE = 50


async def _name(db, admin: CurrentSuperAdmin) -> str:
    me = await db.get(SuperAdminUser, admin.superadmin_user_id)
    if me is None or not me.active:
        raise HTTPException(status_code=401, detail="Non authentifié")
    return me.full_name or me.email


async def _audit(db, admin: CurrentSuperAdmin, action: str, agency: DirectoryAgency, who: str,
                 details: dict | None = None) -> None:
    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action=action,
                          details={"siret": agency.siret, "by": who, **(details or {})})
    await db.commit()


def _row(a: DirectoryAgency) -> dict:
    from app.services.immo100_campaigns import SEGMENTS, segment_of

    return {"segment": segment_of(a), "segment_label": SEGMENTS[segment_of(a)], "network": a.network,
            "network_source": a.network_source, "staff_band": a.staff_band,
            "id": str(a.id), "name": a.name, "siret": a.siret, "city": a.city, "zone": a.zone,
            "place": all_zones().get(a.zone or "", {}).get("label") or immo100.city_label(a.city),
            "address": a.address, "website": a.website, "website_source": a.website_source,
            "status": a.contact_status, "kind": a.contact_kind, "email": a.contact_email,
            "source_url": a.contact_source_url, "note": a.contact_note, "decided_by": a.contact_decided_by,
            "opted_out": a.opted_out_at is not None, "removed": a.removed_at is not None,
            "views_month": a.views_month_count if a.views_month == immo100.month_of(immo100.now_utc()) else 0,
            "verified": a.verified_at is not None, "url": immo100.agency_url(a),
            # lot 163 : téléphone lu sur le site, à valider
            "phone": a.phone, "phone_label": immo100.phone_label(a.phone), "phone_status": a.phone_status,
            "phone_source_url": a.phone_source_url, "phone_decided_by": a.phone_decided_by}


@router.get("/overview")
async def overview(city: str = "lyon", db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    if city not in CITIES:
        raise HTTPException(404, detail="Ville inconnue")
    rows = await db.execute(select(DirectoryAgency.contact_status, func.count()).where(
        DirectoryAgency.city == city, *immo100.visible(), immo100.not_test()).group_by(DirectoryAgency.contact_status))
    by_status = {s: n for s, n in rows.all()}
    last = (await db.execute(select(DirectoryImport).where(DirectoryImport.city == city)
                             .order_by(DirectoryImport.id.desc()).limit(1))).scalar_one_or_none()
    settings = get_settings()
    phones = dict((await db.execute(select(DirectoryAgency.phone_status, func.count()).where(
        DirectoryAgency.city == city, *immo100.visible(), immo100.not_test()).group_by(DirectoryAgency.phone_status))).all())
    open_reports = (await db.execute(select(func.count()).select_from(DirectoryReport).where(
        DirectoryReport.handled_at.is_(None)))).scalar_one()
    open_claims = (await db.execute(select(func.count()).select_from(DirectoryClaim).where(
        DirectoryClaim.status == "REVIEW"))).scalar_one()
    verified_count = (await db.execute(select(func.count()).select_from(DirectoryAgency).where(
        DirectoryAgency.city == city, DirectoryAgency.verified_at.is_not(None), *immo100.visible(), immo100.not_test()))).scalar_one()
    now = immo100.now_utc()
    letter_scans = (await db.execute(select(func.coalesce(func.sum(AgencyQrCode.scans), 0)).join(
        DirectoryAgency, DirectoryAgency.id == AgencyQrCode.agency_id).where(
        DirectoryAgency.city == city, AgencyQrCode.support == "LETTRE"))).scalar_one()
    return {"city": city, "letter_scans": int(letter_scans or 0), "cities": [{"code": c, "label": v["label"]} for c, v in CITIES.items()],
            "total": sum(by_status.values()), "by_status": by_status, "open_reports": open_reports, "by_phone": phones,
            "open_claims": open_claims, "verified": verified_count,
            "searches_month": await immo100_contacts.searches_this_month(db, now),
            "search_cap": settings.immo100_search_monthly_cap,
            "insee_ready": bool(settings.immo100_insee_api_key), "brave_ready": bool(settings.immo100_brave_api_key),
            "last_import": None if last is None else {
                "started_at": last.started_at.isoformat(), "finished_at": last.finished_at.isoformat() if last.finished_at else None,
                "kept": last.kept, "created": last.created, "closed": last.closed,
                "skipped_individual": last.skipped_individual, "skipped_partial": last.skipped_partial, "error": last.error}}


@router.get("/contacts")
async def contacts(city: str = "lyon", status: str = "PROPOSED", page: int = 1, q: str = "",
                   db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    if city not in CITIES or status not in STATUSES:
        raise HTTPException(404, detail="Filtre inconnu")
    wanted = DirectoryAgency.phone_status == "PROPOSED" if status == "PHONES" else DirectoryAgency.contact_status == status
    query = select(DirectoryAgency).where(DirectoryAgency.city == city, wanted, *immo100.visible())
    if q.strip():
        query = query.where(func.lower(DirectoryAgency.name).contains(q.strip().lower()[:60]))
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    page = max(1, page)
    rows = (await db.execute(query.order_by(DirectoryAgency.zone, DirectoryAgency.name)
                             .offset((page - 1) * PAGE).limit(PAGE))).scalars().all()
    return {"total": total, "page": page, "pages": max(1, -(-total // PAGE)), "rows": [_row(a) for a in rows]}


async def _agency(db, agency_id: UUID) -> DirectoryAgency:
    agency = await db.get(DirectoryAgency, agency_id)
    if agency is None:
        raise HTTPException(404, detail="Agence introuvable")
    return agency


async def _decide(db, admin, agency_id: UUID, status: str, allowed_from: tuple[str, ...]) -> dict:
    agency = await _agency(db, agency_id)
    if agency.contact_status not in allowed_from:
        raise HTTPException(409, detail="Cette fiche a déjà été traitée.")
    if status == "VALIDATED" and not agency.contact_email:
        raise HTTPException(409, detail="Aucune adresse à valider.")
    who = await _name(db, admin)
    previous = agency.contact_status
    agency.contact_status, agency.contact_decided_by = status, who
    agency.contact_decided_at = datetime.now(timezone.utc)
    await _audit(db, admin, f"IMMO100_CONTACT_{status}", agency, who, {"from": previous})
    return _row(agency)


@router.post("/agencies/{agency_id}/validate")
async def validate(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    return await _decide(db, admin, agency_id, "VALIDATED", ("PROPOSED", "REFUSED"))


@router.post("/agencies/{agency_id}/refuse")
async def refuse(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    return await _decide(db, admin, agency_id, "REFUSED", ("PROPOSED", "VALIDATED"))


@router.post("/agencies/{agency_id}/postal")
async def postal(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    return await _decide(db, admin, agency_id, "POSTAL", ("NO_EMAIL", "REFUSED", "IGNORED"))


@router.post("/agencies/{agency_id}/ignore")
async def ignore(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    return await _decide(db, admin, agency_id, "IGNORED", ("NO_EMAIL", "POSTAL", "REFUSED"))


class WebsiteIn(BaseModel):
    website: str = Field("", max_length=300)


@router.put("/agencies/{agency_id}/website")
async def set_website(agency_id: UUID, payload: WebsiteIn, db: AsyncSession = Depends(get_db),
                      admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    """Site saisi à la main : la page contact est lue tout de suite, l'adresse trouvée reste à valider."""
    agency = await _agency(db, agency_id)
    site = immo100_contacts.normalize_site(payload.website)
    if site is None:
        raise HTTPException(422, detail="Indiquez l'adresse du site de l'agence (pas un portail ni un réseau social).")
    agency.website, agency.website_source = site, "MANUAL"
    immo100_contacts.apply(agency, await immo100_contacts.read_site(site), datetime.now(timezone.utc))
    await _audit(db, admin, "IMMO100_WEBSITE_MANUAL", agency, await _name(db, admin))
    return _row(agency)


class EmailIn(BaseModel):
    email: str = Field("", max_length=320)
    source_url: str = Field("", max_length=300)


@router.put("/agencies/{agency_id}/email")
async def set_email(agency_id: UUID, payload: EmailIn, db: AsyncSession = Depends(get_db),
                    admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    """Adresse trouvée à la main par l'équipe, publiée par l'agence (page où elle figure obligatoire) : validée."""
    agency = await _agency(db, agency_id)
    email = immo100.clean_email(payload.email)
    source = (payload.source_url or "").strip()
    if not email:
        raise HTTPException(422, detail="Adresse e-mail invalide.")
    if not source.startswith("http"):
        raise HTTPException(422, detail="Indiquez la page où l'agence publie cette adresse.")
    who = await _name(db, admin)
    agency.contact_email, agency.contact_source_url = email, source[:300]
    agency.contact_kind = immo100_contacts.kind_of(email, agency.website or source)
    agency.contact_status, agency.contact_note = "VALIDATED", "Saisie à la main par l'équipe"
    agency.contact_decided_by, agency.contact_decided_at = who, datetime.now(timezone.utc)
    await _audit(db, admin, "IMMO100_EMAIL_MANUAL", agency, who)
    return _row(agency)


# --- Lot 163 : téléphones ------------------------------------------------------------------------------------------

async def _decide_phone(db, admin, agency_id: UUID, status: str) -> dict:
    agency = await _agency(db, agency_id)
    if status == "VALIDATED" and not agency.phone:
        raise HTTPException(409, detail="Aucun numéro à valider.")
    who = await _name(db, admin)
    previous = agency.phone_status
    agency.phone_status, agency.phone_decided_by = status, who
    agency.phone_decided_at = datetime.now(timezone.utc)
    await _audit(db, admin, f"IMMO100_PHONE_{status}", agency, who, {"from": previous})
    return _row(agency)


@router.post("/agencies/{agency_id}/phone/validate")
async def validate_phone(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    return await _decide_phone(db, admin, agency_id, "VALIDATED")


@router.post("/agencies/{agency_id}/phone/refuse")
async def refuse_phone(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    return await _decide_phone(db, admin, agency_id, "REFUSED")


class PhoneIn(BaseModel):
    phone: str = Field("", max_length=30)
    source_url: str = Field("", max_length=300)


@router.put("/agencies/{agency_id}/phone")
async def set_phone(agency_id: UUID, payload: PhoneIn, db: AsyncSession = Depends(get_db),
                    admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    """Numéro trouvé à la main, publié par l'agence (page où il figure obligatoire) : validé."""
    agency = await _agency(db, agency_id)
    phone = immo100.clean_phone(payload.phone)
    source = (payload.source_url or "").strip()
    if not phone:
        raise HTTPException(422, detail="Numéro de téléphone français invalide.")
    if not source.startswith("http"):
        raise HTTPException(422, detail="Indiquez la page où l'agence publie ce numéro.")
    who = await _name(db, admin)
    agency.phone, agency.phone_source_url, agency.phone_status = phone, source[:300], "VALIDATED"
    agency.phone_decided_by, agency.phone_decided_at = who, datetime.now(timezone.utc)
    await _audit(db, admin, "IMMO100_PHONE_MANUAL", agency, who)
    return _row(agency)


# --- Signalements --------------------------------------------------------------------------------------------------

@router.get("/reports")
async def reports(db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    rows = (await db.execute(select(DirectoryReport, DirectoryAgency).outerjoin(  # lot 169 : page hors fiche
        DirectoryAgency, DirectoryAgency.id == DirectoryReport.agency_id).order_by(
        DirectoryReport.handled_at.is_not(None), DirectoryReport.created_at.desc()).limit(200))).all()
    from app.services import immo100_notices as notices

    return {"rows": [{"id": str(r.id), "kind": r.kind, "kind_label": immo100.REPORT_KINDS[r.kind], "email": r.email,
                      "message": r.message, "created_at": r.created_at.isoformat() if r.created_at else None,
                      "handled_at": r.handled_at.isoformat() if r.handled_at else None, "handled_by": r.handled_by,
                      "agency": _row(a) if a is not None else None,
                      # Lot 169 — DSA : référence, page, nom, décision motivée
                      "reference": r.reference, "page_url": r.page_url, "name": r.name,
                      "decision": r.decision, "decision_label": notices.DECISIONS.get(r.decision or ""),
                      "decision_reason": r.decision_reason, "decision_basis": r.decision_basis,
                      "decision_target": r.decision_target,
                      "agency_notified": r.agency_notified_at is not None} for r, a in rows],
            "decisions": notices.DECISIONS}


@router.post("/reports/{report_id}/done")
async def report_done(report_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    report = await db.get(DirectoryReport, report_id)
    if report is None:
        raise HTTPException(404, detail="Signalement introuvable")
    if report.kind == "ILLEGAL":  # lot 169 : jamais sans décision motivée
        raise HTTPException(409, detail="Un signalement de contenu illicite se clôt par une décision motivée.")
    if report.handled_at is None:
        report.handled_at, report.handled_by = datetime.now(timezone.utc), await _name(db, admin)
        await db.commit()
    return {"ok": True}


class DecisionIn(BaseModel):
    decision: str = Field("", max_length=10)
    reason: str = Field("", max_length=2000)
    basis: str = Field("", max_length=300)
    target: str = Field("", max_length=2000)


@router.post("/reports/{report_id}/decision")
async def report_decision(report_id: UUID, payload: DecisionIn, db: AsyncSession = Depends(get_db),
                          admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    """Lot 169 — DSA, articles 16 et 17 : décision motivée, envoyée à l'auteur du signalement et à l'agence."""
    from app.services import immo100_notices as notices

    report = await db.get(DirectoryReport, report_id)
    if report is None:
        raise HTTPException(404, detail="Signalement introuvable")
    try:
        return await notices.decide(db, report, decision=payload.decision, reason=payload.reason, basis=payload.basis,
                                    target=payload.target, who=await _name(db, admin))
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@router.post("/agencies/{agency_id}/remove")
async def remove(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    """Retrait accepté : la fiche disparaît et ne revient pas aux imports suivants."""
    agency = await _agency(db, agency_id)
    who = await _name(db, admin)
    if agency.removed_at is None:
        agency.removed_at, agency.removed_by = datetime.now(timezone.utc), who
        await _audit(db, admin, "IMMO100_AGENCY_REMOVED", agency, who)
    return _row(agency)


@router.post("/agencies/{agency_id}/restore")
async def restore(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    agency = await _agency(db, agency_id)
    if immo100.is_demo(agency):  # lot 148 b : la fiche de démonstration ne devient jamais publique
        raise HTTPException(status_code=409, detail="Fiche de démonstration de l'agence de test : elle reste hors de l'annuaire.")
    who = await _name(db, admin)
    if agency.removed_at is not None:
        agency.removed_at = agency.removed_by = None
        await _audit(db, admin, "IMMO100_AGENCY_RESTORED", agency, who)
    return _row(agency)


# --- Tâches --------------------------------------------------------------------------------------------------------

@router.post("/import")
async def run_import(_: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    if not get_settings().immo100_insee_api_key:
        raise HTTPException(409, detail="Clé de l'API Sirene absente : ajoutez IMMO100_INSEE_API_KEY dans le .env.")
    from app.workers.immo100 import import_task

    import_task.delay()
    return {"started": True}


@router.post("/contacts/run")
async def run_contacts(_: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    from app.workers.immo100 import contacts_task

    contacts_task.delay()
    return {"started": True}


# --- Lot 141 : revendications ---------------------------------------------------------------------------------------

class ClaimRefuseIn(BaseModel):
    reason: str = Field("", max_length=20)


METHOD_LABELS = {"AGENCY_EMAIL": "Code à l'adresse de l'agence", "DOMAIN_EMAIL": "Code à l'e-mail du domaine",
                 "DOCUMENT": "Justificatif"}


@router.get("/claims")
async def claims(db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    from app.services import immo100_claims

    rows = (await db.execute(select(DirectoryClaim, DirectoryAgency).join(
        DirectoryAgency, DirectoryAgency.id == DirectoryClaim.agency_id).where(
        DirectoryClaim.status.in_(("REVIEW", "VERIFIED", "REFUSED"))).order_by(
        DirectoryClaim.status != "REVIEW", DirectoryClaim.created_at.desc()).limit(200))).all()
    return {"reasons": immo100_claims.REFUSAL_REASONS, "rows": [{
        "id": str(c.id), "status": c.status, "method": c.method, "method_label": METHOD_LABELS.get(c.method or "", "—"),
        "name": f"{c.first_name} {c.last_name}", "role": c.role, "email": c.email, "phone": c.phone,
        "document_type": immo100_claims.DOC_TYPES.get(c.document_type or ""),
        "has_document": immo100_claims.document_file(c) is not None,
        "already_verified": a.tenant_id is not None and c.status == "REVIEW",
        "refused_reason": immo100_claims.REFUSAL_REASONS.get(c.refused_reason or ""),
        "decided_by": c.decided_by, "decided_at": c.decided_at.isoformat() if c.decided_at else None,
        "created_at": c.created_at.isoformat() if c.created_at else None, "agency": _row(a)} for c, a in rows]}


async def _claim(db, claim_id: UUID):
    claim = await db.get(DirectoryClaim, claim_id)
    if claim is None:
        raise HTTPException(404, detail="Revendication introuvable")
    return claim, await _agency(db, claim.agency_id)


@router.get("/claims/{claim_id}/document")
async def claim_document(claim_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(VIEW)):
    from app.services import immo100_claims

    claim, agency = await _claim(db, claim_id)
    path = immo100_claims.document_file(claim)
    if path is None:
        raise HTTPException(404, detail="Justificatif effacé ou absent")
    await _audit(db, admin, "IMMO100_CLAIM_DOCUMENT_VIEWED", agency, await _name(db, admin))
    media = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png"}[path.suffix.lstrip(".")]
    return FileResponse(path, media_type=media, headers={"Cache-Control": "no-store",
                                                         "Content-Disposition": "inline"})


@router.post("/claims/{claim_id}/approve")
async def claim_approve(claim_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    from app.services import immo100_claims

    claim, agency = await _claim(db, claim_id)
    who = await _name(db, admin)
    try:
        await immo100_claims.approve(db, claim, agency, f"superadmin:{admin.superadmin_user_id}")
    except immo100_claims.ClaimError as exc:
        raise HTTPException(exc.status, detail=exc.message) from None
    claim.decided_by = who
    await _audit(db, admin, "IMMO100_CLAIM_APPROVED", agency, who)
    return {"ok": True}


@router.post("/claims/{claim_id}/refuse")
async def claim_refuse(claim_id: UUID, payload: ClaimRefuseIn, db: AsyncSession = Depends(get_db),
                       admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    from app.services import immo100_claims

    claim, agency = await _claim(db, claim_id)
    who = await _name(db, admin)
    try:
        await immo100_claims.refuse(db, claim, agency, who, payload.reason)
    except immo100_claims.ClaimError as exc:
        raise HTTPException(exc.status, detail=exc.message) from None
    await _audit(db, admin, "IMMO100_CLAIM_REFUSED", agency, who, {"reason": payload.reason})
    return {"ok": True}


# ---- Lot 150 : lettres d'invitation (agences « Courrier »), QR vers la page « Vous êtes une agence » ----
LETTER_LIMIT = 300


async def _letters_html(db, agencies: list) -> HTMLResponse:
    from app.services import immo100_kit as kit

    if not kit.available():
        raise HTTPException(409, detail="Les lettres ont besoin d'immo100.fr en service (IMMO100_SITE_URL).")
    items = [(a, await kit.qr_for(db, a, "LETTRE")) for a in agencies]
    today = immo100.now_utc().astimezone(immo100.PARIS).date()
    return HTMLResponse(kit.letters(items, today), headers={"Cache-Control": "no-store"})


@router.get("/letters", response_class=HTMLResponse)
async def letters(city: str = "lyon", db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(EDIT)):
    """Toutes les lettres des agences marquées « Courrier » de la ville (jamais une fiche vérifiée, retirée ou fermée)."""
    if city not in CITIES:
        raise HTTPException(404, detail="Ville inconnue")
    agencies = (await db.execute(select(DirectoryAgency).where(
        DirectoryAgency.city == city, DirectoryAgency.contact_status == "POSTAL", DirectoryAgency.verified_at.is_(None),
        *immo100.visible()).order_by(DirectoryAgency.postal_code, DirectoryAgency.name).limit(LETTER_LIMIT))).scalars().all()
    return await _letters_html(db, list(agencies))


@router.get("/agencies/{agency_id}/letter", response_class=HTMLResponse)
async def letter(agency_id: UUID, db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(EDIT)):
    agency = await _agency(db, agency_id)
    if immo100.verified(agency) or agency.removed_at or agency.closed_at:
        raise HTTPException(409, detail="Pas de lettre pour une fiche vérifiée, retirée ou fermée.")
    return await _letters_html(db, [agency])


# ---- Lot 156 : réseau corrigé à la main ; campagnes (vagues d'invitations à revendiquer sa fiche) ----

class NetworkIn(BaseModel):
    network: str | None = Field(default=None, max_length=40)   # "" = indépendante ; None = laisser l'import décider


@router.put("/agencies/{agency_id}/network")
async def set_network(agency_id: UUID, payload: NetworkIn, db: AsyncSession = Depends(get_db),
                      admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    from app.services.immo100_sirene import network_of

    agency = await _agency(db, agency_id)
    who = await _name(db, admin)
    if payload.network is None:
        agency.network, agency.network_source = network_of(agency.name, agency.legal_name), "AUTO"
    else:
        agency.network, agency.network_source = (" ".join(payload.network.split())[:40] or None), "MANUAL"
    await _audit(db, admin, "IMMO100_NETWORK_SET", agency, who, {"network": agency.network or ""})
    return _row(agency)


class WaveIn(BaseModel):
    city: str = Field(max_length=40)
    zones: list[str] = Field(default_factory=list, max_length=20)
    segments: list[str] = Field(default_factory=list, max_length=3)
    start_on: str = Field(default="", max_length=10)
    daily_cap: int = 30


async def _wave(db, wave_id: UUID):
    from app.models.immo100 import ProspectWave

    wave = await db.get(ProspectWave, wave_id)
    if wave is None:
        raise HTTPException(404, detail="Vague introuvable")
    return wave


@router.get("/waves")
async def waves(city: str = "lyon", db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    from app.models.immo100 import ProspectWave
    from app.services import immo100_campaigns as camp

    if city not in CITIES:
        raise HTTPException(404, detail="Ville inconnue")
    rows = (await db.execute(select(ProspectWave).where(ProspectWave.city == city)
                             .order_by(ProspectWave.created_at.desc()))).scalars().all()
    zones = [{"slug": slug, "label": z["label"]} for slug, z in all_zones().items() if z["city"] == city]
    return {"cities": [{"code": c, "label": conf["label"]} for c, conf in CITIES.items()], "zones": zones,
            "segments": [{"code": k, "label": v} for k, v in camp.SEGMENTS.items()], "caps": list(camp.CAPS),
            "sending_now": camp.can_send(immo100.now_utc()),
            "waves": [await camp.wave_view(db, w) for w in rows]}


@router.post("/waves/preview")
async def wave_preview(payload: WaveIn, db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    from app.services import immo100_campaigns as camp

    if payload.city not in CITIES:
        raise HTTPException(404, detail="Ville inconnue")
    found = await camp.candidates(db, payload.city, payload.zones, payload.segments)
    return {"agencies": len(found["agencies"]), "email": found["email"], "postal": found["postal"], "skipped": found["skipped"]}


@router.post("/waves")
async def wave_create(payload: WaveIn, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(CAMPAIGNS)) -> dict:
    from app.services import immo100_campaigns as camp

    who = await _name(db, admin)
    try:
        wave = await camp.create_wave(db, city=payload.city, zones=payload.zones, segments=payload.segments,
                                      start_on=payload.start_on, daily_cap=payload.daily_cap, created_by=who)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action="IMMO100_WAVE_CREATED",
                          details={"wave": str(wave.id), "by": who, "zones": wave.zones, "segments": wave.segments})
    await db.commit()
    return await camp.wave_view(db, wave, with_members=True)


@router.get("/waves/{wave_id}")
async def wave_detail(wave_id: UUID, db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    from app.services import immo100_campaigns as camp

    return await camp.wave_view(db, await _wave(db, wave_id), with_members=True)


@router.post("/waves/{wave_id}/{action}")
async def wave_action(wave_id: UUID, action: str, db: AsyncSession = Depends(get_db),
                      admin: CurrentSuperAdmin = Depends(CAMPAIGNS)) -> dict:
    from app.services import immo100_campaigns as camp

    wave = await _wave(db, wave_id)
    who = await _name(db, admin)
    if action == "start" and wave.status == "DRAFT":
        await camp.start_wave(db, wave)
    elif action == "pause" and wave.status == "RUNNING":
        wave.status = "PAUSED"
    elif action == "resume" and wave.status == "PAUSED":
        wave.status = "RUNNING"
    elif action == "delete" and wave.status == "DRAFT":
        await db.delete(wave)
        await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action="IMMO100_WAVE_DELETED",
                              details={"wave": str(wave_id), "by": who})
        await db.commit()
        return {"ok": True}
    elif action == "test":
        return await _wave_test(db, wave, admin)
    else:
        raise HTTPException(409, detail="Action impossible dans l'état actuel de la vague.")
    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action=f"IMMO100_WAVE_{action.upper()}",
                          details={"wave": str(wave.id), "by": who})
    await db.commit()
    return await camp.wave_view(db, wave, with_members=True)


async def _wave_test(db, wave, admin) -> dict:
    """Les 3 e-mails, envoyés au membre de l'équipe seul (rien n'est noté) ; liens de visite et de désinscription neutralisés."""
    from app.models.immo100 import ProspectWaveMember
    from app.services import immo100_campaigns as camp
    from app.services.immo100_mail import e as immo100_mail_escape

    me = await db.get(SuperAdminUser, admin.superadmin_user_id)
    first = (await db.execute(select(DirectoryAgency).join(ProspectWaveMember, ProspectWaveMember.agency_id == DirectoryAgency.id)
                              .where(ProspectWaveMember.wave_id == wave.id).order_by(ProspectWaveMember.channel, DirectoryAgency.name)
                              .limit(1))).scalar_one_or_none()
    if me is None or first is None:
        raise HTTPException(409, detail="Aucune agence dans cette vague.")
    now = immo100.now_utc()
    sent = 0
    for step in (1, 2, 3):
        subject, body, html = await camp.email_parts(db, first, step, now)
        body = body.replace(immo100.opt_out_url(first), "(lien de désinscription de l'agence, retiré de l'essai)")
        body = body.replace("&o=e", "&o=t")
        # lot 162 : la version HTML aussi (lien de désinscription neutralisé, visites de l'essai non comptées)
        html = html.replace(immo100_mail_escape(immo100.opt_out_url(first)), immo100_mail_escape(immo100.url()))
        html = html.replace("&amp;o=e", "&amp;o=t")
        try:
            sent += bool(await camp.send(me.email, f"[Essai] {subject}", body, immo100.url(), html=html))
        except camp.SendError:
            raise HTTPException(503, detail="Envoi impossible pour le moment (serveur d'e-mail).") from None
    return {"ok": True, "sent": sent, "to": me.email, "agency": first.name}


@router.get("/waves/{wave_id}/letters", response_class=HTMLResponse)
async def wave_letters(wave_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(CAMPAIGNS)):
    """Les lettres de la vague à imprimer (sans adresse, adresse en erreur, sans réaction après les 3 e-mails) ; notées envoyées."""
    from app.services import immo100_campaigns as camp

    wave = await _wave(db, wave_id)
    agencies = (await camp.letters_due(db, wave))[:LETTER_LIMIT]
    if not agencies:
        raise HTTPException(409, detail="Aucune lettre à imprimer pour cette vague.")
    page = await _letters_html(db, agencies)
    await camp.mark_letters(db, agencies)
    who = await _name(db, admin)
    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action="IMMO100_WAVE_LETTERS",
                          details={"wave": str(wave.id), "by": who, "count": len(agencies)})
    await db.commit()
    return page


@router.post("/waves/{wave_id}/members/{member_id}/{action}")
async def member_action(wave_id: UUID, member_id: UUID, action: str, db: AsyncSession = Depends(get_db),
                        admin: CurrentSuperAdmin = Depends(CAMPAIGNS)) -> dict:
    """replied (a répondu : séquence arrêtée), bounced (adresse en erreur : lettre), called (appel fait), remove."""
    from app.models.immo100 import ProspectWaveMember
    from app.services import immo100_campaigns as camp

    member = await db.get(ProspectWaveMember, member_id)
    if member is None or member.wave_id != wave_id:
        raise HTTPException(404, detail="Agence introuvable dans cette vague")
    now, who = immo100.now_utc(), await _name(db, admin)
    if action == "replied" and not member.stop_reason:
        camp._stop(member, "REPLIED", now)
    elif action == "remove" and not member.stop_reason:
        camp._stop(member, "REMOVED", now)
    elif action == "bounced" and member.channel == "EMAIL":
        member.channel, member.bounced, member.next_at = "POSTAL", True, None
    elif action == "called" and not member.call_done_at:
        member.call_done_at, member.call_done_by = now, who
    else:
        raise HTTPException(409, detail="Action impossible pour cette agence.")
    agency = await db.get(DirectoryAgency, member.agency_id)
    await _audit(db, admin, f"IMMO100_WAVE_MEMBER_{action.upper()}", agency, who, {"wave": str(wave_id)})
    return await camp.wave_view(db, await _wave(db, wave_id), with_members=True)
