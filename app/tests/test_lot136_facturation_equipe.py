"""
Lot 136 (11/12, décisions de Thérèse, contrat Bob↔Naomy 1.8) — facturation commune avec Naomy :
- 3 jours de grâce (lot 51 : 1) ;
- un seul payeur : BOB ou NAOMY ; quand Naomy encaisse, Bob n'envoie aucun rappel d'échéance ;
- Indépendant (Bob seul, Équipe) = 250 conversations ; au-delà, seuls les NOUVEAUX clients du mois attendent ;
  reprise le 1er du mois ou tout de suite avec une recharge de 100 conversations (fin du mois) ;
- GET /abonnement, PUT /abonnement/naomy (idempotent par reference_paiement), événement abonnement.modifie ;
- case des conditions générales à l'inscription (version + date), article 6 des CGU.
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models.billing_payment import BillingPayment
from app.models.conversation import Conversation
from app.models.customer import Customer
from app.models.naomy import NaomyEvent
from app.models.preregistration import PlatformSettings
from app.models.tenant import Tenant, TenantPlan
from app.services import bob_pause, cgu, plan_quota, shared_billing
from app.tests.test_lot89_connecteur_naomy import _linked, _signed, conforms, naomy_env  # noqa: F401

PUT = "/api/v1/naomy/abonnement/naomy"
GET = "/api/v1/naomy/abonnement"


def _today() -> date:
    return datetime.now(timezone.utc).date()


async def _quota(db, value):
    row = await db.get(PlatformSettings, 1)
    if row is None:
        row = PlatformSettings(id=1)
        db.add(row)
    row.plan_quotas = {"INDEPENDANT": value}
    await db.commit()


async def _conversations(db, tenant, count, created_at=None):
    convs = []
    for i in range(count):
        customer = Customer(tenant_id=tenant.id, whatsapp_number=f"2250{uuid.uuid4().int % 10**9:09d}")
        db.add(customer)
        await db.flush()
        conv = Conversation(tenant_id=tenant.id, customer_id=customer.id)
        if created_at is not None:
            conv.created_at = created_at
        else:
            conv.created_at = datetime.now(timezone.utc) - timedelta(seconds=count - i)
        db.add(conv)
        await db.flush()
        convs.append(conv)
    await db.commit()
    return convs


async def _indep(db, **fields):
    tenant = Tenant(name="Maquis Awa", country="CI", currency="XOF", email=f"{uuid.uuid4().hex[:6]}@l136.ci",
                    plan=TenantPlan.INDEPENDANT, **fields)
    db.add(tenant)
    await db.commit()
    return tenant


# --- Grâce de 3 jours et payeur -------------------------------------------------------------------------------------

def test_three_grace_days_then_pause():
    end = date(2026, 12, 10)
    tenant = Tenant(name="A", country="CI", active=True, paid_until=end)
    at = lambda d: datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc)  # noqa: E731
    assert [bob_pause.billing_stage(tenant, at(end + timedelta(days=n))) for n in (1, 2, 3, 4)] == [
        "GRACE", "GRACE", "GRACE", "PAUSED"]
    assert bob_pause.GRACE_DAYS == 3 and bob_pause.pause_starts_on(end) == date(2026, 12, 14)
    subject, body = bob_pause.billing_email(Tenant(name="Maquis", paid_until=end), bob_pause.GRACE)
    assert subject == "Dernier rappel : Bob se met en pause le 14 décembre 2026"
    assert "jusqu'au 13 décembre 2026" in body


@pytest.mark.asyncio
async def test_no_billing_email_when_naomy_pays(db_session):
    from app.workers.billing import check_billing

    end = date(2026, 12, 20)
    bob = await _indep(db_session, paid_until=end)
    naomy = await _indep(db_session, paid_until=end, billing_payer="NAOMY")
    sent = []
    result = await check_billing(db_session, datetime(2026, 12, 21, 12, tzinfo=timezone.utc),
                                 lambda **m: sent.append(m["to"]) or True)
    assert [name for name, _ in result] == ["Maquis Awa"] and sent == [bob.email]
    assert bob_pause.notice_due(naomy, datetime(2026, 12, 21, 12, tzinfo=timezone.utc)) is None
    # La pause, elle, vaut pour les deux : Naomy envoie la date, Bob l'applique.
    assert bob_pause.is_paused(naomy, datetime(2026, 12, 25, 12, tzinfo=timezone.utc))


# --- 250 conversations, nouveaux clients seulement, recharges -----------------------------------------------------

def test_independant_quota_and_recharge_constants():
    assert plan_quota.DEFAULT_QUOTAS["INDEPENDANT"] == 250
    assert plan_quota.RECHARGE_SIZE == 100 and plan_quota.RECHARGE_PRICE_FCFA == 5000
    assert plan_quota.PAUSE_PLANS == {"INDEPENDANT"}


@pytest.mark.asyncio
async def test_only_new_customers_wait_beyond_the_cap(db_session):
    await _quota(db_session, 3)
    tenant = await _indep(db_session)
    old = (await _conversations(db_session, tenant, 1, created_at=datetime.now(timezone.utc) - timedelta(days=40)))[0]
    month = await _conversations(db_session, tenant, 4)  # 4 > 3 : la 4e du mois attend
    u = await plan_quota.usage(db_session, tenant)
    assert (u["used"], u["limit"], u["mode"], u["paused"]) == (4, 3, "PAUSE", True)
    assert [await plan_quota.paused(db_session, tenant, c) for c in month] == [False, False, False, True]
    assert await plan_quota.paused(db_session, tenant, old) is False  # client du mois dernier : servi
    assert await plan_quota.paused(db_session, tenant) is True

    plan_quota.add_recharge(tenant)  # recharge : +100 jusqu'à la fin du mois, tout le monde reprend
    await db_session.commit()
    u = await plan_quota.usage(db_session, tenant)
    assert (u["limit"], u["extra"], u["paused"]) == (103, 100, False)
    assert await plan_quota.paused(db_session, tenant, month[-1]) is False


def test_recharge_only_counts_for_its_month():
    tenant = Tenant(name="A", quota_extra=0)
    dec = datetime(2026, 12, 11, tzinfo=timezone.utc)
    assert plan_quota.add_recharge(tenant, now=dec) == 100 and plan_quota.add_recharge(tenant, now=dec) == 200
    assert tenant.quota_extra_month == "2026-12" and plan_quota.extra_this_month(tenant, dec) == 200
    assert plan_quota.extra_this_month(tenant, datetime(2027, 1, 1, tzinfo=timezone.utc)) == 0  # jamais reportée
    assert plan_quota.add_recharge(tenant, now=datetime(2027, 1, 3, tzinfo=timezone.utc)) == 100


@pytest.mark.asyncio
async def test_starter_keeps_the_general_mode(db_session):
    row = await db_session.get(PlatformSettings, 1) or PlatformSettings(id=1)
    row.plan_quotas, row.quota_mode = {"STARTER": 2}, "WARN"
    db_session.add(row)
    await db_session.commit()
    tenant = await _indep(db_session)
    tenant.plan = TenantPlan.STARTER
    await db_session.commit()
    await _conversations(db_session, tenant, 3)
    u = await plan_quota.usage(db_session, tenant)
    assert (u["mode"], u["paused"], u["recharge"]) == ("WARN", False, None)


@pytest.mark.asyncio
async def test_alert_email_offers_the_recharge(db_session):
    await _quota(db_session, 2)
    tenant = await _indep(db_session)
    await _conversations(db_session, tenant, 3)
    u = await plan_quota.usage(db_session, tenant)
    _, body = plan_quota.alert_email(tenant, u)
    assert "nouveaux clients reçoivent un message d'attente" in body and "100 conversations (5 000 FCFA HT)" in body


def test_webhook_passes_the_conversation():
    source = Path("app/api/webhooks/whatsapp.py").read_text(encoding="utf-8")
    assert "await plan_quota.paused(db, tenant, conversation)" in source


# --- Super Admin : payeur et recharge -----------------------------------------------------------------------------

async def _admin(client):
    r = await client.post("/api/v1/superadmin/bootstrap", json={"email": "a@bob.internal", "password": "supersecret123", "full_name": "A"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.mark.asyncio
async def test_superadmin_payer_and_recharge(client, db_session):
    await _quota(db_session, 1)
    tenant = await _indep(db_session)
    await _conversations(db_session, tenant, 2)
    headers = await _admin(client)
    r = await client.put(f"/api/v1/superadmin/tenants/{tenant.id}/billing-payer", headers=headers, json={"billing_payer": "NAOMY"})
    assert r.status_code == 200 and r.json()["billing_payer"] == "NAOMY"
    assert (await client.put(f"/api/v1/superadmin/tenants/{tenant.id}/billing-payer", headers=headers,
                             json={"billing_payer": "MOI"})).status_code == 422
    r = await client.post(f"/api/v1/superadmin/tenants/{tenant.id}/recharge", headers=headers)
    assert r.status_code == 200 and r.json()["usage"]["limit"] == 101 and r.json()["usage"]["paused"] is False
    payment = (await db_session.execute(select(BillingPayment).where(BillingPayment.tenant_id == tenant.id))).scalar_one()
    assert (payment.source, payment.kind, payment.conversations, payment.amount_fcfa) == ("ADMIN", "RECHARGE", 100, 5000)
    history = (await client.get(f"/api/v1/superadmin/tenants/{tenant.id}/history", headers=headers)).json()
    whats = [h["what"] for h in history["items"]]
    assert "Recharge de conversations ajoutée : 0 conversations en plus → 100 conversations en plus ce mois-ci" in whats
    assert "Payeur de l'abonnement changé : BOB → NAOMY" in whats


# --- Contrat 1.8 ---------------------------------------------------------------------------------------------------

def _pay(**extra):
    body = {"compte_naomy": "nao_1", "paye_jusqu_au": (_today() + timedelta(days=30)).isoformat(),
            "formule": "EQUIPE", "reference_paiement": "NAO-2026-12-0001", "montant_fcfa": 15000}
    body.update(extra)
    return {k: v for k, v in body.items() if v is not None}


@pytest.mark.asyncio
async def test_get_subscription_conforms(client, db_session, naomy_env):
    tenant, _, headers, _ = await _linked(client, db_session, plan=TenantPlan.INDEPENDANT)
    tenant.paid_until = _today() + timedelta(days=6)
    tenant.trial_until = tenant.paid_until
    await db_session.commit()
    r = await client.get(GET, headers=headers)
    assert r.status_code == 200, r.text
    d = r.json()
    conforms(d, "Abonnement")
    assert (d["payeur"], d["formule"], d["statut"], d["grace_jours"], d["prix_mensuel_fcfa"]) == (
        "BOB", "INDEPENDANT", "actif", 3, 15000)
    assert d["essai_jusqu_au"] == tenant.paid_until.isoformat()
    assert d["conversations"]["limite"] == 250 and d["conversations"]["recharge"] == {"conversations": 100, "prix_fcfa": 5000}
    assert (await client.get(GET)).status_code == 401


@pytest.mark.asyncio
async def test_naomy_payment_is_idempotent(client, db_session, naomy_env):
    tenant, _, headers, _ = await _linked(client, db_session, plan=TenantPlan.INDEPENDANT)
    tenant.plan = TenantPlan.FREE  # repassée en Gratuite : le paiement Équipe la remet en Indépendant
    await db_session.commit()
    raw, h = _signed(_pay())
    r = await client.put(PUT, content=raw, headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    conforms(d, "Abonnement")
    assert (d["payeur"], d["formule"], d["deja_enregistre"], d["essai_jusqu_au"]) == ("NAOMY", "EQUIPE", False, None)
    await db_session.refresh(tenant)
    assert tenant.billing_payer == "NAOMY" and tenant.plan == TenantPlan.INDEPENDANT
    assert tenant.paid_until == _today() + timedelta(days=30)

    raw, h = _signed(_pay(paye_jusqu_au=(_today() + timedelta(days=90)).isoformat()))  # même référence
    r = await client.put(PUT, content=raw, headers=h)
    assert r.status_code == 200 and r.json()["deja_enregistre"] is True
    await db_session.refresh(tenant)
    assert tenant.paid_until == _today() + timedelta(days=30)  # rien n'a changé
    count = (await db_session.execute(select(func.count(BillingPayment.id)))).scalar_one()
    assert count == 1
    # Pas d'écho vers Naomy : seul le changement de formule (FREE → INDEPENDANT) part.
    kinds = [e.type for e in (await db_session.execute(select(NaomyEvent).where(NaomyEvent.tenant_id == tenant.id))).scalars()]
    assert "abonnement.modifie" not in kinds and "boutique.formule_changee" in kinds
    assert (await client.get(GET, headers=headers)).json()["payeur"] == "NAOMY"


@pytest.mark.asyncio
async def test_naomy_recharge(client, db_session, naomy_env):
    await _quota(db_session, 1)
    tenant, _, _, _ = await _linked(client, db_session, plan=TenantPlan.INDEPENDANT)
    await _conversations(db_session, tenant, 2)
    raw, h = _signed({"compte_naomy": "nao_1", "objet": "recharge", "reference_paiement": "NAO-R-1", "montant_fcfa": 5000})
    r = await client.put(PUT, content=raw, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["conversations"]["limite"] == 101 and r.json()["conversations"]["nouveaux_clients_en_attente"] is False
    raw, h = _signed({"compte_naomy": "nao_1", "objet": "recharge", "reference_paiement": "NAO-R-1"})
    assert (await client.put(PUT, content=raw, headers=h)).json()["conversations"]["limite"] == 101  # idempotent


@pytest.mark.asyncio
@pytest.mark.parametrize("body, status, code", [
    ({"formule": "BASE"}, 400, "requete_invalide"),
    ({"paye_jusqu_au": "demain"}, 400, "requete_invalide"),
    ({"paye_jusqu_au": "2030-01-01"}, 400, "requete_invalide"),
    ({"reference_paiement": "x"}, 400, "requete_invalide"),
    ({"montant_fcfa": -5}, 400, "requete_invalide"),
    ({"objet": "remboursement"}, 400, "requete_invalide"),
    ({"objet": "recharge", "conversations": 150}, 400, "requete_invalide"),
    ({"compte_naomy": "nao_inconnu"}, 404, "compte_inconnu"),
])
async def test_naomy_payment_refusals(client, db_session, naomy_env, body, status, code):
    await _linked(client, db_session, plan=TenantPlan.INDEPENDANT)
    raw, h = _signed(_pay(**body))
    r = await client.put(PUT, content=raw, headers=h)
    assert (r.status_code, r.json()["erreur"]) == (status, code), r.text


@pytest.mark.asyncio
async def test_naomy_payment_needs_signature_and_equipe_plans(client, db_session, naomy_env):
    tenant, _, _, _ = await _linked(client, db_session, plan=TenantPlan.PRO)
    raw, h = _signed(_pay(), secret="faux")
    assert (await client.put(PUT, content=raw, headers=h)).json()["erreur"] == "signature_invalide"
    raw, h = _signed(_pay())
    r = await client.put(PUT, content=raw, headers=h)
    assert (r.status_code, r.json()["erreur"]) == (409, "formule_hors_offre")
    tenant.plan = TenantPlan.INDEPENDANT
    await db_session.commit()
    assert (await client.put(PUT, content=raw, headers=h)).status_code == 200
    other, _, _, _ = await _linked(client, db_session, plan=TenantPlan.INDEPENDANT)  # relie nao_1 à une autre boutique
    raw, h = _signed(_pay())
    r = await client.put(PUT, content=raw, headers=h)
    assert (r.status_code, r.json()["erreur"]) == (409, "reference_deja_utilisee")


@pytest.mark.asyncio
async def test_subscription_event_on_admin_changes(client, db_session, naomy_env):
    tenant, _, _, _ = await _linked(client, db_session, plan=TenantPlan.INDEPENDANT)
    headers = await _admin(client)
    new_date = (_today() + timedelta(days=31)).isoformat()
    assert (await client.put(f"/api/v1/superadmin/tenants/{tenant.id}/paid-until", headers=headers,
                             json={"paid_until": new_date})).status_code == 200
    events = (await db_session.execute(select(NaomyEvent).where(NaomyEvent.tenant_id == tenant.id,
                                                                NaomyEvent.type == "abonnement.modifie"))).scalars().all()
    assert len(events) == 1
    data = events[0].data
    conforms(data, "DonneesAbonnementModifie")
    assert data == {"changements": ["paye_jusqu_au"], "payeur": "BOB", "paye_jusqu_au": new_date, "statut": "actif"}
    await client.put(f"/api/v1/superadmin/tenants/{tenant.id}/active", headers=headers, json={"active": False})
    events = (await db_session.execute(select(NaomyEvent).where(NaomyEvent.tenant_id == tenant.id,
                                                                NaomyEvent.type == "abonnement.modifie"))).scalars().all()
    assert len(events) == 2 and {e.data["statut"] for e in events} == {"actif", "pause"}
    # Rien ne change : pas d'événement.
    await client.put(f"/api/v1/superadmin/tenants/{tenant.id}/paid-until", headers=headers, json={"paid_until": new_date})
    assert (await db_session.execute(select(func.count(NaomyEvent.id)).where(
        NaomyEvent.tenant_id == tenant.id, NaomyEvent.type == "abonnement.modifie"))).scalar_one() == 2


def test_trial_shows_only_until_a_payment_replaces_it():
    end = _today() + timedelta(days=5)
    tenant = Tenant(name="A", country="CI", paid_until=end, trial_until=end)
    assert shared_billing.trial_until(tenant) == end
    tenant.paid_until = end + timedelta(days=30)
    assert shared_billing.trial_until(tenant) is None


# --- Conditions générales -----------------------------------------------------------------------------------------

def test_terms_article_6():
    page = Path("app/static/legal/cgu.html").read_text(encoding="utf-8")
    assert "Version du 11 décembre 2026 (2e mise à jour)" in page and cgu.CGU_VERSION == "2026-12-11-2"
    for text in ("15 000 FCFA HT, payés à AgenC'AI", "10 000 FCFA HT, encaissés par AgenC'AI ou son représentant local, via Naomy", "l'agent ajouté à 50 %",
                 "3 jours de grâce", "Un mois commencé est dû et n'est pas remboursé", "durée réelle de la période",
                 "250 conversations par mois", "100 conversations (5 000 FCFA HT)", "Un abonnement a un seul payeur",
                 "Un essai gratuit de 7 jours",
                 # Lot 136 b : textes de Naomy validés par Thérèse le 11/12.
                 "7 jours ou de 7 posts publiés", "Le paiement se fait par Mobile Money", "(XOF)", "(XAF)",
                 "la pause empêche la création de nouveaux posts", "jusqu'au 31 janvier 2027 inclus",
                 "N10. Formules, quotas et options", "Pack Reels : 15 Reels pour 5 000 FCFA HT",
                 "par SMS seulement avec l'accord du client"):
        assert text in page, text
    for name in ("app/static/dashboard/index.html", "app/static/instant-demo/index.html"):
        assert f'data-version="{cgu.CGU_VERSION}"' in Path(name).read_text(encoding="utf-8"), name


@pytest.mark.asyncio
async def test_signup_requires_and_records_the_terms(client, db_session, email_code):
    email = f"c{uuid.uuid4().hex[:6]}@l136.ci"
    base = {"company_name": "Maquis", "country": "CI", "currency": "XOF", "owner_email": email,
            "owner_full_name": "Awa", "owner_password": "supersecret123"}
    for version in (None, "2026-11-22", "2026-12-11"):
        r = await client.post("/api/v1/auth/register-tenant", json={**base, "verification_code": await email_code(email),
                                                                    "cgu_version": version})
        assert r.status_code == 422 and r.json()["detail"] == cgu.MISSING
    r = await client.post("/api/v1/auth/register-tenant", json={**base, "verification_code": await email_code(email),
                                                                "cgu_version": cgu.CGU_VERSION})
    assert r.status_code == 201, r.text
    tenant = await db_session.get(Tenant, uuid.UUID(r.json()["tenant_id"]))
    assert tenant.cgu_version == cgu.CGU_VERSION and tenant.cgu_accepted_at is not None


@pytest.mark.asyncio
async def test_naomy_account_records_its_terms_version(client, db_session, naomy_env):
    from app.tests.test_lot118_equipe_naomy import _create

    r = await _create(client, cgu_version="naomy-2026-12")
    assert r.status_code == 201, r.text
    tenant = await db_session.get(Tenant, uuid.UUID(r.json()["boutique_id"]))
    assert tenant.cgu_version == "naomy-2026-12" and tenant.trial_until == tenant.paid_until


def test_subscription_event_ignores_a_value_set_again():
    """Une valeur réécrite à l'identique (historique « ancien == nouveau ») ne fait jamais partir d'événement."""
    from types import SimpleNamespace

    class History:
        def __init__(self, old, new):
            self.deleted, self.added = [old], [new]

        def has_changes(self):
            return True

    day = date(2027, 1, 10)
    state = SimpleNamespace(attrs={"paid_until": SimpleNamespace(history=History(day, day)),
                                   "active": SimpleNamespace(history=History(True, True)),
                                   "billing_payer": SimpleNamespace(history=History("BOB", "BOB"))})
    added = []
    session = SimpleNamespace(add=added.append)
    tenant = Tenant(id=uuid.uuid4(), name="A", country="CI", active=True, paid_until=day, plan=TenantPlan.INDEPENDANT)
    shared_billing.subscription_event(session, tenant, state)
    assert added == []
    state.attrs["paid_until"].history = History(day, day + timedelta(days=30))
    shared_billing.subscription_event(session, tenant, state)
    assert len(added) == 1 and added[0].data["changements"] == ["paye_jusqu_au"]


def test_privacy_lists_subscription_and_payments():
    page = Path("app/static/legal/privacy.html").read_text(encoding="utf-8")
    assert "Dernière mise à jour : 25 décembre 2026" in page and "Last updated: December 25, 2026" in page  # lot 139 ; lot 141 ; lot 156
    assert "<strong>Abonnement et paiements</strong>" in page and "reçus : 10 ans" in page
    assert "<strong>Subscription and payments</strong>" in page and "receipts: 10 years" in page
    assert "état de l'abonnement partagé avec Bob (payeur, date payée, paiements de la formule Équipe)" in page
    assert "subscription status shared with Bob (payer, paid date, payments for the Team plan)" in page


def test_privacy_lists_google_drive_and_scheduled_posts():
    """Lot 136 c — textes de Naomy du 11/12 (dossier Google Drive en lecture seule, posts programmés)."""
    page = Path("app/static/legal/privacy.html").read_text(encoding="utf-8")
    assert "Dernière mise à jour : 25 décembre 2026" in page  # lot 139 : formations ; lot 140 : Immo100 ; lot 141 : revendications ; lot 156
    assert "Last updated: December 25, 2026" in page
    assert "<tr><td>Google (Google Drive)</td><td>Lecture seule des images et vidéos" in page
    assert "Naomy n'écrit rien dans le Drive et ne voit aucun autre fichier" in page
    assert "<tr><td>Google (Google Drive)</td><td>Read-only access" in page
    assert "Post programmé jamais publié : effacé 30 jours après la date prévue." in page
    assert "Scheduled post never published: erased 30 days after the planned date." in page
