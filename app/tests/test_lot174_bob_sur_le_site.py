"""
Lot 174 (29/12, maquette « Lot U » validée par Thérèse) — « Bob sur votre site » : la fenêtre de discussion du site de
l'agence, branchée sur le même Bob (outils, règles, fiche client). Jamais d'ouverture automatique, aucun cookie,
coordonnées seulement pour une visite (avec accord), conversations anonymes effacées après 30 jours.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.agents.dependency import get_llm_client
from app.main import app
from app.models.appointment_request import AppointmentRequest
from app.models.conversation import Conversation, ConversationStatus, Message, MessageSender
from app.models.customer import Customer
from app.models.site_widget import SiteWidget
from app.services import booking, channels, site_chat
from app.services.local_time import tenant_zone
from app.tests.fakes import FakeLLMClient, text_response, tool_use_response
from app.tests.test_lot140_immo100 import mails  # noqa: F401 — fixture
from app.tests.test_lot170_bob_au_telephone import _login, _setup
from app.tests.test_lot170_bob_au_telephone import _secret  # noqa: F401 — fixture autouse

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://www.lumiere-immo.fr"
V1, V2 = "visiteurAAAAAAAAAAAA01", "visiteurBBBBBBBBBBBB02"


@pytest.fixture
def llm():
    def use(responses):
        app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient(responses)

    yield use
    app.dependency_overrides.pop(get_llm_client, None)


async def _widget(db, agency, origins=("lumiere-immo.fr", "www.lumiere-immo.fr")):
    w = await site_chat.ensure_widget(db, agency)
    w.origins = list(origins)
    await db.commit()
    return w


def _h(origin=SITE):
    return {"Origin": origin}


@pytest.mark.asyncio
async def test_config_only_on_allowed_sites(client, db_session):
    agency = await _setup(db_session)
    w = await _widget(db_session, agency)
    r = await client.get(f"/api/v1/site/{w.key}/config", headers=_h())
    body = r.json()
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == SITE
    assert body["title"] == "Bob · l'assistant IA" and body["greeting"].startswith("Bonjour, je suis Bob, l'assistant IA de ")
    assert body["privacy"].endswith("/legal/privacy.html#site") and "set-cookie" not in r.headers
    await db_session.refresh(w)
    assert w.seen_host == "www.lumiere-immo.fr" and w.seen_at is not None
    refused = await client.get(f"/api/v1/site/{w.key}/config", headers=_h("https://copie-du-site.fr"))
    assert refused.status_code == 403 and "access-control-allow-origin" not in refused.headers
    assert (await client.get(f"/api/v1/site/{w.key}/config")).status_code == 403  # sans Origin
    # lot 174 b : essai depuis l'espace agence (même adresse : pas d'Origin, seulement la page d'où vient la requête)
    same = await client.get(f"/api/v1/site/{w.key}/config", headers={"Referer": "https://immo100.fr/espace/dashboard/"})
    assert same.status_code == 200
    assert (await client.get(f"/api/v1/site/{w.key}/config", headers={"Referer": "https://autre.fr/page"})).status_code == 403
    assert (await client.get("/api/v1/site/inconnue/config", headers=_h())).status_code == 404
    assert (await client.get(f"/api/v1/site/{w.key}/config", headers=_h("https://immo100.fr"))).status_code == 200  # essai
    pre = await client.options(f"/api/v1/site/{w.key}/messages", headers=_h())
    assert pre.status_code == 204 and "POST" in pre.headers["access-control-allow-methods"]
    assert (await client.options(f"/api/v1/site/{w.key}/messages", headers=_h("https://evil.example"))).status_code == 403
    agency.channels_off = ["SITE"]
    await db_session.commit()
    assert (await client.get(f"/api/v1/site/{w.key}/config", headers=_h())).status_code == 503
    agency.channels_off, agency.bob_plan = [], "WHATSAPP"
    await db_session.commit()
    assert (await client.get(f"/api/v1/site/{w.key}/config", headers=_h())).status_code == 503


@pytest.mark.asyncio
async def test_visitor_talks_to_the_same_bob(client, db_session, llm):
    agency = await _setup(db_session)
    w = await _widget(db_session, agency)
    llm([text_response("Nous avons un **T3** à la Croix-Rousse.")])
    r = await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V1, "text": "Un T3 ?"})
    body = r.json()
    assert r.status_code == 200 and body["replies"] == [{"type": "text", "text": "Nous avons un T3 à la Croix-Rousse."}]
    assert body["form"] is None and body["last_id"]
    customer = (await db_session.execute(select(Customer).where(Customer.site_visitor == V1))).scalar_one()
    assert customer.whatsapp_number == f"site:{V1}" and customer.acquisition_source == "SITE"
    conv = (await db_session.execute(select(Conversation).where(Conversation.customer_id == customer.id))).scalar_one()
    assert conv.channel == "SITE"
    msgs = (await db_session.execute(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at))).scalars().all()
    assert [m.sender for m in msgs] == [MessageSender.AI, MessageSender.CUSTOMER, MessageSender.AI]
    assert msgs[0].content == site_chat.greeting(agency)  # l'accueil (IA) gardé : pas de seconde présentation
    assert (await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": "court", "text": "x"})).status_code == 422
    assert (await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(),
                              json={"visitor": V1, "text": "x" * 1001})).status_code == 422


@pytest.mark.asyncio
async def test_visit_asks_contact_through_the_form_then_books(client, db_session, llm, mails):
    agency = await _setup(db_session)
    w = await _widget(db_session, agency)
    settings = await booking.load_settings(db_session, agency.id)
    [slot] = await booking.free_slots(db_session, agency, settings, tenant_zone(agency), datetime.now(timezone.utc), limit=1)
    ask = tool_use_response("request_appointment", {"kind": "VISITE", "slot": booking.slot_id(slot)})
    llm([ask, text_response("Remplissez le petit formulaire pour confirmer.")])
    r = (await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V1, "text": "Jeudi 10 h"})).json()
    assert r["form"] == "contact"
    assert (await db_session.execute(select(AppointmentRequest))).scalars().all() == []
    bad = await client.post(f"/api/v1/site/{w.key}/contact", headers=_h(),
                            json={"visitor": V1, "first_name": "Sophie", "contact": "06 12 34 56 78", "consent": False})
    assert bad.status_code == 422 and "Cochez" in bad.json()["detail"]
    bad = await client.post(f"/api/v1/site/{w.key}/contact", headers=_h(),
                            json={"visitor": V1, "first_name": "Sophie", "contact": "pas un contact", "consent": True})
    assert bad.status_code == 422
    ok = await client.post(f"/api/v1/site/{w.key}/contact", headers=_h(),
                           json={"visitor": V1, "first_name": "Sophie", "contact": "06 12 34 56 78", "consent": True})
    assert ok.json() == {"ok": True}
    customer = (await db_session.execute(select(Customer).where(Customer.site_visitor == V1))).scalar_one()
    assert customer.whatsapp_number == "33612345678" and customer.first_name == "Sophie"
    llm([ask, text_response("C'est réservé.")])
    r = (await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V1, "text": "C'est fait"})).json()
    assert r["form"] is None and [x["type"] for x in r["replies"]] == ["text", "note"]
    assert len((await db_session.execute(select(AppointmentRequest))).scalars().all()) == 1
    assert any("rendez-vous" in m["subject"].lower() or "visite" in m["subject"].lower() for m in mails)
    trace = (await db_session.execute(select(Message).where(Message.message_type == "site_contact"))).scalar_one()
    assert "avec l'accord d'être contacté" in trace.content


@pytest.mark.asyncio
async def test_known_number_joins_the_same_customer(client, db_session, llm):
    agency = await _setup(db_session)
    w = await _widget(db_session, agency)
    known = Customer(tenant_id=agency.id, whatsapp_number="33698765432", first_name="Paul", acquisition_source="WHATSAPP")
    db_session.add(known)
    await db_session.commit()
    known_id, agency_id, key = known.id, agency.id, w.key
    llm([text_response("Bonjour !")])
    await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V2, "text": "Bonjour"})
    await client.post(f"/api/v1/site/{w.key}/contact", headers=_h(),
                      json={"visitor": V2, "first_name": "Paul", "contact": "+33 6 98 76 54 32", "consent": True})
    db_session.expire_all()
    rows = (await db_session.execute(select(Customer).where(Customer.tenant_id == agency_id))).scalars().all()
    assert [c.id for c in rows] == [known_id] and rows[0].site_visitor == V2
    conv = (await db_session.execute(select(Conversation).where(Conversation.channel == "SITE"))).scalar_one()
    assert conv.customer_id == known_id
    llm([text_response("Re-bonjour Paul.")])
    r = await client.post(f"/api/v1/site/{key}/messages", headers=_h(), json={"visitor": V2, "text": "Toujours là ?"})
    assert r.json()["replies"][0]["text"] == "Re-bonjour Paul."


@pytest.mark.asyncio
async def test_agent_takes_over_and_the_window_polls(client, db_session, llm):
    agency = await _setup(db_session)
    w = await _widget(db_session, agency)
    llm([text_response("Bonjour")])
    first = (await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V1, "text": "Salut"})).json()
    conv = (await db_session.execute(select(Conversation).where(Conversation.channel == "SITE"))).scalar_one()
    conv.status = ConversationStatus.WAITING_HUMAN
    await db_session.commit()
    h = await _login(client, agency)
    sent = await client.post("/api/v1/messages/send", headers=h, json={"conversation_id": str(conv.id), "body": "Je suis Claire."})
    assert sent.status_code == 200 and sent.json()["status"] == "sent"
    got = (await client.get(f"/api/v1/site/{w.key}/messages", headers=_h(), params={"visitor": V1, "after": first["last_id"]})).json()
    assert got["waiting_human"] is True and [m["from"] for m in got["messages"]] == ["agent"]
    assert got["messages"][0]["text"] == "Je suis Claire."
    llm([text_response("ne doit pas répondre")])
    r = (await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V1, "text": "Merci"})).json()
    assert r["waiting_human"] is True and r["replies"] == [{"type": "text", "text": site_chat.WAITING_TEXT}]
    listed = (await client.get("/api/v1/conversations", headers=h)).json()
    assert listed[0]["channel"] == "SITE"


@pytest.mark.asyncio
async def test_never_on_whatsapp_and_no_followups():
    from app.integrations.whatsapp.client import WhatsAppClient, WhatsAppSendError

    with pytest.raises(WhatsAppSendError):
        await WhatsAppClient("123", "jeton").send_text_message(f"site:{V1}", "Bonjour")
    from app.services.handoff_service import customer_display_name

    assert customer_display_name(Customer(whatsapp_number=f"site:{V1}")) == "Visiteur du site"
    assert site_chat.is_visitor_number(f"site:{V1}") and not site_chat.is_visitor_number("33612345678")


@pytest.mark.asyncio
async def test_rate_limit_and_anonymous_purge(client, db_session, llm, monkeypatch):
    agency = await _setup(db_session)
    w = await _widget(db_session, agency)
    monkeypatch.setattr(site_chat, "PER_VISITOR_HOUR", 2)
    llm([text_response("Un"), text_response("Deux"), text_response("Trois")])
    for text in ("a", "b"):
        await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V1, "text": text})
    third = (await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V1, "text": "c"})).json()
    assert third["replies"][0]["text"] == site_chat.LIMIT_TEXT
    old = datetime.now(timezone.utc) - timedelta(days=31)
    anon = (await db_session.execute(select(Customer).where(Customer.site_visitor == V1))).scalar_one()
    anon.created_at = old
    conv = (await db_session.execute(select(Conversation).where(Conversation.customer_id == anon.id))).scalar_one()
    conv.last_message_at = old
    kept = Customer(tenant_id=agency.id, whatsapp_number=f"site:{V2}", site_visitor=V2, email="a@b.fr", created_at=old)
    recent = Customer(tenant_id=agency.id, whatsapp_number="site:recentCCCCCCCCCCC03", site_visitor="recentCCCCCCCCCCC03")
    talking = Customer(tenant_id=agency.id, whatsapp_number="site:talkingDDDDDDDDDD04", site_visitor="talkingDDDDDDDDDD04",
                       created_at=old)  # visiteur ancien, mais qui a écrit il y a 2 jours : gardé
    db_session.add_all([kept, recent, talking])
    await db_session.flush()
    db_session.add(Conversation(tenant_id=agency.id, customer_id=talking.id, channel="SITE",
                                last_message_at=datetime.now(timezone.utc) - timedelta(days=2)))
    await db_session.commit()
    assert await site_chat.purge(db_session) == 1
    left = {c.site_visitor for c in (await db_session.execute(select(Customer).where(Customer.site_visitor.is_not(None)))).scalars()}
    assert left == {V2, "recentCCCCCCCCCCC03", "talkingDDDDDDDDDD04"}
    assert (await db_session.execute(select(Conversation).where(Conversation.id == conv.id))).scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_space_settings_and_snippet(client, db_session, mails):
    agency = await _setup(db_session)
    h = await _login(client, agency)
    w = (await client.get("/api/v1/tenants/me/site-widget", headers=h)).json()
    assert w["included"] and w["enabled"] and f'data-agence="{w["key"]}"' in w["snippet"] and "/api/v1/site/bob.js" in w["snippet"]
    r = await client.put("/api/v1/tenants/me/site-widget", headers=h,
                         json={"origins": ["https://www.Lumiere-Immo.fr/biens", "lumiere-immo.fr", "pas un site"], "color": "#123abc",
                               "position": "LEFT"})
    assert r.status_code == 200 and r.json()["origins"] == ["www.lumiere-immo.fr", "lumiere-immo.fr"]
    assert r.json()["color"] == "#123ABC" and r.json()["position"] == "LEFT"
    assert (await client.put("/api/v1/tenants/me/site-widget", headers=h, json={"color": "rouge"})).status_code == 422
    assert (await client.put("/api/v1/tenants/me/site-widget", headers=h, json={"origins": ["???"]})).status_code == 422
    s = await client.post("/api/v1/tenants/me/site-widget/send", headers=h, json={"email": "web@agence.fr"})
    assert s.status_code == 200 and mails[-1]["to"] == "web@agence.fr" and w["key"] in mails[-1]["body"]
    assert (await db_session.execute(select(SiteWidget))).scalars().all()[0].key == w["key"]
    agency.bob_plan = "PHONE"
    await db_session.commit()
    assert (await client.put("/api/v1/tenants/me/site-widget", headers=h, json={})).status_code == 403
    v = channels.view(agency, phone_active=True)
    assert {r["code"]: r["state"] for r in v["channels"]}["SITE"] == "NOT_INCLUDED"


def test_script_dashboard_and_legal():
    js = (ROOT / "static/site/bob.js").read_text()
    assert "document.cookie" not in js and "localStorage" not in js and "sessionStorage" in js
    assert "autoOpen" not in js and "setTimeout(function () { if (!isOpen)" not in js  # jamais d'ouverture automatique
    assert "textContent" in js and "innerHTML = item" not in js and 'credentials: "omit"' in js
    assert "Bob est une intelligence artificielle." in js and "J'accepte que " in js
    dash = (ROOT / "static/dashboard/index.html").read_text()
    for needle in ('id="site-widget"', "function loadSiteWidget", "/api/v1/tenants/me/site-widget", "Essayer la fenêtre ici",
                   'c.channel === "SITE"', '!hasChannel("WHATSAPP") && !hasChannel("SITE")'):
        assert needle in dash, needle
    privacy = (ROOT / "static/legal/privacy.html").read_text()
    assert '<li id="site">' in privacy and "30 jours après son dernier message" in privacy
    assert "Bob sur votre site" in (ROOT / "static/legal/cgu.html").read_text()


@pytest.mark.asyncio
async def test_ip_limit_and_site_conversations_never_followed_up(client, db_session, llm, monkeypatch):
    from app.models.followup_settings import TenantFollowupSettings
    from app.services import followup_service

    agency = await _setup(db_session)
    w = await _widget(db_session, agency)
    monkeypatch.setattr(site_chat, "PER_IP_HOUR", 1)
    llm([text_response("Un"), text_response("Deux")])
    await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V1, "text": "a"})
    other = (await client.post(f"/api/v1/site/{w.key}/messages", headers=_h(), json={"visitor": V2, "text": "b"})).json()
    assert other["replies"][0]["text"] == site_chat.LIMIT_TEXT  # même adresse IP, autre visiteur
    conv = (await db_session.execute(select(Conversation).where(Conversation.channel == "SITE"))).scalar_one()
    conv.last_message_at = datetime.now(timezone.utc) - timedelta(hours=30)
    wa = Customer(tenant_id=agency.id, whatsapp_number="33600000001")
    db_session.add(wa)
    await db_session.flush()
    whatsapp = Conversation(tenant_id=agency.id, customer_id=wa.id, last_message_at=conv.last_message_at)
    db_session.add(whatsapp)
    await db_session.commit()
    rules = TenantFollowupSettings(tenant_id=agency.id, enabled=True, first_followup_hours=24, second_followup_hours=48)
    found = await followup_service.find_eligible_conversations(db_session, agency.id, rules)
    assert [c.id for c in found] == [whatsapp.id]
