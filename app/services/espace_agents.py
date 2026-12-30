"""
Lot 152 — contrat « Espace » v1 : un seul espace agence (immo100.fr/espace) pour tous les agents (décision de Thérèse
du 23/12). Bob dessine les écrans ; chaque agent fournit ses données et ses actions de serveur à serveur. Le navigateur
de l'agence ne voit jamais les routes des agents.

Signature (demandée par Naomy le 23/12) : en-tête X-Espace-Signature = « sha256= » + HMAC-SHA256 hexadécimal, avec
NAOMY_PLATFORM_SECRET, de :
    espace-v1 \n horodatage \n MÉTHODE \n chemin?paramètres \n boutique \n utilisateur \n corps
Le chemin est celui de la ligne de requête, tel qu'envoyé. L'étiquette « espace-v1 » empêche toute confusion avec la
signature de plateforme (horodatage + « . » + corps). Refus au-delà de 5 minutes d'écart, dans les deux sens.

Bob attend 5 secondes au plus : au-delà, l'agent est « momentanément indisponible » et le reste de l'espace fonctionne.
Éteint tant que NAOMY_ESPACE_ENABLED n'est pas vrai (Naomy n'a pas encore ses routes) : la carte Naomy dit « Bientôt ».
"""
import asyncio
import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

TAG = b"espace-v1"
VERSION = "1"
TIMEOUT = 5.0
MAX_SKEW = 300
STATES = ("ACTIF", "A_ACTIVER", "A_RELIER", "PAUSE")
MAX_TODO = 20
PARIS = ZoneInfo("Europe/Paris")


class Unavailable(Exception):
    """L'agent n'a pas répondu à temps, ou a répondu de travers."""


def canonical(timestamp: str, method: str, target: str, shop: str, user: str, body: bytes) -> bytes:
    return b"\n".join([TAG, timestamp.encode(), method.upper().encode(), target.encode(), shop.encode(), user.encode(),
                       body or b""])


def signature(secret: str, timestamp: str, method: str, target: str, shop: str, user: str, body: bytes) -> str:
    raw = canonical(timestamp, method, target, shop, user, body)
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def signature_ok(secret: str, headers, method: str, target: str, body: bytes, now: float | None = None) -> bool:
    """Contrôle d'un appel signé reçu d'un agent (événements) : même schéma, refus au-delà de 5 minutes."""
    if not secret:
        return False
    stamp = headers.get("x-espace-horodatage") or ""
    given = headers.get("x-espace-signature") or ""
    if not stamp.isdigit() or abs((now if now is not None else time.time()) - int(stamp)) > MAX_SKEW:
        return False
    expected = signature(secret, stamp, method, target, headers.get("x-bob-boutique") or "",
                         headers.get("x-bob-utilisateur") or "", body)
    return hmac.compare_digest(expected, given)


def contract_role(role) -> str:
    """Rôles du contrat : OWNER, ADMIN, AGENT (MANAGER, AGENT et VIEWER de Bob → AGENT ; Bob bloque lui-même le VIEWER)."""
    role = str(getattr(role, "value", role) or "").upper()
    return role if role in ("OWNER", "ADMIN") else "AGENT"


def can_validate(role) -> bool:
    return contract_role(role) in ("OWNER", "ADMIN")


def can_edit(role) -> bool:
    return str(getattr(role, "value", role) or "").upper() != "VIEWER"


def user_header(user_id, role: str) -> str:
    """X-Bob-Utilisateur : identifiant stable et opaque + rôle, jamais d'e-mail ni de nom (demande de Naomy)."""
    return json.dumps({"id": str(user_id), "role": contract_role(role)}, separators=(",", ":"))


def enabled() -> bool:
    from app.core.config import get_settings

    s = get_settings()
    return bool(s.naomy_espace_enabled and s.naomy_platform_secret)


def _base() -> str:
    from app.core.config import get_settings

    return get_settings().naomy_base_url.rstrip("/") + "/api/espace"


async def _http(method: str, url: str, headers: dict, body: bytes) -> tuple[int, bytes]:
    import httpx

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.request(method, url, headers=headers, content=body or None)
        return r.status_code, r.content


async def call(method: str, path: str, shop_id, user_id, role: str, payload: dict | None = None, sender=None,
               now: float | None = None) -> tuple[int, dict]:
    """Appel signé vers Naomy. `path` commence par « / » et peut porter des paramètres (ex. « /publications?page=2 »)."""
    from app.core.config import get_settings

    url = _base() + path
    parts = urlsplit(url)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    body = json.dumps(payload, separators=(",", ":")).encode() if payload is not None else b""
    stamp = str(int(now if now is not None else time.time()))
    shop, user = str(shop_id), user_header(user_id, role)
    headers = {"X-Espace-Version": VERSION, "X-Espace-Horodatage": stamp, "X-Bob-Boutique": shop,
               "X-Bob-Utilisateur": user,
               "X-Espace-Signature": signature(get_settings().naomy_platform_secret, stamp, method, target, shop, user, body)}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    try:
        status, raw = await asyncio.wait_for((sender or _http)(method.upper(), url, headers, body), TIMEOUT)
    except Exception as exc:  # délai dépassé, réseau, etc.
        raise Unavailable(str(exc)[:200]) from exc
    if status >= 500:
        raise Unavailable(f"HTTP {status}")
    try:
        data = json.loads(raw or b"{}")
    except ValueError as exc:
        raise Unavailable("réponse illisible") from exc
    return status, data if isinstance(data, dict) else {"elements": data}


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def clean_resume(data: dict) -> dict:
    etat = data.get("etat") if data.get("etat") in STATES else "INDISPONIBLE"
    chiffres = [{"libelle": _text(c.get("libelle"), 40), "valeur": _text(c.get("valeur"), 16),
                 "periode": _text(c.get("periode"), 40)}
                for c in (data.get("chiffres") or [])[:3] if isinstance(c, dict) and c.get("libelle")]
    return {"etat": etat, "message": _text(data.get("message"), 200), "chiffres": chiffres}


def clean_todo(data: dict) -> list[dict]:
    out, seen = [], set()
    for item in (data.get("elements") or data.get("a_faire") or [])[:MAX_TODO]:
        if not isinstance(item, dict) or not item.get("id") or not item.get("titre"):
            continue
        ident = _text(item["id"], 64)
        if ident in seen:
            continue
        seen.add(ident)
        actions = [{"code": _text(a.get("code"), 32), "libelle": _text(a.get("libelle"), 30),
                    "principale": bool(a.get("principale"))}
                   for a in (item.get("actions") or [])[:3] if isinstance(a, dict) and a.get("code") and a.get("libelle")]
        out.append({"agent": "NAOMY", "id": ident, "titre": _text(item["titre"], 160),
                    "detail": _text(item.get("detail"), 300), "echeance": _text(item.get("echeance"), 32) or None,
                    "lien": _text(item.get("lien"), 80) or None, "actions": actions})
    return out


NAOMY = {"code": "NAOMY", "nom": "Naomy", "role": "Assistante CM · Facebook et Instagram", "rubrique": "communication"}


async def view(db, tenant, user_id, role: str, sender=None) -> dict:
    """Ce que l'espace affiche des agents autres que Bob : leur carte « Votre équipe » et leurs actions du jour."""
    from app.services import brand, naomy_bridge

    if brand.of(tenant) != brand.IMMO100:
        return {"agents": [], "a_faire": []}
    card = dict(NAOMY, etat="BIENTOT", message="", chiffres=[])
    todo: list[dict] = []
    if enabled():
        if await naomy_bridge.active_connection(db, tenant.id) is None:
            card["etat"] = "A_ACTIVER"
        else:
            resume, items = await asyncio.gather(
                call("GET", "/resume", tenant.id, user_id, role, sender=sender),
                call("GET", "/a-faire", tenant.id, user_id, role, sender=sender), return_exceptions=True)
            if isinstance(resume, Exception):
                card["etat"] = "INDISPONIBLE"
            elif resume[0] >= 400:  # la liaison est coupée côté Naomy : à réactiver ; toute autre erreur : indisponible
                card["etat"] = "A_ACTIVER" if resume[0] == 409 and resume[1].get("erreur") == "non_relie" else "INDISPONIBLE"
            else:
                card.update(clean_resume(resume[1]))
            if not isinstance(items, Exception) and items[0] < 400:
                todo = clean_todo(items[1])
    return {"agents": [card], "a_faire": todo, "peut_valider": can_validate(role), "peut_modifier": can_edit(role)}


# --- Lot 153 (contrat 1.10) : événement « a_faire.change » envoyé par Naomy à Bob --------------------------------------

EVENT_PATH = "/api/v1/naomy/espace/evenement"
COUNT_KEY = "bob:espace:naomy:{tenant}"           # dernier nombre d'actions annoncé par Naomy (pastille, e-mail)
MAIL_KEY = "bob:espace:naomy:mail:{tenant}:{day}"  # au plus un e-mail par jour et par agence
MAX_COUNT = 1000


class EventError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message

    def body(self) -> dict:
        return {"erreur": self.code, "message": self.message}


def public_target(path: str, query: str = "") -> str:
    """Le chemin tel que Naomy l'a signé : celui de l'adresse publique (agenc-ai.com/bob/…), nginx retirant « /bob »."""
    from app.core.config import get_settings

    prefix = urlsplit(get_settings().public_base_url).path.rstrip("/")
    return prefix + path + (f"?{query}" if query else "")


def _redis():
    from app.services import brand

    return brand._redis()


def pending_count(tenant_id) -> int | None:
    try:
        raw = _redis().get(COUNT_KEY.format(tenant=tenant_id))
        return int(raw) if raw is not None else None
    except Exception:  # noqa: BLE001 — jamais bloquant
        return None


def mail_text(tenant, count: int) -> tuple[str, str]:
    from app.services import brand

    plural = count > 1
    subject = f"{count} post{'s' if plural else ''} de Naomy attend{'ent' if plural else ''} votre validation"
    url = f"{brand.espace_base()}/dashboard/?tab=communication"
    body = (f"Bonjour,\n\nNaomy a préparé {count} post{'s' if plural else ''} pour la Page Facebook et le compte "
            f"Instagram de {tenant.name}. Rien n'est publié sans votre accord : validez, modifiez ou refusez chaque "
            f"post dans votre espace agence.\n\nVoir les posts à valider : {url}\n\n"
            "Vous recevez au plus un e-mail par jour quand des posts attendent votre validation.\n\n"
            "L'équipe Immo100")
    return subject, body


async def receive_event(db, headers, target: str, body: bytes, now: datetime | None = None, mailer=None) -> dict:
    """Contrôle la signature « espace-v1 », retient le nombre d'actions et prévient l'agence (au plus 1 e-mail par jour)."""
    import uuid as uuidlib

    from app.core.config import get_settings
    from app.models.tenant import Tenant
    from app.services import brand, naomy_bridge

    if headers.get("x-espace-version", "1") != VERSION:
        raise EventError(400, "version", "Version du contrat Espace non prise en charge.")
    if not signature_ok(get_settings().naomy_platform_secret, headers, "POST", target, body):
        raise EventError(401, "signature", "Signature invalide ou expirée.")
    try:
        data = json.loads(body or b"{}")
        count = int(data.get("nombre"))
    except (ValueError, TypeError, AttributeError):
        raise EventError(400, "requete_invalide", "Corps attendu : {\"type\": \"a_faire.change\", \"nombre\": n}.") from None
    if data.get("type") != "a_faire.change" or not 0 <= count <= MAX_COUNT:
        raise EventError(400, "requete_invalide", "Type d'événement inconnu ou nombre invalide.")
    try:
        tenant = await db.get(Tenant, uuidlib.UUID(headers.get("x-bob-boutique") or ""))
    except ValueError:
        tenant = None
    if tenant is None or brand.of(tenant) != brand.IMMO100:
        raise EventError(404, "boutique_inconnue", "Boutique inconnue de l'espace Immo100.")
    if await naomy_bridge.active_connection(db, tenant.id) is None:
        raise EventError(409, "non_relie", "Cette boutique n'est pas reliée à Naomy.")
    mailed = False
    try:
        r = _redis()
        r.set(COUNT_KEY.format(tenant=tenant.id), count, ex=7 * 86400)
        day = (now or datetime.now(timezone.utc)).astimezone(PARIS).date().isoformat()
        first_today = count > 0 and r.set(MAIL_KEY.format(tenant=tenant.id, day=day), 1, nx=True, ex=2 * 86400)
    except Exception:  # noqa: BLE001 — Redis absent : pas d'e-mail, mais l'événement est accepté
        first_today = False
    if first_today:
        from app.services import monthly_report

        subject, text = mail_text(tenant, count)
        for address, _first in await monthly_report.recipients(db, tenant):
            mailed = bool(await asyncio.to_thread(mailer or _send_mail, address, subject, text)) or mailed
    return {"ok": True, "email": mailed}


def _send_mail(to: str, subject: str, body: str) -> bool:
    from app.services import email_service

    return email_service.send_email(to, subject, body)


# --- Lot 153 (contrat 1.10) : abonnement Immo100 vu par Naomy -----------------------------------------------------------

def immo100_subscription(tenant) -> dict | None:
    """Pour une agence de l'espace Immo100 : Naomy doit-elle travailler ? Bêta gratuite (décision de Thérèse du 23/12 :
    jusqu'à ce que les prix soient fixés) : Naomy incluse, statut actif, sans échéance. Le paiement (3 formules en euros,
    encaissées par Bob) viendra dans un lot à part ; abonnement.modifie préviendra Naomy de chaque changement."""
    from app.services import bob_pause, brand

    if brand.of(tenant) != brand.IMMO100:
        return None
    return {"offre": "BETA", "naomy_incluse": True, "statut": "actif", "paye_jusqu_au": None,
            "grace_jours": bob_pause.GRACE_DAYS}


# --- Lot 155 : la rubrique « Naomy, Assistante CM » de l'espace (Bob relaie, de serveur à serveur) ------------------

ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
STATUTS = ("A_VALIDER", "PROGRAMMEE", "PUBLIEE")
POST_ACTIONS = {"valider": True, "refuser": True, "autre-version": False,  # True = OWNER ou ADMIN seulement
                "deprogrammer": True}  # lot 155 b : un post programmé repasse « À valider »
TEXT_MAX = 2200            # lot 155 b : Instagram coupe à 2 200 caractères (Naomy envoie texte_max par post)
DATE_MIN_MINUTES = 5       # lot 155 b : limites de Naomy pour date_prevue
DATE_MAX_DAYS = 30
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?$")


def paris_date(value, now=None) -> str:
    """Date choisie par l'agence (heure de Paris, sans fuseau) → ISO avec le fuseau de Paris, dans les limites de Naomy."""
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    m = _DATE_RE.fullmatch(str(value or "").strip())
    if not m:
        raise ProxyError(422, "date_invalide", "Choisissez une date et une heure.")
    y, mo, d, h, mi, _ = (int(x or 0) for x in m.groups())
    try:
        local = datetime(y, mo, d, h, mi, tzinfo=ZoneInfo("Europe/Paris"))
    except ValueError:
        raise ProxyError(422, "date_invalide", "Cette date n'existe pas.") from None
    now = now or datetime.now(timezone.utc)
    if local < now + timedelta(minutes=DATE_MIN_MINUTES) or local > now + timedelta(days=DATE_MAX_DAYS):
        raise ProxyError(422, "date_invalide",
                         f"Choisissez une date entre dans {DATE_MIN_MINUTES} minutes et dans {DATE_MAX_DAYS} jours.")
    return local.isoformat(timespec="seconds")


class ProxyError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message

    def body(self) -> dict:
        return {"erreur": self.code, "message": self.message}


UNAVAILABLE = ProxyError(503, "indisponible", "Naomy est momentanément indisponible. Réessayez dans quelques minutes.")


async def _ready(db, tenant):
    from app.services import brand, naomy_bridge

    if brand.of(tenant) != brand.IMMO100 or not enabled():
        raise ProxyError(404, "indisponible", "Naomy n'est pas encore disponible dans votre espace.")
    if await naomy_bridge.active_connection(db, tenant.id) is None:
        raise ProxyError(409, "non_relie", "Activez d'abord Naomy.")


def _clean_error(status: int, data: dict) -> ProxyError:
    message = _text(data.get("message"), 300) or "Naomy n'a pas pu faire cette action."
    return ProxyError(status if 400 <= status < 500 else 502, _text(data.get("erreur"), 40) or "erreur", message)


async def relay(db, tenant, user_id, role, method: str, path: str, payload: dict | None = None, sender=None) -> dict:
    """Appel signé vers Naomy pour le compte de l'agence ; erreurs de Naomy rendues telles quelles (texte simple)."""
    await _ready(db, tenant)
    try:
        status, data = await call(method, path, tenant.id, user_id, role, payload, sender=sender)
    except Unavailable:
        raise UNAVAILABLE from None
    if status >= 400:
        raise _clean_error(status, data)
    return data


def check_id(value: str) -> str:
    if not ID_RE.fullmatch(value or ""):
        raise ProxyError(400, "requete_invalide", "Identifiant invalide.")
    return value


def need(allowed: bool, message: str = "Seuls le propriétaire et les administrateurs de l'agence peuvent le faire."):
    if not allowed:
        raise ProxyError(403, "role", message)


async def activate(db, tenant, user_id, role, sender=None) -> dict:
    """« Activer Naomy » : Bob crée un code d'appairage ESPACE et l'envoie à Naomy (POST /activer) ; déjà reliée = ok."""
    from app.services import brand, naomy_bridge

    need(can_validate(role))
    if brand.of(tenant) != brand.IMMO100 or not enabled():
        raise ProxyError(404, "indisponible", "Naomy n'est pas encore disponible dans votre espace.")
    if await naomy_bridge.active_connection(db, tenant.id) is not None:
        return {"ok": True, "deja_reliee": True}
    if not naomy_bridge.naomy_included(tenant):
        raise ProxyError(403, "abonnement", "Naomy n'est pas incluse dans votre abonnement.")
    code = await naomy_bridge.create_espace_code(db, tenant)
    try:
        status, data = await call("POST", "/activer", tenant.id, user_id, role, {"code_appairage": code}, sender=sender)
    except Unavailable:
        raise UNAVAILABLE from None
    if status >= 400:
        raise _clean_error(status, data)
    return {"ok": True, "deja_reliee": False}


def meta_url_ok(url) -> bool:
    """L'adresse de la page d'accord de Naomy : https, chez Naomy seulement (jamais une adresse quelconque)."""
    from app.core.config import get_settings

    parts = urlsplit(str(url or ""))
    if parts.scheme != "https":
        return False
    for allowed in (get_settings().naomy_base_url, get_settings().naomy_immo100_liaison_url):  # lot 180 : immo100.fr
        base = urlsplit(allowed or "")
        if base.netloc and parts.netloc == base.netloc and parts.path.startswith(base.path.rstrip("/") + "/"):
            return True
    return False
