"""
Envoi d'email (2FA, mot de passe oublié, campagnes). Si aucun SMTP n'est configuré, le
contenu est journalisé côté serveur plutôt que silencieusement perdu — permet de tester
la fonctionnalité avant d'avoir configuré un vrai prestataire email en production.

Expéditeur :
- l'ADRESSE d'envoi est toujours `smtp_from_email` (seul domaine authentifié DKIM/DMARC) ;
- le NOM affiché est `smtp_from_name` par défaut (« Bob AI »), ou celui passé par l'appelant
  (ex. le nom du commerce pour une campagne) ;
- `reply_to` permet de diriger les réponses ailleurs (ex. vers le commerçant).
"""
import logging
import re
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, parseaddr

from app.core.config import get_settings
from app.services import monitoring  # lot 67

logger = logging.getLogger(__name__)

_MAX_DISPLAY_NAME_LENGTH = 100
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def _sanitize_display_name(name: str | None) -> str:
    """Le nom peut venir d'une saisie utilisateur (nom du commerce) : aucun caractère de
    contrôle (dont CR/LF, vecteur d'injection d'en-têtes), espaces normalisés, longueur bornée."""
    if not name:
        return ""
    cleaned = _CONTROL_CHARS.sub(" ", name)
    # Pas de chevrons : un nom comme « Boutique <support@banque.com> » tromperait visuellement le destinataire.
    cleaned = cleaned.replace("<", " ").replace(">", " ")
    cleaned = " ".join(cleaned.split())
    return cleaned[:_MAX_DISPLAY_NAME_LENGTH].strip()


def _sanitize_reply_to(address: str | None) -> str | None:
    """Accepte uniquement une adresse simple et plausible ; sinon l'en-tête est omis (jamais bloquant)."""
    if not address or _CONTROL_CHARS.search(address):
        return None
    _, parsed = parseaddr(address)
    if not parsed or "@" not in parsed or parsed != address.strip():
        return None
    return parsed


# En-têtes supplémentaires autorisés : liste fermée, pour qu'aucun appelant ne puisse
# réécrire From/To/Subject ou injecter un Bcc par ce biais.
_ALLOWED_EXTRA_HEADERS = {"List-Unsubscribe", "List-Unsubscribe-Post"}


def build_message(
    to: str,
    subject: str,
    body: str,
    from_name: str | None = None,
    reply_to: str | None = None,
    extra_headers: dict[str, str] | None = None,
    html: str | None = None,
    invite: dict | None = None,
    house: str | None = None,
) -> MIMEMultipart:
    """
    Lot 40 — deux versions dans le même email : le texte (lu par les messageries simples, et
    version de secours) et le HTML aux couleurs de Bob ou de la boutique, construit à partir du
    texte (app/services/email_layout.py). Email de la boutique à son client : from_name renseigné.
    """
    from app.services.email_layout import render_html

    settings = get_settings()
    for_customer = from_name is not None
    # Lot 148 : e-mail À une agence immobilière française habillée Immo100 → nom, couleurs et liens d'Immo100.
    from app.services import brand

    # Lot 156 : house imposé par l'appelant (invitation Immo100 à une agence qui n'a pas encore d'espace).
    house = house or (brand.IMMO100 if not for_customer and brand.branded_email(to) else None)
    if house:
        body = brand.rebrand_links(body)
        html = brand.rebrand_links(html) if html is not None else None
    display_name = _sanitize_display_name(
        from_name if from_name is not None else ("Immo100" if house else settings.smtp_from_name))

    alternative = MIMEMultipart("alternative")
    alternative.attach(MIMEText(body, "plain", _charset="utf-8"))
    # Lot 60 : un email peut fournir sa propre version HTML (rapport mensuel, avec graphiques).
    alternative.attach(MIMEText(html if html is not None else render_html(subject, body, display_name or "Bob", for_customer,
                                                                           house=house),
                                "html", _charset="utf-8"))
    if invite:
        # Lot 102 : invitation d'agenda (Gmail, Outlook, iPhone la reconnaissent) + le fichier .ics en pièce jointe.
        from email.mime.base import MIMEBase

        from app.services.calendar_invite import ics

        calendar = ics(invite, to, settings.smtp_from_email)
        method = "CANCEL" if invite.get("cancelled") else "REQUEST"
        alternative.attach(MIMEText(calendar, "calendar", _charset="utf-8"))
        alternative.get_payload()[-1].set_param("method", method)
        msg = MIMEMultipart("mixed")
        msg.attach(alternative)
        attachment = MIMEBase("application", "ics", name="invitation.ics")
        attachment.set_payload(calendar.encode("utf-8"))
        from email import encoders

        encoders.encode_base64(attachment)
        attachment.add_header("Content-Disposition", "attachment", filename="invitation.ics")
        msg.attach(attachment)
    else:
        msg = alternative
    msg["Subject"] = subject
    sender = from_address(house)
    msg["From"] = formataddr((display_name, sender), charset="utf-8") if display_name else sender
    msg["To"] = to

    clean_reply_to = _sanitize_reply_to(reply_to)
    if clean_reply_to:
        msg["Reply-To"] = clean_reply_to
    elif reply_to:
        logger.warning("Reply-To ignoré (adresse invalide) pour l'email à %s", to)

    for name, value in (extra_headers or {}).items():
        if name not in _ALLOWED_EXTRA_HEADERS or _CONTROL_CHARS.search(value or ""):
            logger.warning("En-tête %s refusé pour l'email à %s", name, to)
            continue
        msg[name] = value
    return msg


def from_address(house: str | None = None) -> str:
    """Lot 178 — adresse d'expédition : celle d'Immo100 (IMMO100_FROM_EMAIL, si le domaine est prêt chez le service
    d'envoi) pour un e-mail habillé Immo100, sinon l'adresse habituelle."""
    settings = get_settings()
    return (settings.immo100_from_email or settings.smtp_from_email) if house else settings.smtp_from_email


def send_email(
    to: str,
    subject: str,
    body: str,
    from_name: str | None = None,
    reply_to: str | None = None,
    extra_headers: dict[str, str] | None = None,
    html: str | None = None,
    invite: dict | None = None,
    house: str | None = None,
) -> bool:
    settings = get_settings()

    if (to or "").strip().lower().endswith(".invalid"):  # lot 134 : adresse en attente de confirmation, rien n'y part
        logger.info("E-mail non envoyé : adresse non confirmée")
        return False
    if not settings.smtp_host:
        logger.warning(
            "[SMTP non configuré] Email non envoyé à %s — sujet: %s — corps: %s", to, subject, body
        )
        return False

    msg = build_message(to, subject, body, from_name=from_name, reply_to=reply_to, extra_headers=extra_headers, html=html,
                        invite=invite, house=house)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
            if settings.smtp_use_tls:
                server.starttls()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            # L'enveloppe SMTP utilise toujours l'adresse brute (jamais le nom affiché).
            server.sendmail(parseaddr(msg["From"])[1] or settings.smtp_from_email, [to], msg.as_string())
        monitoring.mark("smtp_ok")  # lot 67 : état du service
        return True
    except Exception:  # noqa: BLE001 — un échec d'envoi ne doit jamais faire planter l'appelant
        monitoring.mark("smtp_fail")
        logger.exception("Échec de l'envoi d'email à %s", to)
        return False
