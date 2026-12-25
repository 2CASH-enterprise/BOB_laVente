"""
Lot 150 (23/12, validé par Thérèse) — page « Vous êtes une agence » : ce que l'agence gagne à revendiquer sa fiche ;
décision « A » : une agence VÉRIFIÉE reçoit toutes les demandes (plus de limite d'une par mois) ; page adressée à
l'agence depuis les e-mails (?fiche=) ; lettre d'invitation par la poste avec un QR qui ouvre cette page.
"""
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models.immo100 import AgencyQrCode, DirectoryRequest
from app.services import immo100, immo100_kit as kit
from app.tests.test_lot140_immo100 import agency, member
from app.tests.test_lot145_kit_qr_immo100 import PHONE_UA, site, verified  # noqa: F401  (fixture site)

NOW = datetime(2027, 2, 3, 10, 0, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_page_sells_the_claim(client):
    html = (await client.get("/immo100/agences/")).text
    for text in ("Prenez-en les commandes.", "Ce que votre agence y gagne", "La visibilité", "Des contacts qualifiés",
                 "L&#x27;information du marché", "Des outils prêts à l&#x27;emploi", "Bob, l'assistant commercial de votre agence",
                 "Fiche non revendiquée ou fiche vérifiée ?", "Toutes, sans limite", "Vos questions", 'id="find-q"',
                 "Vos 10 premières conversations offertes", 'content="index,follow"'):
        assert text in html, text
    assert "agent commercial" not in html.replace("assistant commercial", "")  # jamais « agent commercial » (loi Hoguet)


@pytest.mark.asyncio
async def test_page_speaks_to_the_agency_from_an_email(client, db_session):
    a = await agency(db_session, status="VALIDATED", email="contact@lumiere.fr")
    html = (await client.get(f"/immo100/agences/?fiche={a.slug}")).text
    assert f"{a.name}, votre fiche vous attend." in html and immo100.claim_url(a) in html
    assert 'content="noindex,follow"' in html and 'id="find-q"' not in html
    a.removed_at = NOW
    await db_session.commit()
    assert "votre fiche vous attend" not in (await client.get(f"/immo100/agences/?fiche={a.slug}")).text
    assert "votre fiche vous attend" not in (await client.get("/immo100/agences/?fiche=nimporte-quoi")).text
    # Les e-mails aux agences non vérifiées mènent à cette page.
    assert immo100.pitch_url(a) in immo100._manage_line(a)


@pytest.mark.asyncio
async def test_verified_agency_receives_every_request(db_session, site, monkeypatch):
    sent = []
    monkeypatch.setattr(immo100, "_send", lambda **kw: _ok(sent, kw))
    a, _ = await verified(db_session)
    outcomes = [(await immo100.submit_request(db_session, a, project="ACHAT", message="Je cherche un T3", name="Awa",
                                              email=f"awa{i}@example.com", phone=None, now=NOW)).outcome for i in range(3)]
    assert outcomes == ["SENT", "SENT", "SENT"]
    other = await agency(db_session, status="VALIDATED", email="contact@autre.fr")
    outcomes = [(await immo100.submit_request(db_session, other, project="ACHAT", message="Je cherche", name="Léa",
                                              email="lea@example.com", phone=None, now=NOW)).outcome for _ in range(2)]
    assert outcomes == ["SENT", "QUOTA"]
    _, body = immo100.agency_notice_email(other, seller=False)
    assert "une fois votre fiche revendiquée (c'est gratuit), vous les recevez toutes" in body


async def _ok(sent, kw):
    sent.append(kw)
    return True


@pytest.mark.asyncio
async def test_postal_letters_with_qr_to_the_page(client, db_session, site):
    a = await agency(db_session, status="POSTAL")
    done, _ = await verified(db_session, name="Agence Déjà Vérifiée")
    done.contact_status = "POSTAL"
    await db_session.commit()
    sales = await member(db_session, "SALES")
    r = await client.get("/api/v1/superadmin/immo100/letters?city=lyon", headers=sales)
    assert r.status_code == 200 and "Objet : votre agence est sur Immo100" in r.text
    assert a.name in r.text and done.name not in r.text  # jamais de lettre à une fiche vérifiée
    qr = (await db_session.execute(select(AgencyQrCode).where(AgencyQrCode.agency_id == a.id))).scalar_one()
    assert qr.support == "LETTRE" and kit.short_label(qr) in r.text
    scan = await client.get(f"/immo100/q/{qr.code}", headers={"user-agent": PHONE_UA}, follow_redirects=False)
    assert scan.status_code == 302 and scan.headers["location"] == immo100.pitch_url(a) + "&o=l"  # lot 156 : origine « lettre »
    overview = (await client.get("/api/v1/superadmin/immo100/overview?city=lyon", headers=sales)).json()
    assert overview["letter_scans"] == 1
    one = await client.get(f"/api/v1/superadmin/immo100/agencies/{a.id}/letter", headers=sales)
    assert one.status_code == 200 and one.text.count('class="sheet"') == 1
    assert (await client.get(f"/api/v1/superadmin/immo100/agencies/{done.id}/letter", headers=sales)).status_code == 409


@pytest.mark.asyncio
async def test_letters_need_the_domain(client, db_session):
    await agency(db_session, status="POSTAL")
    sales = await member(db_session, "SALES")
    assert (await client.get("/api/v1/superadmin/immo100/letters?city=lyon", headers=sales)).status_code == 409


@pytest.mark.asyncio
async def test_hero_shows_the_agency_space_on_a_laptop(client):
    """Lot 150 b : à droite de l'accroche, l'espace agence (capture fictive) sur un écran d'ordinateur."""
    html = (await client.get("/immo100/agences/")).text
    assert 'class="pro-laptop"' in html and immo100.asset_url("espace-agence.jpg") in html and "données fictives" in html
    assert "pro-card" not in html.split("</style>", 2)[-1]  # l'ancienne carte d'exemple a disparu
    img = await client.get("/immo100/static/espace-agence.jpg")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg" and img.content[:3] == b"\xff\xd8\xff"


@pytest.mark.asyncio
async def test_menu_and_claim_button(client, db_session):
    """Lot 150 c : « Comment nous classons » quitte le menu du haut (reste dans le pied de page) ; menu « trois points » sur
    téléphone ; « Revendiquer ma fiche » remonte à la recherche (page générique) ou mène à la revendication (page adressée)."""
    html = (await client.get("/immo100/")).text
    top = html[html.index('<header class="top">'):html.index("</header>")]
    assert "Comment nous classons" not in top and 'class="menu-btn"' in top and 'aria-controls="menu-nav"' in top
    assert "Comment nous classons les agences</a>" in html  # pied de page (L111-7)
    page = (await client.get("/immo100/agences/")).text
    assert 'href="#ma-fiche">Revendiquer ma fiche</a>' in page and 'id="ma-fiche"' in page and "q.focus()" in page
    a = await agency(db_session, status="VALIDATED", email="contact@lumiere.fr")
    mine = (await client.get(f"/immo100/agences/?fiche={a.slug}")).text
    assert f'href="{immo100.claim_url(a)}">Revendiquer ma fiche</a>' in mine
