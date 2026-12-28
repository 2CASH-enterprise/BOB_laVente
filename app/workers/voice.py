"""Lot 170 — Bob au téléphone : récapitulatif des appels à l'agence à 12 h et 19 h (heure de Paris), urgent à part ;
appels et transcriptions effacés 12 mois après l'appel."""
import asyncio
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.workers.celery_app import celery_app
from app.workers.inbound_leads import _with_db

DIGEST_HOURS = (12, 19)


def due(now: datetime) -> bool:
    return now.astimezone(ZoneInfo("Europe/Paris")).hour in DIGEST_HOURS


@celery_app.task(name="app.workers.voice.digest_task")
def digest_task() -> dict:
    from app.services import voice_agent

    now = datetime.now(timezone.utc)
    if not due(now):
        return {"skipped": True}

    async def run(db):
        sent = await voice_agent.digest(db, now)
        purged = await voice_agent.purge(db, now)
        return {"sent": sent, "purged": purged}

    return asyncio.run(_with_db(run))
