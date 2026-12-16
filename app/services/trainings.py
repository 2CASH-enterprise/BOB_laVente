"""
Lot 139 (16/12, validé par Thérèse) — formations AgenC'AI, page agenc-ai.com/formations/.

- Masterclass grand public : inscription sur le site (coordonnées, puis paiement Mobile Money déclaré par l'inscrit).
  Aucune confirmation automatique : l'équipe reçoit un e-mail à chaque étape, vérifie le paiement et ajoute la
  personne au groupe WhatsApp de la masterclass. Inscriptions fermées à l'heure de début.
- Formations entreprises : la plaquette se télécharge contre un e-mail et un pays ; ces contacts sont des prospects
  suivis par l'équipe (un e-mail à chaque demande), avec désinscription en un clic.
- Rien dans le Super Admin (décision du 16/12). Conservation : inscriptions 3 ans après la session, contacts de la
  plaquette 3 ans après leur dernière demande (purge chaque nuit). Aucune donnée personnelle dans les journaux.
"""
import asyncio
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.models.training import TrainingLead, TrainingRegistration

logger = logging.getLogger(__name__)

SESSION = {
    "code": "MC-2027-01",
    "title": "Votre business à l'ère de l'IA : plus de clients, moins de temps perdu",
    "starts_at": datetime(2027, 1, 15, 17, 0, tzinfo=timezone.utc),
    "duration_minutes": 120,
    "label": "Vendredi 15 janvier 2027, 17 h – 19 h GMT, en ligne",
    "price_fcfa": 5000,
    "min_attendees": 50,
}
BROCHURE_FILE = "AgenCAI-Formations-entreprises-2027.pdf"
RETENTION = timedelta(days=3 * 365 + 1)
COUNTRIES = ("Côte d'Ivoire", "Cameroun", "Sénégal", "Bénin", "Togo", "Burkina Faso", "Mali", "Niger", "Guinée",
             "Gabon", "Congo", "RD Congo", "France", "Autre")
PROFILES = ("Commerçant ou indépendant", "Dirigeant ou cadre d'entreprise", "Créateur ou association", "Étudiant",
            "Autre")
_REF_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sans 0, O, 1, I, L : se lit et se dicte sans erreur
REFERENCE_RE = re.compile(r"^F-[A-HJKMNP-Z2-9]{5}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[A-Za-z]{2,}$")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def is_open(now: datetime | None = None) -> bool:
    return (now or now_utc()) < SESSION["starts_at"]


def payment() -> dict:
    s = get_settings()
    number = (s.formations_momo_number or "").strip()
    return {"number": number or None, "operator": (s.formations_momo_operator or "").strip() or None}


def session_view(now: datetime | None = None) -> dict:
    return {"code": SESSION["code"], "title": SESSION["title"], "starts_at": SESSION["starts_at"].isoformat(),
            "duration_minutes": SESSION["duration_minutes"], "label": SESSION["label"],
            "price_fcfa": SESSION["price_fcfa"], "min_attendees": SESSION["min_attendees"], "open": is_open(now),
            "payment": payment(), "countries": list(COUNTRIES), "profiles": list(PROFILES)}


def clean_email(value: str | None) -> str | None:
    email = (value or "").strip().lower()
    return email if len(email) <= 255 and EMAIL_RE.match(email) else None


def clean_phone(value: str | None) -> str | None:
    """Numéro international : « + » et 8 à 15 chiffres (espaces, points, tirets et parenthèses ignorés)."""
    raw = (value or "").strip()
    if re.search(r"[^\d+\s().-]", raw) or raw.count("+") > 1 or ("+" in raw and not raw.startswith("+")):
        return None
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("00"):
        digits = digits[2:]
    return f"+{digits}" if 8 <= len(digits) <= 15 else None


def clean_text(value: str | None, limit: int) -> str | None:
    text = " ".join((value or "").split())
    return text if 0 < len(text) <= limit and not re.search(r"[<>]", text) else None


def new_reference() -> str:
    return "F-" + "".join(secrets.choice(_REF_ALPHABET) for _ in range(5))


def fcfa(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " FCFA"


def brochure_url() -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/agencai/formations/{BROCHURE_FILE}"


def page_url() -> str:
    """agenc-ai.com/formations/ (servie par nginx) quand Bob est sous /bob ; sinon l'adresse directe de la page."""
    base = get_settings().public_base_url.rstrip("/")
    return f"{base[:-4]}/formations/" if base.endswith("/bob") else f"{base}/agencai/formations/"


async def _send(send, **kwargs) -> None:
    """Un échec d'envoi ne bloque jamais la demande (et n'écrit aucune adresse dans les journaux)."""
    try:
        await asyncio.to_thread(send, **kwargs)
    except Exception:  # noqa: BLE001
        logger.warning("Formations : e-mail non envoyé (%s)", kwargs.get("subject", "")[:40])


def _payment_lines(reference: str) -> str:
    pay = payment()
    if pay["number"]:
        operator = f" ({pay['operator']})" if pay["operator"] else ""
        return (f"Pour confirmer votre place, envoyez {fcfa(SESSION['price_fcfa'])} par Mobile Money au "
                f"{pay['number']}{operator}, au nom d'AgenC'AI, en indiquant si possible votre référence {reference}.\n\n"
                f"Ensuite, déclarez votre paiement (numéro de transaction reçu par SMS) sur la page : "
                f"{page_url()}?ref={reference}#inscription")
    return (f"Les instructions de paiement Mobile Money ({fcfa(SESSION['price_fcfa'])}) vous sont envoyées sous 24 h. "
            f"Une fois payé, déclarez votre paiement sur la page : {page_url()}?ref={reference}#inscription")


def registration_email(row: TrainingRegistration) -> tuple[str, str]:
    first = row.full_name.split()[0]
    body = (f"Bonjour {first},\n\n"
            f"Merci pour votre inscription à la masterclass « {SESSION['title']} ».\n\n"
            f"Date : {SESSION['label']}\nVotre référence : {row.reference}\n\n"
            f"{_payment_lines(row.reference)}\n\n"
            f"Après vérification de votre paiement, vous êtes ajouté au groupe WhatsApp de la masterclass : "
            f"le lien de connexion y sera partagé.\n\n"
            f"La masterclass a lieu à partir de {SESSION['min_attendees']} inscrits. Si AgenC'AI l'annule, vous êtes "
            f"remboursé intégralement sur votre numéro Mobile Money. Elle se suit en direct : il n'y a pas de replay.\n\n"
            f"Une question ? Répondez à cet e-mail ou écrivez à contact@agenc-ai.com.\n\nL'équipe AgenC'AI")
    return f"Votre inscription à la masterclass du 15 janvier — {row.reference}", body


def _person_lines(row: TrainingRegistration) -> str:
    return (f"Référence : {row.reference}\nNom : {row.full_name}\nWhatsApp : {row.whatsapp}\nE-mail : {row.email}\n"
            f"Pays : {row.country}\nProfil : {row.profile}")


def team_registration_email(row: TrainingRegistration) -> tuple[str, str]:
    body = (f"Nouvelle inscription à la masterclass du 15 janvier 2027.\n\n{_person_lines(row)}\n\n"
            f"Le paiement n'est pas encore déclaré.")
    return f"[Formations] Nouvelle inscription {row.reference}", body


def team_payment_email(row: TrainingRegistration) -> tuple[str, str]:
    body = (f"Paiement Mobile Money déclaré pour la masterclass du 15 janvier 2027, à vérifier.\n\n{_person_lines(row)}\n"
            f"Numéro de transaction : {row.transaction_ref}\nNuméro qui a payé : {row.payer_phone}\n\n"
            f"Une fois le paiement vérifié, ajoutez la personne au groupe WhatsApp de la masterclass.")
    return f"[Formations] Paiement déclaré {row.reference} — à vérifier", body


def brochure_email(lead: TrainingLead) -> tuple[str, str]:
    stop = f"{get_settings().public_base_url.rstrip('/')}/api/v1/formations/desinscription/{lead.token}"
    body = (f"Bonjour,\n\nMerci de votre intérêt pour les formations IA d'AgenC'AI.\n\n"
            f"Voici la plaquette 2027 des formations entreprises (6 formations, 3 parcours) : {brochure_url()}\n\n"
            f"Toutes nos formations sont organisées à la demande, dans vos locaux ou en ligne, sur devis. "
            f"Pour en parler, répondez simplement à cet e-mail.\n\nL'équipe AgenC'AI\n\n"
            f"Pour ne plus recevoir de messages de notre part : {stop}")
    return "La plaquette des formations IA d'AgenC'AI", body


def team_brochure_email(lead: TrainingLead, new: bool) -> tuple[str, str]:
    again = "" if new else f" (déjà demandée, {lead.requests} demandes au total)"
    body = (f"Plaquette des formations entreprises téléchargée{again}.\n\nE-mail : {lead.email}\nPays : {lead.country}\n\n"
            f"Contact à suivre.")
    return f"[Formations] Plaquette demandée — {lead.country}", body


async def register(db, *, full_name: str, whatsapp: str, email: str, country: str, profile: str,
                   now: datetime | None = None, send=None) -> tuple[TrainingRegistration, bool]:
    """Inscription (les champs sont déjà vérifiés). Même e-mail pour la même session : l'inscription existante est
    gardée telle quelle (personne ne peut changer le numéro d'un autre) et son récapitulatif lui est renvoyé ;
    l'équipe n'est prévenue que la première fois."""
    if send is None:
        from app.services.email_service import send_email as send
    now = now or now_utc()
    row = (await db.execute(select(TrainingRegistration).where(
        TrainingRegistration.session_code == SESSION["code"], TrainingRegistration.email == email))).scalar_one_or_none()
    created = row is None
    if created:
        reference = new_reference()
        while (await db.execute(select(TrainingRegistration.id).where(
                TrainingRegistration.reference == reference))).first() is not None:
            reference = new_reference()
        row = TrainingRegistration(session_code=SESSION["code"], session_starts_at=SESSION["starts_at"],
                                   reference=reference, email=email, consent_at=now, full_name=full_name,
                                   whatsapp=whatsapp, country=country, profile=profile)
        db.add(row)
        try:
            await db.commit()
        except IntegrityError:  # double clic : l'autre demande vient de créer l'inscription
            await db.rollback()
            return await register(db, full_name=full_name, whatsapp=whatsapp, email=email, country=country,
                                  profile=profile, now=now, send=send)
    subject, body = registration_email(row)
    await _send(send, to=row.email, subject=subject, body=body, from_name="AgenC'AI",
                reply_to=get_settings().formations_notify_email)
    if created:
        subject, body = team_registration_email(row)
        await _send(send, to=get_settings().formations_notify_email, subject=subject, body=body, reply_to=row.email)
    return row, created


async def declare_payment(db, *, reference: str, email: str, transaction: str, payer: str,
                          now: datetime | None = None, send=None) -> TrainingRegistration | None:
    """Paiement déclaré par l'inscrit (référence + e-mail de l'inscription). None : aucune inscription ne correspond."""
    if send is None:
        from app.services.email_service import send_email as send
    row = (await db.execute(select(TrainingRegistration).where(
        TrainingRegistration.reference == reference, TrainingRegistration.email == email))).scalar_one_or_none()
    if row is None:
        return None
    row.transaction_ref, row.payer_phone, row.paid_declared_at = transaction, payer, now or now_utc()
    await db.commit()
    subject, body = team_payment_email(row)
    await _send(send, to=get_settings().formations_notify_email, subject=subject, body=body, reply_to=row.email)
    return row


async def request_brochure(db, *, email: str, country: str, now: datetime | None = None, send=None) -> TrainingLead:
    """Plaquette demandée : le contact est gardé (ou mis à jour), le lien lui est envoyé et l'équipe est prévenue.
    Une personne désinscrite reçoit encore le lien qu'elle redemande, et redevient joignable."""
    if send is None:
        from app.services.email_service import send_email as send
    now = now or now_utc()
    lead = (await db.execute(select(TrainingLead).where(TrainingLead.email == email))).scalar_one_or_none()
    new = lead is None
    if new:
        lead = TrainingLead(email=email, token=secrets.token_hex(16), requests=1, last_requested_at=now, country=country)
        db.add(lead)
    else:
        lead.requests += 1
        lead.last_requested_at, lead.country, lead.unsubscribed_at = now, country, None
    await db.commit()
    subject, body = brochure_email(lead)
    await _send(send, to=lead.email, subject=subject, body=body, from_name="AgenC'AI",
                reply_to=get_settings().formations_notify_email)
    subject, body = team_brochure_email(lead, new)
    await _send(send, to=get_settings().formations_notify_email, subject=subject, body=body, reply_to=lead.email)
    return lead


async def unsubscribe(db, token: str, now: datetime | None = None) -> bool:
    if not re.fullmatch(r"[0-9a-f]{32}", token or ""):
        return False
    lead = (await db.execute(select(TrainingLead).where(TrainingLead.token == token))).scalar_one_or_none()
    if lead is None:
        return False
    if lead.unsubscribed_at is None:
        lead.unsubscribed_at = now or now_utc()
        await db.commit()
    return True


async def purge(db, now: datetime | None = None) -> dict:
    """Inscriptions : 3 ans après la session ; contacts de la plaquette : 3 ans après leur dernière demande."""
    limit = (now or now_utc()) - RETENTION
    regs = await db.execute(delete(TrainingRegistration).where(TrainingRegistration.session_starts_at < limit))
    leads = await db.execute(delete(TrainingLead).where(TrainingLead.last_requested_at < limit))
    await db.commit()
    return {"registrations": regs.rowcount or 0, "leads": leads.rowcount or 0}
