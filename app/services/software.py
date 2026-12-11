"""
Lot 137 — éditeur de logiciel (secteur SOFTWARE).

- Fiche de l'éditeur (tenants.software_profile) : lien d'essai, durée de l'essai, lien des tarifs, publics visés,
  plateformes, mode de démo. Bob ne dit que ce qui y est écrit.
- Lien d'essai SUIVI : Bob n'envoie jamais l'adresse de l'éditeur telle quelle ; il envoie …/essai/<jeton>, propre au
  client. Le premier clic d'un vrai navigateur est noté (software_trial_links.clicked_at) puis redirige vers l'essai :
  c'est le compteur « inscriptions_essai » du bilan par post (contrat Naomy 1.9), tant que l'éditeur ne nous signale
  pas les inscriptions réelles.
- Démos : rendez-vous DEMO ou APPEL (secteur à rendez-vous) ; compteur « demos » du bilan par post.
"""
import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

DEMO_MODES = {"VISIO": "Démonstration en visio", "APPEL": "Appel d'un conseiller", "LES_DEUX": "Visio ou appel"}
TEXT_FIELDS = {"audience": ("Publics visés", 400), "platforms": ("Plateformes", 200), "support": ("Assistance", 300)}
MAX_TRIAL_DAYS = 90


def clean_profile(data: dict) -> dict:
    """Fiche nettoyée : liens https, durée d'essai 1 à 90 jours, textes courts ; champs vides retirés."""
    from app.services.insurance import clean_url

    profile: dict = {}
    for key in ("trial_url", "pricing_url"):
        url = clean_url(data.get(key))
        if url:
            profile[key] = url
    days = data.get("trial_days")
    if days not in (None, ""):
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_TRIAL_DAYS:
            raise ValueError(f"Durée de l'essai : de 1 à {MAX_TRIAL_DAYS} jours.")
        profile["trial_days"] = days
    mode = data.get("demo_mode")
    if mode:
        if mode not in DEMO_MODES:
            raise ValueError("Mode de démonstration inconnu.")
        profile["demo_mode"] = mode
    for key, (_, limit) in TEXT_FIELDS.items():
        text = " ".join(str(data.get(key) or "").split())[:limit]
        if text:
            profile[key] = text
    return profile


def office_info(tenant) -> str:
    """Bloc « L'ÉDITEUR » des consignes de Bob (seulement ce qui est rempli)."""
    profile = getattr(tenant, "software_profile", None) or {}
    lines = []
    for key, (label, _) in TEXT_FIELDS.items():
        if profile.get(key):
            lines.append(f"{label} : {profile[key]}")
    lines.append("Démonstration : " + DEMO_MODES[profile.get("demo_mode") or "LES_DEUX"].lower())
    if profile.get("trial_url"):
        days = profile.get("trial_days")
        lines.append("Essai gratuit : oui" + (f", {days} jours" if days else "") + " (lien personnel : outil send_trial_link)")
    else:
        lines.append("Essai gratuit : pas de lien d'essai ; propose une démonstration")
    if profile.get("pricing_url"):
        lines.append(f"Tarifs : {profile['pricing_url']}")
    if getattr(tenant, "privacy_policy_url", None):
        lines.append(f"Politique de confidentialité : {tenant.privacy_policy_url}")
    return "\n".join(lines)


def trial_url_of(tenant) -> str | None:
    return (getattr(tenant, "software_profile", None) or {}).get("trial_url")


def public_link(token: str) -> str:
    from app.core.config import get_settings

    return f"{get_settings().public_base_url.rstrip('/')}/essai/{token}"


async def link_for(db, tenant, customer_id) -> str | None:
    """Lien d'essai personnel du client (le même à chaque fois) ; None si l'éditeur n'a pas de lien d'essai."""
    from app.models.software_trial import SoftwareTrialLink

    if not trial_url_of(tenant) or customer_id is None:
        return None
    row = (await db.execute(select(SoftwareTrialLink).where(SoftwareTrialLink.tenant_id == tenant.id,
                                                            SoftwareTrialLink.customer_id == customer_id))).scalar_one_or_none()
    if row is None:
        row = SoftwareTrialLink(id=uuid.uuid4(), tenant_id=tenant.id, customer_id=customer_id,
                                token=secrets.token_urlsafe(9))
        db.add(row)
        await db.flush()
    return public_link(row.token)


async def follow(db, token: str, user_agent: str | None, now: datetime | None = None) -> str | None:
    """Clic sur un lien d'essai : le premier clic d'un vrai navigateur est noté ; renvoie l'adresse de l'essai."""
    from app.models.software_trial import SoftwareTrialLink
    from app.models.tenant import Tenant
    from app.services.prospection import is_bot

    if not token or len(token) > 32:
        return None
    row = (await db.execute(select(SoftwareTrialLink).where(SoftwareTrialLink.token == token))).scalar_one_or_none()
    if row is None:
        return None
    tenant = await db.get(Tenant, row.tenant_id)
    target = trial_url_of(tenant) if tenant is not None else None
    if target and row.clicked_at is None and not is_bot(user_agent):
        row.clicked_at = now or datetime.now(timezone.utc)
        await db.commit()
    return target
