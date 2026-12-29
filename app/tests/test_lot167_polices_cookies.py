"""
Lot 167 (28/12, audit juridique du 27/12) — polices hébergées par AgenC'AI et Immo100 (plus aucune requête vers Google),
plus de cookies de suivi « bob_p » et « bob_src » (choix A de Thérèse : le code reste dans l'adresse de la page et part en
en-tête pendant la visite), paragraphe « Cookies et stockage » dans les deux politiques de confidentialité.
"""
import re
from pathlib import Path

import pytest

from app.core.security_headers import csp_policy
from app.services import ad_links, immo100_legal, prospection as pros

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
PAGES = ["agencai/formations/index.html", "agencai/index.html", "dashboard/index.html", "landing/index.html",
         "legal/cgu.html", "legal/formations.html", "legal/mentions-legales.html", "legal/privacy.html", "m/index.html",
         "superadmin/index.html", "instant-demo/index.html"]


def test_no_page_or_generator_calls_google_fonts():
    for path in list((ROOT / "static").rglob("*.html")) + list((ROOT / "services").glob("*.py")) + list((ROOT / "api").rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "fonts.googleapis" not in text and "fonts.gstatic" not in text, path


def test_pages_load_our_font_file():
    for page in PAGES[:-1]:
        html = (STATIC / page).read_text(encoding="utf-8")
        expected = "../fonts/polices.css" if page in ("dashboard/index.html", "m/index.html") else "/fonts/polices.css"
        assert f'<link href="{expected}" rel="stylesheet">' in html, page


def test_font_files_and_licences_are_there():
    css = (STATIC / "fonts" / "polices.css").read_text(encoding="utf-8")
    for family in ("Plus Jakarta Sans", "Manrope", "Bricolage Grotesque", "Instrument Sans", "Instrument Serif"):
        assert f"font-family: '{family}'" in css, family
        assert "SIL Open Font License" in (STATIC / "fonts" / f"OFL-{family.replace(' ', '-')}.txt").read_text(encoding="utf-8")
    for name in re.findall(r"url\(([^)]+)\)", css):
        assert (STATIC / "fonts" / name).stat().st_size > 5000, name
    immo = (STATIC / "immo100" / "polices.css").read_text(encoding="utf-8")
    assert "Bricolage Grotesque" in immo and "Instrument Sans" in immo and "Manrope" not in immo
    for name in re.findall(r"url\(([^)]+)\)", immo):
        assert (STATIC / "immo100" / name).exists(), name


def test_csp_refuses_google_fonts():
    policy = csp_policy()
    assert "font-src 'self' data:;" in policy + ";" and "googleapis" not in policy and "gstatic" not in policy


@pytest.mark.asyncio
async def test_immo100_pages_use_their_own_fonts(client):
    from app.services import immo100_pages

    assert immo100_pages.fonts().endswith('polices.css" rel="stylesheet">') and "/static/polices.css" in immo100_pages.fonts()
    css = await client.get("/immo100/static/polices.css")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
    font = await client.get("/immo100/static/bricolage-grotesque-latin-standard-normal.woff2")
    assert font.status_code == 200 and font.headers["content-type"] == "font/woff2"
    assert (await client.get("/fonts/manrope-latin-wght-normal.woff2")).status_code == 200


def test_tracking_cookies_are_gone():
    assert not hasattr(pros, "COOKIE") and not hasattr(ad_links, "COOKIE")
    source = (ROOT / "api" / "prospects" / "routes.py").read_text(encoding="utf-8")
    assert "pros.COOKIE" not in source and "ad_links.COOKIE" not in source and "_set_cookie" not in source
    for name in ("bob_p", "bob_src"):
        for path in list((ROOT / "api").rglob("*.py")) + list((ROOT / "services").glob("*.py")):
            assert f'"{name}"' not in path.read_text(encoding="utf-8"), (name, path)


def test_visit_code_comes_from_the_header():
    req = type("R", (), {"headers": {"x-bob-prospect": " AbC123 ", "x-bob-source": "fb-noel"}})()
    assert pros.visit_code(req) == "abc123" and pros.visit_code(req, ad_links.HEADER) == "fb-noel"
    assert pros.visit_code(None) == "" and pros.visit_code(type("R", (), {"headers": {}})()) == ""
    assert len(pros.visit_code(type("R", (), {"headers": {"x-bob-prospect": "a" * 80}})())) == 48


@pytest.mark.asyncio
async def test_demo_page_sets_no_cookie_and_sends_the_code(client):
    r = await client.get("/demo/?secteur=commerce&p=abc234&src=fb-noel",
                         headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120"})
    assert r.status_code == 200 and "set-cookie" not in r.headers
    html = (STATIC / "instant-demo" / "index.html").read_text(encoding="utf-8")
    assert 'out["X-Bob-Prospect"] = p' in html and 'out["X-Bob-Source"] = src' in html and 'params.set("vu", "1")' in html
    assert 'fetch(API_BASE + "/api/v1/demo/sectors", { headers: VISIT_HEADERS })' in html
    assert "body: formData, headers: VISIT_HEADERS" in html and "...VISIT_HEADERS," in html
    dash = (STATIC / "dashboard" / "index.html").read_text(encoding="utf-8")
    assert '"/api/v1/auth/signup-options", { headers: visitHeaders() }' in dash and "...visitHeaders()," in dash


def test_privacy_policies_describe_cookies_and_storage():
    page = (STATIC / "legal" / "privacy.html").read_text(encoding="utf-8")
    for must in ("Cookies et stockage dans le navigateur", "ni pixel de réseau social",
                 "aucune donnée n'est envoyée à Google ou à un autre tiers", "15 jours après votre dernière visite",
                 "l'accès à une démonstration sur invitation (30 jours)", "Ces éléments ne demandent pas votre accord",
                 "Cookies and browser storage", "no data is sent to Google", "Dernière mise à jour : 29 décembre 2026"):
        assert must in page, must
    assert "reconnaissance d'un professionnel arrivé par une invitation personnelle" not in page
    assert "### Cookies et stockage dans le navigateur" in immo100_legal.PRIVACY
    assert "aucune donnée n'est envoyée à Google" in immo100_legal.PRIVACY
    assert "Ses polices de caractères sont hébergées sur nos serveurs" in immo100_legal.MENTIONS
