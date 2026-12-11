"""
Lot 135 — relais SMS (décisions de Thérèse du 09/12) : quand un message important ne peut pas partir sur WhatsApp
(fenêtre de 20 h fermée, modèle absent, envoi par le numéro AgenC'AI refusé), Bob l'envoie par SMS avec l'API SMS
d'Orange, avant l'e-mail. Chaîne : WhatsApp → modèle approuvé → SMS → e-mail → « à appeler ».

- Messages de SERVICE seulement (commande prête, en route, livrée, paiement en attente, rappels et changements de
  rendez-vous, échéance de contrat, alertes au commerçant). Jamais de prospection.
- Textes fixes (aucune IA), un seul SMS de 160 caractères (alphabet GSM : les ê, â, ô, ç… doubleraient le coût),
  terminés par un lien qui rouvre WhatsApp avec la boutique : si le client répond, Bob reprend sur WhatsApp.
- Un SMS par moment et par objet (référence unique par boutique), jamais entre 21 h et 8 h (heure du pays) pour les
  relances et rappels, plafond par boutique et par mois, plafond de la plateforme, rien pour une démo ou une
  boutique en pause. Gratuit pendant le pilote.
- Interrupteur SMS_RELAY (vide / on / identifiants de boutiques) ; identifiants Orange dans le .env (jamais affichés).
- Journal sms_messages : moment, pays, statut, nombre de SMS — jamais le texte ni le numéro. Le texte va dans la
  conversation de la boutique (« 📱 SMS envoyé : … »).
"""
import logging
import re
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select

logger = logging.getLogger(__name__)

TOKEN_URL = "https://api.orange.com/oauth/v3/token"
SEND_URL = "https://api.orange.com/smsmessaging/v1/outbound/tel%3A%2B{sender}/requests"
MAX_CHARS = 160
QUIET_HOURS = (21, 8)  # relances et rappels : jamais de 21 h à 8 h, heure du pays

# Alphabet GSM 03.38 : base (1 caractère) et extension (2 caractères). Tout autre caractère fait passer le SMS en
# Unicode (70 caractères) : on le remplace ou on le retire.
GSM_BASIC = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                "ÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")
GSM_EXTENDED = set("^{}\\[~]|€")
_REPLACE = {"ê": "e", "ë": "e", "â": "a", "î": "i", "ï": "i", "ô": "o", "û": "u", "ç": "c", "È": "E", "Ê": "E",
            "Ë": "E", "À": "A", "Â": "A", "Î": "I", "Ï": "I", "Ô": "O", "Û": "U", "Ù": "U", "œ": "oe", "Œ": "OE",
            "’": "'", "‘": "'", "«": '"', "»": '"', "“": '"', "”": '"', "–": "-", "—": "-", "…": "...",
            " ": " ", " ": " ", "á": "a", "í": "i", "ó": "o", "ú": "u", "ÿ": "y", "·": ","}

# Textes fixes (vous, tu). {shop} en tête ; le lien est ajouté à la fin.
TEXTS = {
    "ready_PICKUP": ("{shop} : votre commande {ref} vous attend, vous pouvez venir la chercher.",
                     "{shop} : ta commande {ref} t'attend, tu peux venir la chercher."),
    "ready_DELIVERY": ("{shop} : votre commande {ref} est terminée, elle va partir en livraison.",
                       "{shop} : ta commande {ref} est terminée, elle va partir en livraison."),
    "ready_DINE_IN": ("{shop} : votre commande {ref} arrive{table}.", "{shop} : ta commande {ref} arrive{table}."),
    "shipped": ("{shop} : votre commande {ref} est en route.", "{shop} : ta commande {ref} est en route."),
    "delivered": ("{shop} : votre commande {ref} a été livrée. Merci !", "{shop} : ta commande {ref} a été livrée. Merci !"),
    "payment": ("{shop} : votre commande {ref} ({total}) attend son paiement. Payer : {pay}",
                "{shop} : ta commande {ref} ({total}) attend son paiement. Payer : {pay}"),
    "reminder": ("{shop} : rappel de votre rendez-vous {when}.", "{shop} : rappel de ton rendez-vous {when}."),
    "table": ("{shop} : votre table{party} vous attend aujourd'hui à {hour}.",
              "{shop} : ta table{party} t'attend aujourd'hui à {hour}."),
    "confirmed": ("{shop} : votre rendez-vous est confirmé {when}.", "{shop} : ton rendez-vous est confirmé {when}."),
    "cancelled": ("{shop} : votre rendez-vous {when} est annulé.", "{shop} : ton rendez-vous {when} est annulé."),
    "renewal": ("{shop} : {contract} arrive à échéance le {date}. Votre conseiller peut l'étudier avec vous.",
                "{shop} : {contract} arrive à échéance le {date}. Votre conseiller peut l'étudier avec vous."),
}
REPLY = ("Écrivez-nous : {wa}", "Écris-nous : {wa}")


def gsm(text: str) -> str:
    """Texte réduit à l'alphabet GSM (un SMS de 160 caractères, pas 70) : accents remplacés, émojis retirés."""
    out = []
    for char in text:
        char = _REPLACE.get(char, char)
        out.extend(c for c in char if c in GSM_BASIC or c in GSM_EXTENDED)
    return re.sub(r" {2,}", " ", "".join(out)).strip()


def length(text: str) -> int:
    return sum(2 if c in GSM_EXTENDED else 1 for c in text)


def fit(body: str, tail: str = "", shop: str = "") -> str:
    """Un seul SMS : le nom de la boutique raccourci d'abord, puis le corps ; le lien n'est jamais coupé."""
    body, tail, shop = gsm(body), gsm(tail), gsm(shop)
    text = f"{body} {tail}".strip()
    while length(text) > MAX_CHARS and shop and len(shop) > 12 and shop in body:
        shorter = shop[:max(12, len(shop) - (length(text) - MAX_CHARS))].rstrip()
        body, shop = body.replace(shop, shorter, 1), shorter
        text = f"{body} {tail}".strip()
    while length(text) > MAX_CHARS and body:
        body = body[:-1]
        text = f"{body.rstrip()}… {tail}".strip()
        text = gsm(text)
    return text


def render(key: str, tu: bool, wa: str | None = None, **values) -> str:
    vous, toi = TEXTS[key]
    body = (toi if tu else vous).format(**values)
    tail = (REPLY[1] if tu else REPLY[0]).format(wa=wa) if wa and key != "payment" else ""
    return fit(body, tail, values.get("shop", ""))


# ---------------------------------------------------------------- réglages

def senders() -> dict[str, str]:
    """Pays ouverts → numéro d'envoi Orange (« CI » → « 2250000 »)."""
    from app.core.config import get_settings

    out = {}
    for item in (get_settings().orange_sms_senders or "").split(","):
        code, _, number = item.partition("=")
        digits = re.sub(r"\D", "", number)
        if code.strip() and digits:
            out[code.strip().upper()] = digits
    return out


DIAL = {"CI": "225", "CM": "237", "SN": "221", "BF": "226", "ML": "223", "GN": "224", "CD": "243", "MG": "261",
        "BW": "267", "LR": "231", "GW": "245"}


def country_of(phone: str | None) -> str | None:
    """Pays d'un numéro, s'il fait partie des pays ouverts ; None sinon (aucun SMS)."""
    digits = re.sub(r"\D", "", phone or "")
    for code in senders():
        dial = DIAL.get(code)
        if dial and digits.startswith(dial) and 8 <= len(digits) - len(dial) <= 10:
            return code
    return None


def configured() -> bool:
    from app.core.config import get_settings

    s = get_settings()
    return bool(s.orange_sms_client_id and s.orange_sms_client_secret and senders())


def enabled_for(tenant, now: datetime | None = None) -> bool:
    from app.services.assistant_cards import cards_on
    from app.services.bob_pause import is_paused

    return (tenant is not None and configured() and cards_on(tenant.id, "sms_relay") and not tenant.is_demo
            and not is_paused(tenant, now))


def quiet(tenant, now: datetime) -> bool:
    from app.services.local_time import tenant_zone

    hour = now.astimezone(tenant_zone(tenant)).hour
    start, end = QUIET_HOURS
    return hour >= start or hour < end


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def used_this_month(db, tenant_id=None, now: datetime | None = None) -> int:
    from app.models.sms_message import SmsMessage

    now = now or datetime.now(timezone.utc)
    stmt = select(func.coalesce(func.sum(SmsMessage.segments), 0)).where(
        SmsMessage.status == "SENT", SmsMessage.created_at >= month_start(now))
    if tenant_id is not None:
        stmt = stmt.where(SmsMessage.tenant_id == tenant_id)
    return int((await db.execute(stmt)).scalar_one() or 0)


async def wa_link(db, tenant) -> str | None:
    """« wa.me/225… » : le numéro WhatsApp de la boutique, pour reprendre la conversation."""
    from app.models.whatsapp_account import WhatsAppAccount

    shown = (await db.execute(select(WhatsAppAccount.display_phone_number).where(
        WhatsAppAccount.tenant_id == tenant.id).limit(1))).scalar_one_or_none()
    digits = re.sub(r"\D", "", shown or "")
    return f"wa.me/{digits}" if 8 <= len(digits) <= 15 else None


# ---------------------------------------------------------------- envoi Orange

_token: dict = {"value": None, "until": 0.0}


async def _orange_token(client) -> str:
    from app.core.config import get_settings

    if _token["value"] and _token["until"] > time.time() + 60:
        return _token["value"]
    s = get_settings()
    resp = await client.post(TOKEN_URL, auth=(s.orange_sms_client_id, s.orange_sms_client_secret),
                             data={"grant_type": "client_credentials"}, headers={"Accept": "application/json"})
    resp.raise_for_status()
    data = resp.json()
    _token.update(value=data["access_token"], until=time.time() + int(data.get("expires_in", 3600)))
    return _token["value"]


async def orange_send(country: str, phone: str, text: str) -> tuple[bool, str | None]:
    """Envoie un SMS par l'API d'Orange. (envoyé, erreur courte sans donnée personnelle)."""
    import httpx

    from app.core.config import get_settings

    sender = senders()[country]
    digits = re.sub(r"\D", "", phone)
    request = {"address": f"tel:+{digits}", "senderAddress": f"tel:+{sender}",
               "outboundSMSTextMessage": {"message": text}}
    name = (get_settings().orange_sms_sender_name or "").strip()
    if name:
        request["senderName"] = name
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            token = await _orange_token(client)
            resp = await client.post(SEND_URL.format(sender=sender), json={"outboundSMSMessageRequest": request},
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            if resp.status_code == 401:
                _token.update(value=None, until=0.0)
            if 200 <= resp.status_code < 300:
                return True, None
            return False, f"Orange a répondu {resp.status_code}"
    except Exception as exc:  # noqa: BLE001 — jamais d'adresse ni de jeton dans l'erreur
        return False, f"Orange injoignable ({type(exc).__name__})"


# ---------------------------------------------------------------- le relais

async def send(db, tenant, phone: str | None, kind: str, ref: str, text: str, now: datetime | None = None,
               conversation=None, respect_quiet: bool = True, transport=None) -> bool:
    """
    Envoie un SMS de service si tout le permet. Vrai s'il est parti (ou déjà parti pour cette référence).
    Jamais d'exception : un refus laisse la place à l'e-mail.
    """
    from app.core.config import get_settings
    from app.models.sms_message import SmsMessage

    now = now or datetime.now(timezone.utc)
    if not phone or not text or not enabled_for(tenant, now):
        return False
    country = country_of(phone)
    if country is None or (respect_quiet and quiet(tenant, now)):
        return False
    row = (await db.execute(select(SmsMessage).where(SmsMessage.tenant_id == tenant.id, SmsMessage.ref == ref[:80])
                            )).scalar_one_or_none()
    if row is not None and row.status == "SENT":
        return True
    settings = get_settings()
    if await used_this_month(db, tenant.id, now) >= settings.sms_monthly_cap_per_shop \
            or await used_this_month(db, None, now) >= settings.sms_monthly_cap_total:
        logger.info("SMS non envoyé : plafond du mois atteint (boutique %s)", tenant.id)
        return False
    ok, error = await (transport or orange_send)(country, phone, text)
    if row is None:
        row = SmsMessage(id=uuid.uuid4(), tenant_id=tenant.id, ref=ref[:80], kind=kind[:24], country=country,
                         status="SENT", segments=1)
        db.add(row)
    row.status, row.error, row.created_at = ("SENT", None, now) if ok else ("FAILED", (error or "")[:200], now)
    if ok and conversation is not None:
        from app.models.conversation import Message, MessageSender

        db.add(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                       message_type="sms", content=f"📱 SMS envoyé : {text}", message_metadata={"sms": kind}))
    if not ok:
        logger.warning("SMS non envoyé (boutique %s) : %s", tenant.id, error)
    await db.flush()
    return ok


async def to_customer(db, tenant, customer, kind: str, sms_ref: str, now: datetime | None = None, conversation=None,
                      respect_quiet: bool = True, transport=None, **values) -> bool:
    """SMS au client, au numéro qu'il utilise sur WhatsApp, avec le texte fixe `kind`."""
    from app.services.address_form import uses_tu

    if customer is None or not enabled_for(tenant, now):
        return False
    key = values.pop("key", kind)
    text = render(key, uses_tu(tenant), wa=await wa_link(db, tenant), shop=tenant.name, **values)
    return await send(db, tenant, customer.whatsapp_number, kind, sms_ref, text, now, conversation, respect_quiet, transport)


def merchant_text(alert: str) -> str:
    """Alerte au commerçant : sa première ligne, puis le lien du tableau de bord."""
    from app.core.config import get_settings

    first = next((line.strip() for line in (alert or "").splitlines() if line.strip()), "Une alerte vous attend.")
    link = get_settings().public_base_url.rstrip("/").removeprefix("https://") + "/dashboard/"
    return fit(f"Bob : {first}", link)
