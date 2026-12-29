"""
Application Celery (section 36 : workers/celery_app.py). Broker et backend Redis,
déjà présent dans l'infrastructure depuis le Sprint 1 mais jamais utilisé jusqu'ici.
"""
from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings

settings = get_settings()

# Modules de tâches déclarés EXPLICITEMENT : autodiscover_tasks(["app.workers"]) cherche un
# fichier app/workers/tasks.py qui n'existe pas, et ne trouvait donc AUCUNE tâche — le worker
# refusait silencieusement les relances et le calcul des opportunités (« unregistered task »).
#
# Lot 50 — les relances sont réactivées : depuis le lot 49 elles partent par EMAIL (jamais sur
# WhatsApp), seulement aux clients qui ont accepté les offres, et seulement pour des conversations
# de moins de 14 jours (followup_service.FOLLOWUP_MAX_AGE).
TASK_MODULES = [
    "app.workers.opportunities",
    "app.workers.catalog_sync",
    "app.workers.appointment_reminders",
    "app.workers.notifications",
    "app.workers.followups",
    "app.workers.llm_budget",
    "app.workers.billing",
    "app.workers.renewals",
    "app.workers.reports",
    "app.workers.prospects",
    "app.workers.prospect_emails",
    "app.workers.order_reminders",
    "app.workers.monitoring",
    "app.workers.wa_templates",
    "app.workers.plan_quota",
    "app.workers.coexistence_sync",
    "app.workers.property_alerts",  # lot 80
    "app.workers.pige",  # lot 81
    "app.workers.inbound_leads",  # lot 83
    "app.workers.demo_purge",  # lot 73
    "app.workers.trainings",  # lot 139
    "app.workers.voice",  # lot 170
    "app.workers.site",  # lot 174
    "app.workers.immo100",  # lot 140
    "app.workers.positions",  # lot 113
    "app.workers.photo_studio",  # lot 87
    "app.workers.catalog_pdf",  # lot 88
    "app.workers.naomy",  # lot 89
    "app.workers.assistant",  # lot 92
]

celery_app = Celery("bob", broker=settings.redis_url, backend=settings.redis_url, include=TASK_MODULES)

celery_app.conf.beat_schedule = {
    # Phase 0 — mesure des issues : recalcul complet chaque nuit, à une heure creuse.
    "recompute-sales-opportunities-nightly": {
        "task": "app.workers.opportunities.recompute_opportunities_task",
        "schedule": crontab(hour=2, minute=30),
    },
    # Lot 21 — catalogues Meta connectés : prix, stock et nouveaux produits, chaque nuit.
    "sync-meta-catalogs-nightly": {
        "task": "app.workers.catalog_sync.sync_meta_catalogs_task",
        "schedule": crontab(hour=3, minute=0),
    },
    # Lot 78 — boutiques Shopify : prix, stock, variantes et fiches, chaque nuit.
    "sync-shopify-nightly": {
        "task": "app.workers.catalog_sync.sync_shopify_task",
        "schedule": crontab(hour=3, minute=20),
    },
    # Lot 25 — rappels de rendez-vous : la veille à partir de 18 h, heure de chaque boutique.
    "appointment-reminders": {
        "task": "app.workers.appointment_reminders.send_appointment_reminders_task",
        "schedule": crontab(minute="*/15"),
    },
    # Lot 37b — pastille et notifications : ce qui apparaît avec le temps (rendez-vous passé…).
    "notifications-check": {
        "task": "app.workers.notifications.check_all_task",
        "schedule": crontab(minute="*/10"),
    },
    # Lot 49/50 — relances par email des conversations restées sans réponse (boutiques qui les ont activées).
    "email-followups": {
        "task": "app.workers.followups.check_followups_task",
        "schedule": crontab(minute="*/15"),
    },
    # Lot 50 — alerte au Super Admin si le coût IA d'une boutique dépasse le seuil du mois.
    "llm-budget-alerts": {
        "task": "app.workers.llm_budget.check_budgets_task",
        "schedule": crontab(minute=5),
    },
    # Lot 51 — échéance de l'abonnement : emails au commerçant (7 jours avant, jour de grâce, pause).
    "billing-notices": {
        "task": "app.workers.billing.check_billing_task",
        "schedule": crontab(minute=20),
    },
    # Lot 55 — échéances des contrats du courtier : récapitulatif au cabinet et rappel unique au client.
    "contract-renewals": {
        "task": "app.workers.renewals.check_renewals_task",
        "schedule": crontab(minute=35),
    },
    # Lot 60 — rapport mensuel de début de mois (le rapport de renouvellement part avec billing-notices).
    "monthly-reports": {
        "task": "app.workers.reports.check_monthly_reports_task",
        "schedule": crontab(minute=50),
    },
    # Lot 61 — prospects restés sans réaction depuis un an : effacés (données personnelles).
    "purge-prospects": {
        "task": "app.workers.prospects.purge_prospects_task",
        "schedule": crontab(hour=3, minute=40),
    },
    # Lot 62 — emails de prospection : un email toutes les 3 minutes au plus (plafond et heures d'envoi vérifiés).
    # Lot 80 — alertes « nouveau bien » automatiques (agences Pro qui les ont activées), entre 9 h et 20 h.
    # Lot 81 — pige : ventes DVF des départements utiles (chaque heure), effacement après 6 mois (chaque nuit).
    # Lot 83 — demandes des agences reçues par email (portails, formulaire du site) : lues chaque minute.
    "leads-inbox": {
        "task": "app.workers.inbound_leads.read_leads_inbox_task",
        "schedule": crontab(minute="*"),
    },
    "leads-purge": {
        "task": "app.workers.inbound_leads.purge_leads_task",
        "schedule": crontab(hour=4, minute=20),
    },
    # Lot 87 : retouche des photos (fond blanc studio) et photos portées terminées.
    "photo-retouch": {
        "task": "app.workers.photo_studio.retouch_photos_task",
        "schedule": crontab(minute="*"),
    },
    "photo-worn": {
        "task": "app.workers.photo_studio.collect_worn_task",
        "schedule": crontab(minute="*"),
    },
    # Lot 89 — événements envoyés à Naomy (renvois 1 min, 5 min, 30 min, 2 h, 12 h) ; ménage la nuit.
    "naomy-events": {
        "task": "app.workers.naomy.send_naomy_events_task",
        "schedule": crontab(minute="*"),
    },
    "naomy-purge": {
        "task": "app.workers.naomy.purge_naomy_task",
        "schedule": crontab(hour=4, minute=40),
    },
    # Lot 92 — « Bob, votre assistant » : messages en retard, alertes, envois par Naomy, bilan du soir (20 h).
    "assistant-tick": {
        "task": "app.workers.assistant.assistant_tick_task",
        "schedule": crontab(minute="*"),
    },
    # Lot 73 : démos non transformées en compte, effacées 30 jours après leur création.
    "demo-purge": {
        "task": "app.workers.demo_purge.purge_demos_task",
        "schedule": crontab(hour=4, minute=40),
    },
    # Lot 139 : formations — inscriptions 3 ans après la session, contacts de la plaquette 3 ans après leur demande.
    "trainings-purge": {
        "task": "app.workers.trainings.purge_trainings_task",
        "schedule": crontab(hour=4, minute=45),
    },
    # Lot 140 : Immo100 — import Sirene le 2 du mois, contacts chaque jour (plafond mensuel), purge chaque nuit.
    "immo100-import": {
        "task": "app.workers.immo100.import_task",
        "schedule": crontab(day_of_month=2, hour=3, minute=10),
    },
    "site-purge": {  # lot 174 : conversations anonymes de la fenêtre du site, effacées après 30 jours
        "task": "app.workers.site.purge_task",
        "schedule": crontab(minute=40, hour=3),
    },
    "voice-digest": {  # lot 170 : récapitulatif des appels à 12 h et 19 h (heure de Paris), contrôlé dans la tâche
        "task": "app.workers.voice.digest_task",
        "schedule": crontab(minute=2),
    },
    "immo100-contacts": {
        "task": "app.workers.immo100.contacts_task",
        "schedule": crontab(hour=10, minute=35),
    },
    "immo100-campaigns": {  # lot 156
        "task": "app.workers.immo100.campaigns_task",
        "schedule": crontab(minute="*/5"),
    },
    "immo100-purge": {
        "task": "app.workers.immo100.purge_task",
        "schedule": crontab(hour=4, minute=55),
    },
    # Lot 142 : journal Immo100 (calendrier, brouillons, rappels, publication du mardi à 8 h, heure de Paris).
    "immo100-journal": {
        "task": "app.workers.immo100.journal_task",
        "schedule": crontab(minute=2),
    },
    # Lot 144 : alertes « nouveaux biens par e-mail » (chaque matin).
    "immo100-alerts": {
        "task": "app.workers.immo100.alerts_task",
        "schedule": crontab(hour=7, minute=40),
    },
    # Lot 145 : rapport mensuel des QR codes aux agences (le 1er du mois).
    "immo100-brand-refresh": {  # lot 148
        "task": "app.workers.immo100.brand_refresh_task",
        "schedule": crontab(minute="*/15"),
    },
    "immo100-kit-report": {
        "task": "app.workers.immo100.kit_report_task",
        "schedule": crontab(day_of_month=1, hour=8, minute=5),
    },
    # Lot 113 : point exact des livraisons effacé 30 jours après la livraison.
    "positions-purge": {
        "task": "app.workers.positions.purge_positions_task",
        "schedule": crontab(hour=4, minute=50),
    },
    "pige-dvf": {
        "task": "app.workers.pige.refresh_dvf_task",
        "schedule": crontab(minute=25),
    },
    "pige-purge": {
        "task": "app.workers.pige.purge_listings_task",
        "schedule": crontab(hour=4, minute=10),
    },
    "property-alerts": {
        "task": "app.workers.property_alerts.run_alerts_task",
        "schedule": crontab(minute="*/30"),
    },
    "prospect-emails": {
        "task": "app.workers.prospect_emails.send_prospect_email_task",
        "schedule": crontab(minute="*/3"),
    },
    # Lot 62 — boîte de prospection lue toutes les 15 minutes (réponses, adresses inexistantes).
    "prospect-inbox": {
        "task": "app.workers.prospect_emails.read_prospect_inbox_task",
        "schedule": crontab(minute="*/15"),
    },
    # Lot 63 — commandes non payées : relance 3 h après, puis le lendemain (entre 9 h et 20 h, heure du pays).
    "order-reminders": {
        "task": "app.workers.order_reminders.check_order_reminders_task",
        "schedule": crontab(minute=10),
    },
    # Lot 67 — monitoring : erreurs rangées et alertes chaque minute ; effacement après 30 jours chaque nuit.
    "monitoring-drain": {
        "task": "app.workers.monitoring.drain_task",
        "schedule": crontab(minute="*"),
    },
    # Lot 68 — statut chez Meta des modèles WhatsApp encore en attente (rien si l'interrupteur est éteint).
    "wa-templates-refresh": {
        "task": "app.workers.wa_templates.refresh_templates_task",
        "schedule": crontab(minute=25),
    },
    # Lot 73 d — numéro et statut du nom de chaque compte WhatsApp, d'après Meta.
    "wa-accounts-refresh": {
        "task": "app.workers.wa_templates.refresh_accounts_task",
        "schedule": crontab(hour=5, minute=10),
    },
    # Lot 69 — plafonds des formules : alertes à 80 % et 100 % (Bob ne s'arrête pas, sauf mode « pause »).
    "plan-quota-alerts": {
        "task": "app.workers.plan_quota.check_quotas_task",
        "schedule": crontab(minute=40),
    },
    # Lot 106 — restaurant : les plats « indisponibles aujourd'hui » reviennent sur la carte le lendemain.
    "restaurant-dishes-back": {
        "task": "app.workers.plan_quota.restore_dishes_task",
        "schedule": crontab(minute=5),
    },
    "monitoring-purge": {
        "task": "app.workers.monitoring.purge_task",
        "schedule": crontab(hour=4, minute=10),
    },
    # Lot 52 — coexistence : contacts et historique du téléphone, redemandés à Meta pendant les 24 h.
    "coexistence-sync-retry": {
        "task": "app.workers.coexistence_sync.retry_syncs_task",
        "schedule": crontab(minute="*/15"),
    },
}
celery_app.conf.timezone = "UTC"


# Lot 67 — monitoring : journal de l'application branché, tâches en échec capturées, dernier passage de chaque tâche.
def _install_monitoring() -> None:
    from datetime import datetime, timezone

    from celery.signals import task_failure, task_postrun, task_prerun

    from app.services import monitoring

    monitoring.install()
    started: dict = {}

    @task_prerun.connect(weak=False)
    def _on_prerun(task_id=None, task=None, **kwargs):
        started[task_id] = datetime.now(timezone.utc)

    @task_postrun.connect(weak=False)
    def _on_postrun(task_id=None, task=None, state=None, **kwargs):
        monitoring.record_task_run(getattr(task, "name", "?"), state or "?", started.pop(task_id, None))

    @task_failure.connect(weak=False)
    def _on_failure(sender=None, exception=None, einfo=None, **kwargs):
        monitoring.capture_task_failure(getattr(sender, "name", "?"), exception, getattr(einfo, "tb", None))


_install_monitoring()

