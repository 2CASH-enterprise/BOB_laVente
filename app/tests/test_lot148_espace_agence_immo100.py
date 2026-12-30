"""
Lot 148 (22/12, validé par Thérèse) — Espace agence Immo100 : toutes les agences immobilières françaises de Bob voient
Bob aux couleurs d'Immo100 (immo100.fr/espace), e-mails à l'agence signés Immo100, mention discrète « Assistant
propulsé par Bob · AgenC'AI », inscription directe d'une agence française refusée (on entre par « C'est mon agence »).
"""
import email
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.immo100 import DirectoryAgency, DirectoryRequest
from app.models.tenant import Tenant, TenantPlan
from app.models.user import Role, User
from app.services import brand, email_service, immo100_kit as kit

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
NOW = datetime.now(timezone.utc)


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")
    monkeypatch.setattr(get_settings(), "public_base_url", "https://agenc-ai.com/bob")


async def _tenant(db, business_type="REAL_ESTATE", country="FR", plan=TenantPlan.STARTER):
    email_ = f"a{uuid.uuid4().hex[:8]}@agence.fr"
    t = Tenant(name="Lumière Immobilier", country=country, currency="EUR" if country == "FR" else "XOF", email=email_,
               plan=plan, business_type=business_type, business_type_chosen_at=NOW)
    db.add(t)
    await db.flush()
    db.add(User(tenant_id=t.id, email=email_, hashed_password=hash_password("motdepasse-123"), full_name="Claire Martin",
                role=Role.OWNER))
    await db.commit()
    return t


async def _headers(client, tenant):
    token = (await client.post("/api/v1/auth/login", data={"username": tenant.email, "password": "motdepasse-123"})).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_who_gets_the_immo100_space(client, db_session, site, monkeypatch):
    fr = await _tenant(db_session)
    ci = await _tenant(db_session, country="CI")
    shop = await _tenant(db_session, business_type="ONLINE_STORE")
    assert (brand.of(fr), brand.of(ci), brand.of(shop)) == ("IMMO100", None, None)
    me = (await client.get("/api/v1/tenants/me", headers=await _headers(client, fr))).json()
    assert me["brand"] == "IMMO100" and me["brand_url"] == "https://immo100.fr/espace/dashboard/"
    assert (await client.get("/api/v1/tenants/me", headers=await _headers(client, ci))).json()["brand"] is None
    monkeypatch.setattr(get_settings(), "immo100_site_url", "")  # sans immo100.fr en service : tout reste Bob
    assert brand.of(fr) is None
    assert (await client.get("/api/v1/tenants/me", headers=await _headers(client, fr))).json()["brand"] is None


@pytest.mark.asyncio
async def test_brand_emails_list_and_login_links(db_session, site):
    fr = await _tenant(db_session)
    db_session.add(User(tenant_id=fr.id, email="Agent@Agence.fr", hashed_password="x", full_name="Agent", role=Role.MANAGER))
    other = await _tenant(db_session, country="CI")
    await db_session.commit()
    found = await brand.emails(db_session)
    assert fr.email in found and "agent@agence.fr" in found and other.email not in found
    from app.services import magic_login

    owner = (await db_session.execute(__import__("sqlalchemy").select(User).where(User.email == fr.email))).scalar_one()
    link = await magic_login.create(db_session, owner, NOW, purpose="IMMO100")
    assert link["url"].startswith("https://immo100.fr/espace/dashboard/?connexion=")
    owner_ci = (await db_session.execute(__import__("sqlalchemy").select(User).where(User.email == other.email))).scalar_one()
    assert (await magic_login.create(db_session, owner_ci, NOW))["url"].startswith("https://agenc-ai.com/bob/dashboard/?connexion=")


def _parts(msg):
    out = {}
    for part in msg.walk():
        if part.get_content_type() in ("text/plain", "text/html"):
            out[part.get_content_type()] = part.get_payload(decode=True).decode()
    return out


def test_merchant_emails_are_signed_immo100(site, monkeypatch):
    monkeypatch.setattr(brand, "_override", {"claire@lumiere.fr"})
    body = "Bonjour,\n\nUne nouvelle demande vous attend.\n\nOuvrir : https://agenc-ai.com/bob/dashboard/?tab=leads"
    msg = email_service.build_message("Claire@Lumiere.fr", "Nouvelle demande", body)
    parts = _parts(msg)
    assert "Immo100" in email.header.decode_header(msg["From"])[0][0].decode() if isinstance(
        email.header.decode_header(msg["From"])[0][0], bytes) else "Immo100" in msg["From"]
    assert "https://immo100.fr/espace/dashboard/?tab=leads" in parts["text/plain"]
    assert "agenc-ai.com/bob/dashboard" not in parts["text/html"]
    assert "https://immo100.fr/static/icone-512.png" in parts["text/html"] and "Immo100 est édité par AgenC'AI" not in parts["text/html"]  # lot 178
    other = email_service.build_message("boutique@exemple.fr", "Nouvelle demande", body)
    assert "Immo100" not in other["From"] and "agenc-ai.com/bob/dashboard/?tab=leads" in _parts(other)["text/plain"]
    # Un e-mail de l'agence à SON client reste au nom de l'agence, même vers une adresse de la liste.
    client_mail = email_service.build_message("claire@lumiere.fr", "Votre visite", "Bonjour", from_name="Lumière Immobilier")
    assert "Lumière Immobilier" in str(email.header.make_header(email.header.decode_header(client_mail["From"])))


def test_brand_list_is_never_blocking(site, monkeypatch):
    monkeypatch.setattr(brand, "_override", None)
    monkeypatch.setattr(brand, "_cache", {"at": 0.0, "emails": frozenset()})

    def broken():
        raise ConnectionError("redis down")

    monkeypatch.setattr(brand, "_redis", broken)
    assert brand.branded_email("claire@lumiere.fr") is False  # Redis absent : e-mail aux couleurs de Bob
    monkeypatch.setattr(get_settings(), "immo100_site_url", "")
    monkeypatch.setattr(brand, "_override", {"claire@lumiere.fr"})
    assert brand.branded_email("claire@lumiere.fr") is False  # immo100.fr pas en service


@pytest.mark.asyncio
async def test_refresh_without_redis_keeps_a_local_list(db_session, site, monkeypatch):
    fr = await _tenant(db_session)
    monkeypatch.setattr(brand, "_override", None)

    def broken():
        raise ConnectionError("redis down")

    monkeypatch.setattr(brand, "_redis", broken)
    assert await brand.refresh(db_session) >= 1
    assert brand.branded_email(fr.email.upper())


@pytest.mark.asyncio
async def test_french_agencies_sign_up_through_immo100(client, db_session, site):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        brand.check_signup("REAL_ESTATE", "fr")
    assert exc.value.status_code == 403 and "C'est mon agence" in exc.value.detail
    brand.check_signup("REAL_ESTATE", "CI")
    brand.check_signup("RESTAURANT", "FR")
    r = await client.post("/api/v1/auth/register-tenant", json={
        "company_name": "Agence X", "country": "FR", "currency": "EUR", "phone": "+33612345678", "owner_email": "x@agence-x.fr",
        "owner_password": "motdepasse-123", "owner_full_name": "X", "business_type": "REAL_ESTATE", "verification_code": "000000",
        "cgu_version": "x"})
    assert r.status_code == 403 and "immo100.fr" in r.json()["detail"]


@pytest.mark.asyncio
async def test_agency_home(client, db_session, site):
    t = await _tenant(db_session)
    headers = await _headers(client, t)
    assert (await client.get("/api/v1/tenants/me/immo100/home", headers=headers)).json() == {"linked": False}
    siret = f"{uuid.uuid4().int % 10 ** 14:014d}"
    a = DirectoryAgency(siret=siret, siren=siret[:9], slug=f"lumiere-{siret}", name="Lumière Immobilier", city="lyon",
                        zone="lyon-3e", postal_code="69003", seen_at=NOW, opt_out_token=uuid.uuid4().hex, tenant_id=t.id,
                        verified_at=NOW, contact_status="VALIDATED", contact_email=t.email,
                        views_month=NOW.strftime("%Y-%m"), views_month_count=412)
    db_session.add(a)
    await db_session.commit()
    qr = await kit.qr_for(db_session, a, "VITRINE")
    for _ in range(3):
        await kit.scan(db_session, qr, "Mozilla/5.0 (iPhone)", NOW)
    month = NOW.strftime("%Y-%m")
    for project, qr_id, outcome in (("VENTE", None, "SENT"), ("ACHAT", qr.id, "SENT"), ("ACHAT", None, "QUOTA")):
        db_session.add(DirectoryRequest(agency_id=a.id, month=month, project=project, message="Je cherche", client_name="Awa",
                                        consent_at=NOW, outcome=outcome, qr_id=qr_id))
    await db_session.commit()
    h = (await client.get("/api/v1/tenants/me/immo100/home", headers=headers)).json()
    assert (h["views_month"], h["requests_month"], h["sellers_month"], h["scans_month"]) == (412, 2, 1, 3)
    assert {r["origin"] for r in h["recent"]} == {"Votre fiche Immo100", "Affiche vitrine"} and len(h["recent"]) == 2
    assert all("Awa" not in str(r) and "Je cherche" not in str(r) for r in h["recent"])  # aucune donnée du client


def test_dashboard_markup():
    for marker in ('classList.add("brand-immo100")', "html.brand-immo100 .sidebar", 'class="immo-brand"', "data-immo-icon",
                   "Assistant propulsé par Bob", "Trouvez votre agence dans l'annuaire", "function applyBrand(t)",
                   '"/api/v1/tenants/me/immo100/home"', "Votre espace agence est sur Immo100", "Mon kit QR",  # lot 178 : refus, plus de bandeau
                   'products.dataset.label = "Mes biens"', "applyBrand(t);"):
        assert marker in HTML, marker
    assert 'id="login-signup-line"' in HTML  # « Créer un compte » masqué sur immo100.fr


def test_beat_and_monitoring():
    assert '"app.workers.immo100.brand_refresh_task"' in (ROOT / "workers" / "celery_app.py").read_text()
    assert "app.workers.immo100.brand_refresh_task" in (ROOT / "services" / "monitoring.py").read_text()


def test_kit_has_its_own_page_and_home_reads_top_down():
    """Lot 148 c : « Mon kit QR » ouvre sa propre page ; sur l'accueil Immo100, plus de « Bonjour » au milieu de la page."""
    assert '<section id="tab-immokit" class="hidden">' in HTML
    assert 'if (name === "immokit") loadImmoKit();' in HTML and 'kitBtn.dataset.tab = "immokit"' in HTML
    assert 'document.getElementById("tab-immokit").appendChild(kitCard)' in HTML
    assert "openImmoKitTab" not in HTML
    assert '<h2 class="immo-section-title">Bob, votre assistant' in HTML


def test_bob_band_spans_the_fiche_page():
    """Lot 148 d : l'encadré Bob de « Ma fiche Immo100 » est une bande pleine largeur sous la fiche, plus une colonne."""
    fiche = HTML[HTML.index('<section id="tab-immo100"'):HTML.index('<section id="tab-immokit"')]
    band = fiche.index('class="card immo-bob-band"')
    assert band > fiche.index('onclick="saveImmoFiche()"') and band > fiche.index('id="immo-listings"')
    assert fiche.count("Bob, l'assistant commercial de votre agence") == 1 and ".immo-bob-missions" in HTML


def test_whatsapp_call_to_action_lives_in_the_bob_box():
    """Lot 148 e : sur l'accueil Immo100, « Connecter WhatsApp » est dans l'encadré Bob ; le bandeau beige reste pour les autres."""
    assert 'h.whatsapp_connected === false && !immoBrand && hasChannel("WHATSAPP") ? `<div class="home-wa-banner"' in HTML  # lot 171
    assert "if (immoBrand) { immoWaConnected = h.whatsapp_connected; renderImmoBob(); }" in HTML
    box = HTML[HTML.index("function renderImmoBob()"):HTML.index("async function loadImmoHome()")]
    assert 'immoWaConnected === false' in box and 'onclick="openWhatsAppCard()">Connecter WhatsApp</button>' in box
    assert "onclick=\"showTab('pige')\">Ouvrir</button>" in box


def test_onboarding_sits_under_the_agency_name():
    """Lot 148 f : sur l'accueil Immo100, « Premiers pas » vient juste sous le nom de l'agence, avant les chiffres."""
    overview = HTML[HTML.index('<section id="tab-overview">'):HTML.index('<section id="tab-immo100"')]
    assert overview.index('id="immo-home-top"') < overview.index('id="immo-onboarding"') < overview.index('id="immo-home"')
    assert "${immoBrand ? \"\" : '<div id=\"onboarding-card\"></div>'}" in HTML
    assert 'currentBrand === "IMMO100" ? "immo-onboarding" : "onboarding-card"' in HTML


def test_bob_keeps_its_own_dashboard_on_agencai():
    """Lot 150 d : l'habillage Immo100 ne s'applique que sur immo100.fr/espace ; sur agenc-ai.com/bob, le tableau de bord
    reste celui de Bob, et une agence française n'y voit que le bandeau qui l'invite sur immo100.fr."""
    fn = HTML[HTML.index("function applyBrand(t)"):HTML.index("// Lot 148 e : tant que WhatsApp")]
    assert 'currentBrand = immo && onImmoHost() ? "IMMO100" : null;' in fn
    assert 'getElementById("immo-move")' not in fn  # lot 178 : le serveur refuse l'agence sur agenc-ai.com
