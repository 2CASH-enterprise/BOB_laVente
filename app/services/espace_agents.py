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
import time
from urllib.parse import urlsplit

TAG = b"espace-v1"
VERSION = "1"
TIMEOUT = 5.0
MAX_SKEW = 300
STATES = ("ACTIF", "A_ACTIVER", "A_RELIER", "PAUSE")
MAX_TODO = 20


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


def user_header(user_id, role: str) -> str:
    """X-Bob-Utilisateur : identifiant stable et opaque + rôle, jamais d'e-mail ni de nom (demande de Naomy)."""
    return json.dumps({"id": str(user_id), "role": str(role).upper()}, separators=(",", ":"))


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


NAOMY = {"code": "NAOMY", "nom": "Naomy", "role": "Communication · Facebook et Instagram", "rubrique": "communication"}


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
    return {"agents": [card], "a_faire": todo}
