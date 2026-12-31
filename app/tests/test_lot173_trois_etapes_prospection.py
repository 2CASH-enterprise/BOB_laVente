"""
Lot 173 (29/12, maquette « Lot T » validée par Thérèse) — les trois étapes de la page agences, reprises dans l'e-mail 1,
l'e-mail après appel et la fiche d'appel ; nouvelle issue « Intéressée par Bob » (l'équipe est prévenue et lui écrit).
"""
from datetime import timedelta
from pathlib import Path

import pytest

from app.services import email_service, immo100_calls as calls, immo100_campaigns as campaigns, immo100_mail
from app.tests.test_lot140_immo100 import agency
from app.tests.test_lot163_appels_immo100 import NOW, _called, _user

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_email_1_and_after_call_show_the_three_steps(db_session):
    a = await agency(db_session, "Lumière Immobilier", status="VALIDATED", email="contact@lumiere.fr")
    subject, body, html = await campaigns.email_parts(db_session, a, 1, NOW)
    for text in ("Trois étapes, à votre rythme", "Être trouvée", "Ne plus rater un client", "Se faire connaître",
                 "Bob et Naomy viennent ensuite, seulement si vous le voulez.", "Voir ce qui est inclus",
                 "Voir et revendiquer ma fiche"):
        assert text in html, text
    assert "#etapes" in html and "En la revendiquant, gratuitement" not in html and "€" not in html
    assert "1. Être trouvée (Gratuit · aujourd'hui)" in body and "3. Se faire connaître (Avec Naomy)" in body
    s2, b2, h2 = await campaigns.email_parts(db_session, a, 2, NOW)
    s3, b3, h3 = await campaigns.email_parts(db_session, a, 3, NOW)
    assert "Trois étapes" not in h2 and "Trois étapes" not in h3  # e-mails 2 et 3 inchangés
    _, after_body, after_html = calls.email_parts(a, first_name="Claire", line="", sender="Karim D.", called_at=NOW)
    assert "Trois étapes, à votre rythme" in after_html and "Ne plus rater un client" in after_html
    assert "2. Ne plus rater un client (Avec Bob)" in after_body and "&amp;o=c#etapes" in after_html
    assert len(immo100_mail.STEPS) == 3 and all(len(s[3]) <= 110 for s in immo100_mail.STEPS)


@pytest.mark.asyncio
async def test_interested_in_bob_is_kept_and_the_team_is_told(db_session, monkeypatch):
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda to, subject, body, *a, **k: sent.append((to, subject, body)) or True)
    _, karim = await _user(db_session, "SALES")
    a = await _called(db_session)
    other = await _called(db_session, "Atelier Canut")
    await calls.record(db_session, other, user_id=karim.id, user_name="Karim D.", outcome="INTERESTED", now=NOW)
    assert sent == []
    await calls.record(db_session, a, user_id=karim.id, user_name="Karim D.", outcome="BOB", note="Rate des appels le samedi",
                       now=NOW)
    assert a.call_state == "BOB" and calls.OUTCOMES["BOB"] == "Intéressée par Bob"
    assert len(sent) == 1 and sent[0][1] == "Immo100 · intéressée par Bob : Lumière Immobilier"
    assert "Karim D." in sent[0][2] and "Rate des appels le samedi" in sent[0][2] and "Intéressées par Bob" in sent[0][2]
    q = await calls.queue(db_session, view="team", now=NOW)
    assert {x.name for x in q["rows"]} == {"Lumière Immobilier", "Atelier Canut"}  # reste dans la file
    bob = await calls.queue(db_session, view="team", filt="bob", now=NOW)
    assert [x.name for x in bob["rows"]] == ["Lumière Immobilier"]
    a.verified_at = NOW + timedelta(days=1)  # revendiquée ensuite : toujours dans la liste « Intéressées par Bob »
    await db_session.commit()
    assert [x.name for x in (await calls.queue(db_session, view="team", filt="bob", now=NOW))["rows"]] == ["Lumière Immobilier"]
    _, sarah = await _user(db_session, "SALES")
    c = await _called(db_session, "Agence de Sarah")
    await calls.record(db_session, c, user_id=sarah.id, user_name="Sarah", outcome="BOB", now=NOW)
    assert [x.name for x in (await calls.queue(db_session, owner_id=karim.id, view="mine", filt="bob", now=NOW))["rows"]] == ["Lumière Immobilier"]
    assert (await calls.stats(db_session, now=NOW))["bob"] == 2
    assert (await calls.stats(db_session, user_id=karim.id, now=NOW))["bob"] == 1
    a.opted_out_at = NOW
    await db_session.commit()
    assert (await calls.stats(db_session, now=NOW))["bob"] == 1


@pytest.mark.asyncio
async def test_bob_filter_through_the_api(client, db_session, monkeypatch):
    monkeypatch.setattr(email_service, "send_email", lambda *a, **k: True)
    sales, karim = await _user(db_session, "SALES")
    a = await _called(db_session)
    await calls.record(db_session, a, user_id=karim.id, user_name="Karim D.", outcome="BOB", now=NOW)
    r = (await client.get("/api/v1/superadmin/immo100/calls?filter=bob", headers=sales)).json()
    assert [x["name"] for x in r["rows"]] == ["Lumière Immobilier"] and r["rows"][0]["state_label"] == "Intéressée par Bob"
    assert r["stats"]["bob"] == 1 and r["outcomes"]["BOB"] == "Intéressée par Bob"
    assert (await client.get("/api/v1/superadmin/immo100/calls?filter=bof", headers=sales)).status_code in (404, 422)


def test_call_sheet_script():
    sa = (ROOT / "static/superadmin/index.html").read_text()
    for needle in ("const CALL_SCRIPT_STEPS", "Pendant vos visites, il vous arrive de manquer des appels ?",  # lot 176 : script en 5 temps (texte du lot 186)
                   '["Bob remplace mes conseillers ?"', '["Combien ça coûte ?"',
                   '["bob", "Intéressées par Bob"]', "BOB: \"active\""):
        assert needle in sa, needle
    assert "<strong>L'essentiel</strong>" not in sa
