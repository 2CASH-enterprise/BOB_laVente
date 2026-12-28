"""
Lot 152 (23/12, validé par Thérèse) — un seul espace agence (immo100.fr/espace) pour tous les agents : « À faire
aujourd'hui » de tous les agents, « Votre équipe », rubrique « Communication » (Naomy) ; client du contrat « Espace » v1
(signature demandée par Naomy, 5 secondes au plus, éteint tant que Naomy n'a pas ouvert ses routes).
"""
import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.tenant import Tenant, TenantPlan
from app.models.user import Role, User
from app.services import espace_agents as ea

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
SECRET = "secret-de-plateforme-de-test"


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")
    monkeypatch.setattr(get_settings(), "naomy_platform_secret", SECRET)
    monkeypatch.setattr(get_settings(), "naomy_base_url", "https://agenc-ai.com/naomy")
    monkeypatch.setattr(get_settings(), "naomy_espace_enabled", False)


async def _tenant(db, country="FR", business_type="REAL_ESTATE"):
    mail = f"a{uuid.uuid4().hex[:8]}@agence.fr"
    t = Tenant(name="Lumière Immobilier", country=country, currency="EUR", email=mail, plan=TenantPlan.FREE,
               business_type=business_type, business_type_chosen_at=datetime.now(timezone.utc))
    db.add(t)
    await db.flush()
    db.add(User(tenant_id=t.id, email=mail, hashed_password=hash_password("motdepasse-123"), full_name="Claire Martin",
                role=Role.OWNER))
    await db.commit()
    return t


async def _headers(client, tenant):
    token = (await client.post("/api/v1/auth/login", data={"username": tenant.email, "password": "motdepasse-123"})).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def _connect(db, tenant):
    from app.models.naomy import NaomyConnection

    db.add(NaomyConnection(tenant_id=tenant.id, status="ACTIVE", naomy_account="nao-1", confirmation_number="+33612345678",
                           events_url="https://agenc-ai.com/naomy/api/bob/evenements",
                           api_key_hash=uuid.uuid4().hex + uuid.uuid4().hex[:32], events_secret="s" * 32))
    await db.commit()


def test_signature_follows_the_contract():
    stamp = "1798000000"
    sig = ea.signature(SECRET, stamp, "get", "/naomy/api/espace/publications?statut=A_VALIDER&page=2", "B1", '{"id":"U1","role":"OWNER"}', b"")
    import hashlib
    import hmac
    raw = b"espace-v1\n1798000000\nGET\n/naomy/api/espace/publications?statut=A_VALIDER&page=2\nB1\n{\"id\":\"U1\",\"role\":\"OWNER\"}\n"
    assert sig == "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    headers = {"x-espace-horodatage": stamp, "x-espace-signature": sig, "x-bob-boutique": "B1",
               "x-bob-utilisateur": '{"id":"U1","role":"OWNER"}'}
    target = "/naomy/api/espace/publications?statut=A_VALIDER&page=2"
    assert ea.signature_ok(SECRET, headers, "GET", target, b"", now=1798000100)
    # Rejouée pour une autre boutique, un autre utilisateur, un autre chemin ou un autre corps : refusée.
    assert not ea.signature_ok(SECRET, dict(headers, **{"x-bob-boutique": "B2"}), "GET", target, b"", now=1798000100)
    assert not ea.signature_ok(SECRET, dict(headers, **{"x-bob-utilisateur": '{"id":"U2","role":"OWNER"}'}), "GET", target, b"", now=1798000100)
    assert not ea.signature_ok(SECRET, headers, "GET", target.replace("page=2", "page=3"), b"", now=1798000100)
    assert not ea.signature_ok(SECRET, headers, "POST", target, b"", now=1798000100)
    assert not ea.signature_ok(SECRET, headers, "GET", target, b"{}", now=1798000100)
    # Plus de 5 minutes d'écart, dans les deux sens ; pas de secret : refusée.
    assert not ea.signature_ok(SECRET, headers, "GET", target, b"", now=1798000301)
    assert not ea.signature_ok(SECRET, headers, "GET", target, b"", now=1797999699)
    assert ea.signature_ok(SECRET, headers, "GET", target, b"", now=1798000300)
    assert not ea.signature_ok("", headers, "GET", target, b"", now=1798000100)
    empty = dict(headers, **{"x-espace-signature": ea.signature("", stamp, "GET", target, "B1", headers["x-bob-utilisateur"], b"")})
    assert not ea.signature_ok("", empty, "GET", target, b"", now=1798000100)  # secret absent : jamais accepté
    # Jamais confondue avec la signature de plateforme (horodatage + « . » + corps).
    from app.services.naomy_bridge import sign
    assert sig != sign(SECRET, stamp, b"")


@pytest.mark.asyncio
async def test_calls_are_signed_and_carry_no_personal_data(site):
    seen = {}

    async def sender(method, url, headers, body):
        seen.update(method=method, url=url, headers=headers, body=body)
        return 200, b'{"ok": true}'

    shop, user = uuid.uuid4(), uuid.uuid4()
    status, data = await ea.call("post", "/publications/P1/refuser?x=1", shop, user, "admin", {"motif": "Trop long"},
                                 sender=sender)
    assert status == 200 and data == {"ok": True}
    h = seen["headers"]
    assert seen["method"] == "POST" and seen["url"] == "https://agenc-ai.com/naomy/api/espace/publications/P1/refuser?x=1"
    assert h["X-Espace-Version"] == "1" and h["X-Bob-Boutique"] == str(shop)
    assert json.loads(h["X-Bob-Utilisateur"]) == {"id": str(user), "role": "ADMIN"}
    assert "@" not in h["X-Bob-Utilisateur"]
    lower = {k.lower(): v for k, v in h.items()}
    assert ea.signature_ok(SECRET, lower, "POST", "/naomy/api/espace/publications/P1/refuser?x=1", seen["body"])
    assert json.loads(seen["body"]) == {"motif": "Trop long"}


@pytest.mark.asyncio
async def test_slow_or_broken_agent_is_unavailable(site, monkeypatch):
    monkeypatch.setattr(ea, "TIMEOUT", 0.05)

    async def slow(*a):
        await asyncio.sleep(1)
        return 200, b"{}"

    async def boom(*a):
        return 503, b"{}"

    async def garbage(*a):
        return 200, b"<html>"

    for sender in (slow, boom, garbage):
        with pytest.raises(ea.Unavailable):
            await ea.call("GET", "/resume", "B", "U", "OWNER", sender=sender)
    async def refused(*a):
        return 409, b'{"erreur":"non_relie","message":"Boutique non reliee"}'
    assert (await ea.call("GET", "/resume", "B", "U", "OWNER", sender=refused))[0] == 409  # 4xx : réponse de l'agent


def test_agent_answers_are_cleaned():
    r = ea.clean_resume({"etat": "ACTIF", "message": "x" * 500, "chiffres": [{"libelle": "Posts", "valeur": 6}] * 5})
    assert r["etat"] == "ACTIF" and len(r["message"]) == 200 and len(r["chiffres"]) == 3 and r["chiffres"][0]["valeur"] == "6"
    assert ea.clean_resume({"etat": "<script>"})["etat"] == "INDISPONIBLE"
    items = [{"id": f"P{i}", "titre": f"Post {i}", "actions": [{"code": "valider", "libelle": "Valider", "principale": True}] * 5}
             for i in range(30)]
    items[1] = {"id": "P0", "titre": "doublon"}
    items[2] = {"titre": "sans numéro"}
    todo = ea.clean_todo({"elements": items})
    assert len(todo) == 18 and [t["id"] for t in todo][:2] == ["P0", "P3"]
    assert all(len(t["actions"]) <= 3 and t["agent"] == "NAOMY" for t in todo)
    assert ea.clean_todo({"elements": [{"id": "A", "titre": "t" * 400}]})[0]["titre"] == "t" * 160


@pytest.mark.asyncio
async def test_espace_endpoint(client, db_session, site, monkeypatch):
    calls = []

    async def fake_http(method, url, headers, body):
        calls.append(url)
        if url.endswith("/resume"):
            return 200, json.dumps({"etat": "ACTIF", "chiffres": [{"libelle": "Posts publiés", "valeur": "6", "periode": "30 jours"}]}).encode()
        return 200, json.dumps({"elements": [{"id": "P1", "titre": "Post « Nouveau à la vente » : T3 Lyon 4e",
                                              "actions": [{"code": "valider", "libelle": "Valider", "principale": True}]}]}).encode()

    monkeypatch.setattr(ea, "_http", fake_http)
    agency = await _tenant(db_session)
    h = await _headers(client, agency)
    # Naomy pas encore prête : « Bientôt », aucun appel.
    r = (await client.get("/api/v1/tenants/me/espace", headers=h)).json()
    assert r["agents"][0]["code"] == "NAOMY" and r["agents"][0]["etat"] == "BIENTOT" and r["a_faire"] == [] and calls == []
    # Contrat allumé, boutique pas reliée à Naomy : « À activer », toujours aucun appel.
    monkeypatch.setattr(get_settings(), "naomy_espace_enabled", True)
    r = (await client.get("/api/v1/tenants/me/espace", headers=h)).json()
    assert r["agents"][0]["etat"] == "A_ACTIVER" and calls == []
    # Reliée : résumé et actions du jour de Naomy.
    await _connect(db_session, agency)
    r = (await client.get("/api/v1/tenants/me/espace", headers=h)).json()
    assert r["agents"][0]["etat"] == "ACTIF" and r["agents"][0]["chiffres"][0]["valeur"] == "6"
    assert r["a_faire"][0]["id"] == "P1" and r["a_faire"][0]["actions"][0]["libelle"] == "Valider"
    assert sorted(u.rsplit("/", 1)[1] for u in calls) == ["a-faire", "resume"]

    # Naomy ne connaît plus la liaison : à réactiver ; autre refus : indisponible.
    async def unlinked(method, url, headers, body):
        return 409, b'{"erreur":"non_relie","message":"Boutique non reliee"}'
    monkeypatch.setattr(ea, "_http", unlinked)
    assert (await client.get("/api/v1/tenants/me/espace", headers=h)).json()["agents"][0]["etat"] == "A_ACTIVER"

    async def forbidden(method, url, headers, body):
        return 403, b'{"etat":"ACTIF","erreur":"signature"}'
    monkeypatch.setattr(ea, "_http", forbidden)
    assert (await client.get("/api/v1/tenants/me/espace", headers=h)).json()["agents"][0]["etat"] == "INDISPONIBLE"
    # Naomy en panne : la carte le dit, l'espace répond quand même.
    async def down(*a):
        raise OSError("connexion refusée")
    monkeypatch.setattr(ea, "_http", down)
    r = await client.get("/api/v1/tenants/me/espace", headers=h)
    assert r.status_code == 200 and r.json()["agents"][0]["etat"] == "INDISPONIBLE" and r.json()["a_faire"] == []
    # Hors espace Immo100 (autre pays, autre secteur) : rien.
    other = await _tenant(db_session, country="CI")
    r = (await client.get("/api/v1/tenants/me/espace", headers=await _headers(client, other))).json()
    assert r == {"agents": [], "a_faire": []}


def test_dashboard_markup():
    assert 'const IMMO_NAV_ORDER = ["overview", "immo100", "immokit", "leads", "conversations", "pige", "telephone", "communication",' in HTML
    assert '<section id="tab-communication" class="hidden">' in HTML and 'if (name === "communication") loadCommunication();' in HTML
    assert 'comBtn.dataset.tab = "communication"' in HTML
    home = HTML[HTML.index("async function loadImmoHome()"):HTML.index("// Lot 60 — page Rapports")]
    assert home.index("${renderImmoTodo(today, esp)}") < home.index('<div class="immo-kpis">')
    assert home.index('<span class="immo-team-title">Votre équipe</span>') < home.index('id="immo-bob-box"') < home.index("${renderImmoAgents(esp)}")
    assert "D'autres agents bientôt" in home
    fn = HTML[HTML.index("async function loadCommunication()"):HTML.index("async function loadImmoHome()")]
    assert "Ce que Naomy ne fait jamais" in fn and "Bientôt disponible" in fn
    # Le navigateur ne connaît jamais les routes des agents : tout passe par Bob.
    assert "/naomy/api/espace" not in HTML and '"/api/v1/tenants/me/espace"' in HTML
    assert 'onclick="immoTodoGo(${i})"' in HTML
