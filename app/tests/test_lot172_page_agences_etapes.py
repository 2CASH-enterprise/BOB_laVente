"""
Lot 172 (28/12, maquette « Lot S » validée par Thérèse) — page « Vous êtes une agence » : les outils d'Immo100 en trois
étapes (gratuit, Bob, Naomy), trois bénéfices chacune, détail replié « Voir ce qui est inclus » (un seul ouvert à la fois).
Le tableau « non revendiquée / vérifiée » passe dans le détail de l'étape 1 ; « 10 conversations offertes » gardé ; Naomy
affichée normalement. Aucun prix.
"""
import re

import pytest

from app.services import immo100_pages as pages
from app.tests.test_lot140_immo100 import agency


def _main(html):
    return html.split("</style>", 2)[-1]


@pytest.mark.asyncio
async def test_three_steps_with_folded_details(client):
    html = (await client.get("/immo100/agences/")).text
    body = _main(html)
    assert body.count('<article class="pro-step') == 3 and body.count('class="pro-step star"') == 1
    assert [m for m in re.findall(r"Étape (\d)", body)] == ["1", "2", "3"]
    for key in ("trouvee", "bob", "naomy"):
        assert f'aria-controls="inclus-{key}"' in body and f'id="inclus-{key}" hidden' in body
    assert body.count('aria-expanded="false"') >= 3 and "Voir ce qui est inclus" in body
    for old in ("Ce que votre agence y gagne", "Fiche non revendiquée ou fiche vérifiée ?", "pro-table", "pro-missions"):
        assert old not in body, old
    assert "jamais les vendeurs" in body  # l'ancien tableau, dans le détail de l'étape 1
    assert "10 conversations offertes" in body and "Bientôt" not in body
    assert "Un mardi, 19 h 40" in body and "19 h 44" in body and "Mercredi 8 h" in body and "Bob remplace-t-il mes conseillers ?" in body
    assert "€" not in body and "agent commercial" not in body
    assert "querySelectorAll('.pro-step .more')" in body  # un seul détail ouvert à la fois


@pytest.mark.asyncio
async def test_single_main_call_to_action(client, db_session):
    body = _main((await client.get("/immo100/agences/")).text)
    assert "Trouver ma fiche" not in body and "Revendiquer ma fiche" not in body
    assert body.count("C&#39;est mon agence") + body.count("C'est mon agence") + body.count("C\\'est mon agence") >= 3
    a = await agency(db_session, status="VALIDATED", email="contact@lumiere.fr")
    mine = _main((await client.get(f"/immo100/agences/?fiche={a.slug}")).text)
    assert f"{a.name}, votre fiche vous attend." in mine and 'class="pro-stepsgrid"' in mine


def test_step_data_is_short():
    assert len(pages.PRO_STEPS) == 3
    for key, who, ico, title, lines, offer, star, dtitle, dsub, cols, note in pages.PRO_STEPS:
        assert len(lines) == 3 and all(len(x) <= 60 for x in lines), title
        assert len(cols) == 4 and ico in pages._PRO_ICONS
    assert [s[6] for s in pages.PRO_STEPS] == [False, True, False]
