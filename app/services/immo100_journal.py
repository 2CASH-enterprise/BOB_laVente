"""
Lot 142 (21/12, validé par Thérèse) — « Le journal Immo100 ».

4 articles par mois, publiés le mardi à 8 h (heure de Paris) : semaine 1 prix à Lyon, semaine 2 un guide, semaine 3
prix à Rennes, semaine 4 le portrait d'un quartier. Un brouillon est préparé par l'IA 10 jours avant ; les chiffres
viennent TOUJOURS du calcul sur les ventes publiées par l'État (DVF), jamais de l'IA, et une vérification automatique
signale tout chiffre du texte absent de ce calcul, toute prévision et tout conseil d'investissement. Rien n'est publié
sans validation dans le Super Admin. Pas de mention de l'IA sous les articles (décision du 21/12 : relu et validé par
la rédaction, qui en garde la responsabilité). Chaque article donne 2 publications à Naomy (Instagram, Facebook) :
le jour de la publication, puis 3 jours après.
"""
import json
import logging
import re
import unicodedata
from datetime import date, datetime, time as dtime, timedelta, timezone
from statistics import median

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.immo100 import JournalArticle
from app.models.pige import DvfDepartment, DvfSale
from app.services.immo100 import PARIS
from app.services.immo100_sirene import CITIES, all_zones

logger = logging.getLogger(__name__)

START = date(2027, 1, 1)           # premier mois du journal
DRAFT_DAYS = 10                    # brouillon prêt 10 jours avant la publication
REMIND_DAYS = 3                    # rappel si rien n'est validé 3 jours avant
PUBLISH_HOUR = 8
SECOND_POST_DAYS = 3               # 2e publication Naomy : 3 jours après, à midi
RETRY_AFTER = timedelta(hours=6)
MIN_SALES = 5
MIN_TREND_SALES = 10
KINDS = {"PRIX": "Prix des quartiers", "GUIDE": "Guide", "QUARTIER": "Portrait de quartier", "AGENCES": "Côté agences"}
STATUSES = {"PLANNED": "Sujet prévu", "DRAFT": "Brouillon à relire", "VALIDATED": "Validé", "PUBLISHED": "Publié"}
MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
          "décembre")

GUIDES = [
    ("frais-de-notaire", "Frais de notaire : combien prévoir pour un achat"),
    ("choisir-agence", "Comment choisir une bonne agence immobilière"),  # lot 160
    ("diagnostics-vente", "Vendre un logement : les diagnostics obligatoires"),
    ("dossier-location", "Louer un logement : les pièces qu'un propriétaire peut demander"),
    ("honoraires-agence", "Honoraires d'agence : qui paie quoi, à l'achat et à la location"),
    ("mandat-simple-exclusif", "Mandat simple ou exclusif : comment choisir"),
    ("compromis-promesse", "Compromis ou promesse de vente : les différences"),
    ("dpe-location", "DPE : ce qui change pour les logements loués"),
    ("etat-des-lieux", "État des lieux : comment bien le préparer"),
    ("depot-de-garantie", "Dépôt de garantie : montant et délai de restitution"),
    ("pret-immobilier", "Prêt immobilier : les étapes, de la simulation à l'offre"),
    ("vendre-bien-loue", "Vendre un logement loué : ce qu'il faut savoir"),
    ("taxe-fonciere", "Taxe foncière : qui la paie l'année de la vente"),
]
PORTRAITS = [  # (zone, nom affiché)
    ("lyon-4e", "la Croix-Rousse"), ("rennes-35000", "Rennes centre et ouest"), ("lyon-6e", "Lyon 6e"),
    ("rennes-35700", "Rennes nord-est"), ("lyon-3e", "Lyon 3e"), ("rennes-35200", "Rennes sud"), ("lyon-7e", "Lyon 7e"),
    ("lyon-2e", "Lyon 2e"), ("lyon-5e", "Lyon 5e"), ("lyon-9e", "Lyon 9e"), ("lyon-8e", "Lyon 8e"), ("lyon-1er", "Lyon 1er"),
]
# Lot 160 — rubrique « Côté agences » (décisions de Thérèse du 27/12) : 2 articles par mois, le jeudi des semaines 1 et
# 3, en plus des 4 du mardi ; la question du titre est gardée et l'article invite les agences à réagir sur Facebook.
AGENCY_TOPICS = [
    ("defi-2027", "Agences immobilières : quel est votre principal défi en 2027 ?"),
    ("independantes-reseaux", "Les agences indépendantes peuvent-elles rivaliser avec les grands réseaux ?"),
    ("vitrines", "Les particuliers consultent-ils encore les vitrines des agences immobilières ?"),
    ("erreurs-visibilite", "Les 5 erreurs qui nuisent à la visibilité digitale d'une agence"),
    ("intelligence-artificielle", "Intelligence artificielle : menace ou opportunité pour les agents immobiliers ?"),
    ("mandat-agences", "Mandat simple ou exclusif : lequel privilégiez-vous ?"),
    ("agences-physiques", "Quel avenir pour les agences immobilières physiques ?"),
    ("invisibles-internet", "Pourquoi certaines agences sont-elles invisibles sur Internet ?"),
    ("confiance-vendeurs", "Quels critères inspirent confiance aux vendeurs ?"),
    ("reformes-2027", "Quelles réformes en 2027 pour les agences immobilières ?"),
]
NEEDS_LIST = {"reformes-2027"}   # écrit seulement à partir de la liste donnée par la rédaction (consigne)
AGENCY_WEEKS = (0, 2)            # 1er et 3e jeudis du mois
SUBJECTS = {"GUIDE": GUIDES, "QUARTIER": PORTRAITS, "AGENCES": AGENCY_TOPICS}

SOURCES = {  # seules sources que l'IA peut citer : des sites officiels, liés à leur page d'accueil
    "service-public.fr": "https://www.service-public.fr",
    "anil.org": "https://www.anil.org",
    "notaires.fr": "https://www.notaires.fr",
    "legifrance.gouv.fr": "https://www.legifrance.gouv.fr",
    "economie.gouv.fr": "https://www.economie.gouv.fr",
    "ecologie.gouv.fr": "https://www.ecologie.gouv.fr",
}
FORBIDDEN = [
    (re.compile(r"\b(va|vont|devrai(?:t|ent)|pourrai(?:t|ent))\s+(?:\w+\s+){0,2}(augmenter|baisser|monter|chuter|repartir|"
                r"continuer|remonter|rebondir|progresser|reculer)", re.IGNORECASE), "prévision"),
    (re.compile(r"\binvesti(?:r|ssement|sseurs?|ssez)\b|\brentabilit", re.IGNORECASE), "conseil d'investissement"),
    (re.compile(r"\b(bon|meilleur) moment pour (acheter|vendre)|\bil faut (acheter|vendre)\b", re.IGNORECASE), "conseil d'achat ou de vente"),
    (re.compile(r"https?://|www\.|@\w", re.IGNORECASE), "lien ou adresse dans le texte"),
]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def today_paris(now: datetime | None = None) -> date:
    return (now or now_utc()).astimezone(PARIS).date()


def month_label(d: date) -> str:
    return f"{MONTHS[d.month - 1]} {d.year}"


def date_label(d: date) -> str:
    return f"{d.day}{'er' if d.day == 1 else ''} {MONTHS[d.month - 1]} {d.year}"


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:120]


def fmt_int(n: int | float) -> str:
    return f"{int(round(n)):,}".replace(",", " ")


def fmt_m2(n: int) -> str:
    return f"{fmt_int(n)} €/m²"


def fmt_pct(p: float) -> str:
    sign = "+" if p > 0 else "−" if p < 0 else ""
    return f"{sign}{abs(p):.1f} %".replace(".", ",")


# --- Calendrier ------------------------------------------------------------------------------------------------------

def weekdays(year: int, month: int, weekday: int) -> list[date]:
    """Lot 160 : les jours d'un mois qui tombent un jour donné (0 = lundi, 3 = jeudi)."""
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    out = []
    while d.month == month:
        out.append(d)
        d += timedelta(days=7)
    return out


def tuesdays(year: int, month: int) -> list[date]:
    first = date(year, month, 1)
    offset = (1 - first.weekday()) % 7
    return [first + timedelta(days=offset + 7 * i) for i in range(4)]


def next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


async def _unique_slug(db, base: str) -> str:
    slug, n = base, 2
    while (await db.execute(select(JournalArticle.id).where(JournalArticle.slug == slug))).first():
        slug, n = f"{base}-{n}", n + 1
    return slug


async def next_subjects(db, kind: str) -> list[tuple[str, str]]:
    """Lot 147 : sujets (guides ou portraits) dans l'ordre où les traiter : les moins traités d'abord, puis l'ordre de la
    liste. Un article ajouté à la main fait donc avancer la rotation : aucun sujet n'est traité deux fois avant les autres."""
    subjects = SUBJECTS[kind]
    used: dict = {}
    for (topic,) in (await db.execute(select(JournalArticle.topic).where(JournalArticle.kind == kind))).all():
        used[topic] = used.get(topic, 0) + 1
    order = {code: i for i, (code, _) in enumerate(subjects)}
    return sorted(subjects, key=lambda s: (used.get(s[0], 0), order[s[0]]))


def plan_for(kind: str, code: str) -> tuple[str, str | None, str | None, str, str]:
    """(sujet, ville, zone, titre, adresse) d'un guide ou d'un portrait, comme dans le calendrier."""
    if kind == "GUIDE":
        title = dict(GUIDES)[code]
        return code, None, None, title, f"guide-{code}"
    if kind == "AGENCES":
        return code, None, None, dict(AGENCY_TOPICS)[code], f"agences-{code}"
    name = dict(PORTRAITS)[code]
    return code, all_zones()[code]["city"], code, f"Vivre à {name} : le quartier et ses prix", f"vivre-{slugify(name)}"


LIST_WAITING = "En attente de votre liste des réformes (une par ligne, avec sa date et sa source)."


class JournalError(Exception):
    pass


async def add_article(db, kind: str, code: str, publish_on: date, today: date | None = None) -> JournalArticle:
    """Lot 147 — article hors calendrier (guide ou portrait), à la date choisie (n'importe quel jour, 8 h)."""
    today = today or today_paris()
    if kind not in SUBJECTS:
        raise JournalError("Choisissez un guide, un portrait de quartier ou un article « Côté agences ».")
    subjects = dict(SUBJECTS[kind])
    if code not in subjects:
        raise JournalError("Sujet inconnu.")
    last = next_month(next_month(date(today.year, today.month, 1))) - timedelta(days=1)
    if not today <= publish_on <= last:
        raise JournalError(f"Choisissez une date entre aujourd'hui et le {date_label(last)}.")
    first = date(publish_on.year, publish_on.month, 1)
    if first >= START:  # le calendrier de ce mois doit exister avant, sinon il ne serait jamais créé
        await ensure_month(db, first)
    topic, city, zone, title, slug = plan_for(kind, code)
    article = JournalArticle(slug=await _unique_slug(db, slug), kind=kind, topic=topic, city=city, zone=zone,
                             publish_on=publish_on, status="PLANNED", title=title)
    db.add(article)
    await db.commit()
    await db.refresh(article)
    return article


async def ensure_month(db, first: date) -> int:
    """Les 4 sujets d'un mois (une seule fois) : prix Lyon, guide, prix Rennes, portrait."""
    if first < START:
        return 0
    end = next_month(first)
    agencies = await ensure_agencies(db, first)  # lot 160 : indépendant du calendrier du mardi (mois déjà créés)
    exists = (await db.execute(select(func.count()).select_from(JournalArticle).where(
        JournalArticle.publish_on >= first, JournalArticle.publish_on < end, JournalArticle.kind != "AGENCES"))).scalar_one()
    if exists:
        return agencies
    days = tuesdays(first.year, first.month)
    code, guide_title = (await next_subjects(db, "GUIDE"))[0]
    zone, name = (await next_subjects(db, "QUARTIER"))[0]
    label = month_label(first)
    plan = [
        ("PRIX", "lyon", "lyon", None, f"Prix de l'immobilier à Lyon : les ventes à fin {label}", f"prix-immobilier-lyon-{slugify(label)}"),
        ("GUIDE", code, None, None, guide_title, f"guide-{code}"),
        ("PRIX", "rennes", "rennes", None, f"Prix de l'immobilier à Rennes : les ventes à fin {label}", f"prix-immobilier-rennes-{slugify(label)}"),
        ("QUARTIER", zone, all_zones()[zone]["city"], zone, f"Vivre à {name} : le quartier et ses prix", f"vivre-{slugify(name)}"),
    ]
    for day, (kind, topic, city, z, title, slug) in zip(days, plan):
        db.add(JournalArticle(slug=await _unique_slug(db, slug), kind=kind, topic=topic, city=city, zone=z,
                              publish_on=day, status="PLANNED", title=title))
        await db.flush()
    await db.commit()
    return len(plan) + agencies


async def ensure_agencies(db, first: date) -> int:
    """Lot 160 — les 2 articles « Côté agences » d'un mois (1er et 3e jeudis, 8 h), une seule fois par mois."""
    if first < START:
        return 0
    end = next_month(first)
    exists = (await db.execute(select(func.count()).select_from(JournalArticle).where(
        JournalArticle.publish_on >= first, JournalArticle.publish_on < end, JournalArticle.kind == "AGENCES"))).scalar_one()
    if exists:
        return 0
    days = [weekdays(first.year, first.month, 3)[i] for i in AGENCY_WEEKS]
    subjects = await next_subjects(db, "AGENCES")
    for day, (code, _) in zip(days, subjects):
        topic, city, zone, title, slug = plan_for("AGENCES", code)
        db.add(JournalArticle(slug=await _unique_slug(db, slug), kind="AGENCES", topic=topic, city=city, zone=zone,
                              publish_on=day, status="PLANNED", title=title))
        await db.flush()
    await db.commit()
    return len(days)


# --- Chiffres (DVF), calculés par le programme ----------------------------------------------------------------------

def _stats(rows) -> dict | None:
    if len(rows) < MIN_SALES:
        return None
    value = median(float(r.price) / r.surface for r in rows)
    return {"median": int(round(value / 10) * 10), "count": len(rows)}


def _zone_block(rows, start12: date, start24: date) -> dict:
    apt12 = [r for r in rows if r.property_type == "APPARTEMENT" and r.sold_on > start12]
    apt_prev = [r for r in rows if r.property_type == "APPARTEMENT" and start24 < r.sold_on <= start12]
    block = {"apt": _stats(apt12), "house": _stats([r for r in rows if r.property_type == "MAISON" and r.sold_on > start12]),
             "small": _stats([r for r in apt12 if r.rooms and r.rooms <= 2]),
             "large": _stats([r for r in apt12 if r.rooms and r.rooms >= 3]),
             "sales": sum(1 for r in rows if r.sold_on > start12)}
    if len(apt12) >= MIN_TREND_SALES and len(apt_prev) >= MIN_TREND_SALES:
        before = median(float(r.price) / r.surface for r in apt_prev)
        now_ = median(float(r.price) / r.surface for r in apt12)
        block["trend"] = round((now_ / before - 1) * 100, 1)
    return block


async def city_facts(db, city: str) -> dict | None:
    """Prix médians au m² sur les 12 derniers mois de ventes publiées (et l'évolution sur un an), par quartier."""
    conf = CITIES[city]
    loaded = await db.get(DvfDepartment, conf["department"])
    if loaded is None or loaded.loaded_at is None:
        return None
    zones = [z for z in all_zones().values() if z["city"] == city]
    codes = [z["postal_code"] for z in zones]
    rows = (await db.execute(select(DvfSale.postal_code, DvfSale.property_type, DvfSale.price, DvfSale.surface,
                                    DvfSale.rooms, DvfSale.sold_on).where(
        DvfSale.department == conf["department"], DvfSale.postal_code.in_(codes), DvfSale.surface > 0))).all()
    if not rows:
        return None
    last = max(r.sold_on for r in rows)
    start12, start24 = last - timedelta(days=365), last - timedelta(days=730)
    first = min((r.sold_on for r in rows if r.sold_on > start12), default=last)
    out = {"city": city, "city_label": conf["label"], "period": {"from": first.isoformat(), "to": last.isoformat(),
           "label": f"de {month_label(first)} à {month_label(last)}"}, "all": _zone_block(rows, start12, start24), "zones": []}
    for z in zones:
        block = _zone_block([r for r in rows if r.postal_code == z["postal_code"]], start12, start24)
        out["zones"].append({"slug": z["slug"], "label": z["label"], **block})
    return out


def zone_facts(facts: dict | None, zone: str) -> dict | None:
    if not facts:
        return None
    found = next((z for z in facts["zones"] if z["slug"] == zone), None)
    return {**facts, "zone": found} if found else None


def facts_lines(facts: dict, zone: str | None = None) -> list[str]:
    """Les chiffres donnés à l'IA, déjà écrits comme ils doivent apparaître dans le texte."""
    lines = [f"Période : ventes publiées {facts['period']['label']} (12 mois)."]

    def block_lines(name: str, b: dict) -> list[str]:
        out = []
        if b.get("apt"):
            out.append(f"{name} — appartements : prix médian {fmt_m2(b['apt']['median'])} ({fmt_int(b['apt']['count'])} ventes)")
        if b.get("house"):
            out.append(f"{name} — maisons : prix médian {fmt_m2(b['house']['median'])} ({fmt_int(b['house']['count'])} ventes)")
        if b.get("small"):
            out.append(f"{name} — studios et 2 pièces : {fmt_m2(b['small']['median'])} ({fmt_int(b['small']['count'])} ventes)")
        if b.get("large"):
            out.append(f"{name} — 3 pièces et plus : {fmt_m2(b['large']['median'])} ({fmt_int(b['large']['count'])} ventes)")
        if b.get("trend") is not None:
            out.append(f"{name} — évolution du prix médian des appartements en un an : {fmt_pct(b['trend'])}")
        return out

    lines += block_lines(f"{facts['city_label']} (toute la ville)", facts["all"])
    for z in facts["zones"]:
        if zone is None or z["slug"] == zone:
            lines += block_lines(z["label"], z)
    return lines


# --- Vérifications automatiques -------------------------------------------------------------------------------------

_NUMBER = re.compile(r"(?<![\w,.])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[,.](\d+))?")


def _norm(integer: str, decimals: str | None) -> str:
    digits = re.sub(r"\D", "", integer).lstrip("0") or "0"
    return digits + (f",{decimals.rstrip('0')}" if decimals and decimals.rstrip("0") else "")


def numbers_in(text: str) -> list[str]:
    out = []
    for m in _NUMBER.finditer(text or ""):
        after = (text or "")[m.end():m.end() + 3]
        if re.match(r"(?:e|er|ème|è)\b", after, re.IGNORECASE):  # « 3e », « 1er » : des arrondissements
            continue
        out.append(_norm(m.group(1), m.group(2)))
    return out


def allowed_numbers(facts: dict | None) -> set[str]:
    allowed = {"12", "24", "1", "2", "3"}  # 12 mois, 2 pièces, 3 pièces…
    if not facts:
        return allowed
    for key in ("from", "to"):
        allowed.add(str(date.fromisoformat(facts["period"][key]).year))
    for z in facts["zones"]:
        allowed.update(re.findall(r"\d{5}", z["label"]))
    for line in facts_lines(facts):
        allowed.update(numbers_in(line))
    return allowed


def run_checks(article: JournalArticle) -> list[dict]:
    """Ce que la rédaction doit regarder avant de valider. « warn » n'empêche pas de valider."""
    checks = []
    texts = [article.title or "", article.summary or "", article.body or "", *(article.social or []), *(article.key_points or [])]
    whole = "\n".join(texts)
    if article.kind in ("PRIX", "QUARTIER"):
        allowed = allowed_numbers(article.facts)
        found = numbers_in(whole)
        bad = sorted({n for n in found if n not in allowed})
        if not article.facts:
            checks.append({"level": "warn", "text": "Aucune donnée DVF chargée pour cette ville : article sans chiffres vérifiables."})
        if bad:
            checks.append({"level": "warn", "text": "Chiffres absents du calcul DVF : " + ", ".join(bad[:8])})
        else:
            checks.append({"level": "ok", "text": f"Chaque chiffre du texte vient du calcul DVF ({len(found)} sur {len(found)})."})
    elif article.kind == "AGENCES":
        allowed = set(numbers_in(article.title or ""))
        bad = sorted({n for n in numbers_in(whole) if n not in allowed})
        checks.append({"level": "warn", "text": "Chiffres à vérifier (absents du titre) : " + ", ".join(bad[:8])} if bad else
                      {"level": "ok", "text": "Aucun chiffre en dehors de ceux du titre."})
        from app.services.immo100_sirene import network_of

        brand = network_of(whole)
        if brand and brand != "L'Adresse":  # « l'adresse » est aussi un mot courant
            checks.append({"level": "warn", "text": f"Nom de réseau ou d'enseigne cité : {brand}."})
        if re.search(r"agents?\s+commerciaux|agents?\s+commercia(l|ux)", whole, re.IGNORECASE):
            checks.append({"level": "warn", "text": "« agent commercial » : statut réglementé, à remplacer."})
        if article.topic in NEEDS_LIST:
            checks.append({"level": "warn", "text": "Réformes : vérifiez chaque mesure et chaque date avec sa source officielle."})
    else:
        checks.append({"level": "warn", "text": "Guide : vérifiez chaque chiffre et chaque règle avec les sources officielles."})
    problems = []
    for pattern, label in FORBIDDEN:
        m = pattern.search(whole)
        if m:
            start = max(0, m.start() - 30)
            problems.append(f"{label} : « …{whole[start:m.end() + 30].strip()}… »")
    if problems:
        checks += [{"level": "warn", "text": p} for p in problems]
    else:
        checks.append({"level": "ok", "text": "Aucune prévision, aucun conseil d'investissement, aucun lien dans le texte."})
    if len(article.social or []) != 2 or not all((s or "").strip() for s in article.social or []):
        checks.append({"level": "warn", "text": "Il manque un des 2 textes de publication pour Naomy."})
    words = len(re.findall(r"\w+", article.body or ""))
    checks.append({"level": "ok" if words >= 350 else "warn", "text": f"Longueur : {words} mots."})
    return checks


def has_warnings(article: JournalArticle) -> bool:
    return any(c["level"] == "warn" for c in article.checks or [])


# --- Brouillon par l'IA ---------------------------------------------------------------------------------------------

SYSTEM = """Tu es la rédaction d'Immo100, l'annuaire des agences immobilières de Lyon et de Rennes. Tu écris en français,
avec un ton clair, précis et chaleureux, en vouvoyant le lecteur. Tu réponds UNIQUEMENT par un objet JSON.

Règles impératives :
- N'utilise AUCUN chiffre qui ne figure pas dans les données fournies. Recopie chaque chiffre exactement comme il est
  écrit dans les données (par exemple « 4 850 €/m² », « +2,4 % »). N'invente ni prix, ni nombre de ventes, ni évolution.
- Aucune prévision sur l'évolution des prix, aucun conseil d'investissement, aucun conseil d'acheter ou de vendre.
- Ne cite aucune agence, aucune personne, aucune marque. Pas de lien ni d'adresse e-mail dans le texte.
- Les prix médians viennent des ventes publiées par l'État (DVF) : ce ne sont pas des estimations ; dis-le une fois.
- Titres en minuscules sauf la première lettre et les noms propres. Pas d'emoji.

Format JSON attendu :
{"title": "titre de 70 caractères au plus",
 "summary": "chapeau de 2 phrases",
 "body": "corps de 500 à 800 mots ; intertitres sur une ligne commençant par « ## » ; paragraphes séparés par une ligne vide ; listes avec des lignes commençant par « - »",
 "key_points": ["3 points à retenir, 110 caractères au plus chacun"],
 "social": ["texte de la 1re publication Instagram et Facebook (le jour de l'article), 400 caractères au plus, 3 hashtags au plus, finir par « Article complet sur le journal Immo100 »", "texte de la 2e publication (3 jours après), un autre angle, mêmes règles"],
 "to_check": ["points que la rédaction doit vérifier avant publication"],
 "sources": ["sites officiels utilisés, choisis seulement dans la liste fournie"]}"""


def build_prompt(article: JournalArticle) -> str:
    parts = [f"Sujet : {article.title}", f"Rubrique : {KINDS[article.kind]}"]
    if article.kind == "PRIX" and article.facts:
        parts.append("Article sur les prix des appartements et des maisons, quartier par quartier, pour toute la ville.")
        parts.append("Données (ventes DVF) :\n" + "\n".join(facts_lines(article.facts)))
    elif article.kind == "QUARTIER":
        zone = all_zones()[article.zone]
        parts.append(f"Portrait du quartier ({zone['label']}) : ambiance, types de logements, vie de quartier, transports "
                     f"en commun, puis les prix des ventes récentes. Pour tout ce qui n'est pas un chiffre fourni, reste "
                     f"général et mets dans « to_check » chaque élément concret (ligne de transport, lieu, équipement).")
        if article.facts:
            parts.append("Données (ventes DVF) :\n" + "\n".join(facts_lines(article.facts, article.zone)))
    elif article.kind == "AGENCES":
        parts.append("Rubrique « Côté agences » : article pour les professionnels (agences immobilières de Lyon, de Rennes "
                     "et d'ailleurs), pas pour les particuliers ; vouvoie les agences. Aucune statistique, aucun pourcentage, "
                     "aucun chiffre de marché ou d'étude, sauf ceux de la consigne de la rédaction. Aucun nom de réseau, de "
                     "franchise, d'agence, de logiciel ou de portail. Aucune promesse de résultat. N'emploie jamais "
                     "l'expression « agent commercial ». Si le titre pose une question, garde-la, donne des éléments de "
                     "réponse équilibrés et concrets, puis termine par une courte partie « ## Et vous ? » qui invite les "
                     "agences à donner leur avis sur la Page Facebook d'Immo100. Sources possibles, uniquement : "
                     + ", ".join(SOURCES) + ".")
        if article.topic in NEEDS_LIST:
            parts.append("Écris UNIQUEMENT à partir des réformes listées dans la consigne de la rédaction ci-dessous : "
                         "n'ajoute aucune autre mesure, aucune date ni aucun seuil qui n'y figure pas, et mets chaque "
                         "réforme dans « to_check ».")
    else:
        parts.append("Guide pratique pour des particuliers en France. Pas de chiffre précis (taux, montant, délai) sans le "
                     "mettre aussi dans « to_check ». Sources possibles, uniquement : " + ", ".join(SOURCES) + ".")
    if article.instruction:
        parts.append(f"Consigne de la rédaction pour cette nouvelle version : {article.instruction}")
    return "\n\n".join(parts)


async def ai_write(prompt: str) -> tuple[dict | None, int, str | None]:
    """(réponse JSON, tokens, erreur). Jamais d'exception."""
    settings = get_settings()
    if settings.llm_provider != "mistral" or not settings.mistral_api_key:
        return None, 0, "IA non configurée (clé Mistral absente)."
    try:
        from mistralai.client.sdk import Mistral

        response = await Mistral(api_key=settings.mistral_api_key).chat.complete_async(
            model=settings.mistral_model, messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
            response_format={"type": "json_object"}, temperature=0.4, max_tokens=3000)
        content = response.choices[0].message.content
        if isinstance(content, list):
            content = "".join(getattr(chunk, "text", "") for chunk in content)
        usage = getattr(response, "usage", None)
        tokens = int(getattr(usage, "total_tokens", 0) or 0)
        raw = json.loads(content or "{}")
        return (raw if isinstance(raw, dict) else None), tokens, None if isinstance(raw, dict) else "Réponse illisible."
    except Exception as exc:  # noqa: BLE001
        from app.services import watchdog

        watchdog.note_ai_failure(exc)  # lot 143
        logger.warning("Journal Immo100 : brouillon non préparé (%s, %s)", type(exc).__name__, getattr(exc, "status_code", "-"))
        return None, 0, f"L'IA n'a pas répondu ({type(exc).__name__})."


def _text(value, limit: int) -> str:
    text = re.sub(r"<[^>]{0,200}>", "", str(value or "")).replace("\r", "")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:limit]


def apply_draft(article: JournalArticle, raw: dict) -> bool:
    title, body = _text(raw.get("title"), 110), _text(raw.get("body"), 12000)
    if not title or len(body) < 200:
        return False
    article.title, article.body = title, body
    article.summary = _text(raw.get("summary"), 400) or None
    lists = {key: [_text(x, size) for x in (raw.get(key) or []) if isinstance(x, str) and x.strip()][:count]
             for key, size, count in (("key_points", 140, 3), ("social", 700, 2), ("to_check", 300, 12))}
    article.key_points, article.social, article.to_check = lists["key_points"], lists["social"], lists["to_check"]
    names = [s.strip().lower().removeprefix("www.") for s in raw.get("sources") or [] if isinstance(s, str)]
    article.sources = [{"label": n, "url": SOURCES[n]} for n in dict.fromkeys(names) if n in SOURCES]
    return True


async def notify(subject: str, body: str) -> None:
    import asyncio

    from app.services import email_service

    try:
        await asyncio.to_thread(email_service.send_email, to=get_settings().immo100_notify_email, subject=subject,
                                body=body, from_name="Immo100")
    except Exception:  # noqa: BLE001
        logger.warning("Journal Immo100 : e-mail à la rédaction non envoyé")


async def prepare_draft(db, article: JournalArticle, now: datetime | None = None, writer=None) -> bool:
    """Chiffres DVF recalculés, puis brouillon de l'IA. L'article passe « à relire » ; la rédaction est prévenue."""
    now = now or now_utc()
    writer = writer or ai_write
    if article.kind == "AGENCES" and article.topic in NEEDS_LIST and not article.instruction:
        first_time = article.draft_error != LIST_WAITING
        article.draft_attempted_at, article.draft_error = now, LIST_WAITING
        await db.commit()
        if first_time:
            await notify(f"[Immo100] Liste des réformes à donner : {article.title}",
                         f"L'article du {date_label(article.publish_on)} « {article.title} » n'est écrit qu'à partir de "
                         f"votre liste des réformes (une par ligne, avec sa date et sa source officielle).\n\nSuper Admin, "
                         f"rubrique Immo100 · Journal, bouton « Donner la liste des réformes ».")
        return False
    article.draft_attempted_at = now
    if article.kind == "PRIX":
        article.facts = await city_facts(db, article.city)
    elif article.kind == "QUARTIER":
        article.facts = zone_facts(await city_facts(db, article.city), article.zone)
    raw, tokens, error = await writer(build_prompt(article))
    article.ai_tokens = (article.ai_tokens or 0) + tokens
    if raw is None or not apply_draft(article, raw):
        article.draft_error = error or "Brouillon incomplet : nouvel essai dans 6 heures."
        await db.commit()
        return False
    article.version, article.status, article.draft_error, article.instruction = (article.version or 0) + 1, "DRAFT", None, None
    article.checks = run_checks(article)
    await db.commit()
    warn = sum(1 for c in article.checks if c["level"] == "warn")
    await notify(f"[Immo100] Brouillon à relire : {article.title}",
                 f"Le brouillon de l'article du {date_label(article.publish_on)} est prêt : « {article.title} ».\n\n"
                 f"Vérifications automatiques : {warn} point{'s' if warn > 1 else ''} à regarder.\n\nSuper Admin, rubrique "
                 f"Immo100 · Journal. Rien n'est publié sans votre validation.")
    return True


# --- Publication ----------------------------------------------------------------------------------------------------

def due(article: JournalArticle, now: datetime) -> bool:
    local = now.astimezone(PARIS)
    return article.publish_on < local.date() or (article.publish_on == local.date() and local.hour >= PUBLISH_HOUR)


async def publish_due(db, now: datetime | None = None) -> int:
    now = now or now_utc()
    rows = (await db.execute(select(JournalArticle).where(JournalArticle.status == "VALIDATED",
                                                          JournalArticle.publish_on <= today_paris(now)))).scalars().all()
    count = 0
    for article in rows:
        if due(article, now):
            article.status, article.published_at = "PUBLISHED", now
            count += 1
    await db.commit()
    return count


async def run(db, now: datetime | None = None, writer=None) -> dict:
    """Tâche horaire : calendrier, brouillons (10 jours avant), rappel (3 jours avant), publication (mardi 8 h)."""
    now = now or now_utc()
    today = today_paris(now)
    first = date(today.year, today.month, 1)
    created = await ensure_month(db, max(first, START)) + await ensure_month(db, max(next_month(first), START))
    todo = (await db.execute(select(JournalArticle).where(
        JournalArticle.status == "PLANNED", JournalArticle.publish_on <= today + timedelta(days=DRAFT_DAYS))
        .order_by(JournalArticle.publish_on).limit(10))).scalars().all()
    drafted = 0
    for article in todo:
        last = article.draft_attempted_at
        if last is not None and (last if last.tzinfo else last.replace(tzinfo=timezone.utc)) > now - RETRY_AFTER:
            continue
        drafted += await prepare_draft(db, article, now, writer)
        if drafted >= 2:
            break
    late = (await db.execute(select(JournalArticle).where(
        JournalArticle.status == "DRAFT", JournalArticle.reminded_at.is_(None),
        JournalArticle.publish_on <= today + timedelta(days=REMIND_DAYS)))).scalars().all()
    for article in late:
        article.reminded_at = now
        await db.commit()
        await notify(f"[Immo100] À valider avant le {date_label(article.publish_on)} : {article.title}",
                     f"L'article « {article.title} » doit paraître le {date_label(article.publish_on)} à 8 h et n'est pas "
                     f"encore validé. Sans validation, il n'est pas publié.\n\nSuper Admin, rubrique Immo100 · Journal.")
    return {"created": created, "drafted": drafted, "reminded": len(late), "published": await publish_due(db, now)}


# --- Lecture ----------------------------------------------------------------------------------------------------------

async def published(db, kind: str | None = None, limit: int | None = None, offset: int = 0) -> list[JournalArticle]:
    query = select(JournalArticle).where(JournalArticle.status == "PUBLISHED")
    if kind:
        query = query.where(JournalArticle.kind == kind)
    query = query.order_by(JournalArticle.publish_on.desc(), JournalArticle.created_at.desc()).offset(offset)
    if limit:
        query = query.limit(limit)
    return list((await db.execute(query)).scalars().all())


async def by_slug(db, slug: str) -> JournalArticle | None:
    return (await db.execute(select(JournalArticle).where(JournalArticle.slug == slug[:140]))).scalar_one_or_none()


def reading_minutes(article: JournalArticle) -> int:
    return max(2, round(len(re.findall(r"\w+", (article.summary or "") + " " + (article.body or ""))) / 200))


def post_times(article: JournalArticle) -> list[datetime]:
    """Les 2 publications Naomy : le jour de l'article à 9 h, puis 3 jours après à midi (heure de Paris)."""
    first = datetime.combine(article.publish_on, dtime(9, 0), tzinfo=PARIS)
    second = datetime.combine(article.publish_on + timedelta(days=SECOND_POST_DAYS), dtime(12, 0), tzinfo=PARIS)
    return [first, second]


def for_place(articles: list[JournalArticle], city: str | None, zone: str | None) -> list[JournalArticle]:
    """Lot 153 : articles de la ville (ou sans ville : guides), ceux du quartier d'abord ; sans filtre : tout, inchangé."""
    city, zone = (city or "").strip().lower() or None, (zone or "").strip().lower() or None
    if city is None and zone is None:
        return articles
    from app.services import immo100

    city = city or immo100.city_of_zone(zone)
    # Lot 160 : « Côté agences » s'adresse aux agences, jamais publié sur la Page d'une agence.
    kept = [a for a in articles if (a.city is None or a.city == city) and getattr(a, "kind", None) != "AGENCES"]
    return sorted(kept, key=lambda a: 0 if zone and a.zone == zone else 1)


def naomy_feed(articles: list[JournalArticle]) -> list[dict]:
    from app.services import immo100

    posts = []
    for article in articles:
        for n, (moment, text) in enumerate(zip(post_times(article), article.social or []), start=1):
            posts.append({"id": f"{article.id}-{n}", "numero": n, "publier_le": moment.isoformat(), "texte": text,
                          "image": immo100.url(f"journal/partage/{article.slug}-{n}.png"),
                          "article": {"titre": article.title, "lien": immo100.url(f"journal/{article.slug}/"),
                                      "rubrique": KINDS[article.kind], "ville": article.city, "zone": article.zone}})
    return posts
