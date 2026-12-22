"""
Lot 148 b (22/12, validé par Thérèse) — fiche Immo100 de DÉMONSTRATION pour l'agence de test : elle fait apparaître
« Ma fiche Immo100 », « Mon kit QR » et l'accueil chiffré de l'espace agence, sans jamais être publique.
"""
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.core import database
from app.core.config import get_settings
from app.models.immo100 import DirectoryAgency
from app.models.tenant import Tenant
from app.scripts import test_agency
from app.services import immo100, immo100_sirene
from app.tests.test_lot140_immo100 import agency, etab, member

NOW = datetime.now(timezone.utc)


@pytest.fixture
def same_session(db_session, monkeypatch):
    @asynccontextmanager
    async def session():
        yield db_session

    monkeypatch.setattr(database, "AsyncSessionLocal", session)
    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")


async def _login(client):
    token = (await client.post("/api/v1/auth/login", data={"username": "test@agence.example",
                                                            "password": "motdepasse-123"})).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_demo_fiche_fills_the_agency_space(client, db_session, same_session):
    await test_agency.create("test@agence.example", "motdepasse-123", "Agent Test", reset=False)
    headers = await _login(client)
    me = (await client.get("/api/v1/tenants/me", headers=headers)).json()
    assert me["brand"] == "IMMO100"
    fiche = (await client.get("/api/v1/tenants/me/immo100", headers=headers)).json()
    assert fiche["linked"] is True
    home = (await client.get("/api/v1/tenants/me/immo100/home", headers=headers)).json()
    assert home["verified"] and home["views_month"] == 412 and home["requests_month"] == 4 and home["sellers_month"] == 2
    assert home["scans_month"] >= 1 and {r["origin"] for r in home["recent"]} >= {"Affiche vitrine", "Votre fiche Immo100"}
    kit = await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)
    assert kit.status_code == 200
    # Données fictives seulement.
    a = (await db_session.execute(select(DirectoryAgency).where(DirectoryAgency.name == test_agency.NAME))).scalar_one()
    assert a.siret.startswith("DEMO") and immo100.is_demo(a) and a.contact_email == "test@agence.example"


@pytest.mark.asyncio
async def test_demo_fiche_is_never_public(client, db_session, same_session, monkeypatch):
    await test_agency.create("test@agence.example", "motdepasse-123", "Agent Test", reset=False)
    monkeypatch.setattr(get_settings(), "immo100_site_url", "")  # pages servies sous /immo100/ (sans redirection)
    a = (await db_session.execute(select(DirectoryAgency).where(DirectoryAgency.name == test_agency.NAME))).scalar_one()
    page = await client.get(f"/immo100/agence/{a.slug}/")
    assert page.status_code == 404 and "Fiche de démonstration" in page.text and "noindex" in page.text
    assert a.slug not in (await client.get("/immo100/sitemap.xml")).text
    assert test_agency.NAME not in (await client.get("/immo100/agences-immobilieres/lyon/")).text
    found = (await client.get("/api/v1/immo100/agences", params={"nom": "Agence Test"})).json()
    assert all("Test AgenC" not in str(x) for x in (found if isinstance(found, list) else found.get("agences", [])))
    assert (await client.get(f"/immo100/revendiquer/{a.slug}/")).status_code in (404, 410)
    # Le Super Admin ne peut pas la remettre dans l'annuaire.
    sales = await member(db_session, "SALES")
    r = await client.post(f"/api/v1/superadmin/immo100/agencies/{a.id}/restore", headers=sales)
    assert r.status_code == 409
    await db_session.refresh(a)
    assert immo100.is_demo(a)


@pytest.mark.asyncio
async def test_sirene_import_leaves_the_demo_fiche_alone(db_session, same_session):
    await test_agency.create("test@agence.example", "motdepasse-123", "Agent Test", reset=False)
    real = await agency(db_session, siret="12345678900099")

    async def fetch(params):
        return {"header": {"curseurSuivant": params["curseur"]}, "etablissements": [etab("12345678900011")]}

    await immo100_sirene.import_city(db_session, "lyon", now=NOW, fetch=fetch, pause=lambda _: None)
    demo = (await db_session.execute(select(DirectoryAgency).where(DirectoryAgency.name == test_agency.NAME))).scalar_one()
    await db_session.refresh(real)
    assert demo.closed_at is None and real.closed_at is not None


@pytest.mark.asyncio
async def test_fiche_option_and_reset(client, db_session, same_session):
    await test_agency.create("test@agence.example", "motdepasse-123", "Agent Test", reset=False)
    tenant = (await db_session.execute(select(Tenant).where(Tenant.name == test_agency.NAME))).scalar_one()
    await test_agency.add_fiche("test@agence.example")  # déjà là : rien en double
    assert len((await db_session.execute(select(DirectoryAgency).where(
        DirectoryAgency.tenant_id == tenant.id))).scalars().all()) == 1
    with pytest.raises(SystemExit):
        await test_agency.add_fiche("inconnu@agence.example")
    await test_agency.create("test@agence.example", "autre-motdepasse", "Agent Test", reset=True)
    assert len((await db_session.execute(select(DirectoryAgency).where(
        DirectoryAgency.name == test_agency.NAME))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_fiche_option_refuses_a_real_fiche(db_session, same_session):
    await test_agency.create("test@agence.example", "motdepasse-123", "Agent Test", reset=False)
    tenant = (await db_session.execute(select(Tenant).where(Tenant.name == test_agency.NAME))).scalar_one()
    demo = (await db_session.execute(select(DirectoryAgency).where(DirectoryAgency.tenant_id == tenant.id))).scalar_one()
    demo.removed_at = demo.removed_by = None  # comme une vraie fiche rattachée
    await db_session.commit()
    with pytest.raises(SystemExit):
        await test_agency.add_fiche("test@agence.example")
