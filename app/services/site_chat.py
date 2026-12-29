"""
Lot 174 (29/12, maquette « Lot U » validée par Thérèse) — « Bob sur votre site » : la fenêtre de discussion que
l'agence colle sur son site. Même Bob que sur WhatsApp et au téléphone (mêmes outils, mêmes règles, même fiche client).

Décisions de Thérèse :
- le nom affiché est « Bob · l'assistant IA de {agence} » ; le premier message dit que Bob est une IA (AI Act, art. 50) ;
- le visiteur discute sans rien donner ; Bob ne demande prénom et téléphone ou e-mail qu'au moment d'une visite ou
  d'un rappel, avec une case d'accord (la fenêtre affiche le formulaire, Bob ne les redemande pas lui-même) ;
- la fenêtre ne s'ouvre jamais toute seule ; aucun cookie : le jeton du visiteur reste dans l'onglet ;
- une conversation anonyme (ni numéro, ni e-mail, ni rendez-vous) est effacée 30 jours après son dernier message.

Sécurité : la fenêtre ne répond que sur les sites autorisés par l'agence (en-tête Origin), plus agenc-ai.com et
immo100.fr pour l'essai depuis l'espace agence ; nombre de messages limité par visiteur et par adresse IP.
"""
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from sqlalchemy import delete, func, or_, select, update

from app.models.conversation import Conversation, ConversationStatus, Message, MessageSender
from app.models.customer import Customer
from app.models.site_widget import SiteWidget
from app.services import channels

PREFIX = "site:"
VISITOR_RE = re.compile(r"^[A-Za-z0-9_-]{16,32}$")
HOST_RE = re.compile(r"^(?=.{3,120}$)([a-z0-9-]{1,63}\.)+[a-z]{2,24}$")
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
OWN_HOSTS = ("agenc-ai.com", "www.agenc-ai.com", "immo100.fr", "www.immo100.fr")
MAX_ORIGINS = 5
MAX_CHARS = 1000
PER_VISITOR_HOUR, PER_IP_HOUR = 30, 120
KEEP_ANONYMOUS = timedelta(days=30)
HISTORY_LIMIT = 20
NEED_CONTACT = ("Avant d'enregistrer, le client doit laisser son prénom et un moyen de le joindre : la fenêtre lui "
                "affiche un petit formulaire sous ta réponse. Dis-lui simplement de le remplir pour confirmer, sans "
                "lui demander toi-même son numéro ni son e-mail. Rien n'est encore enregistré.")
WAITING_TEXT = "Un conseiller de l'agence a repris la conversation : il vous répond ici dès que possible."
LIMIT_TEXT = "Vous avez envoyé beaucoup de messages : je fais une courte pause. Réessayez dans un moment."
PAUSED_TEXT = "Je ne peux pas répondre pour le moment. Laissez un message à l'agence, elle vous recontactera."


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(message: Message) -> Message:
    """Heure précise (microsecondes) : l'ordre des messages de la fenêtre ne dépend pas de la base."""
    if message.created_at is None:
        message.created_at = now_utc()
    return message


def is_visitor_number(number: str | None) -> bool:
    return bool(number) and str(number).startswith(PREFIX)


def greeting(tenant) -> str:
    return (f"Bonjour, je suis Bob, l'assistant IA de {tenant.name}. Je vous réponds sur nos biens, les visites et les "
            f"estimations ; un conseiller prend le relais si besoin. Que cherchez-vous ?")


def host_of(value: str | None) -> str | None:
    if not value:
        return None
    raw = value.strip().lower()
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (parsed.hostname or "").strip(".")
    return host if HOST_RE.match(host) else None


def clean_origins(values) -> list[str]:
    out = []
    for v in values or []:
        h = host_of(str(v))
        if h and h not in out:
            out.append(h)
    return out[:MAX_ORIGINS]


def allowed(widget: SiteWidget, origin: str | None) -> bool:
    host = host_of(origin)
    return bool(host) and (host in (widget.origins or []) or host in OWN_HOSTS)


async def ensure_widget(db, tenant) -> SiteWidget:
    widget = (await db.execute(select(SiteWidget).where(SiteWidget.tenant_id == tenant.id))).scalar_one_or_none()
    if widget is None:
        widget = SiteWidget(tenant_id=tenant.id, key=secrets.token_urlsafe(9)[:12], origins=[])
        db.add(widget)
        await db.flush()
    return widget


async def live_widget(db, key: str):
    """(widget, tenant) si la fenêtre peut répondre : canal Site compris et pas coupé, agence pas en pause."""
    from app.models.tenant import Tenant
    from app.services import bob_pause

    if not key or len(key) > 16:
        return None, None
    widget = (await db.execute(select(SiteWidget).where(SiteWidget.key == key))).scalar_one_or_none()
    if widget is None:
        return None, None
    tenant = await db.get(Tenant, widget.tenant_id)
    if tenant is None or not channels.enabled(tenant, "SITE") or bob_pause.is_paused(tenant):
        return widget, None
    return widget, tenant


async def immo100_key(db, tenant_id) -> str | None:
    """Lot 175 — clé de la fenêtre pour le bouton « Discuter avec Bob » de la fiche Immo100 : seulement si l'agence a le
    canal Site (compris, pas coupé) et n'est pas en pause. La fenêtre est créée au besoin (sans site autorisé à elle)."""
    from app.models.tenant import Tenant
    from app.services import bob_pause

    tenant = await db.get(Tenant, tenant_id) if tenant_id else None
    if tenant is None or not channels.enabled(tenant, "SITE") or bob_pause.is_paused(tenant):
        return None
    widget = await ensure_widget(db, tenant)
    await db.commit()
    return widget.key


async def mark_seen(db, widget: SiteWidget, origin: str | None) -> None:
    host = host_of(origin)
    if host and host not in OWN_HOSTS:
        widget.seen_at, widget.seen_host = now_utc(), host[:120]


async def visitor_customer(db, tenant, visitor: str, create: bool = True, from_immo100: bool = False) -> Customer | None:
    if not VISITOR_RE.match(visitor or ""):
        return None
    customer = (await db.execute(select(Customer).where(Customer.tenant_id == tenant.id, Customer.site_visitor == visitor)
                                 .order_by(Customer.created_at))).scalars().first()
    if customer is None and create:
        customer = Customer(tenant_id=tenant.id, whatsapp_number=f"{PREFIX}{visitor}"[:32], site_visitor=visitor,
                            country=getattr(tenant, "country", None), acquisition_source="SITE",
                            acquisition_detail="Fiche Immo100" if from_immo100 else "Fenêtre de discussion du site")
        db.add(customer)
        await db.flush()
    return customer


async def conversation_for(db, tenant, customer: Customer, create: bool = True,
                           from_immo100: bool = False) -> Conversation | None:
    conv = (await db.execute(select(Conversation).where(
        Conversation.tenant_id == tenant.id, Conversation.customer_id == customer.id, Conversation.channel == "SITE",
        Conversation.status != ConversationStatus.CLOSED).order_by(Conversation.created_at.desc()))).scalars().first()
    if conv is None and create:
        conv = Conversation(tenant_id=tenant.id, customer_id=customer.id, channel="SITE", status=ConversationStatus.ACTIVE)
        db.add(conv)
        await db.flush()
        # Le message d'accueil affiché par la fenêtre (Bob se présente comme une IA) : gardé dans la conversation.
        db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conv.id, sender=MessageSender.AI, message_type="site",
                       content=greeting(tenant), created_at=now_utc() - timedelta(seconds=1))))
        if from_immo100:  # lot 175 : l'agence voit d'où vient la discussion (jamais montré au visiteur)
            db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conv.id, sender=MessageSender.SYSTEM,
                                  message_type="site_source", content="Discussion ouverte depuis la fiche Immo100 de l'agence.",
                                  created_at=now_utc() - timedelta(milliseconds=500))))
        await db.flush()
    return conv


def plain(text: str) -> str:
    """Le texte de Bob sans mise en forme WhatsApp (*gras*, _italique_) : la fenêtre affiche du texte brut."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text or "")
    text = re.sub(r"(?<![\w*])\*(\S[^*\n]*?)\*(?![\w*])", r"\1", text)
    return text.strip()


def present(message: Message) -> dict | None:
    """Un message tel que la fenêtre l'affiche (jamais les traces internes)."""
    meta = message.message_metadata or {}
    if message.sender == MessageSender.CUSTOMER:
        return {"id": str(message.id), "from": "me", "text": message.content, "at": message.created_at.isoformat()}
    if message.sender in (MessageSender.AI, MessageSender.HUMAN) and message.message_type in ("text", "site"):
        return {"id": str(message.id), "from": "bob" if message.sender == MessageSender.AI else "agent",
                "text": message.content, "at": message.created_at.isoformat()}
    if message.message_type == "site_cards":
        return {"id": str(message.id), "from": "bob", "cards": meta.get("cards") or [], "at": message.created_at.isoformat()}
    if message.sender == MessageSender.SYSTEM and message.message_type == "appointment_confirmed":
        return {"id": str(message.id), "from": "note", "text": message.content, "at": message.created_at.isoformat()}
    return None


async def messages_after(db, conversation: Conversation, after_id: str | None) -> list[dict]:
    """Les messages qui suivent le dernier vu par la fenêtre (repère : son identifiant), dans l'ordre."""
    rows = (await db.execute(select(Message).where(Message.conversation_id == conversation.id)
                             .order_by(Message.created_at, Message.id).limit(300))).scalars().all()
    ids = [str(m.id) for m in rows]
    if after_id and after_id in ids:
        rows = rows[ids.index(after_id) + 1:]
    return [p for p in (present(m) for m in rows) if p]


async def last_id(db, conversation: Conversation) -> str | None:
    row = (await db.execute(select(Message.id).where(Message.conversation_id == conversation.id)
                            .order_by(Message.created_at.desc(), Message.id.desc()).limit(1))).scalar_one_or_none()
    return str(row) if row else None


def _cards(images: list[dict]) -> list[dict]:
    return [{"name": (i.get("name") or "")[:120], "image": i.get("link"), "text": (i.get("card") or "")[:400]}
            for i in images if i.get("link")][:6]


async def handle(db, tenant, customer: Customer, conversation: Conversation, text: str, llm_client) -> dict:
    """Un message du visiteur → la réponse de Bob (mêmes outils et garde-fous que WhatsApp), et ce qu'il faut prévenir."""
    from app.agents.orchestrator import FAILURE_LOOP, FAILURE_OUTAGE, generate_ai_reply_detailed
    from app.services import appointment_service, plan_quota
    from app.services.business_type import is_dealership, is_real_estate
    from app.services.calendar_invite import event_for
    from app.services.finance_guard import FINANCE_MESSAGE, contains_financing_figure
    from app.services.handoff_rules import RULE_LABELS, TRANSFER_NOW, decide_turn, load_handoff_settings, outage_message, \
        transfer_message
    from app.services.handoff_service import TRANSFER_MESSAGE_TYPES, alert_emails, build_handoff_alert, \
        commercial_for_customer, conversation_link, customer_display_name, history_since_last_transfer
    from app.services.local_time import tenant_zone
    from app.services.plan_limits import is_conversation_quota_exceeded
    from app.services.prospect import build_fiche
    from app.services.real_estate import VALUATION_MESSAGE, contains_valuation_or_loan_figure, legal_guard
    from app.services.reply_cleanup import clean_ai_reply
    from app.services.strategy_service import apply_strategy

    moment = now_utc()
    incoming = _stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.CUSTOMER,
                              message_type="text", content=text))
    db.add(incoming)
    conversation.last_message_at = moment
    await db.flush()
    out = {"replies": [], "form": None, "waiting_human": False, "emails": []}

    if conversation.status == ConversationStatus.WAITING_HUMAN:
        await db.commit()
        out["waiting_human"] = True
        return out
    quota = not tenant.is_demo and await is_conversation_quota_exceeded(db, tenant.id, tenant.is_paid)
    if not quota and tenant.is_paid and not tenant.is_demo:
        quota = await plan_quota.paused(db, tenant, conversation)
    if quota or llm_client is None:
        db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.AI, message_type="text",
                       content=PAUSED_TEXT)))
        await db.commit()
        out["replies"].append({"type": "text", "text": PAUSED_TEXT})
        return out

    history = (await db.execute(select(Message).where(Message.conversation_id == conversation.id, Message.id != incoming.id)
                                .order_by(Message.created_at.desc()).limit(HISTORY_LIMIT))).scalars().all()
    history = history_since_last_transfer(list(reversed(history)))
    turn = await decide_turn(db, tenant, None)
    await apply_strategy(db, tenant.id, turn, None, business_type=tenant.business_type)
    images, bookings, notes, changes, state = [], [], [], [], {}
    if turn.mode == TRANSFER_NOW:
        conversation.status = ConversationStatus.WAITING_HUMAN
        db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                       message_type="handoff", content=f"Transfert vers un humain : Règle — {turn.rule_label}")))
        reply = transfer_message(turn.rule, tu=False)
    else:
        reply, failure = await generate_ai_reply_detailed(
            db=db, tenant=tenant, conversation=conversation, history=history, incoming_text=text, llm_client=llm_client,
            turn=turn, image_outbox=images, booking_outbox=bookings, message_outbox=notes, change_outbox=changes,
            site_state=state)
        if failure is None:
            reply = clean_ai_reply(reply)
            if is_real_estate(tenant):
                reply, removed = legal_guard(reply)
                for reason in dict.fromkeys(removed):
                    db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                                   message_type="legal_removed", content=f"Ligne retirée de la réponse de Bob : {reason}.")))
        if failure == FAILURE_LOOP:
            conversation.status = ConversationStatus.WAITING_HUMAN
            db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                           message_type="handoff", content=f"Transfert vers un humain : Règle — {RULE_LABELS['AI_LOOP']}")))
            reply = transfer_message(None, tu=False)
        elif failure == FAILURE_OUTAGE:
            reply, _ = outage_message(await load_handoff_settings(db, tenant.id), tu=False)
        elif (is_dealership(tenant) and contains_financing_figure(reply)) or (
                is_real_estate(tenant) and contains_valuation_or_loan_figure(reply)):
            db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                           message_type="finance_removed",
                           content="Réponse de Bob remplacée : elle contenait une estimation du bien ou un chiffre de crédit.")))
            reply = VALUATION_MESSAGE if is_real_estate(tenant) else FINANCE_MESSAGE
            if conversation.status != ConversationStatus.WAITING_HUMAN:
                conversation.status = ConversationStatus.WAITING_HUMAN
                db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                               message_type="handoff",
                               content=f"Transfert vers un humain : Règle — {RULE_LABELS['FINANCE_FIGURES']}")))

    reply = plain(reply)
    if reply:
        db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.AI, message_type="text",
                       content=reply)))
        out["replies"].append({"type": "text", "text": reply})
    cards = _cards(images)
    if cards:
        db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                       message_type="site_cards", content=", ".join(c["name"] for c in cards),
                       message_metadata={"cards": cards})))
        out["replies"].append({"type": "cards", "items": cards})
    zone = tenant_zone(tenant)
    commercial = await commercial_for_customer(db, customer)
    for appointment in bookings:
        confirm = appointment_service.confirmation_message(appointment, tenant.name, zone)
        db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                       message_type="appointment_confirmed", content=confirm)))
        out["replies"].append({"type": "note", "text": plain(confirm)})
        subject, body = appointment_service.booking_alert_email(
            appointment, customer_display_name(customer), zone, conversation_link(conversation),
            await build_fiche(db, tenant, customer))
        invite = await event_for(db, tenant, appointment, customer_display_name(customer), conversation_link(conversation))
        out["emails"] += alert_emails(tenant.email, commercial, subject, body, invite=invite)
    for appointment, previous in changes:
        subject, body = appointment_service.staff_change_email(
            appointment, customer_display_name(customer), zone, conversation_link(conversation), previous)
        invite = await event_for(db, tenant, appointment, customer_display_name(customer), conversation_link(conversation))
        out["emails"] += alert_emails(tenant.email, commercial, subject, body, invite=invite)
    if conversation.status == ConversationStatus.WAITING_HUMAN and conversation.human_alert_sent_at is None:
        transfer = (await db.execute(select(Message).where(
            Message.conversation_id == conversation.id, Message.sender == MessageSender.SYSTEM,
            Message.message_type.in_(TRANSFER_MESSAGE_TYPES)).order_by(Message.created_at.desc()).limit(1))).scalar_one_or_none()
        reason = transfer.content.split(" : ", 1)[-1] if transfer is not None else None
        subject, body = build_handoff_alert(customer, conversation, reason, await build_fiche(db, tenant, customer))
        out["emails"] += alert_emails(tenant.email, commercial, subject, body)
        conversation.human_alert_sent_at = now_utc()
        out["waiting_human"] = True
    if state.get("contact_needed") and not has_contact(customer):
        out["form"] = "contact"
    await db.commit()
    return out


def has_contact(customer: Customer) -> bool:
    return not is_visitor_number(customer.whatsapp_number) or bool(customer.email)


async def save_contact(db, tenant, customer: Customer, *, first_name: str, contact: str, consent: bool) -> Customer:
    """Coordonnées données dans la fenêtre, avec l'accord du visiteur ; le même client s'il a déjà écrit ou appelé."""
    from app.models.appointment_request import AppointmentRequest
    from app.services.contact_capture import valid_email
    from app.services.insurance_contracts import normalize_phone

    if not consent:
        raise ValueError("Cochez la case d'accord pour que l'agence puisse vous contacter.")
    first_name = (first_name or "").strip()[:60]
    if not first_name:
        raise ValueError("Indiquez votre prénom.")
    raw = (contact or "").strip()
    email = valid_email(raw) if "@" in raw else None
    number = None if email else normalize_phone(raw, getattr(tenant, "country", None) or "FR")
    if not email and not number:
        raise ValueError("Indiquez un numéro de téléphone ou une adresse e-mail valide.")
    moment = now_utc()
    target = customer
    if number:
        existing = (await db.execute(select(Customer).where(Customer.tenant_id == tenant.id, Customer.whatsapp_number == number,
                                                            Customer.id != customer.id))).scalars().first()
        if existing is not None:  # déjà connu (WhatsApp, appel) : une seule fiche, la conversation du site la rejoint
            await db.execute(update(Conversation).where(Conversation.customer_id == customer.id).values(customer_id=existing.id))
            await db.execute(update(AppointmentRequest).where(AppointmentRequest.customer_id == customer.id)
                             .values(customer_id=existing.id))
            existing.site_visitor = customer.site_visitor
            await db.flush()
            await db.delete(customer)
            target = existing
        else:
            customer.whatsapp_number = number
    if email and not target.email:
        target.email, target.email_source, target.email_collected_at = email, "SITE", moment
    if not target.first_name:
        target.first_name = first_name
    conv = await conversation_for(db, tenant, target, create=True)
    db.add(_stamp(Message(tenant_id=tenant.id, conversation_id=conv.id, sender=MessageSender.SYSTEM, message_type="site_contact",
                   content=f"Coordonnées laissées dans la fenêtre du site le {moment.strftime('%d/%m/%Y à %H:%M')} UTC, "
                           f"avec l'accord d'être contacté au sujet de ce projet ({'e-mail' if email else 'téléphone'}).")))
    await db.commit()
    return target


async def purge(db, now: datetime | None = None) -> int:
    """Conversations anonymes du site (ni numéro, ni e-mail, ni rendez-vous) : effacées 30 jours après le dernier message."""
    from app.models.appointment_request import AppointmentRequest

    limit = (now or now_utc()) - KEEP_ANONYMOUS
    last = (select(Conversation.customer_id, func.max(Conversation.last_message_at).label("last"))
            .group_by(Conversation.customer_id).subquery())
    rows = (await db.execute(select(Customer.id).outerjoin(last, last.c.customer_id == Customer.id).where(
        Customer.whatsapp_number.like(f"{PREFIX}%"), Customer.email.is_(None),
        or_(last.c.last.is_(None), last.c.last < limit), Customer.created_at < limit,
        ~Customer.id.in_(select(AppointmentRequest.customer_id))))).scalars().all()
    for cid in rows:
        convs = select(Conversation.id).where(Conversation.customer_id == cid)
        await db.execute(delete(Message).where(Message.conversation_id.in_(convs)))
        await db.execute(delete(Conversation).where(Conversation.customer_id == cid))
        await db.execute(delete(Customer).where(Customer.id == cid))
    await db.commit()
    return len(rows)
