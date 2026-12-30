"""
Lot 179 (30/12, validé par Thérèse, maquette « Lot Z ») — 5 agences de test pour refaire tout le parcours avant les
vraies agences, puis les supprimer.

- Créées depuis le Super Admin (Propriétaire seulement) avec l'adresse et le numéro de Thérèse : les codes, e-mails et
  appels arrivent chez elle. Chaque agence reçoit sur une variante de l'adresse (prenom+test1@…) : 5 adresses, 5 espaces.
- SIRET fictif « TEST… » : immo100.is_test / not_test. Fiche publique marquée (bandeau, « (test) » dans le nom),
  jamais indexée, absente du plan du site, en fin de liste, hors des chiffres (agences recensées, Super Admin, files
  et résultats d'appels, vagues, recherche de contacts). L'import Sirene ne la ferme pas.
- « Remettre à zéro » : supprime l'espace (compte, conversations, rendez-vous… par ON DELETE CASCADE), les demandes,
  revendications, appels et QR de la fiche, et la remet « non revendiquée ». « Supprimer toutes » efface tout.
- Liste de contrôle : séries et étapes cochées gardées dans le journal d'audit (aucune table en plus).
"""
import secrets
import time
from datetime import datetime

from sqlalchemy import delete, select

from app.models.audit_log import AuditLog
from app.models.immo100 import (AgencyCall, AgencyQrCode, AgencyQrScan, DirectoryAgency, DirectoryClaim, DirectoryReport,
                                DirectoryRequest, ProspectWaveMember)
from app.services import immo100
from app.services.audit import log_audit_event

AGENCIES = [  # nom, quartier, adresse fictive
    ("Agence des Pentes (test)", "lyon-1er", "12 montée de la Grande-Côte"),
    ("Cabinet Bellecour (test)", "lyon-2e", "8 rue Émile-Zola"),
    ("Maison Part-Dieu (test)", "lyon-3e", "40 rue de Bonnel"),
    ("Immo Croix-Rousse (test)", "lyon-4e", "5 place de la Croix-Rousse"),
    ("Agence Brotteaux (test)", "lyon-6e", "21 boulevard des Belges"),
]
COMMUNE_CODES = {"lyon-1er": "69381", "lyon-2e": "69382", "lyon-3e": "69383", "lyon-4e": "69384", "lyon-6e": "69386"}
STEPS = [
    ("prospection", "Prospection", "E-mail 1 reçu · lien « C'est mon agence » · appel depuis la fiche d'appel (issue, e-mail après l'appel)"),
    ("revendication", "Revendication", "Par code e-mail · par justificatif (validé dans le Super Admin) · espace créé, connexion directe"),
    ("espace", "Espace agence", "Ma fiche (logo, photo, horaires) · Mes biens · Mon kit QR · Équipe · aucune mention ni lien AgenC'AI"),
    ("cloisonnement", "Cloisonnement", "Agence refusée sur agenc-ai.com · compte AgenC'AI refusé sur immo100.fr/espace · e-mails et liens vers immo100.fr"),
    ("whatsapp", "Bob sur WhatsApp", "Relier WhatsApp · un client écrit · questions sur un bien · rendez-vous (créneaux proposés et « à confirmer »)"),
    ("site", "Bob sur le site", "Installer la fenêtre · discuter · formulaire avant rendez-vous · bouton « Discuter avec Bob » sur la fiche"),
    ("telephone", "Bob au téléphone", "Un client appelle · rendez-vous ou message · transcription dans l'espace"),
    ("naomy", "Naomy", "Activer · relier Facebook/Instagram · une publication à valider · tout reste sur immo100.fr"),
    ("demandes", "Demandes Immo100", "Demande d'un client · 1 gratuite par mois sans Bob · demande d'estimation d'un vendeur"),
    ("nettoyage", "Nettoyage", "Remettre à zéro une agence · refaire le parcours · supprimer toutes les agences de test"),
]
STEP_KEYS = {k for k, _, _ in STEPS}
SERIES, STEP, PROBLEM = "IMMO100_TEST_SERIES", "IMMO100_TEST_STEP", "IMMO100_TEST_PROBLEM"
MAX_NOTE = 500


class TestError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def plus_address(email: str, n: int) -> str:
    local, _, domain = email.strip().lower().partition("@")
    return f"{local.split('+')[0]}+test{n}@{domain}"


async def agencies(db) -> list[DirectoryAgency]:
    rows = (await db.execute(select(DirectoryAgency).where(DirectoryAgency.siret.like(f"{immo100.TEST_PREFIX}%"))
                             .order_by(DirectoryAgency.siret))).scalars().all()
    return list(rows)


async def view(db) -> dict:
    from app.models.tenant import Tenant
    from app.models.whatsapp_account import WhatsAppAccount
    from app.services import channels
    from app.services.immo100_sirene import all_zones

    out = []
    for a in await agencies(db):
        tenant = await db.get(Tenant, a.tenant_id) if a.tenant_id else None
        space = None
        if tenant is not None:
            wa = (await db.execute(select(WhatsAppAccount.id).where(WhatsAppAccount.tenant_id == tenant.id).limit(1))).first()
            space = {"tenant_id": str(tenant.id), "whatsapp": wa is not None,
                     "channels": sorted(c for c in channels.LIVE if channels.enabled(tenant, c))}
        out.append({"id": str(a.id), "name": a.name, "zone": all_zones().get(a.zone or "", {}).get("label", a.zone), "email": a.contact_email, "phone": a.phone,
                    "claimed": a.tenant_id is not None, "space": space, "url": immo100.agency_url(a),
                    "claim_url": immo100.claim_url(a)})
    return {"agencies": out, "checklist": await checklist(db)}


async def create(db, email: str, phone: str, actor: str, now: datetime | None = None) -> list[DirectoryAgency]:
    from app.services.contact_capture import valid_email

    now = now or immo100.now_utc()
    address = valid_email(email)
    number = immo100.clean_phone(phone)
    if not address:
        raise TestError(422, "Adresse e-mail invalide.")
    if not number:
        raise TestError(422, "Numéro de téléphone invalide.")
    if await agencies(db):
        raise TestError(409, "Les agences de test existent déjà : supprimez-les d'abord pour en créer d'autres.")
    from app.services.immo100_sirene import all_zones, slug_for

    made = []
    for n, (name, zone, street) in enumerate(AGENCIES, start=1):
        conf = all_zones()[zone]
        a = DirectoryAgency(siret=f"{immo100.TEST_PREFIX}{n:010d}", siren=f"{immo100.TEST_PREFIX}{n:05d}",
                            slug=slug_for(name, f"{immo100.TEST_PREFIX}{n:010d}"), name=name, legal_name=f"{name.replace(' (test)', '')} (société fictive)",
                            naf="68.31Z", address=street, postal_code=conf["postal_code"], commune="Lyon",
                            commune_code=COMMUNE_CODES.get(zone), city=conf["city"], zone=zone, seen_at=now,
                            contact_status="VALIDATED", contact_kind="GENERIC", contact_email=plus_address(address, n),
                            contact_note="Agence de test", contact_decided_by=actor, contact_decided_at=now,
                            phone=number, phone_status="VALIDATED", phone_decided_by=actor, phone_decided_at=now,
                            opt_out_token=secrets.token_hex(16))
        db.add(a)
        made.append(a)
    await log_audit_event(db, actor=actor, action="IMMO100_TESTS_CREATED", details={"count": len(made)})
    await db.commit()
    return made


async def _drop_space(db, agency: DirectoryAgency) -> None:
    """Supprime l'espace de l'agence (le reste suit par ON DELETE CASCADE, comme pour l'agence de test du lot 146 b)."""
    from app.models.tenant import Tenant
    from app.models.user import User

    if agency.tenant_id is None:
        return
    tenant_id = agency.tenant_id
    agency.tenant_id = None
    await db.flush()
    # Une seule suppression de la boutique : PostgreSQL emporte tout (comptes, conversations, biens…) dans la même
    # instruction, même ce qui pointe vers un compte (conversation confiée, campagne). Vérifié sur PostgreSQL 16.
    await db.execute(delete(Tenant).where(Tenant.id == tenant_id))
    await db.execute(delete(User).where(User.tenant_id == tenant_id))  # bases sans ON DELETE CASCADE (tests)


async def _drop_traces(db, agency: DirectoryAgency) -> None:
    await db.execute(delete(AgencyQrScan).where(AgencyQrScan.qr_id.in_(
        select(AgencyQrCode.id).where(AgencyQrCode.agency_id == agency.id))))
    for model in (DirectoryRequest, DirectoryReport, DirectoryClaim, AgencyCall, ProspectWaveMember, AgencyQrCode):
        await db.execute(delete(model).where(model.agency_id == agency.id))


def _test_only(agency: DirectoryAgency | None) -> DirectoryAgency:
    if agency is None or not immo100.is_test(agency):
        raise TestError(404, "Agence de test introuvable.")
    return agency


async def reset(db, agency: DirectoryAgency, actor: str) -> None:
    """La fiche redevient « non revendiquée » : on peut refaire tout le parcours."""
    _test_only(agency)
    await _drop_space(db, agency)
    await _drop_traces(db, agency)
    for field in ("verified_at", "public_phone", "public_website", "hours", "description", "logo_url", "photo_url",
                  "call_owner_id", "call_state", "call_next_at", "last_called_at", "opted_out_at", "notice_month",
                  "views_month", "qr_report_month"):
        setattr(agency, field, None)
    agency.call_attempts, agency.views_total, agency.views_month_count = 0, 0, 0
    await log_audit_event(db, actor=actor, action="IMMO100_TEST_RESET", details={"agency": agency.name})
    await db.commit()


async def delete_all(db, actor: str) -> int:
    found = await agencies(db)
    for a in found:
        await _drop_space(db, a)
        await _drop_traces(db, a)
        await db.delete(a)
    await log_audit_event(db, actor=actor, action="IMMO100_TESTS_DELETED", details={"count": len(found)})
    await db.commit()
    return len(found)


async def send_prospect_email(db, agency: DirectoryAgency, now: datetime | None = None) -> str:
    """L'e-mail 1 de la prospection, tout de suite (sans vague ni horaires d'envoi)."""
    from app.services import immo100_campaigns as campaigns

    _test_only(agency)
    now = now or immo100.now_utc()
    subject, body, html = await campaigns.email_parts(db, agency, 1, now)
    try:
        ok = await campaigns.send(agency.contact_email, subject, body, immo100.opt_out_url(agency), html)
    except campaigns.SendError as exc:
        raise TestError(503, "E-mail non envoyé : SMTP indisponible.") from exc
    if not ok:
        raise TestError(503, "E-mail non envoyé : adresse refusée par le serveur d'envoi.")
    return agency.contact_email


# --- Liste de contrôle -------------------------------------------------------------------------------------------

async def _events(db, action: str) -> list[AuditLog]:
    """Dans l'ordre où ils ont été notés (seq en nanosecondes : deux clics dans la même seconde restent ordonnés)."""
    rows = (await db.execute(select(AuditLog).where(AuditLog.action == action))).scalars().all()
    return sorted(rows, key=lambda ev: ((ev.details or {}).get("seq", 0), ev.created_at or datetime.min))


async def checklist(db) -> dict:
    series = await _events(db, SERIES)
    if not series:
        return {"series": 0, "started_at": None, "steps": [{"key": k, "label": l, "detail": d, "done_at": None, "problems": []}
                                                            for k, l, d in STEPS], "done": 0}
    current = len(series)
    done: dict = {}
    for ev in await _events(db, STEP):
        info = ev.details or {}
        if info.get("series") == current:
            done[info.get("step")] = ev.created_at.isoformat() if info.get("done") and ev.created_at else None
    notes: dict = {}
    for ev in await _events(db, PROBLEM):
        info = ev.details or {}
        if info.get("series") == current:
            notes.setdefault(info.get("step"), []).append({"note": info.get("note", ""), "by": ev.actor,
                                                           "at": ev.created_at.isoformat() if ev.created_at else None})
    steps = [{"key": k, "label": l, "detail": d, "done_at": done.get(k), "problems": notes.get(k, [])} for k, l, d in STEPS]
    return {"series": current, "started_at": series[-1].created_at.isoformat() if series[-1].created_at else None,
            "steps": steps, "done": sum(1 for s in steps if s["done_at"])}


async def new_series(db, actor: str) -> dict:
    n = len(await _events(db, SERIES)) + 1
    await log_audit_event(db, actor=actor, action=SERIES, details={"series": n, "seq": time.time_ns()})
    await db.commit()
    return await checklist(db)


async def mark(db, step: str, done: bool, actor: str) -> dict:
    current = len(await _events(db, SERIES))
    if not current:
        raise TestError(409, "Commencez d'abord une série.")
    if step not in STEP_KEYS:
        raise TestError(404, "Étape inconnue.")
    await log_audit_event(db, actor=actor, action=STEP, details={"series": current, "step": step, "done": bool(done),
                                                                 "seq": time.time_ns()})
    await db.commit()
    return await checklist(db)


async def note(db, step: str, text: str, actor: str) -> dict:
    current = len(await _events(db, SERIES))
    clean = " ".join((text or "").split())[:MAX_NOTE]
    if not current:
        raise TestError(409, "Commencez d'abord une série.")
    if step not in STEP_KEYS:
        raise TestError(404, "Étape inconnue.")
    if not clean:
        raise TestError(422, "Décrivez le problème.")
    await log_audit_event(db, actor=actor, action=PROBLEM, details={"series": current, "step": step, "note": clean,
                                                                    "seq": time.time_ns()})
    await db.commit()
    return await checklist(db)
