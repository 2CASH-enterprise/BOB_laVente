"""
Lot 146 (21/12, validé par Thérèse) — Bob, l'assistant commercial de l'agence : annonce de pige recollée (baisse de prix,
durée, texte), motivation du vendeur, champs du mandat (jamais montrés aux clients), relances proposées et validées
par l'agent (canal autorisé seulement, délais fixes), avis de valeur DVF signé par l'agent ; aucun coût d'IA.
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.security import hash_password
from app.models.appointment_request import AppointmentRequest
from app.models.assistant import RelanceItem, Valuation
from app.models.conversation import Conversation, ConversationStatus, Message, MessageSender
from app.models.customer import Customer
from app.models.pige import DvfDepartment, DvfSale, PigeListing
from app.models.product import Product
from app.models.prospect_profile import ProspectProfile
from app.models.tenant import Tenant, TenantPlan
from app.models.user import Role, User
from app.services import pige, product_sheets, real_estate, relances, valuations

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
NOW = datetime.now(timezone.utc).replace(microsecond=0)

AD = """Appartement T3 lumineux avec balcon
Vends T3 de 68 m² au 3e étage avec ascenseur, quartier Monplaisir.
Prix : 245 000 €. DPE : D.
69008 Lyon
Tél 06 12 34 56 78"""


async def _agency(db, plan=TenantPlan.STARTER):
    email = f"a{uuid.uuid4().hex[:8]}@l146.fr"
    tenant = Tenant(name="Agence du Parc", country="FR", currency="EUR", email=email, plan=plan,
                    business_type="REAL_ESTATE", business_type_chosen_at=NOW)
    db.add(tenant)
    await db.flush()
    db.add(User(tenant_id=tenant.id, email=email, hashed_password=hash_password("x"), full_name="Julie Martin", role=Role.OWNER))
    await db.commit()
    return tenant


async def _headers(client, tenant):
    token = (await client.post("/api/v1/auth/login", data={"username": tenant.email, "password": "x"})).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def _customer(db, tenant, *, email=None, consent=False, wrote_hours_ago=None, first_name="Awa"):
    customer = Customer(tenant_id=tenant.id, whatsapp_number=f"336{uuid.uuid4().int % 10 ** 8:08d}", first_name=first_name,
                        email=email, marketing_consent=consent)
    db.add(customer)
    await db.flush()
    conversation = Conversation(tenant_id=tenant.id, customer_id=customer.id, status=ConversationStatus.ACTIVE)
    db.add(conversation)
    await db.flush()
    if wrote_hours_ago is not None:
        db.add(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.CUSTOMER, content="Bonjour",
                       created_at=NOW - timedelta(hours=wrote_hours_ago)))
    await db.commit()
    return customer, conversation


async def _appointment(db, tenant, customer, conversation, kind, days_ago, outcome=None, label="Maison Bron"):
    a = AppointmentRequest(tenant_id=tenant.id, conversation_id=conversation.id, customer_id=customer.id, kind=kind,
                           availability="jeudi", status="CONFIRMED", scheduled_at=NOW - timedelta(days=days_ago),
                           outcome=outcome, vehicle_label=label)
    db.add(a)
    await db.commit()
    return a


# --- Chasse aux mandats : l'annonce recollée --------------------------------------------------------------------

@pytest.mark.asyncio
async def test_repasted_listing_shows_the_price_drop(client, db_session):
    tenant = await _agency(db_session)
    headers = await _headers(client, tenant)
    first = await client.post("/api/v1/pige", headers=headers, json={"text": AD, "online_days": 40})
    assert first.status_code == 201 and first.json()["seen_count"] == 1
    listing = await db_session.get(PigeListing, uuid.UUID(first.json()["id"]))
    assert listing.price_history[0]["price"] == 245000.0 and listing.recheck_on == NOW.date() + timedelta(days=21)
    listing.last_seen_at = NOW - timedelta(days=10)  # recollée 10 jours plus tard
    await db_session.commit()
    again = await client.post("/api/v1/pige", headers=headers, json={"text": AD.replace("245 000", "230 000")})
    body = again.json()
    assert again.status_code == 200 and body["repasted"] and body["seen_count"] == 2
    drop = body["changes"]["price_drop"]
    assert (drop["from"], drop["to"], drop["amount"]) == (245000.0, 230000.0, 15000.0)
    assert body["price_dropped"] and body["online_days"] == 50 and body["changes"]["text_changed"]
    assert any(r.startswith("prix baissé de 15") for r in body["analysis"]["reasons"])
    assert [p["price"] for p in body["price_history"]] == [245000.0, 230000.0]
    rows = (await db_session.execute(select(PigeListing).where(PigeListing.tenant_id == tenant.id))).scalars().all()
    assert len(rows) == 1  # jamais de doublon


@pytest.mark.asyncio
async def test_repaste_does_not_use_the_monthly_quota(client, db_session):
    tenant = await _agency(db_session, TenantPlan.INDEPENDANT)
    headers = await _headers(client, tenant)
    assert (await client.post("/api/v1/pige", headers=headers, json={"text": AD})).status_code == 201
    for i in range(pige.MONTHLY_QUOTA["INDEPENDANT"] - 1):
        db_session.add(PigeListing(tenant_id=tenant.id, created_by="x", title=f"filler {i}", status="A_APPELER",
                                   last_activity_at=NOW))
    await db_session.commit()
    assert (await client.post("/api/v1/pige", headers=headers, json={"text": AD})).status_code == 200
    other = AD.replace("06 12 34 56 78", "06 99 88 77 66").replace("Monplaisir", "Bachut")
    assert (await client.post("/api/v1/pige", headers=headers, json={"text": other})).status_code == 403


def test_online_days_grow_with_time():
    listing = PigeListing(online_days=30, last_seen_at=NOW - timedelta(days=5))
    assert pige.online_days_now(listing, NOW.date()) == 35
    assert pige.online_days_now(PigeListing(online_days=None), NOW.date()) is None


# --- Qualification : motivation du vendeur ----------------------------------------------------------------------

def test_urgent_motivation_makes_a_seller_hot():
    score, reasons = real_estate.score({"VENTE": {"motivation": "SUCCESSION"}}, False, None)
    assert score == "CHAUD" and "motivation : succession" in reasons
    assert real_estate.score({"VENTE": {"motivation": "RETRAITE"}}, False, None)[0] == "TIEDE"
    assert real_estate.score({"VENTE": {"motivation": "MUTATION", "timeline": "PLUS_3_MOIS"}}, False, None)[0] == "TIEDE"
    assert "motivation" in real_estate.NEXT_QUESTIONS["VENTE"]
    assert real_estate.missing("VENTE", {"address": "x", "property_type": "MAISON", "surface": 90, "timeline": "NE_SAIT_PAS",
                                         "motivation": "NON_DIT"}) == []  # « préfère ne pas le dire » : on n'insiste pas


@pytest.mark.asyncio
async def test_motivation_is_saved_only_for_a_sale(db_session):
    tenant = await _agency(db_session)
    customer, _ = await _customer(db_session, tenant)
    current, rejected = await real_estate.update_project(db_session, tenant.id, customer.id,
                                                         {"project": "VENTE", "motivation": "FAMILLE"})
    assert current["motivation"] == "FAMILLE" and rejected == []
    _, rejected = await real_estate.update_project(db_session, tenant.id, customer.id, {"project": "ACHAT", "motivation": "FAMILLE"})
    assert rejected == ["motivation"]
    _, rejected = await real_estate.update_project(db_session, tenant.id, customer.id, {"project": "VENTE", "motivation": "ENNUI"})
    assert rejected == ["motivation"]


def test_tool_and_prompt_know_the_motivation():
    from app.agents.prompts import REAL_ESTATE_RULES
    from app.agents.tool_definitions import TOOL_DEFINITIONS

    tool = next(t for t in TOOL_DEFINITIONS if t["name"] == "update_property_project")
    assert set(tool["input_schema"]["properties"]["motivation"]["enum"]) == set(real_estate.MOTIVATIONS)
    assert "Une seule fois et avec tact" in REAL_ESTATE_RULES and "NON_DIT" in REAL_ESTATE_RULES


# --- Mandat : champs internes ----------------------------------------------------------------------------------

def test_mandate_fields_stay_private():
    sheet = product_sheets.normalize_sheet("APPARTEMENT", {"mandate_type": "exclusif", "mandate_end": "08/01/2027",
                                                           "transaction": "Vente"})
    assert sheet["mandate_type"] == "Exclusif" and product_sheets.mandate_end(sheet) == date(2027, 1, 8)
    product = Product(name="T3", price=Decimal(1), bob_category="APPARTEMENT", sheet=sheet)
    ai = product_sheets.sheet_for_ai(product)
    assert "Mandat : type" not in ai and "Mandat : date de fin" not in ai
    assert "Exclusif" not in (product_sheets.flatten(sheet) or "") and "08/01/2027" not in (product_sheets.flatten(sheet) or "")
    assert product_sheets.mandate_end({"mandate_end": "8/1/27"}) == date(2027, 1, 8)
    assert product_sheets.mandate_end({"mandate_end": "2027-01-08"}) == date(2027, 1, 8)
    assert product_sheets.mandate_end({"mandate_end": "31/02/2027"}) is None


# --- Relances --------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_estimation_follow_ups_at_3_then_10_days(db_session):
    tenant = await _agency(db_session)
    customer, conversation = await _customer(db_session, tenant, email="awa@exemple.fr", consent=True)
    a = await _appointment(db_session, tenant, customer, conversation, "ESTIMATION", days_ago=2)
    await relances.refresh(db_session, tenant, NOW)
    assert await relances.proposals(db_session, tenant, NOW) == []  # trop tôt
    a.scheduled_at = NOW - timedelta(days=11)
    await db_session.commit()
    await relances.refresh(db_session, tenant, NOW)
    items = await relances.proposals(db_session, tenant, NOW)
    assert [(i["kind"], i["stage"], i["channel"]) for i in items] == [("ESTIMATION", 1, "EMAIL")]  # la 2e attend la 1re
    assert items[0]["text"].startswith("Bonjour Awa, merci encore de nous avoir reçus pour l'estimation")
    sent = []
    channel = await relances.send(db_session, tenant, uuid.UUID(items[0]["id"]), "Bonjour Awa, on en parle ?", "u1",
                                  now=NOW, send_email=lambda **kw: sent.append(kw) or True)
    assert channel == "EMAIL" and sent[0]["to"] == "awa@exemple.fr" and "Se désinscrire" in sent[0]["body"]
    assert "List-Unsubscribe" in sent[0]["extra_headers"]
    await relances.refresh(db_session, tenant, NOW)
    items = await relances.proposals(db_session, tenant, NOW)
    assert [(i["kind"], i["stage"]) for i in items] == [("ESTIMATION", 2)]
    with pytest.raises(relances.RelanceError):  # déjà traitée
        await relances.send(db_session, tenant, uuid.UUID((await db_session.execute(select(RelanceItem.id).where(
            RelanceItem.stage == 1))).scalar_one().hex), "x", "u1", now=NOW, send_email=lambda **kw: True)


@pytest.mark.asyncio
async def test_signed_mandate_or_automatic_follow_up_change_the_plan(db_session):
    tenant = await _agency(db_session)
    customer, conversation = await _customer(db_session, tenant, email="b@exemple.fr", consent=True)
    a = await _appointment(db_session, tenant, customer, conversation, "ESTIMATION", days_ago=4)
    await relances.refresh(db_session, tenant, NOW)
    assert len(await relances.proposals(db_session, tenant, NOW)) == 1
    a.outcome = "SOLD"  # mandat signé : plus de relance
    await db_session.commit()
    await relances.refresh(db_session, tenant, NOW)
    assert await relances.proposals(db_session, tenant, NOW) == []
    b = await _appointment(db_session, tenant, customer, conversation, "ESTIMATION", days_ago=12, outcome="FOLLOW_UP")
    b.followup_sent_at = NOW - timedelta(days=10)  # la relance automatique du lot 36 compte comme la 1re
    await db_session.commit()
    await relances.refresh(db_session, tenant, NOW)
    assert [(i["kind"], i["stage"]) for i in await relances.proposals(db_session, tenant, NOW)] == [("ESTIMATION", 2)]


@pytest.mark.asyncio
async def test_visit_without_outcome_and_channels(db_session):
    tenant = await _agency(db_session)
    open_wa, conv1 = await _customer(db_session, tenant, wrote_hours_ago=3, first_name="Lina")
    nothing, conv2 = await _customer(db_session, tenant, first_name="Paul", email="paul@exemple.fr")  # sans accord
    await _appointment(db_session, tenant, open_wa, conv1, "VISITE", days_ago=2, label="T3 Croix-Rousse")
    await _appointment(db_session, tenant, nothing, conv2, "VISITE", days_ago=2)
    await _appointment(db_session, tenant, nothing, conv2, "VISITE", days_ago=3, outcome="FOLLOW_UP")  # déjà relancée (lot 36)
    await relances.refresh(db_session, tenant, NOW)
    items = {i["who"].split(" (")[0]: i for i in await relances.proposals(db_session, tenant, NOW)}
    assert set(items) == {"Lina", "Paul"}
    assert items["Lina"]["channel"] == "WHATSAPP" and "merci pour votre visite (T3 Croix-Rousse)" in items["Lina"]["text"]
    assert items["Paul"]["channel"] == "NONE" and items["Paul"]["phone"] is None  # lot 165 : pas d'appel sans accord
    from app.services import call_consent

    await call_consent.record(db_session, tenant.id, nothing.whatsapp_number, accepted=True, source="INBOUND_CALL",
                              recorded_by="agent", now=NOW, given_at=NOW - timedelta(days=1))
    await db_session.commit()
    items = {i["who"].split(" (")[0]: i for i in await relances.proposals(db_session, tenant, NOW)}
    assert items["Paul"]["channel"] == "CALL" and items["Paul"]["phone"].startswith("+336")
    sent = []

    async def fake_wa(db, tenant_, conversation, customer, text):
        sent.append(text)
        return True, None

    assert await relances.send(db_session, tenant, uuid.UUID(items["Lina"]["id"]), "Merci Lina !", "u1", now=NOW,
                               send_whatsapp=fake_wa) == "WHATSAPP"
    assert sent == ["Merci Lina !"]
    with pytest.raises(relances.RelanceError, match="téléphone"):
        await relances.send(db_session, tenant, uuid.UUID(items["Paul"]["id"]), "x", "u1", now=NOW)
    await relances.mark(db_session, tenant, uuid.UUID(items["Paul"]["id"]), "done", "u1", now=NOW)
    assert await relances.proposals(db_session, tenant, NOW) == []


@pytest.mark.asyncio
async def test_dormant_contacts_need_an_email_agreement(db_session):
    tenant = await _agency(db_session)
    yes, _ = await _customer(db_session, tenant, email="c@exemple.fr", consent=True, first_name="Claire")
    no, _ = await _customer(db_session, tenant, email="d@exemple.fr", consent=False)
    old = (NOW - timedelta(days=74)).isoformat()
    for c in (yes, no):
        db_session.add(ProspectProfile(tenant_id=tenant.id, customer_id=c.id, real_estate={"projects": {
            "ACHAT": {"property_type": "APPARTEMENT", "zone": "Lyon 3e", "updated_at": old}}}))
    await db_session.commit()
    await relances.refresh(db_session, tenant, NOW)
    items = await relances.proposals(db_session, tenant, NOW)
    assert [i["kind"] for i in items] == ["DORMANT"]
    assert items[0]["text"].startswith("Bonjour Claire, votre projet d'achat (appartement, Lyon 3e) est-il toujours")
    await relances.mark(db_session, tenant, uuid.UUID(items[0]["id"]), "dismiss", "u1", now=NOW)
    await relances.refresh(db_session, tenant, NOW + timedelta(days=1))
    assert await relances.proposals(db_session, tenant, NOW + timedelta(days=1)) == []  # une seule fois par silence


@pytest.mark.asyncio
async def test_mandate_end_reminders_and_snooze(db_session):
    tenant = await _agency(db_session)
    end = (NOW + timedelta(days=18)).date()
    product = Product(tenant_id=tenant.id, sku="M1", name="T2 rue Vendôme", price=Decimal(200000), currency="EUR",
                      stock_quantity=1, bob_category="APPARTEMENT",
                      sheet={"transaction": "Vente", "mandate_type": "Simple", "mandate_end": end.strftime("%d/%m/%Y")})
    db_session.add(product)
    await db_session.commit()
    await relances.refresh(db_session, tenant, NOW)
    items = await relances.proposals(db_session, tenant, NOW)
    assert [(i["kind"], i["stage"], i["channel"]) for i in items] == [("MANDAT", 1, "CALL")]
    assert f"fin le {end.strftime('%d/%m/%Y')}" in items[0]["text"] and "passage en exclusif" in items[0]["text"]
    await relances.mark(db_session, tenant, uuid.UUID(items[0]["id"]), "snooze", "u1", now=NOW)
    assert await relances.proposals(db_session, tenant, NOW) == []
    assert len(await relances.proposals(db_session, tenant, NOW + timedelta(days=8))) == 1
    later = NOW + timedelta(days=12)  # à 6 jours de la fin : 2e rappel
    await relances.refresh(db_session, tenant, later)
    assert sorted(i["stage"] for i in await relances.proposals(db_session, tenant, later)) == [1, 2]
    sold = Product(tenant_id=tenant.id, sku="M2", name="Studio vendu", price=Decimal(90000), currency="EUR", stock_quantity=0,
                   bob_category="APPARTEMENT", sheet={"transaction": "Vente", "estate_status": "Vendu",
                                                      "mandate_end": end.strftime("%d/%m/%Y")})
    db_session.add(sold)
    await db_session.commit()
    await relances.refresh(db_session, tenant, later)
    assert (await db_session.execute(select(RelanceItem).where(RelanceItem.product_id == sold.id))).first() is None
    product.sheet = {**product.sheet, "estate_status": "Vendu"}
    product.stock_quantity = 0
    await db_session.commit()
    await relances.refresh(db_session, tenant, later)
    assert await relances.proposals(db_session, tenant, later) == []


# --- Avis de valeur --------------------------------------------------------------------------------------------

async def _dvf(db):
    db.add(DvfDepartment(code="35", loaded_at=NOW, sales=6))
    for i, (surface, price) in enumerate(((118, 455000), (126, 472000), (109, 430000), (135, 489000), (102, 418000),
                                          (60, 200000))):
        db.add(DvfSale(department="35", postal_code="35700", commune="Rennes", sold_on=date(2026, 3 + i, 10),
                       property_type="MAISON", surface=surface, rooms=5, price=Decimal(price)))
    await db.commit()


@pytest.mark.asyncio
async def test_valuation_from_comparables_to_signed_document(client, db_session):
    tenant = await _agency(db_session)
    headers = await _headers(client, tenant)
    await _dvf(db_session)
    r = await client.post("/api/v1/assistant/valuations", headers=headers, json={
        "property_type": "MAISON", "postal_code": "35700", "city": "Rennes", "surface": 120, "rooms": 5, "dpe": "F",
        "client_name": "Julien Leroy"})
    assert r.status_code == 201
    v = r.json()
    assert len(v["comparables"]) == 5  # la maison de 60 m² n'est pas comparable (±30 %)
    assert v["figures"]["median_m2"] == 3856 and v["value_mid"] == v["figures"]["base"] == 463000.0
    assert v["value_low"] == 449000.0 and v["value_high"] == 477000.0
    assert v["argument"].startswith("5 ventes comparables au 35700 (maisons de surface proche), de 03/2026 à 07/2026 : de 418")
    assert "DPE F" in v["argument"] and v["signed_by"] == "Julie Martin"
    kept = [True, True, True, False, True]
    r = await client.put(f"/api/v1/assistant/valuations/{v['id']}", headers=headers, json={
        "kept": kept, "adjustments": [{"label": "Extérieur", "detail": "Jardin 300 m²", "pct": 3},
                                      {"label": "Travaux", "detail": "Toiture à prévoir", "pct": -2}]})
    v = r.json()
    assert v["figures"]["count"] == 4 and v["figures"]["median_m2"] == 3900 and v["figures"]["adjust_pct"] == 1.0
    assert v["figures"]["base"] == 473000.0
    arg = (await client.post(f"/api/v1/assistant/valuations/{v['id']}/argument", headers=headers)).json()["argument"]
    assert "jardin 300 m²" in arg and "toiture à prévoir" in arg
    bad = await client.put(f"/api/v1/assistant/valuations/{v['id']}", headers=headers,
                           json={"value_low": 480000, "value_mid": 470000, "value_high": 485000})
    assert bad.status_code == 422
    r = await client.put(f"/api/v1/assistant/valuations/{v['id']}", headers=headers, json={
        "value_low": 455000, "value_mid": 470000, "value_high": 485000, "argument": arg, "finalize": True})
    assert r.json()["status"] == "FINAL"
    doc = (await client.get(f"/api/v1/assistant/valuations/{v['id']}/document", headers=headers)).text
    for text in ("Avis de valeur", "470\u202f000 €", "Julien Leroy", "n'est pas une expertise", "Julie Martin",
                 "size:210mm 297mm", "Demandes de valeurs foncières"):
        assert text in doc, text
    assert doc.count("<tr><td>") == 4  # seulement les ventes gardées
    other = await _agency(db_session)
    assert (await client.get(f"/api/v1/assistant/valuations/{v['id']}", headers=await _headers(client, other))).status_code == 404


@pytest.mark.asyncio
async def test_valuation_rules_and_prefill(client, db_session):
    tenant = await _agency(db_session)
    headers = await _headers(client, tenant)
    assert (await client.post("/api/v1/assistant/valuations", headers=headers, json={
        "property_type": "TERRAIN", "postal_code": "35700", "surface": 100})).status_code == 422
    with pytest.raises(valuations.ValuationError):
        valuations.clean_adjustments([{"label": "Vue", "pct": 45}])
    customer, conversation = await _customer(db_session, tenant, first_name="Julien")
    db_session.add(ProspectProfile(tenant_id=tenant.id, customer_id=customer.id, real_estate={"projects": {
        "VENTE": {"address": "12 rue Gurvand 35700 Rennes", "property_type": "MAISON", "surface": 120, "dpe": "D"}}}))
    a = await _appointment(db_session, tenant, customer, conversation, "ESTIMATION", days_ago=-2)
    pre = (await client.get(f"/api/v1/assistant/valuations/prefill?appointment_id={a.id}", headers=headers)).json()
    assert (pre["postal_code"], pre["property_type"], pre["surface"], pre["dpe"]) == ("35700", "MAISON", 120, "D")
    today = (await client.get("/api/v1/assistant/today", headers=headers)).json()
    assert today["to_prepare"] == 1 and any(t["action"] == "Préparer" for t in today["todo"])
    r = await client.post("/api/v1/assistant/valuations", headers=headers, json={**{k: pre[k] for k in (
        "appointment_id", "postal_code", "property_type", "surface", "dpe")}})
    assert r.status_code == 201 and r.json()["comparables"] == [] and r.json()["figures"] is None
    assert "pas encore assez de ventes comparables" in r.json()["argument"]
    assert (await client.get("/api/v1/assistant/today", headers=headers)).json()["to_prepare"] == 0


@pytest.mark.asyncio
async def test_free_plan_and_other_sectors(client, db_session):
    free = await _agency(db_session, TenantPlan.FREE)
    headers = await _headers(client, free)
    assert (await client.get("/api/v1/assistant/today", headers=headers)).json()["available"] is False
    assert (await client.get("/api/v1/assistant/relances", headers=headers)).status_code == 403
    shop = Tenant(name="Boutique", country="FR", currency="EUR", email=f"s{uuid.uuid4().hex[:6]}@x.fr", plan=TenantPlan.PRO,
                  business_type="RETAIL", business_type_chosen_at=NOW)
    db_session.add(shop)
    await db_session.flush()
    db_session.add(User(tenant_id=shop.id, email=shop.email, hashed_password=hash_password("x"), full_name="X", role=Role.OWNER))
    await db_session.commit()
    assert (await client.get("/api/v1/assistant/today", headers=await _headers(client, shop))).status_code == 403


@pytest.mark.asyncio
async def test_today_and_relance_api(client, db_session):
    tenant = await _agency(db_session)
    headers = await _headers(client, tenant)
    customer, conversation = await _customer(db_session, tenant)
    await _appointment(db_session, tenant, customer, conversation, "VISITE", days_ago=2)
    today = (await client.get("/api/v1/assistant/today", headers=headers)).json()
    assert today["available"] and today["relances"] == 1 and today["todo"][0]["mission"] == "RELANCES"
    items = (await client.get("/api/v1/assistant/relances", headers=headers)).json()
    assert len(items) == 1 and items[0]["channel"] == "NONE"  # lot 165 : sans accord, rien n'est proposé
    assert (await client.post(f"/api/v1/assistant/relances/{items[0]['id']}/done", headers=headers)).status_code == 409
    from app.services import call_consent

    await call_consent.record(db_session, tenant.id, customer.whatsapp_number, accepted=True, source="WRITTEN", recorded_by="x")
    await db_session.commit()
    items = (await client.get("/api/v1/assistant/relances", headers=headers)).json()
    assert len(items) == 1 and items[0]["channel"] == "CALL"
    r = await client.post(f"/api/v1/assistant/relances/{items[0]['id']}/send", headers=headers, json={"text": "x"})
    assert r.status_code == 409
    assert (await client.post(f"/api/v1/assistant/relances/{items[0]['id']}/explode", headers=headers)).status_code == 404
    assert (await client.post(f"/api/v1/assistant/relances/{items[0]['id']}/done", headers=headers)).json() == {"ok": True}
    assert (await client.get("/api/v1/assistant/relances", headers=headers)).json() == []
    other = await _agency(db_session)
    r = await client.post(f"/api/v1/assistant/relances/{items[0]['id']}/done", headers=await _headers(client, other))
    assert r.status_code == 404


def test_dashboard_and_immo100_box():
    for marker in ('data-label="Bob, votre assistant"', 'id="as-tabs"', "showAssistant(", "loadAssistantToday", "loadRelances",
                   "Chasse aux mandats", "Avis de valeur", "Relances", "Qualification", '"/api/v1/assistant/today"',
                   "Bob, l'assistant commercial de votre agence", "pigeChanges(l)", "newValuationFromPige(${jsArg(l.id)})",
                   "Rien ne part sans votre validation"):
        assert marker in HTML, marker
    assert "Activez Bob, votre assistant" not in HTML


@pytest.mark.asyncio
async def test_prefill_from_a_qualified_seller(client, db_session):
    tenant = await _agency(db_session)
    headers = await _headers(client, tenant)
    customer, _ = await _customer(db_session, tenant, first_name="Julien")
    db_session.add(ProspectProfile(tenant_id=tenant.id, customer_id=customer.id, real_estate={"projects": {
        "VENTE": {"address": "Rue de Fougères, 35700 Rennes", "property_type": "MAISON", "surface": 110}}}))
    await db_session.commit()
    pre = (await client.get(f"/api/v1/assistant/valuations/prefill?customer_id={customer.id}", headers=headers)).json()
    assert (pre["client_name"], pre["postal_code"], pre["surface"], pre["appointment_id"]) == ("Julien", "35700", 110, None)
    other = await _agency(db_session)
    r = await client.get(f"/api/v1/assistant/valuations/prefill?customer_id={customer.id}", headers=await _headers(client, other))
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_test_agency_script_fills_every_mission(client, db_session, monkeypatch):
    """Lot 146 b — agence de test : données fictives (Arcep 06 39 98, @example.com), Pro sans échéance, missions remplies."""
    from contextlib import asynccontextmanager

    from app.core import database
    from app.scripts import test_agency

    @asynccontextmanager
    async def same_session():
        yield db_session

    monkeypatch.setattr(database, "AsyncSessionLocal", same_session)
    await test_agency.create("test@agence.example", "motdepasse-123", "Agent Test", reset=False)
    tenant = (await db_session.execute(select(Tenant).where(Tenant.name == test_agency.NAME))).scalar_one()
    assert tenant.plan == TenantPlan.PRO and tenant.paid_until is None and tenant.business_type == "REAL_ESTATE"
    customers = (await db_session.execute(select(Customer).where(Customer.tenant_id == tenant.id))).scalars().all()
    assert all(c.whatsapp_number.startswith("3363998") for c in customers)
    assert all(c.email is None or c.email.endswith("@example.com") for c in customers)
    token = (await client.post("/api/v1/auth/login", data={"username": "test@agence.example",
                                                            "password": "motdepasse-123"})).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    today = (await client.get("/api/v1/assistant/today", headers=headers)).json()
    assert today["available"] and today["to_prepare"] == 1 and today["pige"]["drops"] == 1
    kinds = sorted(i["kind"] for i in (await client.get("/api/v1/assistant/relances", headers=headers)).json())
    assert kinds == ["DORMANT", "ESTIMATION", "MANDAT", "VISITE"]
    q = (await client.get("/api/v1/assistant/qualification", headers=headers)).json()
    assert q["counts"]["CHAUD"] >= 2
    with pytest.raises(SystemExit):  # adresse déjà prise : rien n'est écrasé sans --reset
        await test_agency.create("test@agence.example", "motdepasse-123", "Agent Test", reset=False)
    await test_agency.create("test@agence.example", "autre-motdepasse", "Agent Test", reset=True)
    assert len((await db_session.execute(select(Tenant).where(Tenant.name == test_agency.NAME))).scalars().all()) == 1
