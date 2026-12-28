"""Lot 164 (28/12, maquette « Lot O » validée) — une seule équipe avec un périmètre par personne (AgenC'AI, Immo100 ou
les deux), commerciaux indépendants d'Immo100 (leur file d'appels seulement, charte acceptée à la première connexion)."""
import pytest

from app.services import console_bridge as cb, sa_roles
from app.tests.test_lot89_connecteur_naomy import naomy_env  # noqa: F401
from app.tests.test_lot119_roles_super_admin import _h, _member
from app.tests.test_lot120_interrupteur_consoles import _from_naomy
from app.tests.test_lot163_appels_immo100 import _called


async def _scoped(db, *roles, scopes, independent=False, charter=True):
    m = await _member(db, *roles)
    m.scopes, m.independent = scopes, independent
    m.charter_version = sa_roles.CHARTER_VERSION if charter and independent else None
    await db.commit()
    return m


def test_scopes_limit_the_roles():
    assert sa_roles.can(["SALES"], "prospects.view") and sa_roles.can(["SALES"], "immo100.calls")  # sans périmètre : tout
    assert not sa_roles.can(["SALES"], "prospects.view", ["IMMO100"]) and sa_roles.can(["SALES"], "immo100.calls", ["IMMO100"])
    assert not sa_roles.can(["SALES"], "immo100.view", ["AGENCAI"]) and sa_roles.can(["SALES"], "prospects.edit", ["AGENCAI"])
    assert sa_roles.can(["OWNER"], "team.manage", ["IMMO100"]) and sa_roles.can(["SALES"], "self", [])
    assert sa_roles.perms_for(["SALES"], ["IMMO100"], independent=True) == ["immo100.calls", "self"]
    assert sa_roles.can(["MARKETING"], "immo100.journal", ["IMMO100"]) and not sa_roles.can(["MARKETING"], "immo100.calls")
    assert sa_roles.can(["TECH"], "immo100.edit", ["IMMO100"]) and not sa_roles.can(["TECH"], "immo100.campaigns")


@pytest.mark.asyncio
async def test_routes_follow_the_scope(client, db_session):
    immo = await _scoped(db_session, "SALES", scopes=["IMMO100"])
    agencai = await _scoped(db_session, "SALES", scopes=["AGENCAI"])
    assert (await client.get("/api/v1/superadmin/immo100/overview?city=lyon", headers=_h(immo))).status_code == 200
    assert (await client.get("/api/v1/superadmin/overview", headers=_h(immo))).status_code == 403
    assert (await client.get("/api/v1/superadmin/immo100/overview?city=lyon", headers=_h(agencai))).status_code == 403
    assert (await client.get("/api/v1/superadmin/overview", headers=_h(agencai))).status_code == 200
    me = (await client.get("/api/v1/superadmin/me", headers=_h(immo))).json()
    assert me["scopes"] == ["IMMO100"] and me["scope_labels"] == ["Immo100"] and "overview" not in me["perms"]
    assert "immo100.calls" in me["perms"] and me["charter"] is None
    assert (await client.get("/api/v1/superadmin/console/agents", headers=_h(immo))).status_code == 403  # pas de Naomy


@pytest.mark.asyncio
async def test_invite_rules(client, db_session, monkeypatch):
    from app.api.superadmin import team

    monkeypatch.setattr(team, "_send_invite", lambda member, inviter, now: ("url", True))
    owner = await _member(db_session, "OWNER")
    url, h = "/api/v1/superadmin/team/invite", _h(owner)
    base = {"email": "karim@exemple.fr", "full_name": "Karim D."}
    assert (await client.post(url, headers=h, json={**base, "roles": ["SALES"], "scopes": []})).status_code == 422
    assert (await client.post(url, headers=h, json={**base, "roles": ["SALES"], "scopes": ["MOON"]})).status_code == 422
    assert (await client.post(url, headers=h, json={**base, "roles": ["SALES"], "scopes": ["IMMO100", "MOON"]})).status_code == 422
    assert (await client.post(url, headers=h, json={**base, "roles": ["OWNER"], "scopes": ["IMMO100"]})).status_code == 422
    bad = await client.post(url, headers=h, json={**base, "roles": ["MARKETING"], "scopes": ["IMMO100"], "independent": True})
    assert bad.status_code == 422 and "indépendant" in bad.json()["detail"]
    assert (await client.post(url, headers=h, json={**base, "roles": ["SALES"], "scopes": ["AGENCAI", "IMMO100"],
                                                     "independent": True})).status_code == 422
    r = (await client.post(url, headers=h, json={**base, "roles": ["SALES"], "scopes": ["IMMO100"], "independent": True})).json()
    assert r["scopes"] == ["IMMO100"] and r["independent"] is True and r["charter_accepted_at"] is None
    r = (await client.post(url, headers=h, json={"email": "sarah@exemple.fr", "full_name": "Sarah L.", "roles": ["MARKETING"]})).json()
    assert r["scopes"] == ["AGENCAI", "IMMO100"] and r["independent"] is False  # sans périmètre : les deux


@pytest.mark.asyncio
async def test_update_scope(client, db_session):
    owner = await _member(db_session, "OWNER")
    sales = await _member(db_session, "SALES")
    url = f"/api/v1/superadmin/team/{sales.id}"
    r = (await client.put(url, headers=_h(owner), json={"scopes": ["IMMO100"]})).json()
    assert r["scopes"] == ["IMMO100"] and r["roles"] == ["SALES"]
    await db_session.refresh(sales)
    assert cb.member_view(sales)["actif"] is False  # Naomy coupe son accès
    assert (await client.put(url, headers=_h(owner), json={"roles": ["OWNER"]})).status_code == 422  # Propriétaire = tout
    r = (await client.put(url, headers=_h(owner), json={"roles": ["OWNER"], "scopes": ["AGENCAI", "IMMO100"]})).json()
    assert r["roles"] == ["OWNER"]
    assert (await client.put(f"/api/v1/superadmin/team/{owner.id}", headers=_h(owner),
                             json={"scopes": ["IMMO100"]})).status_code in (409, 422)
    team = (await client.get("/api/v1/superadmin/team", headers=_h(owner))).json()
    assert team["scopes"] == [{"code": "AGENCAI", "label": "AgenC'AI"}, {"code": "IMMO100", "label": "Immo100"}]
    assert all("attributed" in m for m in team["members"])


@pytest.mark.asyncio
async def test_independent_and_charter(client, db_session):
    owner = await _member(db_session, "OWNER")
    karim = await _scoped(db_session, "SALES", scopes=["IMMO100"], independent=True, charter=False)
    h, base = _h(karim), "/api/v1/superadmin/immo100/calls"
    me = (await client.get("/api/v1/superadmin/me", headers=h)).json()
    assert me["charter"]["required"] is True and me["perms"] == [] and len(me["charter"]["points"]) == 7
    blocked = await client.get(base, headers=h)
    assert blocked.status_code == 403 and "charte" in blocked.json()["detail"]
    me = (await client.post("/api/v1/superadmin/me/charter", headers=h)).json()
    assert me["perms"] == ["immo100.calls", "self"] and me["charter"]["required"] is False
    await db_session.refresh(karim)
    assert karim.charter_version == sa_roles.CHARTER_VERSION and karim.charter_accepted_at is not None
    assert (await client.post("/api/v1/superadmin/me/charter", headers=_h(owner))).status_code == 409
    assert (await client.get("/api/v1/superadmin/immo100/overview?city=lyon", headers=h)).status_code == 403  # pas l'annuaire
    assert (await client.get(f"{base}?view=team", headers=h)).status_code == 403
    assert (await client.get(f"{base}?view=free", headers=h)).status_code == 403
    mine_a = await _called(db_session, "Confiée", call_owner_id=karim.id)
    other = await _called(db_session, "Pas confiée")
    r = (await client.get(base, headers=h)).json()
    assert [x["name"] for x in r["rows"]] == ["Confiée"] and r["independent"] is True
    assert (await client.get(f"{base}/{mine_a.id}", headers=h)).status_code == 200
    assert (await client.get(f"{base}/{other.id}", headers=h)).status_code == 404
    assert (await client.post(f"{base}/{other.id}", headers=h, json={"outcome": "NO_ANSWER"})).status_code == 404
    assert (await client.post(f"{base}/{other.id}/take", headers=h)).status_code == 404
    assert (await client.post(f"{base}/{mine_a.id}/take", headers=h)).status_code == 403
    assert (await client.post(f"{base}/{mine_a.id}", headers=h, json={"outcome": "INTERESTED"})).status_code == 200
    members = (await client.get(base, headers=_h(owner))).json()["members"]
    assert {"id": str(karim.id), "name": karim.full_name, "independent": True} in members  # l'équipe peut lui confier des agences
    assert cb.member_view(karim)["actif"] is False


@pytest.mark.asyncio
async def test_naomy_entry_refused_outside_agencai(client, db_session, naomy_env):  # noqa: F811
    immo = await _scoped(db_session, "TECH", scopes=["IMMO100"])
    r = await client.post("/api/v1/superadmin/console/entree", json={"jeton": _from_naomy(immo)})
    assert r.status_code == 401


def test_screen():
    html = open("app/static/superadmin/index.html", encoding="utf-8").read()
    assert "function showCharter()" in html and "/api/v1/superadmin/me/charter" in html and "Commercial indépendant (Immo100)" in html
    assert 'data-section="calls" data-perm="immo100.calls"' in html and 'data-section="immo100" data-perm="immo100.view"' in html
    assert "function firstSection()" in html and 'id="inv-scopes"' in html and "<h1>Équipe</h1>" in html
    assert "jamais l'annuaire complet ni les exports" in html
