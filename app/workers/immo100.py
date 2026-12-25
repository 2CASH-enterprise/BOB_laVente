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


@celery_app.task(name="app.workers.immo100.campaigns_task")
def campaigns_task() -> dict:
    """Lot 156 : e-mails des vagues Immo100 (du mardi au jeudi, 9 h - 11 h, heure de Paris ; rien en dehors)."""
    from app.services.immo100_campaigns import run

    return asyncio.run(_with_db(run))


@celery_app.task(name="app.workers.immo100.purge_task")
def purge_task() -> dict:
    from app.services.immo100 import purge

    return asyncio.run(_with_db(purge))


@celery_app.task(name="app.workers.immo100.journal_task")
def journal_task() -> dict:
    """Lot 142 — chaque heure : calendrier du journal, brouillons, rappels et publication du mardi à 8 h (Paris)."""
    from app.services.immo100_journal import run

    return asyncio.run(_with_db(run))


@celery_app.task(name="app.workers.immo100.journal_draft_task")
def journal_draft_task(article_id: str) -> bool:
    """Lot 142 — nouvelle version demandée dans le Super Admin : préparée tout de suite."""
    import uuid

    from app.models.immo100 import JournalArticle
    from app.services.immo100_journal import prepare_draft

    async def run(db):
        article = await db.get(JournalArticle, uuid.UUID(article_id))
        return bool(article and article.status == "PLANNED" and await prepare_draft(db, article))

    return asyncio.run(_with_db(run))


@celery_app.task(name="app.workers.immo100.alerts_task")
def alerts_task() -> dict:
    """Lot 144 — chaque matin : les nouveaux biens de chaque alerte confirmée."""
    from app.services.immo100_alerts import run

    return asyncio.run(_with_db(run))


@celery_app.task(name="app.workers.immo100.kit_report_task")
def kit_report_task() -> dict:
    """Lot 145 — le 1er du mois : rapport des QR codes du mois écoulé à chaque agence."""
    from app.services.immo100_kit import monthly_reports

    return asyncio.run(_with_db(monthly_reports))


@celery_app.task(name="app.workers.immo100.brand_refresh_task")
def brand_refresh_task() -> int:
    """Lot 148 — toutes les 15 min : adresses des agences habillées Immo100 (pour les e-mails)."""
    from app.services.brand import refresh

    return asyncio.run(_with_db(refresh))
