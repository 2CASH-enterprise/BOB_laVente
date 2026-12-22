"""
Lot 149 (22/12, validé par Thérèse) — « Bouton WhatsApp pour votre site » dans « Mon kit QR ». Bob reste sur WhatsApp
(et sur le RCS quand il sera lancé) : pas de fenêtre de discussion sur le site de l'agence, seulement un lien stylé qui mène
par /q/<code> puis /w/<code> au numéro WhatsApp de l'agence ; clics comptés, client noté « venu du site internet ».
"""
import uuid
from pathlib import Path
from urllib.parse import unquote

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models.contact_point import ContactPoint
from app.models.whatsapp_account import WhatsAppAccount
from app.services import immo100_kit as kit
from app.tests.test_lot145_kit_qr_immo100 import PHONE_UA, site, verified  # noqa: F401  (fixture site)

HTML = (Path(__file__).resolve().parents[1] / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")


async def _connect(db, a):
    db.add(WhatsAppAccount(tenant_id=a.tenant_id, waba_id="w", phone_number_id=f"pn_{uuid.uuid4().hex[:10]}",
                           system_user_token="t", display_phone_number="+33 4 12 34 56 78"))
    await db.commit()


@pytest.mark.asyncio
async def test_card_waits_for_whatsapp(client, db_session, site):
    a, headers = await verified(db_session)
    k = (await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)).json()
    assert k["site"] == {"connected": False}
    r = await client.put("/api/v1/tenants/me/immo100/kit/site", headers=headers, json={"message": "Bonjour"})
    assert r.status_code == 409 and "Connectez d'abord votre WhatsApp" in r.json()["detail"]
    # Compte WhatsApp commencé mais sans numéro affiché : toujours rien à coller.
    db_session.add(WhatsAppAccount(tenant_id=a.tenant_id, waba_id="w", phone_number_id=f"pn_{uuid.uuid4().hex[:10]}",
                                   system_user_token="t", display_phone_number=None))
    await db_session.commit()
    assert (await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)).json()["site"] == {"connected": False}


@pytest.mark.asyncio
async def test_button_leads_to_whatsapp_and_tags_the_client(client, db_session, site, monkeypatch):
    monkeypatch.setattr(get_settings(), "public_base_url", "https://agenc-ai.com/bob")
    a, headers = await verified(db_session)
    await _connect(db_session, a)
    k = (await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)).json()
    s = k["site"]
    assert s["connected"] and s["message"] == kit.SITE_GREETING and s["url"].startswith("immo100.fr/q/")
    code = s["url"].rsplit("/", 1)[1]
    for shape, label in kit.SITE_SHAPES.items():
        snippet = s["snippets"][shape]
        assert f'href="https://immo100.fr/q/{code}"' in snippet and label in snippet
        assert "<script" not in snippet and "wa.me" not in snippet  # un simple lien, numéro jamais écrit sur le site
    assert "position:fixed" in s["snippets"]["FLOAT"] and "position:fixed" not in s["snippets"]["INLINE"]
    # Le clic : compté côté Immo100, puis lien suivi de Bob, puis WhatsApp de l'agence avec le message déjà écrit.
    r = await client.get(f"/immo100/q/{code}", headers={"user-agent": PHONE_UA}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("https://agenc-ai.com/bob/w/" + kit.SITE_CP_PREFIX)
    cp = (await db_session.execute(select(ContactPoint).where(ContactPoint.tenant_id == a.tenant_id))).scalar_one()
    assert cp.name == "Site internet" and cp.channel == "WEBSITE"
    page = await client.get(f"/w/{cp.code}", headers={"user-agent": PHONE_UA})
    assert "wa.me/33412345678" in page.text and f"[W:{cp.code}]" in unquote(page.text)
    k = (await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)).json()
    assert k["site"]["clicks_month"] == 1 and any(x["support"] == "SITEWA" for x in k["month"]["supports"])
    # Le message se change sans toucher au code collé (une ligne, sans crochets réservés au suivi).
    saved = await client.put("/api/v1/tenants/me/immo100/kit/site", headers=headers,
                             json={"message": "  Bonjour,\n je viens de [votre] site  "})
    assert saved.json()["message"] == "Bonjour, je viens de (votre) site"
    assert (await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)).json()["site"]["snippets"] == s["snippets"]
    assert (await client.put("/api/v1/tenants/me/immo100/kit/site", headers=headers, json={"message": "   "})).json()["message"] == kit.SITE_GREETING


@pytest.mark.asyncio
async def test_disconnected_whatsapp_falls_back_to_the_fiche(client, db_session, site):
    a, headers = await verified(db_session)
    await _connect(db_session, a)
    code = (await client.get("/api/v1/tenants/me/immo100/kit", headers=headers)).json()["site"]["url"].rsplit("/", 1)[1]
    account = (await db_session.execute(select(WhatsAppAccount).where(WhatsAppAccount.tenant_id == a.tenant_id))).scalar_one()
    await db_session.delete(account)
    await db_session.commit()
    r = await client.get(f"/immo100/q/{code}", headers={"user-agent": PHONE_UA}, follow_redirects=False)
    assert r.headers["location"] == f"https://immo100.fr/agence/{a.slug}/"


def test_dashboard_card():
    for marker in ('<div id="immo-site-card" class="immo-site-card"></div>', "function renderImmoSite()",
                   '"/api/v1/tenants/me/immo100/kit/site"', "Bouton WhatsApp pour votre site", "Envoyer à mon webmaster",
                   "Connectez d'abord votre WhatsApp pour que Bob réponde aux visiteurs de votre site.", "immoSite = k.site || null;",
                   "renderImmoSite();\n}"):
        assert marker in HTML, marker
