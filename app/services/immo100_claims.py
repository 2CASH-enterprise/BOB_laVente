"""
Lot 141 (21/12, validé par Thérèse) — Immo100 : « C'est mon agence ».

Parcours en 3 étapes : (1) la personne (prénom, nom, fonction, e-mail professionnel, téléphone, accord) ;
(2) la preuve, au choix :
  - AGENCY_EMAIL : un code envoyé à l'adresse de l'agence validée par l'équipe (immédiat) ;
  - DOMAIN_EMAIL : un code envoyé à l'e-mail de la personne, s'il est sur le domaine de l'agence (immédiat ; jamais un
    domaine de messagerie gratuite, et seulement un domaine déjà validé par l'équipe) ;
  - DOCUMENT : carte professionnelle ou K-bis, vérifié dans le Super Admin (48 h ouvrées annoncées) ;
(3) le code + le mot de passe : le compte de l'agence est créé EN ARRIÈRE-PLAN (secteur Agence immobilière, sans passer
par l'ouverture des secteurs du lot 138 : la vérification vaut invitation ; pas de pré-inscription) et la personne est
connectée directement (lien de connexion à usage unique du lot 118, rubrique « Ma fiche Immo100 »).

Une fiche déjà revendiquée ne l'est pas une seconde fois automatiquement : la demande attend l'équipe (décision du 21/12).
Codes : 6 chiffres, 30 minutes, 5 essais, 5 envois au plus ; seule l'empreinte est gardée. Justificatifs : hors du dossier
public (app/var, jamais versionné), effacés 30 jours après la décision ; demandes inachevées effacées après 7 jours.
"""
import hashlib
import hmac
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.models.immo100 import DirectoryAgency, DirectoryClaim

logger = logging.getLogger(__name__)

CODE_TTL = timedelta(minutes=30)
MAX_ATTEMPTS = 5
MAX_SENDS = 5
RESEND_AFTER = timedelta(seconds=60)
DOC_RETENTION = timedelta(days=30)
UNFINISHED_RETENTION = timedelta(days=7)
REFUSED_RETENTION = timedelta(days=365)
MAX_DOC_BYTES = 8 * 1024 * 1024
DOC_DIR = Path(__file__).resolve().parent.parent / "var" / "immo100_docs"
ROLES = ("Gérant ou gérante", "Directeur ou directrice d'agence", "Négociateur ou négociatrice", "Assistant ou assistante",
         "Autre")
DOC_TYPES = {"CARTE_PRO": "Carte professionnelle", "KBIS": "Extrait K-bis"}
FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.fr", "yahoo.com", "hotmail.fr", "hotmail.com", "outlook.fr",
             "outlook.com", "live.fr", "live.com", "msn.com", "orange.fr", "wanadoo.fr", "free.fr", "sfr.fr", "neuf.fr",
             "laposte.net", "icloud.com", "me.com", "aol.com", "gmx.fr", "gmx.com", "protonmail.com", "proton.me",
             "bbox.fr", "numericable.fr", "club-internet.fr", "aliceadsl.fr", "yandex.com", "mail.com"}
REFUSAL_REASONS = {
    "ILLISIBLE": "Le document envoyé n'est pas lisible.",
    "NON_CONCORDANT": "Le document ne correspond pas à cette agence (nom, adresse ou SIREN).",
    "EXPIRE": "Le document n'est plus valable (K-bis de plus de 3 mois ou carte expirée).",
    "AUTRE_TITULAIRE": "Cette fiche est déjà gérée par une autre personne de l'agence.",
}


class ClaimError(Exception):
    def __init__(self, status: int, field: str | None, message: str):
        super().__init__(message)
        self.status, self.field, self.message = status, field, message


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def token_digest(token: str) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


def code_digest(claim_id, code: str) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, f"{claim_id}:{code}".encode(), hashlib.sha256).hexdigest()


def domain_of(email: str | None) -> str:
    return (email or "").rsplit("@", 1)[-1].lower() if email and "@" in email else ""


def mask(email: str | None) -> str:
    """contact@lumiere-immo.fr → c•••••@lumiere-immo.fr"""
    if not email or "@" not in email:
        return ""
    local, domain = email.split("@", 1)
    return f"{local[:1]}•••••@{domain}"


def agency_domain(agency: DirectoryAgency) -> str | None:
    """Le domaine de l'agence, seulement s'il a été validé (ou saisi) par l'équipe et n'est pas une messagerie gratuite."""
    from app.services.immo100_contacts import host_of

    candidates = []
    if agency.contact_status == "VALIDATED":
        candidates += [domain_of(agency.contact_email), host_of(agency.website)]
    elif agency.website_source == "MANUAL":  # site saisi par l'équipe
        candidates.append(host_of(agency.website))
    for candidate in candidates:
        if candidate and candidate not in FREE_MAIL:
            return candidate
    return None


def methods(agency: DirectoryAgency, claim_email: str) -> list[dict]:
    """Les preuves possibles pour cette personne et cette fiche (les deux premières sont immédiates)."""
    if agency.tenant_id is not None:  # déjà revendiquée : seulement l'équipe
        return [{"code": "DOCUMENT", "immediate": False}]
    out = []
    if agency.contact_status == "VALIDATED" and agency.contact_email and agency.opted_out_at is None:
        out.append({"code": "AGENCY_EMAIL", "immediate": True, "target": mask(agency.contact_email)})
    domain = agency_domain(agency)
    email_domain = domain_of(claim_email)
    if domain and email_domain and (email_domain == domain or email_domain.endswith("." + domain)):
        out.append({"code": "DOMAIN_EMAIL", "immediate": True, "target": claim_email})
    out.append({"code": "DOCUMENT", "immediate": False})
    return out


async def start(db, agency: DirectoryAgency, *, first_name: str, last_name: str, role: str, email: str,
                phone: str | None, now: datetime | None = None) -> tuple[DirectoryClaim, str]:
    """Étape 1 : la demande et son jeton (gardé par la page pour les étapes suivantes)."""
    from app.repositories.user_repository import UserRepository

    if await UserRepository(db).get_by_email(email) is not None:
        raise ClaimError(409, "email", "Cette adresse a déjà un espace. Connectez-vous, ou utilisez une autre adresse "
                                       "professionnelle.")
    token = secrets.token_urlsafe(24)
    claim = DirectoryClaim(agency_id=agency.id, token_hash=token_digest(token), first_name=first_name,
                           last_name=last_name, role=role, email=email, phone=phone, consent_at=now or now_utc(),
                           status="STARTED")
    db.add(claim)
    await db.commit()
    return claim, token


async def by_token(db, token: str) -> DirectoryClaim | None:
    if not token or len(token) > 64:
        return None
    return (await db.execute(select(DirectoryClaim).where(DirectoryClaim.token_hash == token_digest(token)))).scalar_one_or_none()


def _code_email(agency: DirectoryAgency, claim: DirectoryClaim, code: str) -> tuple[str, str]:
    body = (f"Bonjour,\n\n{claim.first_name} {claim.last_name} ({claim.role}) demande à gérer la fiche de {agency.name} sur "
            f"Immo100, l'annuaire des agences immobilières.\n\nVoici le code de vérification :\n\n{code}\n\n"
            f"Il est valable 30 minutes. Si personne de votre agence n'est à l'origine de cette demande, ignorez ce "
            f"message : rien ne change sur votre fiche.\n\nL'équipe Immo100")
    return "Votre code de vérification Immo100", body


async def _send(**kwargs) -> bool:
    import asyncio

    from app.services import email_service

    try:
        return bool(await asyncio.to_thread(email_service.send_email, **kwargs))
    except Exception:  # noqa: BLE001
        logger.warning("Immo100 : e-mail de revendication non envoyé")
        return False


async def send_code(db, claim: DirectoryClaim, agency: DirectoryAgency, method: str, now: datetime | None = None) -> str:
    """Étape 2 (méthodes immédiates) : un nouveau code, envoyé à l'adresse de la méthode. Retourne l'adresse masquée."""
    now = now or now_utc()
    if claim.status not in ("STARTED", "CODE_SENT"):
        raise ClaimError(409, None, "Cette demande est déjà traitée.")
    allowed = {m["code"]: m for m in methods(agency, claim.email)}
    if method not in allowed or method == "DOCUMENT":
        raise ClaimError(422, "method", "Cette méthode n'est pas disponible pour cette fiche : envoyez un justificatif.")
    if claim.code_sends >= MAX_SENDS:
        raise ClaimError(429, None, "Trop de codes envoyés pour cette demande. Envoyez plutôt un justificatif.")
    last = _aware(claim.last_sent_at)
    if last and now - last < RESEND_AFTER:
        raise ClaimError(429, None, "Un code vient d'être envoyé. Patientez une minute avant d'en demander un autre.")
    code = f"{secrets.randbelow(10 ** 6):06d}"
    claim.method, claim.status = method, "CODE_SENT"
    claim.code_hash, claim.code_expires_at = code_digest(claim.id, code), now + CODE_TTL
    claim.code_sends, claim.code_attempts, claim.last_sent_at = claim.code_sends + 1, 0, now
    await db.commit()
    target = agency.contact_email if method == "AGENCY_EMAIL" else claim.email
    subject, body = _code_email(agency, claim, code)
    from app.services import email_layout

    await _send(to=target, subject=subject, body=body, from_name="Immo100",
                html=email_layout.render_html(subject, body, "Immo100", True))
    return mask(target) if method == "AGENCY_EMAIL" else target


def check_password(password: str) -> None:
    if len(password or "") < 10:
        raise ClaimError(422, "password", "Choisissez un mot de passe de 10 caractères au moins.")
    if len(password) > 128:
        raise ClaimError(422, "password", "Mot de passe trop long (128 caractères au plus).")


async def verify(db, claim: DirectoryClaim, agency: DirectoryAgency, code: str, password: str,
                 now: datetime | None = None) -> dict:
    """Étape 3 : le code juste crée l'espace de l'agence et renvoie le lien de connexion directe."""
    now = now or now_utc()
    if claim.status != "CODE_SENT" or not claim.code_hash:
        raise ClaimError(409, None, "Demandez d'abord un code.")
    check_password(password)
    expires = _aware(claim.code_expires_at)
    if claim.code_attempts >= MAX_ATTEMPTS:
        raise ClaimError(429, "code", "Trop d'essais. Demandez un nouveau code.")
    if expires is None or expires < now:
        raise ClaimError(400, "code", "Ce code a expiré. Demandez-en un nouveau.")
    claim.code_attempts += 1
    if not hmac.compare_digest(claim.code_hash, code_digest(claim.id, (code or "").strip())):
        await db.commit()
        left = MAX_ATTEMPTS - claim.code_attempts
        raise ClaimError(400, "code", f"Code incorrect. Il vous reste {left} essai{'s' if left > 1 else ''}."
                         if left > 0 else "Code incorrect. Demandez un nouveau code.")
    if agency.tenant_id is not None:
        claim.status = "REVIEW"
        await db.commit()
        raise ClaimError(409, None, "Cette fiche vient d'être revendiquée par une autre personne. Votre demande est "
                                    "transmise à l'équipe Immo100, qui vous répond par e-mail.")
    link = await finalize(db, claim, agency, password=password, decided_by="CODE", now=now)
    return {"url": link["url"], "agency": agency.name}


async def finalize(db, claim: DirectoryClaim, agency: DirectoryAgency, *, password: str | None, decided_by: str,
                   now: datetime | None = None) -> dict:
    """Crée le compte de l'agence (secteur Agence immobilière, formule gratuite) et rattache la fiche. Lien de connexion."""
    from app.core.security import hash_password
    from app.models.tenant import Tenant, TenantPlan
    from app.models.user import Role, User
    from app.repositories.user_repository import UserRepository
    from app.services import cgu, magic_login
    from app.services.audit import log_audit_event

    now = now or now_utc()
    if await UserRepository(db).get_by_email(claim.email) is not None:
        raise ClaimError(409, "email", "Cette adresse a déjà un espace. Écrivez-nous pour rattacher la fiche.")
    address = ", ".join(filter(None, [agency.address, f"{agency.postal_code or ''} {agency.commune or ''}".strip()]))
    tenant = Tenant(name=agency.name[:255], country="FR", currency="EUR", phone=claim.phone, email=claim.email,
                    business_type="REAL_ESTATE", business_type_chosen_at=now, plan=TenantPlan.FREE, created_via="IMMO100")
    tenant.cgu_version, tenant.cgu_accepted_at = cgu.CGU_VERSION, claim.consent_at
    tenant.real_estate_profile = {"status": "AGENCE", **({"address": address[:200]} if address else {})}
    db.add(tenant)
    await db.flush()
    owner = User(tenant_id=tenant.id, email=claim.email, full_name=f"{claim.first_name} {claim.last_name}"[:255],
                 role=Role.OWNER, hashed_password=hash_password(password or secrets.token_urlsafe(32)))
    db.add(owner)
    await db.flush()
    agency.tenant_id, agency.verified_at = tenant.id, now
    if agency.contact_status != "VALIDATED" or not agency.contact_email:
        agency.contact_email, agency.contact_status, agency.contact_kind = claim.email, "VALIDATED", "NOMINATIVE"
        agency.contact_note, agency.contact_decided_by, agency.contact_decided_at = "Adresse de la revendication", decided_by, now
    claim.status, claim.decided_by, claim.decided_at = "VERIFIED", decided_by, now
    claim.code_hash = None
    await log_audit_event(db, actor=f"immo100:{decided_by}", action="TENANT_CREATED_BY_IMMO100", tenant_id=tenant.id,
                          details={"siret": agency.siret, "method": claim.method})
    link = await magic_login.create(db, owner, now, purpose="IMMO100")
    await db.commit()
    link["url"] += "&rubrique=immo100"
    try:  # lot 148 : ses premiers e-mails partent déjà aux couleurs d'Immo100
        from app.services import brand

        await brand.refresh(db)
    except Exception:  # noqa: BLE001
        pass
    await notify_team(agency, claim, "Fiche vérifiée et espace créé")
    return link


async def attach_document(db, claim: DirectoryClaim, agency: DirectoryAgency, content: bytes, doc_type: str,
                          now: datetime | None = None) -> None:
    """Étape 2 (justificatif) : le document est gardé hors du dossier public ; l'équipe décide."""
    if claim.status not in ("STARTED", "CODE_SENT"):
        raise ClaimError(409, None, "Cette demande est déjà traitée.")
    if doc_type not in DOC_TYPES:
        raise ClaimError(422, "doc_type", "Choisissez le type de document : carte professionnelle ou K-bis.")
    if not content:
        raise ClaimError(422, "file", "Ajoutez votre document.")
    if len(content) > MAX_DOC_BYTES:
        raise ClaimError(422, "file", "Document trop lourd : 8 Mo au plus.")
    if content.startswith(b"%PDF"):
        ext = "pdf"
    elif content.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif content.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    else:
        raise ClaimError(422, "file", "Format accepté : PDF, JPEG ou PNG.")
    DOC_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{claim.id}.{ext}"
    (DOC_DIR / name).write_bytes(content)
    claim.document_path, claim.document_type = name, doc_type
    claim.method, claim.status = "DOCUMENT", "REVIEW"
    claim.code_hash = None
    await db.commit()
    await notify_team(agency, claim, f"Justificatif à vérifier ({DOC_TYPES[doc_type]})")
    body = (f"Bonjour {claim.first_name},\n\nNous avons bien reçu votre {DOC_TYPES[doc_type].lower()} pour la fiche de "
            f"{agency.name}. L'équipe Immo100 le vérifie sous 48 heures ouvrées et vous écrit dès que c'est fait.\n\n"
            f"Ce document sert uniquement à vérifier l'agence ; il est effacé 30 jours après notre décision.\n\n"
            f"L'équipe Immo100")
    await _send(to=claim.email, subject="Votre demande Immo100 est en cours de vérification", body=body,
                from_name="Immo100", reply_to=get_settings().immo100_notify_email)


async def notify_team(agency: DirectoryAgency, claim: DirectoryClaim, what: str) -> None:
    from app.services import immo100

    body = (f"{what} — {agency.name} (SIRET {agency.siret}).\n\nDemandeur : {claim.first_name} {claim.last_name}, "
            f"{claim.role}\nE-mail : {claim.email}\nMéthode : {claim.method or '—'}\nFiche : {immo100.agency_url(agency)}\n\n"
            f"Super Admin, rubrique Immo100 · Annuaire, onglet Revendications.")
    await _send(to=get_settings().immo100_notify_email, subject=f"[Immo100] {what} — {agency.name}", body=body,
                reply_to=claim.email)


async def approve(db, claim: DirectoryClaim, agency: DirectoryAgency, who: str, now: datetime | None = None) -> None:
    """Justificatif accepté : l'espace est créé ; la personne reçoit un lien de connexion (24 h) par e-mail."""
    if claim.status != "REVIEW":
        raise ClaimError(409, None, "Cette demande n'attend pas de décision.")
    if agency.tenant_id is not None:
        raise ClaimError(409, None, "Cette fiche est déjà rattachée à un espace : refusez la demande ou rattachez-la à la main.")
    link = await finalize(db, claim, agency, password=None, decided_by=who, now=now)
    body = (f"Bonjour {claim.first_name},\n\nBonne nouvelle : {agency.name} est vérifiée sur Immo100.\n\n"
            f"Votre espace est prêt. Ouvrez-le avec ce lien (valable 24 heures, une seule fois) :\n{link['url']}\n\n"
            f"Pensez à choisir votre mot de passe dans Paramètres. Ensuite, ajoutez votre logo, vos horaires et vos "
            f"annonces : votre fiche sera plus complète, et mieux placée.\n\nL'équipe Immo100")
    await _send(to=claim.email, subject=f"{agency.name} est vérifiée sur Immo100", body=body, from_name="Immo100",
                reply_to=get_settings().immo100_notify_email)


async def refuse(db, claim: DirectoryClaim, agency: DirectoryAgency, who: str, reason: str,
                 now: datetime | None = None) -> None:
    if claim.status not in ("REVIEW", "STARTED", "CODE_SENT"):
        raise ClaimError(409, None, "Cette demande est déjà traitée.")
    if reason not in REFUSAL_REASONS:
        raise ClaimError(422, "reason", "Choisissez un motif.")
    claim.status, claim.refused_reason, claim.decided_by, claim.decided_at = "REFUSED", reason, who, now or now_utc()
    claim.code_hash = None
    await db.commit()
    body = (f"Bonjour {claim.first_name},\n\nNous n'avons pas pu vérifier votre demande pour la fiche de {agency.name} sur "
            f"Immo100.\n\nMotif : {REFUSAL_REASONS[reason]}\n\nVous pouvez refaire une demande depuis la fiche, avec un "
            f"autre justificatif, ou répondre à ce message.\n\nL'équipe Immo100")
    await _send(to=claim.email, subject="Votre demande Immo100", body=body, from_name="Immo100",
                reply_to=get_settings().immo100_notify_email)


def document_file(claim: DirectoryClaim) -> Path | None:
    if not claim.document_path or not re.fullmatch(r"[0-9a-f-]{36}\.(pdf|jpg|png)", claim.document_path):
        return None
    path = DOC_DIR / claim.document_path
    return path if path.is_file() else None


async def purge(db, now: datetime | None = None) -> dict:
    """Justificatifs effacés 30 jours après la décision ; demandes inachevées après 7 jours ; refus après 12 mois."""
    now = now or now_utc()
    files = 0
    decided = (await db.execute(select(DirectoryClaim).where(
        DirectoryClaim.document_path.is_not(None), DirectoryClaim.decided_at.is_not(None),
        DirectoryClaim.decided_at < now - DOC_RETENTION))).scalars().all()
    for claim in decided:
        path = document_file(claim)
        if path is not None:
            path.unlink(missing_ok=True)
            files += 1
        claim.document_path = None
    unfinished = (await db.execute(delete(DirectoryClaim).where(
        DirectoryClaim.status.in_(("STARTED", "CODE_SENT")), DirectoryClaim.created_at < now - UNFINISHED_RETENTION))).rowcount or 0
    refused = (await db.execute(delete(DirectoryClaim).where(
        DirectoryClaim.status == "REFUSED", DirectoryClaim.decided_at < now - REFUSED_RETENTION))).rowcount or 0
    await db.commit()
    return {"documents": files, "unfinished": unfinished, "refused": refused}
