"""
Lot 136 — facturation commune avec Naomy (décisions de Thérèse du 11/12, contrat Bob↔Naomy 1.8).

- Un seul payeur par boutique : BOB (Bob seul, Indépendant 15 000 FCFA HT, encaissé par AgenC'AI) ou NAOMY (plan
  Équipe, 15 000 FCFA HT encaissés par Naomy, qui fixe et collecte le prix). Quand Naomy encaisse, Bob n'envoie
  aucun rappel d'échéance : c'est Naomy qui rappelle.
- `GET /abonnement` (clé de la boutique) : ce que Naomy affiche — payeur, formule, échéance, essai, état, plafond.
- `PUT /abonnement/naomy` (signé par la plateforme) : Naomy a encaissé l'abonnement Équipe (ou une recharge) ;
  idempotent par `reference_paiement` — le même paiement envoyé deux fois n'est enregistré qu'une fois.
- Événement `abonnement.modifie` (Bob → Naomy) quand l'échéance, le payeur ou la suspension changent chez Bob
  (Super Admin), jamais en écho d'un paiement que Naomy vient d'envoyer.
- Grâce : 3 jours après le dernier jour payé, comme chez Naomy (bob_pause.GRACE_DAYS).
- Prorata : Bob ne calcule pas de prorata ; il prend la date « payé jusqu'au » envoyée par Naomy, calculée sur la
  durée réelle de la période (règle de Naomy, validée le 11/12).
"""
import re
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.services.naomy_bridge import NaomyError

PAYERS = ("BOB", "NAOMY")
FORMULES_NAOMY = ("EQUIPE",)
OBJETS = ("abonnement", "recharge")
REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]{2,79}$")
MAX_AHEAD_DAYS = 400  # une échéance au-delà d'un an et un mois est une erreur de saisie
PLANS_EQUIPE = {"FREE", "INDEPENDANT"}  # Starter, Pro et Sur devis restent hors de l'offre commune


class BillingError(NaomyError):
    """Erreur au format du contrat Naomy (même gestionnaire que NaomyError)."""


def plan_value(tenant) -> str:
    return str(getattr(tenant.plan, "value", tenant.plan))


def payer(tenant) -> str:
    """BOB, NAOMY, ou AUCUN (pas d'abonnement suivi : gratuit, démo, ou jamais d'échéance)."""
    value = getattr(tenant, "billing_payer", None) or "BOB"
    if value == "NAOMY":
        return "NAOMY"
    if getattr(tenant, "is_demo", False) or tenant.paid_until is None or plan_value(tenant) == "FREE":
        return "AUCUN"
    return "BOB"


def state(tenant, now: datetime | None = None) -> str:
    """actif / grace / pause (suspension, pré-inscription ou impayé) — ce que Naomy affiche."""
    from app.services import bob_pause

    if bob_pause.is_paused(tenant, now):
        return "pause"
    return "grace" if bob_pause.billing_stage(tenant, now) == bob_pause.GRACE else "actif"


def trial_until(tenant, now: datetime | None = None) -> date | None:
    """Essai de 7 jours (lot 118) : seulement tant qu'aucun paiement n'a remplacé l'échéance de l'essai."""
    from app.services.bob_pause import local_today

    end = getattr(tenant, "trial_until", None)
    if end is None or tenant.paid_until != end or end < local_today(tenant, now) - timedelta(days=30):
        return None
    return end


async def view(db, tenant, now: datetime | None = None) -> dict:
    from app.services import bob_pause, plan_quota

    who = payer(tenant)
    plan = plan_value(tenant)
    u = await plan_quota.usage(db, tenant)
    price = plan_quota.PRICES.get(plan)
    from app.services.espace_agents import immo100_subscription

    return {
        # Contrat 1.10 (lot 153) : agence de l'espace Immo100 (Bob encaisse les 3 formules) ; null ailleurs.
        "immo100": immo100_subscription(tenant),
        "payeur": who,
        "formule": "EQUIPE" if who == "NAOMY" else plan,
        "paye_jusqu_au": tenant.paid_until.isoformat() if tenant.paid_until else None,
        "essai_jusqu_au": trial.isoformat() if (trial := trial_until(tenant, now)) else None,
        "statut": state(tenant, now),
        "pause_le": bob_pause.pause_starts_on(tenant.paid_until).isoformat() if tenant.paid_until else None,
        "grace_jours": bob_pause.GRACE_DAYS,
        # Prix de Bob seul quand AgenC'AI encaisse ; dans le plan Équipe, c'est Naomy qui fixe le prix.
        "prix_mensuel_fcfa": price[0] if who == "BOB" and price else None,
        "conversations": None if not u else {
            "limite": u["limit"], "utilisees": u["used"], "recharges": u.get("extra", 0),
            "nouveaux_clients_en_attente": bool(u["paused"]),
            "recharge": ({"conversations": u["recharge"]["conversations"], "prix_fcfa": u["recharge"]["price_fcfa"]}
                         if u.get("recharge") else None),
        },
    }


def _date(value, field: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise BillingError(400, "requete_invalide", f"{field} : date AAAA-MM-JJ attendue.") from None


def validate(payload) -> dict:
    if not isinstance(payload, dict):
        raise BillingError(400, "requete_invalide", "Objet JSON attendu.")
    account = str(payload.get("compte_naomy") or "").strip()
    if not account or len(account) > 64:
        raise BillingError(400, "requete_invalide", "compte_naomy manquant.")
    reference = str(payload.get("reference_paiement") or "").strip()
    if not REFERENCE.match(reference):
        raise BillingError(400, "requete_invalide", "reference_paiement : 3 à 80 caractères (lettres, chiffres, . _ : -).")
    objet = payload.get("objet") or "abonnement"
    if objet not in OBJETS:
        raise BillingError(400, "requete_invalide", "objet : abonnement ou recharge.")
    amount = payload.get("montant_fcfa")
    if amount is not None and (isinstance(amount, bool) or not isinstance(amount, int) or amount < 0):
        raise BillingError(400, "requete_invalide", "montant_fcfa : entier positif.")
    data = {"account": account, "reference": reference, "objet": objet, "amount": amount}
    if objet == "abonnement":
        if (payload.get("formule") or "EQUIPE") not in FORMULES_NAOMY:
            raise BillingError(400, "requete_invalide", "formule : EQUIPE.")
        data["paid_until"] = _date(payload.get("paye_jusqu_au"), "paye_jusqu_au")
    else:
        count = payload.get("conversations", 100)
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0 or count % 100:
            raise BillingError(400, "requete_invalide", "conversations : multiple de 100.")
        data["conversations"] = count
    return data


async def apply_naomy_payment(db, payload, now: datetime | None = None) -> dict:
    """PUT /abonnement/naomy — renvoie la vue de l'abonnement (avec deja_enregistre si le paiement était connu)."""
    from app.models.billing_payment import BillingPayment
    from app.models.naomy import NaomyConnection
    from app.models.tenant import Tenant, TenantPlan
    from app.services import plan_quota
    from app.services.bob_pause import local_today

    now = now or datetime.now(timezone.utc)
    data = validate(payload)
    connection = (await db.execute(select(NaomyConnection).where(
        NaomyConnection.naomy_account == data["account"], NaomyConnection.status == "ACTIVE")
        .order_by(NaomyConnection.connected_at.desc()))).scalars().first()
    tenant = await db.get(Tenant, connection.tenant_id) if connection is not None else None
    if tenant is None:
        raise BillingError(404, "compte_inconnu", "Aucune boutique Bob reliée à ce compte Naomy.")
    known = (await db.execute(select(BillingPayment).where(BillingPayment.reference == data["reference"]))).scalar_one_or_none()
    if known is not None:
        if known.tenant_id != tenant.id or known.kind != ("SUBSCRIPTION" if data["objet"] == "abonnement" else "RECHARGE"):
            raise BillingError(409, "reference_deja_utilisee", "Cette référence de paiement a déjà servi pour autre chose.")
        return {**await view(db, tenant, now), "deja_enregistre": True}
    if tenant.is_demo:
        raise BillingError(409, "boutique_demo", "Une démonstration n'a pas d'abonnement.")
    tenant.__dict__["_billing_from_naomy"] = True  # pas d'écho abonnement.modifie vers Naomy
    if data["objet"] == "abonnement":
        today = local_today(tenant, now)
        if data["paid_until"] < today - timedelta(days=31) or data["paid_until"] > today + timedelta(days=MAX_AHEAD_DAYS):
            raise BillingError(400, "requete_invalide", "paye_jusqu_au hors des dates possibles.")
        if plan_value(tenant) not in PLANS_EQUIPE:
            raise BillingError(409, "formule_hors_offre", "Starter, Pro et Sur devis restent hors du plan Équipe.")
        if plan_value(tenant) == "FREE":
            tenant.plan = TenantPlan.INDEPENDANT
        tenant.billing_payer = "NAOMY"
        tenant.paid_until = data["paid_until"]
        db.add(BillingPayment(id=uuid.uuid4(), tenant_id=tenant.id, reference=data["reference"], source="NAOMY",
                              kind="SUBSCRIPTION", amount_fcfa=data["amount"], paid_until=data["paid_until"]))
    else:
        plan_quota.add_recharge(tenant, data["conversations"], now)
        db.add(BillingPayment(id=uuid.uuid4(), tenant_id=tenant.id, reference=data["reference"], source="NAOMY",
                              kind="RECHARGE", amount_fcfa=data["amount"], conversations=data["conversations"]))
    await db.commit()
    return {**await view(db, tenant, now), "deja_enregistre": False}


async def admin_recharge(db, tenant, now: datetime | None = None, conversations: int | None = None) -> int:
    """Super Admin : recharge payée en direct (Bob seul) — enregistrée comme paiement, valable jusqu'à la fin du mois."""
    from app.models.billing_payment import BillingPayment
    from app.services import plan_quota

    now = now or datetime.now(timezone.utc)
    count = conversations or plan_quota.RECHARGE_SIZE
    total = plan_quota.add_recharge(tenant, count, now)
    db.add(BillingPayment(id=uuid.uuid4(), tenant_id=tenant.id, reference=f"admin:{uuid.uuid4().hex}", source="ADMIN",
                          kind="RECHARGE", amount_fcfa=plan_quota.RECHARGE_PRICE_FCFA * count // plan_quota.RECHARGE_SIZE,
                          conversations=count))
    return total


TRACKED = ("paid_until", "active", "billing_payer")


def subscription_event(session, tenant, state_) -> None:
    """Appelé par naomy_bridge.collect_events : abonnement.modifie si l'échéance, la suspension ou le payeur changent."""
    from app.services.naomy_bridge import _change, add_event

    if tenant.__dict__.get("_billing_from_naomy"):
        return
    changed = []
    for field in TRACKED:
        change = _change(state_, field)
        if change and change[0] != change[1]:
            changed.append(field)
    if not changed:
        return
    names = {"paid_until": "paye_jusqu_au", "active": "suspension", "billing_payer": "payeur"}
    add_event(session, tenant.id, "abonnement.modifie", {
        "changements": [names[f] for f in changed],
        "payeur": payer(tenant),
        "paye_jusqu_au": tenant.paid_until.isoformat() if tenant.paid_until else None,
        "statut": state(tenant),
    })
