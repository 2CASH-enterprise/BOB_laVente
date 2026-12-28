"""
Lot 165 (28/12, validé par Thérèse, maquette « Lot P ») — l'accord d'appel des particuliers.

Depuis le 11/08/2026 (article L223-1 du code de la consommation, décret du 23/07/2026), un professionnel ne peut plus
appeler un consommateur pour lui proposer ses services sans son accord préalable : acte positif clair, propre à
l'agence, valable un an au plus, retirable à tout moment, preuve gardée 3 ans. Bloctel n'existe plus. Sans accord, on
peut toujours appeler dans le cadre d'un contrat en cours (mandat) ; jamais à froid.

Plages d'appel permises : du lundi au vendredi, de 10 h à 13 h et de 14 h à 20 h, jamais un jour férié.
Ce module ne passe aucun appel : il dit si l'agent peut appeler, et garde la preuve.
"""
import hashlib
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, or_, select, update

from app.models.call_consent import CallConsent

PARIS = ZoneInfo("Europe/Paris")
VALIDITY = timedelta(days=365)
PROOF = timedelta(days=3 * 365)
SOURCES = {"WHATSAPP": "sur WhatsApp", "INBOUND_CALL": "il a appelé l'agence",
           "WRITTEN": "il a écrit (e-mail, formulaire, message)", "IN_AGENCY": "par écrit, en agence"}
MANUAL_SOURCES = ("INBOUND_CALL", "WRITTEN", "IN_AGENCY")
DETAIL_MAX = 300
SLOTS = ((time(10, 0), time(13, 0)), (time(14, 0), time(20, 0)))
YES, NO = "Oui, appelez-moi", "Non merci"
WITHDRAW_RE = re.compile(r"^\s*(ne\s+plus\s+m['’]?\s*appeler|ne\s+m['’]?\s*appelez\s+plus|plus\s+d['’]?\s*appels?)\s*[.!]?\s*$",
                         re.IGNORECASE)


class ConsentError(Exception):
    """Refus métier, message affiché tel quel."""


def norm(phone) -> str | None:
    """Numéro en chiffres au format international (33612345678) ; un 0 français devient 33."""
    digits = re.sub(r"\D", "", str(phone or ""))
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("0"):
        digits = "33" + digits[1:]
    return digits if 8 <= len(digits) <= 15 else None


def key(tenant_id, phone) -> str | None:
    """Empreinte du numéro, propre à l'agence : on ne garde jamais le numéro lui-même dans la preuve."""
    digits = norm(phone)
    return hashlib.sha256(f"call:{tenant_id}:{digits}".encode()).hexdigest() if digits else None


def question(tenant_name: str) -> str:
    return (f"Une dernière question, facultative : acceptez-vous que {tenant_name} vous appelle au sujet de votre projet "
            f"de vente ? Cet accord vaut un an. Vous pourrez le retirer à tout moment en écrivant « Ne plus m'appeler ».")


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def active(db, tenant_id, phone, now: datetime | None = None) -> CallConsent | None:
    """L'accord en cours (accepté, ni retiré ni expiré), le plus récent."""
    k = key(tenant_id, phone)
    if k is None:
        return None
    now = now or datetime.now(timezone.utc)
    return (await db.execute(select(CallConsent).where(
        CallConsent.tenant_id == tenant_id, CallConsent.phone_key == k, CallConsent.accepted.is_(True),
        CallConsent.withdrawn_at.is_(None), CallConsent.expires_at > now)
        .order_by(CallConsent.given_at.desc()).limit(1))).scalar_one_or_none()


async def answered_recently(db, tenant_id, phone, now: datetime | None = None) -> bool:
    """La personne a déjà répondu (oui ou non) dans l'année : on ne repose pas la question."""
    k = key(tenant_id, phone)
    if k is None:
        return True
    now = now or datetime.now(timezone.utc)
    return (await db.execute(select(func.count()).select_from(CallConsent).where(
        CallConsent.tenant_id == tenant_id, CallConsent.phone_key == k,
        CallConsent.given_at > now - VALIDITY))).scalar_one() > 0


async def record(db, tenant_id, phone, *, accepted: bool, source: str, recorded_by: str, customer_id=None,
                 listing_id=None, detail: str | None = None, question_text: str | None = None,
                 given_at: datetime | None = None, now: datetime | None = None) -> CallConsent:
    now = now or datetime.now(timezone.utc)
    if source not in SOURCES:
        raise ConsentError("Indiquez comment le vendeur a donné son accord.")
    k = key(tenant_id, phone)
    if k is None:
        raise ConsentError("Pas de numéro de téléphone valable sur cette fiche.")
    given = aware(given_at) or now
    if given > now + timedelta(minutes=5) or given < now - VALIDITY:
        raise ConsentError("La date de l'accord doit être dans les 12 derniers mois.")
    consent = CallConsent(tenant_id=tenant_id, phone_key=k, customer_id=customer_id, pige_listing_id=listing_id,
                          accepted=accepted, source=source, detail=(detail or "").strip()[:DETAIL_MAX] or None,
                          question=(question_text or "")[:400] or None, recorded_by=str(recorded_by)[:64],
                          given_at=given, expires_at=given + VALIDITY)
    db.add(consent)
    await db.flush()
    return consent


async def withdraw(db, tenant_id, phone, source: str, now: datetime | None = None) -> int:
    """Retrait de l'accord (« Ne plus m'appeler », « Ne plus contacter », STOP, bouton de l'agent)."""
    k = key(tenant_id, phone)
    if k is None:
        return 0
    now = now or datetime.now(timezone.utc)
    result = await db.execute(update(CallConsent).where(
        CallConsent.tenant_id == tenant_id, CallConsent.phone_key == k, CallConsent.accepted.is_(True),
        CallConsent.withdrawn_at.is_(None)).values(withdrawn_at=now, withdrawn_source=source[:16]))
    return result.rowcount or 0


def view(consent: CallConsent | None) -> dict | None:
    if consent is None:
        return None
    return {"id": str(consent.id), "given_at": aware(consent.given_at).isoformat(),
            "expires_at": aware(consent.expires_at).isoformat(), "source": consent.source,
            "source_label": SOURCES.get(consent.source, consent.source), "detail": consent.detail,
            "label": f"accord du {aware(consent.given_at).astimezone(PARIS):%d/%m/%Y} ({SOURCES.get(consent.source, '')}), "
                     f"valable jusqu'au {aware(consent.expires_at).astimezone(PARIS):%d/%m/%Y}"}


def allowed_at(moment: datetime) -> bool:
    from app.services.immo100_campaigns import holidays

    local = aware(moment).astimezone(PARIS)
    return (local.weekday() < 5 and local.date() not in holidays(local.year)
            and any(a <= local.time() < b for a, b in SLOTS))


def next_slot(now: datetime | None = None) -> datetime:
    """Prochain moment permis pour appeler, arrondi à la demi-heure suivante (en UTC)."""
    from app.services.immo100_campaigns import holidays

    local = aware(now or datetime.now(timezone.utc)).astimezone(PARIS)
    minute = 0 if local.minute == 0 and local.second == 0 else 30 if local.minute < 30 else 60
    local = local.replace(minute=0, second=0, microsecond=0) + timedelta(minutes=minute)
    for _ in range(24 * 2 * 14):
        if local.weekday() < 5 and local.date() not in holidays(local.year) and any(a <= local.time() < b for a, b in SLOTS):
            return local.astimezone(timezone.utc)
        local += timedelta(minutes=30)
    return local.astimezone(timezone.utc)


def slot_label(moment: datetime) -> str:
    days = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
    local = aware(moment).astimezone(PARIS)
    return f"{days[local.weekday()]} {local:%d/%m} à {local.hour} h{local.minute:02d}".replace(" h00", " h")


async def purge(db, now: datetime | None = None) -> int:
    """Preuves gardées 3 ans après la fin de l'accord (expiration ou retrait), puis effacées."""
    now = now or datetime.now(timezone.utc)
    end = func.coalesce(CallConsent.withdrawn_at, CallConsent.expires_at)
    result = await db.execute(delete(CallConsent).where(or_(end < now - PROOF,
                                                            (CallConsent.accepted.is_(False)) & (CallConsent.given_at < now - PROOF))))
    return result.rowcount or 0
