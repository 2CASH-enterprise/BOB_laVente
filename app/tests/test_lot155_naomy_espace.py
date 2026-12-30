"""
Lot 155 (23/12, validé par Thérèse : « Naomy, Assistante CM », écran Résultats) — Naomy dans l'espace Immo100 :
activation par code d'appairage « ESPACE » (serveur à serveur, sans numéro WhatsApp, ouverte pendant la bêta), rubrique
« Naomy, Assistante CM » (posts, biens sans post, résultats, réglages, liaison Facebook), rôles contrôlés par Bob.
"""
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.naomy import NaomyConnection, NaomyPairingCode
from app.models.tenant import Tenant, TenantPlan
from app.models.user import Role, User
from app.services import espace_agents as ea, naomy_bridge

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
NOW = datetime.now(timezone.utc)
PWD = "motdepasse-123"


@pytest.fixture
def site(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "immo100_site_url", "https://immo100.fr")
    monkeypatch.setattr(s, "naomy_platform_secret", "secret-de-test")
    monkeypatch.setattr(s, "naomy_base_url", "https://agenc-ai.com/naomy")
    monkeypatch.setattr(s, "naomy_espace_enabled", True)


async def _agency(db, country="FR", plan=TenantPlan.FREE):
    mail = f"a{uuid.uuid4().hex[:8]}@agence.fr"
    t = Tenant(name="Lumière Immobilier", country=country, currency="EUR", email=mail, plan=plan,
               business_type="REAL_ESTATE", business_type_chosen_at=NOW)
    db.add(t)
    await db.flush()
    for role in (Role.OWNER, Role.AGENT, Role.VIEWER):
        db.add(User(tenant_id=t.id, email=f"{role.value.lower()}.{mail}", hashed_password=hash_password(PWD),
                    full_name=role.value, role=role))
    await db.commit()
    return t


async def _h(client, tenant, role="owner"):
    r = await client.post("/api/v1/auth/login", data={"username": f"{role}.{tenant.email}", "password": PWD})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _link(db, tenant):
    db.add(NaomyConnection(tenant_id=tenant.id, status="ACTIVE", naomy_account="nao-1", confirmation_number="",
                           events_url="https://agenc-ai.com/naomy/api/bob/evenements",
                           api_key_hash=uuid.uuid4().hex + uuid.uuid4().hex[:32], events_secret="s" * 32))
    await db.commit()


def _pairing(code, number=None):
    body = {"code": code, "compte_naomy": "nao-77", "url_evenements": "https://agenc-ai.com/naomy/api/bob/evenements"}
    if number:
        body["numero_confirmation"] = number
    return body


@pytest.mark.asyncio
async def test_espace_code_pairs_without_number_and_free_plan(db_session, site, monkeypatch):
    monkeypatch.setattr(get_settings(), "naomy_allowed_host", "agenc-ai.com")
    monkeypatch.setattr(get_settings(), "naomy_allowed_path", "/naomy/")
    agency = await _agency(db_session)
    start = datetime.now(timezone.utc)
    code = await naomy_bridge.create_espace_code(db_session, agency)
    rec = (await db_session.execute(select(NaomyPairingCode).where(NaomyPairingCode.tenant_id == agency.id))).scalar_one()
    assert rec.origin == "ESPACE" and 9 * 60 < (rec.expires_at.replace(tzinfo=timezone.utc) - start).total_seconds() < 11 * 60
    out = await naomy_bridge.pair(db_session, _pairing(code))  # sans numéro, formule gratuite : accepté (bêta Immo100)
    assert out["boutique_id"] == str(agency.id) and out["cle_api"]
    conn = await naomy_bridge.active_connection(db_session, agency.id)
    assert conn.confirmation_number == "" and conn.scope == "complete"
    # Un code ordinaire exige toujours le numéro ; une boutique gratuite hors Immo100 reste refusée.
    other = await _agency(db_session, country="CI")
    url = await naomy_bridge.create_pairing(db_session, other)
    plain = url.rsplit("=", 1)[1]
    with pytest.raises(naomy_bridge.NaomyError) as e:
        await naomy_bridge.pair(db_session, _pairing(plain))
    assert e.value.status == 400
    with pytest.raises(naomy_bridge.NaomyError) as e:
        await naomy_bridge.pair(db_session, _pairing(plain, "+2250700000000"))
    assert e.value.status == 403
    with pytest.raises(naomy_bridge.NaomyError) as e:  # numéro mal écrit : refusé même avec un code ESPACE
        await naomy_bridge.pair(db_session, _pairing(await naomy_bridge.create_espace_code(db_session, agency), "0612"))
    assert e.value.status == 400


@pytest.mark.asyncio
async def test_activate(client, db_session, site, monkeypatch):
    sent = []

    async def fake(method, url, headers, body):
        sent.append((method, url, json.loads(body or b"{}"), json.loads(headers["X-Bob-Utilisateur"])))
        return 200, b'{"ok": true}'

    monkeypatch.setattr(ea, "_http", fake)
    agency = await _agency(db_session)
    url = "/api/v1/tenants/me/espace/naomy/activer"
    assert (await client.post(url, headers=await _h(client, agency, "agent"))).status_code == 403
    r = await client.post(url, headers=await _h(client, agency))
    assert r.status_code == 200 and r.json() == {"ok": True, "deja_reliee": False}
    method, target, body, user = sent[0]
    assert method == "POST" and target == "https://agenc-ai.com/naomy/api/espace/activer" and user["role"] == "OWNER"
    assert len(body["code_appairage"]) == naomy_bridge.CODE_LENGTH
    rec = (await db_session.execute(select(NaomyPairingCode).where(NaomyPairingCode.tenant_id == agency.id))).scalar_one()
    assert rec.origin == "ESPACE" and rec.code_hash == naomy_bridge.digest(body["code_appairage"])
    await _link(db_session, agency)
    r = await client.post(url, headers=await _h(client, agency))
    assert r.json() == {"ok": True, "deja_reliee": True} and len(sent) == 1
    # Naomy refuse : son message est rendu ; contrat éteint : indisponible ; hors Immo100 : indisponible.
    async def refuse(*a):
        return 422, b'{"erreur": "boutique", "message": "Impossible de creer la boutique."}'
    monkeypatch.setattr(ea, "_http", refuse)
    fresh = await _agency(db_session)
    r = await client.post(url, headers=await _h(client, fresh))
    assert r.status_code == 422 and r.json() == {"erreur": "boutique", "message": "Impossible de creer la boutique."}
    monkeypatch.setattr(get_settings(), "naomy_espace_enabled", False)
    assert (await client.post(url, headers=await _h(client, fresh))).status_code == 404


@pytest.mark.asyncio
async def test_relayed_routes_and_roles(client, db_session, site, monkeypatch):
    calls = []

    async def fake(method, url, headers, body):
        calls.append((method, url.split("/api/espace", 1)[1], json.loads(body) if body else None))
        if url.endswith("/actions"):
            return 200, b'{"ok": true, "message": "ok", "url": "https://agenc-ai.com/naomy/meta/accord/abc"}'
        return 200, b'{"elements": [{"id": "P1", "titre": "Nouveau"}]}'

    monkeypatch.setattr(ea, "_http", fake)
    agency = await _agency(db_session)
    owner, agent, viewer = await _h(client, agency), await _h(client, agency, "agent"), await _h(client, agency, "viewer")
    base = "/api/v1/tenants/me/espace/naomy"
    assert (await client.get(f"{base}/publications", headers=owner)).status_code == 409  # pas encore reliée
    await _link(db_session, agency)
    assert (await client.get(f"{base}/publications?statut=A_VALIDER&page=2", headers=agent)).json()["elements"][0]["id"] == "P1"
    assert calls[-1] == ("GET", "/publications?statut=A_VALIDER&page=2", None)
    assert (await client.get(f"{base}/publications?statut=TOUT", headers=owner)).status_code == 400
    assert (await client.get(f"{base}/publications/P1", headers=viewer)).status_code == 200
    assert (await client.get(f"{base}/publications/..%2Fresume", headers=owner)).status_code in (400, 404)
    before = len(calls)
    assert (await client.get(f"{base}/publications/P1%3Fstatut%3DX", headers=owner)).status_code == 400
    assert len(calls) == before  # identifiant refusé avant tout appel à Naomy
    # Modifier le texte : agent oui, lecteur non ; changer la date : propriétaire ou administrateur.
    assert (await client.put(f"{base}/publications/P1", json={"texte": "Nouveau texte"}, headers=agent)).status_code == 200
    assert calls[-1] == ("PUT", "/publications/P1", {"texte": "Nouveau texte"})
    assert (await client.put(f"{base}/publications/P1", json={"texte": "x"}, headers=viewer)).status_code == 403
    later = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%dT18:00:00")  # lot 155 b : 5 min à 30 jours
    assert (await client.put(f"{base}/publications/P1", json={"date_prevue": later}, headers=agent)).status_code == 403
    assert (await client.put(f"{base}/publications/P1", json={"date_prevue": later}, headers=owner)).status_code == 200
    assert (await client.put(f"{base}/publications/P1", json={}, headers=owner)).status_code == 400
    # Valider, refuser : propriétaire ou administrateur ; autre version : agent aussi.
    assert (await client.post(f"{base}/publications/P1/valider", headers=agent)).status_code == 403
    assert (await client.post(f"{base}/publications/P1/valider", headers=owner)).status_code == 200
    assert (await client.post(f"{base}/publications/P1/refuser", json={"motif": "Trop long"}, headers=owner)).status_code == 200
    assert calls[-1] == ("POST", "/publications/P1/refuser", {"motif": "Trop long"})
    assert (await client.post(f"{base}/publications/P1/autre-version", json={"consigne": "Plus court"}, headers=agent)).status_code == 200
    assert (await client.post(f"{base}/publications/P1/autre-version", headers=viewer)).status_code == 403
    assert (await client.post(f"{base}/publications/P1/publier", headers=owner)).status_code == 404
    # Réglages : lecture pour tous, écriture propriétaire ou administrateur.
    assert (await client.get(f"{base}/reglages", headers=agent)).status_code == 200
    assert (await client.put(f"{base}/reglages", json={"valeurs": {"frequence": 3}}, headers=agent)).status_code == 403
    assert (await client.put(f"{base}/reglages", json={"valeurs": {"frequence": 3, "x": [1]}}, headers=owner)).status_code == 200
    assert calls[-1] == ("PUT", "/reglages", {"valeurs": {"frequence": 3}})
    # Résultats : 92 jours au plus.
    assert (await client.get(f"{base}/resultats?du=2026-12-01&au=2026-12-23", headers=agent)).status_code == 200
    assert calls[-1] == ("GET", "/resultats?du=2026-12-01&au=2026-12-23&page=1", None)
    assert (await client.get(f"{base}/resultats?du=2026-01-01&au=2026-12-23", headers=agent)).status_code == 400
    assert (await client.get(f"{base}/biens-sans-post", headers=agent)).status_code == 200
    # Relier Facebook : propriétaire ou administrateur, adresse de Naomy seulement.
    assert (await client.post(f"{base}/relier-meta", headers=agent)).status_code == 403
    r = await client.post(f"{base}/relier-meta", headers=owner)
    assert r.json() == {"url": "https://agenc-ai.com/naomy/meta/accord/abc"}
    assert calls[-1] == ("POST", "/actions", {"element_id": "meta:relier", "action": "relier_meta"})

    async def evil(method, url, headers, body):
        return 200, b'{"ok": true, "url": "https://ailleurs.example/accord"}'
    monkeypatch.setattr(ea, "_http", evil)
    assert (await client.post(f"{base}/relier-meta", headers=owner)).status_code == 502

    async def down(*a):
        raise OSError("panne")
    monkeypatch.setattr(ea, "_http", down)
    r = await client.get(f"{base}/publications", headers=owner)
    assert r.status_code == 503 and r.json()["erreur"] == "indisponible"

    async def invalid(*a):
        return 422, b'{"erreur": "mention", "message": "Le prix ne peut pas etre retire.", "champs": ["texte"]}'
    monkeypatch.setattr(ea, "_http", invalid)
    r = await client.put(f"{base}/publications/P1", json={"texte": "sans prix"}, headers=owner)
    assert r.status_code == 422 and r.json() == {"erreur": "mention", "message": "Le prix ne peut pas etre retire."}


@pytest.mark.asyncio
async def test_roles_sent_to_naomy_and_view_flags(db_session, site):
    assert [ea.contract_role(r) for r in ("OWNER", "ADMIN", "MANAGER", "AGENT", "VIEWER")] == \
        ["OWNER", "ADMIN", "AGENT", "AGENT", "AGENT"]
    assert ea.can_validate("ADMIN") and not ea.can_validate("MANAGER") and not ea.can_edit("VIEWER") and ea.can_edit("AGENT")
    agency = await _agency(db_session)
    view = await ea.view(db_session, agency, uuid.uuid4(), "AGENT")
    assert view["peut_valider"] is False and view["peut_modifier"] is True and view["agents"][0]["etat"] == "A_ACTIVER"
    assert view["agents"][0]["role"] == "Assistante CM · Facebook et Instagram"
    assert ea.meta_url_ok("https://agenc-ai.com/naomy/meta/x") and not ea.meta_url_ok("http://agenc-ai.com/naomy/meta/x")
    assert not ea.meta_url_ok("https://agenc-ai.com/bob/x") and not ea.meta_url_ok("https://agenc-ai.com.evil.fr/naomy/x")


def test_dashboard():
    assert 'comBtn.dataset.label = "Naomy, Assistante CM"' in HTML and "</svg></span>Naomy, Assistante CM<span" in HTML
    assert '["ok", "refus", "aucune_page", "expire"].includes(m)' in HTML and "Aucune Page Facebook trouvée" in HTML
    fn = HTML[HTML.index("async function naomyClick(ev)"):HTML.index("async function loadImmoHome()")]
    assert fn.index('window.open("", "_blank")') < fn.index('await naomyApi("/relier-meta", "POST")')
    for tab in ("À valider", "Biens sans post", "Programmés", "Publiés", "Résultats", "Réglages"):
        assert f'"{tab}"]' in HTML, tab
    assert "jamais remplacé par 0" in HTML and "Personnes touchées : bientôt disponible" in HTML
    assert 'data-act="ouvrir" data-id="${esc(p.id)}"' in HTML  # aucun identifiant de Naomy dans un onclick
    assert "body.detail || body.message" in HTML
    assert "/naomy/api/espace" not in HTML
