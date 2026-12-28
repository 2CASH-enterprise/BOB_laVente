"""Lot 163 (27/12, validé par Thérèse, maquette « Lot O ») — Immo100 : numéros des agences lus sur leur site et validés,
file d'appels, issue de l'appel, « Ne plus appeler », e-mail avec le lien de la fiche après l'appel, attribution 30 jours."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.immo100 import AgencyCall, ProspectWaveMember
from app.models.superadmin_user import SuperAdminUser
from app.services import immo100, immo100_calls as calls, immo100_contacts
from app.tests.test_lot140_immo100 import agency, member, pages_fetch
from app.tests.test_lot145_kit_qr_immo100 import PHONE_UA

NOW = datetime(2027, 1, 5, 10, 0, tzinfo=timezone.utc)


async def _called(db, name="Lumière Immobilier", **extra):
    return await agency(db, name, phone="+33478601234", phone_status="VALIDATED", **extra)


async def _user(db, *roles):
    before = {u.id for u in (await db.execute(select(SuperAdminUser))).scalars()}
    headers = await member(db, *roles)
    user = next(u for u in (await db.execute(select(SuperAdminUser))).scalars() if u.id not in before)
    return headers, user


def test_phones_are_read_and_ranked():
    html = ('<a href="tel:+33612345678">Mobile</a> Agence : 04&nbsp;78&nbsp;60&nbsp;12&nbsp;34 · <script>var t="0478999999"</script>'
            ' Siège 01.42.00.00.00 · SIRET 912 345 678 00012 · 0899 12 34 56 · +33 (0)4 72 07 45 10')
    phones = immo100_contacts.phones_in(html)
    assert phones == ["+33612345678", "+33478601234", "+33142000000", "+33899123456", "+33472074510"]
    assert "+33478999999" not in phones  # le texte des scripts est ignoré
    assert immo100_contacts.choose_phone(phones) == "+33478601234"  # ligne fixe d'abord
    assert immo100_contacts.choose_phone(["+33612345678", "+33800123456"]) == "+33800123456"
    assert immo100_contacts.choose_phone(["+33899123456"]) is None  # jamais un numéro surtaxé
    assert immo100_contacts.choose_phone(["+33612345678"]) == "+33612345678"
    assert immo100_contacts.choose_phone(["+33800123456", "+33972000000"]) == "+33972000000"  # 09 : ligne fixe par internet


@pytest.mark.asyncio
async def test_read_site_proposes_the_phone(db_session):
    site = "https://lumiere-immo.fr/"
    fetch = pages_fetch({site: '<a href="/contact">Contact</a> 06 12 34 56 78',
                         "https://lumiere-immo.fr/contact": "contact@lumiere-immo.fr · Tél. 04 78 60 12 34"})
    r = await immo100_contacts.read_site(site, fetch=fetch)
    assert r["phone"] == "+33478601234" and r["phone_source_url"] == "https://lumiere-immo.fr/contact"
    a = await agency(db_session)
    immo100_contacts.apply(a, r, NOW)
    assert (a.phone_status, a.phone, a.contact_status) == ("PROPOSED", "+33478601234", "PROPOSED")
    a.phone_status = "REFUSED"
    immo100_contacts.apply_phone(a, {"phone": "+33499999999"}, NOW)
    assert a.phone == "+33478601234" and a.phone_status == "REFUSED"  # décision de l'équipe jamais écrasée
    b = await agency(db_session, "Sans Numéro")
    immo100_contacts.apply_phone(b, {"phone": None}, NOW)
    assert b.phone_status == "NONE" and b.phone_checked_at == NOW


@pytest.mark.asyncio
async def test_batch_rereads_old_sites_for_the_phone(db_session, monkeypatch):
    done = await agency(db_session, "Déjà Lue", status="VALIDATED", email="contact@deja.fr", website="https://deja.fr/")
    todo = await agency(db_session, "Pas Lue", website="https://paslue.fr/")

    async def read_site(site, fetch=None):
        return {"status": "PROPOSED", "kind": "GENERIC", "email": "x@paslue.fr", "source_url": site, "note": None,
                "phone": "+33478000000", "phone_source_url": site}

    monkeypatch.setattr(immo100_contacts, "read_site", read_site)
    r = await immo100_contacts.run_batch(db_session, now=NOW, search=None)
    await db_session.refresh(done)
    await db_session.refresh(todo)
    assert r["read"] == 1 and r["phones"] == 1
    assert done.contact_status == "VALIDATED" and done.contact_email == "contact@deja.fr"  # l'adresse validée ne bouge pas
    assert done.phone_status == "PROPOSED" and todo.phone_status == "PROPOSED"


@pytest.mark.asyncio
async def test_superadmin_validates_phones(client, db_session):
    a = await agency(db_session, phone="+33478601234", phone_status="PROPOSED", phone_source_url="https://x.fr/contact")
    sales, reader = await member(db_session, "SALES"), await member(db_session, "READONLY")
    listing = (await client.get("/api/v1/superadmin/immo100/contacts?city=lyon&status=PHONES", headers=reader)).json()
    assert [r["phone_label"] for r in listing["rows"]] == ["04 78 60 12 34"]
    assert (await client.get("/api/v1/superadmin/immo100/overview?city=lyon", headers=reader)).json()["by_phone"] == {"PROPOSED": 1}
    assert (await client.post(f"/api/v1/superadmin/immo100/agencies/{a.id}/phone/validate", headers=reader)).status_code == 403
    r = (await client.post(f"/api/v1/superadmin/immo100/agencies/{a.id}/phone/validate", headers=sales)).json()
    assert r["phone_status"] == "VALIDATED" and r["phone_decided_by"] == "Awa Koné"
    bad = await client.put(f"/api/v1/superadmin/immo100/agencies/{a.id}/phone", headers=sales, json={"phone": "12", "source_url": "https://x.fr"})
    assert bad.status_code == 422
    nosrc = await client.put(f"/api/v1/superadmin/immo100/agencies/{a.id}/phone", headers=sales, json={"phone": "04 72 00 00 00"})
    assert nosrc.status_code == 422
    r = (await client.put(f"/api/v1/superadmin/immo100/agencies/{a.id}/phone", headers=sales,
                          json={"phone": "04 72 00 00 00", "source_url": "https://x.fr/mentions"})).json()
    assert r["phone"] == "+33472000000" and r["phone_status"] == "VALIDATED"
    b = await agency(db_session, "Sans")
    assert (await client.post(f"/api/v1/superadmin/immo100/agencies/{b.id}/phone/validate", headers=sales)).status_code == 409


@pytest.mark.asyncio
async def test_only_callable_agencies_are_in_the_queue(db_session):
    ok = await _called(db_session, "Appelable")
    await agency(db_session, "Proposé seulement", phone="+33478000001", phone_status="PROPOSED")
    await _called(db_session, "Désinscrite", opted_out_at=NOW)
    await _called(db_session, "Vérifiée", verified_at=NOW)
    await _called(db_session, "Pas intéressée", call_state="NOT_INTERESTED")
    await _called(db_session, "Fermée", closed_at=NOW)
    q = await calls.queue(db_session, view="team", now=NOW)
    assert [a.name for a in q["rows"]] == [ok.name]


@pytest.mark.asyncio
async def test_record_call_rules(db_session):
    _, karim = await _user(db_session, "SALES")
    _, sarah = await _user(db_session, "SALES")
    a = await _called(db_session)
    with pytest.raises(calls.CallError):
        await calls.record(db_session, a, user_id=karim.id, user_name="Karim", outcome="BOF", now=NOW)
    with pytest.raises(calls.CallError):  # rappel sans date
        await calls.record(db_session, a, user_id=karim.id, user_name="Karim", outcome="CALLBACK", now=NOW)
    c = await calls.record(db_session, a, user_id=karim.id, user_name="Karim", outcome="CALLBACK", note="  Gérante absente ",
                           callback_at=NOW + timedelta(days=1), now=NOW)
    assert c.note == "Gérante absente" and a.call_owner_id == karim.id and a.call_state == "CALLBACK"
    assert a.call_next_at == NOW + timedelta(days=1) and a.call_attempts == 1
    with pytest.raises(calls.CallError):  # une agence n'est que dans une file
        await calls.record(db_session, a, user_id=sarah.id, user_name="Sarah", outcome="NO_ANSWER", now=NOW)
    mine = await calls.queue(db_session, owner_id=karim.id, view="mine", filt="today", now=NOW + timedelta(days=1))
    assert [x.id for x in mine["rows"]] == [a.id]
    assert (await calls.queue(db_session, owner_id=karim.id, view="mine", filt="today", now=NOW))["total"] == 0
    assert (await calls.queue(db_session, owner_id=sarah.id, view="mine", now=NOW))["total"] == 0


@pytest.mark.asyncio
async def test_opt_out_is_common_and_closes_the_wave(db_session):
    from app.tests.test_lot156_campagnes_immo100 import _running

    _, karim = await _user(db_session, "SALES")
    wave, agencies = await _running(db_session)
    a = agencies["mail"]
    a.phone, a.phone_status = "+33478601234", "VALIDATED"
    await db_session.commit()
    await calls.record(db_session, a, user_id=karim.id, user_name="Karim", outcome="OPT_OUT", now=NOW)
    assert a.opted_out_at == NOW and a.call_state == "OPT_OUT"
    m = (await db_session.execute(select(ProspectWaveMember).where(ProspectWaveMember.agency_id == a.id))).scalar_one()
    assert m.call_done_by == "Karim"
    assert (await calls.queue(db_session, view="team", now=NOW))["total"] == 0
    with pytest.raises(calls.CallError):
        await calls.record(db_session, a, user_id=karim.id, user_name="Karim", outcome="NO_ANSWER", now=NOW)


@pytest.mark.asyncio
async def test_email_after_call(db_session):
    _, karim = await _user(db_session, "SALES")
    a = await _called(db_session)
    sent = []

    async def sender(to, subject, body, html, unsubscribe, reply_to):
        sent.append((to, subject, body, html, reply_to))
        return True

    kw = {"user_id": karim.id, "user_name": "Karim D.", "user_email": "karim@agenc-ai.com", "sender": sender}
    with pytest.raises(calls.CallError):  # pas encore d'appel
        await calls.send_email(db_session, a, email="claire@lumiere.fr", consent=True, now=NOW, **kw)
    await calls.record(db_session, a, user_id=karim.id, user_name="Karim D.", outcome="NO_ANSWER", now=NOW - timedelta(hours=2))
    with pytest.raises(calls.CallError):  # personne n'a répondu
        await calls.send_email(db_session, a, email="claire@lumiere.fr", consent=True, now=NOW, **kw)
    await calls.record(db_session, a, user_id=karim.id, user_name="Karim D.", outcome="INTERESTED", now=NOW - timedelta(hours=1))
    with pytest.raises(calls.CallError):  # accord non coché
        await calls.send_email(db_session, a, email="claire@lumiere.fr", consent=False, now=NOW, **kw)
    with pytest.raises(calls.CallError):
        await calls.send_email(db_session, a, email="pas-une-adresse", consent=True, now=NOW, **kw)
    call = await calls.send_email(db_session, a, email="Claire@Lumiere.fr", consent=True, first_name="Claire",
                                  line="Comme promis, voici le lien.", now=NOW, **kw)
    to, subject, body, html, reply_to = sent[0]
    assert to == "claire@lumiere.fr" and subject == "Votre fiche Lumière Immobilier sur Immo100"
    assert body.startswith("Bonjour Claire,\n\nComme promis, voici le lien.") and f"{immo100.pitch_url(a)}&o=c" in body
    assert "à la suite de notre appel du 05/01/2027" in body and immo100.opt_out_url(a) in body
    assert "Fiche non revendiquée" in html and "&amp;o=c" in html and "Karim D." in html and "prix" not in html.lower()
    assert reply_to.startswith("karim@agenc-ai.com")
    assert call.email_to == "claire@lumiere.fr" and call.email_sent_at == NOW
    assert (a.contact_email, a.contact_status) == ("claire@lumiere.fr", "VALIDATED")
    assert a.contact_note == "Donnée pendant un appel le 05/01/2027"
    with pytest.raises(calls.CallError):  # un seul e-mail par appel
        await calls.send_email(db_session, a, email="claire@lumiere.fr", consent=True, now=NOW, **kw)
    await calls.record(db_session, a, user_id=karim.id, user_name="Karim D.", outcome="INTERESTED", now=NOW)
    with pytest.raises(calls.CallError):  # plus de 7 jours après l'appel
        await calls.send_email(db_session, a, email="claire@lumiere.fr", consent=True, now=NOW + timedelta(days=8), **kw)
    b = await _called(db_session, "Déjà Validée", status="VALIDATED", email="contact@deja.fr")
    await calls.record(db_session, b, user_id=karim.id, user_name="Karim D.", outcome="INTERESTED", now=NOW)
    await calls.send_email(db_session, b, email="paul@deja.fr", consent=True, now=NOW, **kw)
    assert b.contact_email == "contact@deja.fr"  # l'adresse validée n'est pas remplacée


@pytest.mark.asyncio
async def test_visit_from_the_call_email(client, db_session):
    _, karim = await _user(db_session, "SALES")
    a = await _called(db_session)
    db_session.add(AgencyCall(agency_id=a.id, user_id=karim.id, user_name="Karim", called_at=NOW, outcome="INTERESTED",
                              email_to="c@x.fr", email_sent_at=NOW))
    await db_session.commit()
    await client.get(f"/immo100/agences/?fiche={a.slug}&o=c", headers={"user-agent": "Googlebot/2.1"})
    call = (await db_session.execute(select(AgencyCall))).scalar_one()
    await db_session.refresh(call)
    assert call.email_visit_at is None
    await client.get(f"/immo100/agences/?fiche={a.slug}&o=c", headers={"user-agent": PHONE_UA})
    await db_session.refresh(call)
    first = call.email_visit_at
    assert first is not None
    assert await calls.count_visit(db_session, a, PHONE_UA, now=NOW + timedelta(days=3)) is False  # la première visite reste
    await db_session.refresh(call)
    assert call.email_visit_at == first


@pytest.mark.asyncio
async def test_attribution_within_30_days(db_session):
    _, karim = await _user(db_session, "SALES")
    _, sarah = await _user(db_session, "SALES")
    a = await _called(db_session, "Revendiquée")
    b = await _called(db_session, "Trop tard")
    c = await _called(db_session, "Désinscrite puis revendiquée")
    for ag, who, days in ((a, sarah, 20), (a, karim, 5), (b, karim, 40)):
        db_session.add(AgencyCall(agency_id=ag.id, user_id=who.id, user_name="x", called_at=NOW - timedelta(days=days), outcome="INTERESTED"))
    db_session.add(AgencyCall(agency_id=c.id, user_id=sarah.id, user_name="x", called_at=NOW - timedelta(days=2), outcome="OPT_OUT"))
    a.verified_at = b.verified_at = c.verified_at = NOW
    await db_session.commit()
    assert await calls.attributed(db_session, NOW + timedelta(days=1)) == {karim.id: 1}  # le dernier appel des 30 jours
    assert (await calls.stats(db_session, user_id=karim.id, now=NOW + timedelta(days=1)))["claimed"] == 1
    assert (await calls.stats(db_session, user_id=sarah.id, now=NOW + timedelta(days=1)))["claimed"] == 0


@pytest.mark.asyncio
async def test_superadmin_calls_api(client, db_session, monkeypatch):
    owner, boss = await _user(db_session, "OWNER")
    sales, karim = await _user(db_session, "SALES")
    marketing = await member(db_session, "MARKETING")
    a = await _called(db_session, "Lumière Immobilier", zone="lyon-3e")
    await _called(db_session, "Atelier Canut", zone="lyon-4e")
    base = "/api/v1/superadmin/immo100/calls"
    assert (await client.get(base, headers=marketing)).status_code == 403
    free = (await client.get(f"{base}?view=free", headers=sales)).json()
    assert free["total"] == 2 and free["manager"] is False and free["members"] == []
    assert (await client.post(f"{base}/assign", headers=sales, json={"city": "lyon", "count": 5, "user_id": str(karim.id)})).status_code == 403
    r = (await client.post(f"{base}/assign", headers=owner, json={"city": "lyon", "zones": ["lyon-3e"], "count": 5, "user_id": str(karim.id)})).json()
    assert r["assigned"] == 1
    mine = (await client.get(base, headers=sales)).json()
    assert [x["name"] for x in mine["rows"]] == ["Lumière Immobilier"] and mine["rows"][0]["phone_label"] == "04 78 60 12 34"
    sheet = (await client.get(f"{base}/{a.id}", headers=sales)).json()
    assert sheet["mine"] is True and sheet["can_email"] is False and sheet["callable"] is True
    assert (await client.post(f"{base}/{a.id}", headers=owner, json={"outcome": "NO_ANSWER"})).status_code == 409  # file de Karim
    r = (await client.post(f"{base}/{a.id}", headers=sales, json={"outcome": "INTERESTED", "note": "Rappelle demain"})).json()
    assert r["history"][0]["outcome"] == "Intéressé" and r["can_email"] is True
    sent = []

    async def fake_send(to, subject, body, html, unsubscribe, reply_to):
        sent.append(to)
        return True

    monkeypatch.setattr(calls, "send", fake_send)
    prev = (await client.post(f"{base}/{a.id}/preview", headers=sales, json={"first_name": "Claire"})).json()
    assert "Bonjour Claire," in prev["html"] and not sent
    refused = await client.post(f"{base}/{a.id}/email", headers=sales, json={"email": "claire@lumiere.fr"})
    assert refused.status_code == 409 and "Cochez" in refused.json()["detail"]
    r = (await client.post(f"{base}/{a.id}/email", headers=sales, json={"email": "claire@lumiere.fr", "consent": True})).json()
    assert sent == ["claire@lumiere.fr"] and r["history"][0]["email_to"] == "claire@lumiere.fr" and r["can_email"] is False
    b = (await client.get(f"{base}?view=free", headers=sales)).json()["rows"][0]
    assert (await client.post(f"{base}/{b['id']}/take", headers=sales)).json() == {"ok": True}
    assert (await client.post(f"{base}/{b['id']}/take", headers=owner)).status_code == 409
    assert (await client.post(f"{base}/{b['id']}/release", headers=owner)).json() == {"ok": True}  # le Propriétaire peut


def test_superadmin_screen_and_rules():
    html = open("app/static/superadmin/index.html", encoding="utf-8").read()
    assert 'data-section="calls"' in html and 'id="calls-section"' in html and "Immo100 · Appels" in html
    assert "J'ai trouvé votre numéro sur votre site." in html and "Jamais d'appel automatique." in html
    assert "Adresse donnée pendant l'appel, avec l'accord de la personne" in html and '"PHONES", "Numéros à valider"' in html
    assert "agent commercial » ." not in html and calls.ATTRIBUTION == timedelta(days=30)
