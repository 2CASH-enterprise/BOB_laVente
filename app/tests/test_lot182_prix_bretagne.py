"""
Lot 182 (30/12, maquette « Lot AB » validée, option 1) — prix au m² en Bretagne : région, départements, communes
(20 ventes au moins), même sans agences dans l'annuaire ; « Être prévenue à l'ouverture » pour les agences.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.immo100 import AgencyWaitlist
from app.models.pige import DvfDepartment, DvfSale
from app.services import dvf, immo100, immo100_prices as prices

END = date(2025, 12, 31)


@pytest.fixture(autouse=True)
def _clear():
    prices._CACHE.clear()
    immo100._PRICE_CACHE.clear()
    yield
    prices._CACHE.clear()


def _add(db, code, name, postal, n, m2=3000, kind="MAISON", surface=100, rooms=4):
    for i in range(n):
        db.add(DvfSale(department=code[:2], postal_code=postal, commune=name, commune_code=code, sold_on=END - timedelta(days=i * 10),
                       property_type=kind, surface=surface, rooms=rooms, price=Decimal(m2 * surface + i * 50)))


async def _bretagne(db):
    _add(db, "35047", "Bruz", "35170", 25, m2=3300)   # ajoutée en premier : le tri par ventes doit la placer après
    _add(db, "35288", "Saint-Malo", "35400", 30, m2=4500, kind="APPARTEMENT", surface=50, rooms=2)
    _add(db, "35288", "Saint-Malo", "35400", 22, m2=5000)
    _add(db, "35238", "Rennes", "35000", 40, m2=3900, kind="APPARTEMENT", surface=50, rooms=2)
    _add(db, "35001", "Acigné", "35690", 8, m2=3100)          # trop peu : pas de page
    for code in ("35", "29", "56", "22"):
        db.add(DvfDepartment(code=code, loaded_at=datetime(2026, 10, 25, tzinfo=timezone.utc), sales=1, years="2025"))
    _add(db, "29019", "Brest", "29200", 21, m2=2400, kind="APPARTEMENT", surface=50, rooms=2)
    await db.commit()


@pytest.mark.asyncio
async def test_department_data_and_threshold(db_session):
    await _bretagne(db_session)
    d = await prices.department_data(db_session, "35")
    codes = [c["code"] for c in d["communes"]]
    assert codes == ["35288", "35238", "35047"] and d["without_page"] == 1
    sm = d["communes"][0]
    assert sm["slug"] == "saint-malo-35288" and sm["postal_code"] == "35400" and sm["city"] is None
    assert sm["APPARTEMENT"]["count"] == 30 and sm["MAISON"]["median"] and d["communes"][1]["city"] == "rennes"
    assert prices.commune_sentence(sm, d).startswith("À Saint-Malo, le prix médian des appartements est")
    assert await prices.department_data(db_session, "69") is None and prices.department_by_slug("finistere")[1] == "29"


@pytest.mark.asyncio
async def test_pages_and_redirects(client, db_session):
    await _bretagne(db_session)
    r = await client.get("/immo100/prix-m2/bretagne/")
    assert r.status_code == 200 and "Prix au m² en Bretagne" in r.text and "/prix-m2/finistere/" in r.text
    assert "/prix-m2/rennes/" in r.text and "/prix-m2/saint-malo-35288/" in r.text and "/prix-m2/brest-29019/" in r.text
    dep = await client.get("/immo100/prix-m2/ille-et-vilaine/")
    assert dep.status_code == 200 and "Prix au m² en Ille-et-Vilaine (35)" in dep.text and "Bruz" in dep.text
    assert "Acigné" not in dep.text and "1 autre commune a moins de 20 ventes" in dep.text
    sm = await client.get("/immo100/prix-m2/saint-malo-35288/")
    html = sm.text
    assert sm.status_code == 200 and "<title>Prix au m² à Saint-Malo (35400) en 2025" in html
    assert 'id="pm-wait"' in html and "Être prévenue à l" in html and '"@type": "Dataset"' in html
    assert "/vendre/" not in html  # pas d'agence ici : pas de bouton d'estimation
    assert (await client.get("/immo100/prix-m2/acigne-35001/")).status_code == 404
    rennes = await client.get("/immo100/prix-m2/rennes-35238/", follow_redirects=False)
    assert rennes.status_code == 301 and rennes.headers["location"].endswith("/prix-m2/rennes/")
    renamed = await client.get("/immo100/prix-m2/st-malo-35288/", follow_redirects=False)
    assert renamed.status_code == 301 and renamed.headers["location"].endswith("/prix-m2/saint-malo-35288/")
    assert (await client.get("/immo100/prix-m2/rennes-35000/")).status_code in (200, 503)  # secteur de Rennes, pas une commune
    sitemap = (await client.get("/immo100/sitemap.xml")).text
    assert "/prix-m2/bretagne/" in sitemap and "/prix-m2/ille-et-vilaine/" in sitemap and "/prix-m2/morbihan/" not in sitemap
    assert "/prix-m2/saint-malo-35288/" in sitemap and "/prix-m2/acigne-35001/" not in sitemap and "/prix-m2/rennes-35238/" not in sitemap
    index = (await client.get("/immo100/prix-m2/")).text
    assert "Prix au m² en Bretagne" in index


@pytest.mark.asyncio
async def test_waitlist(client, db_session, monkeypatch):
    await _bretagne(db_session)
    sent = []
    monkeypatch.setattr("app.services.email_service.send_email", lambda **k: sent.append(k) or True)
    url = "/api/v1/immo100/liste-attente"
    body = {"commune": "35288", "agency_name": "Agence du Sillon", "email": "Contact@Sillon-Immo.fr", "consent": True}
    r = await client.post(url, json=body)
    assert r.status_code == 201 and "votre ville ouvre" in r.json()["message"]
    assert (await client.post(url, json=body)).status_code == 201   # deux fois : une seule ligne
    rows = (await db_session.execute(select(AgencyWaitlist))).scalars().all()
    assert len(rows) == 1 and rows[0].email == "contact@sillon-immo.fr" and rows[0].commune == "Saint-Malo"
    assert len(sent) == 1 and "Saint-Malo" in sent[0]["subject"]
    assert (await client.post(url, json={**body, "consent": False, "email": "b@c.fr"})).status_code == 422
    assert (await client.post(url, json={**body, "email": "pas-un-mail"})).status_code == 422
    assert (await client.post(url, json={**body, "commune": "35001"})).status_code == 404    # pas de page : pas de liste
    assert (await client.post(url, json={**body, "website": "x", "email": "robot@x.fr"})).status_code == 201
    assert len((await db_session.execute(select(AgencyWaitlist))).scalars().all()) == 1
    rows[0].created_at = datetime.now(timezone.utc) - timedelta(days=800)
    await db_session.commit()
    assert (await immo100.purge(db_session))["waitlist"] == 1


def test_dvf_keeps_commune_code():
    header = "id_mutation,date_mutation,nature_mutation,valeur_fonciere,code_postal,code_commune,nom_commune,type_local,surface_reelle_bati,nombre_pieces_principales\n"
    raw = (header + "m1,2025-05-01,Vente,250000,35400,35288,Saint-Malo,Appartement,50,2\n").encode()
    sale = dvf.parse(raw, "35")[0]
    assert sale["commune_code"] == "35288" and sale["commune"] == "Saint-Malo"
