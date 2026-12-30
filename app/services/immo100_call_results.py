"""
Lot 177 (29/12, validé par Thérèse, maquette « Lot X ») — résultats d'appels de chaque commercial d'Immo100, pour
la Propriétaire et le chef des ventes (droit immo100.results). Les commerciaux ne voient que leurs propres chiffres
(les 4 chiffres de leur file) et sont prévenus que les leurs sont visibles (phrase dans la file ; charte des indépendants).

Compté, jour par jour (heure de Paris) :
- appels : chaque issue enregistrée (les appels d'entraînement ne sont jamais enregistrés) ;
- joints : tous les appels sauf « Pas joint » ;
- intéressés, « Intéressée par Bob », « Ne plus appeler » : issues de ces appels ;
- e-mails : e-mails envoyés après un appel, le jour de l'envoi ; liens ouverts : le jour de la première visite ;
- fiches revendiquées : le jour de la vérification, attribuées comme sur la page Équipe (dernier appel ou e-mail des
  30 jours avant ; une fiche pour un seul membre).
Rien n'est stocké en plus : tout est relu dans le journal des appels.
"""
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import or_, select

from app.models.immo100 import AgencyCall, DirectoryAgency
from app.models.superadmin_user import SuperAdminUser
from app.services import immo100, immo100_calls as calls, sa_roles
from app.services.immo100_sirene import all_zones

PERIODS = {"today": (1, "Aujourd'hui"), "7d": (7, "7 jours"), "30d": (30, "30 jours")}
KEYS = ("calls", "reached", "interested", "bob", "emails", "opened", "claimed", "opt_out")
LAST_CALLS = 12


def window(period: str, now: datetime | None = None) -> tuple[datetime, datetime, list[date]]:
    """Début (minuit à Paris), fin (maintenant) et jours de la période, le plus ancien d'abord."""
    days = PERIODS[period][0]
    now = now or immo100.now_utc()
    today = now.astimezone(immo100.PARIS).date()
    first = today - timedelta(days=days - 1)
    start = datetime.combine(first, time(0, 0), tzinfo=immo100.PARIS).astimezone(timezone.utc)
    return start, now, [first + timedelta(days=i) for i in range(days)]


def _day(moment: datetime | None) -> date | None:
    moment = calls.aware(moment)
    return moment.astimezone(immo100.PARIS).date() if moment else None


def _empty() -> dict:
    return {k: 0 for k in KEYS}


def _rate(row: dict) -> int | None:
    return round(100 * row["reached"] / row["calls"]) if row["calls"] else None


def _inside(moment, start, end) -> bool:
    moment = calls.aware(moment)
    return moment is not None and start <= moment <= end


async def _events(db, start: datetime, end: datetime, user_id=None) -> tuple[list, list]:
    q = select(AgencyCall).where(or_(AgencyCall.called_at.between(start, end), AgencyCall.email_sent_at.between(start, end),
                                     AgencyCall.email_visit_at.between(start, end)))
    q = q.where(calls.real_calls())  # lot 179 : sans les agences de test
    if user_id is not None:
        q = q.where(AgencyCall.user_id == user_id)
    rows = (await db.execute(q)).scalars().all()
    claims = [(u, v) for u, v in await calls.attributions(db, start, end) if user_id is None or u == user_id]
    return rows, claims


def _count(rows: list, claims: list, start: datetime, end: datetime) -> dict:
    """{user_id: {jour: compteurs}}."""
    out: dict = {}

    def add(user, moment, key):
        if user is None:
            return
        out.setdefault(user, {}).setdefault(_day(moment), _empty())[key] += 1

    for c in rows:
        if _inside(c.called_at, start, end):
            add(c.user_id, c.called_at, "calls")
            if c.outcome != "NO_ANSWER":
                add(c.user_id, c.called_at, "reached")
            for outcome, key in (("INTERESTED", "interested"), ("BOB", "bob"), ("OPT_OUT", "opt_out")):
                if c.outcome == outcome:
                    add(c.user_id, c.called_at, key)
        if _inside(c.email_sent_at, start, end):
            add(c.user_id, c.email_sent_at, "emails")
        if _inside(c.email_visit_at, start, end):
            add(c.user_id, c.email_visit_at, "opened")
    for user, verified_at in claims:
        add(user, verified_at, "claimed")
    return out


def _sum(days: dict) -> dict:
    total = _empty()
    for row in days.values():
        for k in KEYS:
            total[k] += row[k]
    return {**total, "rate": _rate(total)}


async def team(db, period: str, now: datetime | None = None) -> dict:
    start, end, days = window(period, now)
    rows, claims = await _events(db, start, end)
    counted = _count(rows, claims, start, end)
    members = (await db.execute(select(SuperAdminUser))).scalars().all()
    out = []
    for u in members:
        caller = u.active and sa_roles.can(u.roles, "immo100.calls", u.scopes, u.independent)
        if not caller and u.id not in counted:
            continue
        out.append({"id": str(u.id), "name": u.full_name or u.email, "independent": bool(u.independent),
                    "active": bool(u.active), **_sum(counted.get(u.id, {}))})
    out.sort(key=lambda r: r["name"].lower())
    total = _empty()
    for r in out:
        for k in KEYS:
            total[k] += r[k]
    return {"period": period, "label": PERIODS[period][1], "first": days[0].isoformat(), "last": days[-1].isoformat(),
            "rows": out, "total": {**total, "rate": _rate(total)}}


async def member(db, user: SuperAdminUser, period: str, now: datetime | None = None) -> dict:
    start, end, days = window(period, now)
    rows, claims = await _events(db, start, end)
    counted = _count(rows, claims, start, end)
    mine = counted.get(user.id, {})
    everyone = _empty()
    for per_user in counted.values():
        for row in per_user.values():
            for k in KEYS:
                everyone[k] += row[k]
    recent = sorted((c for c in rows if c.user_id == user.id and _inside(c.called_at, start, end)),
                    key=lambda c: calls.aware(c.called_at), reverse=True)[:LAST_CALLS]
    agencies = {a.id: a for a in (await db.execute(select(DirectoryAgency).where(
        DirectoryAgency.id.in_([c.agency_id for c in recent])))).scalars()} if recent else {}

    def place(a):
        if a is None:
            return ""
        return all_zones().get(a.zone or "", {}).get("label") or immo100.city_label(a.city)

    return {"period": period, "label": PERIODS[period][1], "first": days[0].isoformat(), "last": days[-1].isoformat(),
            "id": str(user.id), "name": user.full_name or user.email, "independent": bool(user.independent),
            "total": _sum(mine), "team_rate": _rate(everyone),
            "days": [{"day": d.isoformat(), **mine.get(d, _empty())} for d in days],
            "last_calls": [{"at": calls.aware(c.called_at).isoformat(),
                            "agency": agencies[c.agency_id].name if c.agency_id in agencies else "Agence retirée",
                            "place": place(agencies.get(c.agency_id)), "outcome": calls.OUTCOMES.get(c.outcome, c.outcome),
                            "note": c.note or ""} for c in recent]}
