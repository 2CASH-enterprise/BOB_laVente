"""
Lot 175 (29/12, maquette « Lot V » validée par Thérèse) — « Discuter avec Bob » sur la fiche Immo100 : seulement sur la
fiche vérifiée d'une agence qui a le canal Site ; jamais de bouton grisé sur une fiche non vérifiée (une ligne discrète
pour l'agence à la place) ; même fenêtre que sur son site, sans bulle ; le classement ne change pas.
"""
from pathlib import Path

import pytest
from sqlalchemy import select

from app.agents.dependency import get_llm_client
from app.main import app
from app.models.conversation import Conversation
from app.models.customer import Customer
from app.models.tenant import Tenant
from app.services import immo100, immo100_legal, immo100_pages
from app.tests.fakes import FakeLLMClient, text_response
from app.tests.test_lot140_immo100 import agency, mails  # noqa: F401
from app.tests.test_lot141_immo100_revendication import verified_agency

ROOT = Path(__file__).resolve().parents[1]
V = "visiteurImmo100AAAAA01"


def _path(a) -> str:
    return "/immo100/agence/" + immo100.agency_url(a).rstrip("/").rsplit("/", 1)[-1] + "/"


@pytest.mark.asyncio
async def test_button_only_on_verified_fiche_with_site_channel(client, db_session, mails):
    a, headers = await verified_agency(client, db_session, mails)
    page = (await client.get(_path(a))).text
    assert "Discuter avec Bob" in page and "data-bob-open" in page and 'data-mode="bouton"' in page
    assert 'src="/espace/api/v1/site/bob.js"' in page and 'data-source="immo100"' in page and "ou écrivez à l" in page
    key = (await client.get("/api/v1/tenants/me/site-widget", headers=headers)).json()["key"]
    assert f'data-agence="{key}"' in page
    tenant = await db_session.get(Tenant, a.tenant_id)
    tenant.channels_off = ["SITE"]
    await db_session.commit()
    assert "data-bob-open" not in (await client.get(_path(a))).text
    tenant.channels_off, tenant.bob_plan = [], "WHATSAPP"
    await db_session.commit()
    assert "data-bob-open" not in (await client.get(_path(a))).text


@pytest.mark.asyncio
async def test_unverified_fiche_has_no_button_but_a_discreet_line(client, db_session):
    a = await agency(db_session, "Agence du Parc", status="VALIDATED", email="contact@parc.fr")
    page = (await client.get(_path(a))).text
    assert "data-bob-open" not in page and "Discuter avec Bob" not in page and "disabled" not in page.split("ask-title")[0][-400:]
    assert "Vous pourrez aussi y ajouter Bob, votre assistant IA." in page and "C'est mon agence" in page
    assert "Discuter avec Bob" not in immo100_pages.agency_page(a, [], None, bob_key="cle")  # jamais sans vérification


@pytest.mark.asyncio
async def test_conversation_from_immo100_is_marked(client, db_session, mails):
    a, headers = await verified_agency(client, db_session, mails)
    key = (await client.get("/api/v1/tenants/me/site-widget", headers=headers)).json()["key"]
    app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient([text_response("Bonjour !"), text_response("Oui.")])
    try:
        r = await client.post(f"/api/v1/site/{key}/messages", headers={"Origin": "https://immo100.fr"},
                              json={"visitor": V, "text": "Bonjour", "source": "immo100"})
        assert r.status_code == 200
        r = await client.post(f"/api/v1/site/{key}/messages", headers={"Origin": "https://www.lumiere-immo.fr"},
                              json={"visitor": "autreVisiteurBBBBBBB02", "text": "Bonjour", "source": "immo100"})
        assert r.status_code == 403  # site non autorisé
    finally:
        app.dependency_overrides.pop(get_llm_client, None)
    customer = (await db_session.execute(select(Customer).where(Customer.site_visitor == V))).scalar_one()
    assert customer.acquisition_detail == "Fiche Immo100"
    listed = (await client.get("/api/v1/conversations", headers=headers)).json()
    assert listed[0]["channel"] == "SITE" and listed[0]["origin"] == "IMMO100"
    conv = (await db_session.execute(select(Conversation).where(Conversation.customer_id == customer.id))).scalar_one()
    detail = (await client.get(f"/api/v1/conversations/{conv.id}", headers=headers)).json()
    assert any(m["content"] == "Discussion ouverte depuis la fiche Immo100 de l'agence." for m in detail["messages"])
    visible = (await client.get(f"/api/v1/site/{key}/messages", headers={"Origin": "https://immo100.fr"},
                                params={"visitor": V})).json()["messages"]
    assert all("fiche Immo100" not in (m.get("text") or "") for m in visible)  # jamais montré au visiteur


@pytest.mark.asyncio
async def test_source_ignored_outside_immo100(client, db_session, mails):
    a, headers = await verified_agency(client, db_session, mails)
    put = await client.put("/api/v1/tenants/me/site-widget", headers=headers, json={"origins": ["lumiere-immo.fr"]})
    key = put.json()["key"]
    app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient([text_response("Bonjour !")])
    try:
        await client.post(f"/api/v1/site/{key}/messages", headers={"Origin": "https://lumiere-immo.fr"},
                          json={"visitor": V, "text": "Bonjour", "source": "immo100"})
    finally:
        app.dependency_overrides.pop(get_llm_client, None)
    customer = (await db_session.execute(select(Customer).where(Customer.site_visitor == V))).scalar_one()
    assert customer.acquisition_detail == "Fenêtre de discussion du site"


def test_ranking_privacy_and_script():
    assert "ne change pas son classement" in immo100_pages.ranking_page()
    assert "« Discuter avec Bob »" in immo100_legal.PRIVACY and immo100_legal.VERSION == "29 décembre 2026"
    assert "aucun cookie" in immo100_legal.PRIVACY
    js = (ROOT / "static/site/bob.js").read_text()
    assert 'data-mode") === "bouton"' in js and "[data-bob-open]" in js and 'bubble.style.display = "none"' in js
    assert "jamais de bouton mort" in js
