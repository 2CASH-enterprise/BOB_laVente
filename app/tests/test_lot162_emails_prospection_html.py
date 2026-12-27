"""Lot 162 (27/12, validé par Thérèse, maquette « Lot N ») — habillage HTML des e-mails de prospection Immo100 : fiche de
l'agence en HTML, avantages cochés, aperçu de l'espace (image unique, données fictives, sans suivi), carte du prix réel du
quartier dans l'e-mail 2, version texte conservée."""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.models.pige import DvfDepartment, DvfSale
from app.services import brand, email_service, immo100, immo100_campaigns as camp, immo100_mail
from app.tests.test_lot140_immo100 import _fresh_cache, agency  # noqa: F401  (fixture autouse du lot 140)
from app.tests.test_lot145_kit_qr_immo100 import site  # noqa: F401  (fixture site)
from app.tests.test_lot156_campagnes_immo100 import TUE, _running

NOW = datetime(2027, 1, 5, 9, 30, tzinfo=timezone.utc)


async def _agency(db, name="Lumière Immobilier"):
    return await agency(db, name, "91234567800012", email="contact@lumiere.fr", status="VALIDATED")


@pytest.mark.asyncio
async def test_email_1_html(db_session):
    a = await _agency(db_session, "L'Atelier <Pentes> & Co")
    subject, body, html = await camp.email_parts(db_session, a, 1, NOW)
    assert subject == "Votre fiche L'Atelier <Pentes> & Co est en ligne sur Immo100"
    assert "L&#x27;Atelier &lt;Pentes&gt; &amp; Co" in html and "<Pentes>" not in html  # tout est échappé
    assert "SIREN 912 345 678 · données publiques Sirene" in html and "12 avenue Félix Faure, 69003 Lyon 3e" in html
    assert "Fiche non revendiquée" in html and "Reçoit 1 demande par mois au plus" in html
    assert f'src="{immo100.asset_url("mail-espace.jpg")}"' in html and "(données fictives)" in html
    assert html.count("<img ") == 2  # le logo et l'aperçu, rien d'autre
    assert "Voir et revendiquer ma fiche" in html
    assert f'href="{immo100_mail.e(immo100.pitch_url(a))}&amp;o=e1"' in html
    assert immo100.opt_out_url(a) in html and camp.privacy_url() in html and "Suivre Immo100 sur Facebook" in html
    assert "contact@lumiere.fr" in html and "prix" not in html.lower() and "agent commercial" not in html
    assert f"Voir ma fiche : {immo100.pitch_url(a)}&o=e1" in body  # la version texte ne change pas


@pytest.mark.asyncio
async def test_email_2_html_with_real_prices(db_session):
    a = await _agency(db_session)
    db_session.add(DvfDepartment(code="69", loaded_at=NOW, sales=6))
    for i in range(6):
        db_session.add(DvfSale(department="69", postal_code="69003", sold_on=date(2026, 3, 1 + i), property_type="APPARTEMENT",
                               surface=50, price=Decimal(250000)))
    a.views_month, a.views_month_count = "2027-01", 14
    await db_session.commit()
    _, body, html = await camp.email_parts(db_session, a, 2, NOW)
    assert "Appartements vendus à Lyon 3e" in html and "5 000 €/m²" in html and "6 ventes de mars 2026 à mars 2026" in html
    assert "Ce n'est pas une estimation." in html
    assert "<b>Ces demandes d'estimation ne vont qu'aux agences vérifiées.</b>" in html
    assert "Ces demandes d'estimation ne vont qu'aux agences vérifiées." in body
    assert "consultée <b>14 fois</b> ce mois-ci" in html and "mail-espace.jpg" not in html
    assert "&amp;o=e2" in html


@pytest.mark.asyncio
async def test_email_2_without_prices_or_views(db_session):
    a = await _agency(db_session)
    _, body, html = await camp.email_parts(db_session, a, 2, NOW)
    assert "€/m²" not in html and "les agences du quartier." in html and "consultée" not in html
    assert "Prix médian" not in body


@pytest.mark.asyncio
async def test_email_3_html(db_session):
    a = await _agency(db_session)
    _, _, html = await camp.email_parts(db_session, a, 3, NOW)
    assert "C'est notre dernier message." in html and "mail-espace.jpg" not in html and "&amp;o=e3" in html


def test_no_tracking_image():
    src = immo100.asset_url(immo100_mail.IMAGE)
    assert "?" not in src and src.endswith("/static/mail-espace.jpg")  # même adresse pour tous : aucun suivi d'ouverture


@pytest.mark.asyncio
async def test_run_sends_html(db_session, site):  # noqa: F811 — fixture du lot 145
    _, agencies = await _running(db_session)
    log = []

    async def sender(to, subject, body, unsubscribe, html=None):
        log.append((to, body, html))
        return True

    assert (await camp.run(db_session, now=TUE, sender=sender))["sent"] == 1
    to, body, html = log[-1]
    assert html and "Fiche non revendiquée" in html and agencies["mail"].name in html and "Voir ma fiche" in body
    msg = email_service.build_message(to, "Sujet", body, house=brand.IMMO100, html=html)
    parts = {p.get_content_type(): p.get_payload(decode=True).decode() for p in msg.walk() if not p.is_multipart()}
    assert "Fiche non revendiquée" in parts["text/html"] and parts["text/plain"].startswith("Bonjour")


@pytest.mark.asyncio
async def test_image_is_served(client):
    r = await client.get("/immo100/static/mail-espace.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and len(r.content) < 60_000
    assert immo100_mail.IMAGE_CAPTION.endswith("(données fictives).")
    assert immo100_mail.siren_label("912345678") == "912 345 678" and immo100_mail.siren_label("12") == "12"
