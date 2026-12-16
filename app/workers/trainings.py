"""Lot 139 — formations : inscriptions effacées 3 ans après la session, contacts de la plaquette 3 ans après leur
dernière demande (chaque nuit)."""
import asyncio

from app.workers.celery_app import celery_app
from app.workers.inbound_leads import _with_db


@celery_app.task(name="app.workers.trainings.purge_trainings_task")
def purge_trainings_task() -> dict:
    from app.services.trainings import purge

    return asyncio.run(_with_db(purge))
