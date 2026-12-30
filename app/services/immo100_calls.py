"""
Lot 163 (27/12, validé par Thérèse, maquette « Lot O ») — Immo100 · Appels : les agences appelées par une personne de
l'équipe (membre ou commercial indépendant), pour les inviter à revendiquer leur fiche (gratuit).

Règles :
- seulement des agences (professionnels), jamais un particulier, jamais d'appel automatique (règle du 11/08/2026 :
  l'accord préalable vise les consommateurs ; entre professionnels, droit d'opposition) ;
- seulement des numéros VALIDÉS par l'équipe (lus sur le site de l'agence, jamais devinés) ;
- au début de l'appel : qui appelle et d'où vient le numéro ; « Ne plus appeler » = désinscription commune (e-mails
  compris, comme le lien des e-mails) ;
- une agence n'est que dans une file à la fois ; jamais une fiche revendiquée, vérifiée, désinscrite, fermée ou retirée ;
- après un appel, un seul e-mail avec le lien de la fiche, à l'adresse donnée pendant l'appel avec l'accord de la
  personne ; les visites venues de cet e-mail sont comptées à part (o=c), sans pixel ;
- une fiche revendiquée (vérifiée) dans les 30 jours qui suivent un appel ou un e-mail est attribuée à son auteur.
"""
import asyncio
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import func, or_, select

from app.models.immo100 import AgencyCall, DirectoryAgency, ProspectWaveMember
from app.services import immo100

OUTCOMES = {
    "NO_ANSWER": "Pas joint",
    "CALLBACK": "Rappeler",
    "INTERESTED": "Intéressé",
    "BOB": "Intéressée par Bob",   # lot 173 : l'équipe lui écrit (e-mail à IMMO100_NOTIFY_EMAIL) ; reste dans la file
    "NOT_INTERESTED": "Pas intéressé",
    "ALREADY": "Déjà revendiquée",
    "OPT_OUT": "Ne plus appeler",
}
CLOSED = ("NOT_INTERESTED", "ALREADY", "OPT_OUT")   # l'agence sort des files
ATTRIBUTION = timedelta(days=30)
EMAIL_WINDOW = timedelta(days=7)                    # l'e-mail suit l'appel : au plus 7 jours après
NOTE_MAX, LINE_MAX, FIRST_NAME_MAX = 300, 300, 40
QUEUE_PAGE = 50
ADVISED_HOURS = "mardi au jeudi, 9 h 30–12 h et 14 h–17 h 30"


class CallError(Exception):
    """Refus métier, message affiché tel quel."""


def callable_filters():
    """Agences qu'on peut appeler : numéro validé, ni revendiquée, ni vérifiée, ni désinscrite, ni fermée, ni retirée."""
    return (*immo100.visible(), immo100.not_test(), DirectoryAgency.phone_status == "VALIDATED", DirectoryAgency.phone.is_not(None),
            DirectoryAgency.verified_at.is_(None), DirectoryAgency.tenant_id.is_(None), DirectoryAgency.opted_out_at.is_(None),
            or_(DirectoryAgency.call_state.is_(None), DirectoryAgency.call_state.not_in(CLOSED)))


def bob_filters():
    """Lot 173 — agences dont un appel a noté « Intéressée par Bob » (pas désinscrites, encore dans l'annuaire)."""
    return (*immo100.visible(), immo100.not_test(), DirectoryAgency.opted_out_at.is_(None),
            DirectoryAgency.id.in_(select(AgencyCall.agency_id).where(AgencyCall.outcome == "BOB")))


def real_calls():
    """Lot 179 — appels qui comptent : jamais ceux passés aux agences de test."""
    return AgencyCall.agency_id.not_in(select(DirectoryAgency.id).where(DirectoryAgency.siret.like(f"{immo100.TEST_PREFIX}%")))


def end_of_day(now: datetime) -> datetime:
    local = (now or immo100.now_utc()).astimezone(immo100.PARIS)
    return datetime.combine(local.date(), time(23, 59, 59), tzinfo=immo100.PARIS).astimezone(timezone.utc)


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def queue(db, *, owner_id=None, view: str = "mine", filt: str = "all", city: str | None = None,
                now: datetime | None = None, page: int = 1) -> dict:
    """La file : « mine » (les agences confiées au membre), « team » (toutes), « free » (pas encore confiées)."""
    now = now or immo100.now_utc()
    query = select(DirectoryAgency).where(*callable_filters())
    if view == "mine":
        query = query.where(DirectoryAgency.call_owner_id == owner_id)
    elif view == "free":
        query = query.where(DirectoryAgency.call_owner_id.is_(None))
    if city:
        query = query.where(DirectoryAgency.city == city)
    if filt == "today":
        query = query.where(DirectoryAgency.call_next_at.is_not(None), DirectoryAgency.call_next_at <= end_of_day(now))
    elif filt == "new":
        query = query.where(DirectoryAgency.call_state.is_(None))
    elif filt == "bob":  # lot 173 : toutes celles qui ont dit leur intérêt pour Bob, même revendiquées depuis
        query = select(DirectoryAgency).where(*bob_filters())
        if view == "mine":
            query = query.where(DirectoryAgency.call_owner_id == owner_id)
        elif view == "free":
            query = query.where(DirectoryAgency.call_owner_id.is_(None))
        if city:
            query = query.where(DirectoryAgency.city == city)
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    page = max(1, page)
    rows = (await db.execute(query.order_by(DirectoryAgency.call_next_at.is_(None), DirectoryAgency.call_next_at,
                                            DirectoryAgency.zone, DirectoryAgency.name)
                             .offset((page - 1) * QUEUE_PAGE).limit(QUEUE_PAGE))).scalars().all()
    return {"total": total, "page": page, "pages": max(1, -(-total // QUEUE_PAGE)), "rows": rows}


async def context_of(db, agency: DirectoryAgency) -> str:
    """Ce qui s'est passé avant l'appel (vague, visite, lettre) — sans donnée personnelle."""
    member = (await db.execute(select(ProspectWaveMember).where(ProspectWaveMember.agency_id == agency.id))).scalar_one_or_none()
    if member is None:
        return ""
    if member.first_visit_at:
        origin = "lettre" if member.visits_letter else "e-mail 3" if member.visits_3 else "e-mail 2" if member.visits_2 else "e-mail 1"
        return f"A visité sa page ({origin})"
    if member.letter_at:
        return "Lettre envoyée"
    if member.step:
        return f"E-mail {member.step} envoyé"
    return "Dans une vague"


# Lot 176 — chiffres réels montrés pendant l'appel ; chacun n'apparaît qu'à partir d'un seuil (annuaire jeune : rien de
# décevant). Jamais « la première » ni « aucune » : on parle de la fiche qui existe déjà.
MIN_VIEWS, MIN_MISSED, MIN_VERIFIED = 10, 1, 3


async def facts(db, agency: DirectoryAgency, now: datetime | None = None) -> dict:
    from app.services.immo100_sirene import all_zones

    now = now or immo100.now_utc()
    zone = all_zones().get(agency.zone or "")
    place = zone["label"] if zone else immo100.city_label(agency.city)
    where = (DirectoryAgency.zone == agency.zone) if agency.zone else (DirectoryAgency.city == agency.city)
    total = (await db.execute(select(func.count()).select_from(DirectoryAgency).where(
        *immo100.visible(), immo100.not_test(), where))).scalar_one()
    verified = (await db.execute(select(func.count()).select_from(DirectoryAgency).where(
        *immo100.visible(), immo100.not_test(), where, DirectoryAgency.verified_at.is_not(None)))).scalar_one()
    views = agency.views_month_count if agency.views_month == immo100.month_of(now) else 0
    missed = (await immo100.requests_this_month(db, agency, now))["missed"]
    cards = [{"value": total, "label": f"agences recensées · {place}"}]
    if verified >= MIN_VERIFIED:
        cards.append({"value": verified, "label": f"agences déjà vérifiées · {place}"})
    if views >= MIN_VIEWS:
        cards.append({"value": views, "label": "vues de sa fiche ce mois-ci"})
    if missed >= MIN_MISSED:
        cards.append({"value": missed, "label": "demandes non transmises ce mois-ci (fiche non revendiquée)"})
    return {"place": place, "city": immo100.city_label(agency.city), "cards": cards, "proof": verified >= MIN_VERIFIED}


async def assign(db, agencies: list[DirectoryAgency], owner_id) -> int:
    """Confie des agences à un membre ; une agence déjà confiée à quelqu'un d'autre n'est pas reprise."""
    done = 0
    for agency in agencies:
        if agency.call_owner_id in (None, owner_id):
            agency.call_owner_id = owner_id
            done += 1
    await db.commit()
    return done


async def pick(db, *, city: str, zones: list[str] | None, count: int) -> list[DirectoryAgency]:
    """Agences libres à confier (par quartier), les petites agences indépendantes d'abord."""
    from app.services.immo100_campaigns import segment_of

    query = select(DirectoryAgency).where(*callable_filters(), DirectoryAgency.call_owner_id.is_(None),
                                          DirectoryAgency.city == city)
    if zones:
        query = query.where(DirectoryAgency.zone.in_(zones))
    rows = (await db.execute(query.order_by(DirectoryAgency.zone, DirectoryAgency.name))).scalars().all()
    rows.sort(key=lambda a: segment_of(a) != "SMALL")
    return rows[:max(0, min(count, 200))]


async def record(db, agency: DirectoryAgency, *, user_id, user_name: str, outcome: str, note: str = "",
                 callback_at: datetime | None = None, now: datetime | None = None) -> AgencyCall:
    now = now or immo100.now_utc()
    if outcome not in OUTCOMES:
        raise CallError("Issue d'appel inconnue.")
    if agency.opted_out_at is not None:
        raise CallError("Cette agence ne souhaite plus être contactée.")
    if agency.call_owner_id not in (None, user_id):
        raise CallError("Cette agence est dans la file d'un autre membre.")
    callback_at = aware(callback_at)
    if outcome == "CALLBACK" and (callback_at is None or callback_at <= now):
        raise CallError("Choisissez la date et l'heure du rappel.")
    call = AgencyCall(agency_id=agency.id, user_id=user_id, user_name=user_name[:120], called_at=now, outcome=outcome,
                      note=(note or "").strip()[:NOTE_MAX] or None, callback_at=callback_at if outcome == "CALLBACK" else None)
    db.add(call)
    agency.call_owner_id = agency.call_owner_id or user_id
    agency.call_state, agency.last_called_at = outcome, now
    agency.call_attempts = (agency.call_attempts or 0) + 1
    agency.call_next_at = call.callback_at
    if outcome == "OPT_OUT":  # même effet que le lien de désinscription des e-mails
        agency.opted_out_at = now
    member = (await db.execute(select(ProspectWaveMember).where(ProspectWaveMember.agency_id == agency.id))).scalar_one_or_none()
    if member is not None and member.call_done_at is None:
        member.call_done_at, member.call_done_by = now, user_name[:120]
    await db.commit()
    if outcome == "BOB":
        await _tell_team_bob(agency, user_name, call.note)
    return call


async def _tell_team_bob(agency: DirectoryAgency, user_name: str, note: str | None) -> None:
    """Lot 173 — « Si Bob vous intéresse, je le note et l'équipe vous écrit » : l'équipe est prévenue tout de suite."""
    from app.core.config import get_settings
    from app.services.email_service import send_email

    to = get_settings().immo100_notify_email
    if not to:
        return
    place = immo100.city_label(agency.city) if agency.city else ""
    body = (f"{user_name} a noté qu'une agence est intéressée par Bob pendant un appel.\n\n"
            f"Agence : {agency.name}{' · ' + place if place else ''} (SIREN {agency.siren})\n"
            + (f"Note de l'appel : {note}\n" if note else "")
            + "\nÀ faire : lui écrire au sujet de Bob. La liste est dans le Super Admin, Immo100 · Appels, "
              "filtre « Intéressées par Bob ».")
    try:
        await asyncio.to_thread(send_email, to, f"Immo100 · intéressée par Bob : {agency.name}", body)
    except Exception:  # noqa: BLE001 — l'appel est noté ; l'e-mail à l'équipe ne doit pas le faire échouer
        pass


async def history(db, agency: DirectoryAgency) -> list[AgencyCall]:
    return (await db.execute(select(AgencyCall).where(AgencyCall.agency_id == agency.id)
                             .order_by(AgencyCall.called_at.desc()).limit(20))).scalars().all()


async def last_call(db, agency: DirectoryAgency, user_id) -> AgencyCall | None:
    return (await db.execute(select(AgencyCall).where(AgencyCall.agency_id == agency.id, AgencyCall.user_id == user_id)
                             .order_by(AgencyCall.called_at.desc()).limit(1))).scalar_one_or_none()


def email_link(agency: DirectoryAgency) -> str:
    return f"{immo100.pitch_url(agency)}&o=c"


def email_parts(agency: DirectoryAgency, *, first_name: str, line: str, sender: str, called_at: datetime) -> tuple[str, str, str]:
    """(sujet, texte, HTML) de l'e-mail après l'appel."""
    from app.core.config import get_settings
    from app.services import immo100_campaigns, immo100_mail

    phone = immo100.phone_label(immo100.clean_phone(get_settings().immo100_call_phone)) or ""
    subject = f"Votre fiche {agency.name} sur Immo100"
    address = ", ".join(x for x in (agency.address, f"{agency.postal_code or ''} {agency.commune or ''}".strip()) if x)
    hello = f"Bonjour {first_name}," if first_name else "Bonjour,"
    intro = line or "Merci pour notre échange. Comme promis, voici le lien pour vérifier votre fiche."
    day = called_at.astimezone(immo100.PARIS).strftime("%d/%m/%Y")
    url = email_link(agency)
    body = (f"{hello}\n\n{intro}\n\nVotre fiche est déjà en ligne sur Immo100, l'annuaire des agences immobilières.\n\n"
            f"{immo100_mail.steps_text()}\n\nVoir et revendiquer ma fiche : {url}\n\nUne question ? Répondez simplement "
            f"à ce message.\n\n{sender}\nÉquipe Immo100{' · ' + phone if phone else ''}\n\n—\nVous recevez ce message à la "
            f"suite de notre appel du {day}, à l'adresse que vous nous avez donnée.\nNe plus recevoir de message d'Immo100 : "
            f"{immo100.opt_out_url(agency)}\nConfidentialité : {immo100_campaigns.privacy_url()}\nÉditeur : {immo100.legal_url()}.")
    html = immo100_mail.after_call(agency=agency, subject=subject, url=url, address=address, hello=hello, intro=intro,
                                   sender=sender, phone=phone, day=day, opt_out=immo100.opt_out_url(agency),
                                   privacy=immo100_campaigns.privacy_url())
    return subject, body, html


def _smtp_send(to: str, subject: str, body: str, html: str, unsubscribe: str, reply_to: str) -> bool:
    from app.services.immo100_campaigns import _smtp_send as campaign_send

    return campaign_send(to, subject, body, unsubscribe, html, reply_to=reply_to)


async def send(to: str, subject: str, body: str, html: str, unsubscribe: str, reply_to: str) -> bool:
    return await asyncio.to_thread(_smtp_send, to, subject, body, html, unsubscribe, reply_to)


async def send_email(db, agency: DirectoryAgency, *, user_id, user_name: str, user_email: str, email: str,
                     consent: bool, first_name: str = "", line: str = "", now: datetime | None = None,
                     sender=None) -> AgencyCall:
    """Un seul e-mail par appel, au plus 7 jours après, à l'adresse donnée pendant l'appel avec l'accord de la personne."""
    from app.core.config import get_settings

    now = now or immo100.now_utc()
    if agency.opted_out_at is not None:
        raise CallError("Cette agence ne souhaite plus être contactée.")
    if not consent:
        raise CallError("Cochez : adresse donnée pendant l'appel, avec l'accord de la personne.")
    address = immo100.clean_email(email)
    if not address:
        raise CallError("Adresse e-mail invalide.")
    call = await last_call(db, agency, user_id)
    if call is None or call.outcome in ("NO_ANSWER", "OPT_OUT"):
        raise CallError("Notez d'abord l'appel où la personne vous a donné son adresse.")
    if call.email_sent_at is not None:
        raise CallError("Un e-mail a déjà été envoyé après cet appel.")
    if aware(call.called_at) < now - EMAIL_WINDOW:
        raise CallError("L'appel date de plus de 7 jours : rappelez l'agence avant de lui écrire.")
    first = " ".join((first_name or "").split())[:FIRST_NAME_MAX]
    subject, body, html = email_parts(agency, first_name=first, line=" ".join((line or "").split())[:LINE_MAX],
                                      sender=user_name, called_at=aware(call.called_at))
    reply_to = ", ".join(x for x in (user_email, get_settings().immo100_notify_email) if x)
    ok = await (sender or send)(address, subject, body, html, immo100.opt_out_url(agency), reply_to)
    if not ok:
        raise CallError("Le serveur du destinataire refuse cette adresse.")
    call.email_to, call.email_sent_at = address, now
    if agency.contact_status != "VALIDATED" or not agency.contact_email:  # donnée par l'agence elle-même
        agency.contact_email, agency.contact_status, agency.contact_kind = address, "VALIDATED", None
        agency.contact_note = f"Donnée pendant un appel le {now.astimezone(immo100.PARIS).strftime('%d/%m/%Y')}"
        agency.contact_source_url, agency.contact_decided_by, agency.contact_decided_at = None, user_name[:120], now
    await db.commit()
    return call


async def count_visit(db, agency: DirectoryAgency, user_agent: str | None, now: datetime | None = None) -> bool:
    """Page ouverte depuis l'e-mail après un appel (o=c) : on note la première visite sur cet appel. Robots exclus."""
    if not user_agent or immo100.BOT_RE.search(user_agent):
        return False
    call = (await db.execute(select(AgencyCall).where(AgencyCall.agency_id == agency.id, AgencyCall.email_sent_at.is_not(None))
                             .order_by(AgencyCall.email_sent_at.desc()).limit(1))).scalar_one_or_none()
    if call is None or call.email_visit_at is not None:
        return False
    call.email_visit_at = now or immo100.now_utc()
    await db.commit()
    return True


async def attributed(db, now: datetime | None = None, days: int = 30) -> dict:
    """{user_id: nombre} des fiches vérifiées depuis `days` jours, attribuées au dernier appel ou e-mail des 30 jours avant."""
    now = now or immo100.now_utc()
    out: dict = {}
    for user, _verified_at in await attributions(db, now - timedelta(days=days), now):
        out[user] = out.get(user, 0) + 1
    return out


async def attributions(db, start: datetime, end: datetime) -> list[tuple]:
    """Lot 177 — [(user_id, verified_at)] des fiches vérifiées entre `start` et `end`, chacune attribuée à un seul
    membre : l'auteur du dernier appel ou e-mail des 30 jours avant la vérification (« Ne plus appeler » exclu)."""
    verified = (await db.execute(select(DirectoryAgency.id, DirectoryAgency.verified_at).where(
        DirectoryAgency.verified_at.is_not(None), DirectoryAgency.verified_at >= start,
        DirectoryAgency.verified_at <= end, immo100.not_test()))).all()
    out: list[tuple] = []
    for agency_id, verified_at in verified:
        verified_at = aware(verified_at)
        calls = (await db.execute(select(AgencyCall).where(AgencyCall.agency_id == agency_id,
                                                           AgencyCall.outcome != "OPT_OUT"))).scalars().all()
        touches = [(max(aware(c.called_at), aware(c.email_sent_at) or aware(c.called_at)), c.user_id) for c in calls]
        touches = [(t, u) for t, u in touches if verified_at - ATTRIBUTION <= t <= verified_at and u is not None]
        if touches:
            out.append((max(touches, key=lambda x: x[0])[1], verified_at))
    return out


async def stats(db, *, user_id=None, now: datetime | None = None) -> dict:
    """Les 4 chiffres du haut : rappels du jour, appels de la semaine, intéressées, fiches revendiquées après un appel."""
    now = now or immo100.now_utc()
    mine = (DirectoryAgency.call_owner_id == user_id,) if user_id else ()
    today = (await db.execute(select(func.count()).select_from(DirectoryAgency).where(
        *callable_filters(), *mine, or_(DirectoryAgency.call_state.is_(None), DirectoryAgency.call_next_at <= end_of_day(now))))).scalar_one()
    week = (await db.execute(select(func.count()).select_from(AgencyCall).where(
        AgencyCall.called_at >= now - timedelta(days=7), real_calls(), *((AgencyCall.user_id == user_id,) if user_id else ())))).scalar_one()
    interested = (await db.execute(select(func.count()).select_from(DirectoryAgency).where(
        *immo100.visible(), immo100.not_test(), DirectoryAgency.call_state == "INTERESTED", DirectoryAgency.verified_at.is_(None), *mine))).scalar_one()
    bob = (await db.execute(select(func.count()).select_from(DirectoryAgency).where(*bob_filters(), *mine))).scalar_one()
    by_user = await attributed(db, now)
    claimed = by_user.get(user_id, 0) if user_id else sum(by_user.values())
    return {"today": today, "week": week, "interested": interested, "claimed": claimed, "bob": bob}
