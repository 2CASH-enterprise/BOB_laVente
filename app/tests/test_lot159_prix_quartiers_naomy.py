"""Lot 159 (contrat 1.12) — route de lecture des prix DVF par quartier pour Naomy (cartes « Prix du quartier » de la
Page Immo100) : les mêmes chiffres que les pages de quartier, signés comme le flux du journal."""
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.core.config import get_settings
from app.models.pige import DvfDepartment, DvfSale
from app.services import immo100, naomy_bridge
from app.tests.test_lot140_immo100 import NOW, _fresh_cache  # noqa: F401  (fixture autouse du lot 140)


def _signed(secret="secret-de-test"):
    stamp = str(int(datetime.now(UTC).timestamp()))
    return {"X-Platform-Timestamp": stamp, "X-Platform-Signature": naomy_bridge.sign(secret, stamp, b"")}


@pytest.mark.asyncio
async def test_quarter_prices_for_naomy(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "naomy_platform_secret", "secret-de-test")
    db_session.add(DvfDepartment(code="69", loaded_at=NOW, sales=9))
    for i, price in enumerate((200000, 250000, 300000, 210000, 260000)):
        db_session.add(DvfSale(department="69", postal_code="69003", sold_on=date(2026, 3, 1 + i),
                               property_type="APPARTEMENT", surface=50, price=Decimal(price)))
    for i in range(4):  # 4 ventes de maisons : sous le seuil
        db_session.add(DvfSale(department="69", postal_code="69003", sold_on=date(2026, 4, 1 + i),
                               property_type="MAISON", surface=100, price=Decimal(500000)))
    await db_session.commit()
    base = "/api/v1/immo100/quartiers/prix"
    assert (await client.get(f"{base}?ville=lyon")).status_code == 401
    assert (await client.get(f"{base}?ville=lyon", headers=_signed("autre"))).status_code == 401
    assert (await client.get(f"{base}?ville=paris", headers=_signed())).status_code == 404
    r = (await client.get(f"{base}?ville=lyon", headers=_signed())).json()
    assert r["maj_le"] == NOW.date().isoformat() and r["seuil_ventes"] == 5 and r["source"] == "DVF"
    assert r["mention"] == "Prix médian des ventes passées (DVF). Ce n'est pas une estimation."
    flat = next(q for q in r["quartiers"] if q["id"] == "lyon-3e-appartement")
    assert flat == {"id": "lyon-3e-appartement", "quartier_id": "lyon-3e", "quartier": "Lyon 3e", "ville": "Lyon",
                    "code_postal": "69003", "type_bien": "appartement", "prix_median_m2": 5000, "ventes": 5,
                    "periode": {"du": "2026-03-01", "au": "2026-03-05"}, "source": "DVF",
                    "url": immo100.place_url("lyon-3e"), "url_simulateur": None}  # lot 161 : 10 ventes au moins
    house = next(q for q in r["quartiers"] if q["id"] == "lyon-3e-maison")
    assert house["prix_median_m2"] is None and house["ventes"] is None and house["periode"] is None
    assert len(r["quartiers"]) == 2 * 9 and all(q["ville"] == "Lyon" for q in r["quartiers"])
    page = (await client.get("/immo100/agences-immobilieres/lyon-3e/")).text
    assert "5 000 €/m²" in page and "5 ventes" in page  # les mêmes chiffres que la page du quartier
    rennes = (await client.get(f"{base}?ville=rennes", headers=_signed())).json()
    assert rennes["maj_le"] is None and all(q["prix_median_m2"] is None for q in rennes["quartiers"])


def test_contract_1_12():
    from pathlib import Path

    doc = (Path(__file__).resolve().parents[2] / "docs" / "naomy" / "bob-naomy-openapi-v1.12.yaml").read_text(encoding="utf-8")
    assert "version: 1.12.0" in doc and "/immo100/quartiers/prix" in doc and "seuil_ventes" in doc
