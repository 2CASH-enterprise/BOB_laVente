"""
Lot 169 (28/12, audit juridique du 27/12) — Immo100 et le règlement européen sur les services numériques (DSA) :
signalement des contenus illicites (article 16 : formulaire, accusé de réception, décision à l'auteur), décision
motivée à l'agence (article 17), point de contact (articles 11 et 12) et règles de modération dans les CGU (article 14).
"""
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models.immo100 import DirectoryReport
from app.models.tenant import Tenant, TenantPlan
from app.services import immo100, immo100_legal, immo100_notices as notices, immo100_pages
from app.tests.test_lot140_immo100 import agency, mails, member  # noqa: F401 — fixture « mails »

API = "/api/v1/immo100/signalements"
OK = {"kind": "ILLEGAL", "message": "Cette annonce refuse les candidats étrangers : c'est une discrimination.",
      "name": "Claire Martin", "email": "Claire@Exemple.fr", "good_faith": True}


async def _verified(db, email="agence@lumiere-immo.fr"):
    t = Tenant(name="Lumière Immobilier", country="FR", currency="EUR", email=f"t{uuid.uuid4().hex[:6]}@x.fr",
               plan=TenantPlan.FREE, business_type="REAL_ESTATE")
    db.add(t)
    await db.flush()
    return await agency(db, email=email, status="VALIDATED", tenant_id=t.id, verified_at=datetime.now(timezone.utc))


def _to(mails, address):
    return [m for m in mails if m["to"] == address]


@pytest.mark.asyncio
async def test_notice_from_a_fiche_gets_a_reference_and_an_acknowledgement(client, db_session, mails):
    a = await agency(db_session)
    r = await client.post(API, json={**OK, "agency": a.slug})
    assert r.status_code == 201 and r.json()["reference"].startswith("S-") and len(r.json()["reference"]) == 8
    report = (await db_session.execute(select(DirectoryReport).where(DirectoryReport.reference == r.json()["reference"]))).scalar_one()
    assert report.kind == "ILLEGAL" and report.agency_id == a.id and report.page_url == immo100.agency_url(a)
    assert report.name == "Claire Martin" and report.email == "claire@exemple.fr" and report.good_faith_at is not None
    ack = _to(mails, "claire@exemple.fr")
    assert len(ack) == 1 and ack[0]["subject"] == f"Immo100 — signalement reçu (réf. {report.reference})"
    assert "Bonjour Claire Martin" in ack[0]["body"] and "vous informera de sa décision par e-mail" in ack[0]["body"]
    team = [m for m in mails if m["subject"].startswith("[Immo100] Contenu illicite signalé")]
    assert len(team) == 1 and "discrimination" in team[0]["body"]


@pytest.mark.asyncio
async def test_notice_from_any_page_finds_the_fiche_or_not(client, db_session, mails):
    a = await agency(db_session)
    r = await client.post(API, json={**OK, "page": immo100.agency_url(a)})
    report = (await db_session.execute(select(DirectoryReport).where(DirectoryReport.reference == r.json()["reference"]))).scalar_one()
    assert report.agency_id == a.id
    r = await client.post(API, json={**OK, "page": immo100.url("biens/")})
    report = (await db_session.execute(select(DirectoryReport).where(DirectoryReport.reference == r.json()["reference"]))).scalar_one()
    assert report.agency_id is None and report.page_url == immo100.url("biens/")
    rows = (await client.get("/api/v1/superadmin/immo100/reports", headers=await member(db_session, "SALES"))).json()["rows"]
    assert any(x["agency"] is None and x["reference"] == report.reference for x in rows)


@pytest.mark.asyncio
@pytest.mark.parametrize("change, field", [
    ({"page": "https://example.com/x"}, "page"), ({"page": "javascript:alert(1)"}, "page"),
    ({"message": "faux"}, "message"), ({"name": ""}, "name"), ({"email": "pas-une-adresse"}, "email"),
    ({"good_faith": False}, "good_faith")])
async def test_a_notice_must_be_precise_and_in_good_faith(client, db_session, mails, change, field):
    body = {**OK, "page": immo100.url("biens/"), **change}
    r = await client.post(API, json=body)
    assert r.status_code == 422 and r.json()["detail"]["field"] == field
    assert mails == []


@pytest.mark.asyncio
async def test_decision_goes_to_the_notifier_and_to_the_verified_agency(client, db_session, mails):
    a = await _verified(db_session)
    ref = (await client.post(API, json={**OK, "agency": a.slug})).json()["reference"]
    report = (await db_session.execute(select(DirectoryReport).where(DirectoryReport.reference == ref))).scalar_one()
    sales = await member(db_session, "SALES")
    url = f"/api/v1/superadmin/immo100/reports/{report.id}/decision"
    # Retrait sans contenu visé ni fondement : refusé (article 17)
    bad = await client.post(url, headers=sales, json={"decision": "REMOVED", "reason": "Annonce discriminatoire."})
    assert bad.status_code == 422
    assert (await client.post(url, headers=sales, json={"decision": "NONE", "reason": "court"})).status_code == 422
    assert (await client.post(url, headers=await member(db_session, "READONLY"),
                              json={"decision": "NONE", "reason": "Rien d'illicite ici."})).status_code == 403
    # « Traité » sans décision : refusé pour un contenu illicite
    assert (await client.post(f"/api/v1/superadmin/immo100/reports/{report.id}/done", headers=sales)).status_code == 409
    mails.clear()
    ok = await client.post(url, headers=sales, json={
        "decision": "REMOVED", "reason": "L'annonce écartait des candidats selon leur origine.",
        "basis": "Article 1er de la loi du 6 juillet 1989 ; CGU d'Immo100, section 3 bis",
        "target": "La phrase « candidats étrangers s'abstenir » de la description"})
    assert ok.status_code == 200 and ok.json() == {"decision": "REMOVED", "agency_notified": True}
    notifier = _to(mails, "claire@exemple.fr")[0]
    assert notifier["subject"] == f"Immo100 — décision sur votre signalement (réf. {ref})"
    for must in ("nous avons retiré le contenu signalé", "Motif : L'annonce écartait", "Fondement : Article 1er",
                 "sans outil automatique", "une autre personne de l'équipe la réexaminera", "saisir le juge"):
        assert must in notifier["body"], must
    to_agency = _to(mails, "agence@lumiere-immo.fr")[0]
    assert to_agency["subject"] == "Immo100 — décision sur un contenu de votre fiche"
    for must in ("nous avons retiré le contenu suivant", "candidats étrangers s'abstenir", "Motif :", "Fondement :",
                 "sans outil automatique", "en répondant à cet e-mail", "saisir le juge"):
        assert must in to_agency["body"], must
    await db_session.refresh(report)
    assert report.handled_by == "Awa Koné" and report.agency_notified_at is not None and report.decision == "REMOVED"
    again = await client.post(url, headers=sales, json={"decision": "NONE", "reason": "Changement d'avis ici."})
    assert again.status_code == 422  # une seule décision
    row = next(x for x in (await client.get("/api/v1/superadmin/immo100/reports", headers=sales)).json()["rows"]
               if x["id"] == str(report.id))
    assert row["decision_label"] == "Contenu retiré" and row["agency_notified"] is True


@pytest.mark.asyncio
async def test_no_action_tells_only_the_notifier(client, db_session, mails):
    a = await _verified(db_session)
    ref = (await client.post(API, json={**OK, "agency": a.slug})).json()["reference"]
    report = (await db_session.execute(select(DirectoryReport).where(DirectoryReport.reference == ref))).scalar_one()
    mails.clear()
    r = await client.post(f"/api/v1/superadmin/immo100/reports/{report.id}/decision", headers=await member(db_session, "SALES"),
                          json={"decision": "NONE", "reason": "Le texte ne contient aucune mention discriminatoire."})
    assert r.json() == {"decision": "NONE", "agency_notified": False}
    assert len(mails) == 1 and "nous n'avons pas retiré le contenu signalé" in mails[0]["body"]


@pytest.mark.asyncio
async def test_unclaimed_fiche_corrected_tells_no_agency(client, db_session, mails):
    a = await agency(db_session, email="contact@lumiere.fr", status="VALIDATED")
    ref = (await client.post(API, json={**OK, "agency": a.slug})).json()["reference"]
    report = (await db_session.execute(select(DirectoryReport).where(DirectoryReport.reference == ref))).scalar_one()
    mails.clear()
    r = await client.post(f"/api/v1/superadmin/immo100/reports/{report.id}/decision", headers=await member(db_session, "SALES"),
                          json={"decision": "CORRECTED", "reason": "Le nom affiché était celui d'une autre société.",
                                "basis": "CGU d'Immo100, A5", "target": "Le nom de l'agence"})
    assert r.json()["agency_notified"] is False and [m["to"] for m in mails] == ["claire@exemple.fr"]
    assert "nous avons corrigé la fiche concernée" in mails[0]["body"]


def test_clean_page_accepts_only_immo100():
    assert notices.clean_page(immo100.url("agence/x/")) == immo100.url("agence/x/")
    from urllib.parse import urlparse

    root = urlparse(immo100.url())
    assert notices.clean_page(f"https://autre-site.example{root.path}agence/x/") is None  # même chemin, autre domaine
    for bad in ("", "https://example.com/agence/x/", "ftp://" + immo100.url("x").split("://", 1)[1], "pas une adresse"):
        assert notices.clean_page(bad) is None


@pytest.mark.asyncio
async def test_report_page_and_footer_link(client, db_session):
    a = await agency(db_session)
    page = await client.get("/immo100/signaler/", params={"page": immo100.agency_url(a)})
    assert page.status_code == 200 and "noindex" in page.text and "Signaler un contenu illicite" in page.text
    assert f'value="{immo100.agency_url(a)}"' in page.text and immo100_pages.GOOD_FAITH in page.text
    assert 'name="kind" value="ILLEGAL"' in page.text and "sans outil automatique" in page.text
    outside = await client.get("/immo100/signaler/", params={"page": "https://example.com/"})
    assert 'name="page" type="url" maxlength="300" required value=""' in outside.text
    fiche = (await client.get(f"/immo100/agence/{a.slug}/")).text
    assert 'rel="nofollow">Signaler un contenu</a>' in fiche and "signaler/?page=" in fiche
    assert '<option value="ILLEGAL">Signaler un contenu illicite</option>' in fiche and 'name="good_faith"' in fiche
    assert immo100_pages.report_url() == immo100.url("signaler/")


def test_legal_texts():
    assert "### Point de contact (règlement européen sur les services numériques)" in immo100_legal.MENTIONS
    assert "en français ou en anglais" in immo100_legal.MENTIONS
    cgu = immo100_legal.CGU
    for must in ("### 3 bis. Signalement et modération des contenus", "déclaration de bonne foi",
                 "accusé de réception", "sans outil automatique", "le fondement", "saisir le juge compétent",
                 "aucune modération automatique"):
        assert must in cgu, must
    assert "signalement de contenu illicite" in immo100_legal.PRIVACY
    assert immo100.url("signaler/") in immo100_legal.page("cgu")


def test_superadmin_screen():
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "static" / "superadmin" / "index.html").read_text(encoding="utf-8")
    for must in ("function immoIllegalRow(x)", "Enregistrer la décision", "immoReportDecide(${jsArg(x.id)})",
                 "/decision`", "Fondement : loi ou article des CGU d'Immo100", "x.agency ? x.agency.name"):
        assert must in html, must
