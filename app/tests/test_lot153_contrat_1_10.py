"""
Lot 153 (23/12, validé par Thérèse) — contrat Bob ↔ Naomy 1.10 : événement « a_faire.change » reçu de Naomy (signature
« espace-v1 », e-mail à l'agence au plus une fois par jour), statut des biens immobiliers (bien.statut_modifie), lieu de
l'agence dans /boutique, flux du journal filtré par ville et quartier, abonnement Immo100 (bêta : Naomy incluse).
"""
import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.immo100 import DirectoryAgency
from app.models.naomy import NaomyConnection, NaomyEvent
from app.models.product import Product
from app.models.tenant import Tenant, TenantPlan
from app.models.user import Role, User
from app.services import espace_agents as ea, immo100_journal as journal, naomy_bridge, shared_billing

ROOT = Path(__file__).resolve().parents[1]
SECRET = "secret-de-plateforme-de-test"
NOW = datetime.now(timezone.utc)
TARGET = "/bob/api/v1/naomy/espace/evenement"


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")
    monkeypatch.setattr(get_settings(), "public_base_url", "https://agenc-ai.com/bob")
    monkeypatch.setattr(get_settings(), "naomy_platform_secret", SECRET)


class FakeRedis:
    def __init__(self):
        self.data = {}

    def set(self, key, value, ex=None, nx=False):
        if nx and key in self.data:
            return None
        self.data[key] = str(value)
        return True

    def get(self, key):
        return self.data.get(key)


async def _agency(db, country="FR", connected=True):
    mail = f"a{uuid.uuid4().hex[:8]}@agence.fr"
    t = Tenant(name="Lumière Immobilier", country=country, currency="EUR", email=mail, plan=TenantPlan.FREE,
               business_type="REAL_ESTATE", business_type_chosen_at=NOW)
    db.add(t)
    await db.flush()
    db.add(User(tenant_id=t.id, email=f"claire.{mail}", hashed_password=hash_password("motdepasse-123"),
                full_name="Claire Martin", role=Role.OWNER))
    siret = str(uuid.uuid4().int)[:14]
    db.add(DirectoryAgency(siret=siret, siren=siret[:9], slug=f"lumiere-{siret}", name="Lumière Immobilier", city="lyon",
                           zone="lyon-4e", postal_code="69004", seen_at=NOW, opt_out_token=uuid.uuid4().hex, tenant_id=t.id,
                           verified_at=NOW, contact_status="VALIDATED", contact_email=mail))
    if connected:
        db.add(NaomyConnection(tenant_id=t.id, status="ACTIVE", naomy_account="nao-1", confirmation_number="+33612345678",
                               events_url="https://agenc-ai.com/naomy/api/bob/evenements",
                               api_key_hash=uuid.uuid4().hex + uuid.uuid4().hex[:32], events_secret="s" * 32))
    await db.commit()
    return t


def _signed(tenant_id, body: dict, stamp: int | None = None, target: str = TARGET, secret: str = SECRET) -> tuple[dict, bytes]:
    raw = json.dumps(body).encode()
    ts = str(stamp or int(datetime.now(timezone.utc).timestamp()))
    headers = {"X-Espace-Version": "1", "X-Espace-Horodatage": ts, "X-Bob-Boutique": str(tenant_id),
               "X-Bob-Utilisateur": "", "Content-Type": "application/json",
               "X-Espace-Signature": ea.signature(secret, ts, "POST", target, str(tenant_id), "", raw)}
    return headers, raw


@pytest.mark.asyncio
async def test_naomy_event_updates_the_count_and_mails_once_a_day(client, db_session, site, monkeypatch):
    redis, sent = FakeRedis(), []
    monkeypatch.setattr(ea, "_redis", lambda: redis)
    monkeypatch.setattr(ea, "_send_mail", lambda to, subject, body: sent.append((to, subject, body)) or True)
    agency = await _agency(db_session)
    headers, raw = _signed(agency.id, {"type": "a_faire.change", "nombre": 2})
    r = await client.post("/api/v1/naomy/espace/evenement", content=raw, headers=headers)
    assert r.status_code == 200 and r.json() == {"ok": True} and r.headers["x-espace-version"] == "1"
    assert ea.pending_count(agency.id) == 2
    assert {to for to, _s, _b in sent} == {agency.email, f"claire.{agency.email}"}
    subject, body = sent[0][1], sent[0][2]
    assert subject == "2 posts de Naomy attendent votre validation"
    assert "https://immo100.fr/espace/dashboard/?tab=communication" in body and "Rien n'est publié sans votre accord" in body
    # Deuxième événement le même jour : le nombre change, pas de nouvel e-mail.
    headers, raw = _signed(agency.id, {"type": "a_faire.change", "nombre": 3})
    assert (await client.post("/api/v1/naomy/espace/evenement", content=raw, headers=headers)).status_code == 200
    assert ea.pending_count(agency.id) == 3 and len(sent) == 2
    # Plus rien à valider : pas d'e-mail.
    redis.data = {}
    headers, raw = _signed(agency.id, {"type": "a_faire.change", "nombre": 0})
    assert (await client.post("/api/v1/naomy/espace/evenement", content=raw, headers=headers)).status_code == 200
    assert ea.pending_count(agency.id) == 0 and len(sent) == 2
    # Un seul post : singulier.
    assert ea.mail_text(agency, 1)[0] == "1 post de Naomy attend votre validation"


@pytest.mark.asyncio
async def test_naomy_event_refusals(client, db_session, site, monkeypatch):
    monkeypatch.setattr(ea, "_redis", FakeRedis)
    agency = await _agency(db_session)
    url = "/api/v1/naomy/espace/evenement"

    async def post(headers, raw):
        r = await client.post(url, content=raw, headers=headers)
        return r.status_code, r.json().get("erreur")

    good = {"type": "a_faire.change", "nombre": 1}
    # Signature fausse, expirée, signée pour un autre chemin ou rejouée pour une autre boutique.
    assert await post(*_signed(agency.id, good, secret="autre")) == (401, "signature")
    assert await post(*_signed(agency.id, good, stamp=int(NOW.timestamp()) - 400)) == (401, "signature")
    assert await post(*_signed(agency.id, good, target="/api/v1/naomy/espace/evenement")) == (401, "signature")
    headers, raw = _signed(agency.id, good)
    other = await _agency(db_session)
    assert await post(dict(headers, **{"X-Bob-Boutique": str(other.id)}), raw) == (401, "signature")
    # Version, type, nombre.
    assert await post(dict(headers, **{"X-Espace-Version": "2"}), raw) == (400, "version")
    assert await post(*_signed(agency.id, {"type": "autre", "nombre": 1})) == (400, "requete_invalide")
    assert await post(*_signed(agency.id, {"type": "a_faire.change", "nombre": -1})) == (400, "requete_invalide")
    assert await post(*_signed(agency.id, {"type": "a_faire.change", "nombre": "x"})) == (400, "requete_invalide")
    # Boutique inconnue, hors Immo100, non reliée à Naomy.
    assert await post(*_signed(uuid.uuid4(), good)) == (404, "boutique_inconnue")
    abroad = await _agency(db_session, country="CI")
    assert await post(*_signed(abroad.id, good)) == (404, "boutique_inconnue")
    alone = await _agency(db_session, connected=False)
    assert await post(*_signed(alone.id, good)) == (409, "non_relie")


@pytest.mark.asyncio
async def test_event_accepted_without_redis(client, db_session, site, monkeypatch):
    def broken():
        raise OSError("redis absent")
    monkeypatch.setattr(ea, "_redis", broken)
    agency = await _agency(db_session)
    r = await client.post("/api/v1/naomy/espace/evenement", content=_signed(agency.id, {"type": "a_faire.change", "nombre": 4})[1],
                          headers=_signed(agency.id, {"type": "a_faire.change", "nombre": 4})[0])
    assert r.status_code == 200 and ea.pending_count(agency.id) is None


@pytest.mark.asyncio
async def test_estate_status_events(db_session, site):
    agency = await _agency(db_session)
    p = Product(tenant_id=agency.id, sku="M1", name="T3 Croix-Rousse", price=Decimal(320000), currency="EUR",
                stock_quantity=1, bob_category="APPARTEMENT", sheet={"transaction": "Vente", "status": "Disponible"},
                image_url="https://example.org/t3.jpg", active=True)
    db_session.add(p)
    await db_session.commit()

    async def statuses():
        rows = (await db_session.execute(select(NaomyEvent).where(NaomyEvent.tenant_id == agency.id,
                                                                  NaomyEvent.type == "bien.statut_modifie"))).scalars().all()
        return [(e.data["ancien"], e.data["nouveau"]) for e in sorted(rows, key=lambda e: e.created_at)]

    p.sheet = {**p.sheet, "status": "Sous compromis"}
    await db_session.commit()
    p.sheet = {**p.sheet, "status": "Vendu"}
    await db_session.commit()
    p.sheet = {**p.sheet, "highlights": "Balcon"}  # même statut : rien
    await db_session.commit()
    # Lot 154 (contrat 1.11) : la création d'un bien disponible envoie aussi ancien = null.
    assert await statuses() == [(None, "DISPONIBLE"), ("DISPONIBLE", "SOUS_COMPROMIS"), ("SOUS_COMPROMIS", "VENDU")]
    # Sans statut choisi, le stock décide (0 = vendu ou loué).
    rent = Product(tenant_id=agency.id, sku="L1", name="T2 à louer", price=Decimal(900), currency="EUR", stock_quantity=1,
                   bob_category="APPARTEMENT", sheet={"transaction": "Location"}, active=True)
    db_session.add(rent)
    await db_session.commit()
    rent.stock_quantity = 0
    await db_session.commit()
    assert (await statuses())[-1] == ("DISPONIBLE", "LOUE")
    # Un produit d'un autre secteur n'envoie jamais cet événement.
    shoe = Product(tenant_id=agency.id, sku="S1", name="Chaussure", price=Decimal(10), currency="EUR", stock_quantity=1,
                   bob_category="FASHION", sheet={"status": "Disponible"}, active=True)
    db_session.add(shoe)
    await db_session.commit()
    shoe.sheet = {"status": "Vendu"}
    await db_session.commit()
    assert len(await statuses()) == 5


@pytest.mark.asyncio
async def test_shop_and_subscription_views(db_session, site):
    agency = await _agency(db_session)
    shop = await naomy_bridge.shop_view(db_session, agency)
    assert shop["immo100"]["ville"] == "lyon" and shop["immo100"]["zone"] == "lyon-4e"
    assert shop["immo100"]["zone_libelle"] == "Lyon 4e" and shop["immo100"]["ville_libelle"] == "Lyon"
    assert shop["immo100"]["verifiee"] is True and shop["immo100"]["fiche"].startswith("https://immo100.fr/agence/")
    sub = await shared_billing.view(db_session, agency)
    assert sub["immo100"] == {"offre": "BETA", "naomy_incluse": True, "statut": "actif", "paye_jusqu_au": None, "grace_jours": 3}
    abroad = await _agency(db_session, country="CI")
    assert (await naomy_bridge.shop_view(db_session, abroad))["immo100"] is None
    assert (await shared_billing.view(db_session, abroad))["immo100"] is None


def test_journal_feed_for_an_agency():
    a = lambda slug, city, zone: SimpleNamespace(slug=slug, city=city, zone=zone)  # noqa: E731
    arts = [a("prix-lyon", "lyon", None), a("guide", None, None), a("rennes", "rennes", "rennes-35000"),
            a("croix-rousse", "lyon", "lyon-4e"), a("lyon-6e", "lyon", "lyon-6e")]
    assert [x.slug for x in journal.for_place(arts, None, None)] == [x.slug for x in arts]
    assert [x.slug for x in journal.for_place(arts, "lyon", "lyon-4e")] == ["croix-rousse", "prix-lyon", "guide", "lyon-6e"]
    assert [x.slug for x in journal.for_place(arts, None, "lyon-4e")][0] == "croix-rousse"  # la ville se déduit du quartier
    assert "rennes" not in [x.slug for x in journal.for_place(arts, "Lyon", None)]


def test_contract_1_10_is_published():
    doc = (ROOT.parent / "docs" / "naomy" / "bob-naomy-openapi-v1.10.yaml").read_text(encoding="utf-8")
    for marker in ("version: 1.10.0", "espace-v1", "X-Espace-Signature", "/api/v1/naomy/espace/evenement",
                   "a_faire.change", "bien.statut_modifie", "naomy_incluse", "ville_libelle", "zone_libelle",
                   "non_relie", "EN_PREPARATION", "X-Bob-Utilisateur"):
        assert marker in doc, marker


def test_dashboard_handles_the_meta_return():
    html = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
    assert 'q.get("rubrique") !== "communication"' in html and 'pendingTab = "communication";' in html
    assert 'q.delete("rubrique"); q.delete("meta");' in html and "history.replaceState" in html
    fn = html[html.index("async function loadCommunication()"):html.index("async function loadImmoHome()")]
    assert "if (metaReturn) {" in fn and "metaReturn = null;" in fn
