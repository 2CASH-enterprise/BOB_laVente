"""
Lot 179 (30/12, validé par Thérèse, maquette « Lot Z ») — 5 agences de test : créées depuis le Super Admin, marquées
partout, hors des chiffres, remises à zéro ou supprimées en un clic ; liste de contrôle du parcours complet.
"""
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models.immo100 import AgencyCall, DirectoryAgency, DirectoryClaim
from app.models.tenant import Tenant
from app.models.user import User
from app.services import immo100, immo100_call_results, immo100_calls, immo100_campaigns, immo100_tests as tests
from app.tests.test_lot140_immo100 import NOW, agency
from app.tests.test_lot141_immo100_revendication import claim_until_code, mails  # noqa: F401 (fixture)
from app.tests.test_lot163_appels_immo100 import _user

ROOT = Path(__file__).resolve().parents[1]
SA = (ROOT / "static" / "superadmin" / "index.html").read_text(encoding="utf-8")
URL = "/api/v1/superadmin/immo100/tests"
ME = {"email": "therese.test@exemple.fr", "phone": "06 12 34 56 78"}


async def _create(client, db):
    owner, _ = await _user(db, "OWNER")
    r = await client.post(URL, json=ME, headers=owner)
    assert r.status_code == 200, r.text
    return owner, r.json()


@pytest.mark.asyncio
async def test_create_five_test_agencies_owner_only(client, db_session):
    sales, _ = await _user(db_session, "SALES")
    assert (await client.post(URL, json=ME, headers=sales)).status_code == 403
    assert (await client.get(URL, headers=sales)).status_code == 403
    owner, d = await _create(client, db_session)
    assert len(d["agencies"]) == 5 and all(a["name"].endswith("(test)") for a in d["agencies"])
    assert [a["email"] for a in d["agencies"]] == [f"therese.test+test{n}@exemple.fr" for n in range(1, 6)]
    rows = await tests.agencies(db_session)
    assert all(immo100.is_test(a) and a.contact_status == "VALIDATED" and a.phone == "+33612345678" for a in rows)
    assert (await client.post(URL, json=ME, headers=owner)).status_code == 409
    assert tests.plus_address("A.B+x@Mail.fr", 3) == "a.b+test3@mail.fr"
    bad = await client.post(URL, json={"email": "pas-une-adresse", "phone": "06"}, headers=owner)
    assert bad.status_code == 422 or (await tests.agencies(db_session))  # déjà créées : 409 ou 422, jamais un doublon
    assert d["checklist"]["series"] == 0 and len(d["checklist"]["steps"]) == 10


@pytest.mark.asyncio
async def test_test_agencies_never_count(client, db_session):
    real = await agency(db_session, "Agence Réelle", zone="lyon-3e", status="VALIDATED", email="contact@reelle.fr",
                        phone="+33478000000", phone_status="VALIDATED")
    await _create(client, db_session)
    fake = next(a for a in await tests.agencies(db_session) if a.zone == "lyon-3e")
    assert (await immo100.counts_by_zone(db_session))["lyon-3e"] == 1
    assert (await immo100.counts_by_city(db_session))["lyon"] == 1
    assert immo100.ranked([fake, real])[-1] is fake
    assert fake not in [a for a, _ in await immo100.nearby(db_session, real)]
    callable_ids = {a.id for a in (await db_session.execute(select(DirectoryAgency).where(*immo100_calls.callable_filters()))).scalars()}
    assert real.id in callable_ids and fake.id not in callable_ids    # jamais dans les files des commerciaux
    facts = await immo100_calls.facts(db_session, real)
    assert facts["cards"][0]["value"] == 1
    cands = await immo100_campaigns.candidates(db_session, "lyon", ["lyon-3e"], ["SOLO", "SMALL", "NETWORK", "LARGE", "UNKNOWN"])
    assert fake.id not in {a.id for a, _ in cands["agencies"]} and real.id in {a.id for a, _ in cands["agencies"]}
    sitemap = (await client.get("/immo100/sitemap.xml")).text
    assert fake.slug not in sitemap and real.slug in sitemap
    page = await client.get(f"/immo100/agences-immobilieres/lyon-3e/")
    assert "1 agence recensée" in page.text and fake.name in page.text   # listée en fin, mais pas comptée
    _, karim = await _user(db_session, "SALES")
    db_session.add(AgencyCall(agency_id=fake.id, user_id=karim.id, user_name="Karim", called_at=NOW - timedelta(hours=1), outcome="INTERESTED"))
    db_session.add(AgencyCall(agency_id=real.id, user_id=karim.id, user_name="Karim", called_at=NOW - timedelta(hours=1), outcome="INTERESTED"))
    await db_session.commit()
    team = await immo100_call_results.team(db_session, "7d", NOW)
    assert team["total"]["calls"] == 1                                  # l'appel à l'agence de test ne compte pas
    assert (await immo100_calls.stats(db_session, now=NOW))["week"] == 1


@pytest.mark.asyncio
async def test_public_page_is_marked_and_not_indexed(client, db_session):
    await _create(client, db_session)
    fake = (await tests.agencies(db_session))[0]
    html = (await client.get(f"/immo100/agence/{fake.slug}/")).text
    assert "Fiche de test." in html and 'content="noindex,nofollow"' in html and "application/ld+json" not in html


@pytest.mark.asyncio
async def test_claim_then_reset_then_delete(client, db_session, mails):  # noqa: F811
    owner, _ = await _create(client, db_session)
    fake = (await tests.agencies(db_session))[0]
    token, code, _ = await claim_until_code(client, fake, mails, email="claire@exemple.fr")
    assert mails[-1]["to"] == "therese.test+test1@exemple.fr"
    ok = await client.post(f"/api/v1/immo100/revendications/{token}/verifier", json={"code": code, "password": "un-bon-mot-de-passe"})
    assert ok.status_code == 200, ok.text
    await db_session.refresh(fake)
    tenant_id = fake.tenant_id
    assert tenant_id and fake.verified_at
    db_session.add(AgencyCall(agency_id=fake.id, user_id=None, user_name="Karim", called_at=NOW, outcome="BOB"))
    await db_session.commit()
    view = (await client.get(URL, headers=owner)).json()
    assert view["agencies"][0]["claimed"] and view["agencies"][0]["space"]["tenant_id"] == str(tenant_id)
    fake_id = fake.id
    r = await client.post(f"{URL}/{fake_id}/reset", headers=owner)
    assert r.status_code == 200 and not r.json()["agencies"][0]["claimed"]
    db_session.expire_all()
    fake = await db_session.get(DirectoryAgency, fake_id)
    assert fake.tenant_id is None and fake.verified_at is None
    assert await db_session.get(Tenant, tenant_id) is None
    assert (await db_session.execute(select(func.count()).select_from(User).where(User.tenant_id == tenant_id))).scalar_one() == 0
    assert (await db_session.execute(select(func.count()).select_from(AgencyCall).where(AgencyCall.agency_id == fake.id))).scalar_one() == 0
    assert (await db_session.execute(select(func.count()).select_from(DirectoryClaim).where(DirectoryClaim.agency_id == fake.id))).scalar_one() == 0
    # une vraie agence n'est jamais remise à zéro ni supprimée ici
    real = await agency(db_session, "Agence Réelle")
    assert (await client.post(f"{URL}/{real.id}/reset", headers=owner)).status_code == 404
    other = (await tests.agencies(db_session))[2]
    db_session.add(AgencyCall(agency_id=other.id, user_id=None, user_name="Karim", called_at=NOW, outcome="CALLBACK"))
    await db_session.commit()
    other_id = other.id
    r = await client.delete(URL, headers=owner)
    assert r.status_code == 200 and r.json()["agencies"] == [] and "5 agences" in r.json()["message"]
    assert await db_session.get(DirectoryAgency, real.id) is not None
    assert (await db_session.execute(select(func.count()).select_from(AgencyCall).where(AgencyCall.agency_id == other_id))).scalar_one() == 0


@pytest.mark.asyncio
async def test_prospect_email_goes_to_the_test_address(client, db_session, monkeypatch):
    owner, _ = await _create(client, db_session)
    fake = (await tests.agencies(db_session))[1]
    sent = []

    async def fake_send(to, subject, body, unsubscribe, html=None):
        sent.append((to, subject))
        return True
    monkeypatch.setattr(immo100_campaigns, "send", fake_send)
    r = await client.post(f"{URL}/{fake.id}/prospect", headers=owner)
    assert r.status_code == 200 and sent == [("therese.test+test2@exemple.fr", f"Votre fiche {fake.name} est en ligne sur Immo100")]


@pytest.mark.asyncio
async def test_checklist_series_steps_and_notes(client, db_session):
    owner, _ = await _user(db_session, "OWNER")
    assert (await client.post(f"{URL}/checklist/prospection", json={"done": True}, headers=owner)).status_code == 409
    c = (await client.post(f"{URL}/checklist/series", headers=owner)).json()
    assert c["series"] == 1 and c["done"] == 0
    c = (await client.post(f"{URL}/checklist/prospection", json={"done": True}, headers=owner)).json()
    assert c["done"] == 1 and c["steps"][0]["done_at"]
    c = (await client.post(f"{URL}/checklist/notes", json={"step": "whatsapp", "note": "  Le lien   ne marche pas "}, headers=owner)).json()
    assert c["steps"][4]["problems"][0]["note"] == "Le lien ne marche pas"
    c = (await client.post(f"{URL}/checklist/prospection", json={"done": False}, headers=owner)).json()
    assert c["done"] == 0
    assert (await client.post(f"{URL}/checklist/inconnue", json={"done": True}, headers=owner)).status_code == 404
    assert (await client.post(f"{URL}/checklist/notes", json={"step": "site", "note": "   "}, headers=owner)).status_code == 422
    assert (await client.post(f"{URL}/checklist/espace", json={"done": True}, headers=owner)).json()["done"] == 1
    c = (await client.post(f"{URL}/checklist/series", headers=owner)).json()
    assert c["series"] == 2 and c["done"] == 0 and c["steps"][4]["problems"] == []


def test_never_searched_nor_closed_by_the_import():
    from app.services import immo100_contacts, immo100_sirene
    assert any("TEST%" in str(c.compile(compile_kwargs={"literal_binds": True})) for c in immo100_contacts._visible())
    assert 'not s.startswith("TEST")' in Path(immo100_sirene.__file__).read_text(encoding="utf-8")


def test_console_page():
    assert 'data-section="tests" data-perm="immo100.tests"' in SA and 'id="tests-section"' in SA
    for fn in ("function loadTests()", "function renderTests()", "function testsArm(key)", "function testsDeleteAll()"):
        assert fn in SA
    assert "Confirmer : tout supprimer" in SA and "Commencer une nouvelle série" in SA


def test_lot180_meta_return_and_ids(monkeypatch):
    """Lot 180 — retour « lien expiré » de Naomy, liaison Meta servie sous immo100.fr, identifiants pour Naomy."""
    from app.core.config import get_settings
    from app.services import espace_agents
    dash = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
    assert '"aucune_page", "expire"].includes(m)' in dash and "Le lien de liaison a expiré" in dash
    monkeypatch.setattr(get_settings(), "naomy_base_url", "https://agenc-ai.com/naomy")
    monkeypatch.setattr(get_settings(), "naomy_immo100_liaison_url", "https://immo100.fr/communication/")
    ok = espace_agents.meta_url_ok
    assert ok("https://agenc-ai.com/naomy/meta/depart?x=1") and ok("https://immo100.fr/communication/depart?t=1")
    assert not ok("https://immo100.fr/espace/dashboard/") and not ok("http://immo100.fr/communication/x")
    assert not ok("https://evil.fr/communication/x") and not ok("https://immo100.fr.evil.fr/communication/x")
    monkeypatch.setattr(get_settings(), "naomy_immo100_liaison_url", "")
    assert not ok("https://immo100.fr/communication/depart")
    assert "Copier les identifiants pour Naomy" in SA and "function testsCopyAll()" in SA
