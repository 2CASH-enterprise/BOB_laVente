"""
Lot 170 (28/12, maquette « Lot Q » validée par Thérèse) — « Bob au téléphone » : l'agent téléphonique des agences
(voix et ligne chez CallBoxAI, contrat Bob ↔ CallBoxAI v1). Adresses /voix signées, réglages et appels dans l'espace
agence, récapitulatif à 12 h et 19 h (urgent tout de suite), transcriptions gardées 12 mois.
"""
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.appointment_request import AppointmentRequest
from app.models.appointment_settings import TenantAppointmentSettings
from app.models.call_consent import CallConsent
from app.models.conversation import Message
from app.models.customer import Customer
from app.models.phone_agent import PhoneAgent, PhoneCall
from app.models.product import Product
from app.models.tenant import TenantPlan
from app.services import call_consent, product_sheets as ps, voice_agent as va
from app.tests.test_booking import ALL_DAY
from app.tests.test_lot140_immo100 import mails, member  # noqa: F401 — fixture « mails »
from app.tests.test_lot154_annonce import RENT, SALE, _agency

ROOT = Path(__file__).resolve().parents[1]
SECRET = "s" * 64
CALLER = "+33612345678"


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setattr(get_settings(), "bob_callbox_secret", SECRET)


async def _setup(db, plan=TenantPlan.PRO, active=True):
    agency = await _agency(db)
    agency.plan = plan
    db.add(TenantAppointmentSettings(tenant_id=agency.id, online_booking=True, opening_hours=ALL_DAY, slot_minutes=60, capacity=1))
    agent = PhoneAgent(tenant_id=agency.id, active=active, status="ACTIF" if active else "OFF", display_name="Lumière Immobilier",
                       hours={str(d): [["09:00", "19:00"]] for d in range(6)}, whatsapp_text="04 78 12 34 56",
                       transfer_number="+33611111111", minutes_cap=300)
    db.add(agent)

    def flat(name, raw, price, stock=1, code="APPARTEMENT"):
        return Product(tenant_id=agency.id, sku=uuid.uuid4().hex[:8], name=name, price=Decimal(price), currency="EUR",
                       stock_quantity=stock, active=True, bob_category=code, sheet=ps.normalize_sheet(code, raw))

    db.add_all([flat("T3 Croix-Rousse", SALE, 320000), flat("T2 Jean Macé", RENT, 900),
                flat("Studio classé G", {**RENT, "dpe": "G"}, 500), flat("T4 vendu", SALE, 400000, stock=0)])
    await db.commit()
    return agency


async def _post(client, path, payload, secret=SECRET, ts=None):
    body = json.dumps(payload).encode()
    ts = str(ts or int(time.time()))
    headers = {"X-Voix-Version": "1", "X-Voix-Horodatage": ts, "X-Voix-Signature": va.sign(secret, ts, body),
               "Content-Type": "application/json"}
    return await client.post(f"/api/v1/voix/{path}", content=body, headers=headers)


def _tool(agency, args, call="appel-1", caller=CALLER):
    return {"agence_id": str(agency.id), "appel_id": call, "appelant": caller, "arguments": args}


async def _login(client, agency):
    token = (await client.post("/api/v1/auth/login", data={"username": agency.email, "password": "motdepasse-123"})).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_every_voice_address_is_signed(client, db_session, monkeypatch):
    agency = await _setup(db_session)
    payload = {"agence_id": str(agency.id), "appel_id": "x"}
    assert (await client.post("/api/v1/voix/contexte", json=payload)).status_code == 401
    assert (await _post(client, "contexte", payload, secret="t" * 64)).status_code == 401
    assert (await _post(client, "contexte", payload, ts=int(time.time()) - 400)).status_code == 401
    assert (await _post(client, "contexte", payload)).status_code == 200
    monkeypatch.setattr(get_settings(), "bob_callbox_secret", "")
    assert (await _post(client, "contexte", payload, secret="")).status_code == 401  # non branché : tout est refusé
    monkeypatch.setattr(get_settings(), "bob_callbox_secret", SECRET)
    assert (await _post(client, "outils/inconnu", _tool(agency, {}))).status_code == 404
    assert (await _post(client, "contexte", {"agence_id": str(uuid.uuid4()), "appel_id": "x"})).status_code == 404


@pytest.mark.asyncio
async def test_context_says_ai_and_applies_the_cap(client, db_session):
    agency = await _setup(db_session)
    ctx = (await _post(client, "contexte", {"agence_id": str(agency.id), "appel_id": "a"})).json()
    assert ctx["accueil"] == ("Bonjour, Lumière Immobilier. Je suis Bob, l'assistant IA de l'agence. Cet appel est transcrit "
                              "par écrit pour préparer la suite avec l'agence. Que puis-je faire pour vous ?")
    assert ctx["whatsapp_texte"] == "04 78 12 34 56" and ctx["plafond_atteint"] is False
    assert "Lumière Immobilier" in ctx["question_rappel"] and ctx["pieces_location"]
    assert "WhatsApp au 04 78 12 34 56" in ctx["message_secours"]
    db_session.add(PhoneCall(tenant_id=agency.id, call_ref="old", minutes=300, ended_at=datetime.now(timezone.utc)))
    await db_session.commit()
    assert (await _post(client, "contexte", {"agence_id": str(agency.id), "appel_id": "b"})).json()["plafond_atteint"] is True
    free = await _setup(db_session, plan=TenantPlan.FREE)
    assert (await _post(client, "contexte", {"agence_id": str(free.id), "appel_id": "c"})).json()["plafond_atteint"] is True
    off = await _setup(db_session, active=False)
    assert (await _post(client, "contexte", {"agence_id": str(off.id), "appel_id": "d"})).status_code == 404
    assert (await _post(client, "outils/rechercher_biens", _tool(off, {}))).status_code == 404


@pytest.mark.asyncio
async def test_property_search_never_offers_g_rentals_or_sold(client, db_session):
    agency = await _setup(db_session)
    r = (await _post(client, "outils/rechercher_biens", _tool(agency, {}))).json()
    names = [b["titre_court"].split(" (")[0] for b in r["donnees"]["biens"]]
    assert r["ok"] is True and sorted(names) == ["T2 Jean Macé", "T3 Croix-Rousse"]
    rent = (await _post(client, "outils/rechercher_biens", _tool(agency, {"transaction": "LOCATION"}))).json()["donnees"]["biens"]
    assert [b["prix_texte"] for b in rent] == ["900 € par mois charges comprises"]
    sale = (await _post(client, "outils/rechercher_biens", _tool(agency, {"transaction": "VENTE", "budget_max": 350000}))).json()
    assert sale["donnees"]["biens"][0]["prix_texte"] == "320\u202f000 € honoraires inclus"
    none = (await _post(client, "outils/rechercher_biens", _tool(agency, {"transaction": "VENTE", "budget_max": 100000}))).json()
    assert none["donnees"]["biens"] == [] and "noter votre recherche" in none["a_dire"]
    bad = (await _post(client, "outils/rechercher_biens", _tool(agency, {"pieces_min": "beaucoup"}))).json()
    assert bad["ok"] is False


@pytest.mark.asyncio
async def test_property_sheet_is_read_from_bob_only(client, db_session):
    agency = await _setup(db_session)
    other = await _setup(db_session)
    t3 = (await db_session.execute(select(Product).where(Product.tenant_id == agency.id, Product.name == "T3 Croix-Rousse"))).scalar_one()
    g = (await db_session.execute(select(Product).where(Product.tenant_id == agency.id, Product.name == "Studio classé G"))).scalar_one()
    r = (await _post(client, "outils/fiche_bien", _tool(agency, {"bien_id": str(t3.id)}))).json()
    assert r["ok"] and r["donnees"]["prix_texte"] == "320\u202f000 € honoraires inclus" and "classe énergie C" in r["donnees"]["dpe_texte"]
    assert (await _post(client, "outils/fiche_bien", _tool(other, {"bien_id": str(t3.id)}, call="autre-agence"))).json()["ok"] is False
    assert (await _post(client, "outils/fiche_bien", _tool(agency, {"bien_id": str(g.id)}))).json()["ok"] is False


@pytest.mark.asyncio
async def test_slots_then_confirmed_visit(client, db_session, mails):
    agency = await _setup(db_session)
    slots = (await _post(client, "outils/creneaux", _tool(agency, {"type_rdv": "VISITE"}))).json()
    assert slots["ok"] and slots["donnees"]["en_ligne"] is True and 1 <= len(slots["donnees"]["creneaux"]) <= 3
    first = slots["donnees"]["creneaux"][0]
    assert (await _post(client, "outils/prendre_rdv", _tool(agency, {"type_rdv": "VISITE", "creneau": first["creneau"]}))).json()["ok"] is False
    masked = (await _post(client, "outils/prendre_rdv", _tool(agency, {"type_rdv": "VISITE", "creneau": first["creneau"], "nom": "Mme Durand"},
                                                              caller=None))).json()
    assert masked["ok"] is False and "numéro" in masked["erreur"]
    r = (await _post(client, "outils/prendre_rdv", _tool(agency, {"type_rdv": "VISITE", "creneau": first["creneau"], "nom": "Mme Durand"}))).json()
    assert r["ok"] and r["donnees"]["statut"] == "CONFIRME" and r["a_dire"].startswith("C'est noté : visite ")
    customer = (await db_session.execute(select(Customer).where(Customer.tenant_id == agency.id, Customer.whatsapp_number == "33612345678"))).scalar_one()
    assert customer.first_name == "Mme Durand"
    rdv = (await db_session.execute(select(AppointmentRequest).where(AppointmentRequest.customer_id == customer.id))).scalar_one()
    assert rdv.status == "CONFIRMED" and "téléphone" in (rdv.notes or "")
    assert any(m["subject"].startswith("[Bob au téléphone]") for m in mails)
    call = (await db_session.execute(select(PhoneCall).where(PhoneCall.call_ref == "appel-1"))).scalar_one()
    assert call.customer_id == customer.id and call.tools == ["creneaux", "prendre_rdv"]


@pytest.mark.asyncio
async def test_project_consent_and_messages(client, db_session, mails):
    agency = await _setup(db_session)
    r = (await _post(client, "outils/fiche_projet", _tool(agency, {"projet": "VENTE", "type_bien": "MAISON", "adresse_bien": "Rennes 35700",
                                                                  "delai": "UN_A_3_MOIS", "nom": "M. Martin"}))).json()
    assert r["ok"] and r["donnees"]["enregistre"]
    call = (await db_session.execute(select(PhoneCall).where(PhoneCall.call_ref == "appel-1"))).scalar_one()
    assert call.project == "VENTE"
    yes = (await _post(client, "outils/accord_rappel", _tool(agency, {"reponse": "OUI", "question": "Acceptez-vous… ?"}))).json()
    assert yes["ok"]
    consent = await call_consent.active(db_session, agency.id, CALLER)
    assert consent is not None and consent.source == "INBOUND_CALL" and consent.question == "Acceptez-vous… ?"
    assert (await _post(client, "outils/accord_rappel", _tool(agency, {"reponse": "OUI"}, caller=None))).json()["ok"] is False
    assert (await _post(client, "outils/accord_rappel", _tool(agency, {"reponse": "NE_PLUS_APPELER"}))).json()["ok"]
    assert await call_consent.active(db_session, agency.id, CALLER) is None
    assert len((await db_session.execute(select(CallConsent).where(CallConsent.tenant_id == agency.id))).scalars().all()) == 1
    mails.clear()
    calm = (await _post(client, "outils/message_agence", _tool(agency, {"message": "Merci de me rappeler pour le T3."}))).json()
    assert calm["ok"] and mails == []
    urgent = (await _post(client, "outils/message_agence", _tool(agency, {"message": "Fuite d'eau dans la salle de bains",
                                                                         "urgent": True, "nom": "M. Petit", "objet": "Fuite"}))).json()
    assert urgent["ok"] and len(mails) == 1 and mails[0]["subject"].startswith("[Urgent]") and "Fuite d'eau" in mails[0]["body"]
    assert "06 12 34 56 78" in mails[0]["body"]
    await db_session.refresh(call)
    assert call.urgent and len(call.messages) == 2


@pytest.mark.asyncio
async def test_end_of_call_is_stored_once(client, db_session):
    agency = await _setup(db_session)
    await _post(client, "outils/fiche_projet", _tool(agency, {"projet": "ACHAT", "lieu": "Lyon 4e"}, call="c-9"))
    payload = {"agence_id": str(agency.id), "appel_id": "c-9", "appelant": CALLER, "debut": "2027-01-07T17:42:00Z",
               "duree_s": 190, "issue": "RDV_PRIS", "resume": "Cherche un T3 à Lyon 4e.", "projet": "ACHAT",
               "transcription": [{"role": "agent", "texte": "Bonjour…", "t": 0}, {"role": "appelant", "texte": "Bonjour", "t": 3}],
               "outils": ["fiche_projet"], "minutes_comptees": 3.17}
    assert (await _post(client, "fin-appel", {**payload, "issue": "INCONNUE"})).status_code == 422
    first = await _post(client, "fin-appel", payload)
    again = await _post(client, "fin-appel", {**payload, "resume": "autre"})
    assert first.status_code == 200 and again.json()["id"] == first.json()["id"]
    call = (await db_session.execute(select(PhoneCall).where(PhoneCall.call_ref == "c-9").execution_options(populate_existing=True))).scalar_one()
    assert call.summary == "Cherche un T3 à Lyon 4e." and call.minutes == 3.17 and call.duration_s == 190 and len(call.transcript) == 2
    note = (await db_session.execute(select(Message).where(Message.message_type == "phone_call"))).scalars().all()
    assert len(note) == 1 and note[0].content.startswith("Appel décroché par Bob (3 min, rendez-vous pris)")
    other = await _setup(db_session)
    assert (await _post(client, "fin-appel", {**payload, "agence_id": str(other.id)})).status_code == 422  # appel d'une autre agence


@pytest.mark.asyncio
async def test_agency_settings_activation_and_calls(client, db_session, monkeypatch):
    agency = await _setup(db_session, active=False)
    h = await _login(client, agency)
    sent = []

    async def fake(method, path, payload=None, tenant_id=None):
        sent.append((method, path, payload))
        if path.endswith("/essai"):
            return 200, {"url": "https://callbox-ai.com/essai/abc", "expire_le": "2027-01-07T18:00:00Z"}
        if payload and payload["actif"] and len([s for s in sent if s[0] == "PUT"]) >= 2:
            return 200, {"statut": "ACTIF", "numero_renvoi": "+33481000000", "numero_renvoi_texte": "04 81 00 00 00"}
        return 200, {"statut": "EN_PREPARATION" if payload and payload["actif"] else "COUPE", "numero_renvoi": None}

    monkeypatch.setattr(va, "_callbox", fake)
    state = (await client.get("/api/v1/telephone", headers=h)).json()
    assert state["available"] is True and state["active"] is False and state["minutes_cap"] == 300
    bad = await client.put("/api/v1/telephone", headers=h, json={"display_name": "Lumière", "hours": {"0": [["09:00", "19:00"]]},
                                                                  "transfer_number": "12"})
    assert bad.status_code == 422
    ok = await client.put("/api/v1/telephone", headers=h, json={"display_name": "Lumière", "hours": {"0": [["09:00", "19:00"]]},
                                                                 "transfer_number": "06 11 11 11 11", "transfer_name": "Claire",
                                                                 "whatsapp_text": "04 78 12 34 56"})
    assert ok.status_code == 200 and ok.json()["transfer_number"] == "06 11 11 11 11"
    on = (await client.post("/api/v1/telephone/activer", headers=h)).json()
    assert on["status"] == "EN_PREPARATION" and on["forward_number_text"] is None
    assert sent[-1][2]["transfert"]["numero"] == "+33611111111" and sent[-1][2]["url_bob"].endswith("/api/v1/voix")
    agent = (await db_session.execute(select(PhoneAgent).where(PhoneAgent.tenant_id == agency.id))).scalar_one()
    agent.synced_at = datetime.now(timezone.utc) - timedelta(minutes=11)
    await db_session.commit()
    later = (await client.get("/api/v1/telephone", headers=h)).json()  # le numéro attribué arrive ici
    assert later["status"] == "ACTIF" and later["forward_number_text"] == "04 81 00 00 00"
    assert (await client.post("/api/v1/telephone/essai", headers=h)).json()["url"] == "https://callbox-ai.com/essai/abc"
    off = (await client.post("/api/v1/telephone/couper", headers=h)).json()
    assert off["status"] == "OFF" and sent[-1][2]["actif"] is False


@pytest.mark.asyncio
async def test_free_agency_cannot_activate(client, db_session):
    agency = await _setup(db_session, plan=TenantPlan.FREE, active=False)
    h = await _login(client, agency)
    assert (await client.get("/api/v1/telephone", headers=h)).json()["available"] is False
    assert (await client.post("/api/v1/telephone/activer", headers=h)).status_code == 403


@pytest.mark.asyncio
async def test_calls_list_filters_and_transcript_privacy(client, db_session):
    agency = await _setup(db_session)
    other = await _setup(db_session)
    now = datetime.now(timezone.utc)
    rows = [PhoneCall(tenant_id=agency.id, call_ref=f"l{i}", caller=CALLER, started_at=now - timedelta(hours=i), ended_at=now,
                      outcome=o, summary=f"Résumé {o}", duration_s=120, transcript=[{"role": "agent", "texte": "Bonjour"}])
            for i, o in enumerate(["RDV_PRIS", "RAPPEL_DEMANDE", "TRANSFERE", "RENSEIGNE"])]
    db_session.add_all(rows)
    await db_session.commit()
    h = await _login(client, agency)
    r = (await client.get("/api/v1/telephone/appels", headers=h)).json()
    assert r["counts"] == {"all": 4, "todo": 1, "rdv": 1, "messages": 0, "transferes": 1}
    assert r["calls"][0]["caller"] == "06 •• •• •• 78" and "transcript" not in r["calls"][0]
    todo = (await client.get("/api/v1/telephone/appels?filtre=todo", headers=h)).json()["calls"]
    assert [c["outcome"] for c in todo] == ["RAPPEL_DEMANDE"]
    full = (await client.get(f"/api/v1/telephone/appels/{rows[0].id}", headers=h)).json()
    assert full["transcript"] == [{"role": "agent", "texte": "Bonjour"}]
    assert (await client.get(f"/api/v1/telephone/appels/{rows[0].id}", headers=await _login(client, other))).status_code == 404


@pytest.mark.asyncio
async def test_digest_twice_a_day_and_purge(db_session, mails):
    from app.workers.voice import due

    assert due(datetime(2027, 1, 7, 11, 2, tzinfo=timezone.utc)) and due(datetime(2027, 1, 7, 18, 2, tzinfo=timezone.utc))
    assert not due(datetime(2027, 1, 7, 9, 2, tzinfo=timezone.utc))
    agency = await _setup(db_session)
    now = datetime.now(timezone.utc)
    db_session.add_all([PhoneCall(tenant_id=agency.id, call_ref="d1", caller=CALLER, started_at=now, ended_at=now, outcome="RAPPEL_DEMANDE",
                                  summary="Propriétaire à Rennes, rappel demandé.", duration_s=150,
                                  transcript=[{"role": "appelant", "texte": "SECRET-TRANSCRIPTION"}]),
                        PhoneCall(tenant_id=agency.id, call_ref="d2", started_at=now, ended_at=now, outcome="RENSEIGNE", summary="Studio dispo.", duration_s=60),
                        PhoneCall(tenant_id=agency.id, call_ref="d3", started_at=now, outcome=None)])  # en cours : pas encore
    await db_session.commit()
    assert await va.digest(db_session, now) == 1
    assert len(mails) == 1 and mails[0]["subject"] == "Bob au téléphone — 2 appels, dont 1 à traiter"
    body = mails[0]["body"]
    assert "Propriétaire à Rennes" in body and "06 •• •• •• 78" in body and "SECRET-TRANSCRIPTION" not in body and "06 12 34 56 78" not in body
    assert await va.digest(db_session, now) == 0
    old = PhoneCall(tenant_id=agency.id, call_ref="vieux", ended_at=now)
    db_session.add(old)
    await db_session.commit()
    old.created_at = now - timedelta(days=366)
    await db_session.commit()
    assert await va.purge(db_session, now) == 1


@pytest.mark.asyncio
async def test_superadmin_view(client, db_session):
    await _setup(db_session)
    assert (await client.get("/api/v1/superadmin/telephone", headers=await member(db_session, "MARKETING"))).status_code == 403
    r = (await client.get("/api/v1/superadmin/telephone", headers=await member(db_session, "TECH"))).json()
    assert r["connected"] is True and any(a["status"] == "ACTIF" for a in r["agents"])


def test_numbers_and_hours():
    assert va.fr_number("06 12 34 56 78") == "+33612345678" == va.fr_number("+33 6 12 34 56 78")
    assert va.fr_number("12") is None and va.fr_number("+221771234567") is None
    assert va.spoken("+33478123456") == "04 78 12 34 56" and va.masked(None) == "Numéro masqué"
    hours = {"0": [["09:00", "12:30"], ["14:00", "19:00"]], "5": [["09:30", "12:30"]]}
    monday_noon = datetime(2027, 1, 4, 13, 0)
    assert not va.is_open(hours, monday_noon) and va.reopening(hours, monday_noon) == "aujourd'hui à 14 h"
    assert va.reopening(hours, datetime(2027, 1, 4, 20, 0)) == "samedi à 9 h 30"
    assert va.plages(hours)[0] == {"jour": 0, "debut": "09:00", "fin": "12:30"}


def test_dashboard_and_legal_texts():
    html = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
    for must in ('id="nav-telephone"', 'id="tab-telephone"', "function loadPhoneSettings()", "function loadPhoneCalls(filter)",
                 "Renvoyez vos appels vers ce numéro", "Ce que Bob dit et ne dit pas", "aucun enregistrement audio",
                 '"pige", "telephone", "appointments"'):
        assert must in html, must
    privacy = (ROOT / "static" / "legal" / "privacy.html").read_text(encoding="utf-8")
    assert "Bob au téléphone" in privacy and "<td>CallBoxAI</td>" in privacy and "OVHcloud (France)" in privacy
    assert "Bob on the phone" in privacy
    cgu = (ROOT / "static" / "legal" / "cgu.html").read_text(encoding="utf-8")
    assert "des personnes qui l'appellent quand Bob décroche" in cgu
