"""
Lot 139 (16/12, validé par Thérèse) — page Formations d'AgenC'AI (agenc-ai.com/formations/) : masterclass « Votre
business à l'ère de l'IA » (15/01/2027, 17 h GMT, 5 000 FCFA, 50 inscrits minimum, pas de replay) avec inscription
sur le site et paiement Mobile Money déclaré ; plaquette des formations entreprises contre un e-mail et un pays.
Un e-mail à l'équipe à chaque étape, aucune confirmation automatique, rien dans le Super Admin. Conservation 3 ans.
"""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.training import TrainingLead, TrainingRegistration
from app.services import email_service, trainings

STATIC = Path(__file__).resolve().parents[1] / "static"
PERSON = {"full_name": "Awa Koné", "whatsapp": "+225 07 07 07 07 07", "email": "Awa.Kone@Exemple.ci",
          "country": "Côte d'Ivoire", "profile": "Commerçant ou indépendant", "consent": True}
BEFORE = datetime(2027, 1, 10, tzinfo=timezone.utc)


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw) or True)
    monkeypatch.setattr(trainings, "now_utc", lambda: BEFORE)
    return sent


@pytest.fixture
def momo(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "formations_momo_number", "+225 07 11 22 33 44")
    monkeypatch.setattr(s, "formations_momo_operator", "Orange Money")


# --- Session ------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_session_view(client, mails):
    s = (await client.get("/api/v1/formations/session")).json()
    assert s["starts_at"] == "2027-01-15T17:00:00+00:00" and s["price_fcfa"] == 5000 and s["min_attendees"] == 50
    assert s["open"] is True and s["payment"] == {"number": None, "operator": None}
    assert "Votre business à l'ère de l'IA" in s["title"] and "Cameroun" in s["countries"] and "Étudiant" in s["profiles"]


def test_open_until_the_start():
    start = trainings.SESSION["starts_at"]
    assert trainings.is_open(start - timedelta(seconds=1)) and not trainings.is_open(start)


# --- Inscription --------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_register_stores_and_emails_the_person_and_the_team(client, db_session, mails):
    r = await client.post("/api/v1/formations/inscriptions", json=PERSON)
    assert r.status_code == 201, r.text
    body = r.json()
    assert re.fullmatch(r"F-[A-HJKMNP-Z2-9]{5}", body["reference"]) and body["created"] is True
    row = (await db_session.execute(select(TrainingRegistration))).scalar_one()
    assert (row.email, row.whatsapp, row.full_name, row.session_code) == ("awa.kone@exemple.ci", "+2250707070707",
                                                                          "Awa Koné", "MC-2027-01")
    assert row.session_starts_at.replace(tzinfo=None) == datetime(2027, 1, 15, 17, 0) and row.paid_declared_at is None
    to_person, to_team = mails
    assert to_person["to"] == "awa.kone@exemple.ci" and row.reference in to_person["subject"]
    assert "sous 24 h" in to_person["body"] and "pas de replay" in to_person["body"] and "50 inscrits" in to_person["body"]
    assert "groupe WhatsApp" in to_person["body"] and "/formations/?ref=" + row.reference in to_person["body"]
    assert to_person["reply_to"] == "contact@agenc-ai.com"
    assert to_team["to"] == "contact@agenc-ai.com" and to_team["reply_to"] == "awa.kone@exemple.ci"
    assert "+2250707070707" in to_team["body"] and "Côte d'Ivoire" in to_team["body"] and row.reference in to_team["subject"]


@pytest.mark.asyncio
async def test_register_with_mobile_money_number(client, mails, momo):
    r = await client.post("/api/v1/formations/inscriptions", json=PERSON)
    assert r.json()["payment"] == {"number": "+225 07 11 22 33 44", "operator": "Orange Money"}
    assert "5 000 FCFA par Mobile Money au +225 07 11 22 33 44 (Orange Money)" in mails[0]["body"]
    assert "sous 24 h" not in mails[0]["body"]


@pytest.mark.asyncio
async def test_same_email_keeps_the_first_registration(client, db_session, mails):
    first = (await client.post("/api/v1/formations/inscriptions", json=PERSON)).json()
    again = await client.post("/api/v1/formations/inscriptions",
                              json={**PERSON, "whatsapp": "+237 6 99 99 99 99", "email": "awa.kone@exemple.ci"})
    assert again.status_code == 201 and again.json() == {**first, "created": False}
    rows = (await db_session.execute(select(TrainingRegistration))).scalars().all()
    assert len(rows) == 1 and rows[0].whatsapp == "+2250707070707"  # personne ne change le numéro d'un autre
    assert [m["to"] for m in mails] == ["awa.kone@exemple.ci", "contact@agenc-ai.com", "awa.kone@exemple.ci"]


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("full_name", " "), ("full_name", "A"), ("full_name", "<b>Awa</b>"),
                                         ("whatsapp", "0707"), ("whatsapp", "+225 07 abc"), ("whatsapp", "22+5070707"),
                                         ("email", "awa@"), ("email", "awa kone@x.ci"), ("country", "Narnia"),
                                         ("profile", "Pirate"), ("consent", False)])
async def test_register_checks_each_field(client, db_session, mails, field, value):
    r = await client.post("/api/v1/formations/inscriptions", json={**PERSON, field: value})
    assert r.status_code == 422 and r.json()["detail"]["field"] == field
    assert (await db_session.execute(select(TrainingRegistration))).first() is None and mails == []


@pytest.mark.asyncio
async def test_registrations_close_at_the_start(client, db_session, monkeypatch, mails):
    monkeypatch.setattr(trainings, "now_utc", lambda: trainings.SESSION["starts_at"])
    assert (await client.get("/api/v1/formations/session")).json()["open"] is False
    r = await client.post("/api/v1/formations/inscriptions", json=PERSON)
    assert r.status_code == 409 and "closes" in r.json()["detail"]["message"]
    assert (await db_session.execute(select(TrainingRegistration))).first() is None


@pytest.mark.asyncio
async def test_honeypot_pretends_and_stores_nothing(client, db_session, mails):
    r = await client.post("/api/v1/formations/inscriptions", json={**PERSON, "website": "http://spam"})
    assert r.status_code == 201 and r.json()["reference"].startswith("F-")
    r = await client.post("/api/v1/formations/plaquette", json={"email": "x@y.com", "country": "Cameroun", "website": "z"})
    assert r.status_code == 200
    assert (await db_session.execute(select(TrainingRegistration))).first() is None
    assert (await db_session.execute(select(TrainingLead))).first() is None and mails == []


@pytest.mark.asyncio
async def test_rate_limited(client, mails):
    for i in range(10):
        assert (await client.post("/api/v1/formations/inscriptions", json={**PERSON, "email": f"p{i}@x.ci"})).status_code == 201
    r = await client.post("/api/v1/formations/inscriptions", json={**PERSON, "email": "p10@x.ci"})
    assert r.status_code == 429


@pytest.mark.asyncio
async def test_email_failure_never_blocks(client, db_session, monkeypatch):
    monkeypatch.setattr(trainings, "now_utc", lambda: BEFORE)

    def boom(**kw):
        raise RuntimeError("smtp")
    monkeypatch.setattr(email_service, "send_email", boom)
    assert (await client.post("/api/v1/formations/inscriptions", json=PERSON)).status_code == 201


# --- Paiement déclaré -----------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_declare_payment(client, db_session, mails):
    ref = (await client.post("/api/v1/formations/inscriptions", json=PERSON)).json()["reference"]
    r = await client.post("/api/v1/formations/inscriptions/paiement",
                          json={"reference": ref.lower(), "email": "AWA.kone@exemple.ci", "transaction": "MP261216.1045.A12345",
                                "payer": "+225 05 05 05 05 05"})
    assert r.status_code == 200 and r.json() == {"declared": True}
    row = (await db_session.execute(select(TrainingRegistration))).scalar_one()
    await db_session.refresh(row)
    assert (row.transaction_ref, row.payer_phone) == ("MP261216.1045.A12345", "+2250505050505") and row.paid_declared_at
    team = mails[-1]
    assert team["to"] == "contact@agenc-ai.com" and "à vérifier" in team["subject"] and ref in team["subject"]
    assert "MP261216.1045.A12345" in team["body"] and "+2250505050505" in team["body"]


@pytest.mark.asyncio
async def test_declare_payment_needs_reference_and_email(client, db_session, mails):
    ref = (await client.post("/api/v1/formations/inscriptions", json=PERSON)).json()["reference"]
    pay = {"reference": ref, "email": "awa.kone@exemple.ci", "transaction": "TX12345", "payer": "+2250505050505"}
    r = await client.post("/api/v1/formations/inscriptions/paiement", json={**pay, "email": "autre@exemple.ci"})
    assert r.status_code == 404
    other = "F-22222" if ref != "F-22222" else "F-33333"
    assert (await client.post("/api/v1/formations/inscriptions/paiement", json={**pay, "reference": other})).status_code == 404
    for field, value in [("reference", "7K3QX"), ("reference", "F-0O1IL"), ("email", "x"), ("transaction", "12"),
                         ("payer", "abc")]:
        r = await client.post("/api/v1/formations/inscriptions/paiement", json={**pay, field: value})
        assert r.status_code == 422 and r.json()["detail"]["field"] == field
    row = (await db_session.execute(select(TrainingRegistration))).scalar_one()
    assert row.paid_declared_at is None and len(mails) == 2


# --- Plaquette ------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_brochure_request(client, db_session, mails):
    r = await client.post("/api/v1/formations/plaquette", json={"email": "DAF@Banque.cm", "country": "Cameroun"})
    assert r.status_code == 200
    assert r.json()["url"].endswith("/agencai/formations/AgenCAI-Formations-entreprises-2027.pdf")
    lead = (await db_session.execute(select(TrainingLead))).scalar_one()
    assert (lead.email, lead.country, lead.requests) == ("daf@banque.cm", "Cameroun", 1) and re.fullmatch(r"[0-9a-f]{32}", lead.token)
    to_person, to_team = mails
    assert to_person["to"] == "daf@banque.cm" and r.json()["url"] in to_person["body"]
    assert f"/api/v1/formations/desinscription/{lead.token}" in to_person["body"]
    assert to_team["to"] == "contact@agenc-ai.com" and "Cameroun" in to_team["subject"] and "déjà" not in to_team["body"]
    await client.post("/api/v1/formations/plaquette", json={"email": "daf@banque.cm", "country": "Côte d'Ivoire"})
    await db_session.refresh(lead)
    assert (lead.requests, lead.country) == (2, "Côte d'Ivoire") and "2 demandes au total" in mails[-1]["body"]


@pytest.mark.asyncio
async def test_brochure_checks(client, db_session, mails):
    for body, field in [({"email": "daf", "country": "Cameroun"}, "email"), ({"email": "a@b.cm", "country": ""}, "country")]:
        r = await client.post("/api/v1/formations/plaquette", json=body)
        assert r.status_code == 422 and r.json()["detail"]["field"] == field
    assert (await db_session.execute(select(TrainingLead))).first() is None and mails == []


@pytest.mark.asyncio
async def test_unsubscribe_then_request_again(client, db_session, mails, monkeypatch):
    await client.post("/api/v1/formations/plaquette", json={"email": "daf@banque.cm", "country": "Cameroun"})
    lead = (await db_session.execute(select(TrainingLead))).scalar_one()
    r = await client.get(f"/api/v1/formations/desinscription/{lead.token}")
    assert r.status_code == 200 and "ne recevrez plus" in r.text
    await db_session.refresh(lead)
    first = lead.unsubscribed_at
    assert first is not None
    monkeypatch.setattr(trainings, "now_utc", lambda: BEFORE + timedelta(days=5))
    assert (await client.get(f"/api/v1/formations/desinscription/{lead.token}")).status_code == 200
    await db_session.refresh(lead)
    assert lead.unsubscribed_at == first  # le second clic ne change pas la date
    assert (await client.get("/api/v1/formations/desinscription/" + "0" * 32)).status_code == 404
    assert (await client.get("/api/v1/formations/desinscription/<script>")).status_code == 404
    await client.post("/api/v1/formations/plaquette", json={"email": "daf@banque.cm", "country": "Cameroun"})
    await db_session.refresh(lead)
    assert lead.unsubscribed_at is None  # elle redemande la plaquette : de nouveau joignable


# --- Conservation -------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_purge_after_three_years(client, db_session, mails):
    await client.post("/api/v1/formations/inscriptions", json=PERSON)
    await client.post("/api/v1/formations/plaquette", json={"email": "daf@banque.cm", "country": "Cameroun"})
    start = trainings.SESSION["starts_at"]
    # demande de plaquette le 10/01/2027 (5 jours avant la session) : effacée 3 ans + 1 jour après
    assert await trainings.purge(db_session, now=BEFORE + timedelta(days=3 * 365)) == {"registrations": 0, "leads": 0}
    assert await trainings.purge(db_session, now=start + timedelta(days=3 * 365)) == {"registrations": 0, "leads": 1}
    assert await trainings.purge(db_session, now=start + timedelta(days=3 * 365 + 2)) == {"registrations": 1, "leads": 0}
    assert (await db_session.execute(select(TrainingRegistration))).first() is None


@pytest.mark.asyncio
async def test_purge_keeps_recent_leads(client, db_session, mails):
    await client.post("/api/v1/formations/plaquette", json={"email": "daf@banque.cm", "country": "Cameroun"})
    assert await trainings.purge(db_session, now=BEFORE + timedelta(days=365)) == {"registrations": 0, "leads": 0}


def test_purge_is_scheduled_every_night():
    from app.workers.celery_app import celery_app

    entry = celery_app.conf.beat_schedule["trainings-purge"]
    assert entry["task"] == "app.workers.trainings.purge_trainings_task"
    assert "app.workers.trainings" in celery_app.conf.include


# --- Petites fonctions ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [("+225 07 07 07 07 07", "+2250707070707"), ("00237 6 77 84 29 29", "+237677842929"),
                                          ("(+33) 7.44.17.74.30", None), ("+33 7-44-17-74-30", "+33744177430"),
                                          ("1234567", None), ("+1234567890123456", None), ("", None), (None, None)])
def test_clean_phone(raw, expected):
    assert trainings.clean_phone(raw) == expected


def test_reference_and_text_helpers():
    for _ in range(50):
        assert trainings.REFERENCE_RE.match(trainings.new_reference())
    assert trainings.clean_text("  Awa   Koné ", 120) == "Awa Koné" and trainings.clean_text("x" * 121, 120) is None
    assert trainings.fcfa(5000) == "5 000 FCFA" and trainings.clean_email(" A@B.CI ") == "a@b.ci"
    assert trainings.clean_email("a@b") is None and trainings.clean_email("a" * 250 + "@b.ci") is None


@pytest.mark.asyncio
async def test_unsubscribe_rejects_malformed_tokens_without_reading_the_database():
    for token in ["", "<script>", "A" * 32, "0" * 31, "0" * 33]:
        assert await trainings.unsubscribe(None, token) is False


def test_page_url(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "public_base_url", "https://agenc-ai.com/bob")
    assert trainings.page_url() == "https://agenc-ai.com/formations/"
    monkeypatch.setattr(s, "public_base_url", "http://localhost:8000")
    assert trainings.page_url() == "http://localhost:8000/agencai/formations/"


# --- Pages ------------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_page_and_files_are_served(client):
    r = await client.get("/agencai/formations/")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    page = r.text
    assert "Votre business à l'ère de l'IA : plus de clients, moins de temps perdu" in page
    assert 'href="https://agenc-ai.com/formations/"' in page and "noindex" not in page
    assert "BA International Consulting" in page and "+237 6 77 84 29 29" in page and "+225 05 75 80 24 40" in page
    assert 'var API = "/bob/api/v1/formations"' in page and 'Date.parse("2027-01-15T17:00:00Z")' in page
    assert "Naomy" not in page  # la masterclass ne doit pas avoir l'air de vendre Naomy
    assert not re.search(r"\son[a-z]+=\"", page)  # lot 70 : aucun texte dans un attribut on…
    for name, kind in [("AgenCAI-Formations-entreprises-2027.pdf", "application/pdf"), ("agent-demo.jpg", "image/jpeg")]:
        f = await client.get(f"/agencai/formations/{name}")
        assert f.status_code == 200 and f.headers["content-type"].startswith(kind)


@pytest.mark.asyncio
async def test_menus_and_legal_pages(client):
    home = (STATIC / "agencai" / "index.html").read_text(encoding="utf-8")
    assert 'href="/formations/"' not in home  # 16/12 : page accessible seulement par lien direct
    terms = (await client.get("/legal/formations.html")).text
    assert "Conditions des formations" in terms and "50 pour la masterclass du 15 janvier 2027" in terms
    assert "remboursés intégralement" in terms and "Aucun enregistrement (replay)" in terms
    cgu = (STATIC / "legal" / "cgu.html").read_text(encoding="utf-8")
    assert "legal/formations.html" not in cgu and "masterclass" not in cgu.lower()  # 16/12 : les CGU ne parlent pas des formations
    assert "legal/formations.html" not in (STATIC / "legal" / "mentions-legales.html").read_text(encoding="utf-8")
    assert 'href="/legal/formations.html"' in (STATIC / "agencai" / "formations" / "index.html").read_text(encoding="utf-8")
    privacy = (STATIC / "legal" / "privacy.html").read_text(encoding="utf-8")
    assert "<h3>Formations</h3>" in privacy and "<h3>Training courses</h3>" in privacy
    assert "3 ans après la session, puis effacé" in privacy and "3 years after your last request, then erased" in privacy
