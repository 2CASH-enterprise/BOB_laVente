"""
Lot 92 — « Bob, votre assistant » : le commerçant parle à Bob sur le numéro AgenC'AI (contrat Bob ↔ Naomy 1.3.1,
section 4 ter ; décisions de Thérèse du 27/10).

Naomy reçoit les messages du numéro AgenC'AI ; son aiguilleur transmet à Bob ceux qui sont pour Bob
(POST /api/v1/naomy/assistant/messages). Bob répond, et envoie ses alertes, par Naomy (webhook « assistantEnvoi »,
signé avec le secret de la boutique). Rien d'autre ne change : sans interrupteur allumé (général ET boutique),
la route répond 409 et aucune alerte n'est préparée.

Règles :
- aucun nouveau coût d'IA : commandes reconnues par mots fixes, photo + légende lue sans IA, notes vocales non
  transcrites (« Écrivez-moi pour l'instant ») ;
- sur WhatsApp, seulement les alertes (vente à confirmer, client qui attend) et les réponses au commerçant ;
  le bilan du soir part par e-mail ;
- « Vendu », « Annuler » et « Bob continue » font exactement ce que font les boutons du tableau de bord (mêmes
  fonctions) ; « annuler » n'annule jamais rien sans une confirmation explicite ;
- 30 messages par boutique et par jour au plus ; une alerte qui ne peut pas partir sur WhatsApp (plafond, fenêtre
  de 24 h fermée, Naomy injoignable) part par e-mail ;
- le texte reçu est effacé dès qu'il est traité ; une image n'est gardée que si elle devient la photo d'un produit.

Lot 92b (pilote du 27/10) : un produit peut s'ajouter en deux messages. Photo seule (ou sans prix) : Bob la garde et
demande « le nom et le prix » ; texte seul avec un nom et un prix : Bob demande la photo. Le produit n'est créé qu'avec
sa photo ET son prix. Une photo jamais complétée est effacée au bout de 2 heures.
"""
import base64
import binascii
import logging
import re
import secrets
import unicodedata
import uuid
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import and_, func, or_, select, update

from app.services.naomy_bridge import NaomyError, iso, sign

logger = logging.getLogger(__name__)

KINDS = ("texte", "image", "audio", "bouton")
IMAGE_MIMES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
AUDIO_MIMES = {"audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "audio/amr"}
MAX_IMAGE = 5 * 1024 * 1024
MAX_AUDIO = 16 * 1024 * 1024
DAILY_CAP = 55  # lot 129 e (23/11, Thérèse) : 50 réponses + 5 alertes ; même plafond chez Naomy (contrat 1.7.2)
ALERT_RESERVE = 5  # lot 99 (validé le 31/10) : les 5 derniers messages du jour sont gardés pour les alertes
RESERVE_NOTICE = "\n\n(Limite de messages du jour presque atteinte : seules les alertes vous parviendront jusqu'à demain.)"
RETRY_MINUTES = [1, 5, 30]
AWAIT_MINUTES = 30
ALERT_WINDOW = timedelta(minutes=30)       # messages des clients regardés pour une alerte
PROOF_ORDER_DAYS = 7                       # une image vaut « preuve » pour une commande de moins de 7 jours
WAITING_REPEAT = timedelta(hours=12)       # une seule alerte « vous attend » par conversation et par 12 h
SUMMARY_HOUR = 20                          # bilan du soir par e-mail, heure du pays de la boutique
LIST_LINES = 5
STORE = Path(__file__).resolve().parents[1] / "var" / "assistant"
STORE_MAX_AGE = timedelta(hours=2)        # lot 92b : photo gardée en attendant son nom et son prix
PRODUCT_UPLOADS = Path(__file__).resolve().parents[1] / "static" / "uploads" / "products"

# Commandes connues (liste x-commandes-bob du contrat 1.3.1), comparées sans accents ni majuscules, sur le message
# entier ou son début (« stock robe wax »). Les plus longues d'abord.
COMMANDS = {
    "ventes a confirmer": "to_confirm", "nouveau produit": "add", "mes commandes": "orders", "mes ventes": "sales",
    "qui attend": "waiting", "mon stock": "stock", "aide bob": "help", "commandes": "orders", "reprendre": "resume",
    "annuler": "cancel", "ajouter": "add", "clients": "waiting", "ventes": "sales", "vendu": "sold", "stock": "stock",
    "pause": "pause", "aide": "help", "menu": "help",
}

# Lot 92c — menu en boutons (choix de Thérèse du 31/10, voie a) : contrat 1.3.1 inchangé). « menu », « aide »,
# « aide bob » (et tout message non compris) envoient 2 messages de 3 boutons ; le 2e part seulement après la réponse
# 200 de Naomy au 1er (statut WAITING, ref « after:<id_message_bob du 1er> »). Les commandes écrites restent valables.
MENU_1 = ("Je suis Bob, votre vendeur.",
          [("bob:menu:ventes", "📈 Mes ventes"), ("bob:menu:a-confirmer", "⏳ Ventes à confirmer"), ("bob:menu:vendu", "✅ Vendu")])
MENU_2 = ("Vos clients et vos produits. Pour ajouter un produit : envoyez sa photo, puis son nom et son prix "
          "(par exemple : Sac cabas 12000).",
          [("bob:menu:qui-attend", "👥 Qui attend"), ("bob:menu:stock", "📦 Stock"), ("bob:menu:ajouter", "📸 Ajouter")])
MENU_COMMANDS = {"ventes": "sales", "a-confirmer": "to_confirm", "vendu": "sold", "qui-attend": "waiting",
                 "stock": "stock", "ajouter": "add", "commandes": "orders"}
# Lot 117 — menu en une seule liste (contrat 1.3.3, `liste`), quand les cartes sont allumées pour la boutique.
MENU_INTRO = "Je suis Bob, votre vendeur. Que voulez-vous voir ?"
MENU_LIST = {"bouton": "Menu de Bob", "lignes": [
    {"id": "bob:menu:ventes", "titre": "📈 Mes ventes", "description": "Aujourd'hui, 7 jours, 30 jours"},
    {"id": "bob:menu:a-confirmer", "titre": "⏳ Ventes à confirmer", "description": "Les paiements à vérifier"},
    {"id": "bob:menu:vendu", "titre": "✅ Vendu", "description": "Confirmer une vente payée"},
    {"id": "bob:menu:commandes", "titre": "🧾 Commandes du jour", "description": "Toutes les commandes d'aujourd'hui"},
    {"id": "bob:menu:qui-attend", "titre": "👥 Qui attend", "description": "Les clients qui vous attendent"},
    {"id": "bob:menu:stock", "titre": "📦 Mon stock", "description": "Les ruptures en tête"},
    {"id": "bob:menu:ajouter", "titre": "📸 Ajouter un produit", "description": "Une photo, un nom, un prix"},
]}
# Lot 129 — menu du restaurant (décisions de Thérèse du 23/11) : 10 lignes, sans « Ventes à confirmer » ni « Vendu ».
RESTO_MENU_INTRO = "Je suis Bob, le serveur de votre restaurant. Que voulez-vous faire ?"
RESTO_MENU_LIST = {"bouton": "Menu de Bob", "lignes": [
    {"id": "bob:menu:commandes", "titre": "🧾 Commandes du jour", "description": "Toutes les commandes d'aujourd'hui"},
    {"id": "bob:menu:reservations", "titre": "📅 Réservations du jour", "description": "Les tables réservées aujourd'hui"},
    {"id": "bob:menu:plats", "titre": "🍽️ Plat épuisé / retour", "description": "Un plat n'est plus disponible, ou revient"},
    {"id": "bob:menu:cuisine", "titre": "🔥 Fermer / rouvrir", "description": "La cuisine, pour aujourd'hui"},
    {"id": "bob:menu:qui-attend", "titre": "👥 Qui attend", "description": "Les clients qui vous attendent"},
    {"id": "bob:menu:ventes", "titre": "📈 Mes ventes", "description": "Aujourd'hui, 7 jours, 30 jours"},
    {"id": "bob:menu:carte", "titre": "📖 Ma carte", "description": "Plats, prix et photos"},
    {"id": "bob:menu:horaires", "titre": "🕒 Mes horaires", "description": "Cuisine et réservations"},
    {"id": "bob:menu:affiches", "titre": "🖨️ Affiches et QR", "description": "Vitrine, plat du jour, QR de table"},
    {"id": "bob:menu:tableau", "titre": "💻 Tableau de bord", "description": "Tout Bob, sur téléphone ou ordinateur"},
]}
RESTO_MENU_1 = ("Je suis Bob, le serveur de votre restaurant.",
                [("bob:menu:commandes", "🧾 Commandes"), ("bob:menu:reservations", "📅 Réservations"),
                 ("bob:menu:plats", "🍽️ Plat épuisé")])
RESTO_MENU_2 = ("La cuisine et votre tableau de bord.",
                [("bob:menu:cuisine", "🔥 Fermer / rouvrir"), ("bob:menu:qui-attend", "👥 Qui attend"),
                 ("bob:menu:tableau", "💻 Tableau de bord")])
# Commandes écrites des restaurants seulement (une boutique qui écrit « carte cadeau 5000 » ajoute toujours un produit).
RESTO_COMMANDS = {
    "reservations du jour": "bookings", "reservations": "bookings", "reservation": "bookings",
    "plat epuise": "sold_out", "epuise": "sold_out", "epuisee": "sold_out", "de retour": "back", "disponible": "back",
    "dispo": "back", "plats": "dishes", "fermer la cuisine": "close", "fermer": "close", "rouvrir la cuisine": "reopen",
    "rouvrir": "reopen", "ouvrir la cuisine": "reopen", "cuisine": "kitchen", "ma carte": "page_menu", "carte": "page_menu",
    "mes horaires": "page_hours", "horaires": "page_hours", "affiches": "page_posters", "affiche": "page_posters",
    "qr": "page_posters", "tableau de bord": "dashboard", "tableau": "dashboard",
}
RESTO_KEYS = set(RESTO_COMMANDS.values())
MENU_COMMANDS.update({"reservations": "bookings", "plats": "dishes", "cuisine": "kitchen", "carte": "page_menu",
                      "horaires": "page_hours", "affiches": "page_posters", "tableau": "dashboard"})
DISH_ROWS = 10
WAITING = "WAITING"
ADD_HELP = ("Pour ajouter un produit : envoyez sa photo, puis son nom et son prix, par exemple : Sac cabas 12000.\n"
            "Vous pouvez aussi tout envoyer d'un coup, en légende de la photo.")
VOICE_REPLY = "Je ne sais pas encore écouter les notes vocales : écrivez-moi pour l'instant (par exemple « mes ventes »)."
RETURN_REPLY = "C'est noté, rien n'a changé."


# --- Petits outils ---------------------------------------------------------------------------------------------------

def assistant_on(connection) -> bool:
    from app.core.config import get_settings

    return bool(get_settings().assistant_enabled and connection is not None and connection.status == "ACTIVE"
                and connection.assistant_enabled)


def normalize(text: str | None) -> str:
    plain = unicodedata.normalize("NFKD", text or "")
    plain = "".join(c for c in plain if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def without_bob(norm: str) -> str:
    return norm[4:] if norm.startswith("bob ") else ("" if norm == "bob" else norm)


def match_command(text: str | None, restaurant: bool = False) -> tuple[str | None, str]:
    norm = without_bob(normalize(text))
    known = {**COMMANDS, **RESTO_COMMANDS} if restaurant else COMMANDS
    for phrase in sorted(known, key=len, reverse=True):
        if norm == phrase:
            return known[phrase], ""
        if norm.startswith(phrase + " "):
            return known[phrase], norm[len(phrase) + 1:]
    return None, norm


_LINK_TOKEN = re.compile(r"(connexion=)[A-Za-z0-9_\-]+")


def scrub_links(payload: dict | None) -> dict | None:
    """Lot 129 b — après l'envoi, plus de jeton de connexion dans la file (seule son empreinte est gardée ailleurs)."""
    if not payload:
        return payload
    out = dict(payload)
    if isinstance(out.get("texte"), str):
        out["texte"] = _LINK_TOKEN.sub(r"\1…", out["texte"])
    if isinstance(out.get("lien"), dict):
        out["lien"] = {**out["lien"], "url": _LINK_TOKEN.sub(r"\1…", out["lien"].get("url", ""))}
    return out


def short(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def amount(value) -> str:
    from app.services.simple_mode import _amount

    return _amount(value)


def assistant_url() -> str:
    from app.core.config import get_settings

    settings = get_settings()
    return f"https://{settings.naomy_allowed_host}{settings.naomy_allowed_path.rstrip('/')}/assistant/envoyer"


def dashboard_link(path: str = "") -> str:
    from app.core.config import get_settings

    return f"{get_settings().public_base_url.rstrip('/')}/dashboard/{path}"


def parse_caption(caption: str | None) -> tuple[str | None, Decimal | None]:
    """« Bob, Sac cabas en raphia 12000 » → (« Sac cabas en raphia », 12000). Sans IA : le dernier nombre est le prix."""
    text = " ".join((caption or "").split())
    text = re.sub(r"^\s*bob\b[\s,:;.!-]*", "", text, flags=re.IGNORECASE)
    found = re.search(r"(\d[\d\s.,]*\d|\d)\s*(?:f|fr|fcfa|cfa|xof|€|eur|euros?)?\s*\.?\s*$", text, flags=re.IGNORECASE)
    if not found:
        return (text.strip(" -:,") or None), None
    digits = found.group(1)
    if re.fullmatch(r"\d{1,3}([ .,]\d{3})+", digits):  # « 12 000 », « 12.000 », « 1,500,000 »
        digits = re.sub(r"[ .,]", "", digits)
    else:
        digits = digits.replace(" ", "").replace(",", ".")
    try:
        price = Decimal(digits)
    except InvalidOperation:
        price = None
    name = text[:found.start()].strip(" -:,")
    return (name[:255] or None), (price if price is not None and price > 0 else None)


# --- Réception (route POST /assistant/messages) ----------------------------------------------------------------------

def _decode(media: dict, kind: str) -> tuple[bytes, str]:
    mime = media.get("mime")
    raw = media.get("base64")
    allowed = IMAGE_MIMES if kind == "image" else AUDIO_MIMES
    if mime not in allowed or not isinstance(raw, str):
        raise NaomyError(400, "requete_invalide", "media : type ou contenu invalide.")
    limit = MAX_IMAGE if kind == "image" else MAX_AUDIO
    if len(raw) > (limit * 4) // 3 + 8:
        raise NaomyError(413, "media_trop_lourd", "Média trop lourd (image 5 Mo, note vocale 16 Mo).")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise NaomyError(400, "requete_invalide", "media.base64 invalide.") from exc
    if len(data) > limit:
        raise NaomyError(413, "media_trop_lourd", "Média trop lourd (image 5 Mo, note vocale 16 Mo).")
    return data, mime


async def receive(db, connection, tenant, payload: dict, now: datetime | None = None) -> dict:
    from sqlalchemy.exc import IntegrityError

    from app.models.naomy import AssistantMessage

    now = now or datetime.now(timezone.utc)
    if not assistant_on(connection):
        raise NaomyError(409, "assistant_eteint", "L'assistant de Bob n'est pas activé pour cette boutique.")
    allowed = {"id_message", "recu_le", "type", "texte", "bouton_id", "reponse_a", "media"}
    wa_id, kind, text, button = payload.get("id_message"), payload.get("type"), payload.get("texte"), payload.get("bouton_id")
    if not (set(payload) <= allowed and isinstance(wa_id, str) and 0 < len(wa_id) <= 128 and kind in KINDS
            and isinstance(payload.get("recu_le"), str) and (text is None or (isinstance(text, str) and len(text) <= 4096))
            and (button is None or (isinstance(button, str) and button.startswith("bob:") and len(button) <= 256))
            and (payload.get("reponse_a") is None or (isinstance(payload.get("reponse_a"), str) and len(payload["reponse_a"]) <= 128))
            and (payload.get("media") is None or isinstance(payload.get("media"), dict))):
        raise NaomyError(400, "requete_invalide", "Message attendu au format MessageCommercant (contrat 1.3.1).")
    if kind == "bouton" and not button:
        raise NaomyError(400, "requete_invalide", "bouton_id attendu (préfixe bob:).")
    if kind == "texte" and not (text or "").strip():
        raise NaomyError(400, "requete_invalide", "texte attendu.")
    if kind in ("image", "audio") and not payload.get("media"):
        raise NaomyError(400, "requete_invalide", "media attendu.")
    existing = (await db.execute(select(AssistantMessage.id).where(AssistantMessage.connection_id == connection.id,
                                                                   AssistantMessage.wa_message_id == wa_id))).first()
    if existing:
        return {"id_message": wa_id, "statut": "deja_recu"}
    media_path = None
    if kind in ("image", "audio"):
        data, mime = _decode(payload["media"], kind)
        if kind == "image":  # gardée hors du site, seulement le temps du traitement
            STORE.mkdir(parents=True, exist_ok=True)
            target = STORE / f"{uuid.uuid4().hex}.{IMAGE_MIMES[mime]}"
            target.write_bytes(data)
            media_path = target.name
        del data
    message = AssistantMessage(id=uuid.uuid4(), tenant_id=tenant.id, connection_id=connection.id, wa_message_id=wa_id,
                               kind=kind, text=text, button_id=button, media_path=media_path, status="RECEIVED",
                               received_at=now)
    db.add(message)
    try:
        await db.commit()
    except IntegrityError:  # même message reçu deux fois en même temps
        await db.rollback()
        _remove(media_path)
        return {"id_message": wa_id, "statut": "deja_recu"}
    schedule(message.id)
    return {"id_message": wa_id, "statut": "recu"}


def schedule(message_id) -> None:
    """Traitement tout de suite par le worker ; à défaut, la tâche de chaque minute s'en charge."""
    try:
        from app.workers.assistant import process_assistant_message_task

        process_assistant_message_task.delay(str(message_id))
    except Exception:  # noqa: BLE001
        logger.info("Message de l'assistant laissé à la tâche de chaque minute")


def _remove(name: str | None) -> None:
    if name:
        try:
            (STORE / Path(name).name).unlink(missing_ok=True)
        except OSError:
            pass


# --- Réponses et alertes : file d'envoi ------------------------------------------------------------------------------

def queue(db, connection, text: str, buttons: list[tuple[str, str]] | None = None, kind: str = "REPLY",
          ref: str | None = None, awaiting: str | None = None, fallback_subject: str | None = None,
          now: datetime | None = None, image: bytes | None = None, liste: dict | None = None, lien: dict | None = None):
    from app.models.naomy import AssistantOutbox

    now = now or datetime.now(timezone.utc)
    message_id = "bob_" + secrets.token_hex(12)
    text = text.strip()
    if len(text) > 1024:
        text = text[:1023].rstrip() + "…"
    payload = {"boutique_id": str(connection.tenant_id), "id_message_bob": message_id, "texte": text}
    if lien:  # lot 129 b (1.7.1) : un bouton « Ouvrir … » ; jamais avec des boutons, une liste ni une image
        payload["lien"] = {"titre": short(lien["titre"], 20), "url": lien["url"][:2000]}
    elif liste:  # lot 117 (1.3.3) : jamais avec des boutons ni une image
        payload["liste"] = {"bouton": short(liste["bouton"], 20), "lignes": [
            {"id": line["id"][:200], "titre": short(line["titre"], 24),
             **({"description": short(line["description"], 72)} if line.get("description") else {})}
            for line in liste["lignes"][:10]]}
    elif buttons:
        payload["boutons"] = [{"id": bid[:256], "titre": short(title, 20)} for bid, title in buttons[:3]]
    if image and not liste and not lien and len(image) <= MAX_IMAGE:  # lot 117 : carte en image, déposée chez WhatsApp par Naomy
        import base64

        payload["image_png"] = base64.b64encode(image).decode()
    if awaiting:
        payload["attend_reponse"] = True
        connection.awaiting, connection.awaiting_until = awaiting[:400], now + timedelta(minutes=AWAIT_MINUTES)
    item = AssistantOutbox(id=uuid.uuid4(), tenant_id=connection.tenant_id, connection_id=connection.id,
                           message_id=message_id, kind=kind, ref=ref, payload=payload, fallback_subject=fallback_subject,
                           status="PENDING", attempts=0, created_at=now)
    db.add(item)
    return item


async def http_post(url: str, body: bytes, headers: dict) -> int:
    import httpx

    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        response = await client.post(url, content=body, headers=headers)
    return response.status_code


async def _sent_today(db, tenant, now) -> int:
    from app.models.naomy import AssistantOutbox
    from app.services.local_time import tenant_zone

    zone = tenant_zone(tenant)
    start = datetime.combine(now.astimezone(zone).date(), time.min, zone).astimezone(timezone.utc)
    return int((await db.execute(select(func.count(AssistantOutbox.id)).where(
        AssistantOutbox.tenant_id == tenant.id, AssistantOutbox.status == "SENT", AssistantOutbox.sent_at >= start))).scalar_one())


async def _email_fallback(item, tenant, mailer) -> bool:
    import asyncio

    if not (tenant.email or "").strip():
        return False
    subject = item.fallback_subject or "Bob : une alerte pour vous"
    body = (f"Bonjour,\n\n{item.payload.get('texte', '')}\n\nOuvrir Bob : {dashboard_link()}\n\n"
            "Ce message vous arrive par e-mail parce qu'il n'a pas pu partir sur WhatsApp.")
    try:
        return bool(await asyncio.to_thread(mailer, to=tenant.email, subject=subject, body=body))
    except Exception:  # noqa: BLE001
        return False


async def send_outbox(db, now: datetime | None = None, sender=None, mailer=None, tenant_id=None) -> dict:
    import json

    from app.models.naomy import AssistantOutbox, NaomyConnection
    from app.models.tenant import Tenant

    now = now or datetime.now(timezone.utc)
    sender = sender or http_post
    if mailer is None:
        from app.services.email_service import send_email as mailer
    report = {"sent": 0, "emailed": 0, "failed": 0, "retry": 0, "skipped": 0}
    stmt = select(AssistantOutbox).where(AssistantOutbox.status == "PENDING", or_(
        AssistantOutbox.next_attempt_at.is_(None), AssistantOutbox.next_attempt_at <= now))
    if tenant_id is not None:
        stmt = stmt.where(AssistantOutbox.tenant_id == tenant_id)
    # Lot 99 : les alertes d'abord (elles passent avant les réponses quand le plafond approche).
    from sqlalchemy import case

    due = (await db.execute(stmt.order_by(case((AssistantOutbox.kind == "ALERT", 0), else_=1), AssistantOutbox.created_at)
                            .limit(200))).scalars().all()
    url = assistant_url()
    for item in due:
        connection = await db.get(NaomyConnection, item.connection_id)
        tenant = await db.get(Tenant, item.tenant_id)

        async def give_up(error: str):
            item.last_error = error[:300]
            texted = False
            if item.kind == "ALERT" and tenant is not None:  # lot 135 : SMS au commerçant, en plus de l'e-mail
                from app.services import sms_relay

                phone = (connection.confirmation_number if connection is not None else None) or tenant.phone
                texted = await sms_relay.send(db, tenant, phone, "alert", f"alerte:{item.id}",
                                              sms_relay.merchant_text(item.payload.get("texte", "")), now,
                                              respect_quiet=False)
                report["sms"] = report.get("sms", 0) + int(texted)
            if item.kind == "ALERT" and tenant is not None and texted:
                await _email_fallback(item, tenant, mailer)
                item.status = "SMS"
            elif item.kind == "ALERT" and tenant is not None and await _email_fallback(item, tenant, mailer):
                item.status = "EMAILED"
                report["emailed"] += 1
            else:
                item.status = "FAILED"
                report["failed"] += 1

        if tenant is None or not assistant_on(connection):
            item.status, item.last_error = "SKIPPED", "Assistant éteint"
            report["skipped"] += 1
            continue
        sent_today = await _sent_today(db, tenant, now)
        if sent_today >= DAILY_CAP:
            if item.kind == "ALERT":
                await give_up("Plafond de 30 messages atteint aujourd'hui")
            else:
                item.status, item.last_error = "SKIPPED", "Plafond de 30 messages atteint aujourd'hui"
                report["skipped"] += 1
            continue
        if item.kind != "ALERT" and sent_today >= DAILY_CAP - ALERT_RESERVE:
            item.status, item.last_error = "SKIPPED", "Messages restants gardés pour les alertes"
            report["skipped"] += 1
            continue
        if item.kind != "ALERT" and sent_today == DAILY_CAP - ALERT_RESERVE - 1 and RESERVE_NOTICE not in item.payload.get("texte", ""):
            text = item.payload.get("texte", "")[:1024 - len(RESERVE_NOTICE)] + RESERVE_NOTICE  # dernière réponse du jour
            item.payload = {**item.payload, "texte": text}
        body = json.dumps(item.payload, ensure_ascii=False, separators=(",", ":")).encode()
        stamp = str(int(now.timestamp()))
        headers = {"Content-Type": "application/json", "X-Bob-Timestamp": stamp,
                   "X-Bob-Signature": sign(connection.events_secret, stamp, body), "User-Agent": "Bob-Naomy/1"}
        try:
            status = await sender(url, body, headers)
        except Exception as exc:  # noqa: BLE001
            status = None
            error = f"Naomy injoignable ({type(exc).__name__})"
        else:
            error = None if 200 <= status < 300 else f"Naomy a répondu {status}"
        item.attempts = (item.attempts or 0) + 1
        if error is None:
            item.status, item.sent_at, item.last_error = "SENT", now, None
            report["sent"] += 1
        elif status in (400, 401, 409, 413, 429) or item.attempts > len(RETRY_MINUTES):
            await give_up(error)  # 409 : fenêtre de 24 h fermée ou assistant éteint chez Naomy ; 429 : plafond de Naomy
        else:
            item.next_attempt_at, item.last_error = now + timedelta(minutes=RETRY_MINUTES[item.attempts - 1]), error
            report["retry"] += 1
    for item in due:  # lot 117 : l'image d'une carte n'est pas gardée une fois le message traité
        if item.status != "PENDING" and "image_png" in (item.payload or {}):
            item.payload = {k: v for k, v in item.payload.items() if k != "image_png"}
        if item.status != "PENDING":  # lot 129 b : le jeton d'un lien « une seule page » n'est pas gardé non plus
            item.payload = scrub_links(item.payload)
    released = await _release_waiting(db, due)
    await db.commit()
    if released:  # lot 92c : 2e message du menu, envoyé dès que le 1er est accepté
        more = await send_outbox(db, now, sender=sender, mailer=mailer, tenant_id=tenant_id)
        for key, value in more.items():
            report[key] = report.get(key, 0) + value
    return report


async def _release_waiting(db, items) -> int:
    """Message en attente d'un autre : libéré si le 1er est parti (SENT), abandonné s'il n'est jamais parti."""
    from app.models.naomy import AssistantOutbox

    released = 0
    for item in items:
        if item.status == "PENDING":
            continue  # renvoi prévu : la suite attend encore
        waiting = (await db.execute(select(AssistantOutbox).where(
            AssistantOutbox.status == WAITING, AssistantOutbox.ref == f"after:{item.message_id}"))).scalars().all()
        for follower in waiting:
            if item.status == "SENT":
                follower.status, follower.next_attempt_at = "PENDING", None
                released += 1
            else:
                follower.status, follower.last_error = "SKIPPED", "Message précédent du menu non envoyé"
    await db.flush()
    return released


# --- Actions du commerçant (mêmes fonctions que le tableau de bord) ------------------------------------------------

async def acting_user(db, tenant):
    """Le propriétaire de la boutique (à défaut un administrateur) : c'est lui qui écrit depuis son WhatsApp."""
    from sqlalchemy import case

    from app.core.security import CurrentUser
    from app.models.user import User

    user = (await db.execute(select(User).where(User.tenant_id == tenant.id, User.active.is_(True),
                                                User.role.in_(("OWNER", "ADMIN")))
                             .order_by(case((User.role == "OWNER", 0), else_=1), User.created_at))).scalars().first()
    if user is None:
        return None
    return CurrentUser(user_id=user.id, tenant_id=tenant.id, role=str(getattr(user.role, "value", user.role)))


async def _order(db, tenant, raw_id):
    from app.models.order import Order

    try:
        oid = uuid.UUID(str(raw_id))
    except ValueError:
        return None
    order = await db.get(Order, oid)
    return order if order is not None and order.tenant_id == tenant.id else None


async def _order_label(db, tenant, order) -> str:
    from app.models.customer import Customer
    from app.services.simple_mode import customer_label

    customer = await db.get(Customer, order.customer_id)
    return f"{customer_label(customer)} ({amount(order.total_amount)} {order.currency})"


async def confirm_sale(db, tenant, order_id) -> str:
    from fastapi import BackgroundTasks, HTTPException

    from app.api.orders.routes import mark_order_paid
    from app.models.order import OrderStatus

    order = await _order(db, tenant, order_id)
    if order is None:
        return "Je ne trouve pas cette vente."
    if order.status == OrderStatus.PAID:
        return "Cette vente est déjà confirmée."
    if order.status != OrderStatus.PENDING:
        return "Cette vente a été annulée : elle ne peut plus être confirmée."
    label = await _order_label(db, tenant, order)
    user = await acting_user(db, tenant)
    if user is None:
        return "Je ne trouve pas le compte du propriétaire de la boutique : confirmez la vente dans Bob."
    tasks = BackgroundTasks()
    try:
        await mark_order_paid(order.id, tasks, user, db)
    except HTTPException as exc:
        return str(exc.detail)
    await tasks()
    return f"Vente confirmée : {label}. Le reçu part chez le client."


async def cancel_sale(db, tenant, order_id) -> str:
    from fastapi import HTTPException

    from app.api.orders.routes import cancel_order_route
    from app.models.order import OrderStatus
    from app.schemas.order import OrderCancelRequest

    order = await _order(db, tenant, order_id)
    if order is None:
        return "Je ne trouve pas cette vente."
    if order.status != OrderStatus.PENDING:
        return "Cette vente n'est plus à confirmer : rien n'a changé."
    label = await _order_label(db, tenant, order)
    user = await acting_user(db, tenant)
    if user is None:
        return "Je ne trouve pas le compte du propriétaire de la boutique : annulez la vente dans Bob."
    try:
        await cancel_order_route(order.id, OrderCancelRequest(reason="Annulée depuis WhatsApp (assistant)",
                                                              notify_customer=False), user, db)
    except HTTPException as exc:
        return str(exc.detail)
    return f"Vente annulée : {label}. Les articles sont remis en stock."


async def bob_continues(db, tenant, conversation_id) -> str:
    from fastapi import HTTPException

    from app.api.conversations.routes import release_conversation
    from app.models.conversation import Conversation, ConversationStatus
    from app.models.customer import Customer
    from app.services.simple_mode import customer_label

    try:
        cid = uuid.UUID(str(conversation_id))
    except ValueError:
        return "Je ne trouve pas cette conversation."
    conversation = await db.get(Conversation, cid)
    if conversation is None or conversation.tenant_id != tenant.id:
        return "Je ne trouve pas cette conversation."
    name = customer_label(await db.get(Customer, conversation.customer_id))
    if conversation.status != ConversationStatus.WAITING_HUMAN and conversation.phone_reply_at is None:
        return f"Bob s'occupe déjà de {name}."
    user = await acting_user(db, tenant)
    if user is None:
        return "Je ne trouve pas le compte du propriétaire de la boutique : rendez la conversation à Bob dans Bob."
    try:
        await release_conversation(conversation.id, user, db)
    except HTTPException as exc:
        return str(exc.detail)
    return f"Bob reprend la conversation avec {name}."


# --- Commandes écrites -----------------------------------------------------------------------------------------------

async def _sales_text(db, tenant, now=None) -> str:
    from app.services.simple_mode import sales_summary

    s = await sales_summary(db, tenant, now=now)
    cur = s["currency"]

    def line(label, p):
        return f"{label} : {p['revenue']} {cur} ({p['sales']} vente{'s' if p['sales'] > 1 else ''})"

    text = "Vos ventes confirmées :\n" + "\n".join([line("Aujourd'hui", s["today"]), line("7 jours", s["week"]),
                                                    line("30 jours", s["month"])])
    if s["top"]:
        text += "\n\nCe qui se vend le mieux (30 jours) :\n" + "\n".join(
            f"{i}. {short(t['name'], 40)} ({t['quantity']})" for i, t in enumerate(s["top"][:3], 1))
    return text


async def _pending(db, tenant) -> list[dict]:
    from app.services.simple_mode import to_confirm_list

    return await to_confirm_list(db, tenant)


async def _orders_today(db, tenant, now) -> list[dict]:
    """Lot 117 — les commandes du jour (heure du pays), les plus récentes d'abord."""
    from app.models.customer import Customer
    from app.models.order import Order, OrderItem, OrderStatus
    from app.models.product import Product
    from app.services.simple_mode import _day_start, customer_label

    from app.services.business_type import is_restaurant

    resto = is_restaurant(tenant)
    labels = {OrderStatus.PENDING: "À confirmer", OrderStatus.PAID: "Vendue", OrderStatus.CANCELLED: "Annulée"}
    rows = (await db.execute(select(Order, Customer).join(Customer, Customer.id == Order.customer_id).where(
        Order.tenant_id == tenant.id, Order.created_at >= _day_start(tenant, now, 0)).order_by(Order.created_at.desc())
        .limit(30))).all()
    out = []
    for order, customer in rows:
        items = (await db.execute(select(OrderItem.quantity, Product.name).join(Product, Product.id == OrderItem.product_id)
                                  .where(OrderItem.order_id == order.id))).all()
        out.append({"customer": customer_label(customer), "items": " · ".join(f"{q} × {n}" for q, n in items),
                    "total": amount(order.total_amount), "value": float(order.total_amount or 0), "currency": order.currency,
                    "status": ("Annulée" if order.status == OrderStatus.CANCELLED else resto_mode(tenant, order, now))
                    if resto else labels.get(order.status, str(order.status))})
    return out


def _sale_line(o: dict) -> str:
    items = f" · {short(o['items'], 60)}" if o["items"] else ""
    return f"• {o['customer']}{items} · {o['total']} {o['currency']}"


async def handle_command(db, connection, tenant, key: str, rest: str, now) -> None:
    from app.models.product import Product
    from app.services import assistant_cards as cards
    from app.services.business_type import is_insurance
    from app.services.simple_mode import sales_summary, waiting_list

    with_cards = cards.cards_on(tenant.id)  # lot 117 : la carte en image, le texte complet dessous (repli)
    from app.services.business_type import is_restaurant

    if key in RESTO_KEYS:  # lot 129 : seulement pour un restaurant
        if is_restaurant(tenant):
            await handle_restaurant(db, connection, tenant, key, rest, now)
        else:
            send_menu(db, connection, now, tenant)
        return

    def card(build):
        return cards.safe(build) if with_cards else None

    if key == "sales":
        summary = await sales_summary(db, tenant, now=now) if with_cards else None
        queue(db, connection, await _sales_text(db, tenant, now), now=now,
              image=card(lambda: cards.sales_card(tenant, summary, now)))
    elif key == "orders":  # lot 117 : les commandes du jour
        orders = await _orders_today(db, tenant, now)
        if not orders:
            text = "Aucune commande aujourd'hui pour l'instant."
        else:
            more = f"\n… et {len(orders) - LIST_LINES} autre(s) dans Bob." if len(orders) > LIST_LINES else ""
            text = f"Commandes du jour ({len(orders)}) :\n" + "\n".join(
                f"• {o['customer']} · {o['status']} · {o['total']} {o['currency']}" for o in orders[:LIST_LINES]) + more
        from app.services.business_type import is_restaurant

        buttons = [("bob:menu:a-confirmer", "Ventes à confirmer")] \
            if not is_restaurant(tenant) and any(o["status"] == "À confirmer" for o in orders) else None
        queue(db, connection, text, buttons, now=now, image=card(lambda: cards.orders_card(tenant, orders, now)))
    elif key == "to_confirm":
        items = await _pending(db, tenant)
        if not items:
            queue(db, connection, "Aucune vente à confirmer pour l'instant.", now=now,
                  image=card(lambda: cards.pending_card(tenant, items, now)))
        else:
            more = f"\n… et {len(items) - LIST_LINES} autre(s) dans Bob." if len(items) > LIST_LINES else ""
            buttons = [(f"bob:vendu:{items[0]['order_id']}", "Vendu"), (f"bob:annuler:{items[0]['order_id']}", "Annuler")] \
                if with_cards and len(items) == 1 else ([("bob:menu:vendu", "Vendu")] if with_cards else None)
            queue(db, connection, f"Ventes à confirmer ({len(items)}) :\n" + "\n".join(_sale_line(o) for o in items[:LIST_LINES])
                  + more + "\n\nÉcrivez « vendu » pour en confirmer une.", buttons, now=now,
                  image=card(lambda: cards.pending_card(tenant, items, now)))
    elif key in ("sold", "cancel"):
        items = await _pending(db, tenant)
        verb = "vendu" if key == "sold" else "annuler"
        if not items:
            queue(db, connection, "Aucune vente à confirmer pour l'instant.", now=now)
        elif len(items) == 1:
            o = items[0]
            if key == "sold":
                queue(db, connection, f"Confirmer cette vente ?\n{_sale_line(o)}",
                      [(f"bob:vendu:{o['order_id']}", "Vendu"), ("bob:retour", "Retour")], now=now)
            else:
                queue(db, connection, f"Annuler cette vente ? Les articles reviendront en stock.\n{_sale_line(o)}",
                      [(f"bob:annuler-oui:{o['order_id']}", "Oui, annuler"), ("bob:retour", "Retour")], now=now)
        else:
            question = "Quelle vente est confirmée ?" if key == "sold" else "Quelle vente faut-il annuler ?"
            more = "\nLes autres sont dans Bob." if len(items) > 3 else ""
            queue(db, connection, question + "\n" + "\n".join(_sale_line(o) for o in items[:3]) + more,
                  [(f"bob:{verb}:{o['order_id']}", f"{o['customer']} {o['total']}") for o in items[:3]], now=now)
    elif key == "stock":
        if is_insurance(tenant):
            queue(db, connection, "Le stock ne concerne pas votre activité.", now=now)
        elif rest:
            like = f"%{rest}%"
            found = (await db.execute(select(Product).where(Product.tenant_id == tenant.id, Product.active.is_(True),
                                                            func.lower(Product.name).like(like))
                                      .order_by(Product.name).limit(5))).scalars().all()
            if not found:  # comparaison sans accents, côté Python, sur les produits actifs
                every = (await db.execute(select(Product).where(Product.tenant_id == tenant.id, Product.active.is_(True))
                                          .order_by(Product.name).limit(2000))).scalars().all()
                found = [p for p in every if rest in normalize(p.name)][:5]
            if not found:
                queue(db, connection, f"Aucun produit ne correspond à « {short(rest, 40)} ».", now=now)
            else:
                queue(db, connection, "\n".join(f"• {short(p.name, 50)} : {int(p.stock_quantity or 0)} en stock"
                                                for p in found), now=now)
        else:
            out = (await db.execute(select(Product.name).where(Product.tenant_id == tenant.id, Product.active.is_(True),
                                                               Product.stock_quantity <= 0).order_by(Product.name).limit(10))).scalars().all()
            low = (await db.execute(select(Product.name, Product.stock_quantity).where(
                Product.tenant_id == tenant.id, Product.active.is_(True), Product.stock_quantity.between(1, 2))
                .order_by(Product.stock_quantity, Product.name).limit(10))).all()
            image = card(lambda: cards.stock_card(tenant, list(out), [(n, int(q or 0)) for n, q in low], now))
            if not out and not low:
                queue(db, connection, "Tous vos produits sont en stock.", now=now, image=image)
            else:
                parts = []
                if out:
                    parts.append("Épuisés (Bob ne les propose plus) :\n" + "\n".join(f"• {short(n, 50)}" for n in out))
                if low:
                    parts.append("Bientôt épuisés :\n" + "\n".join(f"• {short(n, 50)} : {q}" for n, q in low))
                queue(db, connection, "\n\n".join(parts) + "\n\nPour un produit : « stock robe ».", now=now, image=image)
    elif key in ("waiting", "resume"):
        items = await waiting_list(db, tenant)
        if not items:
            queue(db, connection, "Personne ne vous attend : Bob s'occupe de tous vos clients.", now=now,
                  image=card(lambda: cards.waiting_card(tenant, items, now)))
        else:
            lines = "\n".join(f"• {w['name']} : « {short(w['last_message'], 80)} »" if w["last_message"] else f"• {w['name']}"
                              for w in items[:LIST_LINES])
            buttons = [(f"bob:continue:{w['conversation_id']}", f"Bob : {w['name']}") for w in items[:3]]
            queue(db, connection, f"Clients qui vous attendent ({len(items)}) :\n{lines}\n\n"
                  f"Répondez-leur dans Bob : {dashboard_link('?tab=conversations')}\n"
                  "Ou laissez Bob continuer avec l'un d'eux :", buttons, now=now,
                  image=card(lambda: cards.waiting_card(tenant, items, now)))
    elif key == "add":
        queue(db, connection, ADD_HELP, now=now)
    elif key == "pause":
        queue(db, connection, "Pour arrêter Bob avec un client, répondez-lui vous-même : Bob s'arrête sur cette "
                              "conversation. Écrivez « reprendre » pour lui rendre la main.", now=now)
    else:
        send_menu(db, connection, now, tenant)


def send_menu(db, connection, now, tenant=None) -> None:
    """Lot 92c : les 2 messages du menu ; le 2e attend que le 1er soit accepté par Naomy (200).
    Lot 117 : cartes allumées pour la boutique → une seule liste (contrat 1.3.3). Lot 129 : menu du restaurant."""
    from app.services.assistant_cards import cards_on
    from app.services.business_type import is_restaurant

    resto = tenant is not None and is_restaurant(tenant)
    if cards_on(connection.tenant_id):
        queue(db, connection, RESTO_MENU_INTRO if resto else MENU_INTRO, now=now,
              liste=RESTO_MENU_LIST if resto else MENU_LIST)
        return
    one, two = (RESTO_MENU_1, RESTO_MENU_2) if resto else (MENU_1, MENU_2)
    first = queue(db, connection, one[0], one[1], now=now)
    second = queue(db, connection, two[0], two[1], now=now)
    second.status, second.ref = WAITING, f"after:{first.message_id}"
    second.created_at = first.created_at + timedelta(microseconds=1)  # ordre garanti dans la file


# --- Lot 129 : le restaurant depuis WhatsApp ---------------------------------------------------------------------------

def resto_mode(tenant, order, now) -> str:
    """« Livraison · Cocody », « À emporter », « Table 7 », suivi de « pour 20 h 30 » si commandée pour plus tard."""
    mode = {"DELIVERY": "Livraison" + (f" · {order.delivery_area}" if order.delivery_area else ""),
            "PICKUP": "À emporter",
            "DINE_IN": f"Table {order.table_number}" if order.table_number else "Sur place"}.get(order.fulfillment or "", "Commande")
    if order.scheduled_for:
        mode += f" · pour {_when(tenant, order.scheduled_for, now)}"
    return mode


def _when(tenant, moment, now) -> str:
    """« 20 h 30 » aujourd'hui, sinon « mardi 24 novembre à 20 h 30 » (heure du restaurant)."""
    from app.services.local_time import as_utc, format_local, tenant_zone

    zone = tenant_zone(tenant)
    local = as_utc(moment).astimezone(zone)
    if local.date() == as_utc(now).astimezone(zone).date():
        return f"{local.hour} h {local.minute:02d}" if local.minute else f"{local.hour} h"
    return format_local(moment, zone)


def _dish_off(product, tenant, now) -> bool:
    from app.services.bob_pause import local_today

    return (product.sheet or {}).get("unavailable_on") == local_today(tenant, now).isoformat()


async def _dishes(db, tenant, now) -> list:
    from app.models.product import Product

    rows = (await db.execute(select(Product).where(Product.tenant_id == tenant.id, Product.active.is_(True))
                             .order_by(Product.name).limit(500))).scalars().all()
    return sorted(rows, key=lambda p: (not _dish_off(p, tenant, now), normalize(p.name)))


async def _dish(db, tenant, raw_id):
    from app.models.product import Product

    try:
        product_id = uuid.UUID(str(raw_id))
    except ValueError:
        return None
    product = await db.get(Product, product_id)
    return product if product is not None and product.tenant_id == tenant.id and product.active else None


async def _find_dishes(db, tenant, words: str, now) -> list:
    return [p for p in await _dishes(db, tenant, now) if words in normalize(p.name)][:5]


def _toggle_dish(db, connection, tenant, product, off: bool, now) -> None:
    from app.services.restaurant import set_unavailable_today

    set_unavailable_today(product, tenant, off, now)
    name = short(product.name, 60)
    if off:
        queue(db, connection, f"C'est noté : « {name} » est épuisé pour aujourd'hui. Bob ne le propose plus ; "
                              "il revient automatiquement demain.", [(f"bob:plat-on:{product.id}", "Le remettre")], now=now)
    else:
        queue(db, connection, f"« {name} » est de nouveau disponible : Bob le propose à vos clients.",
              [(f"bob:plat-off:{product.id}", "Épuisé finalement")], now=now)


def _set_kitchen(db, connection, tenant, closed: bool, now) -> None:
    from app.services import restaurant

    restaurant.set_kitchen_closed(tenant, closed, now)
    if closed:
        when = restaurant.next_opening(tenant, now)
        later = f" Bob propose à vos clients de commander pour {restaurant.opening_text(when, now)}." if when else ""
        queue(db, connection, "C'est fait : la cuisine est fermée pour aujourd'hui, Bob ne prend plus de commande "
                              f"pour ce soir.{later} Elle rouvre automatiquement demain ; les réservations de table restent "
                              "ouvertes.", [("bob:cuisine-rouvrir", "Rouvrir")], now=now)
    else:
        hours = " dans vos horaires" if getattr(tenant, "kitchen_hours", None) else ""
        queue(db, connection, f"La cuisine est rouverte : Bob reprend les commandes{hours}.", now=now)


async def _bookings_today(db, tenant, now) -> list[dict]:
    from app.models.appointment_request import STATUS_CONFIRMED, AppointmentRequest
    from app.models.customer import Customer
    from app.services.simple_mode import _day_start, customer_label

    start = _day_start(tenant, now, 0)
    rows = (await db.execute(select(AppointmentRequest, Customer).join(Customer, Customer.id == AppointmentRequest.customer_id)
                             .where(AppointmentRequest.tenant_id == tenant.id, AppointmentRequest.kind == "TABLE",
                                    AppointmentRequest.status == STATUS_CONFIRMED,
                                    AppointmentRequest.scheduled_at >= start,
                                    AppointmentRequest.scheduled_at < start + timedelta(days=1))
                             .order_by(AppointmentRequest.scheduled_at).limit(60))).all()
    return [{"time": _when(tenant, a.scheduled_at, now), "people": a.party_size or 0, "name": customer_label(c)}
            for a, c in rows]


async def handle_restaurant(db, connection, tenant, key: str, rest: str, now) -> None:
    from app.services import restaurant

    if key == "bookings":
        items = await _bookings_today(db, tenant, now)
        if not items:
            queue(db, connection, "Aucune table réservée aujourd'hui pour l'instant.", now=now)
            return
        people = sum(i["people"] for i in items)
        more = f"\n… et {len(items) - 8} autre(s) : {dashboard_link('?tab=appointments')}" if len(items) > 8 else ""
        queue(db, connection, f"Réservations du jour ({len(items)} table{'s' if len(items) > 1 else ''}, {people} "
                              f"personne{'s' if people > 1 else ''}) :\n"
              + "\n".join(f"• {i['time']} · {i['people']} pers. · {i['name']}" for i in items[:8]) + more, now=now)
    elif key in ("sold_out", "back") and rest:
        found = await _find_dishes(db, tenant, rest, now)
        if not found:
            queue(db, connection, f"Aucun plat ne correspond à « {short(rest, 40)} ». Touchez « Plat épuisé / retour » "
                                  "dans mon menu pour voir vos plats.", now=now)
        elif len(found) == 1:
            _toggle_dish(db, connection, tenant, found[0], key == "sold_out", now)
        else:
            action = "plat-off" if key == "sold_out" else "plat-on"
            queue(db, connection, "Lequel ?", [(f"bob:{action}:{p.id}", p.name) for p in found[:3]], now=now)
    elif key in ("dishes", "sold_out", "back"):
        from app.services.assistant_cards import cards_on

        dishes = await _dishes(db, tenant, now)
        if not dishes:
            queue(db, connection, "Votre carte est vide. Ajoutez un plat : envoyez sa photo, puis son nom et son prix "
                                  "(par exemple : Poulet braisé 3500).", now=now)
            return
        hint = (f"\nVous avez {len(dishes)} plats : pour un autre, écrivez « épuisé » suivi de son nom "
                "(par exemple « épuisé poulet »), ou « de retour poulet »." if len(dishes) > DISH_ROWS else "")
        if cards_on(connection.tenant_id):
            queue(db, connection, "Touchez un plat pour le dire épuisé aujourd'hui, ou pour le remettre." + hint, now=now,
                  liste={"bouton": "Mes plats", "lignes": [
                      {"id": f"bob:plat:{p.id}", "titre": p.name,
                       "description": "Épuisé aujourd'hui · toucher pour le remettre" if _dish_off(p, tenant, now)
                       else "Disponible · toucher s'il est épuisé"} for p in dishes[:DISH_ROWS]]})
        else:
            off = [p.name for p in dishes if _dish_off(p, tenant, now)]
            queue(db, connection, (("Épuisés aujourd'hui : " + ", ".join(off) + ".\n") if off else "")
                  + "Écrivez « épuisé » suivi du nom d'un plat (par exemple « épuisé poulet »), ou « de retour » "
                    "pour le remettre.", now=now)
    elif key in ("kitchen", "close"):
        if restaurant.kitchen_closed_today(tenant, now):
            queue(db, connection, "La cuisine est fermée pour aujourd'hui : Bob ne prend pas de commande pour ce soir. "
                                  "La rouvrir ?", [("bob:cuisine-rouvrir", "Rouvrir"), ("bob:retour", "Retour")], now=now)
        else:
            state = "prend les commandes en ce moment" if restaurant.kitchen_open(tenant, now) else "est fermée en ce moment (horaires)"
            queue(db, connection, f"La cuisine {state}. La fermer pour le reste de la journée ? Elle rouvrira "
                                  "automatiquement demain.", [("bob:cuisine-fermer", "Fermer ce soir"), ("bob:retour", "Retour")],
                  now=now)
    elif key == "reopen":
        if restaurant.kitchen_closed_today(tenant, now):
            _set_kitchen(db, connection, tenant, False, now)
        else:
            queue(db, connection, "La cuisine n'est pas fermée aujourd'hui : rien n'a changé.", now=now)
    elif key in PAGE_KEYS:
        await _send_page(db, connection, tenant, PAGE_KEYS[key], now)
    elif key == "dashboard":  # décision de Thérèse (23/11) : juste le lien, connexion habituelle
        text = "💻 Votre tableau de bord complet, avec votre e-mail et votre mot de passe. Astuce : ajoutez-le à l'écran " \
               "d'accueil de votre téléphone."
        _send_link(db, connection, text, "Tableau de bord", dashboard_link(), now)


PAGE_KEYS = {"page_menu": "carte", "page_hours": "horaires", "page_posters": "affiches"}
# Repli (compte en double vérification, trop de liens aujourd'hui) : la page du tableau de bord, connexion habituelle.
PAGE_FALLBACK = {"carte": "?tab=products", "horaires": "?tab=bob", "affiches": "?tab=products"}


def _send_link(db, connection, text: str, button: str, url: str, now) -> None:
    from app.services.assistant_cards import cards_on

    if cards_on(connection.tenant_id, "assistant_link_buttons"):  # contrat 1.7.1 : bouton « Ouvrir … » envoyé par Naomy
        queue(db, connection, text, now=now, lien={"titre": button, "url": url})
    else:
        queue(db, connection, f"{text}\n{url}", now=now)


async def _send_page(db, connection, tenant, name: str, now) -> None:
    """Lot 129 b — le lien « une seule page » (usage unique, 15 minutes), sinon la page du tableau de bord."""
    from app.services import page_links

    spec = page_links.PAGES[name]
    url = await page_links.create(db, tenant, name, now)
    if url is None:
        _send_link(db, connection, spec["text"] + " Connectez-vous avec votre e-mail et votre mot de passe.",
                   spec["button"], dashboard_link(PAGE_FALLBACK[name]), now)
    else:
        _send_link(db, connection, spec["text"] + " Le lien s'ouvre sans mot de passe, une seule fois, pendant 15 minutes.",
                   spec["button"], url, now)


# --- Photo avec légende : nouveau produit, sans IA ---------------------------------------------------------------------

PHOTO_ASK = "J'ai votre photo. Quel est le nom et le prix ? Par exemple : Sac cabas 12000"
PRICE_MISSING = "Il me manque le prix : écrivez le nom puis le prix, par exemple : Sac cabas 12000"


def _awaiting(connection, now) -> str | None:
    until = connection.awaiting_until
    if until is not None and until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return connection.awaiting if connection.awaiting and until is not None and until >= now else None


def _kept_photo(awaiting: str | None) -> tuple[str | None, str | None]:
    """« photo:<fichier>|<nom> » → (fichier, nom)."""
    if not awaiting or not awaiting.startswith("photo:"):
        return None, None
    name_part = awaiting[6:].split("|", 1)
    return Path(name_part[0]).name or None, (name_part[1] if len(name_part) > 1 and name_part[1] else None)


def _draft(awaiting: str | None) -> tuple[str | None, Decimal | None]:
    """« draft:<prix>:<nom> » → (nom, prix)."""
    if not awaiting or not awaiting.startswith("draft:"):
        return None, None
    price, _, name = awaiting[6:].partition(":")
    try:
        return (name or None), Decimal(price)
    except InvalidOperation:
        return None, None


async def create_product(db, connection, tenant, name: str, price: Decimal, photo: str | None, now) -> None:
    """Crée le produit avec sa photo (gardée hors du site), puis demande le stock."""
    from app.core.config import get_settings
    from app.models.product import Product
    from app.services.photo_studio import reset_for_new_source
    from app.services.plan_limits import FREEMIUM_MAX_PRODUCTS, remaining_product_slots

    connection.awaiting = connection.awaiting_until = None
    remaining = await remaining_product_slots(db, tenant.id, tenant.is_paid)
    if remaining is not None and remaining <= 0:
        _remove(photo)
        queue(db, connection, f"La formule gratuite est limitée à {FREEMIUM_MAX_PRODUCTS} produits : passez à une "
                              f"formule payante pour en ajouter. {dashboard_link('?tab=settings')}", now=now)
        return
    source = STORE / Path(photo or "").name
    if not photo or not source.is_file():
        queue(db, connection, "La photo n'est plus là : renvoyez-la, s'il vous plaît.", now=now)
        return
    base = re.sub(r"[^A-Z0-9]+", "-", normalize(name).upper()).strip("-")[:40] or "PRODUIT"
    sku = f"{base}-{secrets.token_hex(2).upper()}"
    product = Product(id=uuid.uuid4(), tenant_id=tenant.id, sku=sku, name=name, price=price,
                      currency=tenant.currency or "XOF", stock_quantity=1, active=True)
    PRODUCT_UPLOADS.mkdir(parents=True, exist_ok=True)
    from app.services.photo_formats import sendable

    content, ext = source.read_bytes(), source.suffix.lstrip(".") or "jpg"
    try:  # lot 104 : JPEG ou PNG seulement (WhatsApp)
        content, ext = sendable(content, ext)
    except Exception:  # noqa: BLE001 — illisible : gardée telle quelle
        logger.warning("Photo du commerçant non convertie en JPEG : gardée telle quelle")
    filename = f"{uuid.uuid4().hex}.{ext}"
    (PRODUCT_UPLOADS / filename).write_bytes(content)
    _remove(photo)
    reset_for_new_source(product, f"{get_settings().public_base_url}/uploads/products/{filename}")
    product.image_status = "PENDING"  # lot 87 : fond blanc studio en arrière-plan
    db.add(product)
    await db.flush()
    queue(db, connection, f"C'est ajouté : {short(name, 60)}, {amount(price)} {product.currency}. Je prépare la photo "
                          "sur fond blanc. Il est en vente avec 1 en stock : combien en avez-vous ?",
          awaiting=f"stock:{product.id}", now=now)


async def add_product_from_photo(db, connection, tenant, message, now) -> None:
    from app.services.business_type import is_insurance

    if is_insurance(tenant):
        queue(db, connection, "L'ajout d'un produit en photo est réservé aux boutiques.", now=now)
        return
    photo = message.media_path
    message.media_path = None  # la photo suit le produit, ou reste gardée en attendant son nom et son prix
    awaiting = _awaiting(connection, now)
    name, price = parse_caption(message.text)
    if not (name and price is not None):
        draft_name, draft_price = _draft(awaiting)
        if draft_name and draft_price is not None:  # lot 92b : le nom et le prix sont arrivés avant la photo
            name, price = draft_name, draft_price
    if name and price is not None:
        old, _ = _kept_photo(awaiting)
        if old and old != photo:
            _remove(old)
        await create_product(db, connection, tenant, name, price, photo, now)
        return
    old, _ = _kept_photo(awaiting)  # une nouvelle photo remplace celle qui attendait
    if old and old != photo:
        _remove(old)
    keep = f"photo:{photo}|{name[:200]}" if name else f"photo:{photo}"
    queue(db, connection, f"J'ai la photo de « {short(name, 60)} ». Quel est son prix ? Par exemple : 12000" if name
          else PHOTO_ASK, awaiting=keep, now=now)


async def handle_awaited(db, connection, tenant, text: str | None, now) -> bool:
    """Réponse attendue (30 minutes) : stock d'un produit ajouté, ou nom et prix d'une photo gardée."""
    from app.models.product import Product

    awaiting = _awaiting(connection, now)
    if not awaiting:
        return False
    norm = without_bob(normalize(text))
    number = re.fullmatch(r"(\d{1,6})( .*)?", norm)
    if awaiting.startswith("stock:") and number:
        try:
            product = await db.get(Product, uuid.UUID(awaiting[6:]))
        except ValueError:
            product = None
        connection.awaiting = connection.awaiting_until = None
        if product is None or product.tenant_id != tenant.id:
            queue(db, connection, "Je ne retrouve pas ce produit : modifiez son stock dans Bob.", now=now)
            return True
        product.stock_quantity = int(number.group(1))
        queue(db, connection, f"C'est noté : {product.stock_quantity} en stock pour {short(product.name, 60)}.", now=now)
        return True
    if awaiting.startswith("photo:"):
        if match_command(text)[0]:
            return False  # une commande passe toujours avant ; la photo reste gardée
        photo, kept_name = _kept_photo(awaiting)
        name, price = parse_caption(text)
        name = name or kept_name
        if name and price is not None:
            await create_product(db, connection, tenant, name, price, photo, now)
        elif price is None:
            keep = f"photo:{photo}|{name[:200]}" if name else f"photo:{photo}"
            queue(db, connection, PRICE_MISSING, awaiting=keep, now=now)
        else:
            queue(db, connection, PHOTO_ASK, awaiting=awaiting, now=now)
        return True
    return False


async def offer_draft(db, connection, tenant, text: str | None, now) -> bool:
    """Lot 92b : texte seul avec un nom et un prix → Bob demande la photo (rien n'est créé sans elle)."""
    from app.services.business_type import is_insurance

    if is_insurance(tenant):
        return False
    name, price = parse_caption(text)
    if not name or price is None or not re.search(r"[a-zA-Z]{2}", normalize(name)):
        return False
    queue(db, connection, f"Ajouter « {short(name, 60)} » à {amount(price)} {tenant.currency or 'XOF'} ? "
                          "Envoyez sa photo.", awaiting=f"draft:{price}:{name[:300]}", now=now)
    return True


def clean_store(now: datetime | None = None) -> int:
    """Photos gardées et jamais complétées : effacées au bout de 2 heures."""
    now = now or datetime.now(timezone.utc)
    removed = 0
    if not STORE.is_dir():
        return 0
    for path in STORE.iterdir():
        try:
            if path.is_file() and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) < now - STORE_MAX_AGE:
                path.unlink()
                removed += 1
        except OSError:
            pass
    return removed


async def handle_button(db, connection, tenant, button: str, now) -> None:
    parts = button.split(":", 2)
    action, ref = (parts[1] if len(parts) > 1 else ""), (parts[2] if len(parts) > 2 else "")
    if action == "vendu" and ref:
        queue(db, connection, await confirm_sale(db, tenant, ref), now=now)
    elif action == "annuler" and ref:  # toujours une confirmation avant d'annuler
        order = await _order(db, tenant, ref)
        from app.models.order import OrderStatus

        if order is None or order.status != OrderStatus.PENDING:
            queue(db, connection, "Cette vente n'est plus à confirmer : rien n'a changé.", now=now)
        else:
            label = await _order_label(db, tenant, order)
            queue(db, connection, f"Annuler la vente de {label} ? Les articles reviendront en stock.",
                  [(f"bob:annuler-oui:{order.id}", "Oui, annuler"), ("bob:retour", "Retour")], now=now)
    elif action == "annuler-oui" and ref:
        queue(db, connection, await cancel_sale(db, tenant, ref), now=now)
    elif action == "continue" and ref:
        queue(db, connection, await bob_continues(db, tenant, ref), now=now)
    elif action == "retour":
        queue(db, connection, RETURN_REPLY, now=now)
    elif action == "menu" and ref in MENU_COMMANDS:  # lot 92c : les 6 boutons du menu = les commandes écrites
        await handle_command(db, connection, tenant, MENU_COMMANDS[ref], "", now)
    elif action in ("plat", "plat-off", "plat-on", "cuisine-fermer", "cuisine-rouvrir"):  # lot 129
        from app.services.business_type import is_restaurant

        if not is_restaurant(tenant):
            send_menu(db, connection, now, tenant)
        elif action.startswith("plat"):
            product = await _dish(db, tenant, ref)
            if product is None:
                queue(db, connection, "Ce plat n'est plus sur votre carte : rien n'a changé.", now=now)
            else:
                off = {"plat-off": True, "plat-on": False}.get(action, not _dish_off(product, tenant, now))
                _toggle_dish(db, connection, tenant, product, off, now)
        else:
            _set_kitchen(db, connection, tenant, action == "cuisine-fermer", now)
    else:
        send_menu(db, connection, now, tenant)


async def process(db, message_id, now: datetime | None = None) -> str:
    """Traite un message reçu (une seule fois), puis efface son texte et son image."""
    from app.models.naomy import AssistantMessage, NaomyConnection
    from app.models.tenant import Tenant

    now = now or datetime.now(timezone.utc)
    claimed = await db.execute(update(AssistantMessage).where(AssistantMessage.id == message_id,
                                                              AssistantMessage.status == "RECEIVED")
                               .values(status="WORKING"))
    await db.commit()
    if not claimed.rowcount:
        return "deja_traite"
    message = await db.get(AssistantMessage, message_id)
    await db.refresh(message)
    connection = await db.get(NaomyConnection, message.connection_id)
    tenant = await db.get(Tenant, message.tenant_id)
    outcome = "DONE"
    try:
        if tenant is None or not assistant_on(connection):
            outcome = "FAILED"
        elif message.kind == "bouton":
            await handle_button(db, connection, tenant, message.button_id or "", now)
        elif message.kind == "audio":
            queue(db, connection, VOICE_REPLY, now=now)
        elif message.kind == "image":
            await add_product_from_photo(db, connection, tenant, message, now)
        elif not await handle_awaited(db, connection, tenant, message.text, now):
            from app.services.business_type import is_restaurant

            key, rest = match_command(message.text, is_restaurant(tenant))
            if key or not await offer_draft(db, connection, tenant, message.text, now):
                await handle_command(db, connection, tenant, key or "help", rest, now)
        await db.commit()
    except Exception:  # noqa: BLE001 — un message en échec ne bloque jamais les suivants
        await db.rollback()
        logger.exception("Message de l'assistant non traité (boutique %s)", getattr(tenant, "id", None))
        outcome = "FAILED"
        message = await db.get(AssistantMessage, message_id)
        connection = await db.get(NaomyConnection, message.connection_id)
        if tenant is not None and assistant_on(connection):
            queue(db, connection, "Je n'ai pas pu traiter ce message : réessayez, ou faites-le dans Bob.", now=now)
    _remove(message.media_path)
    message.status, message.processed_at = outcome, now
    message.text = message.button_id = message.media_path = None  # rien n'est gardé
    await db.commit()
    if tenant is not None:
        await send_outbox(db, now, tenant_id=tenant.id)
    return outcome


# --- Alertes : vente à confirmer, client qui attend --------------------------------------------------------------------

async def _alert_exists(db, tenant_id, ref: str, since: datetime | None = None) -> bool:
    from app.models.naomy import AssistantOutbox

    stmt = select(AssistantOutbox.id).where(AssistantOutbox.tenant_id == tenant_id, AssistantOutbox.kind == "ALERT",
                                            AssistantOutbox.ref == ref)
    if since is not None:
        stmt = stmt.where(AssistantOutbox.created_at >= since)
    return (await db.execute(stmt.limit(1))).first() is not None


def _aware(value):
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


async def scan_alerts(db, now: datetime | None = None) -> dict:
    from app.models.conversation import Conversation, ConversationStatus, Message, MessageSender
    from app.models.customer import Customer
    from app.models.naomy import NaomyConnection
    from app.models.order import Order, OrderItem, OrderStatus
    from app.models.product import Product
    from app.models.tenant import Tenant
    from app.models.whatsapp_account import WhatsAppAccount
    from app.services.handoff_service import conversation_link
    from app.services.simple_mode import customer_label

    now = now or datetime.now(timezone.utc)
    report = {"sales": 0, "waiting": 0, "orders": 0, "appointments": 0, "booked": 0, "complaints": 0, "quotes": 0}
    from app.core.config import get_settings

    if not get_settings().assistant_enabled:
        return report
    connections = (await db.execute(select(NaomyConnection).where(NaomyConnection.status == "ACTIVE",
                                                                  NaomyConnection.assistant_enabled.is_(True)))).scalars().all()
    for connection in connections:
        tenant = await db.get(Tenant, connection.tenant_id)
        if tenant is None or not tenant.active:
            continue
        since = max(now - ALERT_WINDOW, _aware(connection.assistant_enabled_at) or now - ALERT_WINDOW)
        # Vente à confirmer : un client qui a une commande en attente envoie une image (sa preuve, le plus souvent).
        images = (await db.execute(select(Message, Conversation).join(Conversation, Conversation.id == Message.conversation_id)
                                   .where(Message.tenant_id == tenant.id, Message.sender == MessageSender.CUSTOMER,
                                          Message.message_type == "image", Message.created_at >= since)
                                   .order_by(Message.created_at))).all()
        from app.services.business_type import is_restaurant

        for _msg, conversation in ([] if is_restaurant(tenant) else images):  # lot 129 : pas de « preuve » au restaurant
            order = (await db.execute(select(Order).where(
                Order.tenant_id == tenant.id, Order.customer_id == conversation.customer_id,
                Order.status == OrderStatus.PENDING, Order.created_at >= now - timedelta(days=PROOF_ORDER_DAYS))
                .order_by(Order.created_at.desc()))).scalars().first()
            if order is None or await _alert_exists(db, tenant.id, f"vente:{order.id}"):
                continue
            customer = await db.get(Customer, order.customer_id)
            items = (await db.execute(select(OrderItem.quantity, Product.name).join(Product, Product.id == OrderItem.product_id)
                                      .where(OrderItem.order_id == order.id))).all()
            what = ", ".join(f"{q} × {short(n, 30)}" for q, n in items[:3])
            name = customer_label(customer)
            queue(db, connection,
                  f"{name} a envoyé une image pour sa commande de {amount(order.total_amount)} {order.currency}"
                  f"{f' ({what})' if what else ''} : est-ce la preuve de vente ?\nVoir : {conversation_link(conversation)}"
                  "\n\nVente confirmée ?",
                  [(f"bob:vendu:{order.id}", "Vendu"), (f"bob:annuler:{order.id}", "Annuler")], kind="ALERT",
                  ref=f"vente:{order.id}", fallback_subject=f"Vente à confirmer : {name}", now=now)
            report["sales"] += 1
        # Lot 92d — les urgences dans le fil WhatsApp (validé le 31/10) : nouvelle commande, rendez-vous à confirmer
        # (avec ses détails) ou réservé par Bob, réclamation et devis transmis (courtier).
        await _new_order_alerts(db, connection, tenant, since, now, report)
        detailed = await _appointment_alerts(db, connection, tenant, since, now, report)
        await _insurance_alerts(db, connection, tenant, since, now, report)
        # Client qui vous attend : Bob a passé la main. Lot 92d : dès le transfert, même si le dernier message du
        # client date de plus de 30 minutes ; un rendez-vous à confirmer déjà annoncé avec ses détails suffit.
        account = (await db.execute(select(WhatsAppAccount).where(WhatsAppAccount.tenant_id == tenant.id))).scalars().first()
        handed_over = select(Message.conversation_id).where(
            Message.tenant_id == tenant.id, Message.sender == MessageSender.SYSTEM,
            Message.message_type.in_(TRANSFER_TYPES), Message.created_at >= since)
        waiting = (await db.execute(select(Conversation).where(
            Conversation.tenant_id == tenant.id, Conversation.status == ConversationStatus.WAITING_HUMAN,
            or_(func.coalesce(Conversation.last_message_at, Conversation.updated_at) >= since,
                Conversation.id.in_(handed_over))))).scalars().all()
        for conversation in waiting:
            ref = f"attente:{conversation.id}"
            if conversation.id in detailed or await _alert_exists(db, tenant.id, ref, now - WAITING_REPEAT):
                continue
            customer = await db.get(Customer, conversation.customer_id)
            last = (await db.execute(select(Message.content).where(
                Message.conversation_id == conversation.id, Message.sender == MessageSender.CUSTOMER)
                .order_by(Message.created_at.desc()).limit(1))).scalar_one_or_none()
            name = customer_label(customer)
            digits = re.sub(r"\D", "", customer.whatsapp_number or "") if customer else ""
            answer = (f"https://wa.me/{digits}" if account is not None and account.coexistence_mode and digits
                      else conversation_link(conversation))
            said = f" : « {short(last, 150)} »" if last else ""
            queue(db, connection, f"{name} vous attend{said}\nRépondez-lui : {answer}\nOu laissez Bob continuer.",
                  [(f"bob:continue:{conversation.id}", "Bob continue")], kind="ALERT", ref=ref,
                  fallback_subject=f"Un client vous attend : {name}", now=now)
            report["waiting"] += 1
    await db.commit()
    return report


TRANSFER_TYPES = ("handoff", "negotiation_escalated")  # transferts de Bob (pas une reprise par un humain)


async def _new_order_alerts(db, connection, tenant, since, now, report) -> None:
    """Nouvelle commande (panier ou Bob) = vente à confirmer, tout de suite, avec Vendu / Annuler."""
    from app.models.conversation import Conversation
    from app.models.customer import Customer
    from app.models.order import Order, OrderItem, OrderStatus
    from app.models.product import Product
    from app.services.handoff_service import conversation_link
    from app.services.simple_mode import customer_label

    orders = (await db.execute(select(Order).where(Order.tenant_id == tenant.id, Order.status == OrderStatus.PENDING,
                                                   Order.created_at >= since).order_by(Order.created_at))).scalars().all()
    for order in orders:
        ref = f"commande:{order.id}"
        if await _alert_exists(db, tenant.id, ref):
            continue
        customer = await db.get(Customer, order.customer_id)
        conversation = await db.get(Conversation, order.conversation_id) if order.conversation_id else None
        items = (await db.execute(select(OrderItem.quantity, Product.name, OrderItem.variant_label)
                                  .join(Product, Product.id == OrderItem.product_id)
                                  .where(OrderItem.order_id == order.id))).all()
        what = ", ".join(f"{q} × {short(n, 30)}{f' ({v})' if v else ''}" for q, n, v in items[:3])
        mode = {"PICKUP": "retrait en boutique", "DELIVERY": "livraison"}.get(order.fulfillment or "")
        name = customer_label(customer)
        link = f"\nVoir : {conversation_link(conversation)}" if conversation is not None else ""
        from app.services.business_type import is_restaurant

        if is_restaurant(tenant):  # lot 129 : le mode, la commune ou la table, l'heure ; ni « Vendu » ni preuve
            queue(db, connection,
                  f"🍽️ Nouvelle commande — {name} : {what or 'voir le détail'}. {resto_mode(tenant, order, now)} · "
                  f"{amount(order.total_amount)} {order.currency}.{link}",
                  [(f"bob:annuler:{order.id}", "Annuler")], kind="ALERT", ref=ref,
                  fallback_subject=f"Nouvelle commande : {name}", now=now)
            report["orders"] += 1
            continue
        queue(db, connection,
              f"🛒 Nouvelle commande de {name} : {amount(order.total_amount)} {order.currency}"
              f"{f' ({what})' if what else ''}{f', {mode}' if mode else ''}.{link}\n\n"
              "Quand le paiement est reçu, touchez « Vendu ».",
              [(f"bob:vendu:{order.id}", "Vendu"), (f"bob:annuler:{order.id}", "Annuler")], kind="ALERT", ref=ref,
              fallback_subject=f"Nouvelle commande : {name}", now=now)
        report["orders"] += 1


async def _appointment_alerts(db, connection, tenant, since, now, report) -> set:
    """Rendez-vous à confirmer (demande transmise) avec ses détails ; rendez-vous réservé par Bob, pour information."""
    from app.models.appointment_request import APPOINTMENT_KINDS, STATUS_CONFIRMED, STATUS_REQUESTED, AppointmentRequest
    from app.models.conversation import Conversation
    from app.models.customer import Customer
    from app.services.handoff_service import conversation_link
    from app.services.local_time import format_local, tenant_zone
    from app.services.simple_mode import customer_label

    detailed = set()
    rows = (await db.execute(select(AppointmentRequest).where(
        AppointmentRequest.tenant_id == tenant.id,
        or_(and_(AppointmentRequest.status == STATUS_REQUESTED, AppointmentRequest.created_at >= since),
            and_(AppointmentRequest.status == STATUS_CONFIRMED, AppointmentRequest.confirmed_by == "BOB",
                 AppointmentRequest.confirmed_at >= since))).order_by(AppointmentRequest.created_at))).scalars().all()
    for appointment in rows:
        booked = appointment.status == STATUS_CONFIRMED
        ref = f"{'rdvok' if booked else 'rdv'}:{appointment.id}"
        if await _alert_exists(db, tenant.id, ref):
            if not booked:
                detailed.add(appointment.conversation_id)
            continue
        customer = await db.get(Customer, appointment.customer_id)
        conversation = await db.get(Conversation, appointment.conversation_id)
        name = customer_label(customer)
        what = " — ".join(p for p in (APPOINTMENT_KINDS.get(appointment.kind, appointment.kind), appointment.vehicle_label) if p)
        link = f"\nVoir : {conversation_link(conversation)}" if conversation is not None else ""
        if appointment.kind == "TABLE":  # lot 129 : une table, avec le nombre de personnes
            people = appointment.party_size or 0
            group = f"{people} personne{'s' if people > 1 else ''}" if people else "une table"
            if booked:
                queue(db, connection, f"📅 Table réservée par Bob : {group}, "
                                      f"{format_local(appointment.scheduled_at, tenant_zone(tenant))}, au nom de {name}.{link}",
                      kind="ALERT", ref=ref, fallback_subject=f"Table réservée : {name}", now=now)
                report["booked"] += 1
            else:
                queue(db, connection, f"📅 Demande de table à confirmer : {group}, de la part de {name} — "
                                      f"{short(appointment.availability or '', 120) or 'voir la conversation'}.{link}\n"
                                      "Confirmez-lui, ou laissez Bob continuer.",
                      [(f"bob:continue:{appointment.conversation_id}", "Bob continue")], kind="ALERT", ref=ref,
                      fallback_subject=f"Table à confirmer : {name}", now=now)
                detailed.add(appointment.conversation_id)
                report["appointments"] += 1
            continue
        if booked:
            queue(db, connection, f"📅 Rendez-vous réservé par Bob : {what}, avec {name}, le "
                                  f"{format_local(appointment.scheduled_at, tenant_zone(tenant))}.{link}",
                  kind="ALERT", ref=ref, fallback_subject=f"Rendez-vous réservé : {name}", now=now)
            report["booked"] += 1
        else:
            queue(db, connection, f"📅 Rendez-vous à confirmer : {what}, demandé par {name} — disponibilités : "
                                  f"{short(appointment.availability, 120)}.{link}\nConfirmez-lui l'heure, ou laissez Bob continuer.",
                  [(f"bob:continue:{appointment.conversation_id}", "Bob continue")], kind="ALERT", ref=ref,
                  fallback_subject=f"Rendez-vous à confirmer : {name}", now=now)
            detailed.add(appointment.conversation_id)
            report["appointments"] += 1
    return detailed


async def _insurance_alerts(db, connection, tenant, since, now, report) -> None:
    """Courtier : réclamation reçue (délai légal) et demande de devis transmise au cabinet."""
    from app.models.conversation import Conversation
    from app.models.customer import Customer
    from app.models.insurance_complaint import InsuranceComplaint
    from app.models.quote_request import QuoteRequest
    from app.services import insurance
    from app.services.business_type import is_insurance
    from app.services.handoff_service import conversation_link
    from app.services.simple_mode import customer_label

    if not is_insurance(tenant):
        return
    for complaint in (await db.execute(select(InsuranceComplaint).where(
            InsuranceComplaint.tenant_id == tenant.id, InsuranceComplaint.received_at >= since))).scalars().all():
        ref = f"reclamation:{complaint.id}"
        if await _alert_exists(db, tenant.id, ref):
            continue
        customer = await db.get(Customer, complaint.customer_id) if complaint.customer_id else None
        conversation = await db.get(Conversation, complaint.conversation_id) if complaint.conversation_id else None
        name = customer_label(customer) if customer is not None else "Un client"
        due = f" Réponse attendue avant le {complaint.due_on.strftime('%d/%m/%Y')}." if complaint.due_on else ""
        link = f"\nVoir : {conversation_link(conversation)}" if conversation is not None else ""
        queue(db, connection, f"⚠️ Réclamation {complaint.reference} de {name} : « {short(complaint.subject, 150)} ».{due}{link}",
              kind="ALERT", ref=ref, fallback_subject=f"Réclamation {complaint.reference} : {name}", now=now)
        report["complaints"] += 1
    for request in (await db.execute(select(QuoteRequest).where(
            QuoteRequest.tenant_id == tenant.id, QuoteRequest.status == insurance.STATUS_SUBMITTED,
            QuoteRequest.submitted_at >= since))).scalars().all():
        ref = f"devis:{request.id}"
        if await _alert_exists(db, tenant.id, ref):
            continue
        customer = await db.get(Customer, request.customer_id)
        conversation = await db.get(Conversation, request.conversation_id) if request.conversation_id else None
        name = customer_label(customer)
        link = f"\nVoir : {conversation_link(conversation)}" if conversation is not None else ""
        queue(db, connection, f"📝 Demande de devis transmise : {insurance.branch_label(request.branch)}, pour {name}.{link}",
              kind="ALERT", ref=ref, fallback_subject=f"Demande de devis : {name}", now=now)
        report["quotes"] += 1


# --- Bilan du soir, par e-mail -----------------------------------------------------------------------------------------

def summary_email(tenant, home: dict, day_label: str) -> tuple[str, str]:
    t = home["today"]
    cur = home["currency"]
    sales = f"{t['sales']} vente{'s' if t['sales'] > 1 else ''}"
    lines = [f"- {t['customers']} client{'s' if t['customers'] > 1 else ''} servi{'s' if t['customers'] > 1 else ''} par Bob",
             f"- {sales} confirmée{'s' if t['sales'] > 1 else ''} : {t['revenue']} {cur}",
             f"- {home['to_confirm']} vente{'s' if home['to_confirm'] > 1 else ''} à confirmer",
             f"- {home['waiting']} client{'s' if home['waiting'] > 1 else ''} qui vous attend{'ent' if home['waiting'] > 1 else ''}"]
    if home["out_of_stock"]:
        lines.append("- Plus en stock : " + ", ".join(home["out_of_stock"]))
    body = (f"Bonsoir,\n\nVotre journée avec Bob, {day_label} :\n" + "\n".join(lines)
            + f"\n\nOuvrir Bob : {dashboard_link()}\n\n"
            "Vous recevez ce bilan parce que l'assistant de Bob est activé. Pour l'arrêter : Bob, onglet Intégrations, "
            "carte « Naomy ».")
    return f"Votre journée avec Bob : {sales}, {t['revenue']} {cur}", body


async def send_summaries(db, now: datetime | None = None, mailer=None) -> dict:
    import asyncio

    from app.core.config import get_settings
    from app.models.naomy import NaomyConnection
    from app.models.tenant import Tenant
    from app.services.local_time import tenant_zone
    from app.services.simple_mode import home

    now = now or datetime.now(timezone.utc)
    report = {"sent": 0}
    if not get_settings().assistant_enabled:
        return report
    if mailer is None:
        from app.services.email_service import send_email as mailer
    connections = (await db.execute(select(NaomyConnection).where(
        NaomyConnection.status == "ACTIVE", NaomyConnection.assistant_enabled.is_(True),
        NaomyConnection.summary_enabled.is_(True)))).scalars().all()
    for connection in connections:
        tenant = await db.get(Tenant, connection.tenant_id)
        if tenant is None or not tenant.active or not (tenant.email or "").strip():
            continue
        local = now.astimezone(tenant_zone(tenant))
        if local.hour < SUMMARY_HOUR or connection.last_summary_on == local.date():
            continue
        data = await home(db, tenant, None, now)
        subject, body = summary_email(tenant, data, local.strftime("%d/%m/%Y"))
        connection.last_summary_on = local.date()  # une fois par jour, même si l'envoi échoue
        await db.commit()
        try:
            if await asyncio.to_thread(mailer, to=tenant.email, subject=subject, body=body):
                report["sent"] += 1
        except Exception:  # noqa: BLE001
            logger.warning("Bilan du soir non envoyé (boutique %s)", tenant.id)
    return report


async def tick(db, now: datetime | None = None, sender=None, mailer=None) -> dict:
    """Chaque minute : messages en retard, alertes, envois (avec renvois et repli par e-mail), bilans du soir."""
    from app.core.config import get_settings
    from app.models.naomy import AssistantMessage

    now = now or datetime.now(timezone.utc)
    report = {"processed": 0}
    stale = (await db.execute(select(AssistantMessage.id).where(
        AssistantMessage.status == "RECEIVED", AssistantMessage.received_at <= now - timedelta(seconds=20))
        .order_by(AssistantMessage.received_at).limit(50))).scalars().all()
    for mid in stale:
        await process(db, mid, now)
        report["processed"] += 1
    # Messages bloqués (arrêt du worker pendant le traitement) : repris après 10 minutes.
    await db.execute(update(AssistantMessage).where(AssistantMessage.status == "WORKING",
                                                    AssistantMessage.received_at <= now - timedelta(minutes=10))
                     .values(status="RECEIVED"))
    await db.commit()
    if get_settings().assistant_enabled:
        report["alerts"] = await scan_alerts(db, now)
    report["outbox"] = await send_outbox(db, now, sender=sender, mailer=mailer)
    report["summaries"] = await send_summaries(db, now, mailer=mailer)
    report["photos_removed"] = clean_store(now)  # lot 92b
    return report


def view_outbox_item(item) -> dict:  # pour les tests et le monitoring
    return {"id": item.message_id, "kind": item.kind, "ref": item.ref, "status": item.status, "texte": item.payload.get("texte"),
            "boutons": item.payload.get("boutons"), "attend_reponse": item.payload.get("attend_reponse", False),
            "sent_at": iso(item.sent_at)}
