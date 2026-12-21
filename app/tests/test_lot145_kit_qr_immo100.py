"""
Lot 145 (21/12, validé par Thérèse) — Immo100 : kit QR des agences VÉRIFIÉES, ouvert seulement avec immo100.fr.
QR par support et par affiche de bien, adresse courte /q/<code> (302 : la destination peut changer), scans comptés par
jour sans donnée personnelle (robots exclus), origine des demandes, affiches A4 / A3, affiche du bien avec mentions
(et aide « ce qui manque »), bandeau d'en-tête, signature, badge, image réseaux, QR seul, rapport mensuel.
"""
import io
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.immo100 import AgencyQrCode, AgencyQrScan, DirectoryAgency, DirectoryRequest
from app.models.product import Product
from app.models.tenant import Tenant
from app.models.user import Role, User
from app.services import email_service, immo100, immo100_kit as kit, immo100_sirene

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2027, 2, 1, 9, 0, tzinfo=timezone.utc)
PHONE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw) or True)
    return sent


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")


async def verified(db, name="Lumière Immobilier", verified_=True):
    tenant = Tenant(name=name, country="FR", currency="EUR", email=f"{uuid.uuid4().hex[:6]}@x.fr", business_type="REAL_ESTATE",
                    real_estate_profile={"status": "AGENCE", "card": "CPI 6901 2018 000 000 123"})
    db.add(tenant)
    await db.flush()
    siret = f"{uuid.uuid4().int % 10 ** 14:014d}"
    a = DirectoryAgency(siret=siret, siren=siret[:9], slug=immo100_sirene.slug_for(name, siret), name=name, legal_name=f"{name} SARL",
                        city="lyon", zone="lyon-3e", postal_code="69003", commune="Lyon 3e", address="12 avenue Félix Faure",
                        seen_at=NOW, opt_out_token=uuid.uuid4().hex, contact_status="VALIDATED", contact_email="contact@lumiere.fr",
                        tenant_id=tenant.id if verified_ else None, verified_at=NOW if verified_ else None, public_phone="+33412345678")
    db.add(a)
    owner = User(tenant_id=tenant.id, email=f"{uuid.uuid4().hex[:6]}@lumiere.fr", hashed_password="x", full_name="Claire Martin", role=Role.OWNER)
    db.add(owner)
    await db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user_id=owner.id, tenant_id=tenant.id, role='OWNER')}"}
    return a, headers


async def product(db, a, **sheet_extra):
    sheet = {"transaction": "Vente", "city": "Lyon 4e", "district": "Croix-Rousse", "fees": "4,9 % TTC à la charge de l'acquéreur",
             "surface": "68", "rooms": "3", "dpe": "C", "ges": "B", "energy_cost": "entre 900 € et 1 300 € par an",
             "condo_lots": "24", "charges": "1 800 € par an", "condo_procedure": "aucune", "reference": "LUM-014", **sheet_extra}
    p = Product(tenant_id=a.tenant_id, sku=uuid.uuid4().hex[:8], name="T3 lumineux avec balcon", price=Decimal(339000), currency="EUR",
                stock_quantity=1, bob_category="APPARTEMENT", image_url="https://exemple.fr/t3.jpg", sheet=sheet)
    db.add(p)
    await db.commit()
    return p


@pytest.mark.asyncio
async def test_kit_waits_for_the_own_domain_and_verified_agencies(client, db_session):
    a, headers = await verified(db_session)
    assert (await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)).json() == {"available": False}
    r = await client.get("/api/v1/tenants/me/immo100/kit/VITRINE", headers=headers)
    assert r.status_code == 409 and "immo100.fr" in r.json()["detail"]


@pytest.mark.asyncio
async def test_kit_lists_supports_and_listings(client, db_session, site):
    a, headers = await verified(db_session)
    complete = await product(db_session, a)
    bare = await product(db_session, a, dpe="", ges="", energy_cost="", condo_lots="", charges="", condo_procedure="", fees="")
    k = (await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)).json()
    assert k["available"] and [s["support"] for s in k["supports"]] == ["VITRINE", "AUTOCOLLANT", "CARTE", "ENTETE", "SIGNATURE",
                                                                         "BADGE", "RESEAUX", "QR"]
    assert all(s["url"].startswith("immo100.fr/q/") for s in k["supports"])
    missing = {l["id"]: l["missing"] for l in k["listings"]}
    assert missing[str(complete.id)] == []
    assert "la classe énergie (DPE)" in missing[str(bare.id)] and "la copropriété : nombre de lots" in missing[str(bare.id)]
    assert "les honoraires (montant ou pourcentage, et qui les paie)" in missing[str(bare.id)]
    again = (await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)).json()
    assert [s["url"] for s in again["supports"]] == [s["url"] for s in k["supports"]]  # toujours les mêmes codes
    assert len((await db_session.execute(select(AgencyQrCode))).scalars().all()) == 8


@pytest.mark.asyncio
async def test_printable_supports(client, db_session, site):
    from PIL import Image

    a, headers = await verified(db_session)
    a3 = (await client.get("/api/v1/tenants/me/immo100/kit/VITRINE?taille=A3", headers=headers)).text
    assert "size:297mm 420mm" in a3 and "Scannez avec votre téléphone" in a3 and "immo100.fr/q/" in a3 and "<svg" in a3
    assert "size:210mm 297mm" in (await client.get("/api/v1/tenants/me/immo100/kit/VITRINE", headers=headers)).text
    assert "size:91mm 61mm" in (await client.get("/api/v1/tenants/me/immo100/kit/CARTE", headers=headers)).text
    assert "size:150mm 150mm" in (await client.get("/api/v1/tenants/me/immo100/kit/AUTOCOLLANT", headers=headers)).text
    band = await client.get("/api/v1/tenants/me/immo100/kit/ENTETE", headers=headers)
    assert band.headers["content-type"] == "image/png" and Image.open(io.BytesIO(band.content)).size == (2400, 260)
    square = await client.get("/api/v1/tenants/me/immo100/kit/RESEAUX", headers=headers)
    assert Image.open(io.BytesIO(square.content)).size == (1080, 1080)
    svg = await client.get("/api/v1/tenants/me/immo100/kit/QR?format=svg", headers=headers)
    assert svg.headers["content-type"].startswith("image/svg+xml") and "<svg" in svg.text
    png = await client.get("/api/v1/tenants/me/immo100/kit/QR", headers=headers)
    assert png.content[:4] == b"\x89PNG"
    sig = (await client.get("/api/v1/tenants/me/immo100/kit/SIGNATURE", headers=headers)).json()["html"]
    assert "Claire Martin" in sig and "badge.png" in sig and "/q/" in sig
    badge = (await client.get("/api/v1/tenants/me/immo100/kit/BADGE", headers=headers)).json()["html"]
    assert 'alt="Agence vérifiée sur Immo100"' in badge and "badge.svg" in badge
    assert (await client.get("/api/v1/tenants/me/immo100/kit/AUTRE", headers=headers)).status_code == 404
    assert (await client.get("/immo100/badge.svg")).headers["content-type"].startswith("image/svg+xml")
    assert (await client.get("/immo100/badge.png")).content[:4] == b"\x89PNG"


@pytest.mark.asyncio
async def test_property_poster_has_the_mentions(client, db_session, site):
    a, headers = await verified(db_session)
    p = await product(db_session, a)
    html = (await client.get(f"/api/v1/tenants/me/immo100/kit/bien/{p.id}?taille=A3", headers=headers)).text
    for text in ("size:297mm 420mm", "339 000 €", "Prix honoraires inclus. Honoraires : 4,9 % TTC à la charge de l'acquéreur.",
                 "Bien en copropriété de 24 lots, charges annuelles : 1 800 € par an. Procédure en cours : aucune.",
                 "Dépenses d&#39;énergie estimées : entre 900 € et 1 300 € par an.", "Réf. LUM-014", "CPI 6901 2018 000 000 123",
                 "Photos, visite,<br>questions", "68 m²"):
        assert text in html.replace("&#x27;", "'"), text
    g = await product(db_session, a, dpe="G", transaction="Location", rent_reference="14,20 €/m²", deposit="900 €",
                      charges="80 € par mois", fees="12 €/m² à la charge du locataire")
    rent = (await client.get(f"/api/v1/tenants/me/immo100/kit/bien/{g.id}", headers=headers)).text
    assert "Logement à consommation énergétique excessive." in rent and "Loyer de référence majoré : 14,20 €/m²." in rent
    assert "par mois" in rent and "Dépôt de garantie : 900 €." in rent
    other, _ = await verified(db_session, "Autre Agence")
    foreign = await product(db_session, other)
    assert (await client.get(f"/api/v1/tenants/me/immo100/kit/bien/{foreign.id}", headers=headers)).status_code == 404
    qrs = (await db_session.execute(select(AgencyQrCode).where(AgencyQrCode.support == "BIEN"))).scalars().all()
    assert {q.product_id for q in qrs} == {p.id, g.id}


@pytest.mark.asyncio
async def test_short_link_counts_scans_and_redirects(client, db_session, site):
    a, headers = await verified(db_session)
    p = await product(db_session, a)
    vitrine = await kit.qr_for(db_session, a, "VITRINE")
    poster = await kit.qr_for(db_session, a, "BIEN", p)
    r = await client.get(f"/immo100/q/{vitrine.code}", headers={"user-agent": PHONE_UA}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == f"{immo100.agency_url(a)}?src={vitrine.code}"
    r = await client.get(f"/immo100/q/{poster.code.lower()}", headers={"user-agent": PHONE_UA}, follow_redirects=False)
    assert r.headers["location"] == f"{immo100.agency_url(a)}?bien={p.id}&src={poster.code}#ask"
    await client.get(f"/immo100/q/{vitrine.code}", headers={"user-agent": "Googlebot/2.1"}, follow_redirects=False)
    await client.get(f"/immo100/q/{vitrine.code}", headers={"user-agent": PHONE_UA}, follow_redirects=False)
    await db_session.refresh(vitrine)
    assert vitrine.scans == 2  # le robot n'est pas compté
    days = (await db_session.execute(select(AgencyQrScan).where(AgencyQrScan.qr_id == vitrine.id))).scalars().all()
    assert len(days) == 1 and days[0].count == 2
    assert (await client.get("/immo100/q/ZZZZZZ", follow_redirects=False)).headers["location"] == immo100.url()
    assert (await client.get("/immo100/q/a!b", follow_redirects=False)).status_code in (302, 404)
    a.verified_at = None  # fiche plus vérifiée : le QR imprimé ne mène jamais à une page morte
    await db_session.commit()
    r = await client.get(f"/immo100/q/{vitrine.code}", headers={"user-agent": PHONE_UA}, follow_redirects=False)
    assert r.headers["location"] == immo100.url()


@pytest.mark.asyncio
async def test_request_after_a_scan_keeps_its_origin(client, db_session, site, mails):
    a, _ = await verified(db_session)
    other, _ = await verified(db_session, "Autre Agence")
    mine = await kit.qr_for(db_session, a, "CARTE")
    theirs = await kit.qr_for(db_session, other, "CARTE")
    page = (await client.get(f"{immo100.agency_url(a).replace('https://immo100.fr', '/immo100')}?src={mine.code}",
                             headers={"host": "immo100.fr"})).text
    assert f'name="src" value="{mine.code}"' in page
    body = {"agency": a.slug, "project": "ACHAT", "message": "Je cherche un T3 avec balcon dans le quartier", "name": "Awa", "email": "awa@exemple.fr", "consent": True}
    first = await client.post("/api/v1/immo100/demandes", json={**body, "src": mine.code})
    assert first.status_code == 201, first.text
    assert (await client.post("/api/v1/immo100/demandes", json={**body, "src": theirs.code})).status_code == 201
    reqs = (await db_session.execute(select(DirectoryRequest).order_by(DirectoryRequest.created_at))).scalars().all()
    assert [r.qr_id for r in reqs] == [mine.id, None]  # le QR d'une autre agence est ignoré


@pytest.mark.asyncio
async def test_stats_and_monthly_report(db_session, mails):
    a, _ = await verified(db_session)
    p = await product(db_session, a)
    vitrine = await kit.qr_for(db_session, a, "VITRINE")
    carte = await kit.qr_for(db_session, a, "CARTE")
    poster = await kit.qr_for(db_session, a, "BIEN", p)
    jan = datetime(2027, 1, 15, 10, tzinfo=timezone.utc)
    for qr, n in ((vitrine, 21), (carte, 9), (poster, 5)):
        for _ in range(n):
            await kit.scan(db_session, qr, PHONE_UA, jan)
    await kit.scan(db_session, vitrine, PHONE_UA, datetime(2026, 12, 31, 10, tzinfo=timezone.utc))  # autre mois
    for qr in (vitrine, vitrine, carte):
        db_session.add(DirectoryRequest(agency_id=a.id, month="2027-01", project="ACHAT", message="x", consent_at=jan, outcome="SENT",
                                        qr_id=qr.id, created_at=jan))
    await db_session.commit()
    s = await kit.stats(db_session, a, date(2027, 1, 1), date(2027, 2, 1))
    assert s["scans"] == 35 and s["requests"] == 3
    assert [(x["label"], x["scans"], x["requests"]) for x in s["supports"]] == [
        ("Affiche vitrine", 21, 2), ("Verso de carte de visite", 9, 1), ("Affiche d'un bien", 5, 0)]
    assert s["biens"] == [{"label": "T3 lumineux avec balcon", "scans": 5, "requests": 0}]
    report = await kit.monthly_reports(db_session, NOW)
    assert report == {"sent": 1, "month": "2027-01"}
    mail = mails[-1]
    assert mail["to"] == "contact@lumiere.fr" and mail["subject"] == "Vos QR codes Immo100 : 35 scans en janvier 2027"
    assert "affiche vitrine 21" in mail["body"] and "3 demandes reçues après un scan (2 depuis affiche vitrine, 1 depuis verso de carte de visite)" in mail["body"]
    assert "- T3 lumineux avec balcon : 5 scans" in mail["body"]
    assert (await kit.monthly_reports(db_session, NOW + timedelta(hours=1)))["sent"] == 0  # une seule fois par mois


@pytest.mark.asyncio
async def test_no_report_without_scans(db_session, mails):
    a, _ = await verified(db_session)
    await kit.qr_for(db_session, a, "VITRINE")
    assert (await kit.monthly_reports(db_session, NOW))["sent"] == 0 and mails == []


def test_compliance_for_rentals_and_houses():
    p = Product(name="Maison", price=Decimal(1400), bob_category="MAISON", image_url=None,
                sheet={"transaction": "Location", "surface": "120", "fees": "12 €/m²"})
    missing = kit.compliance(p)
    assert "le montant des charges" in missing and "le dépôt de garantie" in missing and "une photo" in missing
    assert any(m.startswith("le loyer de référence majoré") for m in missing) and not any("copropriété" in m for m in missing)


def test_screens_and_privacy():
    dash = (ROOT / "static" / "dashboard" / "index.html").read_text()
    assert 'id="immo-kit"' in dash and "loadImmoKit();" in dash and "openImmoKitBien(${jsArg(l.id)}, 'A3')" in dash
    assert "dès l'ouverture d'immo100.fr" in dash
    privacy = (ROOT / "static" / "legal" / "privacy.html").read_text()
    assert "QR codes des agences" in privacy and "Agency QR codes" in privacy
    sheets = (ROOT / "services" / "product_sheets.py").read_text()
    assert '"condo_lots"' in sheets and '"condo_procedure"' in sheets and '"rent_reference"' in sheets
    assert '"app.workers.immo100.kit_report_task"' in (ROOT / "workers" / "celery_app.py").read_text()


def test_qr_svg_scales_without_being_cropped():
    """Sans viewBox, le QR agrandi sur l'affiche était rogné et ne se lisait plus (vu au rendu le 21/12)."""
    import re

    svg = kit.qr_svg("https://immo100.fr/q/LUM3K7")
    w, h = re.search(r'width="(\d+)" height="(\d+)"', svg).groups()
    assert f'viewBox="0 0 {w} {h}"' in svg


def test_qr_png_decodes_to_the_short_link():
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    png = kit.qr_png("https://immo100.fr/q/LUM3K7", scale=8)
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    assert cv2.QRCodeDetector().detectAndDecode(img)[0] == "https://immo100.fr/q/LUM3K7"
