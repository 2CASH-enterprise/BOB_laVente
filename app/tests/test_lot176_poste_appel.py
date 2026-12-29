"""
Lot 176 (29/12, maquette « Lot W » et textes validés par Thérèse) — « Immo100 · Appels » renforcée : chiffres réels avec
seuils (annuaire jeune), script en 5 temps, présentation adaptée, 12 objections, « Ne plus appeler », mode entraînement.
"""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.agents.dependency import get_llm_client
from app.main import app
from app.models.immo100 import DirectoryRequest
from app.services import call_training, immo100, immo100_calls as calls
from app.tests.fakes import FakeLLMClient, text_response
from app.tests.test_lot119_roles_super_admin import _h
from app.tests.test_lot140_immo100 import agency
from app.tests.test_lot163_appels_immo100 import _called, _user
from app.tests.test_lot164_perimetre_equipe import _scoped

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_facts_follow_the_life_of_the_directory(db_session):
    a = await _called(db_session)
    for i in range(3):
        await agency(db_session, f"Agence {i}")
    f = await calls.facts(db_session, a)
    assert f["cards"] == [{"value": 4, "label": f"agences recensées · {f['place']}"}] and f["proof"] is False  # rien de décevant
    a.views_month, a.views_month_count = immo100.month_of(immo100.now_utc()), 9
    await db_session.commit()
    assert len((await calls.facts(db_session, a))["cards"]) == 1  # 9 vues : sous le seuil
    a.views_month_count = calls.MIN_VIEWS
    db_session.add(DirectoryRequest(agency_id=a.id, month=immo100.month_of(immo100.now_utc()), project="VENTE", message="x",
                                    consent_at=datetime.now(timezone.utc), outcome="SELLER"))
    verified = []
    for i in range(3):
        v = await agency(db_session, f"Vérifiée {i}")
        v.verified_at = datetime.now(timezone.utc)
        verified.append(v)
    await db_session.commit()
    f = await calls.facts(db_session, a)
    labels = [c["label"] for c in f["cards"]]
    assert f["proof"] is True and f["cards"][0]["value"] == 7
    assert any("déjà vérifiées" in x for x in labels) and "vues de sa fiche ce mois-ci" in labels
    assert any("demandes non transmises" in x for x in labels)


@pytest.mark.asyncio
async def test_call_sheet_returns_the_facts(client, db_session):
    headers, me = await _user(db_session, "SALES")
    a = await _called(db_session)
    sheet = (await client.get(f"/api/v1/superadmin/immo100/calls/{a.id}", headers=headers)).json()
    assert sheet["facts"]["cards"][0]["label"].startswith("agences recensées") and "proof" in sheet["facts"]
    assert sheet["outcomes"]["OPT_OUT"] == "Ne plus appeler"


@pytest.mark.asyncio
async def test_training_reply_and_feedback(client, db_session):
    headers, me = await _user(db_session, "SALES")
    fb = json.dumps({"points": [{"label": "Présentation et origine du numéro", "ok": True},
                                {"label": "Objection SeLoger : réponse trop longue", "ok": False}],
                     "conseil": "Citez un chiffre réel de la fiche."})
    llm = FakeLLMClient([text_response("Encore un annuaire ? On est déjà sur SeLoger."), text_response("Voici : " + fb)])
    app.dependency_overrides[get_llm_client] = lambda: llm
    try:
        msgs = [{"role": "me", "text": "Bonjour, je suis Karim, de l'équipe Immo100."}]
        r = await client.post("/api/v1/superadmin/immo100/calls/training/reply", headers=headers,
                              json={"persona": "SCEPTIQUE", "messages": msgs})
        assert r.json() == {"text": "Encore un annuaire ? On est déjà sur SeLoger."}
        assert "Agence des Pentes" in llm.received_systems[0] and "SeLoger" in llm.received_systems[0]
        assert llm.received_messages[0][-1]["role"] == "user"
        msgs.append({"role": "them", "text": r.json()["text"]})
        out = (await client.post("/api/v1/superadmin/immo100/calls/training/feedback", headers=headers,
                                 json={"persona": "SCEPTIQUE", "messages": msgs})).json()
        assert out["points"][1] == {"label": "Objection SeLoger : réponse trop longue", "ok": False}
        assert out["advice"] == "Citez un chiffre réel de la fiche."
        bad = await client.post("/api/v1/superadmin/immo100/calls/training/reply", headers=headers,
                                json={"persona": "PIRATE", "messages": msgs})
        assert bad.status_code == 422
        empty = await client.post("/api/v1/superadmin/immo100/calls/training/feedback", headers=headers,
                                  json={"persona": "PRESSE", "messages": []})
        assert empty.status_code == 422
    finally:
        app.dependency_overrides.pop(get_llm_client, None)


@pytest.mark.asyncio
async def test_training_is_open_to_independents_and_closed_to_others(client, db_session):
    karim = await _scoped(db_session, "SALES", scopes=["IMMO100"], independent=True)
    app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient([text_response("Allô ?")])
    try:
        r = await client.post("/api/v1/superadmin/immo100/calls/training/reply", headers=_h(karim),
                              json={"persona": "PRESSE", "messages": [{"role": "me", "text": "Bonjour"}]})
        assert r.status_code == 200
        marketing, _ = await _user(db_session, "MARKETING")
        assert (await client.post("/api/v1/superadmin/immo100/calls/training/reply", headers=marketing,
                                  json={"persona": "PRESSE", "messages": []})).status_code == 403
    finally:
        app.dependency_overrides.pop(get_llm_client, None)


@pytest.mark.asyncio
async def test_training_stores_nothing(db_session):
    from sqlalchemy import func, select

    from app.models.immo100 import AgencyCall

    llm = FakeLLMClient([text_response("Allô ?"), text_response("pas de JSON")])
    assert await call_training.reply(llm, "FILTRE", [{"role": "them", "text": "Agence des Pentes ?"}]) == "Allô ?"
    assert llm.received_messages[0][0] == {"role": "user", "content": "(le téléphone sonne)"}
    out = await call_training.feedback(llm, "FILTRE", [{"role": "me", "text": "Bonjour"}])
    assert out["points"] == [] and "indisponible" in out["advice"]
    assert (await db_session.execute(select(func.count()).select_from(AgencyCall))).scalar_one() == 0
    with pytest.raises(ValueError):
        call_training.check("PRESSE", [{"role": "me", "text": "x"}] * (call_training.MAX_TURNS + 1))


def test_script_texts():
    sa = (ROOT / "static/superadmin/index.html").read_text()
    for needle in ('const CALL_SCRIPT_STEPS = ["Accroche", "Permission", "Découverte", "Présentation", "Conclusion"]',
                   "l'annuaire des agences de quartier", "les vendeurs du quartier qui cherchent une agence pour estimer",
                   "vous passez devant les agences qui ne l'ont pas fait", "vous n'avez rien à perdre",
                   "Je vous envoie le lien, on le fait maintenant ?", "Plusieurs agences de ${place} l'ont déjà fait.",
                   "Bob, l'assistant IA de l'agence, décroche à votre place", "Naomy prépare des publications",
                   "Revendiquer en restant en ligne", "Démonstration de Bob", "function openTraining", "Mode entraînement",
                   'k === "OPT_OUT" ? " danger" : ""'):
        assert needle in sa, needle
    assert sa.count('["Je suis déjà sur SeLoger"') == 1 and len(sa.split("const CALL_OBJECTIONS = [")[1].split("];")[0].split("\n  [")) == 13
    assert "la première vérifiée" not in sa and "aucune n'a encore revendiqué" not in sa
