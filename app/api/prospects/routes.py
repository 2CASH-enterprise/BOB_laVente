"""
Lot 61 — prospection d'AgenC'AI : le lien personnel /p/CODE (public) et la page Prospection du Super Admin.
Super Admins seulement (authentification séparée de celle des boutiques).
"""
import json
from html import escape
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentSuperAdmin, need, need_any
from app.models.prospect import Prospect, ProspectEvent
from app.models.superadmin_user import SuperAdminUser
from app.services import prospection as pros
from app.services.spreadsheet import MAX_BYTES, XLSX_MEDIA, to_xlsx

public_router = APIRouter(tags=["prospection"])
from app.services.countries import COUNTRIES as _COUNTRIES  # noqa: E402 — lot 69

COUNTRY_NAMES = {code: name for code, name, _ in _COUNTRIES}

router = APIRouter(prefix="/api/v1/superadmin/prospects", tags=["prospection"])


PREVIEW_TEXTS = {
    "ONLINE_STORE": ("Bob, le vendeur WhatsApp de votre boutique",
                     "Il répond à vos clients jour et nuit, conseille, prend les commandes et relance les paiements. "
                     "Essayez-le en 30 secondes avec vos produits."),
    "CAR_DEALERSHIP": ("Bob, le commercial WhatsApp de votre concession",
                       "Il renseigne sur vos véhicules, qualifie le client et fixe les essais, même le soir et le week-end. "
                       "Essayez-le en 30 secondes."),
    "INSURANCE_BROKER": ("Bob, l'assistant WhatsApp de votre cabinet",
                         "Il qualifie le besoin, prépare la demande de cotation et propose un rendez-vous, sans jamais "
                         "donner de prix. Essayez-le en 30 secondes."),
    "RESTAURANT": ("Diagnostic gratuit de votre restaurant, en 2 minutes",  # lot 130
                   "Naomy et Bob, votre équipe IA : le plat du jour publié sur vos réseaux, chaque client servi sur "
                   "WhatsApp. Votre diagnostic gratuit vous attend."),
    "SOFTWARE": ("Diagnostic gratuit pour votre logiciel, en 2 minutes",  # lot 137
                 "Naomy et Bob, votre équipe IA : vos nouveautés publiées sur vos réseaux, chaque prospect servi sur "
                 "WhatsApp, avec une démo ou un essai. Votre diagnostic gratuit vous attend."),
    "REAL_ESTATE": ("Bob, l'assistant WhatsApp de votre agence immobilière",
                    "Il présente vos biens, qualifie acheteurs, locataires et propriétaires, et fixe visites et "
                    "estimations, même le soir et le week-end. Essayez-le en 30 secondes."),
}


def _og_tags(sector: str | None, url: str) -> str:
    """Aperçu du lien (WhatsApp, Facebook, LinkedIn…) : titre, texte et visuel du secteur."""
    
    title, text = PREVIEW_TEXTS.get(sector or "", PREVIEW_TEXTS["ONLINE_STORE"])
    return (f'<meta name="description" content="{escape(text)}">\n'
            '<meta property="og:type" content="website">\n<meta property="og:site_name" content="Bob de AgenC\'AI">\n'
            f'<meta property="og:title" content="{escape(title)}">\n<meta property="og:description" content="{escape(text)}">\n'
            f'<meta property="og:image" content="{escape(pros.visual_url(sector))}">\n'
            '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">\n'
            f'<meta property="og:url" content="{escape(url)}">\n<meta name="twitter:card" content="summary_large_image">\n')


def _set_cookie(response: Response, prospect: Prospect) -> None:
    response.set_cookie(pros.COOKIE, prospect.code, max_age=pros.COOKIE_DAYS * 86400, httponly=True, samesite="lax",
                        secure=get_settings().public_base_url.startswith("https"), path="/")


_DEMO_PAGE = Path(__file__).resolve().parents[2] / "static" / "instant-demo" / "index.html"


@public_router.get("/demo/", include_in_schema=False)
async def demo_page(request: Request, secteur: str | None = None, p: str | None = None, src: str | None = None,
                    db: AsyncSession = Depends(get_db)) -> Response:
    """
    Lot 63 — la démo (avant le dossier statique /demo) : ouverte sur le secteur de l'adresse (?secteur=concession).
    Avec ?p=CODE, c'est le lien personnel d'un prospect : clic noté (vrai navigateur seulement), code gardé 30 jours.
    Un robot d'aperçu reçoit la même page avec le titre et le visuel du secteur.
    """
    from app.services import ad_links

    html = _DEMO_PAGE.read_text(encoding="utf-8")
    # Lot 82 — page Facebook de Bob en fin de démo (lien masqué si le réglage est vide).
    facebook = ad_links.facebook_page_url()
    html = html.replace("__FACEBOOK_PAGE_URL__", escape(facebook) if facebook else "")
    prospect = await pros.record_click(db, p, request.headers.get("user-agent")) if p else None
    ad_link = await ad_links.record_click(db, src, request.headers.get("user-agent"),
                                          request.cookies.get(ad_links.COOKIE)) if src else None
    sector = pros.sector_from_slug(secteur) or (prospect.sector if prospect is not None else None) or (
        ad_link.sector if ad_link is not None else None)
    if sector:
        url = pros.link(prospect.code, sector) if prospect is not None else pros.demo_url(sector)
        html = html.replace("</head>", _og_tags(sector, url) + "</head>", 1)
    response = HTMLResponse(html, headers={"Cache-Control": "no-store"})
    if prospect is not None and not pros.is_bot(request.headers.get("user-agent")):
        _set_cookie(response, prospect)
    if ad_link is not None:  # lot 82 : déjà filtré (robots, lien archivé)
        response.set_cookie(ad_links.COOKIE, ad_link.code, max_age=ad_links.COOKIE_DAYS * 86400, httponly=True,
                            samesite="lax", secure=get_settings().public_base_url.startswith("https"), path="/")
    return response


def contact_url(country: str | None = None) -> str | None:
    """Lot 138 — écrire à AgenC'AI (numéro du pays) pour être prévenu de l'ouverture d'un secteur."""
    from urllib.parse import quote

    digits = pros.naomy_number_for(country)
    return f"https://wa.me/{digits}?text={quote('Bonjour, je voudrais être prévenu(e) de l’ouverture de Bob pour mon secteur.')}" if digits else None


def closed_page(country: str | None = None) -> HTMLResponse:
    """Lot 138 — secteur fermé : pas d'inscription, un moyen d'écrire à AgenC'AI."""
    from app.services.sector_access import CLOSED_MESSAGE

    url = contact_url(country)
    button = (f'<a href="{escape(url)}" style="display:inline-block;background:#25D366;color:#111F18;font-weight:800;'
              f'padding:14px 26px;border-radius:999px;text-decoration:none;">Écrire à AgenC\'AI</a>') if url else ""
    return HTMLResponse(f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Bientôt pour votre secteur</title></head>
<body style="margin:0;background:#1B4332;color:#fff;font-family:-apple-system,Segoe UI,Roboto,sans-serif;">
<div style="max-width:460px;margin:0 auto;padding:48px 22px;text-align:center;">
<p style="font-size:20px;font-weight:800;margin:0 0 10px;">Bob arrive bientôt pour vous</p>
<p style="color:#D8F3DC;margin:0 0 24px;">{escape(CLOSED_MESSAGE)}</p>{button}
</div></body></html>""", headers={"Cache-Control": "no-store"})


@public_router.get("/invitation/{token}", include_in_schema=False)
async def sector_invitation_link(token: str, request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    """Lot 138 — lien d'invitation : gardé 30 jours dans le navigateur, puis l'inscription (secteur de l'invitation)."""
    from app.services import sector_access

    inv = await sector_access.active_invitation(db, token)
    if inv is None:
        return HTMLResponse("<!DOCTYPE html><html lang=\"fr\"><meta charset=\"utf-8\"><title>Invitation expirée</title>"
                            "<p style=\"font-family:sans-serif;padding:40px;text-align:center\">Cette invitation n'est plus "
                            "valable. Écrivez à AgenC'AI pour en recevoir une nouvelle.</p></html>",
                            status_code=404, headers={"Cache-Control": "no-store"})
    response = RedirectResponse("/dashboard/?preinscription=1", status_code=302, headers={"Cache-Control": "no-store"})
    response.set_cookie(sector_access.INVITE_COOKIE, inv.token, max_age=sector_access.INVITE_DAYS * 86400, httponly=True,
                        samesite="lax", secure=get_settings().public_base_url.startswith("https"), path="/")
    return response


@public_router.get("/essai/{token}", include_in_schema=False)
async def software_trial_link(token: str, request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    """Lot 137 — lien d'essai personnel envoyé par Bob (éditeur de logiciel) : premier clic noté, puis l'essai."""
    from app.services import software

    target = await software.follow(db, token, request.headers.get("user-agent"))
    if target is None:
        return HTMLResponse("<!DOCTYPE html><html lang=\"fr\"><meta charset=\"utf-8\"><title>Lien expiré</title>"
                            "<p style=\"font-family:sans-serif;padding:40px;text-align:center\">Ce lien d'essai n'est plus "
                            "valable. Écrivez à l'éditeur sur WhatsApp pour en recevoir un nouveau.</p></html>",
                            status_code=404, headers={"Cache-Control": "no-store"})
    return RedirectResponse(target, status_code=302, headers={"Cache-Control": "no-store"})


@public_router.get("/audit/{code}", include_in_schema=False)
async def prospect_audit_link(code: str, request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    """
    Lot 130 — lien personnel d'un restaurant : clic noté (vrai navigateur seulement), code gardé 30 jours, aperçu
    du visuel restaurant, puis WhatsApp chez Naomy avec « audit P-CODE » déjà écrit. Sans numéro Naomy : la démo.
    """
    prospect = await pros.record_click(db, code, request.headers.get("user-agent"))
    from app.services import sector_access

    if prospect is not None and not sector_access.prospect_open(prospect, await sector_access.open_sectors(db)):
        return closed_page(prospect.country)  # lot 138 : secteur fermé et prospect pas invité
    target = pros.audit_whatsapp_url(prospect.code if prospect is not None else None,
                                     prospect.country if prospect is not None else None)  # lot 130 b : +225 en CI
    sector = prospect.sector if prospect is not None and prospect.sector in pros.AUDIT_SECTORS else "RESTAURANT"  # lot 137
    if target is None:
        return RedirectResponse(pros.demo_url(sector, prospect.code if prospect is not None else None),
                                status_code=302, headers={"Cache-Control": "no-store"})
    url = pros.link(prospect.code, sector) if prospect is not None else target
    title = "Diagnostic gratuit de votre logiciel" if sector == "SOFTWARE" else "Diagnostic gratuit de votre restaurant"
    page = f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{title}</title>
<meta http-equiv="refresh" content="0;url={escape(target)}">
{_og_tags(sector, url)}</head>
<body style="margin:0;background:#075E54;color:#fff;font-family:-apple-system,Segoe UI,Roboto,sans-serif;">
<div style="max-width:460px;margin:0 auto;padding:48px 22px;text-align:center;">
<p style="font-size:20px;font-weight:800;margin:0 0 10px;">Votre diagnostic gratuit vous attend</p>
<p style="color:#CFEDE2;margin:0 0 24px;">WhatsApp s'ouvre chez Naomy, d'AgenC'AI.</p>
<a href="{escape(target)}" style="display:inline-block;background:#25D366;color:#111F18;font-weight:800;padding:14px 26px;border-radius:999px;text-decoration:none;">Ouvrir WhatsApp</a>
</div></body></html>"""
    response = HTMLResponse(page, headers={"Cache-Control": "no-store"})
    if prospect is not None and not pros.is_bot(request.headers.get("user-agent")):
        _set_cookie(response, prospect)
    return response


@public_router.get("/p/{code}", include_in_schema=False)
async def prospect_link(code: str, request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    """
    Ancien lien personnel (lots 61-62, déjà envoyé) : il mène au nouveau, la démo du secteur du prospect, qui note
    le clic. Code inconnu : la page de présentation sous l'adresse publique de Bob (…/bob/).
    """
    prospect = await _by_code(db, code)
    target = pros.link(prospect.code, prospect.sector) if prospect is not None else get_settings().public_base_url.rstrip("/") + "/"
    return RedirectResponse(target, status_code=302, headers={"Cache-Control": "no-store"})


# Lot 62 — ouverture d'un email (image de 1 pixel) et désinscription en un clic.
_PIXEL = bytes.fromhex("47494638396101000100800000ffffff00000021f90401000000002c00000000010001000002024401003b")


@public_router.get("/p/{code}/o/{email_id}.gif", include_in_schema=False)
async def prospect_open(code: str, email_id: str, db: AsyncSession = Depends(get_db)) -> Response:
    prospect = await _by_code(db, code)
    if prospect is not None:
        from app.services import prospect_mailer

        await prospect_mailer.record_open(db, prospect, email_id)
    return Response(_PIXEL, media_type="image/gif", headers={"Cache-Control": "no-store, max-age=0"})


async def _by_code(db, code: str):
    code = (code or "").strip().lower()[:16]
    return (await db.execute(select(Prospect).where(Prospect.code == code))).scalar_one_or_none()


def _page(title: str, text: str, form: bool = False) -> HTMLResponse:
    from html import escape

    button = ('<form method="post" action="" style="margin-top:18px;">'
              '<button style="background:#1B4332;color:#fff;border:0;border-radius:10px;padding:12px 20px;font-size:15px;font-weight:700;cursor:pointer;">'
              'Confirmer : ne plus recevoir ces emails</button></form>') if form else ""
    return HTMLResponse(f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title></head><body style="margin:0;background:#F4FAF6;font-family:-apple-system,Segoe UI,Roboto,sans-serif;color:#13241A;">
<div style="max-width:460px;margin:60px auto;background:#fff;border:1px solid #E3EBE6;border-radius:16px;padding:28px;">
<h1 style="font-size:20px;margin:0 0 10px;">{escape(title)}</h1><p style="margin:0;line-height:1.55;">{escape(text)}</p>{button}</div></body></html>""",
                        headers={"Cache-Control": "no-store"})


@public_router.get("/p/{code}/stop", include_in_schema=False)
async def prospect_stop_page(code: str, db: AsyncSession = Depends(get_db)) -> HTMLResponse:
    """Une page avec un bouton (les antivirus qui ouvrent les liens ne désinscrivent personne par erreur)."""
    prospect = await _by_code(db, code)
    if prospect is None:
        return _page("Lien inconnu", "Ce lien n'est pas valide.")
    if prospect.status == "UNSUBSCRIBED":
        return _page("C'est fait", "Vous ne recevrez plus nos emails.")
    return _page("Ne plus recevoir nos emails", f"Pour {prospect.company} : confirmez et nous ne vous écrirons plus.", form=True)


@public_router.post("/p/{code}/stop", include_in_schema=False)
async def prospect_stop(code: str, db: AsyncSession = Depends(get_db)) -> HTMLResponse:
    """Désinscription (bouton de la page, ou « Se désabonner » de Gmail / Outlook : List-Unsubscribe-Post)."""
    from app.services import prospect_mailer

    prospect = await _by_code(db, code)
    if prospect is None:
        return _page("Lien inconnu", "Ce lien n'est pas valide.")
    await prospect_mailer.unsubscribe(db, prospect, "lien de désinscription")
    return _page("C'est fait", "Vous ne recevrez plus nos emails. Merci de nous avoir lus.")


# --- Super Admin ---------------------------------------------------------------------------------------------

class ProspectIn(BaseModel):
    company: str | None = Field(None, max_length=300)
    contact_name: str | None = Field(None, max_length=300)
    email: str | None = Field(None, max_length=300)
    phone: str | None = Field(None, max_length=40)
    city: str | None = Field(None, max_length=200)
    country: str | None = Field(None, max_length=2)
    sector: str | None = None
    source: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=4000)
    next_action_on: str | None = None
    owner_id: str | None = None


class ContactIn(BaseModel):
    channel: str
    note: str | None = Field(None, max_length=500)
    next_action_on: str | None = None


class StatusIn(BaseModel):
    status: str
    reason: str | None = Field(None, max_length=200)


class NoteIn(BaseModel):
    note: str = Field(..., min_length=1, max_length=500)


async def _me(db, admin: CurrentSuperAdmin) -> SuperAdminUser:
    me = await db.get(SuperAdminUser, admin.superadmin_user_id)
    if me is None or not me.active:
        raise HTTPException(status_code=401, detail="Non authentifié")
    return me


async def _owners(db) -> dict:
    return {a.id: a.full_name for a in (await db.execute(select(SuperAdminUser))).scalars().all()}


def _own(admin: CurrentSuperAdmin) -> UUID | None:
    """Lot 133 — ambassadeur : l'identifiant auquel limiter la prospection (ses propres prospects) ; sinon None."""
    from app.services import sa_roles

    return admin.superadmin_user_id if sa_roles.only_own_prospects(admin.roles) else None


async def _get(db, prospect_id: UUID, admin: CurrentSuperAdmin | None = None) -> Prospect:
    prospect = await db.get(Prospect, prospect_id)
    own = _own(admin) if admin is not None else None
    if prospect is None or (own is not None and prospect.owner_id != own):  # lot 133 : jamais le prospect d'un autre
        raise HTTPException(status_code=404, detail="Prospect introuvable")
    return prospect


VIEW = need_any("prospects.view", "prospects.own")  # lot 133
EDIT = need_any("prospects.edit", "prospects.own")


def _first(name: str | None) -> str | None:
    return (name or "").split()[0] if (name or "").strip() else None


def _view(p: Prospect, stage: str, owners: dict, today: date) -> dict:
    return {
        "id": str(p.id), "code": p.code, "company": p.company, "contact_name": p.contact_name, "email": p.email,
        "phone": f"+{p.phone}" if p.phone else None, "city": p.city, "country": p.country,
        "sector": p.sector, "sector_label": pros.SECTORS.get(p.sector, p.sector), "source": p.source,
        "invited_at": p.invited_at.isoformat() if p.invited_at else None, "invited_by": p.invited_by,  # lot 138
        "owner_id": str(p.owner_id) if p.owner_id else None, "owner": owners.get(p.owner_id),
        "status": p.status, "status_label": pros.STATUSES.get(p.status, p.status), "status_reason": p.status_reason,
        "stage": stage, "stage_label": dict(pros.STAGES)[stage], "stage_index": pros.STAGE_INDEX[stage],
        "follow_up": pros.to_follow_up(p, stage, today),
        "next_action_on": p.next_action_on.isoformat() if p.next_action_on else None,
        "last_contact_at": p.last_contact_at.isoformat() if p.last_contact_at else None,
        "click_count": p.click_count or 0, "notes": p.notes, "link": pros.link(p.code, p.sector),
        "email_step": p.email_step or 0, "opened": p.first_opened_at is not None, "replied": p.replied_at is not None,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "tenant_id": str(p.tenant_id) if p.tenant_id else None,
        "group": p.priority, "past_relation": bool(p.past_relation),  # lot 122
    }


async def _stages(db, prospects: list) -> dict:
    facts = await pros.tenant_facts(db, {p.tenant_id for p in prospects})
    return {p.id: pros.stage_of(p, facts) for p in prospects}


@router.get("")
async def list_prospects(
    view: str = Query(default="all", pattern="^(all|todo|replied|clicked|signed_up|lost)$"),
    q: str | None = Query(default=None, max_length=100),
    sector: str | None = None,
    owner: str | None = None,
    admin: CurrentSuperAdmin = Depends(VIEW),
    db: AsyncSession = Depends(get_db),
) -> dict:
    me = await _me(db, admin)
    stmt = select(Prospect).order_by(Prospect.created_at.desc())
    own = _own(admin)
    if own is not None:
        stmt, owner = stmt.where(Prospect.owner_id == own), None
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        from sqlalchemy import func

        stmt = stmt.where(or_(func.lower(Prospect.company).like(like), func.lower(Prospect.contact_name).like(like),
                              func.lower(Prospect.email).like(like), Prospect.phone.like(f"%{q.strip().lstrip('+')}%"),
                              func.lower(Prospect.city).like(like), func.lower(Prospect.source).like(like)))
    if sector in pros.SECTORS:
        stmt = stmt.where(Prospect.sector == sector)
    if owner:
        try:
            stmt = stmt.where(Prospect.owner_id == UUID(owner))
        except ValueError:
            raise HTTPException(status_code=422, detail="Super Admin inconnu") from None
    prospects = (await db.execute(stmt)).scalars().all()
    stages = await _stages(db, prospects)
    owners = await _owners(db) if own is None else {me.id: me.full_name or me.email}
    today = datetime.now(timezone.utc).date()
    rows = [_view(p, stages[p.id], owners, today) for p in prospects]
    counts = {"all": len(rows), "todo": sum(1 for r in rows if r["follow_up"]), "replied": sum(1 for r in rows if r["replied"]),
              "clicked": sum(1 for r in rows if r["stage_index"] >= pros.STAGE_INDEX["CLICKED"] and r["status"] == "ACTIVE"),
              "signed_up": sum(1 for r in rows if r["stage_index"] >= pros.STAGE_INDEX["SIGNED_UP"]),
              "lost": sum(1 for r in rows if r["status"] != "ACTIVE")}
    if view == "todo":
        rows = [r for r in rows if r["follow_up"]]
    elif view == "replied":
        rows = [r for r in rows if r["replied"]]
    elif view == "clicked":
        rows = [r for r in rows if r["stage_index"] >= pros.STAGE_INDEX["CLICKED"] and r["status"] == "ACTIVE"]
    elif view == "signed_up":
        rows = [r for r in rows if r["stage_index"] >= pros.STAGE_INDEX["SIGNED_UP"]]
    elif view == "lost":
        rows = [r for r in rows if r["status"] != "ACTIVE"]
    return {"prospects": rows[:500], "counts": counts,
            "owners": [{"id": str(k), "name": v} for k, v in owners.items()],
            "channels": [{"value": k, "label": v} for k, v in pros.CHANNELS.items()],
            "statuses": [{"value": k, "label": v} for k, v in pros.STATUSES.items()],
            "sectors": [{"value": k, "label": v} for k, v in pros.SECTORS.items()]}


@router.get("/funnel")
async def prospect_funnel(
    period: str = Query(default="all", pattern="^(30|90|all)$"),
    admin: CurrentSuperAdmin = Depends(VIEW),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Entonnoir des prospects ajoutés sur la période, puis par source, par secteur et par Super Admin."""
    me = await _me(db, admin)
    stmt = select(Prospect)
    own = _own(admin)
    if own is not None:
        stmt = stmt.where(Prospect.owner_id == own)
    if period != "all":
        stmt = stmt.where(Prospect.created_at >= datetime.now(timezone.utc) - timedelta(days=int(period)))
    prospects = (await db.execute(stmt)).scalars().all()
    stages = await _stages(db, prospects)
    owners = await _owners(db) if own is None else {me.id: me.full_name or me.email}
    return {
        "period": period, "total": len(prospects), "funnel": pros.funnel(prospects, stages),
        "by_source": pros.group_funnel(prospects, stages, lambda p: p.source),
        "by_sector": pros.group_funnel(prospects, stages, lambda p: pros.SECTORS.get(p.sector)),
        "by_owner": pros.group_funnel(prospects, stages, lambda p: owners.get(p.owner_id)),
        # Lot 69 — par pays (Côte d'Ivoire, Sénégal, Cameroun, France…)
        "by_country": pros.group_funnel(prospects, stages, lambda p: COUNTRY_NAMES.get(p.country, p.country)),
    }


async def _offer(db) -> str | None:
    """Lot 69 — la phrase de l'offre de lancement (et des places), seulement si les pré-inscriptions sont ouvertes."""
    from app.services import preregistration

    if not await preregistration.mode_on(db):
        return None
    return pros.offer_line(await preregistration.slots(db))


def _today_row(p: Prospect, text: str, sender: str | None, since=None, now=None) -> dict:
    return {"id": str(p.id), "company": p.company, "variant": pros.variant(p) if p.sector in pros.AUDIT_SECTORS else None, "contact_name": p.contact_name, "phone": f"+{p.phone}" if p.phone else None,
            "country": p.country, "country_label": COUNTRY_NAMES.get(p.country, p.country),
            "sector_label": pros.SECTORS.get(p.sector, p.sector), "source": p.source,
            "days": (now - since).days if since and now else None, "email_step": p.email_step or 0,
            "message": text, "whatsapp_url": pros.whatsapp_url(p, sender, text=text)}


@router.get("/today")
async def prospect_today(admin: CurrentSuperAdmin = Depends(VIEW), db: AsyncSession = Depends(get_db)) -> dict:
    """Lot 69 — la routine du jour : WhatsApp à envoyer, relances J7, appels J14."""
    from app.services import prospect_mailer

    me = await _me(db, admin)
    now = datetime.now(timezone.utc)
    row = await prospect_mailer.get_settings_row(db)
    own = _own(admin)
    from app.services import sector_access

    opened = await sector_access.open_sectors(db)  # lot 138 : remplace l'interrupteur « restaurants » du lot 130
    lists = await pros.today(db, now, row.whatsapp_daily_limit, open_sectors=opened, owner_id=own)
    settings = await sector_access.settings_row(db)
    restaurants = None if own is not None else {"enabled": "RESTAURANT" in opened, "open_sectors": sorted(opened),
                   "changed_at": settings.sectors_changed_at.isoformat() if settings.sectors_changed_at else None,
                   "changed_by": settings.sectors_changed_by, "ab": await pros.ab_stats(db)}  # lot 130 (pas pour un ambassadeur)
    await db.commit()
    offer, sender = await _offer(db), _first(me.full_name)
    return {"restaurants": restaurants,
        "limit": lists["limit"], "sent_today": lists["sent_today"], "left_today": lists["left_today"], "waiting": lists["waiting"],
        "to_send": [_today_row(p, pros.message(p, sender, offer), sender) for p in lists["to_send"]],
        "relances": [_today_row(p, pros.relance_message(p, offer), sender, since, now) for p, since in lists["relances"]],
        "calls": [_today_row(p, "", sender, since, now) | {"whatsapp_url": None} for p, since in lists["calls"]],
    }


class DailyLimitIn(BaseModel):
    limit: int = Field(..., ge=1, le=100)


@router.put("/today/limit")
async def prospect_today_limit(payload: DailyLimitIn, admin: CurrentSuperAdmin = Depends(need("prospects.edit")),
                               db: AsyncSession = Depends(get_db)) -> dict:
    from app.services import prospect_mailer

    await _me(db, admin)
    row = await prospect_mailer.get_settings_row(db)
    row.whatsapp_daily_limit = payload.limit
    await db.commit()
    return await prospect_today(admin, db)


class RestaurantsIn(BaseModel):
    enabled: bool


@router.put("/today/restaurants")
async def prospect_today_restaurants(payload: RestaurantsIn, admin: CurrentSuperAdmin = Depends(need("sectors.manage")),
                                     db: AsyncSession = Depends(get_db)) -> dict:
    """Lots 130 / 138 — ouvre (ou ferme) le secteur Restaurant : inscription ET prospection. Propriétaire seulement."""
    from app.services import sector_access

    me = await _me(db, admin)
    await sector_access.set_open(db, "RESTAURANT", payload.enabled, me.full_name or me.email)
    await db.commit()
    return await prospect_today(admin, db)


@router.post("", status_code=201)
async def create_prospect(payload: ProspectIn, admin: CurrentSuperAdmin = Depends(EDIT),
                          db: AsyncSession = Depends(get_db)) -> dict:
    me = await _me(db, admin)
    data = payload.model_dump(exclude_unset=True)
    try:
        fields = pros.clean_fields(data)
    except (pros.ProspectError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    duplicate = await pros.find_duplicate(db, fields.get("email"), fields.get("phone"))
    if duplicate is not None:  # lot 133 : un ambassadeur n'apprend rien d'un prospect qui n'est pas le sien
        raise HTTPException(status_code=409, detail="Ce contact est déjà suivi par AgenC'AI." if _own(admin) is not None
                            else f"Ce prospect existe déjà : {duplicate.company}")
    prospect = Prospect(code=await pros.new_code(db), owner_id=me.id, status="ACTIVE", **fields)
    db.add(prospect)
    await db.flush()
    pros.add_event(db, prospect, "ADDED", detail="Ajouté à la main", actor=me.full_name)
    await db.commit()
    return await prospect_detail(prospect.id, admin, db)


@router.get("/export.xlsx")
async def export_prospects(admin: CurrentSuperAdmin = Depends(need("prospects.edit")), db: AsyncSession = Depends(get_db)) -> Response:
    await _me(db, admin)
    prospects = (await db.execute(select(Prospect).order_by(Prospect.created_at))).scalars().all()
    stages = await _stages(db, prospects)
    owners = await _owners(db)
    header = ["Entreprise", "Contact", "Email", "Téléphone", "Ville", "Pays", "Secteur", "Source", "Suivi par", "Étape",
              "Statut", "Clics", "Dernier contact", "Ajouté le", "Lien personnel", "Note"]
    rows = [[p.company, p.contact_name or "", p.email or "", f"+{p.phone}" if p.phone else "", p.city or "", p.country,
             pros.SECTORS.get(p.sector, p.sector), p.source or "", owners.get(p.owner_id) or "", dict(pros.STAGES)[stages[p.id]],
             pros.STATUSES.get(p.status, p.status), p.click_count or 0,
             p.last_contact_at.strftime("%d/%m/%Y") if p.last_contact_at else "",
             p.created_at.strftime("%d/%m/%Y") if p.created_at else "", pros.link(p.code, p.sector), p.notes or ""] for p in prospects]
    from app.services.audit import log_audit_event

    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action="PROSPECTS_EXPORTED",
                          details={"rows": len(rows)})  # lot 119 : les exports sont notés au journal
    await db.commit()
    return Response(to_xlsx("Prospects", header, rows), media_type=XLSX_MEDIA,
                    headers={"Content-Disposition": 'attachment; filename="prospects.xlsx"'})


@router.post("/import/preview")
async def import_preview(file: UploadFile, sheet: str | None = Form(None),
                         admin: CurrentSuperAdmin = Depends(need("prospects.edit")), db: AsyncSession = Depends(get_db)) -> dict:
    await _me(db, admin)
    raw = await file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux (5 Mo au plus)")
    try:
        return pros.preview(raw, file.filename or "", sheet or None)
    except pros.ProspectError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/import")
async def import_prospects(
    file: UploadFile,
    mapping: str = Form(...),
    sheet: str | None = Form(None),
    country: str = Form("CI"),
    sector: str = Form("ONLINE_STORE"),
    source: str | None = Form(None),
    admin: CurrentSuperAdmin = Depends(need("prospects.edit")),
    db: AsyncSession = Depends(get_db),
) -> dict:
    me = await _me(db, admin)
    raw = await file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux (5 Mo au plus)")
    try:
        chosen = json.loads(mapping)
    except ValueError:
        raise HTTPException(status_code=422, detail="Correspondance des colonnes illisible") from None
    try:
        return await pros.import_rows(db, raw, file.filename or "", sheet or None, chosen,
                                      {"country": country, "sector": sector, "source": source}, me.id, me.full_name)
    except pros.ProspectError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/{prospect_id}")
async def prospect_detail(prospect_id: UUID, admin: CurrentSuperAdmin = Depends(VIEW),
                          db: AsyncSession = Depends(get_db)) -> dict:
    me = await _me(db, admin)
    prospect = await _get(db, prospect_id, admin)
    stages = await _stages(db, [prospect])
    owners = await _owners(db) if _own(admin) is None else {me.id: me.full_name or me.email}
    data = _view(prospect, stages[prospect.id], owners, datetime.now(timezone.utc).date())
    events = (await db.execute(select(ProspectEvent).where(ProspectEvent.prospect_id == prospect.id)
                               .order_by(ProspectEvent.at.desc()))).scalars().all()
    data["events"] = [{"kind": ev.kind, "label": pros.EVENT_LABELS.get(ev.kind, ev.kind),
                       "channel": pros.CHANNELS.get(ev.channel) if ev.channel else None, "detail": ev.detail,
                       "actor": ev.actor, "at": ev.at.isoformat() if ev.at else None} for ev in events]
    offer = await _offer(db)  # lot 69 : l'offre et les places restantes dans le message prêt
    data["message"] = pros.message(prospect, _first(me.full_name), offer)
    data["visual_url"] = pros.visual_url(prospect.sector)  # lot 63 : à joindre au message WhatsApp
    from app.services import sector_access

    data["sector_open"] = prospect.sector in await sector_access.open_sectors(db)  # lot 138
    data["whatsapp_url"] = pros.whatsapp_url(prospect, _first(me.full_name), offer) if prospect.status == "ACTIVE" else None
    from app.services.audit import log_audit_event

    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action="PROSPECT_VIEWED",
                          details={"prospect": prospect.company})  # lot 119 : les consultations sont notées au journal
    await db.commit()
    return data


@router.put("/{prospect_id}")
async def update_prospect(prospect_id: UUID, payload: ProspectIn, admin: CurrentSuperAdmin = Depends(EDIT),
                          db: AsyncSession = Depends(get_db)) -> dict:
    await _me(db, admin)
    prospect = await _get(db, prospect_id, admin)
    data = payload.model_dump(exclude_unset=True)
    owner = data.pop("owner_id", None) if "owner_id" in data else ...
    if _own(admin) is not None:
        owner = ...  # lot 133 : un ambassadeur ne change pas le propriétaire
    try:
        fields = pros.clean_fields(data, current=prospect)
    except (pros.ProspectError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    duplicate = await pros.find_duplicate(db, fields.get("email"), fields.get("phone"), exclude=prospect.id)
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="Ce contact est déjà suivi par AgenC'AI." if _own(admin) is not None
                            else f"Ce prospect existe déjà : {duplicate.company}")
    for key, value in fields.items():
        setattr(prospect, key, value)
    if owner is not ...:
        try:
            known = await db.get(SuperAdminUser, UUID(owner)) if owner else None
        except ValueError:
            known = None
        if owner and known is None:
            raise HTTPException(status_code=422, detail="Super Admin inconnu")
        prospect.owner_id = UUID(owner) if owner else None
    await db.commit()
    return await prospect_detail(prospect.id, admin, db)


@router.post("/{prospect_id}/contact")
async def log_contact(prospect_id: UUID, payload: ContactIn, admin: CurrentSuperAdmin = Depends(EDIT),
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Un contact fait à la main (appel, WhatsApp depuis son téléphone, visite…) ; jamais pour un prospect perdu."""
    me = await _me(db, admin)
    prospect = await _get(db, prospect_id, admin)
    if payload.channel not in pros.CHANNELS:
        raise HTTPException(status_code=422, detail="Canal inconnu")
    if prospect.status in ("UNSUBSCRIBED", "INVALID"):
        raise HTTPException(status_code=409, detail="Ce prospect ne doit plus être contacté")
    moment = datetime.now(timezone.utc)
    prospect.contacted_at = prospect.contacted_at or moment
    prospect.last_contact_at = moment
    try:
        prospect.next_action_on = date.fromisoformat(payload.next_action_on) if payload.next_action_on else None
    except ValueError:
        raise HTTPException(status_code=422, detail="Date de relance invalide") from None
    pros.add_event(db, prospect, "CONTACT", detail=(payload.note or "").strip() or None, channel=payload.channel,
                   actor=me.full_name, at=moment)
    await db.commit()
    return await prospect_detail(prospect.id, admin, db)


@router.post("/{prospect_id}/status")
async def change_status(prospect_id: UUID, payload: StatusIn, admin: CurrentSuperAdmin = Depends(EDIT),
                        db: AsyncSession = Depends(get_db)) -> dict:
    me = await _me(db, admin)
    prospect = await _get(db, prospect_id, admin)
    if payload.status not in pros.STATUSES:
        raise HTTPException(status_code=422, detail="Statut inconnu")
    prospect.status = payload.status
    prospect.status_reason = (payload.reason or "").strip() or None
    if payload.status != "ACTIVE":
        prospect.next_action_on = None
    if payload.status == "UNSUBSCRIBED":
        await pros.oppose(db, prospect, "UNSUBSCRIBED")  # lot 122 : « STOP » sur WhatsApp vaut pour l'e-mail aussi
    label = pros.STATUSES[payload.status] + (f" — {prospect.status_reason}" if prospect.status_reason else "")
    pros.add_event(db, prospect, "STATUS", detail=label, actor=me.full_name)
    await db.commit()
    return await prospect_detail(prospect.id, admin, db)


@router.post("/{prospect_id}/note")
async def add_note(prospect_id: UUID, payload: NoteIn, admin: CurrentSuperAdmin = Depends(EDIT),
                   db: AsyncSession = Depends(get_db)) -> dict:
    me = await _me(db, admin)
    prospect = await _get(db, prospect_id, admin)
    pros.add_event(db, prospect, "NOTE", detail=payload.note.strip(), actor=me.full_name)
    await db.commit()
    return await prospect_detail(prospect.id, admin, db)


@router.delete("/{prospect_id}", status_code=204)
async def delete_prospect(prospect_id: UUID, admin: CurrentSuperAdmin = Depends(need("prospects.edit")),
                          db: AsyncSession = Depends(get_db)) -> Response:
    """Effacement à la demande du prospect (ses données et son historique)."""
    await _me(db, admin)
    prospect = await _get(db, prospect_id)
    from sqlalchemy import delete

    await db.execute(delete(ProspectEvent).where(ProspectEvent.prospect_id == prospect.id))
    await db.delete(prospect)
    await db.commit()
    return Response(status_code=204)
