"""
Lot 174 — « Bob sur votre site » : la fenêtre de discussion publique et ses réglages dans l'espace agence.

Public (sans connexion, seulement depuis les sites autorisés de l'agence) :
- GET  /api/v1/site/bob.js                 : le script à coller sur le site ;
- GET  /api/v1/site/{key}/config           : nom, couleur, position, accueil, lien WhatsApp ;
- POST /api/v1/site/{key}/messages         : un message du visiteur → la réponse de Bob ;
- GET  /api/v1/site/{key}/messages         : les nouveaux messages (réponse d'un conseiller) ;
- POST /api/v1/site/{key}/contact          : prénom + téléphone ou e-mail, avec la case d'accord.
Espace agence : GET/PUT /api/v1/tenants/me/site-widget, POST …/send (le code par e-mail).
"""
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.dependency import get_llm_client
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import RateLimiter
from app.core.rate_limit_dependency import get_rate_limiter
from app.core.security import CurrentUser, get_current_user, require_role
from app.models.tenant import Tenant
from app.services import channels, site_chat

router = APIRouter(prefix="/api/v1/site", tags=["site"])
space = APIRouter(prefix="/api/v1/tenants/me/site-widget", tags=["tenants"])
_SCRIPT = Path(__file__).resolve().parents[1] / "static" / "site" / "bob.js"


def _cors(origin: str | None) -> dict:
    headers = {"Vary": "Origin", "Cache-Control": "no-store"}
    if origin:
        headers.update({"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                        "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Max-Age": "600"})
    return headers


def _refuse(status: int, message: str, origin: str | None = None) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status, headers=_cors(origin))


def _origin(request: Request) -> str | None:
    """Lot 174 b — le navigateur n'envoie pas « Origin » pour un GET de la même adresse (essai depuis l'espace
    agence) : on lit alors la page d'où vient la requête (Referer), réduite à son adresse."""
    origin = request.headers.get("origin")
    if origin:
        return origin
    from urllib.parse import urlparse

    ref = urlparse(request.headers.get("referer") or "")
    return f"{ref.scheme}://{ref.netloc}" if ref.scheme in ("http", "https") and ref.netloc else None


async def _open(db, key: str, request: Request):
    """(widget, tenant, origin) pour une requête venue d'un site autorisé ; sinon une réponse de refus."""
    origin = _origin(request)
    widget, tenant = await site_chat.live_widget(db, key)
    if widget is None:
        return None, None, None, _refuse(404, "Fenêtre inconnue.")
    if not site_chat.allowed(widget, origin):
        return None, None, None, _refuse(403, "Ce site n'est pas autorisé par l'agence.")
    if tenant is None:
        return None, None, None, _refuse(503, "La fenêtre de discussion est coupée pour le moment.", origin)
    return widget, tenant, origin, None


@router.get("/bob.js")
async def script():
    return FileResponse(_SCRIPT, media_type="application/javascript; charset=utf-8",
                        headers={"Cache-Control": "public, max-age=3600", "Access-Control-Allow-Origin": "*"})


@router.options("/{key}/{rest:path}")
async def preflight(key: str, rest: str, request: Request, db: AsyncSession = Depends(get_db)):
    origin = _origin(request)
    widget, _ = await site_chat.live_widget(db, key)
    if widget is None or not site_chat.allowed(widget, origin):
        return Response(status_code=403)
    return Response(status_code=204, headers=_cors(origin))


async def _whatsapp_link(db, tenant) -> str | None:
    from app.models.whatsapp_account import WhatsAppAccount

    if not channels.enabled(tenant, "WHATSAPP"):
        return None
    account = (await db.execute(select(WhatsAppAccount).where(WhatsAppAccount.tenant_id == tenant.id))).scalar_one_or_none()
    digits = "".join(ch for ch in (getattr(account, "display_phone_number", "") or "") if ch.isdigit())
    return f"https://wa.me/{digits}" if digits else None


def _privacy_url(tenant=None) -> str:
    """Lot 178 : agence d'Immo100 → confidentialité d'Immo100 ; sinon celle d'AgenC'AI."""
    from urllib.parse import urlparse

    from app.services import brand, immo100

    if brand.of(tenant) == brand.IMMO100:
        return immo100.url("confidentialite/")
    base = urlparse(get_settings().public_base_url)
    return f"{base.scheme}://{base.netloc}/legal/privacy.html#site"


def _powered(tenant) -> str:
    from app.services import brand

    return brand.POWERED if brand.of(tenant) == brand.IMMO100 else "Assistant propulsé par Bob · AgenC'AI"


@router.get("/{key}/config")
async def config(key: str, request: Request, db: AsyncSession = Depends(get_db)):
    widget, tenant, origin, refused = await _open(db, key, request)
    if refused:
        return refused
    await site_chat.mark_seen(db, widget, origin)
    await db.commit()
    return JSONResponse({"name": tenant.name, "title": "Bob · l'assistant IA", "subtitle": f"de {tenant.name} · un conseiller "
                         "prend le relais", "greeting": site_chat.greeting(tenant), "color": widget.color,
                         "position": widget.position, "whatsapp": await _whatsapp_link(db, tenant),
                         "privacy": _privacy_url(tenant), "powered": _powered(tenant)},
                        headers=_cors(origin))


class MessageIn(BaseModel):
    visitor: str = Field(..., min_length=16, max_length=32)
    text: str = Field(..., min_length=1, max_length=site_chat.MAX_CHARS)
    source: str | None = Field(None, max_length=12)  # lot 175 : « immo100 » depuis la fiche Immo100


@router.post("/{key}/messages")
async def post_message(key: str, payload: MessageIn, request: Request, background_tasks: BackgroundTasks,
                       db: AsyncSession = Depends(get_db), limiter: RateLimiter = Depends(get_rate_limiter),
                       llm_client=Depends(get_llm_client)):
    widget, tenant, origin, refused = await _open(db, key, request)
    if refused:
        return refused
    text = payload.text.strip()
    if not text:
        return _refuse(422, "Le message est vide.", origin)
    ip = (request.headers.get("x-real-ip") or (request.client.host if request.client else "") or "?")[:64]
    if not await limiter.is_allowed(f"site:{key}:{payload.visitor}", site_chat.PER_VISITOR_HOUR, 3600) \
            or not await limiter.is_allowed(f"site-ip:{ip}", site_chat.PER_IP_HOUR, 3600):
        return JSONResponse({"replies": [{"type": "text", "text": site_chat.LIMIT_TEXT}], "form": None,
                             "waiting_human": False}, headers=_cors(origin))
    from_immo100 = payload.source == "immo100" and site_chat.host_of(origin) in ("immo100.fr", "www.immo100.fr")
    customer = await site_chat.visitor_customer(db, tenant, payload.visitor, from_immo100=from_immo100)
    if customer is None:
        return _refuse(422, "Visiteur inconnu.", origin)
    conversation = await site_chat.conversation_for(db, tenant, customer, from_immo100=from_immo100)
    await site_chat.mark_seen(db, widget, origin)
    out = await site_chat.handle(db, tenant, customer, conversation, text, llm_client)
    from app.services.email_service import send_email

    for email in out.pop("emails"):
        background_tasks.add_task(send_email, **email)
    if out["waiting_human"] and not out["replies"]:
        out["replies"].append({"type": "text", "text": site_chat.WAITING_TEXT})
    out["last_id"] = await site_chat.last_id(db, conversation)  # repère pour les messages suivants (conseiller)
    return JSONResponse(out, headers=_cors(origin))


@router.get("/{key}/messages")
async def get_messages(key: str, request: Request, visitor: str = Query(..., min_length=16, max_length=32),
                       after: str | None = Query(None, max_length=40), db: AsyncSession = Depends(get_db)):
    widget, tenant, origin, refused = await _open(db, key, request)
    if refused:
        return refused
    customer = await site_chat.visitor_customer(db, tenant, visitor, create=False)
    conversation = await site_chat.conversation_for(db, tenant, customer, create=False) if customer else None
    if conversation is None:
        return JSONResponse({"messages": [], "waiting_human": False}, headers=_cors(origin))
    return JSONResponse({"messages": await site_chat.messages_after(db, conversation, after),
                         "waiting_human": conversation.status.value == "WAITING_HUMAN",
                         "last_id": await site_chat.last_id(db, conversation)}, headers=_cors(origin))


class ContactIn(BaseModel):
    visitor: str = Field(..., min_length=16, max_length=32)
    first_name: str = Field("", max_length=60)
    contact: str = Field("", max_length=120)
    consent: bool = False


@router.post("/{key}/contact")
async def post_contact(key: str, payload: ContactIn, request: Request, db: AsyncSession = Depends(get_db),
                       limiter: RateLimiter = Depends(get_rate_limiter)):
    widget, tenant, origin, refused = await _open(db, key, request)
    if refused:
        return refused
    if not await limiter.is_allowed(f"site-contact:{key}:{payload.visitor}", 5, 3600):
        return _refuse(429, "Trop d'essais : réessayez dans un moment.", origin)
    customer = await site_chat.visitor_customer(db, tenant, payload.visitor, create=False)
    if customer is None:
        return _refuse(404, "Écrivez d'abord un message à Bob.", origin)
    try:
        await site_chat.save_contact(db, tenant, customer, first_name=payload.first_name, contact=payload.contact,
                                     consent=payload.consent)
    except ValueError as exc:
        return _refuse(422, str(exc), origin)
    return JSONResponse({"ok": True}, headers=_cors(origin))


# ------------------------------------------------------------------------------------------------ espace agence
def _snippet(widget, tenant=None) -> str:
    """Lot 178 : une agence d'Immo100 colle un script servi par immo100.fr/espace, jamais par agenc-ai.com."""
    from app.services import brand

    base = brand.espace_base() if brand.of(tenant) == brand.IMMO100 else get_settings().public_base_url.rstrip("/")
    return f'<script src="{base}/api/v1/site/bob.js" data-agence="{widget.key}" defer></script>'


async def _settings(db, tenant) -> dict:
    widget = await site_chat.ensure_widget(db, tenant)
    await db.commit()
    return {"key": widget.key, "snippet": _snippet(widget, tenant), "color": widget.color, "position": widget.position,
            "origins": widget.origins or [], "seen_at": widget.seen_at.isoformat() if widget.seen_at else None,
            "seen_host": widget.seen_host, "enabled": channels.enabled(tenant, "SITE"),
            "included": "SITE" in channels.included(tenant)}


@space.get("")
async def my_widget(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    return await _settings(db, await db.get(Tenant, user.tenant_id))


class WidgetIn(BaseModel):
    color: str = Field("#0A4F45", max_length=7)
    position: str = Field("RIGHT", max_length=5)
    origins: list[str] = Field(default_factory=list, max_length=10)


@space.put("", dependencies=[Depends(require_role("ADMIN"))])
async def save_widget(payload: WidgetIn, user: CurrentUser = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await db.get(Tenant, user.tenant_id)
    if "SITE" not in channels.included(tenant):
        raise HTTPException(403, detail="Bob sur votre site n'est pas compris dans votre abonnement.")
    if not site_chat.COLOR_RE.match(payload.color or ""):
        raise HTTPException(422, detail="Couleur invalide : utilisez le format #RRVVBB.")
    if payload.position not in ("RIGHT", "LEFT"):
        raise HTTPException(422, detail="Position invalide.")
    origins = site_chat.clean_origins(payload.origins)
    if payload.origins and not origins:
        raise HTTPException(422, detail="Adresse de site invalide : par exemple lumiere-immo.fr.")
    widget = await site_chat.ensure_widget(db, tenant)
    widget.color, widget.position, widget.origins = payload.color.upper(), payload.position, origins
    await db.commit()
    return await _settings(db, tenant)


class SendIn(BaseModel):
    email: str = Field(..., max_length=255)


@space.post("/send", dependencies=[Depends(require_role("ADMIN"))])
async def send_snippet(payload: SendIn, user: CurrentUser = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> dict:
    """Le code à coller, envoyé à la personne qui s'occupe du site de l'agence."""
    from app.services.contact_capture import valid_email
    from app.services.email_service import send_email

    to = valid_email(payload.email)
    if not to:
        raise HTTPException(422, detail="Adresse e-mail invalide.")
    tenant = await db.get(Tenant, user.tenant_id)
    widget = await site_chat.ensure_widget(db, tenant)
    await db.commit()
    hosts = ", ".join(widget.origins or []) or "(à indiquer dans l'espace de l'agence avant l'installation)"
    from app.services import brand

    house = brand.house_of(tenant)  # lot 178
    body = (f"Bonjour,\n\n{tenant.name} vous demande d'installer Bob, son assistant IA, sur son site.\n\n"
            f"Collez cette ligne juste avant </body>, sur toutes les pages du site :\n\n{_snippet(widget, tenant)}\n\n"
            f"La fenêtre ne s'ouvre que sur les sites autorisés par l'agence : {hosts}.\n"
            f"Elle ne dépose aucun cookie et ne charge rien d'autre que ce script.\n\n"
            + ("L'équipe Immo100" if house else "L'équipe AgenC'AI"))
    if not send_email(to=to, subject=f"Installer Bob sur le site de {tenant.name}", body=body, house=house):
        raise HTTPException(503, detail="E-mail non envoyé : réessayez dans un instant.")
    return {"ok": True, "message": f"Code envoyé à {to}."}
