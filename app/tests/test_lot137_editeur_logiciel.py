"""
Lot 137 (11/12, décisions de Thérèse) — secteur « Éditeur de logiciel » (SOFTWARE) : offres et modules, démo (DEMO,
APPEL) ou essai par un lien personnel suivi ; contrat Naomy 1.9 (secteur SOFTWARE, compteurs demos et
inscriptions_essai) ; prospection des éditeurs par le diagnostic gratuit de Naomy (…/audit/CODE), comme les restaurants.
"""
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from app.agents.prompts import build_system_prompt
from app.agents.tool_definitions import TOOL_DEFINITIONS
from app.agents.tools import ToolExecutor
from app.core.config import get_settings
from app.core.security import hash_password
from app.models.appointment_request import APPOINTMENT_KINDS, AppointmentRequest
from app.models.conversation import Conversation, ConversationStatus
from app.models.customer import Customer
from app.models.prospect import Prospect
from app.models.software_trial import SoftwareTrialLink
from app.models.tenant import Tenant, TenantPlan
from app.models.user import Role, User
from app.services import launch_kit, naomy_bridge, preregistration, software
from app.services import prospect_mailer as mailer
from app.services import prospection as pros
from app.services.business_type import (APPOINTMENT_SECTORS, BUSINESS_TYPES, SALES_TOOLS, SOFTWARE, appointment_kinds,
                                        is_appointment_sector, tool_allowed, tools_for)
from app.tests.test_lot89_connecteur_naomy import naomy_env  # noqa: F401 — fixture
from app.tests.test_lot118_equipe_naomy import _create

ROOT = Path(__file__).resolve().parents[2]
BROWSER = {"user-agent": "Mozilla/5.0 (Linux; Android 14) Chrome/130"}


async def _editor(db, profile=None, business_type=SOFTWARE):
    email = f"e{uuid.uuid4().hex[:8]}@l137.ci"
    tenant = Tenant(name="Kalo Gestion", country="CI", currency="XOF", email=email, plan=TenantPlan.PRO,
                    business_type=business_type, business_type_chosen_at=datetime.now(timezone.utc),
                    software_profile=profile)
    db.add(tenant)
    await db.flush()
    db.add(User(tenant_id=tenant.id, email=email, hashed_password=hash_password("x"), full_name="U", role=Role.OWNER))
    await db.commit()
    return tenant


async def _conversation(db, tenant, **customer):
    c = Customer(tenant_id=tenant.id, whatsapp_number=f"2250{uuid.uuid4().int % 10**9:09d}", **customer)
    db.add(c)
    await db.flush()
    conversation = Conversation(tenant_id=tenant.id, customer_id=c.id, status=ConversationStatus.ACTIVE)
    db.add(conversation)
    await db.commit()
    return c, conversation


async def _headers(client, tenant):
    token = (await client.post("/api/v1/auth/login", data={"username": tenant.email, "password": "x"})).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# --- Le secteur et ses outils ---------------------------------------------------------------------------------

def test_the_sector_books_demos_and_never_sells():
    assert BUSINESS_TYPES[SOFTWARE]["label"] == "Éditeur de logiciel" and SOFTWARE in APPOINTMENT_SECTORS
    assert appointment_kinds(SOFTWARE) == ("DEMO", "APPEL") and APPOINTMENT_KINDS["DEMO"] == "Démonstration"
    assert is_appointment_sector(Tenant(business_type=SOFTWARE))
    names = {t["name"] for t in tools_for(SOFTWARE, TOOL_DEFINITIONS)}
    assert not names & SALES_TOOLS and "check_stock" not in names and "check_order_status" not in names
    assert {"send_trial_link", "request_appointment", "get_available_slots", "search_products"} <= names
    assert not names & {"update_prospect_profile", "update_insurance_request", "update_property_project"}
    for sector in ("ONLINE_STORE", "CAR_DEALERSHIP", "INSURANCE_BROKER", "REAL_ESTATE", "RESTAURANT"):
        assert not tool_allowed(sector, "send_trial_link"), sector
    booking = next(t for t in tools_for(SOFTWARE, TOOL_DEFINITIONS) if t["name"] == "request_appointment")
    assert booking["input_schema"]["properties"]["kind"]["enum"] == ["DEMO", "APPEL"]
    assert "budget" not in booking["input_schema"]["properties"] and "démonstration" in booking["description"]
    original = next(t for t in TOOL_DEFINITIONS if t["name"] == "request_appointment")
    assert original["input_schema"]["properties"]["kind"]["enum"] == ["ESSAI", "VISITE", "ESTIMATION_REPRISE"]  # copie


def test_prompt_speaks_editor_and_only_says_what_is_filled():
    bare = build_system_prompt(Tenant(name="Kalo Gestion", country="CI", currency="XOF", business_type=SOFTWARE))
    assert "un éditeur de logiciel" in bare and "send_trial_link" in bare and "sur devis" in bare
    assert "Essai gratuit : pas de lien d'essai ; propose une démonstration" in bare
    assert "Démonstration : visio ou appel" in bare and "vendeur virtuel" not in bare
    full = build_system_prompt(Tenant(name="Kalo Gestion", country="CI", currency="XOF", business_type=SOFTWARE,
                                      software_profile={"trial_url": "https://kalo.ci/essai", "trial_days": 14,
                                                        "pricing_url": "https://kalo.ci/tarifs", "demo_mode": "VISIO",
                                                        "audience": "boutiques et pharmacies"}))
    assert "Essai gratuit : oui, 14 jours" in full and "Tarifs : https://kalo.ci/tarifs" in full
    assert "Publics visés : boutiques et pharmacies" in full and "Démonstration : démonstration en visio" in full
    assert "https://kalo.ci/essai" not in full  # jamais l'adresse brute : le lien personnel suivi


def test_profile_is_cleaned():
    assert software.clean_profile({"trial_url": "kalo.ci/essai", "trial_days": 14, "demo_mode": "APPEL",
                                   "audience": "  boutiques   et  cliniques ", "platforms": ""}) == {
        "trial_url": "https://kalo.ci/essai", "trial_days": 14, "demo_mode": "APPEL", "audience": "boutiques et cliniques"}
    for bad in ({"trial_days": 0}, {"trial_days": 91}, {"trial_days": True}, {"demo_mode": "SALON"},
                {"trial_url": "pas une adresse"}):
        with pytest.raises(ValueError):
            software.clean_profile(bad)
    assert software.clean_profile({"trial_days": 90, "audience": "x" * 500})["audience"] == "x" * 400


@pytest.mark.asyncio
async def test_profile_api_is_reserved_to_editors(client, db_session):
    editor = await _editor(db_session)
    headers = await _headers(client, editor)
    r = await client.put("/api/v1/tenants/me/software-profile", headers=headers,
                         json={"trial_url": "https://kalo.ci/essai", "trial_days": 14, "demo_mode": "VISIO"})
    assert r.status_code == 200, r.text
    assert r.json()["trial_url"] == "https://kalo.ci/essai" and "Essai gratuit : oui, 14 jours" in r.json()["preview"]
    assert (await client.put("/api/v1/tenants/me/software-profile", headers=headers,
                             json={"trial_days": 200})).status_code == 422
    got = (await client.get("/api/v1/tenants/me/software-profile", headers=headers)).json()
    assert got["trial_days"] == 14 and [o["code"] for o in got["demo_mode_options"]] == ["VISIO", "APPEL", "LES_DEUX"]
    shop = await _editor(db_session, business_type="ONLINE_STORE")
    assert (await client.get("/api/v1/tenants/me/software-profile", headers=await _headers(client, shop))).status_code == 403


# --- Lien d'essai personnel et suivi -----------------------------------------------------------------------

@pytest.mark.asyncio
async def test_trial_link_is_personal_stable_and_counted_once(client, db_session):
    editor = await _editor(db_session, {"trial_url": "https://kalo.ci/essai", "trial_days": 14})
    customer, conversation = await _conversation(db_session, editor)
    executor = ToolExecutor(db_session, editor.id, conversation, business_type=SOFTWARE)
    first = await executor.execute("send_trial_link", {})
    again = await executor.execute("send_trial_link", {})
    await db_session.commit()
    base = get_settings().public_base_url.rstrip("/")
    assert first["trial_link"].startswith(f"{base}/essai/") and first == again and first["trial_days"] == 14
    token = first["trial_link"].rsplit("/", 1)[1]
    bot = await client.get(f"/essai/{token}", headers={"user-agent": "WhatsApp/2.23"}, follow_redirects=False)
    assert bot.status_code == 302 and bot.headers["location"] == "https://kalo.ci/essai"
    row = (await db_session.execute(select(SoftwareTrialLink).execution_options(populate_existing=True))).scalar_one()
    assert row.clicked_at is None  # l'aperçu de WhatsApp n'est pas un clic
    r = await client.get(f"/essai/{token}", headers=BROWSER, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://kalo.ci/essai"
    assert r.headers["cache-control"] == "no-store"
    clicked = (await db_session.execute(select(SoftwareTrialLink).execution_options(populate_existing=True))).scalar_one()
    assert clicked.clicked_at is not None and clicked.customer_id == customer.id
    first_click = clicked.clicked_at
    await client.get(f"/essai/{token}", headers=BROWSER, follow_redirects=False)
    assert (await db_session.execute(select(SoftwareTrialLink).execution_options(populate_existing=True))).scalar_one().clicked_at == first_click
    assert (await client.get("/essai/inconnu", headers=BROWSER, follow_redirects=False)).status_code == 404
    assert (await client.get("/essai/" + "x" * 40, headers=BROWSER, follow_redirects=False)).status_code == 404


@pytest.mark.asyncio
async def test_no_trial_link_means_a_demo(db_session):
    editor = await _editor(db_session)
    _, conversation = await _conversation(db_session, editor)
    result = await ToolExecutor(db_session, editor.id, conversation, business_type=SOFTWARE).execute("send_trial_link", {})
    assert "error" in result and "DEMO" in result["error"]
    shop = await _editor(db_session, {"trial_url": "https://kalo.ci/essai"}, business_type="ONLINE_STORE")
    _, conv = await _conversation(db_session, shop)
    refused = await ToolExecutor(db_session, shop.id, conv, business_type="ONLINE_STORE").execute("send_trial_link", {})
    assert "non disponible" in refused["error"]


# --- Bilan par post (contrat 1.9) ------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_results_count_demos_and_trials_for_editors_only(db_session):
    editor = await _editor(db_session, {"trial_url": "https://kalo.ci/essai"})
    now = datetime.now(timezone.utc)
    rows = []
    for i, ad in enumerate(("ad1", "ad1", "ad2")):
        customer, conversation = await _conversation(db_session, editor, acquisition_ad_id=ad)
        rows.append((customer, conversation))
        db_session.add(AppointmentRequest(tenant_id=editor.id, conversation_id=conversation.id, customer_id=customer.id,
                                          kind=("DEMO", "APPEL", "DEMO")[i], availability="jeudi"))
    db_session.add(SoftwareTrialLink(tenant_id=editor.id, customer_id=rows[0][0].id, token="t1", clicked_at=now))
    db_session.add(SoftwareTrialLink(tenant_id=editor.id, customer_id=rows[1][0].id, token="t2"))  # jamais ouvert
    db_session.add(SoftwareTrialLink(tenant_id=editor.id, customer_id=rows[2][0].id, token="t3",
                                     clicked_at=now - timedelta(days=40)))  # hors période
    await db_session.commit()
    out = await naomy_bridge._counters(db_session, editor, Customer.acquisition_ad_id, now - timedelta(days=7),
                                       now + timedelta(days=1))
    assert (out["ad1"]["demos"], out["ad1"]["inscriptions_essai"]) == (2, 1)
    assert (out["ad2"]["demos"], out["ad2"]["inscriptions_essai"]) == (1, 0)
    assert out["ad1"]["commandes"] == 0
    view = naomy_bridge._counter_view(None, "XOF")
    assert view["demos"] == 0 and view["inscriptions_essai"] == 0
    editor.business_type = "CAR_DEALERSHIP"  # un autre secteur à rendez-vous : 0, comme le dit le contrat
    other = await naomy_bridge._counters(db_session, editor, Customer.acquisition_ad_id, now - timedelta(days=7),
                                         now + timedelta(days=1))
    assert other["ad1"]["demos"] == 0 and other["ad1"]["inscriptions_essai"] == 0


def test_contract_1_9():
    doc = yaml.safe_load((ROOT / "docs" / "naomy" / "bob-naomy-openapi-v1.9.yaml").read_text(encoding="utf-8"))
    schemas = doc["components"]["schemas"]
    assert doc["info"]["version"] == "1.9" and "SOFTWARE" in schemas["Secteur"]["enum"]
    assert {"demos", "inscriptions_essai"} <= set(schemas["Compteurs"]["required"])
    assert "Nouveautés 1.9" in doc["info"]["description"] and "audit P-CODE" in doc["info"]["description"]


@pytest.mark.asyncio
async def test_naomy_creates_an_editor_account(client, db_session, naomy_env):
    r = await _create(client, secteur="SOFTWARE", nom_boutique="Kalo Gestion")
    assert r.status_code == 201, r.text
    tenant = await db_session.get(Tenant, uuid.UUID(r.json()["boutique_id"]))
    assert tenant.business_type == SOFTWARE


# --- Prospection des éditeurs par le diagnostic de Naomy ----------------------------------------------------

def _editor_prospect(code, **over):
    values = dict(company="Kalo Gestion", contact_name="Moussa Traoré", sector="SOFTWARE", code=code, country="CI",
                  phone="2250701000009", status="ACTIVE")
    values.update(over)
    return Prospect(**values)


def test_editors_get_the_free_diagnostic_like_restaurants():
    assert pros.AUDIT_SECTORS == {"RESTAURANT", "SOFTWARE"} and pros.SECTORS["SOFTWARE"] == "Éditeur de logiciel"
    assert pros.link("k1", "SOFTWARE").endswith("/audit/k1") and pros.sector_from_slug("logiciel") == SOFTWARE
    p = _editor_prospect("k1")
    text = pros.message(p, "Thérèse")
    assert "Kalo Gestion" in text and "/audit/k1" in text and "diagnostic gratuit" in text and "FCFA" not in text
    assert text.endswith("Répondez STOP pour ne plus être contacté.")
    assert "/audit/k1" in pros.relance_message(p)
    for subject, body in mailer.DEFAULTS["SOFTWARE"]:
        _, plain, html = mailer.render(_editor_prospect("k1", email="m@kalo.ci"), subject, body)
        assert "/audit/k1" in plain and "Faire mon diagnostic gratuit" in html and "FCFA" not in plain
    assert pros.SECTOR_WORDS["SOFTWARE"] and "logiciel" in pros.SECTOR_WORDS["SOFTWARE"]


@pytest.mark.asyncio
async def test_the_audit_link_speaks_software(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "naomy_whatsapp_number", "+225 05 09 77 73 33")
    monkeypatch.setattr(get_settings(), "naomy_whatsapp_numbers", "")
    db_session.add(_editor_prospect("s7k2qx"))
    await db_session.commit()
    r = await client.get("/audit/s7k2qx", headers=BROWSER)
    assert r.status_code == 200 and "Diagnostic gratuit de votre logiciel" in r.text
    assert "https://wa.me/2250509777333?text=audit%20P-S7K2QX" in r.text
    monkeypatch.setattr(get_settings(), "naomy_whatsapp_number", "")
    fallback = await client.get("/audit/s7k2qx", headers=BROWSER, follow_redirects=False)
    assert fallback.status_code == 302 and "secteur=logiciel" in fallback.headers["location"]


@pytest.mark.asyncio
async def test_editors_wait_for_the_launch_switch(db_session):
    db_session.add_all([_editor_prospect("w1"), Prospect(company="Boutique", sector="ONLINE_STORE", code="w2",
                                                         country="CI", phone="2250701000002", status="ACTIVE")])
    await db_session.commit()
    off = await pros.today(db_session, datetime.now(timezone.utc), 30, open_sectors={"ONLINE_STORE"})  # lot 138
    on = await pros.today(db_session, datetime.now(timezone.utc), 30, open_sectors={"ONLINE_STORE", "SOFTWARE"})
    assert "Kalo Gestion" not in [p.company for p in off["to_send"]]
    assert "Kalo Gestion" in [p.company for p in on["to_send"]]


# --- Le reste du secteur ----------------------------------------------------------------------------------------

def test_kit_prereg_and_strategies():
    assert launch_kit.GREETINGS[SOFTWARE] == "Bonjour, je voudrais découvrir votre logiciel"
    content = preregistration.content(SOFTWARE)
    assert content["products_label"] == "Liste de vos offres" and "démonstrations" in " ".join(content["does"])
    home = preregistration.example_home(SOFTWARE, "Moussa", "XOF")
    assert home["business_type"] == SOFTWARE and home["funnel"][1]["label"] == "Démonstrations demandées"


@pytest.mark.asyncio
async def test_no_store_strategy_for_editors(db_session):
    from types import SimpleNamespace

    from app.services.strategy_service import apply_strategy

    turn = SimpleNamespace(mode="ANSWER", rule=None, instruction=None)
    assert await apply_strategy(db_session, uuid.uuid4(), turn, {"objections": ["PRIX_TROP_ELEVE"]},
                                business_type=SOFTWARE) is None
    assert turn.instruction is None


def test_dashboard_knows_the_sector():
    html = (ROOT / "app" / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
    for marker in ('id="software-profile-card"', 'body:not(.software) .software-only', 'software ? "Démos"',
                   'software ? "Offres et modules"', 'if (currentBusinessType === "SOFTWARE") loadSoftwareProfile();',
                   '"/api/v1/tenants/me/software-profile"'):
        assert marker in html, marker
    admin = (ROOT / "app" / "static" / "superadmin" / "index.html").read_text(encoding="utf-8")
    assert 'SOFTWARE: "Éditeur de logiciel"' in admin


@pytest.mark.asyncio
async def test_an_oversized_token_is_refused_before_any_lookup():
    """Un jeton plus long que ceux que Bob crée (32 caractères au plus) n'interroge jamais la base."""
    assert await software.follow(None, "x" * 33, "Mozilla/5.0") is None
    assert await software.follow(None, "", "Mozilla/5.0") is None
