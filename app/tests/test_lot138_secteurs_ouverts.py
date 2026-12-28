"""
Lot 138 (15/12, validé par Thérèse) — secteurs ouverts. Un secteur fermé est fermé partout : inscription (site,
démo, garder sa démo, choix du secteur) et prospection (liste du jour, e-mails, liens). Exceptions décidées par la
Propriétaire : prospect invité malgré le secteur fermé, ou lien d'invitation personnel (une fois, 30 jours). Rien ne
change pour les boutiques inscrites ni pour Naomy. Jamais réglé = tout ouvert ; la migration fixe Restaurant selon
l'ancien interrupteur « restaurants » et ferme le reste.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.preregistration import PlatformSettings
from app.models.prospect import Prospect, ProspectCampaign
from app.models.sector_invitation import SectorInvitation
from app.models.tenant import Tenant
from app.services import prospect_mailer as mailer
from app.services import prospection as pros
from app.services import sa_roles, sector_access
from app.tests.test_lot119_roles_super_admin import _h, _member

BROWSER = {"user-agent": "Mozilla/5.0 (Linux; Android 14) Chrome/130"}
SIGNUP = {"company_name": "Maquis Awa", "country": "CI", "currency": "XOF", "owner_full_name": "Awa",
          "owner_password": "supersecret123", "cgu_version": "2026-12-11-2"}


async def _open(db, *sectors):
    row = await db.get(PlatformSettings, 1)
    if row is None:
        row = PlatformSettings(id=1)
        db.add(row)
    row.open_sectors = list(sectors)
    await db.commit()


def _prospect(code, sector, **over):
    values = dict(company=f"Entreprise {code}", contact_name="Awa Koné", sector=sector, code=code, country="CI",
                  phone=f"22507{uuid.uuid4().int % 10**8:08d}", status="ACTIVE")
    values.update(over)
    return Prospect(**values)


async def _signup(client, email_code, sector, cookies=None, email=None, headers=None):
    email = email or f"s{uuid.uuid4().hex[:8]}@l138.ci"
    client.cookies.clear()
    for k, v in (cookies or {}).items():
        client.cookies.set(k, v)
    r = await client.post("/api/v1/auth/register-tenant", headers=headers or {}, json={**SIGNUP, "owner_email": email, "business_type": sector,
                                                               "verification_code": await email_code(email)})
    client.cookies.clear()
    return r


# --- Réglage ------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_never_set_means_all_open_and_switches_are_stable(db_session):
    assert await sector_access.open_sectors(db_session) == set(sector_access.all_sectors())  # avant la migration
    await _open(db_session)
    assert await sector_access.open_sectors(db_session) == set()
    opened = await sector_access.set_open(db_session, "SOFTWARE", True, "Thérèse")
    opened = await sector_access.set_open(db_session, "RESTAURANT", True, "Thérèse")
    row = await db_session.get(PlatformSettings, 1)
    assert opened == {"RESTAURANT", "SOFTWARE"} and row.open_sectors == ["RESTAURANT", "SOFTWARE"]  # ordre stable
    assert row.sectors_changed_by == "Thérèse" and row.sectors_changed_at is not None
    assert await sector_access.set_open(db_session, "SOFTWARE", False, "Thérèse") == {"RESTAURANT"}
    with pytest.raises(ValueError):
        await sector_access.set_open(db_session, "BOULANGERIE", True, "Thérèse")
    row.open_sectors = ["RESTAURANT", "BOULANGERIE"]  # un code inconnu n'ouvre rien
    assert await sector_access.open_sectors(db_session) == {"RESTAURANT"}


def test_only_the_owner_manages_sectors():
    assert sa_roles.PERMS["sectors.manage"] == frozenset({"OWNER"})


# --- Inscription ---------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_signup_offers_and_accepts_only_open_sectors(client, db_session, email_code):
    await _open(db_session, "RESTAURANT")
    options = (await client.get("/api/v1/auth/signup-options")).json()
    assert [b["code"] for b in options["business_types"]] == ["RESTAURANT"] and options["closed_message"] is None
    closed = await _signup(client, email_code, "ONLINE_STORE")
    assert closed.status_code == 403 and closed.json()["detail"] == sector_access.CLOSED_MESSAGE
    assert (await _signup(client, email_code, "RESTAURANT")).status_code == 201
    await _open(db_session)
    none = (await client.get("/api/v1/auth/signup-options")).json()
    assert none["business_types"] == [] and none["closed_message"] == sector_access.CLOSED_MESSAGE


@pytest.mark.asyncio
async def test_an_invitation_link_opens_its_sector_once(client, db_session, email_code):
    await _open(db_session, "RESTAURANT")
    inv = await sector_access.create_invitation(db_session, "SOFTWARE", "  Kalo   Gestion ", None, "Thérèse")
    await db_session.commit()
    assert inv.company == "Kalo Gestion" and len(inv.token) >= 16
    assert (inv.expires_at - datetime.now(timezone.utc)) > timedelta(days=29)
    r = await client.get(f"/invitation/{inv.token}", headers=BROWSER, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/dashboard/?preinscription=1"
    cookie = r.cookies.get(sector_access.INVITE_COOKIE) or client.cookies.get(sector_access.INVITE_COOKIE)
    assert cookie == inv.token
    client.cookies.set(sector_access.INVITE_COOKIE, inv.token)
    options = (await client.get("/api/v1/auth/signup-options")).json()
    assert [b["code"] for b in options["business_types"]] == ["RESTAURANT", "SOFTWARE"]
    other = await _signup(client, email_code, "REAL_ESTATE", {sector_access.INVITE_COOKIE: inv.token})
    assert other.status_code == 403  # l'invitation n'ouvre que son secteur
    ok = await _signup(client, email_code, "SOFTWARE", {sector_access.INVITE_COOKIE: inv.token})
    assert ok.status_code == 201, ok.text
    used = (await db_session.execute(select(SectorInvitation).execution_options(populate_existing=True))).scalar_one()
    assert used.used_at is not None and str(used.tenant_id) == ok.json()["tenant_id"]
    again = await _signup(client, email_code, "SOFTWARE", {sector_access.INVITE_COOKIE: inv.token})
    assert again.status_code == 403  # une seule fois
    assert (await client.get(f"/invitation/{inv.token}", follow_redirects=False)).status_code == 404


@pytest.mark.asyncio
async def test_expired_or_revoked_invitations_open_nothing(db_session):
    now = datetime.now(timezone.utc)
    inv = await sector_access.create_invitation(db_session, "SOFTWARE", "Kalo", None, "Thérèse", now=now - timedelta(days=31))
    assert sector_access.invitation_state(inv, now) == "EXPIRED"
    assert await sector_access.active_invitation(db_session, inv.token, now) is None
    fresh = await sector_access.create_invitation(db_session, "SOFTWARE", "Kalo", None, "Thérèse", now=now)
    assert sector_access.invitation_state(fresh, now) == "ACTIVE"
    fresh.revoked_at = now
    assert sector_access.invitation_state(fresh, now) == "REVOKED"
    assert await sector_access.active_invitation(db_session, fresh.token, now) is None
    assert await sector_access.active_invitation(db_session, "x" * 40, now) is None
    with pytest.raises(ValueError):
        await sector_access.create_invitation(db_session, "SOFTWARE", "   ", None, "Thérèse")


@pytest.mark.asyncio
async def test_an_invited_prospect_can_sign_up_in_its_closed_sector(client, db_session, email_code):
    await _open(db_session, "RESTAURANT")
    db_session.add_all([_prospect("inv001", "REAL_ESTATE", invited_at=datetime.now(timezone.utc)),
                        _prospect("not001", "REAL_ESTATE")])
    await db_session.commit()
    assert (await _signup(client, email_code, "REAL_ESTATE", headers={pros.HEADER: "not001"})).status_code == 403
    assert (await _signup(client, email_code, "REAL_ESTATE", headers={pros.HEADER: "inv001"})).status_code == 201


@pytest.mark.asyncio
async def test_demo_respects_closed_sectors(client, db_session):
    await _open(db_session, "RESTAURANT")
    sectors = (await client.get("/api/v1/demo/sectors")).json()
    assert sectors["sectors"] == ["RESTAURANT"] and sectors["closed_message"] == sector_access.CLOSED_MESSAGE
    r = await client.post("/api/v1/demo/create", data={"company_name": "Courtier", "business_type": "INSURANCE_BROKER",
                                                       "country": "CI", "currency": "XOF"})
    assert r.status_code == 403
    ok = await client.post("/api/v1/demo/create", data={"company_name": "Maquis", "business_type": "RESTAURANT",
                                                        "country": "CI", "currency": "XOF"})
    assert ok.status_code == 200, ok.text


@pytest.mark.asyncio
async def test_keeping_a_demo_of_a_closed_sector_is_refused(client, db_session, email_code):
    ok = await client.post("/api/v1/demo/create", data={"company_name": "Courtier", "business_type": "INSURANCE_BROKER",
                                                        "country": "CI", "currency": "XOF"})
    token = ok.json()["demo_token"]
    await _open(db_session, "RESTAURANT")  # fermé entre la démo et « garder mon compte »
    email = f"p{uuid.uuid4().hex[:6]}@l138.ci"
    r = await client.post("/api/v1/demo/promote", headers={"Authorization": f"Bearer {token}"},
                          json={"full_name": "Awa", "email": email, "password": "supersecret123",
                                "verification_code": await email_code(email), "cgu_version": "2026-12-11-2"})
    assert r.status_code == 403 and r.json()["detail"] == sector_access.CLOSED_MESSAGE


@pytest.mark.asyncio
async def test_choosing_a_closed_sector_after_signup_is_refused(client, db_session, email_code):
    r = await _signup(client, email_code, None)
    assert r.status_code == 201
    tenant = await db_session.get(Tenant, uuid.UUID(r.json()["tenant_id"]))
    tenant.business_type_chosen_at = None
    await db_session.commit()
    await _open(db_session, "RESTAURANT")
    from app.tests.test_lot137_editeur_logiciel import _headers

    tenant.email = (await db_session.execute(select(Tenant.email).where(Tenant.id == tenant.id))).scalar_one()
    login = await client.post("/api/v1/auth/login", data={"username": tenant.email, "password": "supersecret123"})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    got = (await client.get("/api/v1/tenants/me/business-type", headers=headers)).json()
    assert {o["code"] for o in got["options"]} == {"RESTAURANT", got["business_type"]}
    refused = await client.put("/api/v1/tenants/me/business-type", headers=headers, json={"business_type": "SOFTWARE"})
    assert refused.status_code == 403
    assert (await client.put("/api/v1/tenants/me/business-type", headers=headers,
                             json={"business_type": "RESTAURANT"})).status_code == 200
    assert _headers  # même aide que le lot 137, inutilisée ici


# --- Prospection -----------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_closed_sectors_leave_the_daily_list_unless_invited(db_session):
    db_session.add_all([_prospect("r1", "RESTAURANT"), _prospect("c1", "ONLINE_STORE"),
                        _prospect("c2", "ONLINE_STORE", invited_at=datetime.now(timezone.utc))])
    await db_session.commit()
    lists = await pros.today(db_session, datetime.now(timezone.utc), 30, open_sectors={"RESTAURANT"})
    assert sorted(p.code for p in lists["to_send"]) == ["c2", "r1"]
    everything = await pros.today(db_session, datetime.now(timezone.utc), 30)
    assert sorted(p.code for p in everything["to_send"]) == ["c1", "c2", "r1"]


@pytest.mark.asyncio
async def test_no_campaign_email_to_a_closed_sector(db_session):
    campaign = ProspectCampaign(name="Commerce", sector="ONLINE_STORE", status="RUNNING", subject_1="Bonjour",
                                body_1="{bonjour}, {lien}")
    db_session.add(campaign)
    await db_session.flush()
    db_session.add(_prospect("m1", "ONLINE_STORE", email="m1@exemple.ci", campaign_id=campaign.id))
    await db_session.commit()
    await _open(db_session, "RESTAURANT")
    now = datetime.now(timezone.utc).replace(hour=10)
    picked, _ = await mailer.next_candidate(db_session, now)
    assert picked is None
    p = (await db_session.execute(select(Prospect).where(Prospect.code == "m1"))).scalar_one()
    p.invited_at = datetime.now(timezone.utc)
    await db_session.commit()
    picked, _ = await mailer.next_candidate(db_session, now)
    assert picked is not None and picked.code == "m1"


@pytest.mark.asyncio
async def test_a_closed_audit_link_does_not_open_naomy(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "naomy_whatsapp_number", "+225 05 09 77 73 33")
    monkeypatch.setattr(get_settings(), "naomy_whatsapp_numbers", "")
    db_session.add_all([_prospect("au1", "SOFTWARE"), _prospect("au2", "RESTAURANT")])
    await db_session.commit()
    await _open(db_session, "RESTAURANT")
    closed = await client.get("/audit/au1", headers=BROWSER)
    assert closed.status_code == 200 and "Bob arrive bientôt pour vous" in closed.text and "audit%20P-" not in closed.text
    assert "wa.me/2250509777333" in closed.text  # écrire à AgenC'AI
    opened = await client.get("/audit/au2", headers=BROWSER)
    assert "text=audit%20P-AU2" in opened.text


# --- Super Admin ------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_super_admin_sectors_and_invitations(client, db_session):
    owner, sales = await _member(db_session, "OWNER", name="Thérèse"), await _member(db_session, "SALES", name="Noé")
    await _open(db_session, "RESTAURANT")
    view = (await client.get("/api/v1/superadmin/sectors", headers=_h(sales))).json()
    assert {s["code"]: s["open"] for s in view["sectors"]}["RESTAURANT"] is True and view["invite_days"] == 30
    assert (await client.put("/api/v1/superadmin/sectors/SOFTWARE", headers=_h(sales), json={"open": True})).status_code == 403
    r = await client.put("/api/v1/superadmin/sectors/SOFTWARE", headers=_h(owner), json={"open": True})
    assert r.status_code == 200 and r.json()["changed_by"] == "Thérèse"
    assert {s["code"] for s in r.json()["sectors"] if s["open"]} == {"RESTAURANT", "SOFTWARE"}
    assert (await client.put("/api/v1/superadmin/sectors/INCONNU", headers=_h(owner), json={"open": True})).status_code == 404
    assert (await client.post("/api/v1/superadmin/sector-invitations", headers=_h(sales),
                              json={"sector": "REAL_ESTATE", "company": "Agence"})).status_code == 403
    inv = (await client.post("/api/v1/superadmin/sector-invitations", headers=_h(owner),
                             json={"sector": "REAL_ESTATE", "company": "Agence du Parc", "note": "rencontrée au salon"})).json()
    assert inv["state"] == "ACTIVE" and inv["link"].endswith(inv["link"].rsplit("/", 1)[1]) and "/invitation/" in inv["link"]
    revoked = (await client.delete(f"/api/v1/superadmin/sector-invitations/{inv['id']}", headers=_h(owner))).json()
    assert revoked["state"] == "REVOKED" and revoked["link"] is None
    p = _prospect("sa1", "REAL_ESTATE")
    db_session.add(p)
    await db_session.commit()
    detail = (await client.get(f"/api/v1/superadmin/prospects/{p.id}", headers=_h(owner))).json()
    assert detail["sector_open"] is False and detail["invited_at"] is None
    assert (await client.put(f"/api/v1/superadmin/prospects/{p.id}/invite", headers=_h(sales), json={"invited": True})).status_code == 403
    invited = (await client.put(f"/api/v1/superadmin/prospects/{p.id}/invite", headers=_h(owner), json={"invited": True})).json()
    assert invited["invited_by"] == "Thérèse" and invited["invited_at"]
    removed = (await client.put(f"/api/v1/superadmin/prospects/{p.id}/invite", headers=_h(owner), json={"invited": False})).json()
    assert removed["invited_at"] is None


@pytest.mark.asyncio
async def test_the_restaurant_switch_is_the_restaurant_sector(client, db_session):
    owner, sales = await _member(db_session, "OWNER", name="Thérèse"), await _member(db_session, "SALES", name="Noé")
    await _open(db_session)
    assert (await client.put("/api/v1/superadmin/prospects/today/restaurants", headers=_h(sales),
                             json={"enabled": True})).status_code == 403
    on = (await client.put("/api/v1/superadmin/prospects/today/restaurants", headers=_h(owner), json={"enabled": True})).json()
    assert on["restaurants"]["enabled"] is True and on["restaurants"]["open_sectors"] == ["RESTAURANT"]
    assert await sector_access.open_sectors(db_session) == {"RESTAURANT"}


def test_the_migration_keeps_the_old_restaurant_switch():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[2] / "alembic" / "versions" / "c30c9f5a1b68_lot_138_secteurs_ouverts.py").read_text(encoding="utf-8")
    assert "WHERE restaurants_enabled) THEN" in text and '[\\"RESTAURANT\\"]' in text and "ELSE '[]'::json" in text


def test_pages_hide_closed_sectors():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "static"
    demo = (root / "instant-demo" / "index.html").read_text(encoding="utf-8")
    assert '"/api/v1/demo/sectors"' in demo and 'id="sector-closed"' in demo and demo.count('data-sector="') == 5
    dashboard = (root / "dashboard" / "index.html").read_text(encoding="utf-8")
    assert 'id="signup-closed"' in dashboard and "o.closed_message" in dashboard
    admin = (root / "superadmin" / "index.html").read_text(encoding="utf-8")
    for marker in ("function openSectors()", "Inviter malgré le secteur fermé", '"sectors.manage"', "/api/v1/superadmin/sector-invitations"):
        assert marker in admin, marker


@pytest.mark.asyncio
async def test_a_settings_row_without_a_choice_keeps_everything_open(db_session):
    db_session.add(PlatformSettings(id=1))  # ligne créée par un autre réglage, secteurs jamais choisis
    await db_session.commit()
    assert await sector_access.open_sectors(db_session) == set(sector_access.all_sectors())


@pytest.mark.asyncio
async def test_an_oversized_invitation_token_is_refused_before_any_lookup():
    assert await sector_access.active_invitation(None, "x" * 33) is None
    assert await sector_access.active_invitation(None, "") is None


@pytest.mark.asyncio
async def test_an_invitation_is_only_used_by_a_signup_in_its_sector(client, db_session, email_code):
    await _open(db_session, "RESTAURANT")
    inv = await sector_access.create_invitation(db_session, "SOFTWARE", "Kalo", None, "Thérèse")
    await db_session.commit()
    assert (await _signup(client, email_code, "RESTAURANT", {sector_access.INVITE_COOKIE: inv.token})).status_code == 201
    kept = (await db_session.execute(select(SectorInvitation).execution_options(populate_existing=True))).scalar_one()
    assert kept.used_at is None  # le restaurant ouvert n'a pas consommé l'invitation « logiciel »


@pytest.mark.asyncio
async def test_a_used_invitation_cannot_be_revoked(client, db_session):
    owner = await _member(db_session, "OWNER", name="Thérèse")
    inv = await sector_access.create_invitation(db_session, "SOFTWARE", "Kalo", None, "Thérèse")
    inv.used_at = datetime.now(timezone.utc)
    await db_session.commit()
    r = (await client.delete(f"/api/v1/superadmin/sector-invitations/{inv.id}", headers=_h(owner))).json()
    assert r["state"] == "USED"
    assert (await client.delete(f"/api/v1/superadmin/sector-invitations/{uuid.uuid4()}", headers=_h(owner))).status_code == 404


@pytest.mark.asyncio
async def test_revoking_twice_keeps_the_first_date(client, db_session):
    owner = await _member(db_session, "OWNER", name="Thérèse")
    inv = await sector_access.create_invitation(db_session, "SOFTWARE", "Kalo", None, "Thérèse")
    first = datetime.now(timezone.utc) - timedelta(days=2)
    inv.revoked_at = first
    await db_session.commit()
    await client.delete(f"/api/v1/superadmin/sector-invitations/{inv.id}", headers=_h(owner))
    again = (await db_session.execute(select(SectorInvitation).execution_options(populate_existing=True))).scalar_one()
    assert abs((again.revoked_at.replace(tzinfo=timezone.utc) if again.revoked_at.tzinfo is None else again.revoked_at) - first) < timedelta(seconds=1)
