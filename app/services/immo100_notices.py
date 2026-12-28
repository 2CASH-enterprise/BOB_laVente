"""
Lot 169 (28/12, audit juridique du 27/12) — Immo100 et le règlement européen sur les services numériques (DSA).

Immo100 héberge des contenus fournis par les agences (fiches revendiquées, biens). AgenC'AI est une micro-entreprise :
pas de rapport de transparence, mais :
- article 16 : un formulaire de signalement des contenus illicites (page visée, explication, nom, e-mail, déclaration
  de bonne foi), un accusé de réception, puis la décision et les recours envoyés à l'auteur du signalement ;
- article 17 : une décision motivée envoyée à l'agence dont le contenu est retiré ou corrigé (ce qui est visé, motif,
  fondement, décision prise par une personne, recours) ;
- articles 11 et 12 : un point de contact (mentions légales) ; article 14 : les règles de modération (CGU).

Les décisions sont prises par une personne de l'équipe, jamais par un outil automatique.
"""
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.core.config import get_settings
from app.models.immo100 import DirectoryAgency, DirectoryReport
from app.services import immo100

KIND = "ILLEGAL"
LABEL = "Signaler un contenu illicite"
DECISIONS = {"REMOVED": "Contenu retiré", "CORRECTED": "Fiche corrigée", "NONE": "Aucune suite"}
ACTING = ("REMOVED", "CORRECTED")  # décisions qui restreignent le contenu d'une agence (article 17)
REF_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_AGENCY_PATH = re.compile(r"/agence/([a-z0-9-]{1,140})/?$")
RECOURSE_NOTIFIER = ("Si vous n'êtes pas d'accord avec cette décision, répondez à cet e-mail en expliquant pourquoi : "
                     "une autre personne de l'équipe la réexaminera. Vous pouvez aussi saisir le juge compétent.")
RECOURSE_AGENCY = ("Vous pouvez contester cette décision en répondant à cet e-mail : nous la réexaminerons. "
                   "Vous pouvez aussi saisir le juge compétent.")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def new_reference() -> str:
    return "S-" + "".join(secrets.choice(REF_ALPHABET) for _ in range(6))


def clean_page(url: str | None) -> str | None:
    """Adresse d'une page d'Immo100 (domaine propre ou agenc-ai.com/immo100/), sinon None."""
    url = (url or "").strip()[:300]
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    root = urlparse(immo100.url())
    if parsed.netloc.lower().split(":")[0] != (root.hostname or "").lower():
        return None
    if root.path.rstrip("/") and not parsed.path.startswith(root.path.rstrip("/") + "/"):
        return None
    return url


async def agency_of_page(db, url: str | None) -> DirectoryAgency | None:
    """La fiche visée par l'adresse (…/agence/<slug>/), ou None."""
    match = _AGENCY_PATH.search(urlparse(url or "").path)
    return await immo100.by_slug(db, match.group(1)) if match else None


def ack_email(report: DirectoryReport) -> tuple[str, str]:
    hello = f"Bonjour {report.name}," if report.name else "Bonjour,"
    subject = f"Immo100 — signalement reçu (réf. {report.reference})"
    body = (f"{hello}\n\nNous avons bien reçu votre signalement concernant la page {report.page_url or immo100.url()}. "
            "L'équipe Immo100 l'examine et vous informera de sa décision par e-mail.\n\n"
            f"Référence à rappeler : {report.reference}.\n\nL'équipe Immo100")
    return subject, body


def decision_email_notifier(report: DirectoryReport) -> tuple[str, str]:
    hello = f"Bonjour {report.name}," if report.name else "Bonjour,"
    subject = f"Immo100 — décision sur votre signalement (réf. {report.reference})"
    what = {"REMOVED": "nous avons retiré le contenu signalé",
            "CORRECTED": "nous avons corrigé la fiche concernée",
            "NONE": "nous n'avons pas retiré le contenu signalé"}[report.decision]
    body = (f"{hello}\n\nAprès examen de votre signalement concernant la page {report.page_url or immo100.url()}, {what}.\n\n"
            f"Motif : {report.decision_reason}\n"
            + (f"Fondement : {report.decision_basis}\n" if report.decision_basis else "")
            + "Cette décision a été prise par une personne de l'équipe Immo100, sans outil automatique.\n\n"
            f"{RECOURSE_NOTIFIER}\n\nL'équipe Immo100")
    return subject, body


def decision_email_agency(report: DirectoryReport, agency: DirectoryAgency) -> tuple[str, str]:
    subject = "Immo100 — décision sur un contenu de votre fiche"
    verb = "retiré" if report.decision == "REMOVED" else "corrigé"
    body = (f"Bonjour,\n\nSuite à un signalement, nous avons {verb} le contenu suivant de la fiche Immo100 de "
            f"{agency.name} : {report.decision_target}.\n\n"
            f"Page : {report.page_url or immo100.agency_url(agency)}\n"
            f"Motif : {report.decision_reason}\n"
            f"Fondement : {report.decision_basis}\n"
            "Cette décision a été prise par une personne de l'équipe Immo100, sans outil automatique.\n\n"
            f"{RECOURSE_AGENCY}\n\nL'équipe Immo100")
    return subject, body


async def _mail(to: str, subject: str, body: str) -> bool:
    from app.services import email_layout

    return await immo100._send(to=to, subject=subject, body=body, from_name="Immo100",
                               reply_to=get_settings().immo100_notify_email,
                               html=email_layout.render_html(subject, body, "Immo100", True))


async def submit(db, *, page_url: str, agency: DirectoryAgency | None, explanation: str, name: str, email: str,
                 now: datetime | None = None) -> DirectoryReport:
    now = now or now_utc()
    report = DirectoryReport(agency_id=agency.id if agency else None, kind=KIND, email=email, message=explanation,
                             name=name, page_url=page_url, good_faith_at=now, reference=new_reference())
    db.add(report)
    await db.commit()
    where = f"fiche de {agency.name} (SIRET {agency.siret})" if agency else "page hors fiche"
    await immo100._send(to=get_settings().immo100_notify_email, reply_to=email,
                        subject=f"[Immo100] Contenu illicite signalé — {report.reference}",
                        body=(f"Signalement de contenu illicite {report.reference} — {where}.\n\nPage : {page_url}\n"
                              f"Nom : {name}\nE-mail : {email}\nExplication : {explanation}\n\n"
                              "À décider dans le Super Admin, rubrique Immo100 · Annuaire (décision motivée)."))
    await _mail(email, *ack_email(report))  # article 16, paragraphe 4 : accusé de réception
    return report


async def decide(db, report: DirectoryReport, *, decision: str, reason: str, basis: str | None, target: str | None,
                 who: str, now: datetime | None = None) -> dict:
    """Enregistre la décision et prévient l'auteur du signalement, puis l'agence si son contenu est restreint."""
    if report.kind != KIND:
        raise ValueError("Ce n'est pas un signalement de contenu illicite.")
    if report.decision is not None:
        raise ValueError("La décision est déjà prise.")
    if decision not in DECISIONS:
        raise ValueError("Choisissez la décision.")
    reason, basis, target = (reason or "").strip(), (basis or "").strip() or None, (target or "").strip() or None
    if len(reason) < 10:
        raise ValueError("Écrivez le motif de la décision (10 caractères au moins).")
    if decision in ACTING and (not basis or not target):
        raise ValueError("Indiquez ce qui a été retiré ou corrigé, et le fondement (loi ou article des CGU).")
    now = now or now_utc()
    report.decision, report.decision_reason, report.decision_basis = decision, reason[:2000], (basis or "")[:300] or None
    report.decision_target = target[:2000] if target else None
    report.handled_at, report.handled_by = now, who
    agency = await db.get(DirectoryAgency, report.agency_id) if report.agency_id else None
    tell_agency = decision in ACTING and agency is not None and immo100.verified(agency) and bool(agency.contact_email)
    if tell_agency:
        report.agency_notified_at = now
    await db.commit()
    await _mail(report.email, *decision_email_notifier(report))
    if tell_agency:
        await _mail(agency.contact_email, *decision_email_agency(report, agency))
    return {"decision": decision, "agency_notified": tell_agency}
