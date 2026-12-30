"""
Lot 178 (30/12, validé par Thérèse, maquette « Lot Y ») — cloisonnement Immo100 / AgenC'AI : un compte d'agence
Immo100 ne sert que sur immo100.fr/espace, un compte AgenC'AI que sur agenc-ai.com ; côté Immo100, plus de mention
ni de lien AgenC'AI (sauf l'éditeur dans les mentions légales).
"""
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.tenant import Tenant, TenantPlan
from app.models.user import Role, User
from app.services import brand, email_service, immo100, immo100_legal, magic_login, platform, sessions

ROOT = Path(__file__).resolve().parents[1]
DASH = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
BOBJS = (ROOT / "static" / "site" / "bob.js").read_text(encoding="utf-8")
NOW = datetime.now(timezone.utc)
IMMO, AGENC = {"Host": "immo100.fr"}, {"Host": "agenc-ai.com"}
PWD = "motdepasse-123"


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")
    monkeypatch.setattr(get_settings(), "public_base_url", "https://agenc-ai.com/bob")


async def _account(db, business_type="REAL_ESTATE", country="FR", mfa=False, demo=False):
    mail = f"a{uuid.uuid4().hex[:8]}@agence.fr"
    t = Tenant(name="Agence des Pentes", country=country, currency="EUR", email=mail, plan=TenantPlan.STARTER,
               business_type=business_type, business_type_chosen_at=NOW, is_demo=demo)
    db.add(t)
    await db.flush()
    u = User(tenant_id=t.id, email=mail, hashed_password=hash_password(PWD), full_name="Claire Martin", role=Role.OWNER,
             mfa_enabled=mfa)
    db.add(u)
    await db.commit()
    return t, u


async def _login(client, user, host):
    return await client.post("/api/v1/auth/login", data={"username": user.email, "password": PWD}, headers=host)


def test_platform_of_request_and_account(site):
    class R:
        def __init__(self, host): self.headers = {"host": host}
    assert platform.of_request(R("immo100.fr")) == "IMMO100" and platform.of_request(R("www.immo100.fr:443")) == "IMMO100"
    assert platform.of_request(R("agenc-ai.com")) == "AGENCAI" and platform.of_request(R("127.0.0.1:8002")) is None

    class T:
        business_type, country, is_demo = "REAL_ESTATE", "FR", False
    assert platform.of_tenant(T()) == "IMMO100"
    T.is_demo = True
    assert platform.of_tenant(T()) is None          # la démo vit sur agenc-ai.com : jamais contrôlée
    T.is_demo, T.country = False, "CI"
    assert platform.of_tenant(T()) == "AGENCAI"


@pytest.mark.asyncio
async def test_login_is_refused_on_the_other_platform(client, db_session, site):
    agency, a_user = await _account(db_session)
    shop, s_user = await _account(db_session, business_type="ONLINE_STORE")
    r = await _login(client, a_user, AGENC)
    assert r.status_code == 403 and r.headers["X-Bob-Platform"] == "IMMO100"
    assert r.headers["X-Bob-Platform-Url"] == "https://immo100.fr/espace/dashboard/" and "access_token" not in r.text
    assert "immo100.fr/espace" in r.json()["detail"]
    r = await _login(client, s_user, IMMO)
    assert r.status_code == 403 and r.headers["X-Bob-Platform"] == "AGENCAI" and r.headers["X-Bob-Platform-Url"] == ""
    assert (await _login(client, a_user, IMMO)).status_code == 200
    assert (await _login(client, s_user, AGENC)).status_code == 200
    # mauvais mot de passe : rien n'est révélé, même sur l'autre plateforme
    bad = await client.post("/api/v1/auth/login", data={"username": a_user.email, "password": "faux-mot-de-passe"}, headers=AGENC)
    assert bad.status_code == 401 and "X-Bob-Platform" not in bad.headers


@pytest.mark.asyncio
async def test_a_token_only_works_on_its_platform(client, db_session, site):
    agency, a_user = await _account(db_session)
    token = (await _login(client, a_user, IMMO)).json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/api/v1/auth/me", headers={**auth, **IMMO})).status_code == 200
    r = await client.get("/api/v1/tenants/me", headers={**auth, **AGENC})
    assert r.status_code == 403 and r.headers["X-Bob-Platform"] == "IMMO100"
    shop, s_user = await _account(db_session, business_type="ONLINE_STORE")
    s_auth = {"Authorization": f"Bearer {(await _login(client, s_user, AGENC)).json()['access_token']}"}
    assert (await client.get("/api/v1/auth/me", headers={**s_auth, **IMMO})).status_code == 403
    assert (await client.get("/api/v1/auth/me", headers={**s_auth, **AGENC})).status_code == 200
    demo, d_user = await _account(db_session, demo=True)  # démo immobilière française : servie sur agenc-ai.com
    assert (await _login(client, d_user, AGENC)).status_code == 200


@pytest.mark.asyncio
async def test_magic_link_mfa_and_session_follow_the_rule(client, db_session, site, monkeypatch):
    agency, a_user = await _account(db_session)
    link = await magic_login.create(db_session, a_user, purpose="IMMO100")
    await db_session.commit()
    assert link["url"].startswith("https://immo100.fr/espace/dashboard/")
    token = link["url"].split("connexion=")[1]
    r = await client.post("/api/v1/auth/magic", json={"token": token}, headers=AGENC)
    assert r.status_code == 403 and r.headers["X-Bob-Platform"] == "IMMO100"
    # session « rester connecté » ouverte sur immo100.fr puis présentée à agenc-ai.com : refermée
    raw = await sessions.create_session(db_session, a_user, "test")
    await db_session.commit()
    r = await client.post("/api/v1/auth/refresh", headers={**AGENC, "Cookie": f"{sessions.COOKIE_NAME}={raw}"})
    assert r.status_code == 403 and r.headers["X-Bob-Platform"] == "IMMO100"
    r = await client.post("/api/v1/auth/refresh", headers={**IMMO, "Cookie": f"{sessions.COOKIE_NAME}={raw}"})
    assert r.status_code == 401  # la session a été refermée
    # double vérification : refus avant tout envoi de code
    sent = []
    monkeypatch.setattr("app.api.auth.routes.send_email", lambda **k: sent.append(k) or True)
    mfa, m_user = await _account(db_session, mfa=True)
    r = await _login(client, m_user, AGENC)
    assert r.status_code == 403 and sent == []
    r = await _login(client, m_user, IMMO)
    assert r.json()["mfa_required"] and sent[0]["house"] == "IMMO100" and "Immo100" in sent[0]["subject"]


@pytest.mark.asyncio
async def test_password_emails_lead_to_the_right_platform(client, db_session, site, monkeypatch):
    sent = []
    monkeypatch.setattr("app.api.auth.routes.send_email", lambda **k: sent.append(k) or True)
    agency, a_user = await _account(db_session)
    shop, s_user = await _account(db_session, business_type="ONLINE_STORE")
    await client.post("/api/v1/auth/forgot-password", json={"email": a_user.email}, headers=AGENC)
    await client.post("/api/v1/auth/forgot-password", json={"email": s_user.email}, headers=IMMO)
    a, s = sent
    assert a["house"] == "IMMO100" and "https://immo100.fr/espace/dashboard/?reset_token=" in a["body"]
    assert "espace Immo100" in a["body"] and "Bob" not in a["subject"]
    assert s["house"] is None and "https://agenc-ai.com/bob/dashboard/?reset_token=" in s["body"]


@pytest.mark.asyncio
async def test_immo100_side_never_shows_agencai(db_session, site, monkeypatch):
    agency, _ = await _account(db_session)
    from app.api import site as site_api
    from app.services import naomy_bridge

    assert site_api._privacy_url(agency) == immo100.url("confidentialite/")
    assert site_api._powered(agency) == "Assistant propulsé par Bob" and "AgenC" not in brand.POWERED

    class W:
        key = "k" * 20
    assert site_api._snippet(W(), agency).startswith('<script src="https://immo100.fr/espace/api/v1/site/bob.js"')
    shop, _ = await _account(db_session, business_type="ONLINE_STORE")
    assert "agenc-ai.com/bob/api/v1/site/bob.js" in site_api._snippet(W(), shop)
    monkeypatch.setattr(get_settings(), "naomy_platform_secret", "x")
    assert naomy_bridge.pairing_refusal(agency) == naomy_bridge.IMMO100_REFUSAL
    assert naomy_bridge.pairing_refusal(shop) != naomy_bridge.IMMO100_REFUSAL
    # e-mails habillés Immo100 : pied sans AgenC'AI, expéditeur d'Immo100 quand il est prêt
    msg = email_service.build_message("a@b.fr", "Sujet", "Bonjour", house=brand.IMMO100)
    html = msg.get_payload()[1].get_payload(decode=True).decode()
    assert "AgenC" not in html and "Assistant propulsé par Bob" in html
    monkeypatch.setattr(get_settings(), "immo100_from_email", "bonjour@immo100.fr")
    assert "bonjour@immo100.fr" in email_service.build_message("a@b.fr", "S", "B", house=brand.IMMO100)["From"]
    assert "bonjour@immo100.fr" not in email_service.build_message("a@b.fr", "S", "B")["From"]


def test_legal_texts_and_pages(site, monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_contact_email", "contact@immo100.fr")
    cgu, privacy = immo100_legal.to_html(immo100_legal.CGU), immo100_legal.to_html(immo100_legal.PRIVACY)
    mentions = immo100_legal.to_html(immo100_legal.MENTIONS)
    assert "contact@immo100.fr" in privacy and "contact@agenc-ai.com" not in privacy + cgu + mentions
    assert "AgenC'AI" not in privacy and "L'éditeur d'Immo100 est identifié" in cgu
    assert "AgenC'AI" in mentions  # l'éditeur reste nommé dans les mentions légales (décision du 30/12)
    assert immo100_legal.VERSION == "30 décembre 2026"
    from app.services import immo100_calls, immo100_kit, immo100_mail, immo100_pages
    for mod in (immo100, immo100_calls, immo100_mail, immo100_pages, immo100_kit):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert "Immo100 est édité par AgenC'AI" not in src and "L'équipe Immo100 — AgenC'AI" not in src


def test_dashboard_screens():
    assert 'id="platform-screen"' in DASH and "function platformRefused(r)" in DASH
    assert DASH.count("platformRefused(") >= 6
    assert "Votre espace agence est sur Immo100" in DASH and "Cet espace est réservé aux agences d'Immo100" in DASH
    assert "Votre espace agence est aussi sur" not in DASH
    assert "Assistant propulsé par Bob · AgenC'AI" not in DASH and "Immo100 est édité par AgenC'AI" not in DASH
    assert "cfg.powered" in BOBJS and "AgenC'AI" not in re.sub(r"/\*.*?\*/", "", BOBJS, flags=re.S)
