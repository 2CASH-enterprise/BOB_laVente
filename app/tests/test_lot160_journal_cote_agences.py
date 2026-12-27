"""Lot 160 (27/12, maquette « Lot L » validée par Thérèse) — rubrique « Côté agences » du journal Immo100 : 2 articles
par mois (1er et 3e jeudis) en plus des 4 du mardi ; nouveau guide « Comment choisir une bonne agence immobilière » ;
article « Réformes 2027 » écrit seulement à partir de la liste donnée par la rédaction."""
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from app.models.immo100 import JournalArticle
from app.services import immo100, immo100_journal as journal, immo100_journal_pages as jpages
from app.tests.test_lot142_journal_immo100 import draft_from, mails, member, writer_returning  # noqa: F401


def test_thursdays():
    assert [d.day for d in journal.weekdays(2027, 1, 3)] == [7, 14, 21, 28]
    assert [d.day for d in journal.weekdays(2027, 4, 3)] == [1, 8, 15, 22, 29]


@pytest.mark.asyncio
async def test_two_agency_articles_a_month_in_rotation(db_session):
    assert await journal.ensure_month(db_session, date(2027, 1, 1)) == 6
    rows = (await db_session.execute(select(JournalArticle).where(JournalArticle.kind == "AGENCES")
                                     .order_by(JournalArticle.publish_on))).scalars().all()
    assert [(a.publish_on, a.topic) for a in rows] == [(date(2027, 1, 7), "defi-2027"), (date(2027, 1, 21), "independantes-reseaux")]
    assert rows[0].title == "Agences immobilières : quel est votre principal défi en 2027 ?" and rows[0].city is None
    assert rows[0].slug == "agences-defi-2027" and rows[0].status == "PLANNED"
    for m in range(2, 6):
        await journal.ensure_month(db_session, date(2027, m, 1))
    topics = [a.topic for a in (await db_session.execute(select(JournalArticle).where(JournalArticle.kind == "AGENCES")
                                                         .order_by(JournalArticle.publish_on))).scalars()]
    assert topics == [code for code, _ in journal.AGENCY_TOPICS]  # les 10 sujets en 5 mois, chacun une fois


@pytest.mark.asyncio
async def test_existing_month_gets_its_thursdays_without_moving_anything(db_session):
    """Sur le serveur, janvier existe déjà (4 articles) : les 2 jeudis s'ajoutent, rien d'autre ne bouge."""
    for day, kind, topic in ((5, "PRIX", "lyon"), (12, "GUIDE", "frais-de-notaire"), (19, "PRIX", "rennes"), (26, "QUARTIER", "lyon-4e")):
        db_session.add(JournalArticle(slug=f"x-{day}", kind=kind, topic=topic, publish_on=date(2027, 1, day), status="PLANNED", title="x"))
    await db_session.commit()
    assert await journal.ensure_month(db_session, date(2027, 1, 1)) == 2
    assert await journal.ensure_month(db_session, date(2027, 1, 1)) == 0
    days = [a.publish_on.day for a in (await db_session.execute(select(JournalArticle).order_by(JournalArticle.publish_on))).scalars()]
    assert days == [5, 7, 12, 19, 21, 26]


@pytest.mark.asyncio
async def test_agency_prompt_and_checks(db_session, mails):
    await journal.ensure_month(db_session, date(2027, 1, 1))
    a = (await db_session.execute(select(JournalArticle).where(JournalArticle.topic == "erreurs-visibilite"))).scalar_one_or_none()
    a = a or await journal.add_article(db_session, "AGENCES", "erreurs-visibilite", date(2027, 1, 14), today=date(2026, 12, 27))
    prompt = journal.build_prompt(a)
    assert "pour les professionnels" in prompt and "Aucune statistique" in prompt and "« ## Et vous ? »" in prompt
    assert "agent commercial" in prompt and "Aucun nom de réseau" in prompt and "Page Facebook d'Immo100" in prompt
    body = ("## Cinq erreurs\n\n" + "Une fiche sans horaires ni barème décourage les vendeurs. " * 40 +
            "\n\nSelon une étude, 73 % des agences Orpi oublient leurs horaires. Un bon agent commercial le sait.")
    write = writer_returning(draft_from(title="Les 5 erreurs qui nuisent à la visibilité digitale d'une agence", body=body))
    assert await journal.prepare_draft(db_session, a, datetime(2027, 1, 1, 9, 0, tzinfo=UTC), writer=write)
    texts = [c["text"] for c in a.checks if c["level"] == "warn"]
    assert any("Chiffres à vérifier" in t and "73" in t and "5" not in t.split(":", 1)[1].split(",") for t in texts)
    assert any("Orpi" in t for t in texts) and any("agent commercial" in t for t in texts)


@pytest.mark.asyncio
async def test_reforms_article_waits_for_the_list(db_session, mails):
    a = await journal.add_article(db_session, "AGENCES", "reformes-2027", date(2027, 1, 14), today=date(2026, 12, 27))
    write = writer_returning(draft_from())
    now = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)
    assert not await journal.prepare_draft(db_session, a, now, writer=write)
    assert write.calls == [] and a.status == "PLANNED" and a.draft_error == journal.LIST_WAITING  # aucune IA sans liste
    assert "Liste des réformes à donner" in mails[-1]["subject"]
    count = len(mails)
    assert not await journal.prepare_draft(db_session, a, now, writer=write)
    assert len(mails) == count  # prévenue une seule fois
    a.instruction = "Exemple de réforme — en vigueur le 1er juillet 2027 — source : legifrance.gouv.fr"
    assert await journal.prepare_draft(db_session, a, now, writer=write)
    assert "UNIQUEMENT à partir des réformes listées" in write.calls[0] and "Exemple de réforme" in write.calls[0]
    assert any("Réformes : vérifiez chaque mesure" in c["text"] for c in a.checks)


@pytest.mark.asyncio
async def test_public_pages_and_feeds(client, db_session):
    a = JournalArticle(slug="agences-independantes-reseaux", kind="AGENCES", topic="independantes-reseaux",
                       publish_on=date(2026, 12, 24), status="PUBLISHED", title="Les agences indépendantes peuvent-elles rivaliser avec les grands réseaux ?",
                       summary="Ce que les réseaux apportent.", body="## Et vous ?\n\n" + "Texte. " * 100, social=["Un", "Deux"],
                       published_at=datetime(2026, 12, 24, 7, 0, tzinfo=UTC))
    db_session.add(a)
    await db_session.commit()
    index = (await client.get("/immo100/journal/?rubrique=agences")).text
    assert "Côté agences" in index and a.title in index and "?rubrique=agences" in index
    home = (await client.get("/immo100/journal/")).text
    assert "une rubrique pour les agences" in home and '?rubrique=agences">Côté agences</a>' in home
    page = (await client.get(f"/immo100/journal/{a.slug}/")).text
    assert "Vous êtes une agence ?" in page and f'href="{immo100.url("agences/")}"' in page and "Réagir sur Facebook" in page
    assert journal.for_place([a], "lyon", None) == [] and journal.for_place([a], None, None) == [a]  # jamais chez une agence
    assert jpages.FILTER_KIND["agences"] == "AGENCES"


@pytest.mark.asyncio
async def test_superadmin_subjects_and_reform_flag(client, db_session):
    h = await member(db_session, "SALES")
    s = (await client.get("/api/v1/superadmin/immo100/journal/subjects", headers=h)).json()
    assert [x["code"] for x in s["AGENCES"]][:2] == ["defi-2027", "independantes-reseaux"]
    assert any(x["code"] == "choisir-agence" for x in s["GUIDE"])
    r = await client.post("/api/v1/superadmin/immo100/journal", headers=h,
                          json={"kind": "AGENCES", "topic": "reformes-2027", "publish_on": s["min"]})
    assert r.status_code == 201 and r.json()["needs_list"] is True
    html = open("app/static/superadmin/index.html", encoding="utf-8").read()
    assert 'radio("AGENCES", "Côté agences", false)' in html and "Donner la liste des réformes" in html
