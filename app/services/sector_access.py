"""
Lot 138 (15/12, décisions de Thérèse) — secteurs ouverts.

Un interrupteur par secteur (Super Admin, Propriétaire seulement). Un secteur FERMÉ est fermé partout :
- inscription : absent du choix (site, démo), refusé par le serveur (inscription, démo, garder sa démo, changement de
  secteur vers lui) ;
- prospection : absent de la liste du jour, aucun e-mail de campagne, son lien n'ouvre pas l'inscription.
Exceptions décidées par la Propriétaire : un prospect « invité malgré le secteur fermé », ou un lien d'invitation
personnel (un secteur, une entreprise, une seule fois, 30 jours). Rien ne change pour les boutiques déjà inscrites ni
pour les comptes créés par Naomy (son inscription à elle).
"""
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

INVITE_COOKIE = "bob_inv"
INVITE_DAYS = 30
CLOSED_MESSAGE = "Les inscriptions pour votre secteur ouvrent bientôt. Écrivez-nous pour être prévenu(e) en premier."


def all_sectors() -> list[str]:
    from app.services.business_type import BUSINESS_TYPES

    return list(BUSINESS_TYPES)


async def settings_row(db):
    from app.models.preregistration import PlatformSettings

    row = await db.get(PlatformSettings, 1)
    if row is None:
        row = PlatformSettings(id=1)
        db.add(row)
        await db.flush()
    return row


async def open_sectors(db) -> set[str]:
    """
    Secteurs ouverts. Jamais réglé (open_sectors NULL : base sans la migration du lot 138, tests) = tout ouvert,
    comme avant le lot 138 ; la migration fixe la liste (Restaurant selon l'ancien interrupteur, le reste fermé).
    """
    from app.models.preregistration import PlatformSettings

    row = await db.get(PlatformSettings, 1)
    known = all_sectors()
    if row is None or row.open_sectors is None:
        return set(known)
    return {s for s in row.open_sectors if s in known}


async def set_open(db, sector: str, is_open: bool, by: str | None, now: datetime | None = None) -> set[str]:
    if sector not in all_sectors():
        raise ValueError("Secteur inconnu.")
    current = await open_sectors(db)
    row = await settings_row(db)
    current = current | {sector} if is_open else current - {sector}
    row.open_sectors = [s for s in all_sectors() if s in current]  # ordre stable
    row.sectors_changed_at, row.sectors_changed_by = now or datetime.now(timezone.utc), by
    return set(row.open_sectors)


# --- Invitations ---------------------------------------------------------------------------------------------------

def invitation_state(inv, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    if inv.used_at is not None:
        return "USED"
    if inv.revoked_at is not None:
        return "REVOKED"
    expires = inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=timezone.utc)
    return "EXPIRED" if expires <= now else "ACTIVE"


async def create_invitation(db, sector: str, company: str, note: str | None, by: str | None, now: datetime | None = None):
    from app.models.sector_invitation import SectorInvitation

    if sector not in all_sectors():
        raise ValueError("Secteur inconnu.")
    company = " ".join((company or "").split())[:120]
    if not company:
        raise ValueError("Nom de l'entreprise manquant.")
    now = now or datetime.now(timezone.utc)
    inv = SectorInvitation(token=secrets.token_urlsafe(12), sector=sector, company=company,
                           note=" ".join((note or "").split())[:300] or None, created_by=by,
                           expires_at=now + timedelta(days=INVITE_DAYS))
    db.add(inv)
    await db.flush()
    return inv


def invitation_link(token: str) -> str:
    from app.core.config import get_settings

    return f"{get_settings().public_base_url.rstrip('/')}/invitation/{token}"


async def active_invitation(db, token: str | None, now: datetime | None = None):
    from app.models.sector_invitation import SectorInvitation

    if not token or len(token) > 32:
        return None
    inv = (await db.execute(select(SectorInvitation).where(SectorInvitation.token == token))).scalar_one_or_none()
    return inv if inv is not None and invitation_state(inv, now) == "ACTIVE" else None


# --- Ce qu'une visite a le droit de voir -----------------------------------------------------------------------------

async def _invited_prospect(db, request):
    from app.models.prospect import Prospect
    from app.services.prospection import visit_code

    code = visit_code(request)  # lot 167 : code du lien de la visite (en-tête), plus de cookie
    if not code or len(code) > 32:
        return None
    prospect = (await db.execute(select(Prospect).where(Prospect.code == code))).scalar_one_or_none()
    return prospect if prospect is not None and prospect.invited_at is not None else None


async def allowed_sectors(db, request, now: datetime | None = None) -> set[str]:
    """Secteurs ouverts + secteur de l'invitation (lien) ou du prospect invité reconnus dans les cookies de la visite."""
    allowed = await open_sectors(db)
    if request is not None:
        inv = await active_invitation(db, request.cookies.get(INVITE_COOKIE), now)
        if inv is not None:
            allowed.add(inv.sector)
        prospect = await _invited_prospect(db, request)
        if prospect is not None:
            allowed.add(prospect.sector)
    return allowed


async def check(db, request, sector: str | None) -> None:
    """Refuse (403) un secteur fermé pour cette visite."""
    from fastapi import HTTPException

    from app.services.business_type import normalize

    if normalize(sector) not in await allowed_sectors(db, request):
        raise HTTPException(status_code=403, detail=CLOSED_MESSAGE)


async def consume(db, request, tenant, now: datetime | None = None) -> None:
    """Après une inscription réussie : l'invitation du secteur de la boutique ne sert plus."""
    from app.services.business_type import normalize

    if request is None:
        return
    inv = await active_invitation(db, request.cookies.get(INVITE_COOKIE), now)
    if inv is not None and inv.sector == normalize(tenant.business_type):
        inv.used_at, inv.tenant_id = now or datetime.now(timezone.utc), tenant.id


def prospect_open(prospect, opened: set[str]) -> bool:
    """Prospection : secteur ouvert, ou prospect invité malgré le secteur fermé."""
    return prospect.sector in opened or prospect.invited_at is not None
