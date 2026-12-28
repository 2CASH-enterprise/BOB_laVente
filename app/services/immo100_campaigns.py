"""
Lot 156 — campagnes Immo100 : inviter les agences à revendiquer leur fiche (gratuit), quartier par quartier.

Règles (décisions de Thérèse du 24 et du 25/12) :
- une seule chose demandée : revendiquer la fiche ; aucun prix, aucun chiffre inventé, jamais « agent commercial » ;
- petites agences indépendantes d'abord (0 à 9 salariés ou effectif non publié, hors réseaux) ;
- e-mail seulement aux adresses VALIDÉES dans le Super Admin (publiées par l'agence, jamais devinées) ; courrier pour
  les autres ; jamais de WhatsApp ni de SMS ;
- séquence : e-mail 1 (jour 0), e-mail 2 (jour 7), e-mail 3 (jour 21), puis lettre (jour 30) aux agences sans réaction ;
  liste « à appeler » (agences qui ont visité leur page sans revendiquer), appel fait par une personne de l'équipe ;
- arrêt : fiche revendiquée ou vérifiée, désinscription, fiche fermée ou retirée, réponse reçue (notée à la main) ;
  après la séquence, plus aucun e-mail à froid ; une agence n'est jamais dans deux vagues ;
- envoi du mardi au jeudi, de 9 h à 11 h (heure de Paris), jamais un jour férié, dans le plafond du jour de la vague ;
- aucun pixel de suivi : on compte les visites de la page personnalisée, par origine (e-mail 1, 2, 3, lettre).
"""
import asyncio
import logging
import smtplib
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.immo100 import DirectoryAgency, DirectoryClaim, ProspectWave, ProspectWaveMember
from app.services import immo100
from app.services.immo100_sirene import CITIES, SMALL_BANDS, all_zones

logger = logging.getLogger(__name__)

PARIS = immo100.PARIS
SEGMENTS = {"SMALL": "Petites agences indépendantes", "NETWORK": "Agences de réseau", "LARGE": "Agences de 10 salariés et plus"}
SEND_DAYS = (1, 2, 3)                 # mardi, mercredi, jeudi
SEND_FROM, SEND_UNTIL = time(9, 0), time(11, 0)
PER_TICK = 5                          # tâche toutes les 5 minutes : 24 passages par matinée, 120 e-mails au plus
GAPS = {1: timedelta(days=7), 2: timedelta(days=14)}  # e-mail 2 à J+7, e-mail 3 à J+21
LETTER_AFTER = timedelta(days=9)      # lettre à J+30 (9 jours après l'e-mail 3)
CAPS = (10, 20, 30, 60, 100)
ORIGINS = {"e1": "visits_1", "e2": "visits_2", "e3": "visits_3", "l": "visits_letter"}
STOP_LABELS = {"CLAIMED": "Revendication commencée", "VERIFIED": "Fiche vérifiée", "OPTOUT": "Désinscrite",
               "CLOSED": "Fiche fermée ou retirée", "REPLIED": "A répondu", "REMOVED": "Retirée de la vague"}


# --- Taille et réseau ----------------------------------------------------------------------------------------------

def _band_small(band: str | None) -> bool:
    return (band or None) in SMALL_BANDS


def segment_of(agency: DirectoryAgency) -> str:
    """NETWORK (réseau reconnu ou noté), LARGE (10 salariés et plus, établissement ou entreprise), sinon SMALL."""
    if agency.network:
        return "NETWORK"
    if not _band_small(agency.staff_band) or not _band_small(agency.company_staff_band):
        return "LARGE"
    return "SMALL"


# --- Calendrier d'envoi --------------------------------------------------------------------------------------------

def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    day = ((h + l_ - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def holidays(year: int) -> set[date]:
    """Jours fériés en France métropolitaine."""
    easter = _easter(year)
    fixed = {(1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25)}
    return {date(year, m, d) for m, d in fixed} | {easter + timedelta(days=1), easter + timedelta(days=39),
                                                  easter + timedelta(days=50)}


def aware(moment: datetime | None) -> datetime | None:
    """Les dates sont gardées en UTC ; une date lue sans fuseau (SQLite des essais) est en UTC."""
    if moment is None:
        return None
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def can_send(now: datetime) -> bool:
    local = now.astimezone(PARIS)
    return (local.weekday() in SEND_DAYS and SEND_FROM <= local.time() < SEND_UNTIL
            and local.date() not in holidays(local.year))


def _day_start(now: datetime) -> datetime:
    local = now.astimezone(PARIS)
    return datetime.combine(local.date(), time(0, 0), tzinfo=PARIS).astimezone(timezone.utc)


# --- Qui peut entrer dans une vague --------------------------------------------------------------------------------

def _channel(agency: DirectoryAgency) -> str | None:
    """EMAIL (adresse validée), POSTAL (pas d'adresse, ou adresse refusée), None (à valider, ignorée)."""
    if agency.contact_status == "VALIDATED" and agency.contact_email:
        return "EMAIL"
    if agency.contact_status in ("POSTAL", "NO_EMAIL", "REFUSED"):
        return "POSTAL"
    return None


async def _claimed_ids(db, ids: list) -> set:
    if not ids:
        return set()
    rows = await db.execute(select(DirectoryClaim.agency_id).where(DirectoryClaim.agency_id.in_(ids),
                                                                   DirectoryClaim.status != "REFUSED"))
    return {r[0] for r in rows}


async def candidates(db, city: str, zones: list[str], segments: list[str]) -> dict:
    """Les agences d'une vague possible, et pourquoi les autres sont écartées."""
    rows = (await db.execute(select(DirectoryAgency).where(
        DirectoryAgency.city == city, DirectoryAgency.zone.in_(zones or ["-"]), *immo100.visible())
        .order_by(DirectoryAgency.zone, DirectoryAgency.name))).scalars().all()
    taken = {r[0] for r in await db.execute(select(ProspectWaveMember.agency_id).where(
        ProspectWaveMember.agency_id.in_([a.id for a in rows] or [None])))}
    claimed = await _claimed_ids(db, [a.id for a in rows])
    kept, skipped = [], {"verified": 0, "claimed": 0, "opted_out": 0, "pending": 0, "ignored": 0, "in_wave": 0, "segment": 0}
    for a in rows:
        if immo100.is_demo(a):
            continue
        if segment_of(a) not in segments:
            skipped["segment"] += 1
        elif a.verified_at or a.tenant_id:
            skipped["verified"] += 1
        elif a.id in claimed:
            skipped["claimed"] += 1
        elif a.opted_out_at:
            skipped["opted_out"] += 1
        elif a.id in taken:
            skipped["in_wave"] += 1
        elif a.contact_status == "IGNORED":
            skipped["ignored"] += 1
        elif _channel(a) is None:
            skipped["pending"] += 1
        else:
            kept.append((a, _channel(a)))
    return {"agencies": kept, "email": sum(1 for _, c in kept if c == "EMAIL"),
            "postal": sum(1 for _, c in kept if c == "POSTAL"), "skipped": skipped}


def clean_wave(city: str, zones: list, segments: list, start_on, daily_cap) -> tuple[str, list, list, date, int]:
    if city not in CITIES:
        raise ValueError("Ville inconnue.")
    known = {slug for slug, z in all_zones().items() if z["city"] == city}
    zones = [z for z in dict.fromkeys(zones or []) if z in known]
    if not zones:
        raise ValueError("Choisissez au moins un quartier.")
    segments = [s for s in dict.fromkeys(segments or []) if s in SEGMENTS]
    if not segments:
        raise ValueError("Choisissez au moins un type d'agences.")
    try:
        start = start_on if isinstance(start_on, date) else date.fromisoformat(str(start_on))
    except ValueError:
        raise ValueError("Choisissez la date de départ.") from None
    if start < immo100.now_utc().astimezone(PARIS).date():
        raise ValueError("La date de départ est passée.")
    if int(daily_cap or 0) not in CAPS:
        raise ValueError("Plafond quotidien inconnu.")
    return city, zones, segments, start, int(daily_cap)


def wave_name(city: str, zones: list) -> str:
    labels = [all_zones()[z]["label"].replace(CITIES[city]["label"] + " ", "") for z in zones]
    text = ", ".join(labels[:-1]) + (" et " if len(labels) > 1 else "") + labels[-1]
    return f"{CITIES[city]['label']} {text}"[:120]


async def create_wave(db, *, city: str, zones: list, segments: list, start_on, daily_cap, created_by: str) -> ProspectWave:
    city, zones, segments, start, cap = clean_wave(city, zones, segments, start_on, daily_cap)
    found = await candidates(db, city, zones, segments)
    if not found["agencies"]:
        raise ValueError("Aucune agence à inviter dans ces quartiers.")
    wave = ProspectWave(name=wave_name(city, zones), city=city, zones=zones, segments=segments, start_on=start,
                        daily_cap=cap, status="DRAFT", created_by=created_by)
    db.add(wave)
    await db.flush()
    for agency, channel in found["agencies"]:
        db.add(ProspectWaveMember(wave_id=wave.id, agency_id=agency.id, channel=channel))
    await db.commit()
    return wave


async def start_wave(db, wave: ProspectWave, now: datetime | None = None) -> None:
    """Brouillon → en cours : les e-mails 1 partent à partir du jour de départ ; les lettres sont à imprimer tout de suite."""
    now = now or immo100.now_utc()
    first = datetime.combine(wave.start_on, SEND_FROM, tzinfo=PARIS).astimezone(timezone.utc)
    members = (await db.execute(select(ProspectWaveMember).where(ProspectWaveMember.wave_id == wave.id))).scalars().all()
    for m in members:
        if m.channel == "EMAIL" and m.step == 0 and m.next_at is None:
            m.next_at = first
    wave.status, wave.started_at = "RUNNING", wave.started_at or now
    await db.commit()


# --- Arrêts --------------------------------------------------------------------------------------------------------

def _stop(member: ProspectWaveMember, reason: str, now: datetime) -> None:
    member.stop_reason, member.stopped_at, member.next_at = reason, now, None


async def check_stop(db, member: ProspectWaveMember, agency: DirectoryAgency | None, now: datetime) -> bool:
    """Arrête la séquence si l'agence a avancé ou ne veut plus de message. True = arrêtée."""
    if member.stop_reason:
        return True
    reason = None
    if agency is None or agency.closed_at or agency.removed_at:
        reason = "CLOSED"
    elif agency.verified_at or agency.tenant_id:
        reason = "VERIFIED"
    elif agency.opted_out_at:
        reason = "OPTOUT"
    elif agency.id in await _claimed_ids(db, [agency.id]):
        reason = "CLAIMED"
    if reason:
        _stop(member, reason, now)
    return reason is not None


# --- Les e-mails ---------------------------------------------------------------------------------------------------

def link(agency: DirectoryAgency, origin: str) -> str:
    return f"{immo100.pitch_url(agency)}&o={origin}"


def privacy_url() -> str:
    """Lot 157 : la politique de confidentialité propre à Immo100."""
    return immo100.url("confidentialite/")


def _place(agency: DirectoryAgency) -> str:
    return all_zones().get(agency.zone or "", {}).get("label") or immo100.city_label(agency.city)


def _footer(agency: DirectoryAgency) -> str:
    return (f"Vous recevez ce message car votre agence figure dans l'annuaire Immo100 (données publiques Sirene) et que "
            f"l'adresse {agency.contact_email} est publiée sur son site. Pour ne plus recevoir de message d'Immo100 : "
            f"{immo100.opt_out_url(agency)}\nConfidentialité : {privacy_url()}\n"
            + "".join(f"Suivre Immo100 sur {label} : {link}\n" for label, link in immo100.social_links())  # lot 158
            + "Immo100 est édité par AgenC'AI.")


async def _quarter_data(db, agency: DirectoryAgency, now: datetime) -> dict:
    """Faits réels du quartier pour l'e-mail 2 : prix médian DVF (5 ventes au moins), portrait du journal, vues réelles."""
    prices = await immo100.zone_prices(db, agency.postal_code)
    data = {"flat": (prices or {}).get("APPARTEMENT"), "article": None,
            "views": agency.views_month_count if agency.views_month == immo100.month_of(now) else 0}
    try:
        from app.services import immo100_journal, immo100_journal_pages

        article = next((a for a in await immo100_journal.published(db, limit=40) if a.zone and a.zone == agency.zone), None)
        if article is not None:
            data["article"] = (article.title, immo100_journal_pages.article_url(article))
    except Exception:  # noqa: BLE001 — le journal ne bloque jamais un envoi
        pass
    return data


def _facts_lines(data: dict) -> list[str]:
    lines = []
    if flat := data.get("flat"):
        lines.append(f"Prix médian des appartements vendus dans le quartier : {immo100.euros(flat['median_m2'])} le m² "
                     f"({flat['count']} ventes, données publiques DVF ; ce n'est pas une estimation).")
    if data.get("article"):
        lines.append(f"Notre portrait du quartier : {data['article'][1]}")
    if (data.get("views") or 0) > 0:  # jamais un chiffre inventé ni un zéro mis en avant
        lines.append(f"Votre fiche a été consultée {data['views']} fois ce mois-ci.")
    return lines


async def _quarter_facts(db, agency: DirectoryAgency, now: datetime) -> list[str]:
    return _facts_lines(await _quarter_data(db, agency, now))


async def email_for(db, agency: DirectoryAgency, step: int, now: datetime) -> tuple[str, str]:
    """Texte de l'e-mail 1, 2 ou 3 (lignes « Libellé : https://… » = bouton ; « Titre : » puis « - … » = liste)."""
    subject, body, _ = await email_parts(db, agency, step, now)
    return subject, body


async def email_parts(db, agency: DirectoryAgency, step: int, now: datetime) -> tuple[str, str, str]:
    """Lot 162 : le sujet, le texte et la version HTML (immo100_mail) de l'e-mail 1, 2 ou 3."""
    from app.services import immo100_mail

    data = await _quarter_data(db, agency, now) if step == 2 else {}
    address = ", ".join(x for x in [agency.address, " ".join(x for x in [agency.postal_code, agency.commune] if x)] if x)
    sign = "L'équipe Immo100"
    if step == 1:
        subject = f"Votre fiche {agency.name} est en ligne sur Immo100"
        body = (f"Bonjour,\n\nVotre agence a déjà sa fiche sur Immo100, l'annuaire des agences immobilières de "
                f"{immo100.city_label(agency.city)} : {agency.name}, {address} (SIREN {agency.siren}).\n\n"
                f"En la revendiquant, gratuitement :\n"
                f"- vous recevez toutes les demandes des particuliers qui vous contactent depuis Immo100 ;\n"
                f"- vous ajoutez logo, horaires, barème et vos biens ;\n"
                f"- vous voyez combien de personnes consultent votre fiche.\n\n"
                f"Voir ma fiche : {link(agency, 'e1')}\n\n"
                f"Une erreur sur la fiche ? Répondez simplement à ce message.\n\n{sign}")
    elif step == 2:
        subject = f"{_place(agency)} : ce que voient vos futurs clients sur Immo100"
        facts = _facts_lines(data)
        intro = (f"Les particuliers qui cherchent une agence à {_place(agency)} trouvent sur Immo100 les agences du quartier "
                 f"et les informations publiques sur le marché.")
        body = (f"Bonjour,\n\n{intro}" + ("\n\n" + "\n\n".join(facts) if facts else "") +
                f"\n\nSur la page du quartier, les vendeurs calculent l'ordre de grandeur de leur bien, puis demandent une "
                f"estimation à 3 agences au plus. Ces demandes d'estimation ne vont qu'aux agences vérifiées."
                f"\n\nUne fiche vérifiée reçoit toutes les demandes et affiche vos biens. C'est gratuit.\n\n"
                f"Revendiquer ma fiche : {link(agency, 'e2')}\n\n{sign}")
    else:
        subject = "Dernier message au sujet de votre fiche Immo100"
        body = (f"Bonjour,\n\nC'est notre dernier message. Votre fiche reste en ligne ; vérifiée, elle reçoit toutes les "
                f"demandes et affiche vos biens. C'est gratuit et prend quelques minutes.\n\n"
                f"Revendiquer ma fiche : {link(agency, 'e3')}\n\n"
                f"Nous ne vous écrirons plus, sauf si un client vous cherche sur Immo100.\n\n{sign}")
    html = immo100_mail.render(step, agency=agency, subject=subject, url=link(agency, f"e{step}"),
                               city=immo100.city_label(agency.city), place=_place(agency), address=address, data=data,
                               opt_out=immo100.opt_out_url(agency), privacy=privacy_url())
    return subject, f"{body}\n\n—\n{_footer(agency)}", html


class SendError(Exception):
    """SMTP indisponible : on réessaiera au prochain passage (rien n'est noté)."""


def _smtp_send(to: str, subject: str, body: str, unsubscribe: str, html: str | None = None,
               reply_to: str | None = None) -> bool:
    """True = envoyé ; False = adresse refusée par le serveur du destinataire ; SendError = à réessayer."""
    from app.services import brand, email_service

    settings = get_settings()
    if not settings.smtp_host:
        raise SendError("SMTP non configuré")
    msg = email_service.build_message(to, subject, body, reply_to=reply_to or settings.immo100_notify_email, house=brand.IMMO100,
                                      html=html, extra_headers={"List-Unsubscribe": f"<{unsubscribe}>"})
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
            if settings.smtp_use_tls:
                server.starttls()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            server.sendmail(settings.smtp_from_email, [to], msg.as_string())
        return True
    except smtplib.SMTPRecipientsRefused:
        return False
    except Exception as exc:  # noqa: BLE001
        raise SendError(type(exc).__name__) from None


async def send(to: str, subject: str, body: str, unsubscribe: str, html: str | None = None) -> bool:
    return await asyncio.to_thread(_smtp_send, to, subject, body, unsubscribe, html)


# --- Envoi (tâche toutes les 5 minutes) ------------------------------------------------------------------------------

async def sent_today(db, wave: ProspectWave, now: datetime) -> int:
    return (await db.execute(select(func.count()).select_from(ProspectWaveMember).where(
        ProspectWaveMember.wave_id == wave.id, ProspectWaveMember.last_sent_at >= _day_start(now)))).scalar_one()


async def run(db, now: datetime | None = None, sender=None) -> dict:
    now = aware(now or immo100.now_utc())
    sender = sender or send
    done = {"sent": 0, "bounced": 0, "stopped": 0}
    if not can_send(now):
        return done
    today = now.astimezone(PARIS).date()
    waves = (await db.execute(select(ProspectWave).where(ProspectWave.status == "RUNNING",
                                                         ProspectWave.start_on <= today))).scalars().all()
    for wave in waves:
        room = min(PER_TICK, wave.daily_cap - await sent_today(db, wave, now))
        if room <= 0:
            continue
        due = (await db.execute(select(ProspectWaveMember).where(
            ProspectWaveMember.wave_id == wave.id, ProspectWaveMember.channel == "EMAIL",
            ProspectWaveMember.stop_reason.is_(None), ProspectWaveMember.step < 3, ProspectWaveMember.next_at <= now)
            .order_by(ProspectWaveMember.step.desc(), ProspectWaveMember.next_at).limit(room * 3))).scalars().all()
        for member in due:
            if room <= 0:
                break
            agency = await db.get(DirectoryAgency, member.agency_id)
            if await check_stop(db, member, agency, now):
                done["stopped"] += 1
                await db.commit()
                continue
            if not immo100.reachable(agency):  # adresse retirée entre-temps : courrier
                member.channel, member.next_at = "POSTAL", None
                await db.commit()
                continue
            step = member.step + 1
            subject, body, html = await email_parts(db, agency, step, now)
            try:
                ok = await sender(agency.contact_email, subject, body, immo100.opt_out_url(agency), html=html)
            except SendError:
                logger.warning("Immo100 campagnes : envoi interrompu (SMTP)")
                await db.commit()
                return done
            if not ok:  # adresse refusée : plus d'e-mail, la lettre prend le relais
                member.channel, member.bounced, member.next_at = "POSTAL", True, None
                done["bounced"] += 1
            else:
                member.step, member.last_sent_at = step, now
                setattr(member, f"sent_{step}_at", now)
                member.next_at = now + GAPS[step] if step in GAPS else None
                done["sent"] += 1
                room -= 1
            await db.commit()
    return done


# --- Visites, lettres, appels -----------------------------------------------------------------------------------------

async def count_visit(db, agency: DirectoryAgency, origin: str, user_agent: str | None, now: datetime | None = None) -> bool:
    """La page personnalisée ouverte depuis un e-mail (o=e1, e2, e3) ou la lettre (o=l) : robots exclus."""
    field = ORIGINS.get(origin or "")
    if field is None or not user_agent or immo100.BOT_RE.search(user_agent):
        return False
    member = (await db.execute(select(ProspectWaveMember).where(ProspectWaveMember.agency_id == agency.id))).scalar_one_or_none()
    if member is None:
        return False
    setattr(member, field, (getattr(member, field) or 0) + 1)
    member.first_visit_at = member.first_visit_at or aware(now or immo100.now_utc())
    await db.commit()
    return True


def visited(member: ProspectWaveMember) -> bool:
    return member.first_visit_at is not None


def letter_due(member: ProspectWaveMember, now: datetime) -> bool:
    """Courrier dès le départ (sans adresse, ou adresse refusée) ; sinon 9 jours après l'e-mail 3, sans visite."""
    if member.stop_reason or member.letter_at:
        return False
    if member.channel == "POSTAL":
        return True
    return member.step >= 3 and member.sent_3_at is not None and aware(member.sent_3_at) <= aware(now) - LETTER_AFTER \
        and not visited(member)


async def letters_due(db, wave: ProspectWave, now: datetime | None = None) -> list[DirectoryAgency]:
    now = aware(now or immo100.now_utc())
    members = (await db.execute(select(ProspectWaveMember).where(ProspectWaveMember.wave_id == wave.id))).scalars().all()
    out = []
    for m in members:
        if wave.status == "DRAFT" or not letter_due(m, now):
            continue
        agency = await db.get(DirectoryAgency, m.agency_id)
        if await check_stop(db, m, agency, now):
            continue
        out.append(agency)
    await db.commit()
    return sorted(out, key=lambda a: (a.postal_code or "", a.name))


async def mark_letters(db, agencies: list, now: datetime | None = None) -> None:
    now = now or immo100.now_utc()
    ids = [a.id for a in agencies]
    if not ids:
        return
    for m in (await db.execute(select(ProspectWaveMember).where(ProspectWaveMember.agency_id.in_(ids)))).scalars():
        m.letter_at = now
    await db.commit()


# --- Lecture pour le Super Admin -------------------------------------------------------------------------------------

def member_state(m: ProspectWaveMember, now: datetime) -> str:
    if m.stop_reason:
        return STOP_LABELS.get(m.stop_reason, "Arrêtée")
    if m.channel == "POSTAL":
        if m.letter_at:
            return "Lettre envoyée"
        return "Adresse en erreur · lettre à imprimer" if m.bounced else "Lettre à imprimer"
    if m.step == 0:
        return "En attente du premier e-mail"
    if letter_due(m, now):
        return "Lettre à imprimer"
    if m.step >= 3:
        return "Lettre envoyée" if m.letter_at else "Séquence terminée"
    return f"E-mail {m.step} envoyé"


async def wave_view(db, wave: ProspectWave, now: datetime | None = None, with_members: bool = False) -> dict:
    now = now or immo100.now_utc()
    members = (await db.execute(select(ProspectWaveMember).where(ProspectWaveMember.wave_id == wave.id))).scalars().all()
    agencies = {a.id: a for a in (await db.execute(select(DirectoryAgency).where(
        DirectoryAgency.id.in_([m.agency_id for m in members] or [None])))).scalars()}
    claimed = await _claimed_ids(db, list(agencies))
    verified = [m for m in members if (a := agencies.get(m.agency_id)) and (a.verified_at or a.tenant_id)]
    bob = sum(1 for m in verified if agencies[m.agency_id].tenant_id)
    sent = sum(m.step for m in members)
    view = {
        "id": str(wave.id), "name": wave.name, "city": wave.city, "zones": wave.zones,
        "segments": [SEGMENTS[s] for s in wave.segments if s in SEGMENTS], "start_on": wave.start_on.isoformat(),
        "daily_cap": wave.daily_cap, "status": wave.status, "created_by": wave.created_by,
        "next_send": min((aware(m.next_at) for m in members if m.next_at and not m.stop_reason), default=None),
        "counts": {
            "agencies": len(members), "email": sum(1 for m in members if m.channel == "EMAIL" and not m.bounced),
            "postal": sum(1 for m in members if m.channel == "POSTAL"), "sent": sent,
            "bounced": sum(1 for m in members if m.bounced), "opted_out": sum(1 for m in members if m.stop_reason == "OPTOUT"),
            "visited": sum(1 for m in members if visited(m)),
            "visits": {k: sum(getattr(m, f) for m in members) for k, f in ORIGINS.items()},
            "claimed": sum(1 for m in members if m.agency_id in claimed or m.stop_reason in ("CLAIMED", "VERIFIED")),
            "verified": len(verified), "with_space": bob,
            "letters": sum(1 for m in members if wave.status != "DRAFT" and letter_due(m, now)),
            "to_call": sum(1 for m in members if visited(m) and not m.call_done_at and m.agency_id not in claimed
                           and m.stop_reason not in ("CLAIMED", "VERIFIED", "OPTOUT", "CLOSED")),
        },
    }
    view["next_send"] = view["next_send"].isoformat() if view["next_send"] else None
    if with_members:
        rows = []
        for m in members:
            a = agencies.get(m.agency_id)
            if a is None:
                continue
            rows.append({
                "id": str(m.id), "agency_id": str(a.id), "name": a.name, "place": _place(a), "channel": m.channel,
                "bounced": m.bounced, "step": m.step, "state": member_state(m, now), "stop_reason": m.stop_reason,
                "visited": visited(m), "visits": {k: getattr(m, f) for k, f in ORIGINS.items()},
                "claimed": a.id in claimed, "verified": bool(a.verified_at),
                "website": a.website or a.public_website, "url": immo100.agency_url(a),
                "call_done_at": m.call_done_at.isoformat() if m.call_done_at else None, "call_done_by": m.call_done_by,
                "letter_at": m.letter_at.isoformat() if m.letter_at else None,
                "to_call": visited(m) and not m.call_done_at and a.id not in claimed
                and m.stop_reason not in ("CLAIMED", "VERIFIED", "OPTOUT", "CLOSED"),
            })
        view["members"] = sorted(rows, key=lambda r: (r["place"], r["name"]))
    return view
