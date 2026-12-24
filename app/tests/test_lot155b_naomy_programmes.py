"""Lot 155 b — posts programmés : changer la date, annuler la publication ; date à l'heure de Paris ; limite du texte."""
import json
from datetime import datetime, timezone

import pytest

from app.services import espace_agents as ea
from app.tests.test_lot155_naomy_espace import HTML, _agency, _h, _link, site  # noqa: F401

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)  # 13 h à Paris


def test_paris_date_adds_the_offset_and_checks_naomy_limits():
    assert ea.paris_date("2026-12-24T18:00:00", NOW) == "2026-12-24T18:00:00+01:00"
    assert ea.paris_date("2026-12-24 18:00", NOW) == "2026-12-24T18:00:00+01:00"
    assert ea.paris_date("2027-01-20T09:30", NOW) == "2027-01-20T09:30:00+01:00"
    assert ea.paris_date("2026-12-24T13:06", NOW) == "2026-12-24T13:06:00+01:00"  # 6 minutes après : accepté
    for bad in ("2026-12-24T13:04", "2026-12-24T12:00", "2027-01-24T13:01", "2026-02-30T10:00", "demain", "",
                "2026-12-24T18:00:00+05:00", None):
        with pytest.raises(ea.ProxyError) as e:
            ea.paris_date(bad, NOW)
        assert e.value.status == 422 and e.value.code == "date_invalide", bad
    summer = datetime(2027, 6, 1, 8, 0, tzinfo=timezone.utc)
    assert ea.paris_date("2027-06-02T10:00", summer) == "2027-06-02T10:00:00+02:00"  # heure d'été


@pytest.mark.asyncio
async def test_scheduled_post_routes(client, db_session, site, monkeypatch):  # noqa: F811
    calls = []

    async def fake(method, url, headers, body):
        calls.append((method, url.split("/api/espace", 1)[1], json.loads(body) if body else None))
        return 200, b'{"ok": true, "message": "Le post est de nouveau a valider."}'

    monkeypatch.setattr(ea, "_http", fake)
    agency = await _agency(db_session)
    await _link(db_session, agency)
    owner, agent = await _h(client, agency), await _h(client, agency, "agent")
    base = "/api/v1/tenants/me/espace/naomy/publications/P1"
    # Annuler la publication : propriétaire ou administrateur, corps vide.
    assert (await client.post(f"{base}/deprogrammer", headers=agent)).status_code == 403
    r = await client.post(f"{base}/deprogrammer", json={"x": 1}, headers=owner)
    assert r.status_code == 200 and calls[-1] == ("POST", "/publications/P1/deprogrammer", {})
    # Changer la date : envoyée avec le fuseau de Paris ; hors limites, refusée sans appel.
    before = len(calls)
    r = await client.put(base, json={"date_prevue": "2099-01-01T10:00"}, headers=owner)
    assert r.status_code == 422 and r.json()["erreur"] == "date_invalide" and len(calls) == before
    soon = datetime.now(timezone.utc).astimezone(ea_zone()).replace(second=0, microsecond=0)
    from datetime import timedelta
    target = (soon + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    assert (await client.put(base, json={"date_prevue": target}, headers=owner)).status_code == 200
    assert calls[-1][2]["date_prevue"].startswith(target) and calls[-1][2]["date_prevue"][-6:] in ("+01:00", "+02:00")
    # Texte : 2 200 caractères au plus, jamais coupé en silence.
    r = await client.put(base, json={"texte": "a" * 2201}, headers=agent)
    assert r.status_code == 422 and r.json()["erreur"] == "texte_trop_long" and len(calls) == before + 1
    assert (await client.put(base, json={"texte": "a" * 2200}, headers=agent)).status_code == 200
    assert len(calls[-1][2]["texte"]) == 2200

    async def late(*a):
        return 409, b'{"erreur": "deja_publie", "message": "Ce post est deja publie."}'
    monkeypatch.setattr(ea, "_http", late)
    r = await client.post(f"{base}/deprogrammer", headers=owner)
    assert r.status_code == 409 and r.json() == {"erreur": "deja_publie", "message": "Ce post est deja publie."}


def ea_zone():
    from zoneinfo import ZoneInfo
    return ZoneInfo("Europe/Paris")


def test_dashboard_scheduled_buttons_counter_and_date_bounds():
    detail = HTML[HTML.index("async function renderNaomyDetail("):HTML.index("function naomyCount()")]
    assert 'scheduled = naomyTab === "PROGRAMMEE"' in detail
    assert 'scheduled ? (admin ? \'<button class="action secondary" data-act="date">Changer la date</button><button class="action secondary" data-act="deprogrammer">Annuler la publication</button>\' : "")' in detail
    assert "Math.min(Math.floor(Number(p.texte_max)), 2200) : 2200" in detail
    click = HTML[HTML.index("async function naomyClick(ev)"):HTML.index("async function loadImmoHome()")]
    dep = click[click.index('act === "deprogrammer"'):]
    assert dep.index("bobConfirm(") < dep.index("/deprogrammer`")
    assert 'naomyTab = "A_VALIDER"; naomySel = id' in dep
    assert "6 * 60000" in click and "30 * 86400000" in click and "chosen < min || chosen > max" in click
    assert "length > naomyTextMax" in click
    counter = HTML[HTML.index("function naomyCount()"):HTML.index("function naomyCount()") + 900]
    assert "save.disabled = over" in counter
    assert "if (f.min) input.min = f.min;" in HTML and "if (f.max) input.max = f.max;" in HTML
