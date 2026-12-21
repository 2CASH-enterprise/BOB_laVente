"""
Lot 143 (21/12) — le veilleur : il tourne DANS L'API (toujours en marche, puisqu'elle sert le site), pas dans le
worker. Le 21/12, le worker s'est arrêté et la clé Mistral a expiré sans aucune alerte : les alertes du monitoring
(lot 67) sont envoyées par le worker lui-même, qui ne tournait plus.

Toutes les 5 minutes :
1. Tâches automatiques : si le monitoring (« monitoring-drain », chaque minute) n'a plus tourné depuis 10 minutes,
   ou si Redis ne répond plus, un e-mail aux Super Admins (au plus un par heure tant que ça dure), puis un e-mail
   « c'est reparti ».
2. Clé de l'IA : un tout petit appel à Mistral une fois par jour, et tout de suite si Bob vient de recevoir un refus
   de clé (401 / 403) pendant une conversation. Clé refusée : e-mail immédiat (au plus toutes les 6 heures), puis
   « c'est reparti ». Les erreurs passagères (réseau, 5xx, 429) ne déclenchent rien.
3. Échéance de la clé (réglage MISTRAL_KEY_EXPIRES, AAAA-MM-JJ) : un rappel 14 jours puis 3 jours avant.
Jamais d'exception : surveiller ne doit rien casser. L'état est gardé dans Redis (en mémoire si Redis est absent).
"""
import asyncio
import json
import logging
from datetime import date, datetime, timedelta, timezone

from app.services import monitoring

logger = logging.getLogger(__name__)

STATE_KEY = "bob:watchdog"
EVERY = 300
TASKS_LATE = timedelta(minutes=10)
TASKS_REALERT = timedelta(hours=1)
STARTUP_GRACE = timedelta(minutes=15)
AI_PING_EVERY = timedelta(hours=24)
AI_REALERT = timedelta(hours=6)
EXPIRY_STEPS = (14, 3)
DRAIN_TASK = "app.workers.monitoring.drain_task"
AUTH_STATUSES = (401, 403)

_local: dict = {}
_started_at = datetime.now(timezone.utc)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse(value) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def read_state() -> dict:
    state = dict(_local)
    if monitoring._redis_ok():
        try:
            raw = monitoring._client().get(STATE_KEY)
            if raw:
                state.update(json.loads(raw))
        except Exception:  # noqa: BLE001
            monitoring._redis_failed()
    return state


def write_state(state: dict) -> None:
    _local.clear()
    _local.update(state)
    if monitoring._redis_ok():
        try:
            monitoring._client().set(STATE_KEY, json.dumps(state))
        except Exception:  # noqa: BLE001
            monitoring._redis_failed()


def note_ai_failure(exc: BaseException) -> None:
    """Appelé quand un appel à l'IA échoue : un refus de clé déclenche un contrôle au prochain passage du veilleur."""
    try:
        status = getattr(exc, "status_code", None)
        if status in AUTH_STATUSES:
            state = read_state()
            state["ai_auth_seen"] = now_utc().isoformat()
            write_state(state)
    except Exception:  # noqa: BLE001
        pass


# --- Contrôles ---------------------------------------------------------------------------------------------------

def tasks_problem(now: datetime, runs: dict | None = None, redis_ok: bool | None = None) -> str | None:
    """Le problème des tâches automatiques, ou None si tout tourne."""
    if (monitoring._queue_mode() == "redis") and not (monitoring.redis_ping() is not None if redis_ok is None else redis_ok):
        return "Redis ne répond plus : les tâches automatiques et les limites d'appels sont arrêtées."
    runs = monitoring.read_task_runs() if runs is None else runs
    ended = _parse((runs.get(DRAIN_TASK) or {}).get("ended"))
    if ended is None:
        if now - _started_at < STARTUP_GRACE:
            return None
        return "Aucun passage des tâches automatiques n'a été vu : le worker ou le beat ne tournent pas."
    if now - ended > TASKS_LATE:
        minutes = int((now - ended).total_seconds() // 60)
        return f"Les tâches automatiques n'ont plus tourné depuis {minutes} minutes : le worker ou le beat sont arrêtés."
    return None


async def ai_key_status(caller=None) -> str:
    """« OK », « REFUSED » (clé refusée, expirée ou sans crédit) ou « UNKNOWN » (erreur passagère, IA non utilisée)."""
    from app.core.config import get_settings

    settings = get_settings()
    if settings.llm_provider != "mistral":
        return "UNKNOWN"
    if not settings.mistral_api_key:
        return "REFUSED"
    try:
        if caller is not None:
            await caller()
        else:
            from mistralai.client.sdk import Mistral

            await Mistral(api_key=settings.mistral_api_key).chat.complete_async(
                model=settings.mistral_classifier_model, messages=[{"role": "user", "content": "OK"}], max_tokens=1)
        return "OK"
    except Exception as exc:  # noqa: BLE001
        status = getattr(exc, "status_code", None)
        if status in AUTH_STATUSES:
            return "REFUSED"
        return "UNKNOWN"


def expiry_date() -> date | None:
    from app.core.config import get_settings

    try:
        return date.fromisoformat(get_settings().mistral_key_expires) if get_settings().mistral_key_expires else None
    except ValueError:
        return None


# --- Alertes -----------------------------------------------------------------------------------------------------

async def _admins(db) -> list[str]:
    from sqlalchemy import select

    from app.models.superadmin_user import SuperAdminUser

    return list((await db.execute(select(SuperAdminUser.email).where(SuperAdminUser.active.is_(True)))).scalars().all())


async def _send(db, subject: str, body: str, send=None) -> int:
    if send is None:
        from app.services.email_service import send_email as send
    count = 0
    for email in await _admins(db):
        try:
            await asyncio.to_thread(send, to=email, subject=subject, body=body)
            count += 1
        except Exception:  # noqa: BLE001
            logger.warning("Veilleur : e-mail d'alerte non envoyé")
    return count


TASKS_HELP = ("Sur le serveur, pour regarder : cd /opt/bob && docker compose ps worker beat && docker compose logs worker "
              "--since 30m | tail -40\nPour redémarrer : docker compose up -d --force-recreate worker beat")
AI_HELP = ("Créez une nouvelle clé sur https://console.mistral.ai (API Keys), puis remplacez MISTRAL_API_KEY dans "
           "/opt/bob/.env (avec read -s, sans l'afficher) et recréez api, worker et beat. Pensez à mettre à jour "
           "MISTRAL_KEY_EXPIRES.")


async def check_once(db, now: datetime | None = None, *, send=None, ai_caller=None, runs: dict | None = None,
                     redis_ok: bool | None = None) -> dict:
    now = now or now_utc()
    state = read_state()
    report = {"tasks": "ok", "ai": state.get("ai_status", "UNKNOWN"), "emails": 0}

    # 1. Tâches automatiques
    problem = await asyncio.to_thread(tasks_problem, now, runs, redis_ok)  # appels Redis synchrones : hors de la boucle
    if problem:
        report["tasks"] = "down"
        state.setdefault("tasks_down_since", now.isoformat())
        last = _parse(state.get("tasks_alerted_at"))
        if last is None or now - last >= TASKS_REALERT:
            report["emails"] += await _send(db, "Bob — les tâches automatiques sont arrêtées",
                                            f"Bonjour,\n\n{problem}\n\nRelances, rappels, journal Immo100, contacts des "
                                            f"agences et alertes du monitoring sont en attente. Les réponses de Bob sur "
                                            f"WhatsApp continuent.\n\n{TASKS_HELP}\n\n— Le veilleur de Bob", send)
            state["tasks_alerted_at"] = now.isoformat()
    elif state.get("tasks_down_since"):
        since = _parse(state["tasks_down_since"])
        minutes = int((now - since).total_seconds() // 60) if since else 0
        if state.get("tasks_alerted_at"):
            report["emails"] += await _send(db, "Bob — les tâches automatiques sont reparties",
                                            f"Bonjour,\n\nLes tâches automatiques tournent de nouveau (arrêt d'environ "
                                            f"{minutes} minutes).\n\n— Le veilleur de Bob", send)
        state.pop("tasks_down_since", None)
        state.pop("tasks_alerted_at", None)

    # 2. Clé de l'IA : une fois par jour, ou tout de suite après un refus vu pendant une conversation
    checked = _parse(state.get("ai_checked_at"))
    seen = _parse(state.get("ai_auth_seen"))
    if checked is None or now - checked >= AI_PING_EVERY or (seen is not None and seen > checked):
        status = await ai_key_status(ai_caller)
        state["ai_checked_at"] = now.isoformat()
        state.pop("ai_auth_seen", None)
        if status != "UNKNOWN":
            before = state.get("ai_status")
            state["ai_status"] = status
            report["ai"] = status
            if status == "REFUSED":
                last = _parse(state.get("ai_alerted_at"))
                if last is None or now - last >= AI_REALERT:
                    report["emails"] += await _send(db, "Bob — la clé Mistral est refusée : Bob ne peut plus répondre avec l'IA",
                                                    f"Bonjour,\n\nMistral refuse la clé de Bob (clé expirée, supprimée ou "
                                                    f"sans crédit). Les réponses IA de Bob et les brouillons du journal "
                                                    f"Immo100 échouent.\n\n{AI_HELP}\n\n— Le veilleur de Bob", send)
                    state["ai_alerted_at"] = now.isoformat()
            elif before == "REFUSED":
                report["emails"] += await _send(db, "Bob — la clé Mistral fonctionne de nouveau",
                                                "Bonjour,\n\nMistral accepte de nouveau la clé de Bob.\n\n— Le veilleur de Bob", send)
                state.pop("ai_alerted_at", None)

    # 3. Échéance de la clé
    expires = expiry_date()
    if expires:
        left = (expires - now.date()).days
        sent = state.get("expiry_sent") or {}
        if sent.get("for") != expires.isoformat():
            sent = {"for": expires.isoformat(), "steps": []}
        for step in EXPIRY_STEPS:
            if left <= step and step not in sent["steps"]:
                when = "aujourd'hui" if left <= 0 else f"dans {left} jour{'s' if left > 1 else ''}"
                report["emails"] += await _send(db, f"Bob — la clé Mistral expire {when}",
                                                f"Bonjour,\n\nLa clé Mistral de Bob expire le {expires.strftime('%d/%m/%Y')} "
                                                f"({when}). Sans nouvelle clé, Bob ne pourra plus répondre avec l'IA.\n\n"
                                                f"{AI_HELP}\n\n— Le veilleur de Bob", send)
                sent["steps"] = sorted({*sent["steps"], *[s for s in EXPIRY_STEPS if left <= s]})
                break
        state["expiry_sent"] = sent
    write_state(state)
    return report


def ai_check_view(now: datetime | None = None) -> dict:
    """Ligne « Clé de l'IA » de la page Monitoring."""
    now = now or now_utc()
    state = read_state()
    expires = expiry_date()
    checked = _parse(state.get("ai_checked_at"))
    when = f" · contrôlée le {checked.astimezone(timezone(timedelta(hours=1))).strftime('%d/%m à %H:%M')}" if checked else ""
    if state.get("ai_status") == "REFUSED":
        return {"key": "ai_key", "name": "Clé de l'IA", "status": "ko", "detail": f"Refusée par Mistral{when}", "test": False}
    if expires and (expires - now.date()).days <= 14:
        left = (expires - now.date()).days
        return {"key": "ai_key", "name": "Clé de l'IA", "status": "warn" if left > 0 else "ko",
                "detail": f"Expire le {expires.strftime('%d/%m/%Y')}{when}", "test": False}
    if state.get("ai_status") == "OK":
        detail = f"Acceptée{when}" + (f" · expire le {expires.strftime('%d/%m/%Y')}" if expires else " · date d'expiration non renseignée")
        return {"key": "ai_key", "name": "Clé de l'IA", "status": "ok", "detail": detail, "test": False}
    return {"key": "ai_key", "name": "Clé de l'IA", "status": "idle", "detail": "Pas encore contrôlée", "test": False}


async def loop() -> None:
    """Lancée au démarrage de l'API ; un passage toutes les 5 minutes, jamais d'exception."""
    from app.core.database import AsyncSessionLocal

    await asyncio.sleep(60)
    while True:
        try:
            async with AsyncSessionLocal() as db:
                await check_once(db)
        except Exception:  # noqa: BLE001
            logger.warning("Veilleur : passage impossible")
        await asyncio.sleep(EVERY)
