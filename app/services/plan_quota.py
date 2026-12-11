"""
Lot 69 — plafonds de conversations des formules payantes (tarifs du 11/10/2026).

Choix 5A : Bob ne s'arrête JAMAIS en plein mois pour un client qui paie (mode « WARN », par défaut). On prévient la
boutique à 80 % puis à 100 % de sa formule (email + bandeau sur son accueil) et le Super Admin (« À faire »), avec la
formule conseillée. Le Super Admin peut changer d'avis plus tard : mode « PAUSE » = au-delà du plafond, Bob répond le
message d'attente jusqu'au mois suivant, comme pour le plan gratuit. Les plafonds se changent dans le Super Admin.
Le plan gratuit garde sa règle (plan_limits : 100 conversations).

Lot 136 (décisions de Thérèse du 11/12, offre commune avec Naomy) : Indépendant = 250 conversations (Bob seul comme
dans le plan Équipe), et au-delà Bob se met en PAUSE pour Indépendant quel que soit le mode général — mais seulement
pour les NOUVEAUX clients : un client déjà servi ce mois-ci (commande, réservation en cours) continue d'être servi.
Reprise : le 1er du mois suivant, ou tout de suite avec une recharge de 100 conversations valable jusqu'à la fin du
mois (RECHARGE_SIZE, prix RECHARGE_PRICE_FCFA), enregistrée au Super Admin ou envoyée par Naomy (contrat 1.8).
"""
from datetime import datetime, timezone

from sqlalchemy import select

ORDER = ["INDEPENDANT", "STARTER", "PRO", "ENTERPRISE"]
LABELS = {"FREE": "Gratuit", "INDEPENDANT": "Indépendant", "STARTER": "Starter", "PRO": "Pro", "ENTERPRISE": "Entreprise"}
DEFAULT_QUOTAS = {"INDEPENDANT": 250, "STARTER": 1500, "PRO": 5000, "ENTERPRISE": None}  # None = sans limite (lot 136 : 250)
PAUSE_PLANS = {"INDEPENDANT"}  # lot 136 : pause au-delà du plafond, quel que soit le mode général
RECHARGE_SIZE = 100            # lot 136 : conversations ajoutées par une recharge, jusqu'à la fin du mois
RECHARGE_PRICE_FCFA = 5000     # prix HT proposé le 11/12 (à confirmer par Thérèse)
PRICES = {"INDEPENDANT": (15000, 23), "STARTER": (49500, 75), "PRO": (165000, 252), "ENTERPRISE": None}  # HT/mois : FCFA, €
LEVELS = (80, 100)
MODES = ("WARN", "PAUSE")


def price_label(plan: str) -> str:
    price = PRICES.get(plan)
    if not price:
        return "sur devis"
    # Espaces insécables : un prix ne se coupe jamais en fin de ligne (« 49 500 FCFA »).
    return f"{price[0]:,}\u00a0FCFA ({price[1]}\u00a0€) HT par mois".replace(",", "\u00a0")


async def settings(db) -> dict:
    from app.models.preregistration import PlatformSettings

    row = await db.get(PlatformSettings, 1)
    quotas = dict(DEFAULT_QUOTAS)
    for plan, value in ((row.plan_quotas if row else None) or {}).items():
        if plan in quotas:
            quotas[plan] = int(value) if value not in (None, "") else None
    return {"quotas": quotas, "mode": (row.quota_mode if row and row.quota_mode in MODES else "WARN")}


def suggested(plan: str, used: int, quotas: dict) -> str | None:
    """La première formule au-dessus dont le plafond couvre l'usage (Entreprise au bout)."""
    if plan not in ORDER:
        return None
    for nxt in ORDER[ORDER.index(plan) + 1:]:
        if quotas.get(nxt) is None or quotas[nxt] >= used:
            return nxt
    return None


def level_of(used: int, limit: int | None) -> int:
    if not limit:
        return 0
    pct = used * 100 / limit
    return 100 if pct >= 100 else 80 if pct >= 80 else 0


async def usage(db, tenant, conf: dict | None = None) -> dict | None:
    """Conversations du mois / plafond de la formule ; None pour le plan gratuit, une démo ou une formule sans plafond."""
    from app.services.plan_limits import count_conversations_this_month

    plan = getattr(tenant.plan, "value", tenant.plan)
    if tenant.is_demo or plan not in ORDER:
        return None
    conf = conf or await settings(db)
    base = conf["quotas"].get(plan)
    extra = extra_this_month(tenant)
    limit = base + extra if base else base
    used = await count_conversations_this_month(db, tenant.id)
    nxt = suggested(plan, used, conf["quotas"]) if limit else None
    mode = "PAUSE" if plan in PAUSE_PLANS else conf["mode"]
    return {"plan": plan, "plan_label": LABELS[plan], "limit": limit, "used": used, "base_limit": base, "extra": extra,
            "pct": round(used * 100 / limit) if limit else None, "level": level_of(used, limit),
            "mode": mode, "paused": bool(limit) and mode == "PAUSE" and used > limit,
            "recharge": {"conversations": RECHARGE_SIZE, "price_fcfa": RECHARGE_PRICE_FCFA} if plan in PAUSE_PLANS else None,
            "suggested": nxt, "suggested_label": LABELS.get(nxt) if nxt else None,
            "suggested_limit": conf["quotas"].get(nxt) if nxt else None, "suggested_price": price_label(nxt) if nxt else None}


def month_key(now: datetime | None = None) -> str:
    """Mois en cours (heure universelle, comme le compte des conversations)."""
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def extra_this_month(tenant, now: datetime | None = None) -> int:
    """Recharges du mois en cours seulement : une recharge ne se reporte jamais."""
    if getattr(tenant, "quota_extra_month", None) != month_key(now):
        return 0
    return int(getattr(tenant, "quota_extra", 0) or 0)


def add_recharge(tenant, conversations: int = RECHARGE_SIZE, now: datetime | None = None) -> int:
    """Ajoute une recharge au mois en cours ; renvoie le total des recharges du mois."""
    tenant.quota_extra = extra_this_month(tenant, now) + conversations
    tenant.quota_extra_month = month_key(now)
    return tenant.quota_extra


async def paused(db, tenant, conversation=None) -> bool:
    """
    Au-delà du plafond, en mode « PAUSE » (toujours pour Indépendant), Bob répond le message d'attente (webhook).
    Lot 136 : seulement aux NOUVEAUX clients — une conversation ouverte avant ce mois-ci, ou parmi les `limite`
    premières du mois, continue d'être servie.
    """
    u = await usage(db, tenant)
    if not (u and u["paused"]):
        return False
    if conversation is None:
        return True
    from sqlalchemy import func

    from app.models.conversation import Conversation

    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    created = conversation.created_at
    if created is None:
        return True
    created = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
    if created < start:
        return False  # client des mois précédents : jamais compté ce mois-ci
    rank = (await db.execute(select(func.count(Conversation.id)).where(
        Conversation.tenant_id == tenant.id, Conversation.created_at >= start,
        Conversation.created_at <= conversation.created_at))).scalar_one()
    return rank > u["limit"]


def alert_email(tenant, u: dict) -> tuple[str, str]:
    over = u["level"] >= 100
    head = (f"Bob a répondu à {u['used']} conversations ce mois-ci : le plafond de votre formule {u['plan_label']} "
            f"({u['limit']} conversations) est atteint." if over else
            f"Bob a déjà répondu à {u['used']} conversations ce mois-ci, sur les {u['limit']} de votre formule {u['plan_label']}.")
    if u["paused"] and u.get("recharge"):
        price = f"{u['recharge']['price_fcfa']:,}".replace(",", "\u00a0")
        keep = ("Les clients déjà servis ce mois-ci continuent d'être servis, mais les nouveaux clients reçoivent un "
                "message d'attente jusqu'au 1er du mois prochain.\n\nPour que Bob reprenne tout de suite : une recharge "
                f"de {u['recharge']['conversations']} conversations ({price}\u00a0FCFA HT), valable jusqu'à la fin du mois.")
    elif u["paused"]:
        keep = "Bob est en pause jusqu'au 1er du mois prochain : vos clients reçoivent un message d'attente."
    elif u.get("recharge"):
        keep = (f"Bob continue de répondre à tous vos clients. Au-delà de {u['limit']} conversations, les nouveaux "
                "clients recevront un message d'attente jusqu'au 1er du mois prochain (les clients déjà servis "
                "continuent), sauf recharge de conversations.")
    else:
        keep = "Bob continue de répondre à tous vos clients : rien ne s'arrête."
    advice = ""
    if u["suggested"]:
        cap = (f"jusqu'à {u['suggested_limit']:,} conversations".replace(",", "\u00a0") if u["suggested_limit"]
               else "sans limite de conversations")
        advice = (f"\n\nSi ce rythme se confirme, la formule {u['suggested_label']} ({cap}, {u['suggested_price']}) "
                  "vous conviendra mieux. Répondez simplement à cet email pour en parler.")
    subject = (f"Bob : plafond de votre formule {u['plan_label']} atteint" if over
               else f"Bob : {u['pct']} % des conversations de votre formule utilisées")
    body = f"Bonjour,\n\n{head}\n\n{keep}{advice}\n\nÀ bientôt,\nL'équipe de Bob"
    return subject, body


async def check_all(db, now: datetime | None = None, send=None) -> dict:
    """Toutes les heures : un email par seuil (80 %, puis 100 %) et par mois, jamais deux fois."""
    from app.models.tenant import Tenant
    from app.services.preregistration import is_locked

    if send is None:
        from app.services.email_service import send_email as send
    now = now or datetime.now(timezone.utc)
    month = now.strftime("%Y-%m")
    conf = await settings(db)
    report = {"checked": 0, "alerts": 0}
    tenants = (await db.execute(select(Tenant).where(Tenant.active.is_(True), Tenant.is_demo.is_(False)))).scalars().all()
    for tenant in tenants:
        if is_locked(tenant):
            continue
        u = await usage(db, tenant, conf)
        if u is None or not u["limit"]:
            continue
        report["checked"] += 1
        already = tenant.quota_alert_level if tenant.quota_alert_month == month else 0
        if u["level"] <= already:
            continue
        subject, body = alert_email(tenant, u)
        if tenant.email and send(to=tenant.email, subject=subject, body=body):
            tenant.quota_alert_month, tenant.quota_alert_level = month, u["level"]
            report["alerts"] += 1
            await db.commit()
    return report


async def tenants_over(db, threshold: int = 80) -> list[tuple]:
    """(boutique, usage) des boutiques à 80 % ou plus de leur formule ce mois-ci, la plus haute d'abord (vue d'ensemble)."""
    from app.models.tenant import Tenant

    conf = await settings(db)
    out = []
    for tenant in (await db.execute(select(Tenant).where(Tenant.active.is_(True), Tenant.is_demo.is_(False)))).scalars():
        u = await usage(db, tenant, conf)
        if u and u["limit"] and u["pct"] is not None and u["pct"] >= threshold:
            out.append((tenant, u))
    return sorted(out, key=lambda item: item[1]["pct"], reverse=True)
