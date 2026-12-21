"""
Lot 144 — « Recevoir les nouveaux biens par e-mail » (Immo100). Double accord : la case cochée, puis le lien de
confirmation reçu par e-mail ; rien n'est envoyé avant. Chaque matin, un e-mail si de nouveaux biens d'agences
vérifiées correspondent (6 au plus) ; jamais d'e-mail vide. Désinscription en un clic dans chaque message. L'alerte
s'arrête seule au bout de 6 mois ; une alerte non confirmée est effacée après 7 jours. 5 alertes au plus par adresse.
"""
import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select

from app.core.config import get_settings
from app.models.immo100 import DirectoryAlert
from app.services import immo100, immo100_search

logger = logging.getLogger(__name__)

LIFETIME = timedelta(days=183)
UNCONFIRMED = timedelta(days=7)
MAX_PER_EMAIL = 5
MAX_ITEMS = 6


class AlertError(Exception):
    pass


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


def summary(c: dict) -> str:
    return ", ".join(label for _, label, _ in immo100_search.chips(c)) or "tous les biens"


def confirm_url(alert: DirectoryAlert) -> str:
    return immo100.api_url(f"alertes/{alert.token}/confirmer")


def stop_url(alert: DirectoryAlert) -> str:
    return immo100.api_url(f"alertes/{alert.token}/arreter")


async def create(db, email: str, criteria: dict, now: datetime | None = None) -> DirectoryAlert:
    now = now or now_utc()
    active = (await db.execute(select(func.count()).select_from(DirectoryAlert).where(
        DirectoryAlert.email == email, DirectoryAlert.expires_at > now))).scalar_one()
    if active >= MAX_PER_EMAIL:
        raise AlertError("Vous avez déjà 5 alertes. Arrêtez-en une depuis un de nos e-mails pour en créer une autre.")
    alert = DirectoryAlert(email=email, criteria=immo100_search.clean(criteria), token=secrets.token_hex(16),
                           consent_at=now, expires_at=now + LIFETIME)
    db.add(alert)
    await db.commit()
    body = (f"Bonjour,\n\nVous avez demandé à recevoir les nouveaux biens qui correspondent à votre recherche sur Immo100 :\n"
            f"{summary(alert.criteria)}.\n\nPour confirmer, ouvrez ce lien :\n{confirm_url(alert)}\n\nSans confirmation, "
            f"rien ne vous sera envoyé et votre adresse sera effacée dans 7 jours. L'alerte dure 6 mois ; chaque e-mail "
            f"permet de l'arrêter en un clic.\n\nL'équipe Immo100")
    await immo100._send(to=email, subject="Confirmez votre alerte Immo100", body=body, from_name="Immo100",
                        reply_to=get_settings().immo100_notify_email)
    return alert


async def by_token(db, token: str) -> DirectoryAlert | None:
    if not token or len(token) != 32:
        return None
    return (await db.execute(select(DirectoryAlert).where(DirectoryAlert.token == token))).scalar_one_or_none()


async def confirm(db, alert: DirectoryAlert, now: datetime | None = None) -> None:
    now = now or now_utc()
    if alert.confirmed_at is None:
        alert.confirmed_at, alert.last_checked_at = now, now  # seuls les biens publiés APRÈS la confirmation sont envoyés
        await db.commit()


async def stop(db, alert: DirectoryAlert) -> None:
    await db.delete(alert)
    await db.commit()


def email_for(alert: DirectoryAlert, items: list[dict]) -> tuple[str, str]:
    lines = "\n\n".join(f"{i['price']} — {i['title']}\n{i['agency']} : {i['visit_url']}" for i in items)
    n = len(items)
    body = (f"Bonjour,\n\n{n} nouveau{'x' if n > 1 else ''} bien{'s' if n > 1 else ''} correspond{'ent' if n > 1 else ''} "
            f"à votre recherche ({summary(alert.criteria)}) :\n\n{lines}\n\nChaque bien est publié par une agence vérifiée : "
            f"écrivez-lui directement.\n\nArrêter cette alerte : {stop_url(alert)}\n\nL'équipe Immo100")
    return f"Immo100 : {n} nouveau{'x' if n > 1 else ''} bien{'s' if n > 1 else ''} pour votre recherche", body


async def run(db, now: datetime | None = None) -> dict:
    """Chaque matin : les nouveaux biens de chaque alerte confirmée ; alertes expirées et non confirmées effacées."""
    now = now or now_utc()
    expired = (await db.execute(delete(DirectoryAlert).where(DirectoryAlert.expires_at <= now)
                                .execution_options(synchronize_session=False))).rowcount or 0
    unconfirmed = (await db.execute(delete(DirectoryAlert).where(
        DirectoryAlert.confirmed_at.is_(None), DirectoryAlert.created_at < now - UNCONFIRMED)
        .execution_options(synchronize_session=False))).rowcount or 0
    await db.commit()
    alerts = (await db.execute(select(DirectoryAlert).where(DirectoryAlert.confirmed_at.is_not(None)))).scalars().all()
    sent = 0
    for alert in alerts:
        since = _aware(alert.last_checked_at) or _aware(alert.confirmed_at)
        items = [i for i in await immo100_search.search(db, alert.criteria, limit=200)
                 if _aware(i["created_at"]) and _aware(i["created_at"]) > since][:MAX_ITEMS]
        alert.last_checked_at = now
        if items:
            subject, body = email_for(alert, items)
            await immo100._send(to=alert.email, subject=subject, body=body, from_name="Immo100",
                                reply_to=get_settings().immo100_notify_email,
                                extra_headers={"List-Unsubscribe": f"<{stop_url(alert)}>"})
            alert.last_sent_at, alert.sent_count = now, (alert.sent_count or 0) + 1
            sent += 1
        await db.commit()
    return {"sent": sent, "expired": expired, "unconfirmed": unconfirmed, "checked": len(alerts)}
