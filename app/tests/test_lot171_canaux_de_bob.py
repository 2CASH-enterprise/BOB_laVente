"""
Lot 171 (28/12, maquette « Lot R », décisions de Thérèse) — les canaux de Bob marchent seuls ou ensemble.
Bob multicanal par défaut ; un seul canal fixé par le Super Admin ; WhatsApp coupable par l'agence ; fiche client
commune (appels + WhatsApp) ; journal et test de la liaison Bob ↔ CallBoxAI.
"""
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.orchestrator import _history_to_anthropic_messages
from app.models.conversation import Message, MessageSender
from app.models.customer import Customer
from app.models.phone_agent import CallboxExchange, PhoneAgent, PhoneCall
from app.models.tenant import Tenant
from app.services import channels, followup_service, voice_agent as va
from app.tests.test_lot140_immo100 import mails, member  # noqa: F401 — fixture « mails »
from app.tests.test_lot170_bob_au_telephone import CALLER, SECRET, _login, _post, _setup  # noqa: F401
from app.tests.test_lot170_bob_au_telephone import _secret  # noqa: F401 — fixture autouse
from app.tests.test_lot51_pauses import LLM, _shop, customer_payload

ROOT = Path(__file__).resolve().parents[1]


def _t(plan="MULTI", off=None):
    return Tenant(name="A", country="FR", bob_plan=plan, channels_off=off or [])


def test_multichannel_by_default_and_single_channel_plans():
    assert Tenant.__table__.c.bob_plan.server_default.arg == "MULTI"
    t = Tenant(name="A", country="FR")
    assert channels.plan(t) == "MULTI" and channels.included(t) == {"WHATSAPP", "PHONE", "SITE", "RCS"}
    assert channels.enabled(t, "WHATSAPP") and channels.enabled(t, "PHONE")
    assert channels.enabled(t, "SITE") and not channels.enabled(t, "RCS")  # lot 174 : le site est disponible ; RCS bientôt
    assert channels.plan_label(t) == "Bob multicanal (WhatsApp, téléphone et site)"
    phone = _t("PHONE")
    assert channels.enabled(phone, "PHONE") and not channels.enabled(phone, "WHATSAPP")
    assert channels.plan_label(phone) == "Bob au téléphone seul"
    assert not channels.enabled(_t("MULTI", ["WHATSAPP"]), "WHATSAPP") and channels.enabled(_t("MULTI", ["WHATSAPP"]), "PHONE")
    assert channels.plan(_t("BIDON")) == "MULTI"
    v = channels.view(_t("WHATSAPP"), phone_active=False)
    assert {r["code"]: r["state"] for r in v["channels"]} == {"WHATSAPP": "ON", "PHONE": "NOT_INCLUDED", "SITE": "NOT_INCLUDED", "RCS": "SOON"}
    v = channels.view(_t("MULTI", ["WHATSAPP"]), phone_active=True)
    assert {r["code"]: r["state"] for r in v["channels"]}["WHATSAPP"] == "OFF"
    assert {r["code"]: r["state"] for r in v["channels"]}["PHONE"] == "ON"
    assert [r["code"] for r in v["channels"] if r["togglable"]] == ["WHATSAPP", "SITE"]


@pytest.mark.asyncio
async def test_my_channels_toggle_and_requests(client, db_session, mails):
    agency = await _setup(db_session)
    h = await _login(client, agency)
    v = (await client.get("/api/v1/tenants/me/channels", headers=h)).json()
    assert v["plan"] == "MULTI" and {r["code"]: r["state"] for r in v["channels"]}["PHONE"] == "ON"
    me = (await client.get("/api/v1/tenants/me", headers=h)).json()
    assert me["channels"] == ["PHONE", "SITE", "WHATSAPP"]
    off = await client.put("/api/v1/tenants/me/channels/WHATSAPP", headers=h, json={"on": False})
    assert off.status_code == 200 and {r["code"]: r["state"] for r in off.json()["channels"]}["WHATSAPP"] == "OFF"
    await db_session.refresh(agency)
    assert agency.channels_off == ["WHATSAPP"]
    # coupé ≠ non compris : les messages arrivent toujours dans Conversations, l'onglet reste visible
    assert (await client.get("/api/v1/tenants/me", headers=h)).json()["channels"] == ["PHONE", "SITE", "WHATSAPP"]
    on = await client.put("/api/v1/tenants/me/channels/WHATSAPP", headers=h, json={"on": True})
    assert {r["code"]: r["state"] for r in on.json()["channels"]}["WHATSAPP"] == "ON"
    assert (await client.put("/api/v1/tenants/me/channels/PHONE", headers=h, json={"on": False})).status_code == 422
    assert (await client.post("/api/v1/tenants/me/channels/request", headers=h, json={"channel": "WHATSAPP"})).status_code == 409
    soon = await client.post("/api/v1/tenants/me/channels/request", headers=h, json={"channel": "RCS"})
    assert soon.status_code == 200 and "prévenu" in mails[-1]["subject"] and "Bob en RCS" in mails[-1]["subject"]
    assert (await client.post("/api/v1/tenants/me/channels/request", headers=h, json={"channel": "FAX"})).status_code == 422
    agency.bob_plan = "PHONE"
    await db_session.commit()
    assert (await client.put("/api/v1/tenants/me/channels/WHATSAPP", headers=h, json={"on": True})).status_code == 403
    add = await client.post("/api/v1/tenants/me/channels/request", headers=h, json={"channel": "WHATSAPP"})
    assert add.status_code == 200 and "ajout de canal" in mails[-1]["subject"]
    assert "Rien n'est facturé" in add.json()["message"]


@pytest.mark.asyncio
async def test_whatsapp_off_records_without_bob_and_no_followups(client, db_session, monkeypatch):
    shop = await _shop(db_session)
    shop.channels_off = ["WHATSAPP"]
    await db_session.commit()
    with LLM("ne doit pas répondre") as llm:
        r = await client.post("/webhooks/whatsapp", json=customer_payload(shop.pnid, "33612000001"))
    assert r.json() == {"status": "received_channel_off"} and llm.call_count == 0
    from app.models.followup_settings import TenantFollowupSettings

    db_session.add(TenantFollowupSettings(tenant_id=shop.id, enabled=True))
    await db_session.commit()
    seen = []

    async def eligible(*a, **k):
        seen.append(1)
        return []

    monkeypatch.setattr(followup_service, "find_eligible_conversations", eligible)
    assert await followup_service.run_followups_for_tenant(db_session, shop.id) == 0 and seen == []
    shop.channels_off = []
    await db_session.commit()
    await followup_service.run_followups_for_tenant(db_session, shop.id)
    assert seen == [1]
    shop.channels_off, shop.bob_plan = [], "PHONE"
    await db_session.commit()
    with LLM("ne doit pas répondre") as llm:
        r = await client.post("/webhooks/whatsapp", json=customer_payload(shop.pnid, "33612000002"))
    assert r.json() == {"status": "received_channel_off"} and llm.call_count == 0


@pytest.mark.asyncio
async def test_superadmin_sets_the_bob_plan(client, db_session):
    agency = await _setup(db_session)
    url = f"/api/v1/superadmin/tenants/{agency.id}/bob-plan"
    assert (await client.put(url, json={"bob_plan": "PHONE"}, headers=await member(db_session, "TECH"))).status_code == 403
    billing = await member(db_session, "BILLING")
    assert (await client.put(url, json={"bob_plan": "FAX"}, headers=billing)).status_code == 422
    r = await client.put(url, json={"bob_plan": "PHONE"}, headers=billing)
    assert r.status_code == 200 and r.json()["bob_plan"] == "PHONE"
    await db_session.refresh(agency)
    assert agency.bob_plan == "PHONE"
    h = await _login(client, agency)
    assert (await client.get("/api/v1/tenants/me", headers=h)).json()["channels"] == ["PHONE"]


@pytest.mark.asyncio
async def test_phone_requires_its_channel_and_phone_only_hides_whatsapp(client, db_session):
    agency = await _setup(db_session)
    agency.bob_plan = "WHATSAPP"
    await db_session.commit()
    assert not va.available(agency)
    r = await _post(client, "contexte", {"agence_id": str(agency.id), "appel_id": "x1", "appelant": CALLER})
    assert r.json()["plafond_atteint"] is True  # message de secours, pas d'IA
    agency.bob_plan = "PHONE"
    await db_session.commit()
    ctx = (await _post(client, "contexte", {"agence_id": str(agency.id), "appel_id": "x2", "appelant": CALLER})).json()
    assert ctx["plafond_atteint"] is False and ctx["whatsapp_texte"] is None and "WhatsApp" not in ctx["message_secours"]
    onb = (await client.get("/api/v1/tenants/me/onboarding", headers=await _login(client, agency))).json()
    assert onb["steps"][0]["key"] == "phone" and onb["steps"][0]["done"] is True
    assert onb["steps"][-1]["tab"] == "telephone" and all(s["key"] != "whatsapp" for s in onb["steps"])


@pytest.mark.asyncio
async def test_known_caller_and_shared_customer_file(client, db_session):
    agency = await _setup(db_session)
    ctx = (await _post(client, "contexte", {"agence_id": str(agency.id), "appel_id": "k1", "appelant": CALLER})).json()
    assert ctx["client_connu"] is False and "ne lui lis rien" not in ctx["instructions"]
    customer = Customer(tenant_id=agency.id, whatsapp_number=CALLER.lstrip("+"), acquisition_source="WHATSAPP")
    db_session.add(customer)
    await db_session.commit()
    ctx = (await _post(client, "contexte", {"agence_id": str(agency.id), "appel_id": "k2", "appelant": CALLER})).json()
    assert ctx["client_connu"] is True and "ne lui lis rien" in ctx["instructions"]
    other = await _setup(db_session)
    db_session.add_all([PhoneCall(tenant_id=agency.id, customer_id=customer.id, call_ref="k3", caller=CALLER,
                                  started_at=datetime.now(timezone.utc), ended_at=datetime.now(timezone.utc), outcome="RDV_PRIS", summary="Visite du T3.")])
    await db_session.commit()
    h = await _login(client, agency)
    calls = (await client.get(f"/api/v1/telephone/client/{customer.id}", headers=h)).json()["calls"]
    assert [c["summary"] for c in calls] == ["Visite du T3."] and "transcript" not in calls[0]
    assert (await client.get(f"/api/v1/telephone/client/{customer.id}", headers=await _login(client, other))).json()["calls"] == []


def test_whatsapp_bob_knows_the_last_call_summary():
    msgs = [Message(sender=MessageSender.CUSTOMER, content="Bonjour", message_type="text"),
            Message(sender=MessageSender.SYSTEM, content="Appel décroché par Bob : visite jeudi.", message_type="phone_call"),
            Message(sender=MessageSender.SYSTEM, content="autre trace", message_type="note")]
    out = _history_to_anthropic_messages(msgs)
    assert out[-1] == {"role": "assistant", "content": "[Note interne, ne pas recopier] Appel décroché par Bob : visite jeudi."}
    assert len(out) == 2


def test_speakable_whatsapp_text():
    assert va.speakable("+33744177430") == "07 44 17 74 30"
    assert va.speakable("07.44.17.74.30") == "07 44 17 74 30"
    assert va.speakable("le même numéro que celui que vous venez d'appeler") == "le même numéro que celui que vous venez d'appeler"
    assert va.speakable("  ") is None and va.speakable(None) is None
    assert len(va.speakable("x" * 300)) == 120


@pytest.fixture
def journal(db_session, monkeypatch):
    import app.core.database as database

    monkeypatch.setattr(database, "AsyncSessionLocal", async_sessionmaker(bind=db_session.bind, expire_on_commit=False, class_=AsyncSession))


async def _rows(db):
    return (await db.execute(select(CallboxExchange).order_by(CallboxExchange.at.desc()).execution_options(populate_existing=True))).scalars().all()


@pytest.mark.asyncio
async def test_exchange_journal_keeps_200_without_ids(db_session, journal, monkeypatch):
    monkeypatch.setattr(va, "LOG_KEEP", 3)
    tid = uuid.uuid4()
    for i in range(5):
        await va.log_exchange("OUT", "PUT", f"/agences/{tid}", tenant_id=tid, status=200, ms=i)
    rows = await _rows(db_session)
    assert len(rows) == 3 and all(str(tid) not in r.path for r in rows) and rows[0].path == "/agences/…"
    await va.log_exchange("OUT", "GET", "/sante", status=401, error="x" * 400)
    assert len((await _rows(db_session))[0].error) == 160


@pytest.mark.asyncio
async def test_refused_signature_is_logged_with_its_reason(client, db_session, journal):
    agency = await _setup(db_session)
    payload = {"agence_id": str(agency.id), "appel_id": "z"}
    assert (await _post(client, "contexte", payload, secret="t" * 64)).status_code == 401
    assert (await _post(client, "contexte", payload, ts=int(time.time()) - 3600)).status_code == 401
    rows = await _rows(db_session)
    assert [r.direction for r in rows] == ["IN", "IN"] and all(r.status == 401 for r in rows)
    assert "signature" in rows[1].error.lower() and "horloge" in rows[0].error.lower()
    assert (await _post(client, "contexte", payload)).status_code == 200
    assert (await _rows(db_session))[0].status == 200


@pytest.mark.asyncio
async def test_health_and_superadmin_journal(client, db_session, journal, monkeypatch):
    answers = {"code": 200}

    async def fake(method, path, payload=None, tenant_id=None):
        return answers["code"], {}

    monkeypatch.setattr(va, "_callbox", fake)
    tech = await member(db_session, "TECH")
    assert (await client.post("/api/v1/superadmin/telephone/sante", headers=tech)).json()["ok"] is True
    answers["code"] = 404
    r = (await client.post("/api/v1/superadmin/telephone/sante", headers=tech)).json()
    assert r["ok"] is False and "1.1" in r["message"]
    answers["code"] = 402
    assert "paiement" in (await client.post("/api/v1/superadmin/telephone/sante", headers=tech)).json()["message"]
    assert (await client.post("/api/v1/superadmin/telephone/sante", headers=await member(db_session, "MARKETING"))).status_code == 403
    await va.log_exchange("OUT", "PUT", f"/agences/{uuid.uuid4()}", status=402, ms=80, error="Compte bloqué")
    j = (await client.get("/api/v1/superadmin/telephone/journal", headers=tech)).json()
    assert j["rows"][0]["status"] == 402 and j["url"] == "https://api.callbox-ai.com/api/bob"
    monkeypatch.setattr(va.get_settings(), "bob_callbox_secret", "")
    assert "absent" in (await va.health())["message"]


@pytest.mark.asyncio
async def test_ready_email_only_on_the_switch_to_active(db_session, mails, monkeypatch):
    agency = await _setup(db_session, active=False)
    agent = (await db_session.execute(select(PhoneAgent).where(PhoneAgent.tenant_id == agency.id))).scalar_one()
    agent.active, agent.status = True, "EN_PREPARATION"
    replies = [{"statut": "EN_PREPARATION", "numero_renvoi": None},
               {"statut": "ACTIF", "numero_renvoi": "+33481000000", "numero_renvoi_texte": "04 81 00 00 00"},
               {"statut": "ACTIF", "numero_renvoi": "+33481000000", "numero_renvoi_texte": "04 81 00 00 00"}]

    async def fake(method, path, payload=None, tenant_id=None):
        return 200, replies.pop(0)

    monkeypatch.setattr(va, "_callbox", fake)
    await va.sync(db_session, agency, agent)
    assert mails == []
    await va.sync(db_session, agency, agent)
    assert len(mails) == 1 and mails[0]["subject"] == "Bob au téléphone : votre numéro de renvoi est prêt"
    assert "04 81 00 00 00" in mails[0]["body"] and mails[0]["to"] == agency.email
    await va.sync(db_session, agency, agent)
    assert len(mails) == 1


def test_dashboard_superadmin_and_contract():
    dash = (ROOT / "static/dashboard/index.html").read_text()
    for needle in ('id="bob-channels"', "function loadChannels", "function applyChannels", "applyChannels(t.channels)",
                   "/api/v1/tenants/me/channels/request", "function loadCustomerCalls", 'id="customer-calls"',
                   'hasChannel("WHATSAPP")', ".channel-off"):
        assert needle in dash, needle
    sa = (ROOT / "static/superadmin/index.html").read_text()
    for needle in ('id="voice-link"', "function loadVoiceLink", "/api/v1/superadmin/telephone/sante", 'id="sh-bobplan"',
                   '["bob-plan", { bob_plan: bobPlan }]'):
        assert needle in sa, needle
    spec = (ROOT.parent / "docs/callboxai/bob-callboxai-openapi-v1.yaml").read_text()
    assert "version: 1.1.0" in spec and "  /sante:" in spec and "https://api.callbox-ai.com/api/bob" in spec
    assert "client_connu" in spec
