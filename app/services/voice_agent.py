"""
Lot 170 (28/12) — « Bob au téléphone » : l'agent téléphonique des agences immobilières.

Contrat Bob ↔ CallBoxAI v1 (docs/callboxai/bob-callboxai-openapi-v1.yaml) : CallBoxAI fait la voix et la ligne, Bob
garde les données. Appels ENTRANTS seulement, en débordement (renvoi d'appel de l'agence). Pendant l'appel, CallBoxAI
appelle les outils de Bob (signature « voix-v1 ») ; à la fin, il envoie le résumé. Bob ne garde jamais d'audio ;
la transcription est gardée 12 mois. L'agence reçoit un récapitulatif à 12 h et 19 h, et tout de suite un message urgent.
"""
import hashlib
import hmac
import json
import logging
import math
import re
import time as _time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select

from app.core.config import get_settings
from app.models.conversation import Conversation, Message, MessageSender
from app.models.customer import Customer
from app.models.phone_agent import PhoneAgent, PhoneCall
from app.models.product import Product
from app.services import call_consent

logger = logging.getLogger(__name__)

VERSION = "1"
TOLERANCE_S = 300
RETENTION = timedelta(days=365)
OUTCOMES = {"RDV_PRIS": "Rendez-vous pris", "RDV_DEMANDE": "Rendez-vous demandé", "RAPPEL_DEMANDE": "Rappel demandé",
            "MESSAGE": "Message", "RENSEIGNE": "Renseigné", "TRANSFERE": "Passé à un conseiller",
            "TRANSFERT_ECHOUE": "Transfert sans réponse", "RACCROCHE": "Raccroché", "HORS_SUJET": "Hors sujet",
            "PLAFOND": "Plafond atteint", "ERREUR": "Incident technique"}
TO_TREAT = ("RDV_DEMANDE", "RAPPEL_DEMANDE", "MESSAGE", "TRANSFERT_ECHOUE")
PROJECTS = ("ACHAT", "LOCATION", "VENTE", "GESTION", "AUTRE")
KINDS = {"VISITE": "visite", "ESTIMATION": "estimation", "AGENCE": "rendez-vous à l'agence", "APPEL": "rendez-vous téléphonique"}
_E164_FR = re.compile(r"^\+33[1-9]\d{8}$")
_E164 = re.compile(r"^\+[1-9]\d{6,14}$")
_DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


class VoiceError(Exception):
    """Refus lisible renvoyé à CallBoxAI (ok = false)."""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


# --- Signature « voix-v1 » ----------------------------------------------------------------------------------------

def sign(secret: str, timestamp: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def verify(headers, body: bytes, now: float | None = None) -> bool:
    secret = get_settings().bob_callbox_secret
    if not secret or headers.get("x-voix-version") != VERSION:
        return False
    ts, given = headers.get("x-voix-horodatage") or "", headers.get("x-voix-signature") or ""
    if not re.fullmatch(r"\d{10}", ts) or abs((now or _time.time()) - int(ts)) > TOLERANCE_S:
        return False
    return hmac.compare_digest(sign(secret, ts, body), given)


def signed_headers(body: bytes) -> dict:
    ts = str(int(_time.time()))
    return {"X-Voix-Version": VERSION, "X-Voix-Horodatage": ts, "X-Voix-Signature": sign(get_settings().bob_callbox_secret, ts, body),
            "Content-Type": "application/json"}


# --- Numéros ------------------------------------------------------------------------------------------------------

def fr_number(raw) -> str | None:
    """« 06 12 34 56 78 », « +33612345678 », « 0033 6… » → +33612345678 ; sinon None."""
    digits = call_consent.norm(raw)
    if not digits:
        return None
    e164 = "+" + digits
    return e164 if _E164_FR.match(e164) else None


def spoken(e164: str | None) -> str | None:
    """+33478123456 → « 04 78 12 34 56 »."""
    if not e164 or not _E164_FR.match(e164):
        return None
    national = "0" + e164[3:]
    return " ".join(national[i:i + 2] for i in range(0, 10, 2))


def speakable(text: str | None) -> str | None:
    """Lot 171 — « +33744177430 » ou « 0744177430 » → « 07 44 17 74 30 » (dit à voix haute) ; un texte libre reste tel quel."""
    text = (text or "").strip()
    if not text:
        return None
    number = fr_number(text) if re.fullmatch(r"[+\d\s.()-]{8,20}", text) else None
    return spoken(number) if number else text[:120]


def masked(e164: str | None) -> str:
    text = spoken(e164)
    if not text:
        return "Numéro masqué" if not e164 else "•• " + e164[-4:]
    return f"{text[:2]} •• •• •• {text[-2:]}"


# --- Horaires -----------------------------------------------------------------------------------------------------

def _minutes(text: str) -> int:
    h, m = text.split(":")
    return int(h) * 60 + int(m)


def plages(hours: dict) -> list[dict]:
    return [{"jour": int(d), "debut": a, "fin": b} for d in sorted(hours or {}, key=int) for a, b in hours[d]]


def is_open(hours: dict, local: datetime) -> bool:
    m = local.hour * 60 + local.minute
    return any(_minutes(a) <= m < _minutes(b) for a, b in (hours or {}).get(str(local.weekday())) or [])


def _hour_text(text: str) -> str:
    h, m = text.split(":")
    return f"{int(h)} h" + (f" {m}" if m != "00" else "")


def reopening(hours: dict, local: datetime) -> str | None:
    """« aujourd'hui à 14 h », « demain à 9 h », « lundi à 9 h 30 » ; None sans horaires."""
    m = local.hour * 60 + local.minute
    for offset in range(8):
        day = (local.weekday() + offset) % 7
        for a, _b in sorted((hours or {}).get(str(day)) or [], key=lambda r: _minutes(r[0])):
            if offset == 0 and _minutes(a) <= m:
                continue
            when = "aujourd'hui" if offset == 0 else "demain" if offset == 1 else _DAYS[day]
            return f"{when} à {_hour_text(a)}"
    return None


def hours_text(hours: dict) -> str | None:
    parts = []
    for d in range(7):
        ranges = (hours or {}).get(str(d)) or []
        if ranges:
            parts.append(f"{_DAYS[d]} " + ", ".join(f"{_hour_text(a)} – {_hour_text(b)}" for a, b in ranges))
    return " ; ".join(parts) or None


# --- Agence -------------------------------------------------------------------------------------------------------

async def get_agent(db, tenant, create: bool = False) -> PhoneAgent | None:
    agent = (await db.execute(select(PhoneAgent).where(PhoneAgent.tenant_id == tenant.id))).scalar_one_or_none()
    if agent is None and create:
        from app.services import booking

        settings = await booking.load_settings(db, tenant.id)
        agent = PhoneAgent(tenant_id=tenant.id, display_name=tenant.name[:80], minutes_cap=get_settings().phone_minutes_cap,
                           hours=dict(getattr(settings, "opening_hours", None) or {}),
                           whatsapp_text=await default_whatsapp_text(db, tenant))
        db.add(agent)
        await db.flush()
    return agent


async def default_whatsapp_text(db, tenant) -> str | None:
    from app.models.whatsapp_account import WhatsAppAccount

    account = (await db.execute(select(WhatsAppAccount).where(WhatsAppAccount.tenant_id == tenant.id))).scalars().first()
    number = spoken(fr_number(getattr(account, "display_phone_number", None)))
    if not number:
        return None
    same = fr_number(tenant.phone) == fr_number(account.display_phone_number)
    return f"{number}, le même numéro que celui que vous venez d'appeler" if same else number


def month_start(tenant, now: datetime) -> datetime:
    from app.services.local_time import tenant_zone

    local = now.astimezone(tenant_zone(tenant))
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


async def minutes_this_month(db, tenant, now: datetime | None = None) -> float:
    now = now or now_utc()
    total = (await db.execute(select(func.coalesce(func.sum(PhoneCall.minutes), 0)).where(
        PhoneCall.tenant_id == tenant.id, PhoneCall.created_at >= month_start(tenant, now)))).scalar_one()
    return float(total or 0)


def available(tenant) -> bool:
    """Agence immobilière en France, abonnement payant (inclus dans Bob)."""
    from app.services.business_type import is_real_estate

    from app.services import channels

    return is_real_estate(tenant) and (tenant.country or "").upper() == "FR" and tenant.is_paid \
        and channels.enabled(tenant, "PHONE")  # lot 171 : canal compris dans l'abonnement


def welcome(name: str) -> str:
    return (f"Bonjour, {name}. Je suis Bob, l'assistant IA de l'agence. Cet appel est transcrit par écrit pour "
            "préparer la suite avec l'agence. Que puis-je faire pour vous ?")


def fallback(name: str, whatsapp: str | None, reopen: str | None) -> str:
    text = f"Bonjour, vous êtes bien chez {name}. Nous ne pouvons pas vous répondre pour le moment."
    if reopen:
        text += f" L'agence vous répond {reopen}."
    if whatsapp:
        text += f" Vous pouvez aussi lui écrire sur WhatsApp au {whatsapp}."
    return text + " Merci de votre appel, au revoir."


async def context(db, tenant, now: datetime | None = None, caller: str | None = None) -> dict:
    """Au décroché (règles 1, 5, 6, 7, 9 du contrat)."""
    from app.services import bob_pause
    from app.services.local_time import tenant_zone
    from app.services.real_estate import RENTAL_DOCUMENTS

    now = now or now_utc()
    agent = await get_agent(db, tenant)
    if agent is None or not agent.active:
        raise LookupError("agent coupé")
    local = now.astimezone(tenant_zone(tenant))
    name = agent.display_name or tenant.name
    capped = bob_pause.is_paused(tenant, now) or not available(tenant) \
        or await minutes_this_month(db, tenant, now) >= agent.minutes_cap
    open_now = is_open(agent.hours, local)
    profile = tenant.real_estate_profile or {}
    known = await _customer(db, tenant, caller, create=False) is not None if caller else False
    from app.services import channels

    wa = agent.whatsapp_text if channels.enabled(tenant, "WHATSAPP") else None  # lot 171 : téléphone seul
    return {"accueil": welcome(name), "ouvert_maintenant": open_now,
            # Lot 171 — multicanal : la personne a déjà échangé avec l'agence. Ne rien lui lire de ce qui est noté
            # (un numéro affiché peut être falsifié) ; seulement ne pas redemander tout le projet.
            "client_connu": known,
            "reouverture_texte": None if open_now else reopening(agent.hours, local),
            "adresse_texte": profile.get("address") or getattr(tenant, "pickup_address", None),
            "whatsapp_texte": wa,
            "transfert_possible": bool(agent.transfer_number) and open_now,
            "plafond_atteint": bool(capped),
            "message_secours": fallback(name, wa, reopening(agent.hours, local)),
            "question_rappel": f"Acceptez-vous qu'un conseiller de {name} vous rappelle au sujet de votre projet ?",
            "pieces_location": [p.strip() for p in RENTAL_DOCUMENTS.split(";") if p.strip()],
            "instructions": f"Horaires de l'agence : {hours_text(agent.hours) or 'non précisés'}."
            + (" La personne a déjà échangé avec l'agence : ne lui lis rien de ce qui est noté, ne lui redemande pas"
               " tout son projet, complète seulement ce qui manque." if known else "")}


# --- Appel, client et conversation ------------------------------------------------------------------------------

async def _call(db, tenant, ref: str, caller: str | None) -> PhoneCall:
    ref = str(ref or "")[:64]
    if not ref:
        raise VoiceError("appel_id manquant")
    call = (await db.execute(select(PhoneCall).where(PhoneCall.call_ref == ref))).scalar_one_or_none()
    if call is not None and call.tenant_id != tenant.id:
        raise VoiceError("appel_id déjà utilisé par une autre agence")
    if call is None:
        call = PhoneCall(tenant_id=tenant.id, call_ref=ref, caller=caller if caller and _E164.match(caller) else None,
                         started_at=now_utc())
        db.add(call)
        await db.flush()
    return call


async def _customer(db, tenant, phone: str | None, create: bool) -> Customer | None:
    digits = call_consent.norm(phone)
    if not digits:
        return None
    customer = (await db.execute(select(Customer).where(Customer.tenant_id == tenant.id,
                                                        Customer.whatsapp_number == digits))).scalars().first()
    if customer is None and create:
        customer = Customer(tenant_id=tenant.id, whatsapp_number=digits, acquisition_source="PHONE")
        db.add(customer)
        await db.flush()
    return customer


async def _conversation(db, tenant, customer) -> Conversation:
    conv = (await db.execute(select(Conversation).where(
        Conversation.tenant_id == tenant.id, Conversation.customer_id == customer.id).order_by(
        Conversation.created_at.desc()))).scalars().first()
    if conv is None:
        conv = Conversation(tenant_id=tenant.id, customer_id=customer.id)
        db.add(conv)
        await db.flush()
    return conv


def _name(customer, nom: str | None) -> None:
    nom = (nom or "").strip()[:120]
    if nom and customer is not None and not (customer.first_name or customer.last_name):
        customer.first_name = nom


def _phone_arg(args: dict, payload: dict) -> str | None:
    return fr_number(args.get("telephone")) or (payload.get("appelant") if _E164.match(str(payload.get("appelant") or "")) else None)


# --- Biens --------------------------------------------------------------------------------------------------------

def _money(value) -> str:
    from decimal import Decimal

    return f"{Decimal(str(value)):,.0f}".replace(",", "\u202f") + " €"


def price_text(product) -> str:
    rental = (product.sheet or {}).get("transaction") == "Location"
    return f"{_money(product.price)} par mois charges comprises" if rental else f"{_money(product.price)} honoraires inclus"


def short_title(product) -> str:
    from app.services.real_estate import card_detail

    detail = card_detail(product)
    return f"{product.name} ({detail})" if detail else product.name


async def _properties(db, tenant) -> list:
    from app.services.product_sheets import is_property
    from app.services.property_ad import rental_banned

    rows = (await db.execute(select(Product).where(Product.tenant_id == tenant.id, Product.active.is_(True)))).scalars().all()
    return [p for p in rows if is_property(p.bob_category) and (p.stock_quantity or 0) > 0 and not rental_banned(p)]


async def tool_rechercher_biens(db, tenant, args: dict, payload: dict) -> dict:
    from app.services import real_estate

    tx = {"VENTE": "Vente", "LOCATION": "Location"}.get(str(args.get("transaction") or "").upper())
    kind = str(args.get("type_bien") or "").upper() or None
    lieu = str(args.get("lieu") or "").strip()[:80] or None
    budget = args.get("budget_max")
    try:
        budget = float(budget) if budget not in (None, "") else None
        rooms = int(args["pieces_min"]) if args.get("pieces_min") not in (None, "") else None
        surface = int(args["surface_min"]) if args.get("surface_min") not in (None, "") else None
    except (TypeError, ValueError):
        raise VoiceError("Critères invalides (budget, pièces et surface : des nombres).")
    found = [p for p in await _properties(db, tenant)
             if real_estate.matches(p, transaction=tx, property_type=kind, min_rooms=rooms, min_surface=surface)
             and (budget is None or float(p.price or 0) <= budget)]
    if lieu:
        near = [p for p in found if real_estate.matches(p, city=lieu)]
        found = near or found
    biens = [{"bien_id": str(p.id), "titre_court": short_title(p), "prix_texte": price_text(p),
              "quartier": (p.sheet or {}).get("district") or (p.sheet or {}).get("commune") or (p.sheet or {}).get("city")}
             for p in found[:5]]
    if not biens:
        return {"a_dire": "Je n'ai pas de bien disponible qui corresponde exactement. Je peux noter votre recherche "
                          "pour que l'agence vous prévienne.", "donnees": {"biens": []}}
    return {"a_dire": None, "donnees": {"biens": biens}}


async def tool_fiche_bien(db, tenant, args: dict, payload: dict) -> dict:
    from app.services.property_ad import rental_banned

    try:
        pid = uuid.UUID(str(args.get("bien_id")))
    except (TypeError, ValueError):
        raise VoiceError("bien_id invalide")
    p = await db.get(Product, pid)
    if p is None or p.tenant_id != tenant.id or not p.active:
        raise VoiceError("Ce bien n'est plus proposé par l'agence.")
    sheet = p.sheet or {}
    if rental_banned(p):
        raise VoiceError("Ce bien n'est pas disponible à la location.")
    details = [f"{sheet[k]}{u}" for k, u in (("surface", " m²"), ("rooms", " pièces"), ("floor", " étage"),
                                              ("bedrooms", " chambres")) if sheet.get(k)]
    dpe = None
    if sheet.get("dpe"):
        dpe = f"classe énergie {sheet['dpe']}" + (f", classe climat {sheet['ges']}" if sheet.get("ges") else "")
    data = {"titre_court": short_title(p), "prix_texte": price_text(p), "honoraires_texte": sheet.get("fees"),
            "details": ", ".join(details) or None, "dpe_texte": dpe, "charges_texte": sheet.get("charges"),
            "disponible": (p.stock_quantity or 0) > 0}
    say = f"{data['titre_court']}, {data['prix_texte']}." + (f" DPE : {dpe}." if dpe else "")
    return {"a_dire": say, "donnees": data}


# --- Rendez-vous et fiche projet (mêmes verrous que sur WhatsApp) ------------------------------------------------

async def tool_creneaux(db, tenant, args: dict, payload: dict) -> dict:
    from datetime import date

    from app.services import booking
    from app.services.local_time import tenant_zone

    settings = await booking.load_settings(db, tenant.id)
    if not booking.booking_enabled(settings):
        return {"a_dire": None, "donnees": {"en_ligne": False, "creneaux": []}}
    zone, now = tenant_zone(tenant), now_utc()
    day = None
    if args.get("jour"):
        try:
            day = date.fromisoformat(str(args["jour"]))
        except ValueError:
            raise VoiceError("jour au format AAAA-MM-JJ")
    part = args.get("moment") if args.get("moment") in booking.PARTS_OF_DAY else None
    slots = await booking.free_slots(db, tenant, settings, zone, now, day=day, part=part)
    if not slots and (day or part):
        slots = await booking.free_slots(db, tenant, settings, zone, now)
    items = [{"creneau": s["slot"], "libelle": s["label"]} for s in booking.slots_for_ai(slots[:3], zone)]
    return {"a_dire": None, "donnees": {"en_ligne": True, "creneaux": items, **booking.today_for_ai(now, zone)}}


async def _executor(db, tenant, customer):
    from app.agents.tools import ToolExecutor

    conv = await _conversation(db, tenant, customer)
    return ToolExecutor(db, tenant.id, conv, customer_id=customer.id, business_type=tenant.business_type), conv


async def tool_prendre_rdv(db, tenant, args: dict, payload: dict) -> dict:
    kind = str(args.get("type_rdv") or "").upper()
    if kind not in KINDS:
        raise VoiceError("type_rdv : VISITE, ESTIMATION, AGENCE ou APPEL")
    nom = str(args.get("nom") or "").strip()
    if not nom:
        raise VoiceError("Demandez d'abord le nom de la personne.")
    phone = _phone_arg(args, payload)
    if not phone:
        raise VoiceError("Demandez un numéro où joindre la personne (numéro masqué).")
    customer = await _customer(db, tenant, phone, create=True)
    _name(customer, nom)
    if args.get("email") and not customer.email:
        from app.services.immo100 import clean_email

        customer.email = clean_email(str(args["email"]))
    executor, conv = await _executor(db, tenant, customer)
    tool = {"kind": kind, "notes": ("Pris par téléphone (Bob). " + str(args.get("notes") or "")).strip()[:500]}
    if args.get("creneau"):
        tool["slot"] = str(args["creneau"])
    elif args.get("disponibilites"):
        tool["availability"] = str(args["disponibilites"])[:300]
        executor.client_chose_other_time = True
    if args.get("bien_id"):
        tool["product_id"] = str(args["bien_id"])
    result = await executor.execute("request_appointment", tool)
    call = await _call(db, tenant, payload.get("appel_id"), payload.get("appelant"))
    call.customer_id = customer.id
    if result.get("status") == "appointment_confirmed":
        await _booking_emails(db, tenant, customer, conv, executor.booking_outbox)
        return {"a_dire": f"C'est noté : {KINDS[kind]} {result['when']}. L'agence vous attend.",
                "donnees": {"statut": "CONFIRME", "quand": result["when"]}}
    if result.get("status") == "appointment_requested":
        return {"a_dire": "C'est noté. Un conseiller de l'agence vous confirmera le rendez-vous.",
                "donnees": {"statut": "DEMANDE_TRANSMISE"}}
    slots = [{"creneau": s["slot"], "libelle": s["label"]} for s in (result.get("slots") or [])[:3]]
    raise VoiceError(result.get("error") or "Rendez-vous non enregistré." + (" Créneaux libres : " + ", ".join(s["libelle"] for s in slots) if slots else ""))


async def _booking_emails(db, tenant, customer, conv, appointments) -> None:
    from app.services import appointment_service
    from app.services.calendar_invite import event_for
    from app.services.email_service import send_email
    from app.services.handoff_service import alert_emails, commercial_for_customer, conversation_link, customer_display_name
    from app.services.local_time import tenant_zone
    from app.services.prospect import build_fiche

    emails = []
    for appointment in appointments:
        subject, body = appointment_service.booking_alert_email(
            appointment, customer_display_name(customer), tenant_zone(tenant), conversation_link(conv),
            await build_fiche(db, tenant, customer))
        invite = await event_for(db, tenant, appointment, customer_display_name(customer), conversation_link(conv))
        emails += alert_emails(tenant.email, await commercial_for_customer(db, customer),
                               "[Bob au téléphone] " + subject, body, invite=invite)
    await db.commit()
    for email in emails:
        try:
            send_email(**email)
        except Exception:  # noqa: BLE001 — un e-mail perdu ne casse jamais l'appel
            logger.warning("Bob au téléphone : alerte de rendez-vous non envoyée")


PROJECT_FIELDS = {"type_bien": "property_type", "lieu": "zone", "budget": "budget", "delai": "timeline",
                  "pieces_min": "rooms_min", "surface_min": "surface_min", "financement": "financing",
                  "doit_vendre": "must_sell", "meuble": "furnished", "garant": "guarantor", "entree": "move_in",
                  "adresse_bien": "address", "surface": "surface", "pieces": "rooms", "occupation": "occupancy",
                  "dpe": "dpe", "motivation": "motivation", "criteres": "criteria"}


async def tool_fiche_projet(db, tenant, args: dict, payload: dict) -> dict:
    project = str(args.get("projet") or "").upper()
    if project not in ("ACHAT", "LOCATION", "VENTE", "GESTION"):
        raise VoiceError("projet : ACHAT, LOCATION, VENTE ou GESTION")
    phone = _phone_arg(args, payload)
    if not phone:
        raise VoiceError("Demandez un numéro où joindre la personne (numéro masqué).")
    customer = await _customer(db, tenant, phone, create=True)
    _name(customer, args.get("nom"))
    executor, _conv = await _executor(db, tenant, customer)
    tool = {"project": project, **{PROJECT_FIELDS[k]: v for k, v in args.items() if k in PROJECT_FIELDS and v not in (None, "")}}
    result = await executor.execute("update_property_project", tool)
    if result.get("error"):
        raise VoiceError(str(result["error"]))
    call = await _call(db, tenant, payload.get("appel_id"), payload.get("appelant"))
    call.customer_id, call.project = customer.id, project
    return {"a_dire": None, "donnees": {"enregistre": True, "suite": result.get("instruction")}}


# --- Accord de rappel et message ------------------------------------------------------------------------------------

async def tool_accord_rappel(db, tenant, args: dict, payload: dict) -> dict:
    answer = str(args.get("reponse") or "").upper()
    phone = _phone_arg(args, payload)
    if answer not in ("OUI", "NON", "NE_PLUS_APPELER"):
        raise VoiceError("reponse : OUI, NON ou NE_PLUS_APPELER")
    if not phone:
        raise VoiceError("Demandez le numéro de la personne et relisez-le chiffre par chiffre.")
    customer = await _customer(db, tenant, phone, create=False)
    if answer == "NE_PLUS_APPELER":
        await call_consent.withdraw(db, tenant.id, phone, "INBOUND_CALL")
        return {"a_dire": "C'est noté : l'agence ne vous appellera plus.", "donnees": {"enregistre": True}}
    await call_consent.record(db, tenant.id, phone, accepted=answer == "OUI", source="INBOUND_CALL",
                              recorded_by="BOB_TELEPHONE", customer_id=customer.id if customer else None,
                              detail="Appel décroché par Bob au téléphone",
                              question_text=str(args.get("question") or "")[:400] or None)
    say = "Merci, c'est noté : un conseiller pourra vous rappeler." if answer == "OUI" else "Très bien, c'est noté."
    return {"a_dire": say, "donnees": {"enregistre": True}}


async def tool_message_agence(db, tenant, args: dict, payload: dict) -> dict:
    message = str(args.get("message") or "").strip()[:500]
    if not message:
        raise VoiceError("message vide")
    call = await _call(db, tenant, payload.get("appel_id"), payload.get("appelant"))
    entry = {"nom": str(args.get("nom") or "").strip()[:120] or None, "telephone": _phone_arg(args, payload),
             "objet": str(args.get("objet") or "").strip()[:30] or None, "message": message,
             "urgent": bool(args.get("urgent")), "a": now_utc().isoformat()}
    call.messages = [*(call.messages or []), entry]
    if entry["urgent"]:
        call.urgent = True
        await db.commit()
        _send_urgent(tenant, call, entry)
        return {"a_dire": "J'ai transmis votre message en urgence à l'agence.", "donnees": {"enregistre": True}}
    return {"a_dire": "J'ai bien noté votre message pour l'agence.", "donnees": {"enregistre": True}}


def _space_link() -> str:
    from app.services import brand

    try:
        return brand.espace_base().rstrip("/") + "/dashboard/?tab=telephone"
    except Exception:  # noqa: BLE001
        return get_settings().public_base_url.rstrip("/") + "/dashboard/?tab=telephone"


def _send_urgent(tenant, call: PhoneCall, entry: dict) -> None:
    from app.services.email_service import send_email

    who = entry.get("nom") or "Une personne"
    phone = spoken(entry.get("telephone")) or "numéro masqué"
    body = (f"Bonjour,\n\nBob a reçu un appel urgent pour {tenant.name}.\n\n{who} ({phone})"
            + (f" — {entry['objet']}" if entry.get("objet") else "") + f" :\n« {entry['message']} »\n\n"
            f"Voir l'appel dans votre espace : {_space_link()}\n\nBob au téléphone")
    try:
        send_email(to=tenant.email, subject=f"[Urgent] Appel pour {tenant.name} : {entry.get('objet') or who}", body=body)
    except Exception:  # noqa: BLE001
        logger.warning("Bob au téléphone : message urgent non envoyé")


TOOLS = {"rechercher_biens": tool_rechercher_biens, "fiche_bien": tool_fiche_bien, "creneaux": tool_creneaux,
         "prendre_rdv": tool_prendre_rdv, "fiche_projet": tool_fiche_projet, "accord_rappel": tool_accord_rappel,
         "message_agence": tool_message_agence}


async def run_tool(db, tenant, name: str, payload: dict) -> dict:
    args = payload.get("arguments") if isinstance(payload.get("arguments"), dict) else {}
    try:
        out = await TOOLS[name](db, tenant, args, payload)
        call = await _call(db, tenant, payload.get("appel_id"), payload.get("appelant"))
        call.tools = [*(call.tools or []), name][:60]
        await db.commit()
        return {"ok": True, "a_dire": out.get("a_dire"), "donnees": out.get("donnees") or {}, "erreur": None}
    except (VoiceError, call_consent.ConsentError) as exc:
        await db.rollback()
        return {"ok": False, "a_dire": None, "donnees": {}, "erreur": str(exc)}


# --- Fin d'appel ---------------------------------------------------------------------------------------------------

async def end_call(db, tenant, payload: dict) -> PhoneCall:
    issue = str(payload.get("issue") or "")
    if issue not in OUTCOMES:
        raise VoiceError("issue inconnue")
    call = await _call(db, tenant, payload.get("appel_id"), payload.get("appelant"))
    if call.ended_at is not None:
        return call  # idempotent
    try:
        started = datetime.fromisoformat(str(payload.get("debut")).replace("Z", "+00:00"))
        duration = max(0, int(payload.get("duree_s") or 0))
    except (TypeError, ValueError):
        raise VoiceError("debut ou duree_s invalide")
    call.started_at = started if started.tzinfo else started.replace(tzinfo=timezone.utc)
    call.duration_s = duration
    counted = payload.get("minutes_comptees")
    call.minutes = round(float(counted), 2) if isinstance(counted, (int, float)) and counted >= 0 else math.ceil(duration) / 60
    call.outcome = issue
    call.project = payload.get("projet") if payload.get("projet") in PROJECTS else call.project
    call.summary = str(payload.get("resume") or "")[:600]
    lines = payload.get("transcription") if isinstance(payload.get("transcription"), list) else []
    call.transcript = [{"role": "agent" if x.get("role") == "agent" else "appelant", "texte": str(x.get("texte") or "")[:2000],
                        "t": x.get("t") if isinstance(x.get("t"), (int, float)) else None}
                       for x in lines[:400] if isinstance(x, dict)]
    if isinstance(payload.get("outils"), list):
        call.tools = [str(t)[:40] for t in payload["outils"][:60]]
    call.ended_at = now_utc()
    customer = await _customer(db, tenant, call.caller, create=False)
    if customer is None and call.customer_id:
        customer = await db.get(Customer, call.customer_id)
    if customer is not None:
        call.customer_id = customer.id
        conv = (await db.execute(select(Conversation).where(Conversation.tenant_id == tenant.id,
                                                            Conversation.customer_id == customer.id).order_by(
            Conversation.created_at.desc()))).scalars().first()
        if conv is not None:
            mins = max(1, round(duration / 60))
            db.add(Message(tenant_id=tenant.id, conversation_id=conv.id, sender=MessageSender.SYSTEM, message_type="phone_call",
                           content=f"Appel décroché par Bob ({mins} min, {OUTCOMES[issue].lower()}) : {call.summary}"[:2000]))
    await db.commit()
    return call


# --- Récapitulatif (12 h et 19 h, heure de Paris) et purge ------------------------------------------------------

def digest_email(tenant, calls: list[PhoneCall], zone) -> tuple[str, str]:
    from app.services.local_time import format_local

    todo = [c for c in calls if c.outcome in TO_TREAT]
    subject = (f"Bob au téléphone — {len(calls)} appel{'s' if len(calls) > 1 else ''}"
               + (f", dont {len(todo)} à traiter" if todo else ""))
    lines = [f"Bonjour,\n\nVoici les appels auxquels Bob a répondu pour {tenant.name}.\n"]
    for c in sorted(calls, key=lambda c: c.started_at or c.created_at):
        when = format_local(c.started_at or c.created_at, zone)
        mins = max(1, round((c.duration_s or 0) / 60))
        lines.append(f"• {when} · {masked(c.caller)} · {OUTCOMES.get(c.outcome or '', 'Appel')} ({mins} min)\n  {c.summary or ''}")
    lines.append(f"\nVoir les appels et les transcriptions : {_space_link()}\n\nLa transcription complète n'est jamais envoyée par e-mail.\n\nBob au téléphone")
    return subject, "\n".join(lines)


async def digest(db, now: datetime | None = None) -> int:
    from app.models.tenant import Tenant
    from app.services.email_service import send_email
    from app.services.local_time import tenant_zone

    now = now or now_utc()
    rows = (await db.execute(select(PhoneCall).where(PhoneCall.ended_at.is_not(None), PhoneCall.notified_at.is_(None)))).scalars().all()
    by_tenant: dict = {}
    for call in rows:
        by_tenant.setdefault(call.tenant_id, []).append(call)
    sent = 0
    for tenant_id, calls in by_tenant.items():
        tenant = await db.get(Tenant, tenant_id)
        if tenant is None or not tenant.email:
            continue
        subject, body = digest_email(tenant, calls, tenant_zone(tenant))
        for c in calls:
            c.notified_at = now
        await db.commit()
        try:
            send_email(to=tenant.email, subject=subject, body=body)
            sent += 1
        except Exception:  # noqa: BLE001
            logger.warning("Bob au téléphone : récapitulatif non envoyé")
    return sent


async def purge(db, now: datetime | None = None) -> int:
    now = now or now_utc()
    result = await db.execute(delete(PhoneCall).where(PhoneCall.created_at < now - RETENTION))
    await db.commit()
    return result.rowcount or 0


# --- CallBoxAI (appelé par Bob) ------------------------------------------------------------------------------------

LOG_KEEP = 200
_ID_RE = re.compile(r"[0-9a-fA-F-]{20,}")


def _clean_path(path: str) -> str:
    return _ID_RE.sub("…", path.split("?")[0])[:80]


async def log_exchange(direction: str, method: str, path: str, tenant_id=None, status: int | None = None,
                       ms: int | None = None, error: str | None = None) -> None:
    """Lot 171 — journal Bob ↔ CallBoxAI dans sa propre session (jamais dans la transaction d'un appel), 200 derniers."""
    from app.core.database import AsyncSessionLocal
    from app.models.phone_agent import CallboxExchange

    try:
        async with AsyncSessionLocal() as db:
            db.add(CallboxExchange(direction=direction, method=method, path=_clean_path(path), tenant_id=tenant_id,
                                   status=status, ms=ms, error=(error or None) and str(error)[:160]))
            await db.flush()
            keep = select(CallboxExchange.id).order_by(CallboxExchange.at.desc()).limit(LOG_KEEP)
            await db.execute(delete(CallboxExchange).where(CallboxExchange.id.not_in(keep.scalar_subquery())))
            await db.commit()
    except Exception:  # noqa: BLE001 — le journal ne casse jamais un appel
        logger.warning("Journal CallBoxAI non écrit")


def _reason(code: int, data: dict) -> str | None:
    if code == 200:
        return None
    detail = data.get("detail") if isinstance(data, dict) else None
    detail = detail if isinstance(detail, str) else None
    hints = {401: "Signature refusée (secret différent ou horloge décalée)", 404: "Adresse inconnue chez CallBoxAI",
             402: "Compte du fournisseur de voix bloqué (paiement)", 503: "CallBoxAI pas configuré"}
    return (detail or hints.get(code) or f"Réponse {code}")[:160]


async def _callbox(method: str, path: str, payload: dict | None = None, tenant_id=None) -> tuple[int, dict]:
    import httpx

    settings = get_settings()
    if not settings.bob_callbox_secret:
        raise VoiceError("Service téléphonique pas encore branché (secret absent).")
    body = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else b""
    url = settings.callbox_api_url.rstrip("/") + path
    start = _time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.request(method, url, content=body, headers=signed_headers(body))
    except Exception as exc:
        await log_exchange("OUT", method, path, tenant_id, None, int((_time.monotonic() - start) * 1000),
                           f"Injoignable : {type(exc).__name__}")
        raise
    try:
        data = response.json()
    except ValueError:
        data = {}
    data = data if isinstance(data, dict) else {}
    await log_exchange("OUT", method, path, tenant_id, response.status_code, int((_time.monotonic() - start) * 1000),
                       _reason(response.status_code, data))
    return response.status_code, data


async def health() -> dict:
    """« Tester la liaison » : GET /sante signé (contrat 1.1). Ne change rien chez CallBoxAI."""
    if not get_settings().bob_callbox_secret:
        return {"ok": False, "message": "Secret BOB_CALLBOX_SECRET absent du .env de Bob."}
    try:
        code, data = await _callbox("GET", "/sante")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"CallBoxAI injoignable ({type(exc).__name__}) : vérifiez l'adresse {get_settings().callbox_api_url}."}
    if code == 200:
        return {"ok": True, "message": "Liaison OK : signature acceptée par CallBoxAI."}
    if code == 404:
        return {"ok": False, "message": "CallBoxAI n'a pas encore l'adresse GET /sante (contrat 1.1)."}
    return {"ok": False, "message": _reason(code, data) or f"Réponse {code}"}


def activation_payload(tenant, agent: PhoneAgent) -> dict:
    transfer = None
    if agent.transfer_number:
        transfer = {"numero": agent.transfer_number, "plages": plages(agent.hours)}
    return {"actif": bool(agent.active), "nom_affiche": agent.display_name or tenant.name,
            "ville": ((tenant.real_estate_profile or {}).get("city") or None), "horaires": plages(agent.hours),
            "fuseau": "Europe/Paris", "transfert": transfer,
            "url_bob": get_settings().public_base_url.rstrip("/") + "/api/v1/voix",
            "plafond_minutes_mois": agent.minutes_cap}


async def sync(db, tenant, agent: PhoneAgent) -> PhoneAgent:
    """PUT /agences/{id} : crée, met à jour ou coupe ; garde le numéro de renvoi et l'état renvoyés."""
    try:
        before = agent.status
        code, data = await _callbox("PUT", f"/agences/{tenant.id}", activation_payload(tenant, agent), tenant.id)
    except VoiceError as exc:
        agent.sync_error = str(exc)[:200]
        agent.status = "EN_PREPARATION" if agent.active else "OFF"
        await db.commit()
        return agent
    except Exception:  # noqa: BLE001 — CallBoxAI injoignable
        agent.sync_error = "Service téléphonique injoignable : nouvel essai automatique."
        agent.status = "ERREUR" if agent.active else "OFF"
        await db.commit()
        return agent
    agent.synced_at = now_utc()
    if code != 200:
        agent.sync_error = f"Réponse {code} du service téléphonique."
        agent.status = "ERREUR" if agent.active else "OFF"
    else:
        agent.sync_error = None
        number = data.get("numero_renvoi")
        if number and _E164_FR.match(str(number)):
            agent.forward_number, agent.forward_number_text = number, data.get("numero_renvoi_texte") or spoken(number)
        agent.message = (str(data.get("message") or "")[:300]) or None
        state = data.get("statut")
        agent.status = "OFF" if not agent.active else ("ACTIF" if state == "ACTIF" and agent.forward_number else "EN_PREPARATION")
        if agent.status == "ACTIF" and before != "ACTIF":
            _send_ready(tenant, agent)  # lot 171 : « Votre numéro de renvoi est prêt »
    await db.commit()
    return agent


def _send_ready(tenant, agent: PhoneAgent) -> None:
    from app.services.email_service import send_email

    body = (f"Bonjour,\n\nBob au téléphone est prêt pour {tenant.name}.\n\nRenvoyez vos appels vers ce numéro : "
            f"{agent.forward_number_text}\n\nChez votre opérateur, réglez un renvoi d'appel vers ce numéro : quand personne ne "
            "décroche (après 4 sonneries), quand la ligne est occupée, et en dehors de vos horaires d'ouverture. Votre "
            "numéro ne change pas, et vous pouvez arrêter le renvoi à tout moment.\n\nAvant, vous pouvez essayer Bob dans "
            f"votre navigateur : {_space_link()}\n\nBob au téléphone")
    try:
        send_email(to=tenant.email, subject="Bob au téléphone : votre numéro de renvoi est prêt", body=body)
    except Exception:  # noqa: BLE001
        logger.warning("Bob au téléphone : e-mail « numéro prêt » non envoyé")


async def trial(tenant) -> str:
    code, data = await _callbox("POST", f"/agences/{tenant.id}/essai", {}, tenant.id)
    if code == 429:
        raise VoiceError("5 essais par jour au plus : réessayez demain.")
    if code != 200 or not str(data.get("url") or "").startswith("https://"):
        raise VoiceError("L'essai n'est pas disponible pour le moment.")
    return data["url"]


def call_view(c: PhoneCall, full: bool = False) -> dict:
    out = {"id": str(c.id), "started_at": (c.started_at or c.created_at).isoformat() if (c.started_at or c.created_at) else None,
           "duration_s": c.duration_s, "caller": masked(c.caller), "outcome": c.outcome,
           "outcome_label": OUTCOMES.get(c.outcome or "", "En cours"), "to_treat": c.outcome in TO_TREAT or c.urgent,
           "urgent": c.urgent, "project": c.project, "summary": c.summary,
           "customer_id": str(c.customer_id) if c.customer_id else None,
           "messages": [{k: v for k, v in m.items() if k != "telephone"} for m in (c.messages or [])]}
    if full:
        out["transcript"] = c.transcript or []
    return out
