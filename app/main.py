from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.analytics.routes import router as analytics_router
from app.api.auth.routes import router as auth_router
from app.api.catalog.categories import router as categories_router
from app.api.catalog.complements import router as complements_router
from app.api.catalog.import_ import router as catalog_import_router
from app.api.catalog.products import router as products_router
from app.api.contact_points.routes import router as contact_points_router
from app.api.conversations.routes import router as conversations_router
from app.api.customers.routes import router as customers_router
from app.api.demo.routes import router as demo_router
from app.api.campaigns.routes import router as campaigns_router
from app.api.integrations.meta_catalog import router as meta_catalog_router
from app.api.integrations.shopify import router as shopify_router
from app.api.knowledge.routes import router as knowledge_router
from app.api.qrcodes.routes import router as qrcodes_router
from app.api.qrcodes.tables import router as table_qrcodes_router  # lot 108
from app.api.superadmin.routes import router as superadmin_router
from app.api.messages.routes import router as messages_router
from app.api.notifications.routes import router as notifications_router
from app.api.orders.routes import router as orders_router
from app.api.tenants.routes import router as tenants_router
from app.api.unsubscribe.routes import router as unsubscribe_router
from app.api.appointments.routes import router as appointments_router
from app.api.quotes.routes import router as quotes_router  # lot 53
from app.api.property_alerts.routes import router as property_alerts_router  # lot 80
from app.api.pige.routes import router as pige_router  # lot 81
from app.api.leads.routes import router as leads_router  # lot 83
from app.api.contracts.routes import router as contracts_router  # lot 55
from app.api.complaints.routes import router as complaints_router  # lot 57
from app.api.dossier.routes import router as dossier_router  # lot 58
from app.api.customer_import.routes import router as customer_import_router  # lot 59
from app.api.kit.routes import router as kit_router  # lot 59
from app.api.reports.routes import router as reports_router  # lot 60
from app.api.prospects.routes import public_router as prospect_link_router, router as prospects_router  # lot 61
from app.api.prospects.campaigns import router as prospect_campaigns_router  # lot 62
from app.api.preregistration.routes import admin_router as prereg_admin_router  # lot 65
from app.api.superadmin.overview import router as superadmin_overview_router  # lot 66
from app.api.monitoring.routes import public_router as monitoring_public_router, router as monitoring_router  # lot 67
from app.api.superadmin.wa_templates import router as superadmin_wa_templates_router  # lot 68
from app.api.superadmin.wa_flows import router as superadmin_wa_flows_router  # lot 114
from app.api.superadmin.team import router as superadmin_team_router  # lot 119
from app.api.superadmin.sectors import router as superadmin_sectors_router  # lot 138
from app.api.superadmin.console import router as superadmin_console_router  # lot 120
from app.api.calls import router as calls_router  # lot 116
from app.api.pay.routes import router as pay_router  # lot 68
from app.api.superadmin.plans import router as superadmin_plans_router, tenant_router as plan_usage_router  # lot 69
from app.api.naomy.routes import naomy_error_response, router as naomy_router  # lot 89
from app.api.team import router as team_router  # lot 121
from app.api.simple.routes import router as simple_router  # lot 90
from app.services.naomy_bridge import NaomyError  # lot 89
from app.api.preregistration.routes import public_router as prereg_public_router, router as prereg_router  # lot 65
from app.api.webhooks.whatsapp import router as whatsapp_webhook_router
from app.api.whatsapp.routes import router as whatsapp_router
from app.api.email_confirm import router as email_confirm_router  # lot 134
from app.api.formations import router as formations_router  # lot 139
from app.api.immo100 import router as immo100_router  # lot 140
from app.api.superadmin.immo100 import router as superadmin_immo100_router  # lot 140
from app.api.superadmin.immo100_calls import router as superadmin_immo100_calls_router  # lot 163
from app.api.superadmin.immo100_tests import router as superadmin_immo100_tests_router  # lot 179
from app.api.voice import admin as voice_admin_router, router as voice_router, space as voice_space_router  # lot 170
from app.api.channels import router as channels_router  # lot 171
from app.api.site import router as site_router, space as site_space_router  # lot 174
from app.api.immo100_space import router as immo100_space_router  # lot 141
from app.api.espace import events_router as espace_events_router  # lot 153
from app.api.espace import router as espace_router  # lot 152
from app.api.superadmin.immo100_journal import router as superadmin_journal_router  # lot 142
from app.api.assistant import router as assistant_router  # lot 146
from app.core.config import get_settings
from app.core.security_headers import SecurityHeadersMiddleware

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Plateforme SaaS multi-tenant — agent vendeur IA connecté à WhatsApp",
    # Lot 70 — la carte de l'API (/docs, /redoc, /openapi.json) n'est publiée qu'en développement (DEBUG=true).
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
)

app.add_middleware(SecurityHeadersMiddleware)


class HeadAsGetMiddleware:
    """Lot 147 — pages publiques d'Immo100 : une requête HEAD (vérificateurs de liens, aperçus) reçoit les en-têtes de la
    page (même code, même type) sans le corps, au lieu d'un 404. Seulement sous /immo100/."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "HEAD" or not scope["path"].startswith("/immo100/"):
            await self.inner(scope, receive, send)
            return

        async def headers_only(message):
            if message["type"] == "http.response.body":
                if not message.get("more_body"):
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
                return
            await send(message)

        # Une requête HEAD n'est jamais un vrai visiteur : elle passe pour un robot (ni vue, ni scan de QR comptés).
        headers = [(k, v) for k, v in scope.get("headers", []) if k != b"user-agent"] + [(b"user-agent", b"head-check-bot")]
        await self.inner({**scope, "method": "GET", "headers": headers}, receive, headers_only)


app.add_middleware(HeadAsGetMiddleware)

# Lot 67 — monitoring technique : le journal de l'application et les erreurs 500 remontent au Super Admin.
from app.services import monitoring as _monitoring  # noqa: E402

_monitoring.install()


app.add_exception_handler(NaomyError, naomy_error_response)  # lot 89 : erreurs au format du contrat Naomy


@app.exception_handler(Exception)
async def _unhandled_error(request: Request, exc: Exception):
    _monitoring.capture_api_exception(request, exc)
    return JSONResponse(status_code=500, content={"detail": "Erreur interne. L'équipe technique est prévenue."})


app.include_router(auth_router)
app.include_router(tenants_router)
app.include_router(whatsapp_webhook_router)
app.include_router(whatsapp_router)
app.include_router(messages_router)
app.include_router(products_router)
app.include_router(categories_router)
app.include_router(complements_router)
app.include_router(catalog_import_router)
app.include_router(orders_router)
app.include_router(conversations_router)
app.include_router(customer_import_router)  # lot 59 : avant les clients (« /export.xlsx » n'est pas un identifiant)
app.include_router(customers_router)
app.include_router(analytics_router)
app.include_router(notifications_router)
app.include_router(shopify_router)
app.include_router(meta_catalog_router)
app.include_router(knowledge_router)
app.include_router(demo_router)
app.include_router(campaigns_router)
app.include_router(qrcodes_router)
app.include_router(table_qrcodes_router)
app.include_router(contact_points_router)
app.include_router(superadmin_router)
app.include_router(unsubscribe_router)
app.include_router(appointments_router)
app.include_router(quotes_router)
app.include_router(property_alerts_router)
app.include_router(pige_router)
app.include_router(leads_router)
app.include_router(contracts_router)
app.include_router(complaints_router)
app.include_router(dossier_router)
app.include_router(kit_router)
app.include_router(reports_router)
app.include_router(prospects_router)
app.include_router(prospect_campaigns_router)
app.include_router(prospect_link_router)
app.include_router(prereg_public_router)
app.include_router(prereg_router)
app.include_router(prereg_admin_router)
app.include_router(superadmin_overview_router)
app.include_router(superadmin_sectors_router)  # lot 138
app.include_router(monitoring_public_router)
app.include_router(monitoring_router)
app.include_router(superadmin_wa_templates_router)
app.include_router(superadmin_wa_flows_router)
app.include_router(superadmin_console_router)  # lot 120
app.include_router(superadmin_team_router)  # lot 119 : avant les routes à paramètres des autres routeurs
app.include_router(calls_router)
app.include_router(pay_router)
app.include_router(superadmin_plans_router)
app.include_router(plan_usage_router)
app.include_router(naomy_router)  # lot 89
app.include_router(team_router)  # lot 121
app.include_router(simple_router)  # lot 90
app.include_router(email_confirm_router)  # lot 134
app.include_router(formations_router)  # lot 139
app.include_router(immo100_router)  # lot 140
app.include_router(superadmin_immo100_router)  # lot 140
app.include_router(superadmin_immo100_calls_router)  # lot 163
app.include_router(superadmin_immo100_tests_router)  # lot 179
app.include_router(voice_router)  # lot 170 : Bob au téléphone (CallBoxAI)
app.include_router(voice_space_router)
app.include_router(voice_admin_router)
app.include_router(channels_router)  # lot 171 : canaux de Bob
app.include_router(site_router)  # lot 174 : Bob sur le site de l'agence
app.include_router(site_space_router)
app.include_router(immo100_space_router)  # lot 141
app.include_router(espace_router)  # lot 152
app.include_router(espace_events_router)  # lot 153
app.include_router(superadmin_journal_router)  # lot 142
app.include_router(assistant_router)  # lot 146


@app.on_event("startup")
async def _start_watchdog() -> None:
    """Lot 143 — le veilleur tourne dans l'API : il prévient même quand le worker est arrêté."""
    import asyncio

    from app.services import watchdog

    if get_settings().watchdog_enabled:
        app.state.watchdog_task = asyncio.create_task(watchdog.loop())
        app.state.brand_task = asyncio.create_task(_brand_refresh_once())  # lot 148


async def _brand_refresh_once() -> None:
    """Lot 148 — au démarrage : adresses des agences habillées Immo100 (puis toutes les 15 min par le worker)."""
    from app.core.database import AsyncSessionLocal
    from app.services import brand

    try:
        async with AsyncSessionLocal() as db:
            await brand.refresh(db)
    except Exception:  # noqa: BLE001 — jamais bloquant au démarrage
        pass

class FreshPages(StaticFiles):
    """
    Lot 78 C — pages (HTML), service worker et manifeste toujours revalidés auprès du serveur (« no-cache » + ETag :
    une réponse 304 sans contenu quand rien n'a changé). Sans cela, le navigateur garde parfois l'ancienne page
    quelques heures après une mise à jour, et l'ancien code ne comprend plus les nouvelles réponses de l'API.
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        media = response.headers.get("content-type", "")
        if media.startswith("text/html") or path.endswith(("sw.js", ".webmanifest")):
            response.headers["Cache-Control"] = "no-cache"
        return response


_static_dir = Path(__file__).parent / "static" / "dashboard"
if _static_dir.exists():
    app.mount("/dashboard", FreshPages(directory=str(_static_dir), html=True), name="dashboard")

_legal_dir = Path(__file__).parent / "static" / "legal"
if _legal_dir.exists():
    app.mount("/legal", FreshPages(directory=str(_legal_dir), html=True), name="legal")

# Lot 127 — page d'accueil d'AgenC'AI (racine de agenc-ai.com, servie par nginx depuis /bob/agencai/).
_agencai_dir = Path(__file__).parent / "static" / "agencai"
if _agencai_dir.exists():
    app.mount("/agencai", FreshPages(directory=str(_agencai_dir), html=True), name="agencai")

# Lot 129 b — pages « une seule page » ouvertes depuis le menu de Bob sur WhatsApp (carte, horaires, affiches).
_mobile_dir = Path(__file__).parent / "static" / "m"
if _mobile_dir.exists():
    app.mount("/m", FreshPages(directory=str(_mobile_dir), html=True), name="mobile-pages")

_demo_dir = Path(__file__).parent / "static" / "instant-demo"
if _demo_dir.exists():
    app.mount("/demo", FreshPages(directory=str(_demo_dir), html=True), name="instant-demo")

_superadmin_dir = Path(__file__).parent / "static" / "superadmin"
if _superadmin_dir.exists():
    app.mount("/superadmin", FreshPages(directory=str(_superadmin_dir), html=True), name="superadmin")

# Lot 63 — visuels de prospection par secteur (aperçu du lien /p/CODE, bannière des emails).
_visuals_dir = Path(__file__).parent / "static" / "visuels"
if _visuals_dir.exists():
    app.mount("/visuels", StaticFiles(directory=str(_visuals_dir)), name="visuels")

# Lot 108 b — polices des affiches (licence OFL), pour l'image « Plat du jour » dessinée dans le tableau de bord.
_fonts_dir = Path(__file__).parent / "static" / "fonts"
if _fonts_dir.exists():
    app.mount("/fonts", StaticFiles(directory=str(_fonts_dir)), name="fonts")

_uploads_dir = Path(__file__).parent / "static" / "uploads"
_uploads_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(_uploads_dir)), name="uploads")


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


# Montée en tout dernier : un mount à "/" intercepterait sinon toutes les routes
# déclarées après lui (API, /dashboard, /demo, /legal, /health).
_landing_dir = Path(__file__).parent / "static" / "landing"
if _landing_dir.exists():
    app.mount("/", FreshPages(directory=str(_landing_dir), html=True), name="landing")
