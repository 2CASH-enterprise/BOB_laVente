"""
Lot 181 (30/12, maquette « Lot AA » validée, option A : en ligne et indexé tout de suite, seuil 20 ventes) — pages
« Prix au m² » d'Immo100 à partir des ventes DVF chargées : aucun chiffre sous 20 ventes, seulement des agrégats.
"""
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models.pige import DvfDepartment, DvfSale
from app.services import dvf, immo100_price_pages as price_pages, immo100_prices as prices

END = date(2026, 6, 30)


@pytest.fixture(autouse=True)
def _clear_cache():
    from app.services import immo100
    prices._CACHE.clear()
    immo100._PRICE_CACHE.clear()
    yield
    prices._CACHE.clear()
    immo100._PRICE_CACHE.clear()


async def _sales(db, postal="69003", kind="APPARTEMENT", n=25, m2=5000, surface=50, rooms=2, end=END, step=7, years_back=0):
    for i in range(n):
        db.add(DvfSale(department=postal[:2], postal_code=postal, commune="Lyon", sold_on=end - timedelta(days=i * step + 365 * years_back),
                       property_type=kind, surface=surface, rooms=rooms, price=Decimal(m2 * surface + i * 100)))


async def _loaded(db, code="69"):
    db.add(DvfDepartment(code=code, loaded_at=datetime(2026, 10, 25, tzinfo=timezone.utc), sales=1, years="2025, 2026"))
    await db.commit()


@pytest.mark.asyncio
async def test_figures_and_threshold(db_session):
    await _sales(db_session, n=25, m2=5000)                       # 12 derniers mois : 25 ventes
    await _sales(db_session, n=22, m2=4800, years_back=1)          # 12 mois d'avant : 22 ventes
    await _sales(db_session, kind="MAISON", n=19, m2=4000, surface=100, rooms=4)  # 19 maisons : pas de chiffre
    await _sales(db_session, postal="69006", n=30, m2=6000)
    await _loaded(db_session)
    d = await prices.city_data(db_session, "lyon")
    z = prices.zone_of(d, "lyon-3e")
    apt, house = z["APPARTEMENT"], z["MAISON"]
    assert apt["count"] == 25 and apt["median"] == prices.r10(5000 + 12 * 100 / 50) and apt["q1"] <= apt["median"] <= apt["q3"]
    assert apt["trend"] is not None and apt["trend"] > 0
    assert house["count"] == 19 and house["median"] is None and "q1" not in house
    assert next(r for r in z["rooms"] if r["rooms"] == 2)["count"] == 25
    assert d["period"]["label"] == "de juillet 2025 à juin 2026"
    assert prices.compare_sentence(z, d).startswith("À Lyon 3e, le prix médian des appartements est")
    assert prices.zone_of(d, "lyon-9e")["APPARTEMENT"]["median"] is None


@pytest.mark.asyncio
async def test_outliers_and_years(db_session):
    await _sales(db_session, n=25, m2=5000)
    db_session.add(DvfSale(department="69", postal_code="69003", commune="Lyon", sold_on=END, property_type="APPARTEMENT",
                           surface=10, rooms=1, price=Decimal(2_000_000)))  # 200 000 €/m² : écarté
    await _sales(db_session, n=25, m2=4500, step=10, years_back=2)
    await _loaded(db_session)
    d = await prices.city_data(db_session, "lyon")
    z = prices.zone_of(d, "lyon-3e")
    assert z["APPARTEMENT"]["count"] == 25
    years = {y["year"]: y for y in z["years"]}
    assert years[2026]["partial"] and not years[2025]["partial"]          # données jusqu'à juin 2026
    assert years[2025]["APPARTEMENT"]["median"] == prices.r10(5000 + 12 * 100 / 50) or years[2025]["APPARTEMENT"]["count"] < 20
    assert sum(y["APPARTEMENT"]["count"] for y in z["years"]) == 50


@pytest.mark.asyncio
async def test_pages_seo_and_links(client, db_session):
    await _sales(db_session, n=25, m2=5000)
    await _sales(db_session, n=22, m2=4800, years_back=1)
    await _loaded(db_session)
    r = await client.get("/immo100/prix-m2/lyon-3e/")
    assert r.status_code == 200
    html = r.text
    title = re.search(r"<title>(.*?)</title>", html).group(1)
    assert title.startswith("Prix au m² à Lyon 3e (69003) en 2026") and "Immo100" in title
    assert 'content="index,follow"' in html and '"@type": "Dataset"' in html and '"@type": "BreadcrumbList"' in html
    assert "Licence Ouverte 2.0" in html and "de juillet 2025 à juin 2026" in html
    assert "pas assez pour un chiffre fiable" in html          # maisons : 0 vente
    assert "/vendre/?zone=lyon-3e" in html and "estimation" not in html.lower().replace("ce n&#x27;est pas une estimation", "").replace("ce n'est pas une estimation", "")
    city = await client.get("/immo100/prix-m2/lyon/")
    assert city.status_code == 200 and "Prix au m² à Lyon par arrondissement" in city.text and "/prix-m2/lyon-3e/" in city.text
    index = await client.get("/immo100/prix-m2/")
    assert index.status_code == 200 and "/prix-m2/lyon/" in index.text
    assert (await client.get("/immo100/prix-m2/paris/")).status_code == 404
    assert (await client.get("/immo100/prix-m2/rennes/")).status_code == 503   # ventes d'Ille-et-Vilaine pas chargées
    sitemap = (await client.get("/immo100/sitemap.xml")).text
    assert "/prix-m2/lyon-3e/" in sitemap and "/prix-m2/</loc>" in sitemap
    place = (await client.get("/immo100/agences-immobilieres/lyon-3e/")).text
    assert "/prix-m2/lyon-3e/" in place and ">Prix au m²</a>" in place


def test_never_a_single_sale_and_no_estimate_wording():
    src = open(price_pages.__file__, encoding="utf-8").read()
    assert "sold_on" not in src and "price=" not in src
    assert prices.MIN_SALES == 20


@pytest.mark.asyncio
async def test_dvf_reload_keeps_old_sales_when_new_file_is_incoherent(db_session, monkeypatch):
    sent = []
    monkeypatch.setattr("app.services.email_service.send_email", lambda **k: sent.append(k) or True)
    db_session.add(DvfDepartment(code="69", loaded_at=datetime(2026, 4, 1, tzinfo=timezone.utc), sales=1000, years="2023, 2024, 2025, 2026"))
    await _sales(db_session, n=5)
    await db_session.commit()
    header = "id_mutation,date_mutation,nature_mutation,valeur_fonciere,code_postal,nom_commune,type_local,surface_reelle_bati,nombre_pieces_principales\n"
    raw = (header + "m1,2026-05-01,Vente,250000,69003,Lyon,Appartement,50,2\n").encode()

    async def fetch(url):
        return raw if "/2026/" in url else None
    kept = await dvf.load_department(db_session, "69", datetime(2026, 12, 30, tzinfo=timezone.utc), fetch)
    assert kept == 0 and sent and "non mises à jour" in sent[0]["subject"]
    row = await db_session.get(DvfDepartment, "69")
    assert "anciennes ventes gardées" in row.error and row.sales == 1000
    assert dvf.YEARS_BACK == 5 and dvf.REFRESH_AFTER == timedelta(days=30)
