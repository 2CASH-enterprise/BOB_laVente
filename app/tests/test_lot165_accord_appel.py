"""Lot 165 (28/12, validé par Thérèse, maquette « Lot P ») — démarchage téléphonique : depuis le 11/08/2026, pas d'appel
d'un particulier sans son accord préalable (article L223-1 du code de la consommation). Accord prouvé, un an au plus,
retirable ; pige en veille (plus de Bloctel) ; question facultative sur WhatsApp après un rendez-vous d'estimation ;
relances : appel seulement avec mandat en cours ou accord, aux heures permises."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.call_consent import CallConsent
from app.services import call_consent as cc, relances
from app.tests.test_lot81_pige import AD_SALE, NOW as PIGE_NOW, _agency as _pige_agency, _headers as _pige_headers  # noqa: F401
from app.tests.test_lot97_parcours_agence import _agence, _client, _go, _guided  # noqa: F401

T0 = datetime(2027, 1, 12, 9, 0, tzinfo=timezone.utc)  # mardi 12 janvier 2027, 10 h à Paris


def test_numbers_and_keys():
    assert cc.norm("06 12 34 56 78") == cc.norm("+33612345678") == cc.norm("0033 6 12 34 56 78") == "33612345678"
    assert cc.norm("12") is None and cc.key("t", None) is None
    assert cc.key("t1", "0612345678") == cc.key("t1", "+33 6 12 34 56 78") != cc.key("t2", "0612345678")
    assert "0612345678" not in cc.key("t1", "0612345678")  # empreinte, jamais le numéro
    assert cc.WITHDRAW_RE.match("Ne plus m'appeler") and cc.WITHDRAW_RE.match("ne plus m’appeler !")
    assert not cc.WITHDRAW_RE.match("je ne veux plus m'appeler Paul")


def test_legal_slots():
    assert cc.allowed_at(T0) and not cc.allowed_at(T0.replace(hour=12, minute=30))  # 13 h 30 à Paris : pause
    assert not cc.allowed_at(datetime(2027, 1, 16, 10, 0, tzinfo=timezone.utc))      # samedi
    assert not cc.allowed_at(datetime(2027, 5, 6, 8, 0, tzinfo=timezone.utc))        # Ascension 2027
    assert cc.next_slot(datetime(2027, 1, 16, 10, 0, tzinfo=timezone.utc)) == datetime(2027, 1, 18, 9, 0, tzinfo=timezone.utc)
    assert cc.next_slot(datetime(2027, 1, 12, 12, 10, tzinfo=timezone.utc)) == datetime(2027, 1, 12, 13, 0, tzinfo=timezone.utc)
    assert cc.next_slot(datetime(2027, 1, 12, 19, 5, tzinfo=timezone.utc)) == datetime(2027, 1, 13, 9, 0, tzinfo=timezone.utc)
    assert cc.next_slot(datetime(2027, 1, 12, 9, 10, tzinfo=timezone.utc)) == datetime(2027, 1, 12, 9, 30, tzinfo=timezone.utc)
    assert cc.slot_label(datetime(2027, 1, 18, 9, 0, tzinfo=timezone.utc)) == "lundi 18/01 à 10 h"
    assert cc.slot_label(datetime(2027, 1, 18, 13, 30, tzinfo=timezone.utc)) == "lundi 18/01 à 14 h30"


@pytest.mark.asyncio
async def test_consent_lifecycle(db_session):
    tenant, _ = await _agence(db_session, "cc@exemple.fr")
    with pytest.raises(cc.ConsentError):
        await cc.record(db_session, tenant.id, "0612345678", accepted=True, source="RUMEUR", recorded_by="a", now=T0)
    with pytest.raises(cc.ConsentError):
        await cc.record(db_session, tenant.id, None, accepted=True, source="WRITTEN", recorded_by="a", now=T0)
    with pytest.raises(cc.ConsentError):  # plus d'un an
        await cc.record(db_session, tenant.id, "0612345678", accepted=True, source="WRITTEN", recorded_by="a", now=T0,
                        given_at=T0 - timedelta(days=400))
    with pytest.raises(cc.ConsentError):  # dans le futur
        await cc.record(db_session, tenant.id, "0612345678", accepted=True, source="WRITTEN", recorded_by="a", now=T0,
                        given_at=T0 + timedelta(days=2))
    assert not await cc.answered_recently(db_session, tenant.id, "0612345678", T0)
    no = await cc.record(db_session, tenant.id, "0612345678", accepted=False, source="WHATSAPP", recorded_by="BOB", now=T0)
    assert await cc.active(db_session, tenant.id, "0612345678", T0) is None and await cc.answered_recently(db_session, tenant.id, "0612345678", T0)
    yes = await cc.record(db_session, tenant.id, "+33612345678", accepted=True, source="INBOUND_CALL", recorded_by="a",
                          detail="  vitrine  ", now=T0 + timedelta(days=1), given_at=T0)
    assert yes.detail == "vitrine" and yes.expires_at == T0 + cc.VALIDITY
    assert (await cc.active(db_session, tenant.id, "06 12 34 56 78", T0 + timedelta(days=2))).id == yes.id
    assert await cc.active(db_session, tenant.id, "0612345678", T0 + timedelta(days=366)) is None  # un an au plus
    view = cc.view(yes)
    assert view["label"] == "accord du 12/01/2027 (il a appelé l'agence), valable jusqu'au 12/01/2028"
    assert await cc.withdraw(db_session, tenant.id, "0612345678", "AGENT", T0 + timedelta(days=3)) == 1
    assert await cc.active(db_session, tenant.id, "0612345678", T0 + timedelta(days=4)) is None
    await db_session.commit()
    # preuves gardées 3 ans après la fin de l'accord, puis effacées
    assert await cc.purge(db_session, T0 + cc.PROOF - timedelta(days=1)) == 0
    assert await cc.purge(db_session, T0 + cc.PROOF + timedelta(days=1)) == 1   # le refus, 3 ans après la réponse
    assert await cc.purge(db_session, T0 + cc.PROOF + timedelta(days=4)) == 1   # l'accord, 3 ans après son retrait
    assert no.id and (await db_session.execute(select(CallConsent))).scalars().all() == []


@pytest.mark.asyncio
async def test_whatsapp_question_after_an_estimation_in_france(db_session):
    tenant, _ = await _agence(db_session, "fr@exemple.fr")
    tenant.country = "FR"
    await db_session.commit()
    customer, conv = await _client(db_session, tenant)
    await _go(db_session, tenant, customer, conv, "g:pv")
    await _go(db_session, tenant, customer, conv, "g:ot:V:MAISON")
    [slots] = (await _go(db_session, tenant, customer, conv, text="Lyon 3e, 95 m²")).actions
    turn = await _go(db_session, tenant, customer, conv, slots["rows"][0][0])
    assert [a.kind for a in turn.booked] == ["ESTIMATION"] and len(turn.actions) == 2
    ask = turn.actions[1]
    assert ask["body"] == cc.question("Agence du Parc") and [b[1] for b in ask["buttons"]] == ["Oui, appelez-moi", "Non merci"]
    assert all(len(b[1]) <= 20 for b in ask["buttons"])  # limite des boutons WhatsApp
    [ok] = (await _go(db_session, tenant, customer, conv, "g:cc:y")).actions
    assert ok["body"].startswith("Merci, c'est noté.")
    consent = await cc.active(db_session, tenant.id, customer.whatsapp_number)
    assert consent.source == "WHATSAPP" and consent.question == cc.question("Agence du Parc") and consent.recorded_by == "BOB"
    await _go(db_session, tenant, customer, conv, "g:cc:n")  # deuxième clic : pas de seconde réponse enregistrée
    assert len((await db_session.execute(select(CallConsent))).scalars().all()) == 1
    [bye] = (await _go(db_session, tenant, customer, conv, text="Ne plus m'appeler")).actions
    assert bye["body"].startswith("C'est noté : nous ne vous appellerons plus.")
    assert await cc.active(db_session, tenant.id, customer.whatsapp_number) is None
    # déjà répondu dans l'année : la question n'est pas reposée au rendez-vous suivant
    await _go(db_session, tenant, customer, conv, "g:pv")
    await _go(db_session, tenant, customer, conv, "g:ot:V:MAISON")
    [slots] = (await _go(db_session, tenant, customer, conv, text="Lyon 3e, 95 m²")).actions
    assert len((await _go(db_session, tenant, customer, conv, slots["rows"][1][0])).actions) == 1


@pytest.mark.asyncio
async def test_no_question_outside_france_or_for_a_visit(db_session):
    tenant, items = await _agence(db_session, "ci@exemple.fr")  # Côte d'Ivoire
    customer, conv = await _client(db_session, tenant)
    await _go(db_session, tenant, customer, conv, "g:pv")
    await _go(db_session, tenant, customer, conv, "g:ot:V:MAISON")
    [slots] = (await _go(db_session, tenant, customer, conv, text="Cocody, 95 m²")).actions
    assert len((await _go(db_session, tenant, customer, conv, slots["rows"][0][0])).actions) == 1
    tenant.country = "FR"
    await db_session.commit()
    [visit] = (await _go(db_session, tenant, customer, conv, f"g:vi:{items[0].id}")).actions
    assert len((await _go(db_session, tenant, customer, conv, visit["rows"][0][0])).actions) == 1


@pytest.mark.asyncio
async def test_pige_consent_api(client, db_session):
    tenant = await _pige_agency(db_session, plan="STARTER")
    headers = await _pige_headers(client, tenant)
    body = (await client.post("/api/v1/pige", headers=headers, json={"text": AD_SALE})).json()
    assert body["consent"] is None and body["status_label"] == "À suivre"
    url = f"/api/v1/pige/{body['id']}/consent"
    assert (await client.post(url, headers=headers, json={"source": "INBOUND_CALL"})).status_code == 422  # pas coché
    assert (await client.post(url, headers=headers, json={"source": "WHATSAPP", "confirm": True})).status_code == 422
    r = (await client.post(url, headers=headers, json={"source": "WRITTEN", "confirm": True, "detail": "e-mail du 05/01"})).json()
    assert r["consent"]["source_label"] == "il a écrit (e-mail, formulaire, message)"
    listing = [x for x in (await client.get("/api/v1/pige", headers=headers)).json() if x["id"] == body["id"]][0]
    assert listing["consent"]["detail"] == "e-mail du 05/01"
    script = (await client.get(f"/api/v1/pige/{body['id']}/script", headers=headers)).json()
    assert "Bloctel" not in str(script) and script["next_slot"]
    r = (await client.delete(url, headers=headers)).json()
    assert r["consent"] is None
    assert (await client.get(f"/api/v1/pige/{body['id']}/script", headers=headers)).status_code == 409
    await client.post(url, headers=headers, json={"source": "WRITTEN", "confirm": True})
    r = (await client.put(f"/api/v1/pige/{body['id']}", headers=headers, json={"status": "OPPOSITION"})).json()
    assert r["consent"] is None and r["owner_phone"] is None
    assert (await db_session.execute(select(CallConsent).where(CallConsent.withdrawn_source == "OPPOSITION"))).scalars().all()
    assert (await client.post(url, headers=headers, json={"source": "WRITTEN", "confirm": True})).status_code == 409


@pytest.mark.asyncio
async def test_today_counts_only_sellers_who_agreed(client, db_session):
    tenant = await _pige_agency(db_session, plan="STARTER")
    headers = await _pige_headers(client, tenant)
    body = (await client.post("/api/v1/pige", headers=headers, json={"text": AD_SALE})).json()
    assert (await client.get("/api/v1/assistant/today", headers=headers)).json()["pige"]["to_call"] == 0
    await client.post(f"/api/v1/pige/{body['id']}/consent", headers=headers, json={"source": "INBOUND_CALL", "confirm": True})
    assert (await client.get("/api/v1/assistant/today", headers=headers)).json()["pige"]["to_call"] == 1


@pytest.mark.asyncio
async def test_customer_consent_api_and_relances(client, db_session):
    from app.tests.test_lot146_assistant_commercial import _agency, _appointment, _customer, _headers

    tenant = await _agency(db_session)
    headers = await _headers(client, tenant)
    customer, conversation = await _customer(db_session, tenant)
    await _appointment(db_session, tenant, customer, conversation, "ESTIMATION", days_ago=4)
    [item] = (await client.get("/api/v1/assistant/relances", headers=headers)).json()
    assert item["channel"] == "NONE" and item["channel_label"] == "Aucun canal autorisé" and item["call_note"] is None
    url = f"/api/v1/assistant/call-consent/{customer.id}"
    assert (await client.post(url, headers=headers, json={"source": "INBOUND_CALL"})).status_code == 422
    r = (await client.post(url, headers=headers, json={"source": "IN_AGENCY", "confirm": True})).json()
    assert r["consent"]["source"] == "IN_AGENCY" and "INBOUND_CALL" in r["sources"]
    [item] = (await client.get("/api/v1/assistant/relances", headers=headers)).json()
    assert item["channel"] == "CALL" and item["call_note"].startswith("accord du ") and "conseillé : " in item["call_note"]
    assert item["consent"]["source"] == "IN_AGENCY"
    assert (await client.delete(url, headers=headers)).json()["consent"] is None
    other = await _agency(db_session)
    assert (await client.get(url, headers=await _headers(client, other))).status_code == 404


@pytest.mark.asyncio
async def test_channel_needs_consent_except_mandate(db_session):
    from app.tests.test_lot146_assistant_commercial import NOW, _agency, _customer

    tenant = await _agency(db_session)
    customer, _ = await _customer(db_session, tenant, first_name="Zoé")
    item = type("I", (), {"kind": "DORMANT"})()
    assert await relances.channel_for(db_session, tenant, item, customer, NOW) == relances.CHANNEL_NONE
    assert await relances.channel_for(db_session, tenant, type("I", (), {"kind": "MANDAT"})(), None, NOW) == relances.CHANNEL_CALL
    await cc.record(db_session, tenant.id, customer.whatsapp_number, accepted=True, source="WRITTEN", recorded_by="x",
                    now=NOW, given_at=NOW - timedelta(days=1))
    await db_session.commit()
    assert await relances.channel_for(db_session, tenant, item, customer, NOW) == relances.CHANNEL_CALL
    await cc.withdraw(db_session, tenant.id, customer.whatsapp_number, "STOP", NOW)
    assert await relances.channel_for(db_session, tenant, item, customer, NOW) == relances.CHANNEL_NONE


def test_dashboard_texts():
    html = open("app/static/dashboard/index.html", encoding="utf-8").read()
    assert "Bloctel n'existe plus" in html and "Vérifiez la liste Bloctel" not in html
    assert "Noter un accord d'appel" in html and "Vous ne pouvez pas l'appeler à froid." in html
    assert "appel seulement s'il a un mandat en cours avec vous ou s'il a accepté d'être appelé" in html
    assert "/api/v1/assistant/call-consent/" in html and 'A_APPELER: "À suivre"' in html
