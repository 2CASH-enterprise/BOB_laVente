"""
Lot 140 b (21/12, validé par Thérèse) — Immo100 sur son propre domaine (immo100.fr) et design premium : liens et
formulaires sur le domaine, redirection 301 des autres adresses, robots.txt, recherche (ville, arrondissement,
quartier, code postal, nom d'agence), page « Vous êtes une agence », plan des quartiers, logo.
"""
import uuid
from datetime import datetime, timezone

import pytest

from app.core.config import get_settings
from app.models.immo100 import DirectoryAgency
from app.services import email_service, immo100, immo100_pages, immo100_sirene

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
SITE = "https://immo100.fr"


@pytest.fixture
def own_domain(monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", SITE + "/")
    return SITE


async def agency(db, name="Lumière Immobilier", *, zone="lyon-3e", city="lyon", email=None, status="TODO", **extra):
    siret = f"{uuid.uuid4().int % 10 ** 14:014d}"
    a = DirectoryAgency(siret=siret, siren=siret[:9], slug=immo100_sirene.slug_for(name, siret), name=name,
                        legal_name=f"{name} SARL", city=city, zone=zone, postal_code="69003", commune="Lyon",
                        address="12 avenue Félix Faure", seen_at=NOW, opt_out_token=uuid.uuid4().hex,
                        contact_status=status, contact_email=email, **extra)
    db.add(a)
    await db.commit()
    return a


def test_urls_follow_the_own_domain(own_domain):
    assert immo100.url() == "https://immo100.fr/"
    assert immo100.place_url("lyon-3e") == "https://immo100.fr/agences-immobilieres/lyon-3e/"
    assert immo100.api_url("demandes") == "https://immo100.fr/api/demandes"
    assert immo100.asset_url("icone.svg") == "https://immo100.fr/static/icone.svg"
    assert immo100.canonical_redirect("immo100.fr", "agence/x/") is None
    assert immo100.canonical_redirect("agenc-ai.com", "agence/x/", "page=2") == "https://immo100.fr/agence/x/?page=2"
    assert immo100.canonical_redirect("www.immo100.fr", "") == "https://immo100.fr/"


def test_without_own_domain_nothing_changes(monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", "")
    assert immo100.url("classement/") == "https://agenc-ai.com/immo100/classement/"
    assert immo100.api_url("demandes").endswith("/bob/api/v1/immo100/demandes")
    assert immo100.canonical_redirect("agenc-ai.com", "x/") is None


@pytest.mark.asyncio
async def test_pages_requested_elsewhere_move_permanently(client, db_session, own_domain):
    a = await agency(db_session)
    r = await client.get(f"/immo100/agence/{a.slug}/", headers={"host": "agenc-ai.com"}, follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == f"https://immo100.fr/agence/{a.slug}/"
    r = await client.get("/immo100/agences-immobilieres/lyon/?page=2", headers={"host": "agenc-ai.com"}, follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "https://immo100.fr/agences-immobilieres/lyon/?page=2"
    for path in ("/immo100/", "/immo100/classement/", "/immo100/agences/", "/immo100/sitemap.xml"):
        assert (await client.get(path, headers={"host": "agenc-ai.com"}, follow_redirects=False)).status_code == 301
    page = await client.get(f"/immo100/agence/{a.slug}/", headers={"host": "immo100.fr"})
    assert page.status_code == 200 and f'rel="canonical" href="https://immo100.fr/agence/{a.slug}/"' in page.text
    assert '"https://immo100.fr/api/"' in page.text  # les formulaires restent sur le domaine


@pytest.mark.asyncio
async def test_emails_link_to_the_own_domain(client, db_session, own_domain, monkeypatch):
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw) or True)
    a = await agency(db_session, email="contact@lumiere-immo.fr", status="VALIDATED")
    r = await client.post("/api/v1/immo100/demandes", json={"agency": a.slug, "project": "ACHAT", "consent": True,
                                                            "message": "Je cherche un T3 dans le 3e.", "email": "a@exemple.fr"})
    assert r.status_code == 201
    body = sent[0]["body"]
    assert f"https://immo100.fr/agence/{a.slug}/" in body and f"https://immo100.fr/api/desinscription/{a.opt_out_token}" in body


@pytest.mark.asyncio
async def test_robots_and_assets(client, own_domain):
    robots = (await client.get("/immo100/robots.txt")).text
    assert "Sitemap: https://immo100.fr/sitemap.xml" in robots and "Disallow: /recherche/" in robots
    icon = await client.get("/immo100/static/icone.svg")
    assert icon.status_code == 200 and icon.headers["content-type"].startswith("image/svg+xml")
    import xml.etree.ElementTree as ET  # lot 140 c : un vrai fichier SVG, sans enveloppe HTML (sinon l'image ne s'affiche pas)

    assert icon.content.lstrip().startswith(b"<svg") and ET.fromstring(icon.content).tag.endswith("svg")
    logo = await client.get("/immo100/static/immo100-logo.jpg")
    assert logo.status_code == 200 and logo.content[:3] == b"\xff\xd8\xff"
    assert (await client.get("/immo100/static/../../main.py")).status_code == 404
    assert (await client.get("/immo100/static/inconnu.png")).status_code == 404


def test_place_resolution():
    assert immo100.resolve_place("Lyon 3e") == "lyon-3e"
    assert immo100.resolve_place("lyon 1") == "lyon-1er"
    assert immo100.resolve_place("LYON 7ème") == "lyon-7e"
    assert immo100.resolve_place("69006") == "lyon-6e"
    assert immo100.resolve_place("Croix-Rousse") == "lyon-4e"
    assert immo100.resolve_place("vers la Part Dieu") == "lyon-3e"
    assert immo100.resolve_place("Rennes 35200") == "rennes-35200"
    assert immo100.resolve_place("rennes") == "rennes"
    assert immo100.resolve_place("Lumière Immobilier") is None
    assert immo100.resolve_place("") is None


@pytest.mark.asyncio
async def test_search_goes_to_the_place_or_lists_agencies(client, db_session):
    await agency(db_session, "Lumière Immobilier")
    await agency(db_session, "Cabinet Saxe Transactions", email="contact@saxe.fr", status="VALIDATED")
    await agency(db_session, "Lumière Retirée", removed_at=NOW)
    r = await client.get("/immo100/recherche/?q=Croix-Rousse", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/agences-immobilieres/lyon-4e/")
    found = (await client.get("/immo100/recherche/?q=lumiere")).text
    assert "Lumière Immobilier" in found and "Lumière Retirée" not in found and "1 agence trouvée" in found
    assert 'name="robots" content="noindex,follow"' in found
    both = (await client.get("/immo100/recherche/?q=cabinet+saxe")).text  # tous les mots doivent correspondre
    assert "Cabinet Saxe Transactions" in both and "Lumière Immobilier" not in both
    assert "Aucune agence" in (await client.get("/immo100/recherche/?q=lumiere+saxe")).text
    none = (await client.get("/immo100/recherche/?q=zorglub")).text
    assert "Aucune agence ni aucun quartier ne correspond à « zorglub »" in none


@pytest.mark.asyncio
async def test_home_shows_the_plan_with_real_counts(client, db_session):
    await agency(db_session, zone="lyon-3e")
    await agency(db_session, "Agence du Sixième", zone="lyon-6e")
    await agency(db_session, "Agence Bis", zone="lyon-6e")
    home = (await client.get("/immo100/")).text
    assert 'aria-label="Lyon 6e : 2 agences"' in home and 'aria-label="Lyon 3e : 1 agence"' in home
    assert 'aria-label="Lyon 9e : 0 agence"' in home and "Le trait clair suit le Rhône" in home
    assert "Toutes les agences immobilières de votre ville." in home and '"@type": "WebSite"' in home
    zone = (await client.get("/immo100/agences-immobilieres/lyon-6e/")).text
    assert 'class="on"' in zone and 'aria-current="page"' in zone and "Changer d&#x27;arrondissement" in zone
    rennes = (await client.get("/immo100/agences-immobilieres/rennes/")).text
    assert "Le trait clair suit la Vilaine" in rennes and "Changer de secteur" in rennes


@pytest.mark.asyncio
async def test_agencies_page_and_header(client):
    page = (await client.get("/immo100/agences/")).text
    assert "Votre agence est déjà sur Immo100." in page and "C'est mon agence" in page
    assert 'href="https://agenc-ai.com/immo100/agences/"' in page and "icone.svg" in page and "immo100-logo.jpg" in page


@pytest.mark.asyncio
async def test_fiche_panels(client, db_session):
    reachable = await agency(db_session, email="contact@lumiere-immo.fr", status="VALIDATED")
    page = (await client.get(f"/immo100/agence/{reachable.slug}/", headers={"user-agent": "Mozilla"})).text
    assert "Écrire à cette agence" in page and 'type="radio" name="project" value="VENTE"' in page
    assert 'value="ACHAT" checked' in page and "Reçoit les demandes sur Immo100" in page
    other = await agency(db_session, "Agence Muette")
    page = (await client.get(f"/immo100/agence/{other.slug}/", headers={"user-agent": "Mozilla"})).text
    assert "pas encore joignable via Immo100" in page and 'id="ask"' not in page and "Lumière Immobilier" in page


def test_pages_escape_and_plan_tiles():
    a = DirectoryAgency(siret="12345678900011", siren="123456789", slug="x-12345678900011", name='<img src=x onerror=1>',
                        city="lyon", zone="lyon-3e", contact_status="TODO", opt_out_token="t")
    assert "<img src=x" not in immo100_pages.agency_row(a)
    html = immo100_pages.plan("lyon", {"lyon-7e": 3}, selected="lyon-7e")
    assert html.count("<a ") == 9 and "grid-column:2 / span 2" in html and 'aria-label="Lyon 7e : 3 agences" aria-current="page"' in html
    assert immo100_pages.plan("rennes", {}).count("<a ") == 3
