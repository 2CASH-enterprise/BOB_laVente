"""Lot 157 (25/12, textes validés par Thérèse) — mentions légales, conditions d'utilisation et politique de
confidentialité propres à Immo100 ; éditeur écrit « EI-N.BAKOUBA KALJOP » partout."""
from pathlib import Path

import pytest

from app.services import immo100, immo100_legal as legal, immo100_pages as pages

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_three_pages(client):
    notice = (await client.get("/immo100/mentions-legales/")).text
    assert "AgenC'AI</strong> (nom commercial), EI-N.BAKOUBA KALJOP" in notice and "132 945 858" in notice
    assert "Directeur de la publication : N. BAKOUBA KALJOP." in notice and "Hetzner Online GmbH" in notice
    assert "loi Hoguet" in notice and "Licence Ouverte 2.0" in notice and "Noé" not in notice
    terms = (await client.get("/immo100/cgu/")).text
    for text in ("Partie A — Particuliers", "Partie B — Agences immobilières", "règlement (UE) 2019/1150",
                 "annoncé 30 jours à l'avance", "au moins 15 jours avant d'entrer en vigueur", "Projet en cours de relecture juridique",
                 'href="https://agenc-ai.com/legal/cgu.html"', f'href="{immo100.url("classement/")}"'):
        assert text in terms, text
    assert "BAKOUBA" not in terms and "agent commercial" not in terms and "Thérèse" not in terms and "juriste" not in terms
    privacy = (await client.get("/immo100/confidentialite/")).text
    assert '<div class="legal-table"><table>' in privacy and "<th>Base légale</th>" in privacy
    assert "BAKOUBA" not in privacy and "Mistral AI" in privacy and "CNIL" in privacy
    for html in (notice, terms, privacy):
        assert f'href="{immo100.url("mentions-legales/")}"' in html and f'href="{immo100.url("confidentialite/")}"' in html
        assert "agenc-ai.com/legal/privacy.html" not in html


def test_markdown_rendering_escapes_and_links():
    out = legal.to_html("### Titre <b>\n- **gras** [lien](https://x.fr) [faux](javascript:alert(1))\n\n| A | B |\n|---|---|\n| 1 | 2 |")
    assert '<h2 class="d">Titre &lt;b&gt;</h2>' in out and "<strong>gras</strong>" in out
    assert '<a href="https://x.fr">lien</a>' in out and "javascript" not in out.replace("faux", "")
    assert "<th>A</th>" in out and "<td>2</td>" in out


@pytest.mark.asyncio
async def test_links_everywhere(client):
    home = (await client.get("/immo100/")).text
    assert f'href="{immo100.url("cgu/")}"' in home and "agenc-ai.com/legal/privacy.html" not in home
    assert immo100.url("confidentialite/") in pages.sitemap([], [])
    dash = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
    assert '<a href="/confidentialite/"' in dash and '<a href="/cgu/"' in dash
    claim = (ROOT / "services" / "immo100_pages.py").read_text(encoding="utf-8")
    assert "conditions d'utilisation d'Immo100</a> (partie « Agences »)" in claim
    privacy = (ROOT / "static" / "legal" / "privacy.html").read_text(encoding="utf-8")
    assert privacy.count('href="https://immo100.fr/confidentialite/"') == 4 and "Dernière mise à jour : 25 décembre 2026" in privacy
    mentions = (ROOT / "static" / "legal" / "mentions-legales.html").read_text(encoding="utf-8")
    assert "EI-N.BAKOUBA KALJOP" in mentions and "entrepreneur individuel (EI)" not in mentions
