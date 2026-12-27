"""
Lot 142 (21/12, validé par Thérèse) — « Le journal Immo100 » : 4 articles par mois publiés le mardi à 8 h (prix Lyon,
guide, prix Rennes, portrait), brouillon de l'IA 10 jours avant avec des chiffres DVF calculés par le programme,
vérifications automatiques, relecture et validation dans le Super Admin (rien n'est publié sans), pages publiques,
flux RSS, plan du site, 2 images et 2 publications par article pour Naomy. Pas de mention de l'IA sous les articles.
"""
import io
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_superadmin_access_token, hash_password
from app.models.immo100 import JournalArticle
from app.models.pige import DvfDepartment, DvfSale
from app.models.superadmin_user import SuperAdminUser
from app.services import email_service, immo100, immo100_journal as journal, immo100_journal_images, naomy_bridge

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw) or True)
    return sent


async def member(db, *roles):
    m = SuperAdminUser(email=f"{uuid.uuid4().hex[:8]}@agencai.ci", full_name="Awa Koné",
                       hashed_password=hash_password("motdepasse-123"), roles=list(roles), active=True)
    db.add(m)
    await db.commit()
    return {"Authorization": f"Bearer {create_superadmin_access_token(m.id)}"}


async def dvf(db):
    """Lyon 3e : 12 appartements à 5 000 €/m² cette année, 12 à 4 500 €/m² l'an d'avant ; 6e plus cher ; 5 maisons."""
    db.add(DvfDepartment(code="69", loaded_at=datetime(2026, 12, 1, tzinfo=UTC), sales=60))
    for i in range(12):
        rooms = 2 if i < 6 else 4
        db.add(DvfSale(department="69", postal_code="69003", sold_on=date(2026, 6, 1) + timedelta(days=i),
                       property_type="APPARTEMENT", surface=50, rooms=rooms, price=Decimal(250000 if rooms == 2 else 260000)))
        db.add(DvfSale(department="69", postal_code="69003", sold_on=date(2025, 3, 1) + timedelta(days=i),
                       property_type="APPARTEMENT", surface=50, rooms=3, price=Decimal(225000)))
        db.add(DvfSale(department="69", postal_code="69006", sold_on=date(2026, 7, 1) + timedelta(days=i),
                       property_type="APPARTEMENT", surface=60, rooms=3, price=Decimal(390000)))
    for i in range(4):  # 1er : trop peu de ventes ; 6e : trop peu de ventes l'an d'avant pour une évolution
        db.add(DvfSale(department="69", postal_code="69001", sold_on=date(2026, 5, 1) + timedelta(days=i),
                       property_type="APPARTEMENT", surface=40, rooms=2, price=Decimal(220000)))
        db.add(DvfSale(department="69", postal_code="69006", sold_on=date(2025, 4, 1) + timedelta(days=i),
                       property_type="APPARTEMENT", surface=60, rooms=3, price=Decimal(330000)))
    for i in range(5):
        db.add(DvfSale(department="69", postal_code="69003", sold_on=date(2026, 8, 1) + timedelta(days=i),
                       property_type="MAISON", surface=100, rooms=5, price=Decimal(600000)))
    await db.commit()


def draft_from(facts_lines: list[str] | None = None, **change):
    body = ("## Ce que montrent les ventes\n\nÀ Lyon 3e, le prix médian des appartements atteint 5 100 €/m² sur les "
            "12 derniers mois.\n\n" + "Les ventes publiées par l'État donnent une image fidèle du quartier. " * 30)
    raw = {"title": "Prix à Lyon : le 3e à 5 100 €/m²", "summary": "Les ventes de l'année, quartier par quartier.",
           "body": body, "key_points": ["Le 3e reste accessible", "Le 6e est le plus cher", "Les maisons sont rares"],
           "social": ["Les prix de Lyon, quartier par quartier. Article complet sur le journal Immo100",
                      "Le 3e en un chiffre. Article complet sur le journal Immo100"],
           "to_check": ["Rien de particulier"], "sources": ["service-public.fr", "inconnu.com"], **change}
    return raw


def writer_returning(raw, tokens=1200):
    calls = []

    async def write(prompt):
        calls.append(prompt)
        return raw, tokens, None
    write.calls = calls
    return write


# --- Calendrier ------------------------------------------------------------------------------------------------------

def test_tuesdays_and_months():
    assert journal.tuesdays(2027, 1) == [date(2027, 1, 5), date(2027, 1, 12), date(2027, 1, 19), date(2027, 1, 26)]
    assert journal.tuesdays(2027, 6)[0] == date(2027, 6, 1)
    assert journal.next_month(date(2026, 12, 1)) == date(2027, 1, 1)
    assert journal.fmt_m2(4850) == "4 850 €/m²" and journal.fmt_pct(2.44) == "+2,4 %" and journal.fmt_pct(-1.0) == "−1,0 %"


@pytest.mark.asyncio
async def test_calendar_four_subjects_a_month_from_january_2027(db_session):
    assert await journal.ensure_month(db_session, date(2026, 12, 1)) == 0  # rien avant le lancement
    assert await journal.ensure_month(db_session, date(2027, 1, 1)) == 6  # lot 160 : + 2 « Côté agences »
    assert await journal.ensure_month(db_session, date(2027, 1, 1)) == 0  # une seule fois
    rows = (await db_session.execute(select(JournalArticle).where(JournalArticle.kind != "AGENCES")
                                     .order_by(JournalArticle.publish_on))).scalars().all()
    assert [(a.publish_on.day, a.kind, a.topic) for a in rows] == [(5, "PRIX", "lyon"), (12, "GUIDE", "frais-de-notaire"),
                                                                   (19, "PRIX", "rennes"), (26, "QUARTIER", "lyon-4e")]
    assert rows[3].title.startswith("Vivre à la Croix-Rousse") and rows[3].city == "lyon"
    assert all(a.status == "PLANNED" for a in rows) and rows[0].slug == "prix-immobilier-lyon-janvier-2027"
    await journal.ensure_month(db_session, date(2027, 2, 1))
    feb = (await db_session.execute(select(JournalArticle).where(JournalArticle.publish_on >= date(2027, 2, 1),
                                                                 JournalArticle.kind != "AGENCES")
                                    .order_by(JournalArticle.publish_on))).scalars().all()
    assert feb[1].topic == "choisir-agence" and feb[3].topic == "rennes-35000"  # lot 160 : nouveau guide en 2e
    for m in range(3, 15):  # un an plus tard, le guide revient avec une adresse différente
        await journal.ensure_month(db_session, date(2027 + (m > 12), (m - 1) % 12 + 1, 1))
    slugs = (await db_session.execute(select(JournalArticle.slug).where(JournalArticle.topic == "frais-de-notaire"))).scalars().all()
    assert sorted(slugs) == ["guide-frais-de-notaire", "guide-frais-de-notaire-2"]


# --- Chiffres DVF et vérifications ----------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_city_facts_are_computed_from_dvf(db_session):
    assert await journal.city_facts(db_session, "lyon") is None  # DVF pas chargé
    await dvf(db_session)
    facts = await journal.city_facts(db_session, "lyon")
    third = next(z for z in facts["zones"] if z["slug"] == "lyon-3e")
    assert third["apt"] == {"median": 5100, "count": 12} and third["trend"] == 13.3
    assert third["house"] == {"median": 6000, "count": 5} and third["small"]["median"] == 5000 and third["large"]["median"] == 5200
    assert next(z for z in facts["zones"] if z["slug"] == "lyon-1er")["apt"] is None  # moins de 5 ventes : rien
    sixth = next(z for z in facts["zones"] if z["slug"] == "lyon-6e")
    assert sixth["apt"]["median"] == 6500 and "trend" not in sixth  # 4 ventes l'an d'avant : pas d'évolution
    assert facts["period"]["label"] == "de août 2025 à août 2026" or "2026" in facts["period"]["label"]
    lines = journal.facts_lines(facts)
    assert "Lyon 3e — appartements : prix médian 5 100 €/m² (12 ventes)" in lines
    assert "Lyon 3e — évolution du prix médian des appartements en un an : +13,3 %" in lines
    assert journal.zone_facts(facts, "lyon-3e")["zone"]["slug"] == "lyon-3e" and journal.zone_facts(facts, "x") is None


def test_body_is_escaped():
    from app.services.immo100_journal_pages import render_body

    html = render_body("## Titre & co\n\nPrix <b>bas</b> & **haut**\n\n- un\n- deux")
    assert html == ('<h2 class="d">Titre &amp; co</h2><p>Prix &lt;b&gt;bas&lt;/b&gt; &amp; <strong>haut</strong></p>'
                    "<ul><li>un</li><li>deux</li></ul>")


def test_numbers_in_text_skip_arrondissements():
    assert journal.numbers_in("Le 3e et le 1er : 4 850 €/m², soit +2,4 % sur 12 mois (35000).") == ["4850", "2,4", "12", "35000"]
    assert journal.numbers_in("5\u202f100 €") == ["5100"]


@pytest.mark.asyncio
async def test_checks_flag_invented_numbers_forecasts_and_links(db_session):
    await dvf(db_session)
    a = JournalArticle(slug="x", kind="PRIX", topic="lyon", city="lyon", publish_on=date(2027, 1, 5), title="Prix à Lyon",
                       facts=await journal.city_facts(db_session, "lyon"), social=["a", "b"],
                       body="À Lyon 3e, 5 100 €/m² et +13,3 % en un an, sur 12 ventes. " + "Mot " * 400)
    checks = journal.run_checks(a)
    assert {"level": "ok", "text": "Chaque chiffre du texte vient du calcul DVF (3 sur 3)."} in checks
    assert not journal.has_warnings(a.__class__(checks=checks))
    a.body += " Le prix atteint 7 300 €/m² et les prix vont sans doute remonter. Investir ici : voir www.exemple.fr"
    texts = [c["text"] for c in journal.run_checks(a) if c["level"] == "warn"]
    assert any("7300" in t for t in texts) and any(t.startswith("prévision") for t in texts)
    assert any(t.startswith("conseil d'investissement") for t in texts) and any(t.startswith("lien") for t in texts)
    guide = JournalArticle(slug="g", kind="GUIDE", topic="frais-de-notaire", publish_on=date(2027, 1, 12), title="Guide",
                           body="Mot " * 400, social=["a"])
    texts = [c["text"] for c in journal.run_checks(guide) if c["level"] == "warn"]
    assert any("sources officielles" in t for t in texts) and any("2 textes" in t for t in texts)


# --- Brouillon et publication ---------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_draft_is_prepared_ten_days_before_with_dvf_figures(db_session, mails):
    await dvf(db_session)
    write = writer_returning(draft_from())
    now = datetime(2026, 12, 26, 9, 0, tzinfo=UTC)  # 10 jours avant le mardi 5 janvier
    report = await journal.run(db_session, now, writer=write)
    assert report["created"] == 6 and report["drafted"] == 1 and report["published"] == 0  # lot 160 : + 2 jeudis
    a = (await db_session.execute(select(JournalArticle).where(JournalArticle.publish_on == date(2027, 1, 5)))).scalar_one()
    assert a.status == "DRAFT" and a.version == 1 and a.ai_tokens == 1200 and a.facts["city"] == "lyon"
    assert "5 100 €/m² (12 ventes)" in write.calls[0] and "Recopie chaque chiffre" in journal.SYSTEM
    assert a.sources == [{"label": "service-public.fr", "url": "https://www.service-public.fr"}]  # source inventée écartée
    assert len(a.social) == 2 and len(a.key_points) == 3
    assert mails[-1]["to"] == get_settings().immo100_notify_email and "Brouillon à relire" in mails[-1]["subject"]
    others = (await db_session.execute(select(JournalArticle).where(JournalArticle.status == "PLANNED"))).scalars().all()
    assert len(others) == 5  # les autres sujets attendent leur tour (dont les 2 « Côté agences »)


@pytest.mark.asyncio
async def test_failed_draft_waits_six_hours_before_retrying(db_session, mails):
    async def broken(prompt):
        return None, 0, "L'IA n'a pas répondu (Timeout)."
    now = datetime(2026, 12, 26, 9, 0, tzinfo=UTC)
    await journal.run(db_session, now, writer=broken)
    a = (await db_session.execute(select(JournalArticle).where(JournalArticle.publish_on == date(2027, 1, 5)))).scalar_one()
    assert a.status == "PLANNED" and a.draft_error == "L'IA n'a pas répondu (Timeout)."
    write = writer_returning(draft_from())
    assert (await journal.run(db_session, now + timedelta(hours=5), writer=write))["drafted"] == 0
    assert (await journal.run(db_session, now + timedelta(hours=7), writer=write))["drafted"] == 1
    short = writer_returning(draft_from(body="trop court"))
    b = (await db_session.execute(select(JournalArticle).where(JournalArticle.publish_on == date(2027, 1, 12)))).scalar_one()
    assert await journal.prepare_draft(db_session, b, now, short) is False and b.status == "PLANNED"


@pytest.mark.asyncio
async def test_no_ai_key_no_draft(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "mistral_api_key", "")
    raw, tokens, error = await journal.ai_write("x")
    assert raw is None and tokens == 0 and "IA non configurée" in error


@pytest.mark.asyncio
async def test_only_validated_articles_are_published_tuesday_at_8_paris(db_session, mails):
    await journal.ensure_month(db_session, date(2027, 1, 1))
    rows = (await db_session.execute(select(JournalArticle).order_by(JournalArticle.publish_on))).scalars().all()
    for a in rows[:2]:
        journal.apply_draft(a, draft_from())
        a.status = "DRAFT"
    rows[0].status = "VALIDATED"
    await db_session.commit()
    assert await journal.publish_due(db_session, datetime(2027, 1, 5, 6, 59, tzinfo=UTC)) == 0  # 7 h 59 à Paris
    assert await journal.publish_due(db_session, datetime(2027, 1, 5, 7, 0, tzinfo=UTC)) == 1   # 8 h à Paris
    await db_session.refresh(rows[0])
    assert rows[0].status == "PUBLISHED" and rows[0].published_at is not None
    report = await journal.run(db_session, datetime(2027, 1, 13, 9, 0, tzinfo=UTC), writer=writer_returning(draft_from()))
    await db_session.refresh(rows[1])
    assert rows[1].status == "DRAFT"  # jamais publié sans validation, même en retard
    assert report["reminded"] >= 1 and any("À valider avant" in m["subject"] for m in mails)


# --- Pages publiques ----------------------------------------------------------------------------------------------

async def published_prix(db_session):
    await dvf(db_session)
    await journal.ensure_month(db_session, date(2027, 1, 1))
    a = (await db_session.execute(select(JournalArticle).where(JournalArticle.publish_on == date(2027, 1, 5)))).scalar_one()
    a.facts = await journal.city_facts(db_session, "lyon")
    journal.apply_draft(a, draft_from(body=draft_from()["body"] + "\n\n- Point <script>alert(1)</script>\n- **Gras**"))
    a.status, a.published_at = "PUBLISHED", datetime(2027, 1, 5, 7, 2, tzinfo=UTC)
    await db_session.commit()
    return a


@pytest.mark.asyncio
async def test_public_journal_pages(client, db_session):
    a = await published_prix(db_session)
    index = await client.get("/immo100/journal/")
    assert index.status_code == 200 and "Le journal Immo100" in index.text and a.title in index.text
    assert "Vivre à la Croix-Rousse" not in index.text  # pas encore publié
    page = await client.get(f"/immo100/journal/{a.slug}/")
    html = page.text
    assert page.status_code == 200 and "5 100 €/m²" in html and "6 500 €/m²" in html and "Ce n'est pas une estimation." in html
    assert "En un an" in html and journal.fmt_pct(a.facts["all"]["trend"]) in html  # toute la ville
    assert "<script>alert" not in html and "Point alert(1)" in html and "<strong>Gras</strong>" in html and "<h2 class=\"d\">Ce que montrent les ventes</h2>" in html
    assert "intelligence artificielle" not in html and " IA" not in html  # décision du 21/12 : pas de mention
    assert '"@type": "Article"' in html and f"journal/partage/{a.slug}-1.png" in html
    assert 'href="https://www.service-public.fr"' in html and "Trouver une agence" in html
    draft = (await db_session.execute(select(JournalArticle).where(JournalArticle.status != "PUBLISHED"))).scalars().first()
    assert (await client.get(f"/immo100/journal/{draft.slug}/")).status_code == 404
    assert (await client.get(f"/immo100/journal/partage/{draft.slug}-1.png")).status_code == 404
    for n in (1, 2):
        img = await client.get(f"/immo100/journal/partage/{a.slug}-{n}.png")
        assert img.status_code == 200 and img.headers["content-type"] == "image/png" and img.content[:4] == b"\x89PNG"
    assert (await client.get(f"/immo100/journal/partage/{a.slug}-3.png")).status_code == 404
    rss = await client.get("/immo100/journal/rss.xml")
    assert rss.status_code == 200 and a.title.replace("'", "'") in rss.text and "<rss" in rss.text
    sitemap = (await client.get("/immo100/sitemap.xml")).text
    assert f"/journal/{a.slug}/" in sitemap and f"/journal/{draft.slug}/" not in sitemap
    assert "Le journal</a>" in (await client.get("/immo100/")).text
    guides = (await client.get("/immo100/journal/?rubrique=guides")).text
    assert a.title not in guides and 'aria-current=page>Guides' in guides


@pytest.mark.asyncio
async def test_share_images_are_1080_squares(db_session):
    from PIL import Image

    a = await published_prix(db_session)
    guide = JournalArticle(slug="g", kind="GUIDE", topic="frais-de-notaire", publish_on=date(2027, 1, 12),
                           title="Frais de notaire : combien prévoir pour un achat", key_points=["Un", "Deux", "Trois"])
    for article in (a, guide):
        for n in (1, 2):
            assert Image.open(io.BytesIO(immo100_journal_images.render(article, n, "immo100.fr"))).size == (1080, 1080)


# --- Naomy -------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_naomy_gets_two_posts_per_article_with_a_signed_request(client, db_session, monkeypatch):
    a = await published_prix(db_session)
    monkeypatch.setattr(get_settings(), "naomy_platform_secret", "secret-de-test")
    monkeypatch.setattr(journal, "today_paris", lambda now=None: date(2027, 1, 6))
    assert (await client.get("/api/v1/immo100/journal/partages")).status_code == 401
    stamp = str(int(datetime.now(UTC).timestamp()))
    bad = {"X-Platform-Timestamp": stamp, "X-Platform-Signature": naomy_bridge.sign("autre", stamp, b"")}
    assert (await client.get("/api/v1/immo100/journal/partages", headers=bad)).status_code == 401
    ok = {"X-Platform-Timestamp": stamp, "X-Platform-Signature": naomy_bridge.sign("secret-de-test", stamp, b"")}
    posts = (await client.get("/api/v1/immo100/journal/partages", headers=ok)).json()["publications"]
    assert [p["numero"] for p in posts] == [1, 2]
    assert posts[0]["publier_le"] == "2027-01-05T09:00:00+01:00" and posts[1]["publier_le"] == "2027-01-08T12:00:00+01:00"
    assert posts[0]["texte"] == a.social[0] and posts[1]["image"].endswith(f"journal/partage/{a.slug}-2.png")
    assert posts[0]["article"]["lien"] == immo100.url(f"journal/{a.slug}/")


# --- Super Admin -------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_superadmin_reviews_edits_validates_and_unpublishes(client, db_session, mails, monkeypatch):
    from app.workers import immo100 as worker

    queued = []
    monkeypatch.setattr(worker.journal_draft_task, "delay", lambda article_id: queued.append(article_id))
    monkeypatch.setattr(journal, "today_paris", lambda now=None: date(2026, 12, 26))
    reader, sales = await member(db_session, "READONLY"), await member(db_session, "SALES")
    month = (await client.get("/api/v1/superadmin/immo100/journal", headers=reader)).json()
    assert month["month"] == "2027-01" and month["label"] == "Janvier 2027" and len(month["rows"]) == 6 and month["prev"] is None
    first = month["rows"][0]
    assert first["status"] == "PLANNED" and first["kind_label"] == "Prix des quartiers"
    assert (await client.put(f"/api/v1/superadmin/immo100/journal/{first['id']}", headers=sales,
                             json={"title": "x", "body": "y" * 300})).status_code == 409
    a = await db_session.get(JournalArticle, uuid.UUID(first["id"]))
    journal.apply_draft(a, draft_from())
    a.status, a.checks = "DRAFT", journal.run_checks(a)
    await db_session.commit()
    full = (await client.get(f"/api/v1/superadmin/immo100/journal/{a.id}", headers=reader)).json()
    assert full["body"].startswith("## Ce que montrent") and len(full["post_times"]) == 2
    assert (await client.post(f"/api/v1/superadmin/immo100/journal/{a.id}/validate", headers=reader)).status_code == 403
    edit = {"title": "Prix à Lyon, quartier par quartier", "summary": "Chapeau", "body": draft_from()["body"] + " Les prix vont remonter.",
            "key_points": ["A", "B", "C"], "social": ["Un", "Deux"]}
    saved = (await client.put(f"/api/v1/superadmin/immo100/journal/{a.id}", headers=sales, json=edit)).json()
    assert saved["title"] == edit["title"] and any(c["text"].startswith("prévision") for c in saved["checks"])
    assert (await client.put(f"/api/v1/superadmin/immo100/journal/{a.id}", headers=sales, json={**edit, "body": "court"})).status_code == 422
    preview = await client.get(f"/api/v1/superadmin/immo100/journal/{a.id}/preview", headers=reader)
    assert preview.status_code == 200 and "Aperçu : cet article n'est pas publié." in preview.text and "noindex" in preview.text
    img = await client.get(f"/api/v1/superadmin/immo100/journal/{a.id}/image/2", headers=reader)
    assert img.status_code == 200 and img.content[:4] == b"\x89PNG"
    valid = (await client.post(f"/api/v1/superadmin/immo100/journal/{a.id}/validate", headers=sales)).json()
    assert valid["status"] == "VALIDATED" and valid["validated_by"] == "Awa Koné"  # le 5 janvier n'est pas encore là
    assert (await client.post(f"/api/v1/superadmin/immo100/journal/{a.id}/validate", headers=sales)).status_code == 409
    back = (await client.post(f"/api/v1/superadmin/immo100/journal/{a.id}/unpublish", headers=sales)).json()
    assert back["status"] == "DRAFT"
    again = (await client.post(f"/api/v1/superadmin/immo100/journal/{a.id}/regenerate", headers=sales,
                               json={"instruction": "Plus court, insister sur les petites surfaces"})).json()
    assert again["status"] == "PLANNED" and queued == [str(a.id)]
    await db_session.refresh(a)
    assert a.instruction == "Plus court, insister sur les petites surfaces"
    assert "Consigne de la rédaction pour cette nouvelle version : Plus court" in journal.build_prompt(a)


@pytest.mark.asyncio
async def test_late_validation_publishes_at_once(client, db_session, mails):
    sales = await member(db_session, "SALES")
    await journal.ensure_month(db_session, date(2027, 1, 1))
    a = (await db_session.execute(select(JournalArticle).order_by(JournalArticle.publish_on))).scalars().first()
    journal.apply_draft(a, draft_from())
    a.status, a.publish_on = "DRAFT", date(2026, 12, 1)  # date passée
    await db_session.commit()
    r = (await client.post(f"/api/v1/superadmin/immo100/journal/{a.id}/validate", headers=sales)).json()
    assert r["status"] == "PUBLISHED" and r["url"].endswith(f"journal/{a.slug}/")
    assert (await client.post(f"/api/v1/superadmin/immo100/journal/{a.id}/regenerate", headers=sales, json={})).status_code == 409


def test_screens_are_wired():
    sa = (ROOT / "static" / "superadmin" / "index.html").read_text()
    assert 'data-section="journal"' in sa and 'id="journal-section"' in sa and 'journal: "Immo100 · Journal"' in sa
    assert 'journal: "prospects.view"' in sa and 'if (name === "journal") loadJournal();' in sa
    assert "openJournal(${jsArg(a.id)})" in sa and "/image/${n}" in sa and 'id="j-instruction"' in sa
    worker = (ROOT / "workers" / "celery_app.py").read_text()
    assert '"app.workers.immo100.journal_task"' in worker and "crontab(minute=2)" in worker


def test_celery_transport_is_pinned_to_a_version_that_works_with_redis_5():
    """Lot 142 b — kombu 5.7 exige redis-py 6.1 : le worker ne démarrait plus après une reconstruction de l'image."""
    lines = {line.split("==")[0]: line.split("==")[1] for line in (ROOT.parent / "requirements.txt").read_text().splitlines()
             if "==" in line and not line.startswith("#")}
    assert lines["kombu"] == "5.5.4" and lines["redis"] == "5.2.1" and lines["celery"] == "5.4.0"
