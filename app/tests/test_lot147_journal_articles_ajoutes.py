"""
Lot 147 (22/12, validé par Thérèse) — journal Immo100 : « Ajouter un article » hors calendrier (guide ou portrait, à la
date choisie, préparé tout de suite, validé avant parution), rotation par sujet le moins traité, mois de décembre 2026
visible dans le Super Admin ; requêtes HEAD sur les pages Immo100 (en-têtes sans corps, jamais comptées).
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.security import create_superadmin_access_token, hash_password
from app.models.immo100 import JournalArticle
from app.models.superadmin_user import SuperAdminUser
from app.services import immo100_journal as journal

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 22)


async def member(db, *roles):
    m = SuperAdminUser(email=f"{uuid.uuid4().hex[:8]}@agencai.ci", full_name="Awa Koné",
                       hashed_password=hash_password("motdepasse-123"), roles=list(roles), active=True)
    db.add(m)
    await db.commit()
    return {"Authorization": f"Bearer {create_superadmin_access_token(m.id)}"}


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(journal, "today_paris", lambda now=None: TODAY)


@pytest.fixture
def no_celery(monkeypatch):
    calls = []
    import app.workers.immo100 as workers

    monkeypatch.setattr(workers.journal_draft_task, "delay", lambda *a: calls.append(a))
    return calls


@pytest.mark.asyncio
async def test_launch_week_then_the_rotation_skips_what_was_done(db_session):
    await journal.ensure_month(db_session, date(2027, 1, 1))  # déjà créé sur le serveur le 21/12
    for kind, code, day in (("GUIDE", "diagnostics-vente", 23), ("QUARTIER", "lyon-6e", 24),
                            ("GUIDE", "dossier-location", 26), ("QUARTIER", "rennes-35000", 27)):
        a = await journal.add_article(db_session, kind, code, date(2026, 12, day), today=TODAY)
        assert a.status == "PLANNED" and a.publish_on == date(2026, 12, day)
    rows = (await db_session.execute(select(JournalArticle).where(JournalArticle.publish_on < journal.START)
                                     .order_by(JournalArticle.publish_on))).scalars().all()
    assert [(r.title, r.slug) for r in rows] == [
        ("Vendre un logement : les diagnostics obligatoires", "guide-diagnostics-vente"),
        ("Vivre à Lyon 6e : le quartier et ses prix", "vivre-lyon-6e"),
        ("Louer un logement : les pièces qu'un propriétaire peut demander", "guide-dossier-location"),
        ("Vivre à Rennes centre et ouest : le quartier et ses prix", "vivre-rennes-centre-et-ouest")]
    assert (rows[1].city, rows[1].zone) == ("lyon", "lyon-6e")
    await journal.ensure_month(db_session, date(2027, 2, 1))
    feb = (await db_session.execute(select(JournalArticle).where(JournalArticle.publish_on >= date(2027, 2, 1),
                                                                 JournalArticle.kind != "AGENCES")
                                    .order_by(JournalArticle.publish_on))).scalars().all()
    assert feb[1].topic == "choisir-agence" and feb[3].topic == "rennes-35700"  # aucun sujet traité deux fois (lot 160 : nouveau guide)


@pytest.mark.asyncio
async def test_rotation_unchanged_without_added_articles(db_session):
    """Sans article ajouté, la rotation reste celle du lot 142 (janvier : frais de notaire, Croix-Rousse ; février : diagnostics)."""
    for first in (date(2027, 1, 1), date(2027, 2, 1)):
        await journal.ensure_month(db_session, first)
    topics = [a.topic for a in (await db_session.execute(select(JournalArticle).where(JournalArticle.kind != "AGENCES")
                                                         .order_by(JournalArticle.publish_on))).scalars()]
    assert topics == ["lyon", "frais-de-notaire", "rennes", "lyon-4e", "lyon", "choisir-agence", "rennes", "rennes-35000"]


@pytest.mark.asyncio
async def test_added_article_rules(db_session):
    with pytest.raises(journal.JournalError, match="guide, un portrait de quartier ou un article"):
        await journal.add_article(db_session, "PRIX", "lyon", TODAY, today=TODAY)
    with pytest.raises(journal.JournalError, match="Sujet inconnu"):
        await journal.add_article(db_session, "GUIDE", "lyon-6e", TODAY, today=TODAY)
    with pytest.raises(journal.JournalError, match="31/01/2027|31 janvier 2027"):
        await journal.add_article(db_session, "GUIDE", "taxe-fonciere", date(2027, 2, 2), today=TODAY)
    with pytest.raises(journal.JournalError):
        await journal.add_article(db_session, "GUIDE", "taxe-fonciere", TODAY - timedelta(days=1), today=TODAY)
    # Un article ajouté dans un mois pas encore planifié crée d'abord le calendrier de ce mois.
    a = await journal.add_article(db_session, "GUIDE", "taxe-fonciere", date(2027, 1, 14), today=TODAY)
    january = (await db_session.execute(select(JournalArticle).where(JournalArticle.publish_on >= date(2027, 1, 1)))).scalars().all()
    assert len(january) == 7 and a in january  # 4 du mardi + 2 « Côté agences » (lot 160) + l'article ajouté
    again = await journal.add_article(db_session, "GUIDE", "taxe-fonciere", date(2027, 1, 15), today=TODAY)
    assert again.slug == "guide-taxe-fonciere-2"


@pytest.mark.asyncio
async def test_super_admin_add_and_december_view(client, db_session, today, no_celery):
    sales, reader = await member(db_session, "SALES"), await member(db_session, "READONLY")
    subjects = (await client.get("/api/v1/superadmin/immo100/journal/subjects", headers=reader)).json()
    assert (subjects["min"], subjects["max"]) == ("2026-12-22", "2027-01-31")
    assert subjects["GUIDE"][0] == {"code": "frais-de-notaire", "label": "Frais de notaire : combien prévoir pour un achat",
                                    "used": False}
    body = {"kind": "QUARTIER", "topic": "lyon-6e", "publish_on": "2026-12-24"}
    assert (await client.post("/api/v1/superadmin/immo100/journal", headers=reader, json=body)).status_code == 403
    r = await client.post("/api/v1/superadmin/immo100/journal", headers=sales, json=body)
    assert r.status_code == 201 and r.json()["title"] == "Vivre à Lyon 6e : le quartier et ses prix"
    assert no_celery == [(r.json()["id"],)]  # préparé tout de suite
    bad = await client.post("/api/v1/superadmin/immo100/journal", headers=sales, json={**body, "publish_on": "2026-12-01"})
    assert bad.status_code == 422 and "Choisissez une date" in bad.json()["detail"]
    month = (await client.get("/api/v1/superadmin/immo100/journal?month=2026-12", headers=reader)).json()
    assert month["label"] == "Décembre 2026" and [row["title"] for row in month["rows"]] == [
        "Vivre à Lyon 6e : le quartier et ses prix"]
    assert month["next"] == "2027-01" and month["prev"] is None
    assert (await client.get("/api/v1/superadmin/immo100/journal", headers=reader)).json()["month"] == "2026-12"
    jan = (await client.get("/api/v1/superadmin/immo100/journal?month=2027-01", headers=reader)).json()
    assert jan["prev"] == "2026-12"
    used = (await client.get("/api/v1/superadmin/immo100/journal/subjects", headers=reader)).json()["QUARTIER"]
    assert {"code": "lyon-6e", "label": "Vivre à Lyon 6e : le quartier et ses prix", "used": True} in used


@pytest.mark.asyncio
async def test_added_article_is_published_on_its_day_only_when_validated(db_session):
    a = await journal.add_article(db_session, "GUIDE", "diagnostics-vente", date(2026, 12, 23), today=TODAY)
    a.status, a.body = "DRAFT", "x" * 300
    await db_session.commit()
    morning = datetime(2026, 12, 23, 7, 30, tzinfo=timezone.utc)  # 8 h 30 à Paris
    assert await journal.publish_due(db_session, morning) == 0  # pas validé : jamais publié
    a.status = "VALIDATED"
    await db_session.commit()
    assert await journal.publish_due(db_session, datetime(2026, 12, 23, 6, 30, tzinfo=timezone.utc)) == 0  # 7 h 30
    assert await journal.publish_due(db_session, morning) == 1
    assert [t.astimezone(journal.PARIS).strftime("%d/%m %H:%M") for t in journal.post_times(a)] == ["23/12 09:00", "26/12 12:00"]


@pytest.mark.asyncio
async def test_head_requests_on_immo100_pages(client, db_session):
    r = await client.head("/immo100/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html") and r.content == b""
    assert (await client.head("/immo100/badge.svg")).status_code == 200
    assert (await client.head("/immo100/q/ZZZZZZ", follow_redirects=False)).status_code == 302
    assert (await client.head("/api/v1/assistant/today")).status_code in (404, 405)  # rien ne change hors d'Immo100


@pytest.mark.asyncio
async def test_head_never_counts_a_qr_scan(client, db_session, monkeypatch):
    from app.core.config import get_settings
    from app.services import immo100_kit as kit

    seen = []
    real = kit.scan

    async def spy(db, qr, user_agent, now=None):
        seen.append(user_agent)
        return await real(db, qr, user_agent, now) if now else await real(db, qr, user_agent)

    from app.tests.test_lot145_kit_qr_immo100 import verified

    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")
    agency, _ = await verified(db_session)
    qr = await kit.qr_for(db_session, agency, "VITRINE")
    monkeypatch.setattr(kit, "scan", spy)
    phone = {"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"}
    assert (await client.head(f"/immo100/q/{qr.code}", headers=phone, follow_redirects=False)).status_code == 302
    await client.get(f"/immo100/q/{qr.code}", headers=phone, follow_redirects=False)
    await db_session.refresh(qr)
    assert seen[0] == "head-check-bot" and qr.scans == 1  # seul le vrai passage (GET) est compté


def test_super_admin_screen():
    html = (ROOT / "static" / "superadmin" / "index.html").read_text(encoding="utf-8")
    for marker in ('onclick="openJournalAdd()"', "Ajouter un article", "Ajouter et préparer", '"/api/v1/superadmin/immo100/journal/subjects"',
                   "plus ceux que vous ajoutez", "(déjà traité)"):
        assert marker in html, marker
