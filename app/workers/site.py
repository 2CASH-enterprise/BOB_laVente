"""Lot 174 — Bob sur votre site : conversations anonymes de la fenêtre (ni coordonnées, ni rendez-vous) effacées
30 jours après leur dernier message. Chaque jour à 3 h 40 (UTC)."""
import asyncio

from app.workers.celery_app import celery_app
from app.workers.inbound_leads import _with_db


@celery_app.task(name="app.workers.site.purge_task")
def purge_task() -> dict:
    from app.services import site_chat

    async def run(db):
        return {"purged": await site_chat.purge(db)}

    return asyncio.run(_with_db(run))
