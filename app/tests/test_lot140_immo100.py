"""
Lot 140 (20/12, validé par Thérèse) — Immo100, l'annuaire des agences immobilières : import Sirene (Lyon, Rennes ;
sans entrepreneurs individuels ni diffusion partielle), pages publiques, fiche non revendiquée joignable (formulaire)
ou non joignable (agences proches), une demande transmise gratuitement par mois, e-mail seul, vendeurs jamais
transmis, contacts trouvés sur le site de l'agence et validés dans le Super Admin, signalements et retrait.
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_superadmin_access_token, hash_password
from app.models.immo100 import DirectoryAgency, DirectoryImport, DirectoryReport, DirectoryRequest
from app.models.pige import DvfDepartment, DvfSale
from app.models.superadmin_user import SuperAdminUser
from app.services import email_service, immo100, immo100_contacts, immo100_pages, immo100_sirene
from app.services.immo100_sirene import parse

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
BROWSER = {"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"}


@pytest.fixture(autouse=True)
def _fresh_cache():
    immo100._PRICE_CACHE.clear()
    yield
    immo100._PRICE_CACHE.clear()


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw) or True)
    return sent


def etab(siret="12345678900011", *, unit=None, period=None, address=None, diffusion="O"):
    return {
        "siren": siret[:9], "siret": siret, "statutDiffusionEtablissement": diffusion,
        "dateCreationEtablissement": "2012-05-03",
        "uniteLegale": {"statutDiffusionUniteLegale": "O", "categorieJuridiqueUniteLegale": "5499",
                        "denominationUniteLegale": "LUMIERE IMMOBILIER", **(unit or {})},
        "adresseEtablissement": {"numeroVoieEtablissement": "12", "typeVoieEtablissement": "AV",
                                 "libelleVoieEtablissement": "FELIX FAURE", "codePostalEtablissement": "69003",
                                 "libelleCommuneEtablissement": "LYON 3E ARRONDISSEMENT", "codeCommuneEtablissement": "69383",
                                 "coordonneeLambertAbscisseEtablissement": "843000.5",
                                 "coordonneeLambertOrdonneeEtablissement": "6519000.1", **(address or {})},
        "periodesEtablissement": [{"dateFin": None, "etatAdministratifEtablissement": "A",
                                   "activitePrincipaleEtablissement": "68.31Z", "enseigne1Etablissement": None,
                                   **(period or {})}],
    }


async def agency(db, name="Lumière Immobilier", siret=None, *, city="lyon", zone="lyon-3e", email=None,
                 status="TODO", x=843000.0, y=6519000.0, **extra):
    siret = siret or f"{uuid.uuid4().int % 10 ** 14:014d}"
    a = DirectoryAgency(siret=siret, siren=siret[:9], slug=immo100_sirene.slug_for(name, siret), name=name,
                        legal_name=f"{name} SARL", city=city, zone=zone, postal_code="69003", commune="Lyon 3e",
                        address="12 avenue Félix Faure", seen_at=NOW, opt_out_token=uuid.uuid4().hex,
                        contact_status=status, contact_email=email, lambert_x=x, lambert_y=y,
                        created_on=date(2012, 5, 3), **extra)
    db.add(a)
    await db.commit()
    return a


async def member(db, *roles):
    m = SuperAdminUser(email=f"{uuid.uuid4().hex[:8]}@agencai.ci", full_name="Awa Koné",
                       hashed_password=hash_password("motdepasse-123"), roles=list(roles), active=True)
    db.add(m)
    await db.commit()
    return {"Authorization": f"Bearer {create_superadmin_access_token(m.id)}"}


# --- Import Sirene ------------------------------------------------------------------------------------------------

def test_parse_keeps_a_company_and_formats_it():
    reason, data = parse(etab(period={"enseigne1Etablissement": "LUMIERE IMMO CONFLUENCE"}), "lyon")
    assert reason == "ok"
    assert data["name"] == "Lumiere Immo Confluence" and data["legal_name"] == "Lumiere Immobilier"
    assert data["address"] == "12 avenue Felix Faure" and data["zone"] == "lyon-3e" and data["postal_code"] == "69003"
    assert data["commune"] == "Lyon" and data["created_on"] == date(2012, 5, 3)
    assert data["naf"] == "68.31Z" and data["lambert_x"] == 843000.5 and data["siren"] == "123456789"


def test_parse_never_keeps_sole_traders_or_restricted_units():
    assert parse(etab(unit={"categorieJuridiqueUniteLegale": "1000"}), "lyon") == ("individual", None)
    assert parse(etab(diffusion="P"), "lyon") == ("partial", None)
    assert parse(etab(unit={"statutDiffusionUniteLegale": "P"}), "lyon") == ("partial", None)
    assert parse(etab(period={"etatAdministratifEtablissement": "F"}), "lyon")[0] == "closed"


def test_zones_of_lyon_and_rennes():
    assert immo100_sirene.zone_of("lyon", "69381", "69001") == "lyon-1er"
    assert immo100_sirene.zone_of("lyon", "69389", "69009") == "lyon-9e"
    assert immo100_sirene.zone_of("rennes", "35238", "35200") == "rennes-35200"
    assert immo100_sirene.zone_of("rennes", "35238", "35043") is None  # CEDEX : la ville seulement
    assert immo100_sirene.all_zones()["lyon-3e"]["postal_code"] == "69003"


def test_query_covers_both_naf_codes_and_every_commune():
    q = immo100_sirene.query_for("lyon")
    assert "68.31Z" in q and "68.31Y" in q and "etatAdministratifEtablissement:A" in q
    assert all(f"codeCommuneEtablissement:6938{n}" in q for n in range(1, 10))
    assert "codeCommuneEtablissement:35238" in immo100_sirene.query_for("rennes")


def test_nice_name():
    assert immo100_sirene.nice_name("AGENCE DE LA GARE SARL") == "Agence de la Gare SARL"
    assert immo100_sirene.nice_name("L'ADRESSE IMMOBILIER") == "L'Adresse Immobilier"
    assert immo100_sirene.nice_name("AGENCE D'ORSAY") == "Agence d'Orsay"
    assert immo100_sirene.nice_name("Déjà Bien Écrit") == "Déjà Bien Écrit"


@pytest.mark.asyncio
async def test_fetch_follows_the_cursor():
    calls = []

    async def fetch(params):
        calls.append(params["curseur"])
        nxt = {"*": "A", "A": "B", "B": "B"}[params["curseur"]]
        return {"header": {"curseurSuivant": nxt}, "etablissements": [etab(f"1234567890{len(calls):04d}")]}

    async def no_pause(_):
        return None

    rows = await immo100_sirene.fetch_city("lyon", fetch=fetch, pause=no_pause)
    assert calls == ["*", "A", "B"] and len(rows) == 3


@pytest.mark.asyncio
async def test_import_creates_updates_closes_and_keeps_removed(db_session):
    removed = await agency(db_session, "Ancienne Agence", "99999999900011", removed_at=NOW)
    gone = await agency(db_session, "Agence Fermée", "88888888800011")
    rows = [etab("12345678900011"), etab("12345678900029", unit={"categorieJuridiqueUniteLegale": "1000"}),
            etab("12345678900037", diffusion="P"), etab("99999999900011")]

    async def fetch(params):
        return {"header": {"curseurSuivant": params["curseur"]}, "etablissements": rows}

    run = await immo100_sirene.import_city(db_session, "lyon", now=NOW, fetch=fetch, pause=lambda _: None)
    assert (run.kept, run.created, run.closed, run.skipped_individual, run.skipped_partial) == (2, 1, 1, 1, 1)
    await db_session.refresh(gone)
    await db_session.refresh(removed)
    assert gone.closed_at is not None and removed.removed_at is not None and removed.closed_at is None
    new = (await db_session.execute(select(DirectoryAgency).where(DirectoryAgency.siret == "12345678900011"))).scalar_one()
    assert new.slug == "lumiere-immobilier-12345678900011" and len(new.opt_out_token) == 32
    assert new.contact_status == "TODO"


@pytest.mark.asyncio
async def test_import_error_keeps_the_directory(db_session):
    a = await agency(db_session)

    async def fetch(params):
        raise RuntimeError("quota")

    run = await immo100_sirene.import_city(db_session, "lyon", now=NOW, fetch=fetch, pause=lambda _: None)
    await db_session.refresh(a)
    assert run.error.startswith("Import impossible") and a.closed_at is None


@pytest.mark.asyncio
async def test_no_insee_key_no_import(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_insee_api_key", "")
    assert await immo100_sirene.import_all(db_session) == []


# --- Contacts -----------------------------------------------------------------------------------------------------

def test_pick_site_skips_portals_and_needs_a_distinctive_word():
    results = [{"url": "https://www.seloger.com/agence/lumiere", "title": "Lumière Immobilier - SeLoger"},
               {"url": "https://www.facebook.com/lumiereimmo", "title": "Lumière Immo"},
               {"url": "https://www.lumiere-immo.fr/accueil", "title": "Accueil"}]
    assert immo100_contacts.pick_site(results, "Lumière Immobilier") == "https://lumiere-immo.fr/"
    assert immo100_contacts.pick_site(results[:2], "Lumière Immobilier") is None
    assert immo100_contacts.pick_site(results, "Agence Immobilière") is None  # nom trop commun : on ne devine pas


def test_normalize_site():
    assert immo100_contacts.normalize_site("www.lumiere-immo.fr/contact") == "https://lumiere-immo.fr/"
    assert immo100_contacts.normalize_site("https://www.leboncoin.fr/boutique/1") is None
    assert immo100_contacts.normalize_site("pas un site") is None


def test_emails_are_read_but_never_guessed():
    html = ('<a href="mailto:Contact@Lumiere-Immo.fr?subject=x">Écrire</a> paul.martin&#64;lumiere-immo.fr '
            'logo@2x.png noreply@sentry.io')
    assert immo100_contacts.emails_in(html) == ["contact@lumiere-immo.fr", "paul.martin@lumiere-immo.fr"]
    assert immo100_contacts.kind_of("contact@lumiere-immo.fr", "https://lumiere-immo.fr/") == "GENERIC"
    assert immo100_contacts.kind_of("paul.martin@lumiere-immo.fr", "https://lumiere-immo.fr/") == "NOMINATIVE"
    assert immo100_contacts.choose(["paul.martin@lumiere-immo.fr", "lumiere@gmail.com", "agence@lumiere-immo.fr"],
                                   "https://lumiere-immo.fr/") == ("agence@lumiere-immo.fr", "GENERIC")


def pages_fetch(pages: dict):
    async def fetch(url):
        if url not in pages:
            return 404, ""
        return 200, pages[url]
    return fetch


@pytest.mark.asyncio
async def test_read_site_finds_the_contact_page():
    site = "https://lumiere-immo.fr/"
    fetch = pages_fetch({site: '<a href="/nous-contacter">Contact</a><a href="https://autre.fr/contact">x</a>',
                         "https://lumiere-immo.fr/nous-contacter": "Écrivez-nous : contact@lumiere-immo.fr"})
    r = await immo100_contacts.read_site(site, fetch=fetch)
    assert r == {"status": "PROPOSED", "kind": "GENERIC", "email": "contact@lumiere-immo.fr",
                 "source_url": "https://lumiere-immo.fr/nous-contacter", "note": None,
                 "phone": None, "phone_source_url": None}  # lot 163 : téléphone lu aussi


@pytest.mark.asyncio
async def test_read_site_respects_robots_and_forms():
    site = "https://lumiere-immo.fr/"
    blocked = pages_fetch({"https://lumiere-immo.fr/robots.txt": "User-agent: *\nDisallow: /", site: "contact@lumiere-immo.fr"})
    assert (await immo100_contacts.read_site(site, fetch=blocked))["status"] == "NO_EMAIL"
    form = pages_fetch({site: '<a href="/contact">Contact</a>',
                        "https://lumiere-immo.fr/contact": '<form><textarea name="message"></textarea></form>'})
    r = await immo100_contacts.read_site(site, fetch=form)
    assert (r["status"], r["kind"], r["email"]) == ("NO_EMAIL", "FORM", None)
    down = pages_fetch({})
    assert (await immo100_contacts.read_site(site, fetch=down))["note"].startswith("Site en erreur")


@pytest.mark.asyncio
async def test_batch_searches_within_the_monthly_cap_then_reads(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_search_monthly_cap", 2)
    a = await agency(db_session, "Lumière Immobilier")
    b = await agency(db_session, "Agence Introuvable Zorglub")
    c = await agency(db_session, "Troisième Maison")
    queries = []

    async def search(query):
        queries.append(query)
        if "Lumière" in query:
            return [{"url": "https://www.lumiere-immo.fr/", "title": "Lumière Immobilier Lyon"}]
        return [{"url": "https://www.seloger.com/x", "title": "Zorglub"}]

    fetch = pages_fetch({"https://lumiere-immo.fr/": "agence@lumiere-immo.fr"})
    result = await immo100_contacts.run_batch(db_session, now=NOW, search=search, fetch=fetch)
    assert result == {"searched": 2, "read": 1, "phones": 0} and len(queries) == 2
    for x in (a, b, c):
        await db_session.refresh(x)
    assert (a.website, a.contact_status, a.contact_email) == ("https://lumiere-immo.fr/", "PROPOSED", "agence@lumiere-immo.fr")
    assert (b.contact_status, b.contact_note) == ("NO_EMAIL", "Site de l'agence non trouvé")
    assert c.site_searched_at is None and c.contact_status == "TODO"  # plafond du mois atteint
    again = await immo100_contacts.run_batch(db_session, now=NOW, search=search, fetch=fetch)
    assert again == {"searched": 0, "read": 0, "phones": 0}


@pytest.mark.asyncio
async def test_batch_stops_when_the_search_fails(db_session):
    a = await agency(db_session)

    async def search(query):
        raise RuntimeError("panne")

    await immo100_contacts.run_batch(db_session, now=NOW, search=search, fetch=pages_fetch({}))
    await db_session.refresh(a)
    assert a.site_searched_at is None and a.contact_status == "TODO"


# --- Classement et pages ------------------------------------------------------------------------------------------

def test_ranking_puts_reachable_first_and_rotates_daily():
    items = [DirectoryAgency(siret=f"1000000000{i:04d}", contact_status="TODO") for i in range(20)]
    items[7].contact_status, items[7].contact_email = "VALIDATED", "contact@x.fr"
    day1, day2 = immo100.ranked(items, NOW), immo100.ranked(items, NOW + timedelta(days=1))
    assert day1[0] is items[7] and day2[0] is items[7]
    assert [a.siret for a in day1[1:]] != [a.siret for a in day2[1:]]
    assert immo100.ranked(items, NOW) == day1


@pytest.mark.asyncio
async def test_public_pages(client, db_session):
    a = await agency(db_session, "Lumière Immobilier")
    await agency(db_session, "Cabinet Saxe", email="contact@saxe.fr", status="VALIDATED")
    await agency(db_session, "Agence Fermée", closed_at=NOW)
    await agency(db_session, "Agence Retirée", removed_at=NOW)
    home = (await client.get("/immo100/")).text
    assert "Toutes les agences immobilières de votre ville." in home and "2 agences recensées" in home  # lot 140 b
    city = (await client.get("/immo100/agences-immobilieres/lyon/")).text
    assert "Agences immobilières à Lyon" in city and "Lumière Immobilier" in city and "Agence Fermée" not in city
    assert "Agence Retirée" not in city and "2 agences recensées, dont 1 reçoit les demandes sur Immo100" in city
    assert city.index("Cabinet Saxe") < city.index("Lumière Immobilier")
    assert 'rel="canonical" href="https://agenc-ai.com/immo100/agences-immobilieres/lyon/"' in city
    zone = await client.get("/immo100/agences-immobilieres/lyon-3e/")
    assert zone.status_code == 200 and "Agences immobilières à Lyon 3e" in zone.text
    assert (await client.get("/immo100/agences-immobilieres/marseille/")).status_code == 404
    ranking = (await client.get("/immo100/classement/")).text
    assert "aucune agence ne paie" in ranking.lower() and "L111-7" in ranking
    sitemap = (await client.get("/immo100/sitemap.xml")).text
    assert immo100.agency_url(a) in sitemap and "agence-retiree" not in sitemap and "lyon-9e" in sitemap


@pytest.mark.asyncio
async def test_zone_page_shows_dvf_median_not_an_estimate(client, db_session):
    db_session.add(DvfDepartment(code="69", loaded_at=NOW, sales=6))
    for i, price in enumerate((200000, 250000, 300000, 210000, 260000)):
        db_session.add(DvfSale(department="69", postal_code="69003", sold_on=date(2026, 3, 1 + i),
                               property_type="APPARTEMENT", surface=50, price=Decimal(price)))
    for i in range(4):  # 4 ventes de maisons : trop peu, rien n'est affiché
        db_session.add(DvfSale(department="69", postal_code="69003", sold_on=date(2026, 4, 1 + i),
                               property_type="MAISON", surface=100, price=Decimal(500000)))
    await db_session.commit()
    page = (await client.get("/immo100/agences-immobilieres/lyon-3e/")).text
    assert "5 000 €/m²" in page and "5 ventes" in page and "pas une estimation" in page
    assert "maisons vendus" not in page  # moins de 5 ventes : rien


@pytest.mark.asyncio
async def test_unreachable_fiche_shows_nearby_reachable_agencies(client, db_session):
    a = await agency(db_session, "Lumière Immobilier")
    await agency(db_session, "Cabinet Saxe", email="contact@saxe.fr", status="VALIDATED", x=843600.0)
    await agency(db_session, "Agence Lointaine", email="contact@loin.fr", status="VALIDATED", x=850000.0)
    await agency(db_session, "Agence Muette")
    page = (await client.get(f"/immo100/agence/{a.slug}/", headers=BROWSER)).text
    assert "pas encore joignable via Immo100" in page and 'id="ask"' not in page
    assert page.index("Cabinet Saxe") < page.index("Agence Lointaine") and "Agence Muette" not in page
    assert "600 m" in page and "Fiche non revendiquée" in page and "Données Sirene (Insee)" in page
    assert "C'est mon agence" in page and "Signaler une erreur ou demander le retrait" in page
    assert '"@type": "RealEstateAgent"' in page and "Lumière Immobilier SARL" in page


@pytest.mark.asyncio
async def test_reachable_fiche_has_the_form_and_counts_real_views(client, db_session):
    a = await agency(db_session, email="contact@lumiere-immo.fr", status="VALIDATED")
    page = (await client.get(f"/immo100/agence/{a.slug}/", headers=BROWSER)).text
    assert 'id="ask"' in page and "pour cette demande seulement" in page and "contact@lumiere-immo.fr" not in page
    await client.get(f"/immo100/agence/{a.slug}/", headers={"user-agent": "Googlebot/2.1"})
    await db_session.refresh(a)
    assert a.views_total == 1 and a.views_month_count == 1


@pytest.mark.asyncio
async def test_old_slug_redirects_and_removed_fiche_is_gone(client, db_session):
    a = await agency(db_session)
    r = await client.get(f"/immo100/agence/ancien-nom-{a.siret}/", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == immo100.agency_url(a)
    a.removed_at = NOW
    await db_session.commit()
    assert (await client.get(f"/immo100/agence/{a.slug}/")).status_code == 410
    assert (await client.get("/immo100/agence/inconnue-12345678901234/")).status_code == 404


# --- Demandes des clients -----------------------------------------------------------------------------------------

ASK = {"project": "ACHAT", "message": "Je cherche un T3 à acheter dans le 3e.", "name": "Awa",
       "email": "Awa@Exemple.fr", "phone": "", "consent": True}


@pytest.mark.asyncio
async def test_request_validation(client, db_session, mails):
    a = await agency(db_session, email="contact@lumiere-immo.fr", status="VALIDATED")
    muette = await agency(db_session, "Agence Muette")
    r = await client.post("/api/v1/immo100/demandes", json={**ASK, "agency": muette.slug})
    assert r.status_code == 409
    for change, field in (({"consent": False}, "consent"), ({"email": "", "phone": ""}, "email"),
                          ({"message": "court"}, "message"), ({"project": "X"}, "project"),
                          ({"email": "pas-un-mail"}, "email"), ({"email": "", "phone": "123"}, "phone")):
        r = await client.post("/api/v1/immo100/demandes", json={**ASK, "agency": a.slug, **change})
        assert r.status_code == 422 and r.json()["detail"]["field"] == field, change
    assert mails == []


@pytest.mark.asyncio
async def test_one_free_request_a_month_then_no_data_notice(client, db_session, mails, monkeypatch):
    monkeypatch.setattr(immo100, "now_utc", lambda: NOW)
    a = await agency(db_session, email="contact@lumiere-immo.fr", status="VALIDATED")
    first = await client.post("/api/v1/immo100/demandes", json={**ASK, "agency": a.slug, "phone": "06 12 34 56 78"})
    assert first.status_code == 201 and first.json()["outcome"] == "SENT"
    to_agency, to_client = mails
    assert to_agency["to"] == "contact@lumiere-immo.fr" and to_agency["reply_to"] == "awa@exemple.fr"
    assert "Je cherche un T3" in to_agency["body"] and "+33612345678" in to_agency["body"] and "Awa" in to_agency["body"]
    assert immo100.opt_out_url(a) in to_agency["body"] and immo100.pitch_url(a) in to_agency["body"]  # lot 150
    assert to_client["to"] == "awa@exemple.fr" and "transmise" in to_client["subject"]
    mails.clear()
    second = await client.post("/api/v1/immo100/demandes", json={**ASK, "agency": a.slug, "email": "bob@exemple.fr"})
    assert second.json()["outcome"] == "QUOTA" and "déjà reçu" in second.json()["message"]
    (notice,) = mails
    assert notice["to"] == "contact@lumiere-immo.fr" and "bob@exemple.fr" not in notice["body"]
    assert "Je cherche" not in notice["body"] and "aucune information sur ce client" in notice["body"]
    mails.clear()
    third = await client.post("/api/v1/immo100/demandes", json={**ASK, "agency": a.slug})
    assert third.json()["outcome"] == "QUOTA" and mails == []  # au plus un message sans données par mois
    rows = (await db_session.execute(select(DirectoryRequest))).scalars().all()
    assert sorted(r.outcome for r in rows) == ["QUOTA", "QUOTA", "SENT"] and all(r.month == "2026-12" for r in rows)
    monkeypatch.setattr(immo100, "now_utc", lambda: NOW + timedelta(days=13))
    nxt = await client.post("/api/v1/immo100/demandes", json={**ASK, "agency": a.slug})
    assert nxt.json()["outcome"] == "SENT"  # nouveau mois : nouvelle demande gratuite


@pytest.mark.asyncio
async def test_seller_requests_are_never_sent_to_an_unclaimed_fiche(client, db_session, mails):
    a = await agency(db_session, email="contact@lumiere-immo.fr", status="VALIDATED")
    await agency(db_session, "Cabinet Saxe", email="contact@saxe.fr", status="VALIDATED")
    r = await client.post("/api/v1/immo100/demandes", json={**ASK, "agency": a.slug, "project": "VENTE"})
    body = r.json()
    assert body["outcome"] == "SELLER" and "demandes d'estimation" in body["message"] and "Cabinet Saxe" in body["nearby_html"]
    (notice,) = mails
    assert "un vendeur de votre quartier" in notice["body"] and "awa@exemple.fr" not in notice["body"]
    assert "Je cherche" not in notice["body"]


@pytest.mark.asyncio
async def test_robot_trap_and_opt_out(client, db_session, mails):
    a = await agency(db_session, email="contact@lumiere-immo.fr", status="VALIDATED")
    trap = await client.post("/api/v1/immo100/demandes", json={**ASK, "agency": a.slug, "website": "spam"})
    assert trap.status_code == 201 and mails == [] and not (await db_session.execute(select(DirectoryRequest))).first()
    page = await client.get(f"/api/v1/immo100/desinscription/{a.opt_out_token}")
    assert page.status_code == 200 and "ne recevra plus de messages" in page.text
    await db_session.refresh(a)
    assert a.opted_out_at is not None and not immo100.reachable(a)
    r = await client.post("/api/v1/immo100/demandes", json={**ASK, "agency": a.slug})
    assert r.status_code == 409
    assert (await client.get("/api/v1/immo100/desinscription/inconnu")).status_code == 404


@pytest.mark.asyncio
async def test_reports_reach_the_team(client, db_session, mails):
    a = await agency(db_session)
    r = await client.post("/api/v1/immo100/signalements", json={"agency": a.slug, "kind": "CLAIM",
                                                                "email": "Direction@Lumiere-Immo.fr", "message": "C'est nous"})
    assert r.status_code == 201 and "vérifier" in r.json()["message"]
    (team,) = mails
    assert team["to"] == "contact@agenc-ai.com" and team["reply_to"] == "direction@lumiere-immo.fr"
    assert a.siret in team["body"] and "[Immo100] C'est mon agence" in team["subject"]
    bad = await client.post("/api/v1/immo100/signalements", json={"agency": a.slug, "kind": "X", "email": "a@b.fr"})
    assert bad.status_code == 422
    report = (await db_session.execute(select(DirectoryReport))).scalar_one()
    assert (report.kind, report.email) == ("CLAIM", "direction@lumiere-immo.fr")


@pytest.mark.asyncio
async def test_purge_after_six_months(db_session):
    a = await agency(db_session)
    old = DirectoryRequest(agency_id=a.id, month="2026-05", project="ACHAT", message="x", consent_at=NOW,
                           outcome="SENT", created_at=NOW - timedelta(days=200))
    recent = DirectoryRequest(agency_id=a.id, month="2026-12", project="ACHAT", message="y", consent_at=NOW,
                              outcome="SENT", created_at=NOW - timedelta(days=10))
    handled = DirectoryReport(agency_id=a.id, kind="ERROR", email="a@b.fr", handled_at=NOW - timedelta(days=400))
    db_session.add_all([old, recent, handled])
    await db_session.commit()
    assert await immo100.purge(db_session, now=NOW) == {"requests": 1, "reports": 1,  # lot 141 : revendications
                                                       "claims": {"documents": 0, "unfinished": 0, "refused": 0}, "waitlist": 0}  # lot 182
    left = (await db_session.execute(select(DirectoryRequest.message))).scalars().all()
    assert left == ["y"]


def test_phone_and_text_cleaning():
    assert immo100.clean_phone("06 12 34 56 78") == "+33612345678"
    assert immo100.clean_phone("+33 6 12 34 56 78") == "+33612345678"
    assert immo100.clean_phone("0033612345678") == "+33612345678"
    assert immo100.clean_phone("+225 07 00 00 00 00") is None
    assert immo100.clean_text("  a   b \n\n\n\n c ", 100) == "a b \n\n c"


# --- Super Admin --------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_superadmin_validates_contacts_with_the_right_role(client, db_session):
    a = await agency(db_session, email="contact@lumiere-immo.fr", status="PROPOSED", contact_kind="GENERIC",
                     website="https://lumiere-immo.fr/")
    await agency(db_session, "Sans Adresse", status="NO_EMAIL")
    reader, sales = await member(db_session, "READONLY"), await member(db_session, "SALES")
    o = (await client.get("/api/v1/superadmin/immo100/overview?city=lyon", headers=reader)).json()
    assert o["total"] == 2 and o["by_status"] == {"PROPOSED": 1, "NO_EMAIL": 1} and o["search_cap"] == 1300  # lot 156 : relevé
    rows = (await client.get("/api/v1/superadmin/immo100/contacts?city=lyon&status=PROPOSED", headers=reader)).json()
    assert rows["total"] == 1 and rows["rows"][0]["email"] == "contact@lumiere-immo.fr" and rows["rows"][0]["place"] == "Lyon 3e"
    assert (await client.post(f"/api/v1/superadmin/immo100/agencies/{a.id}/validate", headers=reader)).status_code == 403
    ok = await client.post(f"/api/v1/superadmin/immo100/agencies/{a.id}/validate", headers=sales)
    assert ok.status_code == 200 and ok.json()["status"] == "VALIDATED" and ok.json()["decided_by"] == "Awa Koné"
    assert (await client.post(f"/api/v1/superadmin/immo100/agencies/{a.id}/validate", headers=sales)).status_code == 409
    await db_session.refresh(a)
    assert immo100.reachable(a)


@pytest.mark.asyncio
async def test_superadmin_manual_site_and_email(client, db_session, monkeypatch):
    a = await agency(db_session, status="NO_EMAIL")
    sales = await member(db_session, "SALES")

    async def read_site(site, fetch=None):
        return {"status": "PROPOSED", "kind": "GENERIC", "email": "contact@lumiere-immo.fr", "source_url": site, "note": None}

    monkeypatch.setattr(immo100_contacts, "read_site", read_site)
    bad = await client.put(f"/api/v1/superadmin/immo100/agencies/{a.id}/website", headers=sales,
                           json={"website": "https://www.seloger.com/agence"})
    assert bad.status_code == 422
    r = await client.put(f"/api/v1/superadmin/immo100/agencies/{a.id}/website", headers=sales,
                         json={"website": "lumiere-immo.fr"})
    assert r.json()["website"] == "https://lumiere-immo.fr/" and r.json()["website_source"] == "MANUAL"
    assert r.json()["status"] == "PROPOSED"  # lue tout de suite, reste à valider
    no_source = await client.put(f"/api/v1/superadmin/immo100/agencies/{a.id}/email", headers=sales,
                                 json={"email": "agence@lumiere-immo.fr", "source_url": ""})
    assert no_source.status_code == 422
    m = await client.put(f"/api/v1/superadmin/immo100/agencies/{a.id}/email", headers=sales,
                         json={"email": "Agence@Lumiere-Immo.fr", "source_url": "https://lumiere-immo.fr/contact"})
    assert m.json()["status"] == "VALIDATED" and m.json()["email"] == "agence@lumiere-immo.fr"


@pytest.mark.asyncio
async def test_superadmin_removal_survives_the_next_import(client, db_session, mails):
    a = await agency(db_session, siret="12345678900011")
    await client.post("/api/v1/immo100/signalements", json={"agency": a.slug, "kind": "REMOVAL", "email": "a@b.fr"})
    sales = await member(db_session, "SALES")
    reports = (await client.get("/api/v1/superadmin/immo100/reports", headers=sales)).json()["rows"]
    assert reports[0]["kind_label"] == "Demander le retrait" and reports[0]["handled_at"] is None
    assert (await client.post(f"/api/v1/superadmin/immo100/agencies/{a.id}/remove", headers=sales)).json()["removed"]
    assert (await client.post(f"/api/v1/superadmin/immo100/reports/{reports[0]['id']}/done", headers=sales)).json() == {"ok": True}

    async def fetch(params):
        return {"header": {"curseurSuivant": params["curseur"]}, "etablissements": [etab("12345678900011")]}

    await immo100_sirene.import_city(db_session, "lyon", now=NOW, fetch=fetch, pause=lambda _: None)
    await db_session.refresh(a)
    assert a.removed_at is not None
    assert (await client.get(f"/immo100/agence/{a.slug}/")).status_code == 410
    assert (await client.post(f"/api/v1/superadmin/immo100/agencies/{a.id}/restore", headers=sales)).json()["removed"] is False


@pytest.mark.asyncio
async def test_import_button_needs_the_insee_key(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_insee_api_key", "")
    owner = await member(db_session, "OWNER")
    r = await client.post("/api/v1/superadmin/immo100/import", headers=owner)
    assert r.status_code == 409 and "IMMO100_INSEE_API_KEY" in r.json()["detail"]


def test_superadmin_screen_and_privacy():
    html = Path("app/static/superadmin/index.html").read_text(encoding="utf-8")
    assert 'id="immo100-section"' in html and "showSection('immo100')" in html and "prompt(" not in html
    assert 'immo100: "immo100.view"' in html and "Rien n'est utilisé avant votre validation" in html
    privacy = Path("app/static/legal/privacy.html").read_text(encoding="utf-8")  # lot 157 : renvoi vers la page d'Immo100
    assert "Immo100, l'annuaire des agences immobilières" in privacy and "immo100.fr/confidentialite" in privacy
    assert "Immo100, the real estate agency directory" in privacy
    from app.services.immo100_legal import PRIVACY
    assert "Brave Software" in PRIVACY and "6 mois, puis effacée" in PRIVACY


def test_schedule_and_monitoring_labels():
    from app.services.monitoring import TASK_LABELS
    from app.workers.celery_app import celery_app

    beat = celery_app.conf.beat_schedule
    assert beat["immo100-import"]["task"] == "app.workers.immo100.import_task"
    assert beat["immo100-contacts"]["task"] == "app.workers.immo100.contacts_task"
    assert beat["immo100-purge"]["task"] == "app.workers.immo100.purge_task"
    assert all(t in TASK_LABELS for t in ("app.workers.immo100.import_task", "app.workers.immo100.contacts_task",
                                          "app.workers.immo100.purge_task"))


def test_pages_escape_names():
    a = DirectoryAgency(siret="12345678900011", siren="123456789", slug="x-12345678900011", name="<script>x</script>",
                        city="lyon", zone="lyon-3e", contact_status="TODO", opt_out_token="t")
    html = immo100_pages.agency_row(a)
    assert "<script>x" not in html and "&lt;script&gt;" in html
