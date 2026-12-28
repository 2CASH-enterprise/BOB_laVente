import json
import logging
import re
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.classifier import MessageClassifier, get_message_classifier
from app.services import notifications  # lot 37b
from app.services.prospect import build_fiche, hot_alert_emails  # lot 43
from app.agents.dependency import get_llm_client
from app.agents.llm_client import LLMClient
from app.agents.orchestrator import FAILURE_LOOP, FAILURE_OUTAGE, generate_ai_reply_detailed
from app.services import guided_flow  # lots 94 à 96 : parcours à boutons (boutiques, concessions)
from app.core.config import get_settings
from app.core.database import get_db
from app.integrations.whatsapp.client import WhatsAppClient, parse_whatsapp_message, verify_whatsapp_signature
from app.models.conversation import ConversationStatus, Message, MessageSender
from app.models.product import Product
from app.models.contact_point import ContactPoint
from app.integrations.whatsapp.formatting import to_whatsapp
from app.services.acquisition import ad_context_for_ai, attribution_from_referral, parse_referral
from app.services.email_service import send_email
from app.core.rate_limit import RateLimiter
from app.core.rate_limit_dependency import get_rate_limiter
from app.services.handoff_rules import (
    FORBID_TRANSFER,
    RULE_LABELS,
    TRANSFER_NOW,
    decide_turn,
    load_handoff_settings,
    outage_message,
    transfer_message,
)
from app.services.business_type import is_dealership, is_real_estate
from app.services.real_estate import (
    VALUATION_MESSAGE,
    VALUATION_MESSAGE_NO_TRANSFER,
    contains_valuation_or_loan_figure,
)
from app.services.finance_guard import FINANCE_MESSAGE, FINANCE_MESSAGE_NO_TRANSFER, contains_financing_figure
from app.services.promise_guard import contains_human_promise, remove_human_promises
from app.services.powered_by import add_powered_by, strip_powered_by  # lot 74
from app.services.signal_service import classify_and_store
from app.services.strategy_service import apply_strategy
from app.services.handoff_service import (
    TRANSFER_MESSAGE_TYPES,
    alert_emails,
    build_callback_alert,
    build_handoff_alert,
    build_outage_alert,
    build_reminder_alert,
    commercial_for_customer,
    history_since_last_transfer,
    reminder_due,
)
from app.models.product_qr_code import ProductQrCode
from app.models.tenant import Tenant
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.customer_repository import CustomerRepository
from app.repositories.whatsapp_account_repository import WhatsAppAccountRepository
from app.services.messaging_guard import OutboundDenied, Permission, check_and_log_outbound

router = APIRouter(prefix="/webhooks/whatsapp", tags=["webhooks"])
settings = get_settings()

HISTORY_LIMIT = 20  # section 13 — mémoire conversationnelle, fenêtre raisonnable
# Référence technique cachée en fin de message : [QR:code] (QR produit), [W:code] (lien/widget traçable) ou
# [T:code] (QR d'une table de restaurant, lot 108). Toujours retirée ; utilisée pour l'attribution au premier contact.
TRACKING_REFERENCE_PATTERN = re.compile(r"\s*\[(QR|W|T):([A-Za-z0-9_-]+)\]\s*$")



def with_ad_context(text: str, referral: dict | None) -> str:
    """Texte donné à Bob : le message du client, précédé du contexte de l'annonce s'il y en a une."""
    context = ad_context_for_ai(referral)
    return f"{context}\n\n{text}" if context else text

@router.get("")
async def verify_webhook(request: Request):
    """
    Section 7 — vérification du webhook exigée par Meta lors de sa configuration.
    Un seul verify_token pour toute la plateforme (l'app Meta du Tech Provider, section 59.3).
    """
    params = request.query_params
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge")

    if mode == "subscribe" and token == settings.whatsapp_webhook_verify_token:
        return int(challenge) if challenge and challenge.isdigit() else challenge

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Vérification du webhook échouée")


def _signal_payload(signal) -> dict | None:
    if signal is None:
        return None
    return {
        "intents": list(signal.intents or []),
        "objections": list(signal.objections or []),
        "offered_amount": float(signal.offered_amount) if signal.offered_amount is not None else None,
    }


@router.post("", status_code=status.HTTP_200_OK)
async def receive_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    llm_client: LLMClient | None = Depends(get_llm_client),
    classifier: MessageClassifier | None = Depends(get_message_classifier),
    rate_limiter: RateLimiter = Depends(get_rate_limiter),
) -> dict:
    """
    Section 7 — doit répondre rapidement (< 1s, section 42) pour éviter les timeouts Meta.
    Section 9 — pipeline complet : identification tenant/client, historique, agent IA.
    Section 32 — la signature HMAC de Meta est vérifiée AVANT tout traitement du payload.
    L'envoi RÉEL vers WhatsApp (appel à l'API Meta) reste à câbler — la réponse de Bob
    est ici générée et persistée, prête à être envoyée dès que le compte WhatsApp du
    tenant dispose d'un vrai token (section 59).
    """
    raw_body = await request.body()

    if settings.whatsapp_app_secret:
        signature = request.headers.get("X-Hub-Signature-256")
        if not verify_whatsapp_signature(settings.whatsapp_app_secret, raw_body, signature):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Signature webhook invalide")
    elif settings.whatsapp_require_signature:
        # Lot 70 — sans la clé de l'application Meta, n'importe qui pourrait envoyer de faux messages clients :
        # on refuse tout (et le monitoring le signale). WHATSAPP_REQUIRE_SIGNATURE=false : développement local seulement.
        logging.getLogger(__name__).error("Webhook WhatsApp refusé : WHATSAPP_APP_SECRET n'est pas configuré sur le serveur")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Signature webhook impossible à vérifier")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Payload JSON invalide") from None

    # Lot 68 — statut (ou catégorie) d'un modèle de message décidé par Meta : enregistré, rien d'autre.
    from app.services import wa_templates

    template_updates = wa_templates.parse_status_updates(payload)
    if template_updates:
        return {"status": "template_status_recorded", "recorded": await wa_templates.apply_status_updates(db, template_updates)}

    # Lot 51 — coexistence : copie d'un message tapé par le vendeur dans l'application WhatsApp Business
    # de son téléphone. Enregistré comme réponse du vendeur, et Bob se met en pause sur la conversation.
    from app.services import coexistence

    # Lot 52 — historique et contacts du téléphone, envoyés par Meta après une connexion en coexistence.
    history_chunks = coexistence.parse_history(payload)
    if history_chunks:
        return {"status": "phone_history_recorded", "recorded": await coexistence.record_history(db, history_chunks)}
    contacts = coexistence.parse_contacts(payload)
    if contacts:
        return {"status": "phone_contacts_recorded", "recorded": await coexistence.record_contacts(db, contacts)}

    echoes = coexistence.parse_echoes(payload)
    if echoes:
        tenant_ids = await coexistence.record_echoes(db, echoes)
        for echo_tenant_id in set(tenant_ids):
            background_tasks.add_task(notifications.queue_check, echo_tenant_id)
        return {"status": "phone_reply_recorded", "recorded": len(tenant_ids)}

    # Lot 104 — compte rendu d'envoi : un écran du parcours que WhatsApp n'a pas pu livrer repart en plus simple.
    failures = guided_flow.parse_failures(payload)
    if failures:
        return {"status": "delivery_failures", "resent": await guided_flow.resend_failed(db, failures, WhatsAppClient)}

    parsed = parse_whatsapp_message(payload)
    if parsed is None:
        # Accusé de statut (delivered/read) ou payload non pertinent : on accuse réception sans traiter.
        return {"status": "ignored"}

    # Section 59.5 — routage par phone_number_id, AVANT tout traitement.
    wa_repo = WhatsAppAccountRepository(db)
    account = await wa_repo.find_tenant_by_phone_number_id(parsed["phone_number_id"])
    if account is None:
        # Un numéro inconnu de la plateforme ne doit jamais planter le webhook (Meta réessaierait en boucle).
        return {"status": "unknown_phone_number_id"}

    tenant_id = account.tenant_id
    # Lot 37b — une fois la réponse envoyée à Meta : nouvelle tâche ? pastille + notification.
    background_tasks.add_task(notifications.queue_check, tenant_id)

    customer_repo = CustomerRepository(db)
    customer, is_new_customer = await customer_repo.get_or_create_with_created_flag(tenant_id, parsed["from"])

    # Lot 52 — client encore sans nom : celui que le commerçant lui a donné dans son téléphone.
    await coexistence.name_from_contacts(db, tenant_id, customer)

    conversation_repo = ConversationRepository(db)
    conversation = await conversation_repo.get_or_create_active(tenant_id, customer.id)
    waiting_before = conversation.status == ConversationStatus.WAITING_HUMAN  # lot 116 : transfert fait par CE message ?

    # Lot 51 — le vendeur avait répondu depuis son téléphone, puis plus rien pendant 2 h : Bob reprend.
    if coexistence.resume_due(conversation, datetime.now(timezone.utc)):
        coexistence.resume(db, conversation)

    # Section 23 — un client qui répond n'est plus « abandonné » : on repart de zéro.
    if conversation.followup_stage != 0:
        conversation.followup_stage = 0
        conversation.last_followup_at = None

    incoming_text = parsed.get("text") or ""
    # Lot 76 — bouton « Ça m'intéresse » d'une carte produit : Bob reçoit le nom exact du produit.
    if parsed.get("reply_id"):
        from app.services.product_cards import interest_text

        incoming_text = await interest_text(db, tenant_id, parsed["reply_id"]) or incoming_text
        # Lot 94 — taille ou modèle choisi dans la liste du parcours à boutons : Bob reçoit le produit et la variante.
        from app.services.guided_flow import variant_text

        incoming_text = await variant_text(db, tenant_id, parsed["reply_id"]) or incoming_text
    guided_tap = (parsed.get("reply_id") or "").startswith("g:")  # lot 95 : la taille choisie mène aux quantités

    # Lot 28 — le client arrive d'une publicité (ou publication) Facebook / Instagram : Meta joint
    # une référence au message. Source notée au tout premier contact seulement ; le contexte de
    # l'annonce est donné à Bob pour ce message, qu'il soit nouveau client ou non.
    referral = parse_referral(parsed.get("referral"))
    if referral is not None and is_new_customer:
        customer.acquisition_source, customer.acquisition_detail = attribution_from_referral(referral)
        customer.acquisition_ad_id = referral["ad_id"]

    # Section CRM.7 — attribution : uniquement au tout premier contact, jamais réécrite ensuite.
    # La référence technique est retirée du texte avant tout traitement, pour TOUS les clients
    # (y compris un client existant qui rescanne un QR ou clique un lien) : ni l'historique
    # affiché ni l'IA ne voient jamais cette balise. La recherche est toujours limitée au
    # tenant qui reçoit le message : un code d'un autre commerce n'attribue jamais rien.
    match = TRACKING_REFERENCE_PATTERN.search(incoming_text)
    entry = None  # lot 101 : arrivée par un QR code ou un lien → fiche du produit, ou accueil (parcours à boutons)
    if match:
        incoming_text = TRACKING_REFERENCE_PATTERN.sub("", incoming_text).strip()
        kind, code = match.group(1), match.group(2)
        entry = await _entry_of(db, tenant_id, kind, code, incoming_text)
        if is_new_customer and referral is None and kind == "QR":
            qr_stmt = select(ProductQrCode).where(ProductQrCode.tenant_id == tenant_id, ProductQrCode.code == code)
            qr = (await db.execute(qr_stmt)).scalar_one_or_none()
            if qr is not None:
                product = await db.get(Product, qr.product_id)
                customer.acquisition_source = "QR"
                customer.acquisition_detail = f"Produit scanné : {product.name}" if product else None
        elif kind == "T" and entry is not None and is_new_customer and referral is None:  # lot 108 : QR d'une table
            customer.acquisition_source = "QR"
            customer.acquisition_detail = f"Table {entry['table']}"
        elif kind == "W":
            cp_stmt = select(ContactPoint).where(ContactPoint.tenant_id == tenant_id, ContactPoint.code == code)
            contact_point = (await db.execute(cp_stmt)).scalar_one_or_none()
            if contact_point is not None and is_new_customer and referral is None:  # la pub Meta prime
                # Lot 89 : un lien créé par Naomy donne la source « NaomyIA » (compteurs du contrat Naomy).
                customer.acquisition_source = "NAOMY" if contact_point.created_by == "NAOMY" else "LINK"
                customer.acquisition_detail = contact_point.name
                customer.acquisition_contact_point_id = contact_point.id
            # Lot 27 — lien d'un commercial : le client lui est rattaché, même s'il était déjà connu
            # (dernier commercial qui l'a amené). La source d'acquisition, elle, ne change jamais.
            if contact_point is not None and contact_point.owner_email and contact_point.archived_at is None:
                customer.referred_contact_point_id = contact_point.id

    # Lot 113 — position partagée : « 📍 Position partagée » dans l'historique, le point va au parcours (livraison).
    shared = parsed.get("location")
    if shared is not None:
        from app.services import geo_ci

        point = geo_ci.valid(shared.get("lat"), shared.get("lng"))
        shared = {**shared, "lat": point[0], "lng": point[1]} if point else None
    if shared is not None:
        from app.services import geo_ci

        place = geo_ci.label(shared)
        incoming_text = "📍 Position partagée" + (f" : {place}" if place != "Position partagée" else "")
        entry = entry or {"location": shared}
    # Lot 114 — réponse du formulaire « Réserver une table » : trace lisible, les champs vont au parcours.
    answered = parsed.get("flow_reply")
    if answered is not None and str(answered.get("flow_token") or "").startswith("bobc:"):  # lot 115 : fin de commande
        from app.services import wa_flows

        labels = {"e": "à emporter", "l": "livraison", "p": "sur place"}
        incoming_text = "🧾 Formulaire de commande envoyé · " + labels.get(str(answered.get("mode")), "mode inconnu")
        entry = entry or {"flow": answered}
    elif answered is not None and str(answered.get("flow_token") or "").startswith("bobt:"):
        from app.services import wa_flows

        stamp = wa_flows.chosen_slot(answered)
        when = f" pour le {stamp[6:8]}/{stamp[4:6]} à {int(stamp[8:10])} h {stamp[10:12]}" if stamp else ""
        incoming_text = f"📅 Formulaire de réservation envoyé{when}" + (f" · {wa_flows.note_of(answered)}" if wa_flows.note_of(answered) else "")
        entry = entry or {"flow": answered}
    incoming_message = Message(
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        sender=MessageSender.CUSTOMER,
        message_type=parsed["type"],
        content=incoming_text,
        message_metadata={"wa_message_id": parsed["wa_message_id"],
                          **({"location": {"lat": shared["lat"], "lng": shared["lng"]}} if shared else {})},
    )
    db.add(incoming_message)

    # Retrait de consentement (STOP...) — toujours enregistré immédiatement, quel que soit
    # l'état de la conversation ou la configuration du LLM. Jamais laissé à l'appréciation
    # de l'IA : la reconnaissance est déterministe (section consentement).
    from app.services.consent_service import WITHDRAWN_VIA_WHATSAPP_KEYWORD, is_opt_out_message, withdraw_marketing_consent

    is_opt_out = is_opt_out_message(incoming_text)
    if is_opt_out:
        withdraw_marketing_consent(customer, source=WITHDRAWN_VIA_WHATSAPP_KEYWORD)
        from app.services import call_consent  # lot 165 : STOP retire aussi l'accord d'appel

        await call_consent.withdraw(db, tenant_id, customer.whatsapp_number, "STOP")

    # Lot 34 — le client écrit lui-même son email alors que sa fiche n'en a pas : enregistré par le
    # code, sans dépendre de l'IA. Jamais d'écrasement d'un email déjà connu.
    if not customer.email:
        from app.services.contact_capture import SOURCE_MESSAGE, extract_email, record_email

        written = extract_email(incoming_text)
        if written:
            record_email(customer, written, SOURCE_MESSAGE)

    # Lot 34b — accord explicite pour les offres : le client répond « OFFRES » (proposé dans la
    # demande d'email). Reconnaissance déterministe, comme STOP ; jamais laissée à l'IA.
    from app.services.contact_capture import CONSENT_SOURCE_KEYWORD, is_offers_opt_in

    is_opt_in = not is_opt_out and is_offers_opt_in(incoming_text)
    # Lot 86 — « oubliez-moi » : préférences, adresse et produits consultés effacés, réponse fixe (jamais l'IA).
    from app.services import customer_profile

    is_forget = not is_opt_out and not is_opt_in and customer_profile.is_forget_request(incoming_text)
    if is_forget:
        from app.services.audit import log_audit_event

        await customer_profile.forget(db, customer)
        await log_audit_event(db, actor="CUSTOMER", action="CUSTOMER_FORGET", tenant_id=tenant_id,
                              details={"customer_id": str(customer.id)})
    if is_opt_in:
        from app.services.consent_service import grant_marketing_consent

        grant_marketing_consent(customer, source=CONSENT_SOURCE_KEYWORD)

    # Le client relance pendant qu'il attend un humain (transfert fait par Bob) : rappel au
    # commerçant, au plus une fois par heure — sinon le client reste sans réponse sans que
    # personne ne le sache.
    reminder_emails: list[dict] = []
    if not is_opt_out and reminder_due(conversation):
        tenant_for_alert = await db.get(Tenant, tenant_id)
        subject, body = build_reminder_alert(customer, conversation, incoming_text)
        commercial = await commercial_for_customer(db, customer)
        reminder_emails = alert_emails(tenant_for_alert.email, commercial, subject, body)
        conversation.human_alert_sent_at = datetime.now(timezone.utc)

    # Lot 40 — le client vient de donner son email : récapitulatif de sa commande en cours (promis par Bob).
    from app.services.order_emails import recap_to_send

    recap = await recap_to_send(db, await db.get(Tenant, tenant_id), customer)
    if recap is not None:
        reminder_emails.append(recap)

    await db.commit()
    for email in reminder_emails:
        background_tasks.add_task(send_email, **email)

    # Phase 1 (lot 12) — étiquettes du message (intentions, objections, prix proposé), pour
    # TOUS les messages texte du client, même en attente d'un humain. Jamais bloquant, et
    # sans effet sur la réponse de Bob dans ce lot.
    # Lot 45 : la concession a ses propres objections (financement, reprise, papiers, état du véhicule).
    # Lot 50 — limite par client : au-delà de 30 messages en une heure, plus d'appel à l'IA (ni analyse,
    # ni réponse) ; un message fixe une seule fois, puis silence jusqu'à la fin de l'heure.
    from app.services import usage_guard

    # Lot 51 — Bob en pause pour toute la boutique (suspendue, ou abonnement non renouvelé) : le message
    # est enregistré, le commerçant le voit et peut répondre ; aucune réponse ni analyse (aucun coût d'IA).
    from app.services import bob_pause

    if bob_pause.is_paused(await db.get(Tenant, tenant_id)):
        return {"status": "received_bob_paused"}
    # Lot 171 — canal WhatsApp non compris dans l'abonnement, ou coupé par l'agence : message enregistré, pas de Bob.
    from app.services import channels

    if not channels.enabled(await db.get(Tenant, tenant_id), "WHATSAPP"):
        return {"status": "received_channel_off"}

    rate = await usage_guard.customer_rate_limit(db, tenant_id, customer.id)
    if rate == usage_guard.SILENT:
        await db.commit()
        return {"status": "received_rate_limited"}
    signal = None
    business_type = getattr(await db.get(Tenant, tenant_id), "business_type", None)
    # Lot 54 — le courtier a désormais ses propres objections (taxonomie v1.4assu) : ses messages sont analysés.
    # Lot 94 : un bouton du parcours, ou un simple bonjour qui ouvre le menu, n'a rien à analyser (aucun appel d'IA).
    # Lot 95 : « panier », « ma commande », une quantité ou une adresse attendue par le panier, non plus.
    guided_tenant = await db.get(Tenant, tenant_id)
    guided_only = guided_tap or (guided_flow.applies(guided_tenant) and bool(entry)) or (guided_flow.applies(guided_tenant) and (
        guided_flow.is_greeting(incoming_text) or (not parsed.get("reply_id") and await guided_flow.expects_text(
            db, guided_tenant, customer, incoming_text))))
    if rate == usage_guard.OK and not guided_only:
        signal = await classify_and_store(db, classifier, incoming_message, business_type=business_type)

    # Lot 57 — courtier (CIMA 01-24, art. 11) : une réclamation ou un sinistre est enregistré par le CODE dans le
    # registre (référence, heure), même si un humain a déjà la main ; le cabinet est prévenu par email et le
    # client reçoit un accusé de réception fixe. Un message de plus sur une fiche ouverte s'y rattache.
    complaint_ack = None
    if signal is not None and "RECLAMATION" in (signal.intents or []):
        from app.services.business_type import is_insurance

        complaint_tenant = await db.get(Tenant, tenant_id)
        if is_insurance(complaint_tenant):
            from app.services import insurance_complaints
            from app.services.handoff_service import conversation_link

            complaint, created = await insurance_complaints.record_from_whatsapp(
                db, complaint_tenant, customer, conversation, incoming_text)
            if created:
                complaint.notified_at = datetime.now(timezone.utc)
                subject, body = insurance_complaints.alert_email(complaint_tenant, customer, complaint,
                                                                 conversation_link(conversation))
                for email in alert_emails(complaint_tenant.email, await commercial_for_customer(db, customer), subject, body):
                    background_tasks.add_task(send_email, **email)
                complaint_ack = (complaint, insurance_complaints.acknowledgement(complaint_tenant, complaint))
            await db.commit()

    if llm_client is None or conversation.status != ConversationStatus.ACTIVE:
        # Pas de LLM configuré, ou conversation déjà passée en attente d'un humain (section 19/28) :
        # le message reste en base sans réponse automatique. Le retrait de consentement, lui,
        # est déjà enregistré ci-dessus, indépendamment de cette branche.
        if complaint_ack is not None:  # lot 57 : l'accusé de réception part quand même (fenêtre ouverte)
            await _send_complaint_ack(db, await db.get(Tenant, tenant_id), conversation, customer, *complaint_ack)
        return {"status": "received"}

    try:
        await check_and_log_outbound(db, tenant_id=tenant_id, requested_by="IA", permission=Permission.CAN_REPLY_TO_CUSTOMER)
    except OutboundDenied:
        await db.commit()
        return {"status": "received_no_ai_reply"}

    tenant = await db.get(Tenant, tenant_id)

    from app.services.address_form import uses_tu
    from app.services.plan_limits import FREEMIUM_QUOTA_MESSAGE, FREEMIUM_QUOTA_MESSAGE_TU, is_conversation_quota_exceeded

    tu = uses_tu(tenant)  # lot 38 : messages fixes au tutoiement si la boutique l'a choisi

    quota_exceeded = not tenant.is_demo and await is_conversation_quota_exceeded(db, tenant_id, tenant.is_paid)
    if not quota_exceeded and tenant.is_paid and not tenant.is_demo:
        from app.services import plan_quota

        quota_exceeded = await plan_quota.paused(db, tenant, conversation)  # lots 69 et 136 : nouveaux clients seulement

    outage_emails: list[dict] = []
    powered_by = False  # lot 74 : « Propulsé par Bob », réponses de l'IA au plan gratuit seulement
    change_outbox: list = []  # lot 35 : rendez-vous déplacés ou annulés par le client
    message_outbox: list[str] = []  # lot 34b : messages fixes après la réponse (demande d'email)
    booking_outbox: list = []  # lot 29 : rendez-vous réservés par Bob, confirmés au client après sa réponse
    image_outbox: list[dict] = []  # lot 26c : photos de produits demandées par Bob, envoyées après sa réponse
    if is_opt_out:
        from app.services.contact_capture import OPT_OUT_REPLY, OPT_OUT_REPLY_TU

        reply_text = OPT_OUT_REPLY_TU if tu else OPT_OUT_REPLY
    elif is_opt_in:
        from app.services.contact_capture import opt_in_reply

        reply_text = opt_in_reply(bool(customer.email), tu=tu)
    elif is_forget:
        reply_text = customer_profile.FORGOTTEN_REPLY_TU if tu else customer_profile.FORGOTTEN_REPLY
    elif rate == usage_guard.NOTIFY:
        reply_text = usage_guard.RATE_LIMIT_MESSAGE_TU if tu else usage_guard.RATE_LIMIT_MESSAGE
        db.add(Message(tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                       message_type="rate_limited", content="Trop de messages en une heure : Bob fait une pause d'une heure"))
    elif quota_exceeded:
        reply_text = (FREEMIUM_QUOTA_MESSAGE_TU if tu else FREEMIUM_QUOTA_MESSAGE).format(company_name=tenant.name)
    elif (guided := await guided_flow.handle(db, tenant, incoming_text, parsed.get("reply_id"), referral, tu,
                                             customer=customer, conversation=conversation, entry=entry)) is not None and not guided.handoff:
        # Lot 94 — parcours à boutons : le code répond avec les vraies données, sans appel à l'IA.
        await db.commit()
        wa_client = WhatsAppClient(phone_number_id=account.phone_number_id, system_user_token=account.system_user_token)
        await guided_flow.deliver(db, tenant, conversation, wa_client, customer.whatsapp_number, guided)
        # Lot 98 : réclamation enregistrée (alerte au cabinet) et demande de cotation transmise (e-mail habituel).
        guided_emails = []
        if guided.alerts:
            commercial = await commercial_for_customer(db, customer)
            for alert in guided.alerts:  # (sujet, texte) ou (sujet, texte, {"invite": …}) — lot 102
                subject, body, *more = alert
                guided_emails += alert_emails(tenant.email, commercial, subject, body, **(more[0] if more else {}))
        from app.services.insurance import quote_alert_emails as _quote_alerts

        guided_emails += await _quote_alerts(db, tenant, customer, conversation)
        if guided_emails:
            await db.commit()
        for email in guided_emails:
            background_tasks.add_task(send_email, **email)
        if guided.booked:  # lot 96 : essai ou estimation réservé sur un créneau libre → la concession est prévenue
            from app.services import appointment_service
            from app.services.handoff_service import conversation_link, customer_display_name
            from app.services.local_time import tenant_zone

            commercial = await commercial_for_customer(db, customer)
            from app.services.calendar_invite import event_for

            for appointment in guided.booked:
                subject, body = appointment_service.booking_alert_email(
                    appointment, customer_display_name(customer), tenant_zone(tenant), conversation_link(conversation),
                    await build_fiche(db, tenant, customer))
                invite = await event_for(db, tenant, appointment, customer_display_name(customer), conversation_link(conversation))
                for email in alert_emails(tenant.email, commercial, subject, body, invite=invite):  # lot 102 : invitation
                    background_tasks.add_task(send_email, **email)
        return {"status": "processed", "guided": True}
    elif guided is not None:
        # « Parler à un conseiller » : le même transfert qu'une règle de transmission (commerçant prévenu par email).
        # Lot 96 : une demande de rendez-vous transmise par l'outil est déjà enregistrée (motif détaillé).
        if not guided.handoff_done:
            conversation.status = ConversationStatus.WAITING_HUMAN
            db.add(Message(tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                           message_type="handoff", content="Transfert vers un humain : "
                           + (guided.handoff_reason or "Le client a demandé un conseiller")))
        reply_text = guided.handoff_text
    else:
        history_stmt = (
            select(Message)
            .where(Message.conversation_id == conversation.id, Message.id != incoming_message.id)
            .order_by(Message.created_at.desc())
            .limit(HISTORY_LIMIT)
        )
        history = list(reversed((await db.execute(history_stmt)).scalars().all()))
        # Mémoire de l'IA : uniquement ce qui suit le dernier transfert vers un humain (une
        # demande déjà transmise ne doit jamais être retransmise après la reprise par Bob).
        full_history_length = len(history)
        history = history_since_last_transfer(history)
        # Lot 52 — conversation sans transfert et encore courte : les derniers échanges repris du téléphone
        # (coexistence), datés, complètent la mémoire de Bob.
        if len(history) == full_history_length and len(history) < HISTORY_LIMIT:
            history = await coexistence.memory_messages(db, tenant_id, customer.whatsapp_number,
                                                        conversation.created_at, HISTORY_LIMIT - len(history)) + history

        # Lot 13 — règles de transmission, évaluées par le code AVANT la réponse de Bob.
        turn = await decide_turn(db, tenant, _signal_payload(signal))
        # Lot 15 — stratégie de réponse à l'objection (après les règles, jamais contre elles).
        strategy = await apply_strategy(db, tenant_id, turn, _signal_payload(signal), business_type=tenant.business_type)
        if turn.mode == TRANSFER_NOW:
            # Transfert immédiat, message fixe, sans appel à l'IA (elle pourrait le contredire).
            conversation.status = ConversationStatus.WAITING_HUMAN
            db.add(Message(
                tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                message_type="handoff", content=f"Transfert vers un humain : Règle — {turn.rule_label}",
            ))
            reply_text = transfer_message(turn.rule, tu=tu)
        else:
            reply_text, failure = await generate_ai_reply_detailed(
                db=db,
                tenant=tenant,
                conversation=conversation,
                history=history,
                incoming_text=with_ad_context(incoming_message.content, referral),
                llm_client=llm_client,
                turn=turn,
                image_outbox=image_outbox,
                booking_outbox=booking_outbox,
                message_outbox=message_outbox,
                change_outbox=change_outbox,
            )
            if failure is None:
                # Lot 75 — texte écrit par l'IA : sans indication technique, un emoji au plus.
                from app.services.reply_cleanup import clean_ai_reply

                reply_text = clean_ai_reply(reply_text)
                if is_real_estate(tenant):
                    # Lot 79 — verrou légal : jamais une pièce interdite au dossier locataire ni une question
                    # discriminatoire ; la ligne est retirée avant l'envoi et la conversation en garde la trace.
                    from app.services.real_estate import legal_guard

                    reply_text, removed = legal_guard(reply_text)
                    for reason in dict.fromkeys(removed):
                        db.add(Message(
                            tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                            message_type="legal_removed", content=f"Ligne retirée de la réponse de Bob : {reason}.",
                        ))
            if failure == FAILURE_LOOP:
                # Anomalie (Bob tourne en rond) : un humain doit regarder → vrai transfert + alerte.
                conversation.status = ConversationStatus.WAITING_HUMAN
                db.add(Message(
                    tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                    message_type="handoff", content=f"Transfert vers un humain : Règle — {RULE_LABELS['AI_LOOP']}",
                ))
                reply_text = transfer_message(None, tu=tu)
                turn.rule = "AI_LOOP"
            elif failure == FAILURE_OUTAGE:
                # Panne du service d'IA (après les nouveaux essais) : jamais de promesse que personne
                # ne tiendra, et pas de transfert (tous les clients seraient bloqués après la panne).
                handoff_view = await load_handoff_settings(db, tenant_id)
                reply_text, turn.rule = outage_message(handoff_view, tu=tu)
                db.add(Message(
                    tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                    message_type="ai_outage", content=f"Panne du service d'IA — {RULE_LABELS[turn.rule]}",
                ))
                if turn.rule == "AI_OUTAGE_CALLBACK":
                    if await rate_limiter.is_allowed(f"ai-outage-callback:{tenant_id}:{customer.id}", limit=1, window_seconds=3600):
                        subject, body = build_callback_alert(customer, conversation, incoming_text)
                        outage_emails = alert_emails(tenant.email, await commercial_for_customer(db, customer), subject, body)
                elif await rate_limiter.is_allowed(f"ai-outage:{tenant_id}", limit=1, window_seconds=3600):
                    subject, body = build_outage_alert(tenant.name)
                    outage_emails = [{"to": tenant.email, "subject": subject, "body": body}]
            elif (is_dealership(tenant) and contains_financing_figure(reply_text)) or (
                    is_real_estate(tenant) and contains_valuation_or_loan_figure(reply_text)):
                # Lot 24 — concession : jamais de mensualité, de taux, d'apport ni de valeur de reprise
                # annoncés par Bob. La réponse entière est remplacée ; le client est transmis à un
                # conseiller, sauf si une règle interdit le transfert pour ce message.
                db.add(Message(
                    tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                    message_type="finance_removed",
                    content=("Réponse de Bob remplacée : elle contenait une estimation du bien ou un chiffre de crédit."
                             if is_real_estate(tenant) else
                             "Réponse de Bob remplacée : elle contenait un chiffre de financement ou de reprise."),
                ))
                estate = is_real_estate(tenant)  # lot 79 : estimation du bien du client, crédit immobilier
                no_transfer = VALUATION_MESSAGE_NO_TRANSFER if estate else FINANCE_MESSAGE_NO_TRANSFER
                if conversation.status == ConversationStatus.WAITING_HUMAN:
                    reply_text = no_transfer  # déjà transmis (rendez-vous, transfert)
                elif turn.mode == FORBID_TRANSFER:
                    reply_text = no_transfer
                else:
                    reply_text = VALUATION_MESSAGE if estate else FINANCE_MESSAGE
                    conversation.status = ConversationStatus.WAITING_HUMAN
                    db.add(Message(
                        tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                        message_type="handoff", content=f"Transfert vers un humain : Règle — {RULE_LABELS['FINANCE_FIGURES']}",
                    ))
                    turn.rule = "FINANCE_FIGURES"
            elif conversation.status == ConversationStatus.ACTIVE and contains_human_promise(reply_text):
                # Lot 16 — Bob promet un suivi par un humain SANS avoir transféré : le code tient
                # la promesse (vrai transfert, commerçant prévenu), ou la retire si une règle
                # interdit le transfert pour ce message.
                if turn.mode == FORBID_TRANSFER:
                    reply_text = remove_human_promises(reply_text, tu=tu)
                    db.add(Message(
                        tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                        message_type="promise_removed",
                        content=(
                            "Promesse d'un suivi par un humain retirée de la réponse de Bob "
                            f"(transfert non autorisé — Règle : {turn.rule_label})"
                        ),
                    ))
                else:
                    conversation.status = ConversationStatus.WAITING_HUMAN
                    db.add(Message(
                        tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                        message_type="handoff", content=f"Transfert vers un humain : Règle — {RULE_LABELS['PROMISE_KEPT']}",
                    ))
                    turn.rule = "PROMISE_KEPT"
        if signal is not None:
            signal.applied_rule = turn.rule
            signal.handoff_blocked = turn.handoff_blocked if turn.mode == FORBID_TRANSFER else None
            # En cas de panne ou de boucle, la stratégie n'a pas réellement été appliquée.
            signal.strategy = strategy.code if strategy is not None and turn.rule is None else None

        # Freemium (jamais en démo) — mention discrète, levier de bouche-à-oreille (section freemium).
        # Lot 74 : ajoutée plus bas, une seule fois, en toute dernière ligne.
        powered_by = not tenant.is_paid

    # Lot 58 (CIMA 01-24, art. 7) — courtier : la première réponse de Bob à un client lui dit, une seule fois,
    # qui traite ses données, avec le lien vers la politique de confidentialité du cabinet (s'il l'a donné).
    if not is_opt_out and customer.privacy_notice_at is None:
        from app.services.business_type import is_insurance
        from app.services.insurance import privacy_notice

        # Lot 86 — tous les secteurs : une phrase, une seule fois (la collecte est naturelle, jamais cachée).
        # Hors assurance : au moment où Bob retient pour la première fois quelque chose du client (taille, adresse…).
        remembers = bool(customer.detected_preferences or customer.address)
        notice = privacy_notice(tenant) if is_insurance(tenant) else (
            customer_profile.privacy_line(tenant.name, tu) if remembers and not tenant.is_demo and not is_forget else None)
        if notice and reply_text:
            reply_text = f"{reply_text}\n\n{notice}"
            customer.privacy_notice_at = datetime.now(timezone.utc)

    # Lot 74 — Bob recopiait parfois la mention vue dans sa mémoire : le client la recevait en double. Toute
    # copie écrite par l'IA est retirée ; la mention n'est remise qu'au plan gratuit, seule sur la dernière ligne.
    if reply_text:
        reply_text = strip_powered_by(reply_text)
    if powered_by and reply_text:
        reply_text = add_powered_by(reply_text)

    # Lot 31 — texte enregistré tel qu'il part sur WhatsApp (gras *…*, puces •), pour que le tableau
    # de bord montre exactement ce que le client a reçu.
    reply_text = to_whatsapp(reply_text)
    ai_message = Message(
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        sender=MessageSender.AI,
        message_type="text",
        content=reply_text,
    )
    db.add(ai_message)

    # Bob vient de transmettre la conversation (outil de transfert ou négociation sans accord) :
    # le commerçant est prévenu immédiatement par email.
    handoff_emails: list[dict] = []
    if conversation.status == ConversationStatus.WAITING_HUMAN:
        reason_stmt = (
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.sender == MessageSender.SYSTEM,
                Message.message_type.in_(TRANSFER_MESSAGE_TYPES),
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        transfer = (await db.execute(reason_stmt)).scalar_one_or_none()
        if transfer is None:
            reason = None
        elif transfer.message_type == "handoff":
            reason = transfer.content.split(" : ", 1)[-1]  # « Transfert vers un humain : <motif> »
        else:
            reason = transfer.content  # négociation : le texte complet (offre, plancher) est utile

        subject, body = build_handoff_alert(customer, conversation, reason, await build_fiche(db, tenant, customer))
        handoff_emails = alert_emails(tenant.email, await commercial_for_customer(db, customer), subject, body)
        conversation.human_alert_sent_at = datetime.now(timezone.utc)

    # Lot 29 — Bob a réservé un créneau : la boutique et le commercial du client sont prévenus.
    booking_emails: list[dict] = []
    booking_messages: list[tuple] = []  # lot 100 : (texte, rendez-vous) pour « Déplacer » / « Annuler »
    if booking_outbox:
        from app.services import appointment_service
        from app.services.handoff_service import conversation_link, customer_display_name
        from app.services.local_time import tenant_zone

        zone = tenant_zone(tenant)
        commercial = await commercial_for_customer(db, customer)
        for appointment in booking_outbox:
            subject, body = appointment_service.booking_alert_email(
                appointment, customer_display_name(customer), zone, conversation_link(conversation),
                await build_fiche(db, tenant, customer),
            )
            from app.services.calendar_invite import event_for  # lot 102 : invitation d'agenda pour le conseiller

            invite = await event_for(db, tenant, appointment, customer_display_name(customer), conversation_link(conversation))
            booking_emails += alert_emails(tenant.email, commercial, subject, body, invite=invite)
            booking_messages.append((appointment_service.confirmation_message(appointment, tenant.name, zone), appointment))
    if change_outbox:
        # Lot 35 — le prospect a déplacé ou annulé son rendez-vous : boutique et commercial prévenus.
        from app.services import appointment_service
        from app.services.handoff_service import conversation_link, customer_display_name
        from app.services.local_time import tenant_zone

        commercial = await commercial_for_customer(db, customer)
        for appointment, previous in change_outbox:
            subject, body = appointment_service.staff_change_email(
                appointment, customer_display_name(customer), tenant_zone(tenant), conversation_link(conversation), previous,
            )
            from app.services.calendar_invite import event_for  # lot 102 : l'agenda suit (déplacé ou retiré)

            invite = await event_for(db, tenant, appointment, customer_display_name(customer), conversation_link(conversation))
            booking_emails += alert_emails(tenant.email, commercial, subject, body, invite=invite)

    # Lot 40 — email donné pendant la réponse de Bob (outil record_customer_email) : même récapitulatif.
    recap_emails = [r for r in [await recap_to_send(db, tenant, customer)] if r is not None]
    # Lot 43 — concession : prospect devenu chaud sans rendez-vous → fiche au commercial (une fois).
    recap_emails += await hot_alert_emails(db, tenant, customer, conversation)
    # Lot 53 — courtier : demande de cotation transmise pendant cette réponse → email au cabinet (une fois).
    from app.services.insurance import quote_alert_emails

    recap_emails += await quote_alert_emails(db, tenant, customer, conversation)
    await db.commit()
    for email in handoff_emails + outage_emails + booking_emails + recap_emails:
        background_tasks.add_task(send_email, **email)

    # Envoi réel vers WhatsApp (section 3 : ... -> WhatsApp API -> CLIENT). Ne doit jamais
    # faire planter le webhook si Meta est indisponible ou si le token a expiré : on journalise
    # et on continue, la réponse reste de toute façon consultable dans le dashboard (section 27).
    wa_client = WhatsAppClient(phone_number_id=account.phone_number_id, system_user_token=account.system_user_token)
    # Lot 116 — le client vient d'être transmis à la boutique : bouton « 📞 Appeler » (heures d'ouverture seulement).
    call_url = None
    if reply_text and not waiting_before and conversation.status == ConversationStatus.WAITING_HUMAN:
        from app.services import call_button

        call_url = await call_button.offer(db, tenant, conversation)
    try:
        if call_url:
            try:
                await call_button.send(wa_client, customer.whatsapp_number, reply_text, call_url)
            except Exception:  # noqa: BLE001 — bouton refusé : le texte seul, comme avant
                logging.getLogger(__name__).warning("Bouton d'appel refusé (conversation %s) : texte seul", conversation.id)
                await wa_client.send_text_message(to=customer.whatsapp_number, body=reply_text)
        else:
            await wa_client.send_text_message(to=customer.whatsapp_number, body=reply_text)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception(
            "Échec de l'envoi WhatsApp réel pour la conversation %s", conversation.id
        )

    # Lot 29 — confirmation FIXE (jamais rédigée par l'IA) du rendez-vous réservé, après la réponse ;
    # tracée seulement si Meta l'accepte.
    from app.services import followups

    for text, booked_appointment in booking_messages:
        buttons = followups.booking_buttons(tenant, booked_appointment)  # lot 100 : « Déplacer », « Annuler »
        try:
            if buttons:
                await wa_client.send_buttons(to=customer.whatsapp_number, body=text, buttons=buttons)
            else:
                await wa_client.send_text_message(to=customer.whatsapp_number, body=text)
        except Exception:  # noqa: BLE001 — le rendez-vous reste confirmé et visible dans la page Rendez-vous
            logging.getLogger(__name__).warning("Confirmation de rendez-vous non envoyée (conversation %s)", conversation.id)
            continue
        db.add(Message(tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                       message_type="appointment_confirmed", content=text, message_metadata={"sent_by": "BOB"}))
    if booking_messages:
        await db.commit()

    # Lot 76 — produits présentés en cartes (photo + « Ça m'intéresse »), après le texte ; repli sur les photos simples.
    images_sent = 0
    if image_outbox:
        from app.services import product_cards

        mode, sent = await product_cards.send(wa_client, customer.whatsapp_number, image_outbox, tu,
                                              product_cards.card_noun(tenant))
        if mode == "cards" and sent:
            db.add(Message(
                tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.AI, message_type="product_cards",
                content="🛍 Cartes envoyées : " + ", ".join(i["name"] for i in sent),
                message_metadata={"product_ids": [i["product_id"] for i in sent], "image_urls": [i["link"] for i in sent]},
            ))
        else:
            for item in sent:
                db.add(Message(
                    tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.AI, message_type="image",
                    content=f"📷 Photo envoyée : {item['card'].splitlines()[0]}",
                    message_metadata={"image_url": item["link"], "product_id": item["product_id"]},
                ))
        images_sent = len(sent)
        if sent:
            await db.commit()

    # Lot 34b/35 — messages fixes (demande d'email, confirmation de report ou d'annulation), en dernier.
    for text in message_outbox:
        try:
            await wa_client.send_text_message(to=customer.whatsapp_number, body=text)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("Demande d'email non envoyée (conversation %s)", conversation.id)
            continue
        db.add(Message(tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.AI,
                       message_type="auto_message", content=text))
    if message_outbox:
        await db.commit()

    # Lot 57 — accusé de réception de la réclamation, après la réponse de Bob (texte fixe, jamais rédigé par l'IA).
    if complaint_ack is not None:
        complaint, text = complaint_ack
        try:
            await wa_client.send_text_message(to=customer.whatsapp_number, body=text)
        except Exception:  # noqa: BLE001 — la réclamation reste enregistrée ; le cabinet a la référence par email
            logging.getLogger(__name__).warning("Accusé de réception non envoyé (réclamation %s)", complaint.id)
        else:
            complaint.acknowledged_at = datetime.now(timezone.utc)
            db.add(Message(tenant_id=tenant_id, conversation_id=conversation.id, sender=MessageSender.SYSTEM,
                           message_type="complaint_ack", content=text, message_metadata={"sent_by": "BOB"}))
            await db.commit()

    return {"status": "received", "ai_reply": reply_text, "images_sent": images_sent}


INTEREST_PREFIX = "Bonjour, je suis intéressé(e) par : "


async def _entry_of(db, tenant_id, kind: str, code: str, text: str) -> dict | None:
    """Lot 101 — ce qu'un QR code ou un lien de Bob a ouvert : un produit précis, ou l'accueil de la boutique."""
    if kind == "T":  # lot 108 : la table du restaurant
        from app.models.table_qr_code import TableQrCode

        table = (await db.execute(select(TableQrCode).where(TableQrCode.tenant_id == tenant_id,
                                                            TableQrCode.code == code))).scalar_one_or_none()
        return {"table": table.label} if table is not None else None
    if kind == "QR":
        qr = (await db.execute(select(ProductQrCode).where(ProductQrCode.tenant_id == tenant_id,
                                                           ProductQrCode.code == code))).scalar_one_or_none()
        product = await db.get(Product, qr.product_id) if qr is not None else None
        return {"product": product} if product is not None else None
    cp = (await db.execute(select(ContactPoint).where(ContactPoint.tenant_id == tenant_id,
                                                      ContactPoint.code == code))).scalar_one_or_none()
    if cp is None:
        return None
    if text.startswith(INTEREST_PREFIX):  # lien d'un produit (?p=SKU) : « Bonjour, je suis intéressé(e) par : <nom> »
        product = (await db.execute(select(Product).where(Product.tenant_id == tenant_id, Product.active.is_(True),
                                                          Product.name == text[len(INTEREST_PREFIX):].strip())
                                    .limit(1))).scalar_one_or_none()
        return {"product": product} if product is not None else None
    if " ".join(text.split()) == " ".join((cp.greeting or "").split()):  # message d'origine, non modifié : l'accueil
        return {"welcome": True}
    return None


async def _send_complaint_ack(db, tenant, conversation, customer, complaint, text) -> None:
    """Lot 57 — accusé de réception quand Bob ne répond pas (un humain a déjà la main)."""
    from app.services.appointment_service import send_fixed_message

    sent, _ = await send_fixed_message(db, tenant, conversation, customer, text, "BOB", "complaint_ack")
    if sent:
        complaint.acknowledged_at = datetime.now(timezone.utc)
    await db.commit()
