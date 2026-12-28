"""
Lot 146 — relances préparées par Bob, validées par l'agent (décision du 21/12 : rien d'automatique pour l'instant).

Quatre situations, délais fixes (pas de réglage, décision du 21/12) :
  - après une estimation sans mandat : 3 jours puis 10 jours après le rendez-vous (la 2e seulement si la 1re a été
    faite ; si la relance automatique du lot 36 est déjà partie, elle compte comme la 1re) ;
  - après une visite dont l'issue n'a pas été notée : le lendemain (une issue « à relancer » garde sa relance du lot 36) ;
  - contact endormi : projet immobilier sans nouvelles depuis 60 jours (jusqu'à 1 an), une seule fois par silence ;
  - mandat qui se termine : 30 puis 7 jours avant la date de fin notée sur la fiche du bien (appel de l'agent).

Canal, recalculé au moment de l'envoi : WhatsApp si le client a écrit depuis moins de 20 h, sinon e-mail s'il a accepté
de recevoir des messages (lien de désinscription), sinon un appel à faire par l'agent SEULEMENT s'il a accepté d'être
appelé (lot 165 : accord préalable obligatoire depuis le 11/08/2026), sinon aucun canal (rien n'est proposé à
envoyer). Mandat à échéance : appel (contrat en cours). Textes fixes remplis avec la fiche (aucune IA, aucun coût).
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.models.appointment_request import (
    OUTCOME_FOLLOW_UP,
    OUTCOME_NO_SHOW,
    OUTCOME_NOT_INTERESTED,
    OUTCOME_SOLD,
    STATUS_CONFIRMED,
    AppointmentRequest,
)
from app.models.assistant import RelanceItem
from app.services.local_time import as_utc

ESTIMATION_DAYS = (3, 10)
VISIT_DAYS = 1
DORMANT_AFTER = timedelta(days=60)
DORMANT_UNTIL = timedelta(days=365)
MANDATE_DAYS = (30, 7)
SNOOZE = timedelta(days=7)
MAX_NEW_DORMANT = 20

KINDS = {"ESTIMATION": "Après une estimation", "VISITE": "Après une visite", "DORMANT": "Contact endormi",
         "MANDAT": "Mandat à échéance"}
CHANNEL_WHATSAPP, CHANNEL_EMAIL, CHANNEL_CALL = "WHATSAPP", "EMAIL", "CALL"
CHANNEL_NONE = "NONE"  # lot 165 : ni WhatsApp ouvert, ni accord e-mail, ni accord d'appel
CLOSED_OUTCOMES = (OUTCOME_SOLD, OUTCOME_NOT_INTERESTED, OUTCOME_NO_SHOW)


class RelanceError(Exception):
    pass


def _aware(value: datetime) -> datetime:
    return as_utc(value)


async def _upsert(db, tenant_id, key: str, **values) -> RelanceItem | None:
    """Crée la proposition si cette situation n'a jamais été proposée (une clé = une seule fois)."""
    exists = (await db.execute(select(RelanceItem.id).where(
        RelanceItem.tenant_id == tenant_id, RelanceItem.key == key))).scalar_one_or_none()
    if exists is not None:
        return None
    item = RelanceItem(tenant_id=tenant_id, key=key, **values)
    db.add(item)
    return item


async def _item(db, tenant_id, key: str) -> RelanceItem | None:
    return (await db.execute(select(RelanceItem).where(
        RelanceItem.tenant_id == tenant_id, RelanceItem.key == key))).scalar_one_or_none()


# --- Repérage des situations --------------------------------------------------------------------------------------

async def _estimations_and_visits(db, tenant, now: datetime) -> None:
    rows = (await db.execute(select(AppointmentRequest).where(
        AppointmentRequest.tenant_id == tenant.id, AppointmentRequest.status == STATUS_CONFIRMED,
        AppointmentRequest.kind.in_(("ESTIMATION", "VISITE")), AppointmentRequest.scheduled_at.is_not(None),
        AppointmentRequest.scheduled_at <= now - timedelta(days=VISIT_DAYS),
        AppointmentRequest.scheduled_at >= now - timedelta(days=60)))).scalars().all()
    for a in rows:
        when = _aware(a.scheduled_at)
        if a.outcome in CLOSED_OUTCOMES:
            continue
        if a.kind == "VISITE":
            if a.outcome is None:  # une issue « à relancer » a déjà sa relance (lot 36)
                await _upsert(db, tenant.id, f"VISITE:{a.id}", kind="VISITE", customer_id=a.customer_id,
                              appointment_id=a.id, product_id=a.product_id, due_at=when + timedelta(days=VISIT_DAYS))
            continue
        first_key, second_key = f"ESTIMATION:{a.id}:1", f"ESTIMATION:{a.id}:2"
        auto_done = a.followup_sent_at is not None
        if not auto_done and now >= when + timedelta(days=ESTIMATION_DAYS[0]):
            await _upsert(db, tenant.id, first_key, kind="ESTIMATION", customer_id=a.customer_id, appointment_id=a.id,
                          stage=1, due_at=when + timedelta(days=ESTIMATION_DAYS[0]))
        if now >= when + timedelta(days=ESTIMATION_DAYS[1]):
            first = await _item(db, tenant.id, first_key)
            if auto_done or (first is not None and first.status in ("SENT", "DONE")):
                await _upsert(db, tenant.id, second_key, kind="ESTIMATION", customer_id=a.customer_id,
                              appointment_id=a.id, stage=2, due_at=when + timedelta(days=ESTIMATION_DAYS[1]))


async def _last_news(db, tenant_id) -> dict:
    """Dernière nouvelle de chaque client : son dernier message, son dernier rendez-vous."""
    from app.models.conversation import Conversation, Message, MessageSender

    news: dict = {}
    for customer_id, at in (await db.execute(
            select(Conversation.customer_id, func.max(Message.created_at))
            .join(Message, Message.conversation_id == Conversation.id)
            .where(Conversation.tenant_id == tenant_id, Message.sender == MessageSender.CUSTOMER)
            .group_by(Conversation.customer_id))).all():
        if at is not None:
            news[customer_id] = _aware(at)
    for customer_id, at in (await db.execute(
            select(AppointmentRequest.customer_id, func.max(AppointmentRequest.scheduled_at))
            .where(AppointmentRequest.tenant_id == tenant_id).group_by(AppointmentRequest.customer_id))).all():
        if at is not None and (customer_id not in news or _aware(at) > news[customer_id]):
            news[customer_id] = _aware(at)
    return news


async def _dormant(db, tenant, now: datetime) -> None:
    from app.models.customer import Customer
    from app.models.prospect_profile import ProspectProfile

    profiles = (await db.execute(select(ProspectProfile).where(
        ProspectProfile.tenant_id == tenant.id, ProspectProfile.real_estate.is_not(None)))).scalars().all()
    if not profiles:
        return
    news = await _last_news(db, tenant.id)
    created = 0
    for profile in profiles:
        projects = (profile.real_estate or {}).get("projects") or {}
        if not projects:
            continue
        stamps = [news.get(profile.customer_id)]
        for data in projects.values():
            try:
                stamps.append(_aware(datetime.fromisoformat(data["updated_at"])) if data.get("updated_at") else None)
            except ValueError:
                pass
        last = max((s for s in stamps if s is not None), default=None)
        if last is None or not (now - DORMANT_UNTIL <= last <= now - DORMANT_AFTER):
            continue
        sold = (await db.execute(select(func.count(AppointmentRequest.id)).where(
            AppointmentRequest.tenant_id == tenant.id, AppointmentRequest.customer_id == profile.customer_id,
            AppointmentRequest.outcome == OUTCOME_SOLD))).scalar_one()
        if sold:
            continue
        customer = await db.get(Customer, profile.customer_id)
        from app.services import call_consent

        if customer is None or not ((customer.email and customer.marketing_consent)
                                    or await call_consent.active(db, tenant.id, customer.whatsapp_number, now)):
            continue  # endormi : fenêtre WhatsApp fermée par définition ; e-mail ou appel seulement avec accord
        if await _upsert(db, tenant.id, f"DORMANT:{profile.customer_id}:{last.date().isoformat()}", kind="DORMANT",
                         customer_id=profile.customer_id, due_at=last + DORMANT_AFTER) is not None:
            created += 1
            if created >= MAX_NEW_DORMANT:
                return


async def _mandates(db, tenant, now: datetime) -> None:
    from app.models.product import Product
    from app.services.product_sheets import PROPERTY_CATEGORIES, estate_status, mandate_end

    rows = (await db.execute(select(Product).where(
        Product.tenant_id == tenant.id, Product.bob_category.in_(tuple(PROPERTY_CATEGORIES))))).scalars().all()
    today = now.date()
    for product in rows:
        end = mandate_end(product.sheet)
        if end is None or end < today or estate_status(product) != "Disponible":
            continue
        left = (end - today).days
        stage = 2 if left <= MANDATE_DAYS[1] else 1 if left <= MANDATE_DAYS[0] else None
        if stage is None:
            continue
        due = datetime.combine(end - timedelta(days=MANDATE_DAYS[stage - 1]), datetime.min.time(), tzinfo=timezone.utc)
        await _upsert(db, tenant.id, f"MANDAT:{product.id}:{end.isoformat()}:{stage}", kind="MANDAT",
                      product_id=product.id, stage=stage, due_at=min(due, now))


async def _still_valid(db, item: RelanceItem) -> bool:
    if item.appointment_id is not None:
        a = await db.get(AppointmentRequest, item.appointment_id)
        if a is None or a.status != STATUS_CONFIRMED or a.outcome in CLOSED_OUTCOMES:
            return False
        if item.kind == "VISITE" and a.outcome == OUTCOME_FOLLOW_UP:
            return False
    if item.kind == "MANDAT" and item.product_id is not None:
        from app.models.product import Product
        from app.services.product_sheets import estate_status

        product = await db.get(Product, item.product_id)
        if product is None or estate_status(product) != "Disponible":
            return False
    return True


async def refresh(db, tenant, now: datetime | None = None) -> None:
    """Repère les nouvelles situations et retire les propositions devenues sans objet (rendez-vous conclu…)."""
    now = _aware(now or datetime.now(timezone.utc))
    await _estimations_and_visits(db, tenant, now)
    await _dormant(db, tenant, now)
    await _mandates(db, tenant, now)
    await db.flush()
    for item in (await db.execute(select(RelanceItem).where(
            RelanceItem.tenant_id == tenant.id, RelanceItem.status == "PROPOSED"))).scalars().all():
        if not await _still_valid(db, item):
            item.status, item.handled_at, item.handled_by = "OBSOLETE", now, "BOB"
    await db.commit()


# --- Canal et texte ------------------------------------------------------------------------------------------------

async def _conversation(db, tenant_id, customer_id):
    from app.models.conversation import Conversation

    return (await db.execute(select(Conversation).where(
        Conversation.tenant_id == tenant_id, Conversation.customer_id == customer_id)
        .order_by(Conversation.created_at.desc()).limit(1))).scalar_one_or_none()


async def channel_for(db, tenant, item: RelanceItem, customer, now: datetime) -> str:
    from app.services.human_reply import reply_window_closes_at

    if item.kind == "MANDAT" or customer is None:
        return CHANNEL_CALL
    conversation = await _conversation(db, tenant.id, customer.id)
    closes = await reply_window_closes_at(db, conversation) if conversation is not None else None
    if closes is not None and _aware(now) < _aware(closes):
        return CHANNEL_WHATSAPP
    if customer.email and customer.marketing_consent:
        return CHANNEL_EMAIL
    from app.services import call_consent

    if await call_consent.active(db, tenant.id, customer.whatsapp_number, now) is not None:
        return CHANNEL_CALL
    return CHANNEL_NONE


def _first_name(customer) -> str:
    return (getattr(customer, "first_name", None) or "").strip()


def _hello(customer) -> str:
    name = _first_name(customer)
    return f"Bonjour {name}," if name else "Bonjour,"


def _project_words(profile) -> str:
    from app.services import real_estate

    projects = ((getattr(profile, "real_estate", None) or {}).get("projects") or {})
    for kind in ("ACHAT", "LOCATION", "VENTE", "GESTION"):
        if kind in projects:
            data = projects[kind]
            what = real_estate.PROPERTY_TYPES.get(data.get("property_type"), "").lower() or "un bien"
            where = data.get("zone") or data.get("address")
            verb = {"ACHAT": "d'achat", "LOCATION": "de location", "VENTE": "de vente", "GESTION": "de mise en location"}[kind]
            return f"votre projet {verb} ({what}{f', {where}' if where else ''})"
    return "votre projet immobilier"


def text_for(tenant, item: RelanceItem, customer, appointment=None, product=None, profile=None) -> str:
    """Le message proposé (modifiable par l'agent) ; pour un mandat, la note de l'appel à faire."""
    shop = tenant.name
    if item.kind == "ESTIMATION" and item.stage == 1:
        return (f"{_hello(customer)} merci encore de nous avoir reçus pour l'estimation de votre bien. Avez-vous pu "
                f"réfléchir à notre avis de valeur ? Nous restons disponibles pour en parler et répondre à vos "
                f"questions. {shop}")
    if item.kind == "ESTIMATION":
        return (f"{_hello(customer)} nous revenons vers vous au sujet de votre projet de vente. Si vous le souhaitez, "
                f"nous pouvons vous présenter les dernières ventes de votre quartier et notre plan de diffusion. {shop}")
    if item.kind == "VISITE":
        about = (appointment.vehicle_label if appointment is not None and appointment.vehicle_label else
                 product.name if product is not None else "le bien")
        return (f"{_hello(customer)} merci pour votre visite ({about}). Qu'en avez-vous pensé ? Si vous le souhaitez, "
                f"nous pouvons organiser une seconde visite ou vous proposer des biens proches. {shop}")
    if item.kind == "DORMANT":
        return (f"{_hello(customer)} {_project_words(profile)} est-il toujours d'actualité ? Nous serions heureux de "
                f"vous aider et de vous présenter les biens du moment. {shop}")
    from app.services.product_sheets import mandate_end

    sheet = (product.sheet or {}) if product is not None else {}
    end = mandate_end(sheet)
    kind = (sheet.get("mandate_type") or "").lower()
    return (f"Mandat{f' {kind}' if kind else ''} « {product.name if product is not None else 'bien'} » : fin le "
            f"{end.strftime('%d/%m/%Y') if end else '?'}. Appelez le vendeur pour faire le point : visites, prix, "
            f"renouvellement{' ou passage en exclusif' if kind == 'simple' else ''}.")


def _who(item, customer, appointment, product) -> str:
    from app.services.handoff_service import customer_display_name

    if item.kind == "MANDAT":
        ref = (product.sheet or {}).get("reference") if product is not None else None
        return " · ".join(x for x in ((product.name if product is not None else "Bien"), ref and f"réf. {ref}") if x)
    name = customer_display_name(customer) if customer is not None else "Client"
    if appointment is not None and appointment.scheduled_at is not None:
        day = _aware(appointment.scheduled_at).strftime("%d/%m")
        what = "estimé le" if item.kind == "ESTIMATION" else "visite le"
        return f"{name} · {what} {day}" + (f" · {appointment.vehicle_label}" if appointment.vehicle_label else "")
    return name


async def proposals(db, tenant, now: datetime | None = None) -> list[dict]:
    """Propositions à valider (les reportées réapparaissent à leur date), les plus anciennes d'abord."""
    from app.models.customer import Customer
    from app.models.product import Product
    from app.services import prospect as prospect_service

    now = _aware(now or datetime.now(timezone.utc))
    items = (await db.execute(select(RelanceItem).where(
        RelanceItem.tenant_id == tenant.id, RelanceItem.status == "PROPOSED", RelanceItem.due_at <= now)
        .order_by(RelanceItem.due_at))).scalars().all()
    out = []
    for item in items:
        if item.snoozed_until is not None and _aware(item.snoozed_until) > now:
            continue
        customer = await db.get(Customer, item.customer_id) if item.customer_id else None
        appointment = await db.get(AppointmentRequest, item.appointment_id) if item.appointment_id else None
        product = await db.get(Product, item.product_id) if item.product_id else None
        profile = await prospect_service.load(db, tenant.id, item.customer_id) if item.kind == "DORMANT" else None
        channel = await channel_for(db, tenant, item, customer, now)
        phone = f"+{customer.whatsapp_number}" if customer is not None and (customer.whatsapp_number or "").isdigit() else None
        from app.services import call_consent

        consent = (await call_consent.active(db, tenant.id, customer.whatsapp_number, now)
                   if channel == CHANNEL_CALL and customer is not None else None)
        call_note = None
        if channel == CHANNEL_CALL:
            why = "mandat en cours" if item.kind == "MANDAT" else call_consent.view(consent)["label"] if consent else ""
            call_note = f"{why} · conseillé : {call_consent.slot_label(call_consent.next_slot(now))}".lstrip(" ·")
        out.append({"id": str(item.id), "kind": item.kind, "kind_label": KINDS[item.kind], "stage": item.stage,
                    "who": _who(item, customer, appointment, product), "channel": channel,
                    "channel_label": {CHANNEL_WHATSAPP: "WhatsApp (le client a écrit il y a moins de 20 h)",
                                      CHANNEL_EMAIL: "E-mail (accord donné)",
                                      CHANNEL_CALL: "Appel à faire par vous",
                                      CHANNEL_NONE: "Aucun canal autorisé"}[channel],
                    "call_note": call_note, "consent": call_consent.view(consent),
                    "customer_id": str(customer.id) if customer is not None else None,
                    "phone": phone if channel == CHANNEL_CALL else None,
                    "text": text_for(tenant, item, customer, appointment, product, profile),
                    "due_at": _aware(item.due_at).isoformat()})
    return out


async def counts(db, tenant, now: datetime | None = None) -> dict:
    items = await proposals(db, tenant, now)
    out = {kind: 0 for kind in KINDS}
    for item in items:
        out[item["kind"]] += 1
    return {"total": len(items), "by_kind": out}


# --- Actions de l'agent ---------------------------------------------------------------------------------------------

async def _load(db, tenant, item_id) -> RelanceItem:
    item = await db.get(RelanceItem, item_id)
    if item is None or item.tenant_id != tenant.id:
        raise RelanceError("introuvable")
    if item.status != "PROPOSED":
        raise RelanceError("Cette relance a déjà été traitée.")
    return item


async def send(db, tenant, item_id, text: str, user_id: str, now: datetime | None = None, send_email=None,
               send_whatsapp=None) -> str:
    """Envoie la relance validée par l'agent, par le canal autorisé À CET INSTANT. Renvoie le canal."""
    from app.models.customer import Customer
    from app.services.appointment_service import send_fixed_message

    now = _aware(now or datetime.now(timezone.utc))
    item = await _load(db, tenant, item_id)
    text = " ".join((text or "").split())
    if not text or len(text) > 1000:
        raise RelanceError("Le message doit faire entre 1 et 1 000 caractères.")
    customer = await db.get(Customer, item.customer_id) if item.customer_id else None
    channel = await channel_for(db, tenant, item, customer, now)
    if channel == CHANNEL_NONE:
        raise RelanceError("Aucun canal autorisé : ni WhatsApp ouvert, ni accord e-mail, ni accord d'appel.")
    if channel == CHANNEL_CALL:
        raise RelanceError("Ce client ne peut être relancé que par téléphone : appelez-le, puis cliquez sur « Fait ».")
    if channel == CHANNEL_WHATSAPP:
        conversation = await _conversation(db, tenant.id, customer.id)
        if send_whatsapp is not None:
            ok, reason = await send_whatsapp(db, tenant, conversation, customer, text)
        else:
            ok, reason = await send_fixed_message(db, tenant, conversation, customer, text, user_id, "relance")
        if not ok:
            raise RelanceError(reason or "Envoi impossible pour le moment.")
    else:
        from app.services.campaign_service import _unsubscribe_headers
        from app.services.email_layout import customer_footer
        from app.services.unsubscribe_service import build_unsubscribe_url

        if send_email is None:
            from app.services.email_service import send_email
        unsubscribe = build_unsubscribe_url(customer.id)
        why = f"Vous recevez cet e-mail car vous avez accepté de recevoir des messages de {tenant.name}."
        body = text + customer_footer(tenant.name, not tenant.is_paid, [why, f"Se désinscrire : {unsubscribe}"])
        if not send_email(to=customer.email, subject=f"Votre projet immobilier — {tenant.name}", body=body,
                          from_name=tenant.name, reply_to=tenant.email, extra_headers=_unsubscribe_headers(unsubscribe)):
            raise RelanceError("L'e-mail n'a pas pu partir. Réessayez dans un moment.")
    item.status, item.channel, item.handled_by, item.handled_at = "SENT", channel, str(user_id)[:64], now
    await db.commit()
    return channel


async def mark(db, tenant, item_id, action: str, user_id: str, now: datetime | None = None) -> None:
    """« Fait » (appel passé), « Plus tard » (7 jours) ou « Ignorer »."""
    now = _aware(now or datetime.now(timezone.utc))
    item = await _load(db, tenant, item_id)
    if action == "done":
        from app.models.customer import Customer

        customer = await db.get(Customer, item.customer_id) if item.customer_id else None
        if await channel_for(db, tenant, item, customer, now) == CHANNEL_NONE:  # lot 165 : pas d'appel à froid
            raise RelanceError("Pas d'accord d'appel : ce client ne peut pas être appelé.")
        item.status, item.channel = "DONE", CHANNEL_CALL
    elif action == "snooze":
        item.snoozed_until = now + SNOOZE
        await db.commit()
        return
    elif action == "dismiss":
        item.status = "DISMISSED"
    else:
        raise RelanceError("Action inconnue.")
    item.handled_by, item.handled_at = str(user_id)[:64], now
    await db.commit()
