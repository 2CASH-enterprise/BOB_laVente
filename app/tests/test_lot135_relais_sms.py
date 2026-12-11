"""
Lot 135 — relais SMS (décisions du 09/12) : quand WhatsApp est impossible, Bob prévient par SMS (API SMS d'Orange)
avant l'e-mail. Messages de service seulement, textes fixes d'un seul SMS (alphabet GSM), un SMS par moment et par
objet, plafonds, heures calmes, interrupteur SMS_RELAY, journal sans texte ni numéro.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.database import Base
from app.models.conversation import Message
from app.models.delivery import Delivery, DeliveryStatus
from app.models.order import Order, OrderStatus
from app.models.sms_message import SmsMessage
from app.services import appointment_service, delivery_notice, order_reminders, sms_relay
from app.tests.test_lot53_courtier import _conversation
from app.tests.test_lot106_restaurant import _resto
from app.tests.test_lot108_tables_rappels import _phone, _table
from app.tests.test_lot89_connecteur_naomy import naomy_env  # noqa: F401 — fixture
from app.tests.test_lot92_assistant import assistant_env  # noqa: F401 — fixture

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)  # mercredi midi à Abidjan (UTC+0)


@pytest.fixture
def sms(monkeypatch):
    """Relais allumé pour toutes les boutiques, identifiants factices, envois enregistrés (aucun appel à Orange)."""
    s = get_settings()
    for key, value in {"sms_relay": "on", "orange_sms_client_id": "id", "orange_sms_client_secret": "secret",
                       "orange_sms_senders": "CI=2250000,CM=2370000", "sms_monthly_cap_per_shop": 100,
                       "sms_monthly_cap_total": 2000}.items():
        monkeypatch.setattr(s, key, value)
    sent = []

    async def fake(country, phone, text):
        sent.append({"country": country, "phone": phone, "text": text})
        return True, None

    monkeypatch.setattr(sms_relay, "orange_send", fake)
    return sent


# ---------------------------------------------------------------- textes

LONG = "Maquis Le Grand Palais des Saveurs de Cocody Angré Huitième Tranche"
VALUES = {"ref": "5F3A2B1C", "table": " à la table 12", "total": "125 000 XOF", "pay": "https://agenc-ai.com/bob/c/ABCDEFGHIJ",
          "when": "demain, mercredi 9 décembre à 19 h 30", "party": " pour 12 personnes", "hour": "19 h 30",
          "contract": "votre contrat d'assurance habitation", "date": "mercredi 9 décembre 2026"}


@pytest.mark.parametrize("key", sorted(sms_relay.TEXTS))
@pytest.mark.parametrize("tu", [False, True])
def test_every_text_is_one_gsm_sms_even_with_a_long_name(key, tu):
    text = sms_relay.render(key, tu, wa="wa.me/2250700000001", shop=LONG, **VALUES)
    assert sms_relay.length(text) <= 160
    assert all(c in sms_relay.GSM_BASIC or c in sms_relay.GSM_EXTENDED for c in text)
    if key == "payment":
        assert text.endswith("https://agenc-ai.com/bob/c/ABCDEFGHIJ")  # le lien de paiement n'est jamais coupé
    else:
        assert text.endswith("wa.me/2250700000001")  # rouvrir WhatsApp avec la boutique
    assert text.startswith(LONG[:12])


def test_gsm_replaces_what_would_double_the_price():
    assert sms_relay.gsm("Fête à Côte d'Ivoire — « ça » … 🍗") == 'Fete à Cote d\'Ivoire - " ca " ...'
    assert sms_relay.length("{x}") == 5  # caractères d'extension : 2 chacun


def test_only_open_countries_get_sms(sms):
    assert sms_relay.country_of("+225 07 01 02 03 04") == "CI" and sms_relay.country_of("237699001122") == "CM"
    assert sms_relay.country_of("+33 6 12 34 56 78") is None and sms_relay.country_of("225") is None


def test_merchant_alert_text():
    text = sms_relay.merchant_text("🛒 Nouvelle commande — Awa : 2 poulets braisés. Livraison · Cocody\nVendu ?")
    assert text.startswith("Bob : Nouvelle commande - Awa") and "Cocody" in text and "Vendu" not in text
    assert text.endswith("/bob/dashboard/") and sms_relay.length(text) <= 160


# ---------------------------------------------------------------- envoi et garde-fous

@pytest.mark.asyncio
async def test_switch_credentials_demo_and_pause(db_session, sms, monkeypatch):
    tenant = await _resto(db_session)
    customer, _ = await _conversation(db_session, tenant)
    args = (db_session, tenant, customer.whatsapp_number, "ready", "r:1", "Texte", NOW)
    monkeypatch.setattr(get_settings(), "sms_relay", "")
    assert not await sms_relay.send(*args)
    monkeypatch.setattr(get_settings(), "sms_relay", str(uuid.uuid4()))  # essai sur une autre boutique
    assert not await sms_relay.send(*args)
    monkeypatch.setattr(get_settings(), "sms_relay", str(tenant.id))
    monkeypatch.setattr(get_settings(), "orange_sms_client_secret", "")
    assert not await sms_relay.send(*args)
    monkeypatch.setattr(get_settings(), "orange_sms_client_secret", "secret")
    tenant.is_demo = True
    assert not await sms_relay.send(*args)
    tenant.is_demo = False
    tenant.prereg_at = NOW  # pré-inscrit, accès pas encore ouvert : Bob est en pause
    assert not await sms_relay.send(*args)
    tenant.prereg_at = None
    assert not await sms_relay.send(db_session, tenant, "+33612345678", "ready", "r:2", "Texte", NOW)  # pays fermé
    assert sms == []
    assert await sms_relay.send(*args)
    assert len(sms) == 1 and sms[0]["country"] == "CI"


@pytest.mark.asyncio
async def test_one_sms_per_reference_logged_without_text_or_number(db_session, sms):
    tenant = await _resto(db_session)
    customer, conversation = await _conversation(db_session, tenant)
    for _ in range(2):
        assert await sms_relay.send(db_session, tenant, customer.whatsapp_number, "ready", "ready:abc", "Bonjour", NOW,
                                    conversation)
    await db_session.commit()
    assert len(sms) == 1
    row = (await db_session.execute(select(SmsMessage))).scalar_one()
    assert (row.ref, row.kind, row.country, row.status, row.segments) == ("ready:abc", "ready", "CI", "SENT", 1)
    assert customer.whatsapp_number not in str(row.__dict__) and "Bonjour" not in str(row.__dict__)
    note = (await db_session.execute(select(Message).where(Message.message_type == "sms"))).scalar_one()
    assert note.content == "📱 SMS envoyé : Bonjour"


@pytest.mark.asyncio
async def test_a_failure_is_logged_and_retried_later(db_session, sms, monkeypatch):
    tenant = await _resto(db_session)
    customer, _ = await _conversation(db_session, tenant)

    async def down(country, phone, text):
        return False, "Orange a répondu 503"

    monkeypatch.setattr(sms_relay, "orange_send", down)
    assert not await sms_relay.send(db_session, tenant, customer.whatsapp_number, "ready", "ready:x", "T", NOW)
    row = (await db_session.execute(select(SmsMessage))).scalar_one()
    assert row.status == "FAILED" and row.error == "Orange a répondu 503"
    assert await sms_relay.used_this_month(db_session, tenant.id, NOW) == 0  # un échec ne compte pas
    monkeypatch.undo()


@pytest.mark.asyncio
async def test_quiet_hours_and_monthly_caps(db_session, sms, monkeypatch):
    tenant = await _resto(db_session)
    customer, _ = await _conversation(db_session, tenant)
    night = NOW.replace(hour=22)
    assert not await sms_relay.send(db_session, tenant, customer.whatsapp_number, "payment", "p:1", "T", night)
    assert await sms_relay.send(db_session, tenant, customer.whatsapp_number, "ready", "p:2", "T", night,
                                respect_quiet=False)  # commande en cours : même le soir
    assert sms_relay.quiet(tenant, NOW.replace(hour=7)) and not sms_relay.quiet(tenant, NOW.replace(hour=8))
    monkeypatch.setattr(get_settings(), "sms_monthly_cap_per_shop", 2)
    assert await sms_relay.send(db_session, tenant, customer.whatsapp_number, "ready", "p:3", "T", NOW)
    assert not await sms_relay.send(db_session, tenant, customer.whatsapp_number, "ready", "p:4", "T", NOW)
    other = await _resto(db_session)
    other_customer, _ = await _conversation(db_session, other)
    monkeypatch.setattr(get_settings(), "sms_monthly_cap_total", 2)
    assert not await sms_relay.send(db_session, other, other_customer.whatsapp_number, "ready", "p:5", "T", NOW)
    assert len(sms) == 2
    assert await sms_relay.used_this_month(db_session, None, NOW + timedelta(days=30)) == 0  # nouveau mois


# ---------------------------------------------------------------- branchements

async def _ready_order(db, tenant, customer, fulfillment="PICKUP"):
    order = Order(tenant_id=tenant.id, customer_id=customer.id, status=OrderStatus.PENDING, total_amount=4500,
                  currency="XOF", fulfillment=fulfillment, created_by="IA")
    db.add(order)
    await db.flush()
    delivery = Delivery(tenant_id=tenant.id, order_id=order.id, status=DeliveryStatus.READY)
    db.add(delivery)
    await db.commit()
    return order, delivery


@pytest.mark.asyncio
async def test_order_ready_goes_by_sms_before_email(db_session, sms):
    tenant = await _resto(db_session)
    await _phone(db_session, tenant)
    customer, conversation = await _conversation(db_session, tenant)  # n'a pas écrit : WhatsApp impossible
    customer.email = "awa@example.ci"
    order, delivery = await _ready_order(db_session, tenant, customer)
    order.conversation_id = conversation.id
    mails = []
    result = await delivery_notice.notify(db_session, tenant, order, delivery, "u1", now=NOW,
                                          send_email=lambda **m: mails.append(m) or True)
    assert result == {"step": "READY", "channel": "SMS"} and mails == [] and delivery.ready_notified_at == NOW
    late_order, late = await _ready_order(db_session, tenant, customer)  # commande prête à 22 h : on prévient quand même
    assert (await delivery_notice.notify(db_session, tenant, late_order, late, "u1", now=NOW.replace(hour=22),
                                         send_email=lambda **m: False))["channel"] == "SMS"
    assert sms[0]["text"] == (f"Chez Tante Awa : votre commande {str(order.id)[:8].upper()} vous attend, vous pouvez venir "
                              "la chercher. Écrivez-nous : wa.me/2250700000001")


@pytest.mark.asyncio
async def test_without_the_relay_the_email_stays(db_session, sms, monkeypatch):
    monkeypatch.setattr(get_settings(), "sms_relay", "")
    tenant = await _resto(db_session)
    customer, _ = await _conversation(db_session, tenant)
    customer.email = "awa@example.ci"
    order, delivery = await _ready_order(db_session, tenant, customer, "DELIVERY")
    result = await delivery_notice.notify(db_session, tenant, order, delivery, "u1", now=NOW, send_email=lambda **m: True)
    assert result["channel"] == "EMAIL" and sms == []


@pytest.mark.asyncio
async def test_shipped_and_delivered_by_sms(db_session, sms):
    tenant = await _resto(db_session)
    customer, _ = await _conversation(db_session, tenant)
    order, delivery = await _ready_order(db_session, tenant, customer, "DELIVERY")
    delivery.status, delivery.ready_notified_at = DeliveryStatus.IN_TRANSIT, NOW
    shipped = await delivery_notice.notify(db_session, tenant, order, delivery, "u1", now=NOW, send_email=lambda **m: False)
    delivery.status = DeliveryStatus.DELIVERED
    delivered = await delivery_notice.notify(db_session, tenant, order, delivery, "u1", now=NOW, send_email=lambda **m: False)
    assert shipped["channel"] == delivered["channel"] == "SMS"
    assert "est en route" in sms[0]["text"] and "a été livrée" in sms[1]["text"]


@pytest.mark.asyncio
async def test_unpaid_order_reminder_by_sms_with_the_pay_link(db_session, sms):
    from app.tests.test_lot63_relances_commandes import NOW as LOT63_NOW
    from app.tests.test_lot63_relances_commandes import _customer, _order, _recorder, _shop

    tenant = await _shop(db_session)
    customer = await _customer(db_session, tenant)  # sans e-mail, sans conversation récente
    order = await _order(db_session, tenant, customer, hours_ago=4)
    sent, send_email, send_whatsapp = _recorder()
    report = await order_reminders.run_for_tenant(db_session, tenant, LOT63_NOW, send_email, send_whatsapp,
                                                  send_template=_no_template)
    assert report["sms"] == 1 and order.last_reminder_channel == "SMS" and sent["email"] == []
    assert "attend son paiement. Payer : https://" in sms[0]["text"] and f"/c/{order.pay_code}" in sms[0]["text"]
    customer.marketing_consent_withdrawn_at = LOT63_NOW  # désinscrit : ni e-mail ni SMS de relance
    second = await _order(db_session, tenant, customer, hours_ago=4)
    await order_reminders.run_for_tenant(db_session, tenant, LOT63_NOW, send_email, send_whatsapp, send_template=_no_template)
    assert second.last_reminder_channel == "NONE" and len(sms) == 1


async def _no_template(*args, **kwargs):
    return False


@pytest.mark.asyncio
async def test_table_reminder_by_sms_and_no_email():
    from app.workers import appointment_reminders

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as db:
        tenant = await _resto(db)
        customer, conversation = await _conversation(db, tenant)
        customer.email = "awa@example.ci"
        db.add(_table(NOW + timedelta(hours=1, minutes=45), NOW - timedelta(days=1), tenant_id=tenant.id,
                      customer_id=customer.id, conversation_id=conversation.id))
        await db.commit()
    settings = get_settings()
    saved = {k: getattr(settings, k) for k in ("sms_relay", "orange_sms_client_id", "orange_sms_client_secret")}
    sent, emails = [], []

    async def fake(country, phone, text):
        sent.append(text)
        return True, None

    original = sms_relay.orange_send
    try:
        settings.sms_relay, settings.orange_sms_client_id, settings.orange_sms_client_secret = "on", "id", "secret"
        sms_relay.orange_send = fake
        reports = [await appointment_reminders.send_due_reminders(
            session_factory=factory, now=NOW + timedelta(minutes=minutes), send=lambda **m: emails.append(m) or True,
            send_template=_no_template) for minutes in (0, 15)]
    finally:
        sms_relay.orange_send = original
        for key, value in saved.items():
            setattr(settings, key, value)
    assert len(sent) == 1 and emails == [] and [r["sms"] for r in reports] == [1, 0]  # marqué fait : plus d'essai
    assert sent[0].startswith("Chez Tante Awa : votre table pour 4 personnes vous attend aujourd'hui à 13 h 45.")
    await engine.dispose()


@pytest.mark.asyncio
async def test_appointment_confirmation_from_the_dashboard_by_sms(db_session, sms):
    tenant = await _resto(db_session)
    customer, conversation = await _conversation(db_session, tenant)
    notified, error, channel = await appointment_service.notify_customer(
        db_session, tenant, conversation, customer, "Votre rendez-vous est confirmé.", "u1", "appointment_confirmed",
        subject="Confirmé", sms=("confirmed", "rdvok:1", {"when": "le jeudi 10 décembre à 10 h"}))
    assert (notified, error, channel) == (True, None, "SMS")
    assert sms[0]["text"].startswith("Chez Tante Awa : votre rendez-vous est confirmé le jeudi 10 décembre à 10 h.")


@pytest.mark.asyncio
async def test_merchant_alert_by_sms_then_email(client, db_session, assistant_env, sms):
    from app.services import merchant_assistant as ma
    from app.tests.test_lot92_assistant import NOW as LOT92_NOW
    from app.tests.test_lot92_assistant import Sent, _linked

    _, email, _, connection = await _linked(client, db_session)
    alert = ma.queue(db_session, connection, "🛒 Nouvelle commande — Awa : 2 poulets braisés\nVendu ?", kind="ALERT",
                     ref="vente:x", fallback_subject="Nouvelle commande", now=LOT92_NOW)
    await db_session.commit()
    report = await ma.send_outbox(db_session, LOT92_NOW, sender=Sent(409), mailer=assistant_env.mails)
    assert report["sms"] == 1 and alert.status == "SMS"
    assert sms[0]["phone"] == connection.confirmation_number == "+2250701020312"
    assert sms[0]["text"].startswith("Bob : Nouvelle commande - Awa : 2 poulets braisés")
    assert [m["to"] for m in assistant_env.mails.sent] == [email]  # l'e-mail part aussi, avec le détail


@pytest.mark.asyncio
async def test_monitoring_light(db_session, sms, monkeypatch):
    from app.services.monitoring_status import sms_check

    settings = get_settings()
    check = await sms_check(db_session, NOW, settings)
    assert check["status"] == "ok" and check["detail"] == "0 SMS ce mois-ci sur 2000"
    monkeypatch.setattr(settings, "sms_relay", "")
    assert (await sms_check(db_session, NOW, settings))["status"] == "idle"
    monkeypatch.setattr(settings, "orange_sms_client_id", "")
    assert "Non configuré" in (await sms_check(db_session, NOW, settings))["detail"]
    assert (await db_session.execute(select(func.count(SmsMessage.id)))).scalar_one() == 0


@pytest.mark.asyncio
async def test_orange_request_shape(monkeypatch):
    """Jeton OAuth (client_credentials), puis envoi vers le numéro d'envoi du pays, avec le nom d'expéditeur validé."""
    import json

    import httpx

    s = get_settings()
    for key, value in {"orange_sms_client_id": "id", "orange_sms_client_secret": "secret",
                       "orange_sms_senders": "CI=2250000", "orange_sms_sender_name": "AgenCAI"}.items():
        monkeypatch.setattr(s, key, value)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/oauth/v3/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(201, json={"outboundSMSMessageRequest": {}})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(sms_relay, "_token", {"value": None, "until": 0.0})
    assert await sms_relay.orange_send("CI", "+225 07 01 02 03 04", "Bonjour") == (True, None)
    token, message = calls
    assert token.headers["authorization"].startswith("Basic ") and b"grant_type=client_credentials" in token.content
    assert str(message.url) == "https://api.orange.com/smsmessaging/v1/outbound/tel%3A%2B2250000/requests"
    assert message.headers["authorization"] == "Bearer tok"
    assert json.loads(message.content) == {"outboundSMSMessageRequest": {
        "address": "tel:+2250701020304", "senderAddress": "tel:+2250000", "senderName": "AgenCAI",
        "outboundSMSTextMessage": {"message": "Bonjour"}}}
    assert await sms_relay.orange_send("CI", "+2250701020304", "Encore") == (True, None)
    assert len(calls) == 3  # jeton gardé jusqu'à son expiration
