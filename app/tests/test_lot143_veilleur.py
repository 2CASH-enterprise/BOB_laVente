"""
Lot 143 (21/12) — le veilleur, dans l'API : il prévient quand les tâches automatiques sont arrêtées (worker ou beat
arrêtés, Redis injoignable), quand Mistral refuse la clé (contrôle quotidien, ou tout de suite après un refus vu
pendant une conversation) et avant l'échéance de la clé (MISTRAL_KEY_EXPIRES). Bibliothèques figées par
constraints.txt (le 21/12, kombu 5.7 avait arrêté le worker).
"""
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.superadmin_user import SuperAdminUser
from app.services import watchdog

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
DRAIN = "app.workers.monitoring.drain_task"


class KeyError401(Exception):
    status_code = 401


class Busy500(Exception):
    status_code = 500


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    watchdog._local.clear()
    monkeypatch.setattr(watchdog, "_started_at", NOW - timedelta(hours=2))
    s = get_settings()
    monkeypatch.setattr(s, "llm_provider", "mistral")
    monkeypatch.setattr(s, "mistral_api_key", "cle-de-test")
    monkeypatch.setattr(s, "mistral_key_expires", "")
    yield
    watchdog._local.clear()


async def admins(db, n=2):
    for _ in range(n):
        db.add(SuperAdminUser(email=f"{uuid.uuid4().hex[:8]}@agencai.ci", full_name="Admin", active=True, roles=["OWNER"],
                              hashed_password=hash_password("motdepasse-123")))
    db.add(SuperAdminUser(email="ancien@agencai.ci", full_name="Ancien", active=False, roles=["OWNER"],
                          hashed_password=hash_password("motdepasse-123")))
    await db.commit()


def outbox():
    sent = []
    return sent, lambda **kw: sent.append(kw) or True


def runs(minutes_ago: float | None) -> dict:
    return {} if minutes_ago is None else {DRAIN: {"state": "SUCCESS", "ended": (NOW - timedelta(minutes=minutes_ago)).isoformat()}}


def fresh(at: datetime) -> dict:
    return {DRAIN: {"state": "SUCCESS", "ended": at.isoformat()}}


async def ok_ai():
    return None


def test_tasks_problem():
    assert watchdog.tasks_problem(NOW, runs(2), True) is None
    assert "11 minutes" in watchdog.tasks_problem(NOW, runs(11), True)
    assert "Aucun passage" in watchdog.tasks_problem(NOW, runs(None), True)
    watchdog._started_at = NOW - timedelta(minutes=5)  # l'API vient de démarrer : on laisse le temps aux tâches
    assert watchdog.tasks_problem(NOW, runs(None), True) is None


def test_redis_down_is_a_problem(monkeypatch):
    monkeypatch.setattr(get_settings(), "monitoring_queue", "redis")
    assert "Redis ne répond plus" in watchdog.tasks_problem(NOW, runs(1), False)


@pytest.mark.asyncio
async def test_tasks_down_alerts_once_an_hour_then_back(db_session):
    await admins(db_session)
    sent, send = outbox()
    r = await watchdog.check_once(db_session, NOW, send=send, ai_caller=ok_ai, runs=runs(15), redis_ok=True)
    assert r["tasks"] == "down" and r["emails"] == 2 and len(sent) == 2
    assert sent[0]["subject"] == "Bob — les tâches automatiques sont arrêtées" and "docker compose up -d --force-recreate worker beat" in sent[0]["body"]
    assert "ancien@agencai.ci" not in [m["to"] for m in sent]
    await watchdog.check_once(db_session, NOW + timedelta(minutes=30), send=send, ai_caller=ok_ai, runs=runs(45), redis_ok=True)
    assert len(sent) == 2  # pas plus d'un e-mail par heure
    await watchdog.check_once(db_session, NOW + timedelta(minutes=61), send=send, ai_caller=ok_ai, runs=runs(76), redis_ok=True)
    assert len(sent) == 4
    back = NOW + timedelta(minutes=90)
    r = await watchdog.check_once(db_session, back, send=send, ai_caller=ok_ai,
                                  runs={DRAIN: {"state": "SUCCESS", "ended": back.isoformat()}}, redis_ok=True)
    assert r["tasks"] == "ok" and sent[-1]["subject"] == "Bob — les tâches automatiques sont reparties" and "90 minutes" in sent[-1]["body"]
    assert "tasks_down_since" not in watchdog.read_state()


@pytest.mark.asyncio
async def test_refused_key_alerts_and_recovery(db_session):
    await admins(db_session, 1)
    sent, send = outbox()
    calls = []

    async def refused():
        calls.append(1)
        raise KeyError401("Your API key expired")
    r = await watchdog.check_once(db_session, NOW, send=send, ai_caller=refused, runs=runs(1), redis_ok=True)
    assert r["ai"] == "REFUSED" and "la clé Mistral est refusée" in sent[0]["subject"] and "console.mistral.ai" in sent[0]["body"]
    await watchdog.check_once(db_session, NOW + timedelta(hours=1), send=send, ai_caller=refused, runs=fresh(NOW + timedelta(hours=1)), redis_ok=True)
    assert len(calls) == 1 and len(sent) == 1  # un contrôle par jour
    watchdog.note_ai_failure(KeyError401())  # refus vu pendant une conversation : contrôle au passage suivant
    await watchdog.check_once(db_session, NOW + timedelta(hours=2), send=send, ai_caller=refused, runs=fresh(NOW + timedelta(hours=2)), redis_ok=True)
    assert len(calls) == 2 and len(sent) == 1  # au plus un e-mail toutes les 6 heures
    await watchdog.check_once(db_session, NOW + timedelta(hours=26), send=send, ai_caller=ok_ai, runs=fresh(NOW + timedelta(hours=26)), redis_ok=True)
    assert sent[-1]["subject"] == "Bob — la clé Mistral fonctionne de nouveau" and watchdog.read_state()["ai_status"] == "OK"


@pytest.mark.asyncio
async def test_transient_ai_errors_change_nothing(db_session):
    await admins(db_session, 1)
    sent, send = outbox()
    watchdog.note_ai_failure(Busy500())
    assert "ai_auth_seen" not in watchdog.read_state()

    async def busy():
        raise Busy500()
    r = await watchdog.check_once(db_session, NOW, send=send, ai_caller=busy, runs=runs(1), redis_ok=True)
    assert r["ai"] == "UNKNOWN" and sent == []


@pytest.mark.asyncio
async def test_no_key_or_other_provider(monkeypatch):
    monkeypatch.setattr(get_settings(), "mistral_api_key", "")
    assert await watchdog.ai_key_status(ok_ai) == "REFUSED"
    monkeypatch.setattr(get_settings(), "llm_provider", "anthropic")
    assert await watchdog.ai_key_status(ok_ai) == "UNKNOWN"


@pytest.mark.asyncio
async def test_expiry_reminders_14_then_3_days(db_session, monkeypatch):
    await admins(db_session, 1)
    sent, send = outbox()
    monkeypatch.setattr(get_settings(), "mistral_key_expires", (NOW.date() + timedelta(days=20)).isoformat())
    await watchdog.check_once(db_session, NOW, send=send, ai_caller=ok_ai, runs=runs(1), redis_ok=True)
    assert sent == []
    for days, expected in ((6, 1), (7, 1), (10, 1), (17, 2), (18, 2)):
        await watchdog.check_once(db_session, NOW + timedelta(days=days), send=send, ai_caller=ok_ai,
                                  runs={DRAIN: {"ended": (NOW + timedelta(days=days)).isoformat()}}, redis_ok=True)
        assert len(sent) == expected, days
    assert "expire dans 14 jours" in sent[0]["subject"] and "expire dans 3 jours" in sent[1]["subject"]
    monkeypatch.setattr(get_settings(), "mistral_key_expires", "2027-12-31")  # nouvelle clé : rappels remis à zéro
    await watchdog.check_once(db_session, NOW + timedelta(days=19), send=send, ai_caller=ok_ai,
                              runs={DRAIN: {"ended": (NOW + timedelta(days=19)).isoformat()}}, redis_ok=True)
    assert len(sent) == 2 and watchdog.read_state()["expiry_sent"] == {"for": "2027-12-31", "steps": []}
    monkeypatch.setattr(get_settings(), "mistral_key_expires", "pas une date")
    assert watchdog.expiry_date() is None


def test_monitoring_line(monkeypatch):
    assert watchdog.ai_check_view(NOW)["status"] == "idle"
    watchdog.write_state({"ai_status": "OK", "ai_checked_at": NOW.isoformat()})
    v = watchdog.ai_check_view(NOW)
    assert v["status"] == "ok" and "date d'expiration non renseignée" in v["detail"]
    monkeypatch.setattr(get_settings(), "mistral_key_expires", (NOW.date() + timedelta(days=5)).isoformat())
    assert watchdog.ai_check_view(NOW)["status"] == "warn"
    watchdog.write_state({"ai_status": "REFUSED"})
    assert watchdog.ai_check_view(NOW)["status"] == "ko"


@pytest.mark.asyncio
async def test_monitoring_page_has_the_ai_key_line(db_session):
    from app.services import monitoring_status

    keys = [c["key"] for c in (await monitoring_status.checks(db_session, NOW))["checks"]]
    assert "ai_key" in keys


@pytest.mark.asyncio
async def test_bob_conversation_refusal_wakes_the_watchdog(monkeypatch):
    from app.agents import orchestrator

    class Client:
        async def create_message(self, **kwargs):
            raise KeyError401("expired")
    with pytest.raises(KeyError401):
        await orchestrator._create_with_retries(Client())
    assert "ai_auth_seen" in watchdog.read_state()


def test_started_with_the_api_and_off_in_tests():
    main = (ROOT / "app" / "main.py").read_text()
    assert "asyncio.create_task(watchdog.loop())" in main and "get_settings().watchdog_enabled" in main
    assert 'os.environ.setdefault("WATCHDOG_ENABLED", "false")' in (ROOT / "app" / "tests" / "conftest.py").read_text()


def test_every_library_is_pinned():
    docker = (ROOT / "Dockerfile").read_text()
    assert "pip install --no-cache-dir -r requirements.txt -c constraints.txt" in docker and "COPY requirements.txt constraints.txt ./" in docker
    norm = lambda n: re.sub(r"\[.*\]", "", n).strip().lower().replace("_", "-")  # noqa: E731
    pins = {norm(l.split("==")[0]): l.split("==")[1].strip() for l in (ROOT / "constraints.txt").read_text().splitlines()
            if "==" in l and not l.startswith("#")}
    assert pins["kombu"] == "5.5.4" and pins["redis"] == "5.2.1" and len(pins) > 80
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            name, version = line.split("#")[0].split("==")
            assert pins[norm(name)] == version.strip(), name
