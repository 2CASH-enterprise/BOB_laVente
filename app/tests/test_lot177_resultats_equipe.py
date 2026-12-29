"""
Lot 177 (29/12, maquette « Lot X » validée par Thérèse) — « Résultats de l'équipe » dans Immo100 · Appels : résultats
d'appels de chaque commercial (aujourd'hui, 7 ou 30 jours, détail jour par jour, export CSV), pour la Propriétaire et
le chef des ventes. Les commerciaux ne voient que leurs chiffres et sont prévenus (file ; charte des indépendants).
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.models.immo100 import AgencyCall
from app.services import console_bridge, immo100, immo100_call_results as results, sa_roles
from app.tests.test_lot140_immo100 import agency
from app.tests.test_lot163_appels_immo100 import _called, _user
from app.tests.test_lot164_perimetre_equipe import _scoped
from app.tests.test_lot119_roles_super_admin import _h

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "static" / "superadmin" / "index.html").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 29, 16, 0, tzinfo=timezone.utc)   # mardi 29/12, 17 h à Paris


def _call(db, a, user, when, outcome, **extra):
    db.add(AgencyCall(agency_id=a.id, user_id=user.id, user_name=user.full_name or user.email, called_at=when,
                      outcome=outcome, **extra))


def test_periods_start_at_midnight_in_paris():
    start, end, days = results.window("today", NOW)
    assert start == datetime(2026, 12, 28, 23, 0, tzinfo=timezone.utc) and end == NOW and len(days) == 1
    start, _, days = results.window("7d", NOW)
    assert days[0].isoformat() == "2026-12-23" and days[-1].isoformat() == "2026-12-29" and len(days) == 7
    assert start == datetime(2026, 12, 22, 23, 0, tzinfo=timezone.utc)
    assert len(results.window("30d", NOW)[2]) == 30


@pytest.mark.asyncio
async def test_team_results_count_each_commercial(db_session):
    _, karim = await _user(db_session, "SALES")
    _, sofia = await _user(db_session, "SALES")
    a, b, c = await _called(db_session, "Agence A"), await _called(db_session, "Agence B"), await _called(db_session, "Agence C")
    mon = NOW - timedelta(days=1)
    _call(db_session, a, karim, NOW - timedelta(hours=1), "INTERESTED", note="Lien envoyé",
          email_sent_at=NOW - timedelta(minutes=50), email_visit_at=NOW - timedelta(minutes=20))
    _call(db_session, b, karim, NOW - timedelta(hours=2), "NO_ANSWER")
    _call(db_session, b, karim, mon, "BOB")
    _call(db_session, c, karim, mon - timedelta(hours=1), "OPT_OUT")
    _call(db_session, c, sofia, NOW - timedelta(days=10), "CALLBACK")   # hors des 7 jours
    _call(db_session, a, sofia, NOW - timedelta(hours=3), "NOT_INTERESTED")
    # appel et première visite avant la période, e-mail dedans : seul l'e-mail compte
    _call(db_session, b, sofia, NOW - timedelta(days=9), "INTERESTED", email_sent_at=NOW - timedelta(days=6),
          email_visit_at=NOW - timedelta(days=8))
    a.verified_at = NOW - timedelta(minutes=5)                            # revendiquée après l'e-mail de Karim
    await db_session.commit()
    d = await results.team(db_session, "7d", NOW)
    rows = {r["id"]: r for r in d["rows"]}
    k, s = rows[str(karim.id)], rows[str(sofia.id)]
    assert (k["calls"], k["reached"], k["interested"], k["bob"], k["opt_out"]) == (4, 3, 1, 1, 1)
    assert (k["emails"], k["opened"], k["claimed"], k["rate"]) == (1, 1, 1, 75)
    assert (s["calls"], s["reached"], s["claimed"], s["rate"]) == (1, 1, 0, 100)
    assert (s["emails"], s["opened"], s["interested"]) == (1, 0, 0)   # la fiche ne compte qu'une fois
    assert d["total"]["calls"] == 5 and d["total"]["claimed"] == 1 and d["total"]["rate"] == 80
    today = await results.team(db_session, "today", NOW)
    assert {r["id"]: r["calls"] for r in today["rows"]}[str(karim.id)] == 2
    assert (await results.team(db_session, "30d", NOW))["total"]["calls"] == 7


@pytest.mark.asyncio
async def test_member_detail_day_by_day(db_session):
    _, karim = await _user(db_session, "SALES")
    _, sofia = await _user(db_session, "SALES")
    a = await _called(db_session, "Agence du Parc")
    _call(db_session, a, karim, NOW - timedelta(hours=1), "BOB", note="Veut voir Bob en démo")
    _call(db_session, a, karim, NOW - timedelta(days=1), "NO_ANSWER")
    _call(db_session, a, sofia, NOW - timedelta(hours=2), "INTERESTED")
    await db_session.commit()
    m = await results.member(db_session, karim, "7d", NOW)
    assert [d["calls"] for d in m["days"]] == [0, 0, 0, 0, 0, 1, 1]
    assert m["total"]["rate"] == 50 and m["team_rate"] == 67
    assert m["last_calls"][0]["agency"] == "Agence du Parc" and m["last_calls"][0]["outcome"] == "Intéressée par Bob"
    assert m["last_calls"][0]["note"] == "Veut voir Bob en démo" and len(m["last_calls"]) == 2


@pytest.mark.asyncio
async def test_only_owner_and_sales_lead_see_the_results(client, db_session):
    owner, _ = await _user(db_session, "OWNER")
    lead, lead_user = await _user(db_session, "SALES_LEAD")
    sales, sales_user = await _user(db_session, "SALES")
    url = "/api/v1/superadmin/immo100/calls/results"
    assert (await client.get(url + "?period=30d", headers=owner)).status_code == 200
    r = await client.get(url + "?period=today", headers=lead)
    assert r.status_code == 200 and r.json()["label"] == "Aujourd'hui"
    d = (await client.get(f"{url}/{sales_user.id}?period=7d", headers=lead)).json()
    assert d["id"] == str(sales_user.id) and len(d["days"]) == 7
    assert (await client.get(url, headers=sales)).status_code == 403
    assert (await client.get(f"{url}/{lead_user.id}", headers=sales)).status_code == 403
    assert (await client.get(url + "?period=1an", headers=owner)).status_code == 404
    indep = await _scoped(db_session, "SALES", scopes=["IMMO100"], independent=True)
    assert (await client.get(url, headers=_h(indep))).status_code == 403
    # le chef des ventes appelle aussi : il a sa file
    assert (await client.get("/api/v1/superadmin/immo100/calls?view=mine", headers=lead)).status_code == 200


def test_sales_lead_role_and_charter():
    assert sa_roles.ROLES["SALES_LEAD"][0] == "Chef des ventes"
    assert sa_roles.perms_for(["SALES_LEAD"], ["IMMO100"]) == ["immo100.calls", "immo100.results", "immo100.view", "self"]
    assert not sa_roles.can(["SALES"], "immo100.results") and sa_roles.can(["OWNER"], "immo100.results", ["AGENCAI", "IMMO100"])
    assert not sa_roles.can(["SALES_LEAD"], "prospects.view")
    assert sa_roles.CHARTER_VERSION == "2026-12-29"
    assert any("visibles par les responsables" in p for p in sa_roles.CHARTER[1])

    class M:
        id, email, full_name, roles, active, invite_token_hash, scopes, independent = (
            "x", "c@a.fr", "C", ["SALES", "SALES_LEAD"], True, None, ["AGENCAI", "IMMO100"], False)
    assert console_bridge.member_view(M())["roles"] == ["SALES"]   # rôle inconnu de Naomy


def test_console_page():
    assert 'data-perm="immo100.results" onclick="openResults()"' in HTML
    assert "Vos résultats d'appels sont visibles par les responsables de l'équipe" in HTML
    assert 'classList.toggle("hidden", can("immo100.results"))' in HTML
    assert "function resultsCsv()" in HTML and "pas de formule dans le tableur" in HTML
    for label in ("Taux joints", "Intéressée par Bob", "Liens ouverts", "Fiches revendiquées", "Ne plus appeler"):
        assert label in HTML
