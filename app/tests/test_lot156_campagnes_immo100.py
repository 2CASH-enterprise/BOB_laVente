"""
Lot 156 (25/12, validé par Thérèse) — campagnes Immo100 : vagues d'invitations à revendiquer sa fiche, quartier par
quartier, petites agences indépendantes d'abord ; 3 e-mails (jour 0, 7, 21) puis lettre ; liste « à appeler » ;
arrêts automatiques ; mardi au jeudi 9 h - 11 h ; aucun pixel de suivi (visites de la page personnalisée par origine).
"""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.immo100 import DirectoryClaim, ProspectWave, ProspectWaveMember
from app.services import immo100, immo100_campaigns as camp, immo100_sirene
from app.tests.test_lot140_immo100 import agency, etab, member
from app.tests.test_lot145_kit_qr_immo100 import PHONE_UA, site  # noqa: F401  (fixture site)

TUE = datetime(2027, 1, 5, 9, 30, tzinfo=camp.PARIS)   # mardi 5 janvier 2027, 9 h 30 à Paris
TUEU = TUE.astimezone(timezone.utc)  # dates gardées en UTC


def test_network_and_size_from_sirene():
    assert immo100_sirene.network_of("ORPI LUMIERE", None) == "Orpi"
    assert immo100_sirene.network_of("Agence X", "CENTURY 21 AGENCE DES PENTES") == "Century 21"
    assert immo100_sirene.network_of("Era Immobilier Croix-Rousse") == "ERA"
    assert immo100_sirene.network_of("Riviera Immobilier") is None  # mots entiers seulement
    assert immo100_sirene.network_of("Lumière Immobilier", "LUMIERE SARL") is None
    _, data = immo100_sirene.parse(etab(unit={"trancheEffectifsUniteLegale": "11"}, address={}), "lyon")
    assert data["company_staff_band"] == "11"
    raw = etab()
    raw["trancheEffectifsEtablissement"] = "02"
    _, data = immo100_sirene.parse(raw, "lyon")
    assert data["staff_band"] == "02"


@pytest.mark.asyncio
async def test_segments(db_session):
    small = await agency(db_session, "Petite Agence", staff_band="01")
    unknown = await agency(db_session, "Sans Effectif")
    big = await agency(db_session, "Grande Agence", staff_band="02", company_staff_band="12")
    net = await agency(db_session, "Orpi Exemple", network="Orpi")
    assert [camp.segment_of(a) for a in (small, unknown, big, net)] == ["SMALL", "SMALL", "LARGE", "NETWORK"]


@pytest.mark.asyncio
async def test_import_keeps_a_manual_network(db_session):
    rows = [etab("11111111100011", period={"enseigne1Etablissement": "ORPI DU PARC"})]

    async def fetch(_):
        return {"header": {}, "etablissements": rows}

    await immo100_sirene.import_city(db_session, "lyon", fetch=fetch, pause=lambda s: _none())
    a = (await db_session.execute(select(immo100_sirene.DirectoryAgency).where(
        immo100_sirene.DirectoryAgency.siret == "11111111100011"))).scalar_one()
    assert a.network == "Orpi" and a.network_source == "AUTO"
    a.network, a.network_source = None, "MANUAL"  # corrigé : indépendante
    await db_session.commit()
    await immo100_sirene.import_city(db_session, "lyon", fetch=fetch, pause=lambda s: _none())
    await db_session.refresh(a)
    assert a.network is None and a.network_source == "MANUAL"


async def _none():
    return None


def test_sending_calendar():
    assert camp.can_send(TUE)
    assert not camp.can_send(TUE.replace(hour=8, minute=59)) and not camp.can_send(TUE.replace(hour=11))
    assert not camp.can_send(datetime(2027, 1, 4, 10, 0, tzinfo=camp.PARIS))   # lundi
    assert not camp.can_send(datetime(2027, 1, 8, 10, 0, tzinfo=camp.PARIS))   # vendredi
    assert camp._easter(2027) == date(2027, 3, 28)
    assert not camp.can_send(datetime(2027, 5, 6, 10, 0, tzinfo=camp.PARIS))   # jeudi de l'Ascension 2027
    assert camp.can_send(datetime(2027, 12, 23, 10, 0, tzinfo=camp.PARIS))       # jeudi ouvré
    assert camp.can_send(datetime(2026, 12, 29, 10, 0, tzinfo=camp.PARIS))       # mardi ouvré
    assert not camp.can_send(datetime(2026, 12, 25, 10, 0, tzinfo=camp.PARIS))  # Noël (un vendredi, de toute façon)
    assert not camp.can_send(datetime(2027, 7, 14, 10, 0, tzinfo=camp.PARIS))  # mercredi 14 juillet


async def _wave_agencies(db):
    a = {
        "mail": await agency(db, "Agence Mail", zone="lyon-4e", status="VALIDATED", email="contact@mail-exemple.fr", staff_band="01"),
        "post": await agency(db, "Agence Courrier", zone="lyon-4e", status="POSTAL"),
        "refused": await agency(db, "Agence Refusée", zone="lyon-6e", status="REFUSED"),
        "todo": await agency(db, "Agence À Trouver", zone="lyon-6e", status="TODO"),
        "ignored": await agency(db, "Agence Ignorée", zone="lyon-6e", status="IGNORED"),
        "net": await agency(db, "Orpi Quatre", zone="lyon-4e", status="VALIDATED", email="c@orpi-exemple.fr", network="Orpi"),
        "out": await agency(db, "Agence Désinscrite", zone="lyon-4e", status="VALIDATED", email="x@out.fr", opted_out_at=TUE),
        "other": await agency(db, "Agence Autre Quartier", zone="lyon-3e", status="VALIDATED", email="c@autre.fr"),
    }
    return a


@pytest.mark.asyncio
async def test_candidates_and_creation(db_session):
    a = await _wave_agencies(db_session)
    found = await camp.candidates(db_session, "lyon", ["lyon-4e", "lyon-6e"], ["SMALL"])
    names = {x.name: c for x, c in found["agencies"]}
    assert names == {"Agence Mail": "EMAIL", "Agence Courrier": "POSTAL", "Agence Refusée": "POSTAL"}
    assert found["skipped"] == {"verified": 0, "claimed": 0, "opted_out": 1, "pending": 1, "ignored": 1, "in_wave": 0, "segment": 1}
    with pytest.raises(ValueError):
        await camp.create_wave(db_session, city="lyon", zones=[], segments=["SMALL"], start_on="2099-01-05", daily_cap=30, created_by="T")
    with pytest.raises(ValueError):
        await camp.create_wave(db_session, city="lyon", zones=["lyon-4e"], segments=["SMALL"], start_on="2099-01-05", daily_cap=31, created_by="T")
    wave = await camp.create_wave(db_session, city="lyon", zones=["lyon-4e", "lyon-6e"], segments=["SMALL"],
                                  start_on="2099-01-05", daily_cap=30, created_by="Thérèse")
    assert wave.name == "Lyon 4e et 6e" and wave.status == "DRAFT"
    again = await camp.candidates(db_session, "lyon", ["lyon-4e"], ["SMALL"])
    assert again["agencies"] == [] and again["skipped"]["in_wave"] == 2  # jamais deux vagues pour une agence


async def _running(db, start=date(2027, 1, 5), cap=30):
    a = await _wave_agencies(db)
    wave = ProspectWave(name="Lyon 4e et 6e", city="lyon", zones=["lyon-4e", "lyon-6e"], segments=["SMALL"], start_on=start,
                        daily_cap=cap, status="DRAFT")
    db.add(wave)
    await db.flush()
    for x, ch in (await camp.candidates(db, "lyon", wave.zones, wave.segments))["agencies"]:
        db.add(ProspectWaveMember(wave_id=wave.id, agency_id=x.id, channel=ch))
    await db.commit()
    await camp.start_wave(db, wave, now=TUE - timedelta(days=3))
    return wave, a


def _sender(log, refuse=()):
    async def send(to, subject, body, unsubscribe, html=None):
        if to in refuse:
            return False
        log.append((to, subject, body, unsubscribe))
        return True
    return send


async def _m(db, agency_):
    return (await db.execute(select(ProspectWaveMember).where(ProspectWaveMember.agency_id == agency_.id))).scalar_one()


@pytest.mark.asyncio
async def test_sequence_three_emails_then_letter(db_session, site):
    wave, a = await _running(db_session)
    log = []
    assert (await camp.run(db_session, now=TUE - timedelta(hours=2), sender=_sender(log)))["sent"] == 0  # 7 h 30 : rien
    assert (await camp.run(db_session, now=TUE, sender=_sender(log)))["sent"] == 1
    to, subject, body, unsub = log[-1]
    assert to == "contact@mail-exemple.fr" and subject == "Votre fiche Agence Mail est en ligne sur Immo100"
    assert f"Voir ma fiche : {immo100.pitch_url(a['mail'])}&o=e1" in body and immo100.opt_out_url(a["mail"]) in body
    assert unsub == immo100.opt_out_url(a["mail"]) and "prix" not in body.lower() and "agent commercial" not in body
    assert "SIREN" in body and camp.privacy_url() in body and "/confidentialite/" in body
    m = await _m(db_session, a["mail"])
    assert m.step == 1 and camp.aware(m.next_at) == TUE + timedelta(days=7)
    assert (await camp.run(db_session, now=TUE + timedelta(minutes=5), sender=_sender(log)))["sent"] == 0  # pas avant J+7
    await camp.run(db_session, now=TUE + timedelta(days=7), sender=_sender(log))
    assert log[-1][1].startswith("Lyon 4e : ") and "&o=e2" in log[-1][2]
    await camp.run(db_session, now=TUE + timedelta(days=21), sender=_sender(log))
    assert log[-1][1] == "Dernier message au sujet de votre fiche Immo100" and "&o=e3" in log[-1][2]
    m = await _m(db_session, a["mail"])
    assert m.step == 3 and m.next_at is None
    assert (await camp.run(db_session, now=TUE + timedelta(days=28), sender=_sender(log)))["sent"] == 0  # plus jamais
    assert len(log) == 3
    # Lettres : courrier dès le départ ; agence aux 3 e-mails sans visite, 9 jours après le 3e.
    due = {x.name for x in await camp.letters_due(db_session, wave, now=TUE + timedelta(days=22))}
    assert due == {"Agence Courrier", "Agence Refusée"}
    due = {x.name for x in await camp.letters_due(db_session, wave, now=TUE + timedelta(days=30))}
    assert due == {"Agence Courrier", "Agence Refusée", "Agence Mail"}
    m = await _m(db_session, a["mail"])
    m.first_visit_at = TUEU + timedelta(days=22)  # a visité sa page : pas de lettre, l'appel prend le relais
    await db_session.commit()
    assert "Agence Mail" not in {x.name for x in await camp.letters_due(db_session, wave, now=TUE + timedelta(days=30))}
    m.first_visit_at, m.next_at = None, TUEU  # jamais un 4e e-mail, même avec une date d'envoi
    await db_session.commit()
    assert (await camp.run(db_session, now=TUE + timedelta(days=35), sender=_sender(log)))["sent"] == 0
    await camp.mark_letters(db_session, [a["post"]])
    due = {x.name for x in await camp.letters_due(db_session, wave, now=TUE + timedelta(days=30))}
    assert "Agence Courrier" not in due


@pytest.mark.asyncio
async def test_stops_bounce_and_daily_cap(db_session, site):
    wave, a = await _running(db_session, cap=10)
    # Revendication commencée avant l'envoi : rien ne part.
    db_session.add(DirectoryClaim(agency_id=a["mail"].id, token_hash="x" * 64, first_name="A", last_name="B", role="Gérant",
                                  email="a@b.fr", consent_at=TUE))
    await db_session.commit()
    log = []
    r = await camp.run(db_session, now=TUE, sender=_sender(log))
    assert r == {"sent": 0, "bounced": 0, "stopped": 1} and (await _m(db_session, a["mail"])).stop_reason == "CLAIMED"
    # Adresse refusée : plus d'e-mail, lettre.
    extra = await agency(db_session, "Agence Rebond", zone="lyon-4e", status="VALIDATED", email="bad@x.fr")
    db_session.add(ProspectWaveMember(wave_id=wave.id, agency_id=extra.id, channel="EMAIL", next_at=TUEU))
    await db_session.commit()
    r = await camp.run(db_session, now=TUE + timedelta(minutes=5), sender=_sender(log, refuse={"bad@x.fr"}))
    m = await _m(db_session, extra)
    assert r["bounced"] == 1 and m.channel == "POSTAL" and m.bounced and m.step == 0
    assert extra.name in {x.name for x in await camp.letters_due(db_session, wave, now=TUE)}
    # Plafond du jour (5 par passage au plus, 10 par jour).
    for i in range(14):
        x = await agency(db_session, f"Agence {i:02d}", zone="lyon-6e", status="VALIDATED", email=f"c{i}@x.fr")
        db_session.add(ProspectWaveMember(wave_id=wave.id, agency_id=x.id, channel="EMAIL", next_at=TUEU))
    await db_session.commit()
    sent = [(await camp.run(db_session, now=TUE + timedelta(minutes=10 + 5 * k), sender=_sender(log)))["sent"] for k in range(4)]
    assert sent == [5, 5, 0, 0]
    assert (await camp.run(db_session, now=TUE + timedelta(days=1), sender=_sender(log)))["sent"] == 4  # mercredi
    # Pause : plus rien ne part.
    wave.status = "PAUSED"
    await db_session.commit()
    y = await agency(db_session, "Agence Pause", zone="lyon-6e", status="VALIDATED", email="p@x.fr")
    db_session.add(ProspectWaveMember(wave_id=wave.id, agency_id=y.id, channel="EMAIL", next_at=TUEU))
    await db_session.commit()
    assert (await camp.run(db_session, now=TUE + timedelta(days=2), sender=_sender(log)))["sent"] == 0


@pytest.mark.asyncio
async def test_opt_out_and_verified_stop(db_session, site):
    wave, a = await _running(db_session)
    a["mail"].opted_out_at = TUE
    await db_session.commit()
    await camp.run(db_session, now=TUE, sender=_sender([]))
    assert (await _m(db_session, a["mail"])).stop_reason == "OPTOUT"
    a["post"].verified_at = TUE
    await db_session.commit()
    assert a["post"].name not in {x.name for x in await camp.letters_due(db_session, wave, now=TUE)}
    assert (await _m(db_session, a["post"])).stop_reason == "VERIFIED"


@pytest.mark.asyncio
async def test_second_email_uses_only_real_facts(db_session):
    x = await agency(db_session, "Agence Faits", zone="lyon-4e", status="VALIDATED", email="f@x.fr")
    _, body = await camp.email_for(db_session, x, 2, TUE)
    assert "consultée" not in body  # aucune vue : pas de chiffre
    x.views_month, x.views_month_count = immo100.month_of(TUE), 14
    await db_session.commit()
    _, body = await camp.email_for(db_session, x, 2, TUE)
    assert "Votre fiche a été consultée 14 fois ce mois-ci." in body


@pytest.mark.asyncio
async def test_visits_by_origin(client, db_session):
    wave, a = await _running(db_session)
    page = await client.get(f"/immo100/agences/?fiche={a['mail'].slug}&o=e1", headers={"user-agent": PHONE_UA})
    assert page.status_code == 200
    await client.get(f"/immo100/agences/?fiche={a['mail'].slug}&o=e1", headers={"user-agent": "Googlebot/2.1"})  # robot
    await client.get(f"/immo100/agences/?fiche={a['mail'].slug}&o=t", headers={"user-agent": PHONE_UA})  # essai : non compté
    m = await _m(db_session, a["mail"])
    await db_session.refresh(m)
    assert m.visits_1 == 1 and m.first_visit_at is not None and m.visits_2 == 0
    view = await camp.wave_view(db_session, wave, with_members=True)
    row = next(r for r in view["members"] if r["name"] == "Agence Mail")
    assert row["to_call"] and view["counts"]["to_call"] == 1 and view["counts"]["visited"] == 1


@pytest.mark.asyncio
async def test_superadmin_waves(client, db_session, site, monkeypatch):
    await _wave_agencies(db_session)
    reader, sales = await member(db_session, "READONLY"), await member(db_session, "SALES")
    base = "/api/v1/superadmin/immo100/waves"
    listing = (await client.get(f"{base}?city=lyon", headers=reader)).json()
    assert {"slug": "lyon-4e", "label": "Lyon 4e"} in listing["zones"] and listing["caps"] == [10, 20, 30, 60, 100]
    body = {"city": "lyon", "zones": ["lyon-4e", "lyon-6e"], "segments": ["SMALL"], "start_on": "2099-01-05", "daily_cap": 30}
    prev = (await client.post(f"{base}/preview", json=body, headers=reader)).json()
    assert prev["agencies"] == 3 and prev["email"] == 1 and prev["postal"] == 2
    assert (await client.post(base, json=body, headers=reader)).status_code == 403
    w = (await client.post(base, json=body, headers=sales)).json()
    assert w["status"] == "DRAFT" and len(w["members"]) == 3
    sent = []

    async def fake_send(to, subject, body_, unsub, html=None):
        sent.append((to, subject, body_, html))
        return True

    monkeypatch.setattr(camp, "send", fake_send)
    t = (await client.post(f"{base}/{w['id']}/test", headers=sales)).json()
    assert t["sent"] == 3 and all(s[1].startswith("[Essai] ") for s in sent)
    assert all("&o=t" in s[2] and "desinscription" not in s[2] for s in sent)  # essai : ni visite ni désinscription
    assert all("&amp;o=t" in s[3] and "&amp;o=e" not in s[3] and "desinscription" not in s[3] for s in sent)  # lot 162 : HTML aussi
    assert (await client.post(f"{base}/{w['id']}/resume", headers=sales)).status_code == 409
    started = (await client.post(f"{base}/{w['id']}/start", headers=sales)).json()
    assert started["status"] == "RUNNING"
    assert (await client.post(f"{base}/{w['id']}/delete", headers=sales)).status_code == 409  # seulement un brouillon
    mail = next(m for m in started["members"] if m["channel"] == "EMAIL")
    r = (await client.post(f"{base}/{w['id']}/members/{mail['id']}/replied", headers=sales)).json()
    assert next(m for m in r["members"] if m["id"] == mail["id"])["state"] == "A répondu"
    letters = await client.get(f"{base}/{w['id']}/letters", headers=sales)
    assert letters.status_code == 200 and letters.text.count('class="sheet"') == 2
    assert (await client.get(f"{base}/{w['id']}/letters", headers=sales)).status_code == 409  # déjà notées envoyées
    paused = (await client.post(f"{base}/{w['id']}/pause", headers=sales)).json()
    assert paused["status"] == "PAUSED"


@pytest.mark.asyncio
async def test_superadmin_network_correction(client, db_session):
    a = await agency(db_session, "Orpi Test", network="Orpi", network_source="AUTO")
    sales = await member(db_session, "SALES")
    r = (await client.put(f"/api/v1/superadmin/immo100/agencies/{a.id}/network", json={"network": ""}, headers=sales)).json()
    assert r["network"] is None and r["network_source"] == "MANUAL" and r["segment"] == "SMALL"
    r = (await client.put(f"/api/v1/superadmin/immo100/agencies/{a.id}/network", json={"network": None}, headers=sales)).json()
    assert r["network"] == "Orpi" and r["network_source"] == "AUTO"


def test_superadmin_screen():
    html = open("app/static/superadmin/index.html", encoding="utf-8").read()
    assert 'data-section="waves"' in html and 'id="waves-section"' in html and "Immo100 · Campagnes" in html
    assert "Aucun pixel de suivi." in html and "Jamais d'appel automatique." in html
    assert 'onclick="immoSetNetwork(${jsArg(a.id)})"' in html


def test_privacy_explains_the_invitations():
    from app.services.immo100_legal import CGU, PRIVACY  # lot 157 : textes propres à Immo100
    assert "au plus 3 e-mails, une lettre, un appel par une personne" in PRIVACY
    assert "Les e-mails d'Immo100 ne contiennent aucun pixel de suivi." in PRIVACY and "jamais par un appel automatique" in CGU


@pytest.mark.asyncio
async def test_follow_immo100_everywhere(client, db_session, monkeypatch):
    """Lot 158 : « Suivre Immo100 sur Facebook » dans le pied du site, les e-mails de campagne et les lettres."""
    from app.core.config import get_settings
    from app.services import immo100_kit as kit, immo100_pages as pages

    fb = "https://www.facebook.com/share/1CHpQM4Roh/"
    assert immo100.social_links() == [("Facebook", fb)]
    home = (await client.get("/immo100/")).text
    assert f'<a href="{fb}" rel="noopener" target="_blank">Suivre Immo100 sur Facebook</a>' in home
    x = await agency(db_session, "Agence Suivre", zone="lyon-4e", status="VALIDATED", email="s@x.fr")
    _, body = await camp.email_for(db_session, x, 1, TUE)
    footer = body.split("\n—\n", 1)[1]
    assert f"Suivre Immo100 sur Facebook : {fb}" in footer and "Suivre Immo100" not in body.split("\n—\n", 1)[0]
    assert "Suivez Immo100 — Facebook : facebook.com/share/1CHpQM4Roh" in kit.social_line()
    monkeypatch.setattr(get_settings(), "immo100_facebook_url", "")
    monkeypatch.setattr(get_settings(), "immo100_instagram_url", "javascript:alert(1)")
    assert immo100.social_links() == [] and pages.social_footer() == "" and kit.social_line() == ""
