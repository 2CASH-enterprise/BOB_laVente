"""
Lot 61 — prospection d'AgenC'AI (Super Admin → Prospection), choix du 10/10 : 1A (suivi et canaux manuels ;
emails automatiques au lot 62), 2A (le lien mène à la page de présentation), 3A (Super Admins seulement).

Parcours suivi, étape par étape :
  ajouté → contacté → a cliqué → démo essayée → compte créé → activé → payant
- « contacté » : noté à la main (appel, WhatsApp depuis son téléphone, visite, salon, email…) ;
- « a cliqué » : le lien personnel /p/CODE (les robots d'aperçu de lien — WhatsApp, Facebook, Slack… — ne
  comptent pas) ; il dépose le code dans le navigateur pendant 30 jours ;
- « démo » et « compte créé » : la démo et l'inscription faites avec ce code (ou, pour l'inscription, avec
  l'email du prospect, ou depuis sa démo) ;
- « activé » : la boutique a connecté son numéro WhatsApp et reçu un premier vrai message client ;
- « payant » : le Super Admin a renseigné « payé jusqu'au ».
Rien n'est jamais envoyé au prospect par Bob dans ce lot (pas de WhatsApp automatique : interdit par Meta).
"""
import logging
import re
import secrets
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select

logger = logging.getLogger(__name__)

# Lot 167 — plus de cookie « bob_p » (non nécessaire au sens de la CNIL) : la page de démo lit le code dans son adresse
# et l'envoie dans cet en-tête à chaque appel de la visite. Rien n'est gardé dans le navigateur.
HEADER = "x-bob-prospect"


def visit_code(request, header: str = HEADER) -> str:
    """Code envoyé par la page pendant la visite (en-tête), en minuscules ; vide sinon."""
    if request is None:
        return ""
    return (request.headers.get(header) or "").strip().lower()[:48]

CODE_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # sans 0/o, 1/l/i : lisible à voix haute
CODE_LENGTH = 6
FOLLOW_UP_DAYS = 4        # contacté sans clic depuis 4 jours : à relancer
RETENTION_DAYS = 365      # un prospect resté sans réaction est effacé au bout d'un an

STAGES = [
    ("ADDED", "Ajouté"), ("CONTACTED", "Contacté"), ("CLICKED", "A cliqué"), ("DEMO", "Démo essayée"),
    ("SIGNED_UP", "Compte créé"), ("ACTIVATED", "Activé"), ("PAID", "Payant"),
]
STAGE_INDEX = {key: i for i, (key, _) in enumerate(STAGES)}
CHANNELS = {"WHATSAPP": "WhatsApp", "PHONE": "Appel", "EMAIL": "Email", "SMS": "SMS", "VISIT": "Visite",
            "EVENT": "Salon, événement", "OTHER": "Autre"}
STATUSES = {"ACTIVE": "En cours", "NOT_INTERESTED": "Pas intéressé", "UNSUBSCRIBED": "Ne plus contacter",
            "INVALID": "Coordonnées invalides"}
SECTORS = {"ONLINE_STORE": "Commerce", "CAR_DEALERSHIP": "Concession auto / moto",
           "INSURANCE_BROKER": "Courtier / agent d'assurance", "REAL_ESTATE": "Agence immobilière",
           "RESTAURANT": "Restaurant", "SOFTWARE": "Éditeur de logiciel"}
# Lots 130 / 137 — secteurs dont le lien ouvre le diagnostic gratuit chez Naomy (…/audit/CODE), et qui attendent
# l'interrupteur de lancement (restaurants_enabled) pour partir dans la liste du jour et les e-mails.
AUDIT_SECTORS = frozenset({"RESTAURANT", "SOFTWARE"})
EVENT_LABELS = {"ADDED": "Ajouté", "CONTACT": "Contacté", "CLICK": "A cliqué sur son lien", "DEMO": "A essayé la démo",
                "SIGNUP": "A créé son compte", "STATUS": "Statut", "NOTE": "Note",
                "OPEN": "A ouvert un email (indicatif)", "REPLY": "A répondu"}
# Robots qui ouvrent les liens pour en faire un aperçu : un aperçu n'est pas un clic du prospect.
BOT_AGENTS = re.compile(r"bot|crawl|spider|preview|facebookexternalhit|whatsapp|telegram|slack|discord|skype|"
                        r"embedly|vkshare|curl|wget|python-|go-http|okhttp|headless|lighthouse", re.I)


class ProspectError(ValueError):
    """Refus : message montré tel quel."""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def is_bot(user_agent: str | None) -> bool:
    return not user_agent or bool(BOT_AGENTS.search(user_agent))


async def new_code(db) -> str:
    from app.models.prospect import Prospect

    for _ in range(20):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if (await db.execute(select(Prospect.id).where(Prospect.code == code))).first() is None:
            return code
    raise ProspectError("Impossible de créer un code unique : réessayez")


def clean_email(value: str | None) -> str | None:
    from app.services.insurance_contracts import _email

    value = (value or "").strip()
    if not value:
        return None
    try:
        return _email(value)
    except ValueError:
        raise ProspectError(f"Email invalide : {value[:80]}") from None


def clean_phone(value: str | None, country: str) -> str | None:
    from app.services.insurance_contracts import normalize_phone

    if not (value or "").strip():
        return None
    number = normalize_phone(value, country)
    if number is None:
        raise ProspectError(f"Téléphone invalide : {str(value)[:40]}")
    return number


def clean_fields(data: dict, current=None) -> dict:
    """Champs modifiables d'un prospect, nettoyés ; une valeur absente du dictionnaire ne change rien."""
    from app.services.countries import COUNTRY_CODES

    out = {}
    country = (data.get("country") or getattr(current, "country", None) or "CI").strip().upper()
    if country not in COUNTRY_CODES:
        raise ProspectError("Pays non proposé : choisissez-le dans la liste")
    if "country" in data or current is None:
        out["country"] = country
    if "company" in data or current is None:
        company = " ".join(str(data.get("company") or "").split())
        if not company:
            raise ProspectError("Indiquez le nom de l'entreprise")
        out["company"] = company[:200]
    for key, size in (("contact_name", 200), ("city", 120), ("source", 120)):
        if key in data:
            out[key] = " ".join(str(data.get(key) or "").split())[:size] or None
    if "notes" in data:
        out["notes"] = str(data.get("notes") or "").strip()[:2000] or None
    if "sector" in data or current is None:
        sector = data.get("sector") or "ONLINE_STORE"
        if sector not in SECTORS:
            raise ProspectError("Secteur inconnu")
        out["sector"] = sector
    if "email" in data:
        out["email"] = clean_email(data.get("email"))
    if "phone" in data or ("country" in data and current is not None and current.phone):
        out["phone"] = clean_phone(data.get("phone") if "phone" in data else current.phone, country)
    if "next_action_on" in data:
        value = data.get("next_action_on")
        out["next_action_on"] = date.fromisoformat(value) if value else None
    return out


async def find_duplicate(db, email: str | None, phone: str | None, exclude=None):
    from app.models.prospect import Prospect

    conditions = []
    if email:
        conditions.append(func.lower(Prospect.email) == email.lower())
    if phone:
        conditions.append(Prospect.phone == phone)
    if not conditions:
        return None
    from sqlalchemy import or_

    stmt = select(Prospect).where(or_(*conditions))
    if exclude is not None:
        stmt = stmt.where(Prospect.id != exclude)
    return (await db.execute(stmt.limit(1))).scalar_one_or_none()


def add_event(db, prospect, kind: str, detail: str | None = None, channel: str | None = None, actor: str | None = None,
              at: datetime | None = None) -> None:
    from app.models.prospect import ProspectEvent

    db.add(ProspectEvent(prospect_id=prospect.id, kind=kind, channel=channel, detail=(detail or None) and detail[:500],
                         actor=actor, at=at or now_utc()))


# --- Étapes -----------------------------------------------------------------------------------------------

async def tenant_facts(db, tenant_ids: set) -> dict:
    """Boutique → (activée, payante). Activée = numéro WhatsApp connecté et au moins un vrai message client."""
    from app.models.conversation import Message, MessageSender
    from app.models.tenant import Tenant
    from app.models.whatsapp_account import WhatsAppAccount

    ids = {t for t in tenant_ids if t is not None}
    if not ids:
        return {}
    tenants = {t.id: t for t in (await db.execute(select(Tenant).where(Tenant.id.in_(ids)))).scalars().all()}
    connected = set((await db.execute(select(WhatsAppAccount.tenant_id).where(WhatsAppAccount.tenant_id.in_(ids)))).scalars())
    talking = set((await db.execute(select(Message.tenant_id).where(
        Message.tenant_id.in_(ids), Message.sender == MessageSender.CUSTOMER).distinct())).scalars())
    return {tid: (tid in connected and tid in talking and not t.is_demo, t.paid_until is not None and not t.is_demo)
            for tid, t in tenants.items()}


def stage_of(prospect, facts: dict) -> str:
    """Étape la plus avancée atteinte (une étape atteinte compte aussi toutes les précédentes)."""
    activated, paid = facts.get(prospect.tenant_id, (False, False))
    if paid:
        return "PAID"
    if activated:
        return "ACTIVATED"
    if prospect.signed_up_at:
        return "SIGNED_UP"
    if prospect.demo_at:
        return "DEMO"
    if prospect.first_click_at:
        return "CLICKED"
    if prospect.contacted_at:
        return "CONTACTED"
    return "ADDED"


def to_follow_up(prospect, stage: str, today: date, now: datetime | None = None) -> bool:
    """À relancer : date prévue arrivée, ou contacté sans clic depuis 4 jours (jamais un perdu ni un inscrit)."""
    if prospect.status != "ACTIVE" or STAGE_INDEX[stage] >= STAGE_INDEX["SIGNED_UP"]:
        return False
    replied = aware(getattr(prospect, "replied_at", None))
    if replied is not None and (aware(prospect.last_contact_at) is None or aware(prospect.last_contact_at) <= replied):
        return True  # lot 62 : il a répondu à un email, personne ne lui a encore répondu
    if prospect.next_action_on is not None:
        return prospect.next_action_on <= today
    last = aware(prospect.last_contact_at)
    return stage == "CONTACTED" and last is not None and last <= (now or now_utc()) - timedelta(days=FOLLOW_UP_DAYS)


def funnel(prospects: list, stages: dict) -> list[dict]:
    counts = [0] * len(STAGES)
    for p in prospects:
        for i in range(STAGE_INDEX[stages[p.id]] + 1):
            counts[i] += 1
    out = []
    for i, (key, label) in enumerate(STAGES):
        previous = counts[i - 1] if i else None
        out.append({"key": key, "label": label, "count": counts[i],
                    "rate_pct": round(counts[i] * 100 / previous) if previous else None})
    return out


def group_funnel(prospects: list, stages: dict, key_of) -> list[dict]:
    groups: dict = {}
    for p in prospects:
        groups.setdefault(key_of(p) or "—", []).append(p)
    rows = []
    for name, items in groups.items():
        counts = {key: sum(1 for p in items if STAGE_INDEX[stages[p.id]] >= i) for key, i in STAGE_INDEX.items()}
        rows.append({"name": name, "total": len(items), **{k.lower(): v for k, v in counts.items()},
                     "signup_rate_pct": round(counts["SIGNED_UP"] * 100 / len(items)) if items else None})
    return sorted(rows, key=lambda r: (-r["signed_up"], -r["total"], r["name"]))


# --- Lien personnel et rattachement de la démo / de l'inscription ------------------------------------------

# Lot 63 — visuels de prospection par secteur (app/static/visuels) : aperçu du lien, bannière des emails,
# bouton « Télécharger le visuel » de la fiche.
VISUALS = {"ONLINE_STORE": "prospection-commerce.jpg", "CAR_DEALERSHIP": "prospection-concession.jpg",
           "INSURANCE_BROKER": "prospection-courtier.jpg", "REAL_ESTATE": "prospection-immobilier.jpg",
           "RESTAURANT": "prospection-restaurant.jpg"}  # lot 137 : pas encore de visuel logiciel (celui du commerce)


def visual_url(sector: str | None) -> str:
    from app.core.config import get_settings

    return get_settings().public_base_url.rstrip("/") + "/visuels/" + VISUALS.get(sector or "", VISUALS["ONLINE_STORE"])


# Lot 63 — dans l'adresse, le secteur s'écrit en clair (…/demo/?secteur=concession&p=CODE).
SECTOR_SLUGS = {"ONLINE_STORE": "commerce", "CAR_DEALERSHIP": "concession", "INSURANCE_BROKER": "assurance",
                "REAL_ESTATE": "immobilier", "RESTAURANT": "restaurant", "SOFTWARE": "logiciel"}


def sector_from_slug(value: str | None) -> str | None:
    value = (value or "").strip()
    if value in SECTOR_SLUGS:
        return value
    return next((code for code, slug in SECTOR_SLUGS.items() if slug == value.lower()), None)


def demo_url(sector: str | None, code: str | None = None) -> str:
    """Lot 63 — la démo, ouverte sur le secteur s'il est connu ; avec le code du prospect, c'est son lien personnel."""
    from urllib.parse import urlencode

    from app.core.config import get_settings

    params = {}
    if sector in SECTOR_SLUGS:
        params["secteur"] = SECTOR_SLUGS[sector]
    if code:
        params["p"] = code
    return get_settings().public_base_url.rstrip("/") + "/demo/" + ("?" + urlencode(params) if params else "")


def link(code: str, sector: str | None = None) -> str:
    """
    Lien personnel du prospect : la page de démo de son secteur (lot 63), qui note le clic (?p=CODE).
    Lot 130 — restaurant : …/audit/CODE, qui note le clic puis ouvre WhatsApp chez Naomy (« audit P-CODE »).
    """
    if sector in AUDIT_SECTORS:  # lot 137 : aussi les éditeurs de logiciel
        from app.core.config import get_settings

        return f"{get_settings().public_base_url.rstrip('/')}/audit/{code}"
    return demo_url(sector, code)


def naomy_number_for(country: str | None) -> str:
    """Lot 130 b — numéro AgenC'AI du pays (NAOMY_WHATSAPP_NUMBERS, ex. « CI=+225… »), sinon le numéro principal."""
    from app.core.config import get_settings

    settings = get_settings()
    for item in (settings.naomy_whatsapp_numbers or "").split(","):
        code, _, number = item.partition("=")
        if country and code.strip().upper() == country.upper() and re.sub(r"\D", "", number):
            return re.sub(r"\D", "", number)
    return re.sub(r"\D", "", settings.naomy_whatsapp_number or "")


def audit_whatsapp_url(code: str | None, country: str | None = None) -> str | None:
    """Lot 130 — WhatsApp de Naomy (numéro AgenC'AI du pays) avec « audit P-CODE » déjà écrit ; None sans numéro."""
    from urllib.parse import quote

    digits = naomy_number_for(country)
    if not digits:
        return None
    text = f"audit P-{code.upper()}" if code else "audit"
    return f"https://wa.me/{digits}?text={quote(text)}"


def code_from_naomy(value) -> str | None:
    """« P-K7P2QX » (contrat 1.7.3) → code de prospect « k7p2qx », sinon None (jamais d'erreur)."""
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\s*P-([A-Za-z2-9]{6})\s*", value, re.I)
    return match.group(1).lower() if match else None


def variant(prospect) -> str:
    """Lot 130 — test A / B du premier message aux restaurants : la moitié des codes reçoit A, l'autre B, toujours la même."""
    import hashlib

    return "A" if int(hashlib.sha256((prospect.code or "").encode()).hexdigest(), 16) % 2 == 0 else "B"


async def record_click(db, code: str, user_agent: str | None):
    """Le prospect du code (ou None) ; le clic n'est compté que pour un vrai navigateur."""
    from app.models.prospect import Prospect

    code = (code or "").strip().lower()[:16]
    prospect = (await db.execute(select(Prospect).where(Prospect.code == code))).scalar_one_or_none()
    if prospect is None or is_bot(user_agent):
        return prospect
    moment = now_utc()
    prospect.click_count = (prospect.click_count or 0) + 1
    prospect.last_click_at = moment
    if prospect.first_click_at is None:
        prospect.first_click_at = moment
        add_event(db, prospect, "CLICK", actor="prospect", at=moment)
    await db.commit()
    return prospect


async def attach(db, request, tenant_id, kind: str, email: str | None = None, code: str | None = None) -> None:
    """Démo (DEMO) ou compte (SIGNUP) rattaché au prospect du lien ; ne fait jamais échouer l'inscription."""
    from app.models.prospect import Prospect
    from app.services import ad_links

    await ad_links.attach(db, request, tenant_id, kind)  # lot 82 : lien de publication (Facebook…)

    try:
        code = code or visit_code(request)  # lot 167 : en-tête de la visite, plus de cookie
        prospect = None
        if code:
            prospect = (await db.execute(select(Prospect).where(Prospect.code == code))).scalar_one_or_none()
        if prospect is None and kind == "SIGNUP":
            prospect = (await db.execute(select(Prospect).where(Prospect.demo_tenant_id == tenant_id))).scalars().first()
            if prospect is None and email:
                prospect = (await db.execute(select(Prospect).where(
                    func.lower(Prospect.email) == email.strip().lower()))).scalars().first()
        if prospect is None:
            return
        moment = now_utc()
        if kind == "DEMO" and prospect.demo_at is None:
            prospect.demo_at, prospect.demo_tenant_id = moment, tenant_id
            add_event(db, prospect, "DEMO", actor="prospect", at=moment)
        elif kind == "SIGNUP" and prospect.tenant_id is None:
            prospect.signed_up_at, prospect.tenant_id = moment, tenant_id
            add_event(db, prospect, "SIGNUP", actor="prospect", at=moment)
        await db.commit()
    except Exception:  # noqa: BLE001 — le suivi ne bloque jamais une démo ni une inscription
        logger.exception("Rattachement au prospect impossible (%s)", kind)
        await db.rollback()


# --- Message à envoyer soi-même ------------------------------------------------------------------------------

_PITCH = {
    "ONLINE_STORE": "répond à vos clients sur WhatsApp 24 h / 24, prend leurs commandes et relance ceux qui hésitent",
    "CAR_DEALERSHIP": "répond à vos prospects sur WhatsApp 24 h / 24, qualifie leur projet et vous obtient des rendez-vous d'essai",
    "INSURANCE_BROKER": "répond à vos clients sur WhatsApp 24 h / 24, prépare les demandes de cotation et suit les échéances de leurs contrats",
    "REAL_ESTATE": "répond à vos acheteurs, locataires et propriétaires sur WhatsApp 24 h / 24 et vous obtient des visites et des estimations",
    "SOFTWARE": "répond à vos prospects sur WhatsApp 24 h / 24, présente vos offres et vous obtient des démos et des essais",
}
# Lot 109 — restaurant : l'équipe Bob + Naomy (jamais de prix dans le message : rien n'est définitif, décision du 06/11).
# Lot 130 — textes validés par Thérèse le 23/11 : diagnostic gratuit chez Naomy, test A / B du premier message ;
# *…* = gras sur WhatsApp ; {hello} = « Awa, » ou rien, {who} = « Je suis Thérèse, d'AgenC'AI. ».
_TEAM = {
    "RESTAURANT": {
        "A": ("{Hello}une question rapide 👋\n\n"
              "Hier soir, combien de clients ont écrit à *{company}* sur WhatsApp… sans recevoir de réponse ?\n"
              "Chaque message sans réponse, c'est une commande qui part chez le voisin.\n\n"
              "{who}{past} Nous avons créé 2 agents IA pour les restaurants :\n"
              "🍽️ *Bob* répond tout de suite, prend la commande et réserve la table, même en plein rush.\n"
              "📣 *Naomy* publie votre plat du jour sur Facebook et Instagram.\n\n"
              "Vous restez en cuisine. Nous installons tout pour vous."),
        "B": ("{Hello}et si *{company}* ne ratait plus aucune commande WhatsApp ? 👀\n\n"
              "{who}{past} Nos 2 agents IA travaillent pour votre restaurant, jour et nuit :\n"
              "🍽️ *Bob* répond à chaque client, prend la commande, réserve la table.\n"
              "📣 *Naomy* fait connaître votre plat du jour sur Facebook et Instagram.\n\n"
              "Vous, vous cuisinez. Nous installons tout."),
    },
}
# Lot 137 — éditeurs de logiciel (brouillon à valider par Thérèse) : même parcours que les restaurants.
_TEAM["SOFTWARE"] = {
    "A": ("{Hello}une question rapide 👋\n\n"
          "Combien de prospects ont écrit à *{company}* sur WhatsApp cette semaine… sans obtenir de démo ?\n"
          "Un prospect qui attend une réponse essaie souvent le logiciel d'à côté.\n\n"
          "{who}{past} Nous avons créé 2 agents IA pour les éditeurs de logiciels :\n"
          "💬 *Bob* répond tout de suite, présente vos offres et fixe les démos, même le soir.\n"
          "📣 *Naomy* publie vos nouveautés sur Facebook et Instagram.\n\n"
          "Vous gardez la main. Nous installons tout pour vous."),
    "B": ("{Hello}et si *{company}* transformait chaque message WhatsApp en démo ? 👀\n\n"
          "{who}{past} Nos 2 agents IA travaillent pour votre logiciel, jour et nuit :\n"
          "💬 *Bob* répond à chaque prospect, qualifie son besoin, fixe la démo ou envoie l'essai.\n"
          "📣 *Naomy* fait connaître vos offres sur Facebook et Instagram.\n\n"
          "Vous, vous développez. Nous installons tout."),
}
TEAM_CTA = {"RESTAURANT": "👉 Votre *diagnostic gratuit*, en 2 minutes sur WhatsApp :",
            "SOFTWARE": "👉 Votre *diagnostic gratuit*, en 2 minutes sur WhatsApp :"}
_TEAM_RELANCE = {
    "RESTAURANT": ("{Hello}votre diagnostic gratuit pour *{company}* est toujours prêt 👇\n"
                   "2 minutes sur WhatsApp, et vous verrez ce que Naomy et Bob changeraient dans votre service."),
    "SOFTWARE": ("{Hello}votre diagnostic gratuit pour *{company}* est toujours prêt 👇\n"
                 "2 minutes sur WhatsApp, et vous verrez ce que Naomy et Bob changeraient pour vos démos et vos essais."),
}
PAST_RELATION = " Vous aviez échangé avec Naomy il y a quelques mois : elle a bien changé depuis."


def _hello(first: str | None) -> str:
    """« Awa, » en tête du message, sinon rien (la phrase commence alors par une majuscule)."""
    return f"{first}, " if first else ""


def _team_text(template: str, first: str | None, **values) -> str:
    text = template.replace("{Hello}", _hello(first)).format(**values)
    return text[:1].upper() + text[1:]
TEAM_STOP = "Répondez STOP pour ne plus être contacté."


def offer_line(slots: dict | None) -> str | None:
    """Lot 69 — l'offre de lancement et les places qui restent, seulement si elle est encore ouverte."""
    if not slots or slots.get("left", 0) <= 0:
        return None
    left = slots["left"]
    return (f"Les {slots['total']} premiers inscrits ont l'installation offerte et 2 mois à −50 % "
            f"(il reste {left} place{'s' if left > 1 else ''}).")


# Lot 82 — France : agents et mandataires immobiliers, petites boutiques. Message court qui dit d'où vient le contact,
# qui écrit, et comment refuser (prospection entre professionnels : identité de l'expéditeur et refus simple).
_FRANCE = {
    "REAL_ESTATE": ("Bonjour{name}, j'ai vu vos annonces{city}. {who}. Nous avons créé Bob, un assistant qui répond à vos "
                    "acheteurs et locataires sur WhatsApp en moins d'une minute, même le soir, et vous propose les visites. "
                    "Vous pouvez l'essayer en 2 minutes."),
    "ONLINE_STORE": ("Bonjour{name}, j'ai vu que vos clients vous commandent par WhatsApp. {who}. Bob répond à leurs "
                     "questions avec votre catalogue, montre les produits et prend les commandes, même quand vous n'êtes "
                     "pas disponible. Essai en 2 minutes."),
}
STOP_LINE = "Si ça ne vous intéresse pas, répondez STOP et je ne vous écrirai plus."


def message(prospect, sender: str | None, offer: str | None = None) -> str:
    """Texte prêt à envoyer depuis son propre WhatsApp (ou par SMS, email), avec le lien personnel."""
    first = (prospect.contact_name or "").split()[0] if (prospect.contact_name or "").strip() else None
    if (prospect.country or "").upper() == "FR" and prospect.sector in _FRANCE:
        who = f"Je suis {sender}, d'AgenC'AI" if sender else "Je vous écris de la part d'AgenC'AI"
        city = f" à {prospect.city.strip()}" if (getattr(prospect, "city", None) or "").strip() else ""
        text = _FRANCE[prospect.sector].format(name=f" {first}" if first else "", who=who, city=city)
        return f"{text} {STOP_LINE}\n\n👉 Voir la démo : {link(prospect.code, prospect.sector)}"
    who = f"{sender} d'AgenC'AI" if sender else "AgenC'AI"
    if prospect.sector in _TEAM:
        past = PAST_RELATION if getattr(prospect, "past_relation", False) else ""
        me = f"Je suis {sender}, d'AgenC'AI." if sender else "Je vous écris de la part d'AgenC'AI."
        text = _team_text(_TEAM[prospect.sector][variant(prospect)], first, who=me, company=prospect.company, past=past)
        return (f"{text}\n\n{TEAM_CTA[prospect.sector]}\n{link(prospect.code, prospect.sector)}"
                f"{chr(10) + offer if offer else ''}\n\n{TEAM_STOP}")
    pitch = _PITCH.get(prospect.sector, _PITCH["ONLINE_STORE"])
    # Lot 63 — le lien seul sur la dernière ligne : WhatsApp en fait un aperçu (visuel du secteur) qui ouvre la démo.
    return (f"Bonjour{' ' + first if first else ''}, je suis {who}. Bob, notre vendeur virtuel, {pitch}. "
            f"Vous pouvez l'essayer en 2 minutes pour {prospect.company}.{' ' + offer if offer else ''}"
            f"\n\n👉 Voir la démo : {link(prospect.code, prospect.sector)}")


def relance_message(prospect, offer: str | None = None) -> str:
    """Lot 69 — relance courte à J7, seulement s'il n'a pas réagi ; promet de ne plus relancer s'il le dit."""
    first = (prospect.contact_name or "").split()[0] if (prospect.contact_name or "").strip() else None
    if prospect.sector in _TEAM_RELANCE:  # lot 122
        text = _team_text(_TEAM_RELANCE[prospect.sector], first, company=prospect.company)
        return f"{text}\n{link(prospect.code, prospect.sector)}\n\nJe ne vous relancerai plus. {TEAM_STOP}"
    places = f" {offer}" if offer else ""
    return (f"Bonjour{' ' + first if first else ''}, je reviens vers vous au sujet de Bob, le vendeur WhatsApp de "
            f"{prospect.company}. La démo prend 2 minutes.{places} Si ce n'est pas le bon moment, dites-le-moi simplement : "
            f"je ne vous relancerai plus.\n\n👉 Voir la démo : {link(prospect.code, prospect.sector)}")


def whatsapp_url(prospect, sender: str | None, offer: str | None = None, text: str | None = None) -> str | None:
    if not prospect.phone:
        return None
    from urllib.parse import quote

    return f"https://wa.me/{prospect.phone}?text={quote(text or message(prospect, sender, offer))}"


# --- Lot 122 : contacts à ne jamais prospecter -------------------------------------------------------------------

def contact_hash(email: str | None = None, phone: str | None = None) -> str | None:
    """Empreinte SHA-256 : e-mail en minuscules sans espaces, ou téléphone en chiffres seuls avec l'indicatif."""
    import hashlib
    import re as _re

    if email and email.strip():
        return hashlib.sha256(email.strip().lower().encode()).hexdigest()
    digits = _re.sub(r"\D", "", phone or "")
    return hashlib.sha256(digits.encode()).hexdigest() if len(digits) >= 8 else None


async def blocked_contacts(db) -> dict:
    """Empreintes des opposés (désinscrits, « ne plus contacter », adresses mortes) et contacts des boutiques clientes."""
    import re as _re

    from app.models.prospect import ProspectSuppression
    from app.models.tenant import Tenant
    from app.models.user import User
    from app.models.whatsapp_account import WhatsAppAccount

    hashes = set((await db.execute(select(ProspectSuppression.email_hash))).scalars().all())
    emails = {e.strip().lower() for e in (await db.execute(select(Tenant.email))).scalars().all() if e}
    emails |= {e.strip().lower() for e in (await db.execute(select(User.email))).scalars().all() if e}
    phones = {_re.sub(r"\D", "", n) for n in (await db.execute(select(Tenant.phone))).scalars().all() if n}
    phones |= {_re.sub(r"\D", "", n) for n in (await db.execute(select(WhatsAppAccount.display_phone_number))).scalars().all() if n}
    return {"hashes": hashes, "emails": emails, "phones": {n for n in phones if len(n) >= 8}}


def is_blocked(blocked: dict, email: str | None, phone: str | None) -> bool:
    import re as _re

    if email and (contact_hash(email=email) in blocked["hashes"] or email.strip().lower() in blocked["emails"]):
        return True
    digits = _re.sub(r"\D", "", phone or "")
    if len(digits) >= 8:
        if contact_hash(phone=digits) in blocked["hashes"]:
            return True
        # Numéro local d'une boutique (« 07 01 02 03 04 ») : même fin sur 8 chiffres au moins.
        if any(digits == n or (len(n) <= 10 and digits.endswith(n)) for n in blocked["phones"]):
            return True
    return False


async def oppose(db, prospect, reason: str) -> None:
    """« Ne plus contacter » : l'e-mail ET le téléphone du prospect vont dans la liste d'opposition (empreintes)."""
    from app.models.prospect import ProspectSuppression

    for kind, value in (("email", contact_hash(email=prospect.email)), ("telephone", contact_hash(phone=prospect.phone))):
        if value and (await db.execute(select(ProspectSuppression.id).where(ProspectSuppression.email_hash == value))).first() is None:
            db.add(ProspectSuppression(email_hash=value, reason=reason, kind=kind))


# --- Lot 69 : vue « Aujourd'hui » (routine de prospection) ---------------------------------------------------------

RELANCE_AFTER_DAYS = 7
CALL_AFTER_DAYS = 14


def reacted(prospect) -> bool:
    return bool(prospect.first_click_at or prospect.demo_at or getattr(prospect, "replied_at", None)
                or prospect.signed_up_at or prospect.tenant_id)


async def today(db, now: datetime, daily_limit: int, open_sectors: set[str] | None = None, owner_id=None) -> dict:
    """
    Les trois listes de la routine : WhatsApp à envoyer (jamais contactés sur WhatsApp, dans la limite du jour),
    relances J7 (un seul WhatsApp il y a 7 jours ou plus, sans réaction ni appel) et appels J14 (premier contact il y a
    14 jours ou plus, sans réaction ni appel). Jamais un prospect perdu, inscrit, ou avec une date de relance à venir.
    """
    from app.models.prospect import Prospect, ProspectEvent

    stmt = select(Prospect).where(Prospect.status == "ACTIVE", Prospect.tenant_id.is_(None)).order_by(Prospect.created_at)
    if owner_id is not None:  # lot 133 : l'ambassadeur ne voit que ses prospects (et ne compte que ses envois)
        stmt = stmt.where(Prospect.owner_id == owner_id)
    prospects = (await db.execute(stmt)).scalars().all()
    mine = {p.id for p in prospects} if owner_id is not None else None
    # Lot 122 — groupe d'abord (1, 2, 3…, puis sans groupe), puis l'ordre d'arrivée et le rang dans le fichier ;
    # jamais un contact opposé ni un commerçant déjà client.
    prospects = sorted(prospects, key=lambda p: (p.priority if p.priority is not None else 10 ** 6,
                                                 aware(p.created_at) or now, p.import_rank or 0))
    blocked = await blocked_contacts(db)
    prospects = [p for p in prospects if not is_blocked(blocked, p.email, p.phone)]
    if open_sectors is not None:  # lot 138 : secteur fermé = pas de prospection, sauf prospect invité
        from app.services.sector_access import prospect_open

        prospects = [p for p in prospects if prospect_open(p, open_sectors)]
    events = (await db.execute(select(ProspectEvent).where(ProspectEvent.kind == "CONTACT",
                                                           ProspectEvent.channel.in_(("WHATSAPP", "PHONE"))))).scalars().all()
    whatsapp, calls = {}, {}
    for ev in events:
        if mine is not None and ev.prospect_id not in mine:
            continue
        (whatsapp if ev.channel == "WHATSAPP" else calls).setdefault(ev.prospect_id, []).append(aware(ev.at))
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    sent_today = sum(1 for dates in whatsapp.values() for at in dates if at and at >= day_start)
    today_date = now.date()
    to_send, relances, to_call = [], [], []
    for p in prospects:
        if reacted(p) or (p.next_action_on is not None and p.next_action_on > today_date):
            continue
        wa = sorted(d for d in whatsapp.get(p.id, []) if d)
        if p.id in calls:
            continue
        first = wa[0] if wa else aware(p.contacted_at)
        if not wa:
            if not p.phone:
                continue
            if first is not None and first <= now - timedelta(days=CALL_AFTER_DAYS):
                to_call.append((p, first))  # contacté autrement (emails) depuis 14 jours, sans réaction : un appel
            else:
                to_send.append(p)  # jamais sur WhatsApp (l'email a pu partir avant : J0 / J1)
            continue
        if first <= now - timedelta(days=CALL_AFTER_DAYS):
            to_call.append((p, first))
        elif len(wa) == 1 and first <= now - timedelta(days=RELANCE_AFTER_DAYS):
            relances.append((p, first))
    left = max(daily_limit - sent_today, 0)
    return {"limit": daily_limit, "sent_today": sent_today, "left_today": left, "waiting": len(to_send),
            "to_send": to_send[:left], "relances": relances, "calls": to_call}


# --- Import Excel ----------------------------------------------------------------------------------------------

FIELDS = {"company": "Entreprise", "contact_name": "Contact", "email": "Email", "phone": "Téléphone",
          "city": "Ville", "country": "Pays", "sector": "Secteur", "source": "Source", "notes": "Note",
          "group": "Groupe", "past_relation": "Relation passée"}  # lot 122
SYNONYMS = {
    "company": ("entreprise", "societe", "raison sociale", "nom de l entreprise", "boutique", "commerce", "company",
                "enseigne", "concession", "cabinet", "nom commercial"),
    "contact_name": ("contact", "nom", "nom du contact", "responsable", "gerant", "nom et prenom", "nom et prenoms",
                     "interlocuteur", "dirigeant", "name"),
    "email": ("email", "e mail", "mail", "courriel", "adresse email"),
    "phone": ("telephone", "tel", "tél", "phone", "mobile", "portable", "whatsapp", "numero", "contact telephonique"),
    "city": ("ville", "commune", "localite", "quartier", "city"),
    "country": ("pays", "country"),
    "sector": ("secteur", "activite", "type", "categorie", "secteur d activite"),
    "source": ("source", "origine", "provenance", "canal"),
    "notes": ("note", "notes", "remarque", "remarques", "commentaire", "commentaires", "observation"),
    "group": ("groupe", "group", "priorite", "ordre", "vague"),  # lot 122
    "past_relation": ("relation passee", "deja contacte", "relation", "ancien contact"),
}
YES = {"oui", "o", "yes", "y", "1", "x", "vrai", "true"}
NO = {"non", "n", "no", "0", "faux", "false", ""}
SECTOR_WORDS = {"CAR_DEALERSHIP": ("auto", "concession", "vehicule", "voiture", "garage", "moto"),
                "INSURANCE_BROKER": ("assur", "courtier", "courtage", "agent general", "agence generale"),
                "REAL_ESTATE": ("immobili", "immo", "mandataire", "transaction", "gestion locative", "syndic"),
                "RESTAURANT": ("restaura", "maquis", "grill", "traiteur", "fast food", "fastfood", "brasserie", "pizzeria",
                               "snack", "cafeteria", "food"),
                "SOFTWARE": ("logiciel", "software", "saas", "editeur", "application", "startup", "progiciel")}  # lot 137


def _plain(text) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


_LOOKUP = {_plain(word): field for field, words in SYNONYMS.items() for word in words}


def detect_mapping(header: list[str]) -> list[str | None]:
    used, mapping = set(), []
    for name in header:
        field = _LOOKUP.get(_plain(name))
        if field in used:
            field = None
        if field:
            used.add(field)
        mapping.append(field)
    return mapping


def guess_sector(value: str | None, default: str) -> str:
    plain = _plain(value)
    if not plain:
        return default
    if value in SECTORS:
        return value
    for sector, words in SECTOR_WORDS.items():
        if any(w in plain for w in words):
            return sector
    return "ONLINE_STORE"


def guess_country(value: str | None, default: str) -> str:
    from app.services.countries import COUNTRIES, COUNTRY_CODES

    raw = (value or "").strip()
    if not raw:
        return default
    if raw.upper() in COUNTRY_CODES:
        return raw.upper()
    plain = _plain(raw)
    for code, name, _ in COUNTRIES:
        if _plain(name) == plain:
            return code
    return default


def preview(raw: bytes, filename: str, sheet: str | None = None) -> dict:
    from app.services.spreadsheet import SpreadsheetError, read_table

    try:
        table = read_table(raw, filename, sheet)
    except SpreadsheetError as exc:
        raise ProspectError(str(exc)) from None
    mapping = detect_mapping(table["header"])
    return {"sheets": table["sheets"], "sheet": table["sheet"], "header": table["header"], "mapping": mapping,
            "rows": table["rows"][:5], "total": len(table["rows"]),
            "fields": [{"value": k, "label": v} for k, v in FIELDS.items()], "missing_company": "company" not in mapping}


def _group(value: str | None) -> int | None:
    if not (value or "").strip():
        return None
    text = value.strip().split(".")[0]  # Excel : « 2.0 »
    if not text.isdigit() or not 1 <= int(text) <= 99:
        raise ProspectError(f"Groupe invalide : {value[:20]} (un nombre de 1 à 99)")
    return int(text)


def _yes(value: str | None) -> bool:
    plain = _plain(value)
    if plain in YES:
        return True
    if plain in NO:
        return False
    raise ProspectError(f"Relation passée : oui ou non attendu ({str(value)[:20]})")


async def import_rows(db, raw: bytes, filename: str, sheet: str | None, mapping: list, defaults: dict, owner_id,
                      actor: str) -> dict:
    """Ajoute les prospects du fichier ; un prospect déjà connu (même email ou téléphone) n'est pas recréé."""
    from app.models.prospect import Prospect
    from app.services.spreadsheet import SpreadsheetError, read_table

    try:
        table = read_table(raw, filename, sheet)
    except SpreadsheetError as exc:
        raise ProspectError(str(exc)) from None
    if not isinstance(mapping, list) or len(mapping) != len(table["header"]):
        raise ProspectError("La correspondance des colonnes ne correspond pas au fichier : recommencez l'aperçu")
    mapping = [m if m in FIELDS else None for m in mapping]
    chosen = [m for m in mapping if m]
    if chosen.count("company") != 1:
        raise ProspectError("Indiquez une (et une seule) colonne Entreprise")
    if len(set(chosen)) != len(chosen):
        raise ProspectError("Chaque information ne peut venir que d'une colonne")
    country_default = (defaults.get("country") or "CI").upper()
    sector_default = defaults.get("sector") if defaults.get("sector") in SECTORS else "ONLINE_STORE"
    source_default = " ".join(str(defaults.get("source") or "").split())[:120] or None
    report = {"created": 0, "duplicates": 0, "excluded": 0, "excluded_naomy": 0, "errors": [], "total": len(table["rows"])}
    rows = []
    for offset, row in enumerate(table["rows"]):
        line = table["first_line"] + offset
        values = {field: row[i].strip() for i, field in enumerate(mapping) if field and row[i].strip()}
        try:
            country = guess_country(values.get("country"), country_default)
            data = {"company": values.get("company"), "contact_name": values.get("contact_name"),
                    "email": values.get("email"), "phone": values.get("phone"), "city": values.get("city"),
                    "country": country, "sector": guess_sector(values.get("sector"), sector_default),
                    "source": values.get("source") or source_default, "notes": values.get("notes")}
            fields = clean_fields(data)
            group, past = _group(values.get("group")), _yes(values.get("past_relation"))
        except ProspectError as exc:
            report["errors"].append({"line": line, "message": str(exc)})
            continue
        rows.append((offset, fields, group, past))
    # Lot 124 (contrat 1.6) — avant tout ajout : les clients et les opposés de Naomy sont écartés. Naomy injoignable :
    # l'import est refusé (jamais le risque de prospecter un client de Naomy).
    from app.services import prospection_sync

    naomy_excluded = await prospection_sync.ask_naomy(
        [pair for _, fields, _, _ in rows for pair in ((contact_hash(email=fields.get("email")), "email"),
                                                        (contact_hash(phone=fields.get("phone")), "telephone"))])
    blocked = await blocked_contacts(db)  # lot 122 : opposés et commerçants déjà clients, jamais importés
    for offset, fields, group, past in rows:
        email, phone = fields.get("email"), fields.get("phone")
        if {contact_hash(email=email), contact_hash(phone=phone)} & naomy_excluded:
            report["excluded_naomy"] += 1
            continue
        if is_blocked(blocked, email, phone):
            report["excluded"] += 1
            continue
        if await find_duplicate(db, email, phone) is not None:  # aussi les lignes déjà ajoutées de ce fichier
            report["duplicates"] += 1
            continue
        prospect = Prospect(code=await new_code(db), owner_id=owner_id, status="ACTIVE", priority=group,
                            past_relation=past, import_rank=offset + 1, **fields)
        db.add(prospect)
        await db.flush()
        add_event(db, prospect, "ADDED", detail=f"Import {filename}"[:500], actor=actor)
        report["created"] += 1
    await db.commit()
    report["errors"] = report["errors"][:100]
    return report


async def purge_stale(db, now: datetime | None = None) -> int:
    """Efface les prospects ajoutés il y a plus d'un an qui n'ont jamais réagi (ni clic, ni démo, ni compte)."""
    from sqlalchemy import delete

    from app.models.prospect import Prospect

    limit = (now or now_utc()) - timedelta(days=RETENTION_DAYS)
    result = await db.execute(delete(Prospect).where(
        Prospect.created_at < limit, Prospect.first_click_at.is_(None), Prospect.demo_at.is_(None),
        Prospect.tenant_id.is_(None)))
    await db.commit()
    return result.rowcount or 0


# --- Lot 130 : suivi du diagnostic chez Naomy et test A / B ---------------------------------------------------------

AUDIT_STEPS = {"audit_demarre": "Diagnostic Naomy commencé", "audit_termine": "Diagnostic Naomy terminé"}


async def naomy_step(db, code: str | None, step: str, now: datetime | None = None) -> bool:
    """Avancée dans le diagnostic de Naomy ; « terminé » = « démo essayée » dans l'entonnoir. Code inconnu : rien."""
    from app.models.prospect import Prospect, ProspectEvent

    if not code or step not in AUDIT_STEPS:
        return False
    prospect = (await db.execute(select(Prospect).where(Prospect.code == code))).scalar_one_or_none()
    if prospect is None:
        return False
    already = (await db.execute(select(func.count(ProspectEvent.id)).where(
        ProspectEvent.prospect_id == prospect.id, ProspectEvent.detail == AUDIT_STEPS[step]))).scalar_one()
    if already:  # Naomy peut renvoyer le même signal
        return True
    now = now or now_utc()
    if step == "audit_termine" and prospect.demo_at is None:
        prospect.demo_at = now
    add_event(db, prospect, "DEMO" if step == "audit_termine" else "NOTE", detail=AUDIT_STEPS[step], actor="prospect", at=now)
    await db.commit()
    return True


async def ab_stats(db) -> list[dict]:
    """Lot 130 — premier message aux restaurants : contactés, clics, diagnostics, comptes, par version (A / B)."""
    from app.models.prospect import Prospect

    rows = (await db.execute(select(Prospect).where(Prospect.sector == "RESTAURANT"))).scalars().all()
    out = []
    for name in ("A", "B"):
        group = [p for p in rows if variant(p) == name and p.contacted_at is not None]
        out.append({"variant": name, "contacted": len(group),
                    "clicked": sum(1 for p in group if p.first_click_at is not None),
                    "audit": sum(1 for p in group if p.demo_at is not None),
                    "signed_up": sum(1 for p in group if p.signed_up_at is not None)})
    return out
