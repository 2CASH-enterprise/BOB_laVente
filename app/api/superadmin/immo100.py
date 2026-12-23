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
VIEW, EDIT = need("prospects.view"), need("prospects.edit")
STATUSES = ("PROPOSED", "NO_EMAIL", "VALIDATED", "REFUSED", "POSTAL", "IGNORED", "TODO")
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
    return {"id": str(a.id), "name": a.name, "siret": a.siret, "city": a.city, "zone": a.zone,
            "place": all_zones().get(a.zone or "", {}).get("label") or immo100.city_label(a.city),
            "address": a.address, "website": a.website, "website_source": a.website_source,
            "status": a.contact_status, "kind": a.contact_kind, "email": a.contact_email,
            "source_url": a.contact_source_url, "note": a.contact_note, "decided_by": a.contact_decided_by,
            "opted_out": a.opted_out_at is not None, "removed": a.removed_at is not None,
            "views_month": a.views_month_count if a.views_month == immo100.month_of(immo100.now_utc()) else 0,
            "verified": a.verified_at is not None, "url": immo100.agency_url(a)}


@router.get("/overview")
async def overview(city: str = "lyon", db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    if city not in CITIES:
        raise HTTPException(404, detail="Ville inconnue")
    rows = await db.execute(select(DirectoryAgency.contact_status, func.count()).where(
        DirectoryAgency.city == city, *immo100.visible()).group_by(DirectoryAgency.contact_status))
    by_status = {s: n for s, n in rows.all()}
    last = (await db.execute(select(DirectoryImport).where(DirectoryImport.city == city)
                             .order_by(DirectoryImport.id.desc()).limit(1))).scalar_one_or_none()
    settings = get_settings()
    open_reports = (await db.execute(select(func.count()).select_from(DirectoryReport).where(
        DirectoryReport.handled_at.is_(None)))).scalar_one()
    open_claims = (await db.execute(select(func.count()).select_from(DirectoryClaim).where(
        DirectoryClaim.status == "REVIEW"))).scalar_one()
    verified_count = (await db.execute(select(func.count()).select_from(DirectoryAgency).where(
        DirectoryAgency.city == city, DirectoryAgency.verified_at.is_not(None), *immo100.visible()))).scalar_one()
    now = immo100.now_utc()
    letter_scans = (await db.execute(select(func.coalesce(func.sum(AgencyQrCode.scans), 0)).join(
        DirectoryAgency, DirectoryAgency.id == AgencyQrCode.agency_id).where(
        DirectoryAgency.city == city, AgencyQrCode.support == "LETTRE"))).scalar_one()
    return {"city": city, "letter_scans": int(letter_scans or 0), "cities": [{"code": c, "label": v["label"]} for c, v in CITIES.items()],
            "total": sum(by_status.values()), "by_status": by_status, "open_reports": open_reports,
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
    query = select(DirectoryAgency).where(DirectoryAgency.city == city, DirectoryAgency.contact_status == status,
                                          *immo100.visible())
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


# --- Signalements --------------------------------------------------------------------------------------------------

@router.get("/reports")
async def reports(db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    rows = (await db.execute(select(DirectoryReport, DirectoryAgency).join(
        DirectoryAgency, DirectoryAgency.id == DirectoryReport.agency_id).order_by(
        DirectoryReport.handled_at.is_not(None), DirectoryReport.created_at.desc()).limit(200))).all()
    return {"rows": [{"id": str(r.id), "kind": r.kind, "kind_label": immo100.REPORT_KINDS[r.kind], "email": r.email,
                      "message": r.message, "created_at": r.created_at.isoformat() if r.created_at else None,
                      "handled_at": r.handled_at.isoformat() if r.handled_at else None, "handled_by": r.handled_by,
                      "agency": _row(a)} for r, a in rows]}


@router.post("/reports/{report_id}/done")
async def report_done(report_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    report = await db.get(DirectoryReport, report_id)
    if report is None:
        raise HTTPException(404, detail="Signalement introuvable")
    if report.handled_at is None:
        report.handled_at, report.handled_by = datetime.now(timezone.utc), await _name(db, admin)
        await db.commit()
    return {"ok": True}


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
