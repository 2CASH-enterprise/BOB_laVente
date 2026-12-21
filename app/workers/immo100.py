"""Lot 140 — Immo100 : import Sirene chaque mois, recherche des contacts chaque jour (dans le plafond du mois),
demandes des clients effacées après 6 mois et signalements traités après 12 mois (chaque nuit)."""
import asyncio

from app.workers.celery_app import celery_app
from app.workers.inbound_leads import _with_db


@celery_app.task(name="app.workers.immo100.import_task")
def import_task() -> dict:
    from app.services.immo100_sirene import import_all

    async def run(db):
        runs = await import_all(db)
        return {r.city: {"kept": r.kept, "created": r.created, "closed": r.closed, "error": r.error} for r in runs}

    return asyncio.run(_with_db(run))


@celery_app.task(name="app.workers.immo100.contacts_task")
def contacts_task() -> dict:
    from app.services.immo100_contacts import run_batch

    return asyncio.run(_with_db(run_batch))


@celery_app.task(name="app.workers.immo100.purge_task")
def purge_task() -> dict:
    from app.services.immo100 import purge

    return asyncio.run(_with_db(purge))
