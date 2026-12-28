"""
Lot 166 (28/12, audit juridique du 27/12, point bloquant n° 3) — AI Act, article 50 : la personne qui écrit à Bob sait
qu'elle échange avec une intelligence artificielle. Formule validée par Thérèse : « l'assistant IA » (« assistant
virtuel » prête à confusion avec le métier d'assistante virtuelle). Et loi Climat : un logement classé G ne peut plus
être loué depuis le 1er janvier 2025 (F en 2028, E en 2034).
"""
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N

import pytest

from app.agents.prompts import AI_IDENTITY_RULE, build_system_prompt
from app.models.conversation import MessageSender
from app.models.product import Product
from app.services import ai_disclosure, property_ad as pa
from app.tests.test_lot154_annonce import RENT, _agency, bien

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def disclosure_on(monkeypatch):
    monkeypatch.setattr(ai_disclosure, "ENABLED", True)


def _msg(sender):
    return N(sender=sender, content="x")


def test_first_free_reply_says_bob_is_an_ai(disclosure_on):
    shop = N(name="Agence du Parc")
    text = "Oui, le T3 est toujours disponible."
    assert ai_disclosure.with_disclosure(text, shop, []) == "Je suis Bob, l'assistant IA de Agence du Parc.\n" + text
    # Un conseiller a écrit avant : Bob se présente quand même en prenant le relais.
    assert ai_disclosure.with_disclosure(text, shop, [_msg(MessageSender.CUSTOMER), _msg(MessageSender.HUMAN)]).startswith("Je suis Bob")
    # Bob a déjà écrit (menu d'accueil ou réponse) : rien n'est ajouté.
    assert ai_disclosure.with_disclosure(text, shop, [_msg(MessageSender.AI)]) == text
    # La réponse le dit déjà : pas de doublon.
    for said in ("Je suis l'assistant IA de l'agence.", "Je suis une intelligence artificielle.", "Je suis une IA."):
        assert ai_disclosure.with_disclosure(said, shop, []) == said
    assert ai_disclosure.with_disclosure("", shop, []) == ""


@pytest.mark.asyncio
async def test_orchestrator_adds_the_line_to_the_first_reply_only(db_session, unique_email, disclosure_on):
    from app.agents.orchestrator import generate_ai_reply_detailed
    from app.tests.fakes import FakeLLMClient, text_response
    from app.tests.test_product_images import _shop

    tenant, conversation = await _shop(db_session, unique_email)
    llm = FakeLLMClient([text_response("Bonjour ! Que cherchez-vous ?")])
    reply, failure = await generate_ai_reply_detailed(db=db_session, tenant=tenant, conversation=conversation, history=[],
                                                      incoming_text="Bonjour", llm_client=llm, image_outbox=[])
    assert failure is None and reply == f"Je suis Bob, l'assistant IA de {tenant.name}.\nBonjour ! Que cherchez-vous ?"
    llm = FakeLLMClient([text_response("Nous avons trois modèles.")])
    reply, _ = await generate_ai_reply_detailed(db=db_session, tenant=tenant, conversation=conversation,
                                                history=[_msg(MessageSender.CUSTOMER), _msg(MessageSender.AI)],
                                                incoming_text="Vous avez quoi ?", llm_client=llm, image_outbox=[])
    assert reply == "Nous avons trois modèles."


@pytest.mark.parametrize("business_type", ["REAL_ESTATE", "CAR_DEALERSHIP", "INSURANCE_BROKER", "SOFTWARE_VENDOR",
                                           "RESTAURANT", "ONLINE_STORE", None])
def test_every_sector_prompt_says_ai_and_never_human(business_type):
    from app.models.tenant import Tenant

    tenant = Tenant(name="Maison Test", business_type=business_type, country="FR", currency="EUR", email="t@test.fr")
    prompt = build_system_prompt(tenant)
    assert AI_IDENTITY_RULE in prompt and prompt.index("TRANSPARENCE") < prompt.index("STYLE DES RÉPONSES")
    assert "Tu es Bob, l'assistant IA de Maison Test" in prompt
    assert not re.search(r"(assistant|vendeur|conseiller) virtuel", prompt)


def test_rule_text():
    for must in ("Tu es une intelligence artificielle", "réponds clairement que tu es l'assistant IA",
                 "propose de le mettre en relation", "Ne prétends jamais être une personne"):
        assert must in AI_IDENTITY_RULE


def test_welcome_menus_of_every_sector_say_assistant_ia():
    expected = {"immo_flow.py": "Je suis Bob, l'assistant IA de l'agence. ",
                "auto_flow.py": "Je suis Bob, l'assistant IA de la concession. ",
                "assu_flow.py": "Je suis Bob, l'assistant IA du cabinet. ",
                "guided_flow.py": "Je suis Bob, l'assistant IA de la boutique. ",
                "resto_flow.py": "Je suis Bob, l'assistant IA du restaurant. "}
    for name, line in expected.items():
        source = (ROOT / "services" / name).read_text(encoding="utf-8")
        welcome = source.split("async def welcome(", 1)[1].split("\nasync def ", 1)[0]
        assert line in welcome, name
        assert "le vendeur de la boutique" not in welcome and "virtuel" not in welcome
    form = (ROOT / "services" / "address_form.py").read_text(encoding="utf-8")
    assert form.count("Je suis Bob, l'assistant IA") == 2


@pytest.mark.asyncio
async def test_real_estate_welcome_message(db_session):
    from app.services import immo_flow

    agency = await _agency(db_session)
    turn = await immo_flow.welcome(db_session, agency, False)
    body = turn.actions[0]["body"]
    assert body == "Bonjour et bienvenue à *Lumière Immobilier* ! Je suis Bob, l'assistant IA de l'agence. Quel est votre projet ?"


def test_email_reply_to_a_portal_lead_is_signed_by_the_ai():
    from app.services import inbound_leads

    tenant = N(name="Agence du Parc", phone=None, is_paid=True, real_estate_profile=None, country="FR")
    lead = N(contact_name="Claire Martin", reference=None, source="SELOGER")
    subject, text = inbound_leads.compose(tenant, lead, None, "Oui, nous pouvons organiser une visite.", None)
    assert "Bob, l'assistant IA de l'agence\npour l'équipe Agence du Parc" in text
    assert "Tu es Bob, l'assistant IA de" in inbound_leads.system_prompt(tenant)


# --- Logements non décents (DPE) ----------------------------------------------------------------------------------

def _rent(grade, code="APPARTEMENT", tx="Location"):
    raw = {**RENT, "dpe": grade, "transaction": tx}
    return bien(raw, 900, code)


def test_rental_warning_by_grade_and_date():
    today = date(2026, 12, 28)
    g = pa.rental_warning(_rent("G"), today)
    assert g == {"texte": "Logement classé G : il ne peut plus être loué depuis le 1er janvier 2025 (logement non décent).",
                 "bloquant": True}
    f = pa.rental_warning(_rent("F"), today)
    assert f == {"texte": "Classé F : ce logement ne pourra plus être loué à partir du 1er janvier 2028.", "bloquant": False}
    assert pa.rental_warning(_rent("F"), date(2028, 1, 1))["bloquant"] is True
    assert pa.rental_warning(_rent("E"), today) is None  # 2034 : trop loin pour un avertissement
    assert pa.rental_warning(_rent("E"), date(2030, 6, 1))["bloquant"] is False
    assert pa.rental_warning(_rent("D"), today) is None
    assert pa.rental_warning(_rent("G", tx="Vente"), today) is None  # la vente reste permise
    assert pa.rental_warning(_rent("G", code="LOCAL"), today) is None  # pas un logement
    assert pa.rental_banned(_rent("G")) and not pa.rental_banned(_rent("F"), today)


def test_g_rental_ad_is_incomplete_for_naomy():
    ok = pa.build(_rent("D"))
    banned = pa.build(_rent("G"))
    assert "Logement classé G : il ne peut plus être loué depuis le 1er janvier 2025 (logement non décent)." in banned["manquants"]
    assert banned["complete"] is False
    assert not any("classé" in m for m in ok["manquants"])


@pytest.mark.asyncio
async def test_bob_never_offers_a_g_rental(db_session):
    from app.agents.tools import ToolExecutor
    from app.models.conversation import Conversation
    from app.models.customer import Customer
    from app.services import immo_flow, product_sheets as ps

    agency = await _agency(db_session)
    customer = Customer(tenant_id=agency.id, whatsapp_number="33600000166", first_name="Léa")
    db_session.add(customer)
    await db_session.flush()
    conversation = Conversation(tenant_id=agency.id, customer_id=customer.id)
    db_session.add(conversation)

    def flat(name, grade):
        return Product(tenant_id=agency.id, sku=name, name=name, price=Decimal(900), currency="EUR", stock_quantity=1,
                       active=True, bob_category="APPARTEMENT",
                       sheet=ps.normalize_sheet("APPARTEMENT", {**RENT, "dpe": grade}))

    db_session.add_all([flat("T2 classé D", "D"), flat("T2 classé G", "G")])
    await db_session.commit()
    executor = ToolExecutor(db_session, agency.id, conversation, business_type="REAL_ESTATE")
    found = await executor.execute("search_products", {"query": "T2 à louer"})
    names = [r["name"] for r in found["results"]]
    assert "T2 classé D" in names and "T2 classé G" not in names
    listed = [p.name for p in await immo_flow._properties(db_session, agency)]
    assert "T2 classé D" in listed and "T2 classé G" not in listed


@pytest.mark.asyncio
async def test_annonce_endpoint_gives_the_warning(client, db_session):
    from app.services import product_sheets as ps

    agency = await _agency(db_session)
    token = (await client.post("/api/v1/auth/login", data={"username": agency.email, "password": "motdepasse-123"})).json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}
    g = Product(tenant_id=agency.id, sku="G1", name="T2", price=Decimal(900), currency="EUR", stock_quantity=1, active=True,
                bob_category="APPARTEMENT", sheet=ps.normalize_sheet("APPARTEMENT", {**RENT, "dpe": "G"}))
    d = Product(tenant_id=agency.id, sku="D1", name="T2", price=Decimal(900), currency="EUR", stock_quantity=1, active=True,
                bob_category="APPARTEMENT", sheet=ps.normalize_sheet("APPARTEMENT", RENT))
    db_session.add_all([g, d])
    await db_session.commit()
    r = (await client.get(f"/api/v1/products/{g.id}/annonce", headers=h)).json()
    assert r["alerte_location"]["bloquant"] is True and r["annonce"]["complete"] is False
    assert (await client.get(f"/api/v1/products/{d.id}/annonce", headers=h)).json()["alerte_location"] is None


def test_dashboard_shows_the_red_box():
    html = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
    assert ".ad-status.banned {" in html and "${rentWarning}${status}" in html
    assert "Bob ne le propose plus aux personnes qui cherchent une location, et Naomy ne le publie pas." in html
