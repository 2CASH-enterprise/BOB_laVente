"""Lot 161 (27/12, validé par Thérèse) — simulateur « À quel prix se vendent les biens comme le vôtre ? » sur les pages de
quartier d'Immo100 : fourchette = moitié centrale des ventes DVF (1er et 3e quartiles du prix au m²) × surface, à partir de
10 ventes ; calcul dans la page, rien d'envoyé ; cible des cartes « Prix du quartier » de Naomy (contrat 1.13)."""
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.models.pige import DvfDepartment, DvfSale
from app.services import immo100, immo100_legal, immo100_pages as pages, naomy_bridge
from app.services.immo100_find_pages import seller_page
from app.services.immo100_sirene import all_zones
from app.tests.test_lot140_immo100 import NOW, _fresh_cache  # noqa: F401  (fixture autouse du lot 140)

ZONE = all_zones()["lyon-3e"]


async def _sales(db, n_flats=12, n_houses=6):
    db.add(DvfDepartment(code="69", loaded_at=NOW, sales=n_flats + n_houses))
    for i in range(n_flats):  # 4 000, 4 100, … 5 100 €/m²
        db.add(DvfSale(department="69", postal_code="69003", sold_on=date(2026, 1, 1 + i), property_type="APPARTEMENT",
                       surface=100, price=Decimal(400000 + 10000 * i)))
    for i in range(n_houses):
        db.add(DvfSale(department="69", postal_code="69003", sold_on=date(2026, 2, 1 + i), property_type="MAISON",
                       surface=100, price=Decimal(600000)))
    await db.commit()


def _signed(secret="secret-de-test"):
    stamp = str(int(datetime.now(UTC).timestamp()))
    return {"X-Platform-Timestamp": stamp, "X-Platform-Signature": naomy_bridge.sign(secret, stamp, b"")}


@pytest.mark.asyncio
async def test_quartiles_from_ten_sales(db_session):
    await _sales(db_session)
    prices = await immo100.zone_prices(db_session, "69003")
    flat, house = prices["APPARTEMENT"], prices["MAISON"]
    assert flat["count"] == 12 and flat["median_m2"] == 4550
    assert (flat["low_m2"], flat["high_m2"]) == (4280, 4830)  # quartiles « inclusive » de 4 000…5 100, arrondis à 10 €
    assert "low_m2" not in house and house["count"] == 6  # 6 ventes : prix médian, pas de fourchette
    assert immo100.price_range(flat, 65) == (278000, 314000)
    assert immo100.price_range(flat, "65,5") == (278000, 314000)
    assert immo100.price_range(flat, 8) is None and immo100.price_range(flat, 1001) is None
    assert immo100.price_range(flat, "abc") is None and immo100.price_range(house, 65) is None
    # arrondi comme Math.round (0,5 vers le haut), pas l'arrondi bancaire
    assert immo100.price_range({"low_m2": 2500, "high_m2": 4500}, 9) == (23000, 41000)  # 22 500 et 40 500


@pytest.mark.asyncio
async def test_place_page_shows_simulator_first(client, db_session):
    await _sales(db_session)
    page = (await client.get("/immo100/agences-immobilieres/lyon-3e/")).text
    assert 'id="estimer"' in page and "Simulateur gratuit" in page
    assert "À quel prix se vendent les biens comme le vôtre à Lyon 3e ?" in page
    assert page.index('id="estimer"') < page.index('class="prices"') < page.index('id="agences"')
    assert "Aucune donnée n'est enregistrée." in page
    data = json.loads(re.search(r'<script type="application/json" id="estimer-data">(.*?)</script>', page, re.S).group(1))
    assert data["zone"] == "lyon-3e" and data["min"] == 9 and data["max"] == 1000
    assert data["kinds"]["APPARTEMENT"]["low"] == 4280 and data["kinds"]["APPARTEMENT"]["period"] == "entre janvier 2026 et janvier 2026"
    assert data["kinds"]["MAISON"]["low"] is None and data["mention"] == immo100.ESTIMATE_MENTION
    assert 'value="APPARTEMENT" checked' in page
    assert "fetch(" not in pages.ESTIMATE_SCRIPT and "XMLHttpRequest" not in pages.ESTIMATE_SCRIPT  # rien n'est envoyé
    assert "innerHTML" not in pages.ESTIMATE_SCRIPT
    # sans JavaScript, le formulaire mène au parcours « Vendre »
    assert f'action="{immo100.url("vendre/")}"' in page and 'name="objectif" value="estimer"' in page


@pytest.mark.asyncio
async def test_no_simulator_without_prices(client, db_session):
    page = (await client.get("/immo100/agences-immobilieres/lyon-3e/")).text
    assert 'id="estimer"' not in page and 'id="agences"' in page
    assert pages.estimator(None, {"APPARTEMENT": {}}) == ""


def test_house_preselected_when_only_houses():
    prices = {"MAISON": {"median_m2": 5000, "count": 12, "first": date(2026, 1, 1), "last": date(2026, 6, 1),
                         "low_m2": 4500, "high_m2": 5500}}
    html = pages.estimator(ZONE, prices)
    assert 'value="MAISON" checked' in html and 'value="APPARTEMENT" checked' not in html


def test_script_handles_hash_and_bounds():
    js = pages.ESTIMATE_SCRIPT
    assert "'#estimer-maison'" in js and "location.hash.indexOf('#estimer')===0" in js
    assert "D.min" in js and "D.max" in js and "Math.round(d.low*s/1000)*1000" in js
    assert "Pas assez de ventes" in js and "#agences" in js


def test_seller_page_shows_same_range():
    prices = {"APPARTEMENT": {"median_m2": 5000, "count": 48, "first": date(2025, 1, 8), "last": date(2026, 6, 27),
                              "low_m2": 4460, "high_m2": 5600},
              "MAISON": {"median_m2": 5900, "count": 7, "first": date(2025, 2, 3), "last": date(2026, 5, 30)}}
    page = seller_page({"zone": "lyon-3e", "type": "APPARTEMENT", "surface": 65}, True, prices, [], [])
    assert "Entre 290\u00a0000\u00a0€ et 364\u00a0000\u00a0€" in page and "pas une estimation de votre bien" in page
    assert "48 appartements vendus entre janvier 2025 et juin 2026" in page and 'href="#estimate"' in page
    house = seller_page({"zone": "lyon-3e", "type": "MAISON", "surface": 120}, True, prices, [], [])
    assert "Pas assez de ventes de maisons à Lyon 3e" in house and "(7 ventes en 24 mois)" in house and "Entre " not in house
    nosurf = seller_page({"zone": "lyon-3e", "type": "APPARTEMENT"}, True, prices, [], [])
    assert "Indiquez la surface" in nosurf and "Entre " not in nosurf
    other = seller_page({"zone": "lyon-3e", "type": "AUTRE", "surface": 65}, True, prices, [], [])
    assert "Indiquez la surface" not in other and "Entre " not in other


@pytest.mark.asyncio
async def test_naomy_gets_simulator_url(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "naomy_platform_secret", "secret-de-test")
    await _sales(db_session)
    r = (await client.get("/api/v1/immo100/quartiers/prix?ville=lyon", headers=_signed())).json()
    assert r["seuil_simulateur"] == 10 and r["seuil_ventes"] == 5
    by_id = {q["id"]: q for q in r["quartiers"]}
    assert by_id["lyon-3e-appartement"]["url_simulateur"] == immo100.place_url("lyon-3e") + "#estimer"
    assert by_id["lyon-3e-maison"]["prix_median_m2"] == 6000 and by_id["lyon-3e-maison"]["url_simulateur"] is None
    assert by_id["lyon-4e-appartement"]["url_simulateur"] is None
    assert immo100.simulator_url("lyon-3e", "MAISON").endswith("/lyon-3e/#estimer-maison")
    assert "low_m2" not in json.dumps(r) and "4280" not in json.dumps(r)  # Naomy n'a pas la fourchette : le calcul est sur la page


def test_legal_texts_and_contract():
    assert "simulateur « À quel prix se vendent les biens comme le vôtre ? »" in immo100_legal.CGU
    assert "ce n'est pas une estimation, et Immo100 n'en garantit pas l'exactitude" in immo100_legal.CGU
    assert "Les ventes ne sont jamais affichées une par une." in immo100_legal.MENTIONS
    assert "| **Simulateur de prix** : type de bien et surface |" in immo100_legal.PRIVACY
    assert "Rien n'est transmis ni enregistré" in immo100_legal.PRIVACY and immo100_legal.VERSION == "27 décembre 2026"
    doc = (Path(__file__).resolve().parents[2] / "docs" / "naomy" / "bob-naomy-openapi-v1.13.yaml").read_text(encoding="utf-8")
    assert "version: 1.13.0" in doc and "url_simulateur" in doc and "seuil_simulateur" in doc and "#estimer-maison" in doc


def test_flat_by_default_when_no_range():
    prices = {"APPARTEMENT": {"median_m2": 5000, "count": 6, "first": date(2026, 1, 1), "last": date(2026, 6, 1)},
              "MAISON": {"median_m2": 5000, "count": 7, "first": date(2026, 1, 1), "last": date(2026, 6, 1)}}
    html = pages.estimator(ZONE, prices)
    assert 'value="APPARTEMENT" checked' in html and 'value="MAISON" checked' not in html
