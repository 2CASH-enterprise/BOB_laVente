"""
Lot 141 (21/12, validé par Thérèse) — Immo100 : « C'est mon agence ». Revendication en 3 étapes (vous, vérification,
code et compte) ; code à l'adresse validée de l'agence ou à l'e-mail du domaine, ou justificatif vérifié dans le
Super Admin ; espace de l'agence créé en arrière-plan (Agence immobilière, gratuit, sans pré-inscription) et connexion
directe sur « Ma fiche Immo100 » ; fiche vérifiée complétée par l'agence (téléphone, site, horaires, présentation,
logo, photo, biens disponibles) ; une fiche déjà vérifiée ne se revendique pas une seconde fois sans l'équipe.
"""
import io
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.security import create_access_token, create_superadmin_access_token, hash_password
from app.models.immo100 import DirectoryAgency, DirectoryClaim
from app.models.product import Product
from app.models.superadmin_user import SuperAdminUser
from app.models.tenant import Tenant, TenantPlan
from app.models.user import Role, User
from app.services import email_service, immo100, immo100_claims, immo100_pages, immo100_sirene, preregistration

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw) or True)
    return sent


@pytest.fixture(autouse=True)
def _dirs(monkeypatch, tmp_path):
    monkeypatch.setattr(immo100_claims, "DOC_DIR", tmp_path / "docs")
    monkeypatch.setattr(immo100, "MEDIA_DIR", tmp_path / "media")
    immo100._PRICE_CACHE.clear()


async def agency(db, name="Lumière Immobilier", *, email="contact@lumiere-immo.fr", status="VALIDATED",
                 website="https://www.lumiere-immo.fr/", **extra):
    siret = f"{uuid.uuid4().int % 10 ** 14:014d}"
    a = DirectoryAgency(siret=siret, siren=siret[:9], slug=immo100_sirene.slug_for(name, siret), name=name,
                        legal_name=f"{name} SARL", city="lyon", zone="lyon-3e", postal_code="69003", commune="Lyon 3e",
                        address="12 avenue Félix Faure", seen_at=NOW, opt_out_token=uuid.uuid4().hex,
                        contact_status=status, contact_email=email, website=website, created_on=date(2012, 5, 3), **extra)
    db.add(a)
    await db.commit()
    return a


async def member(db, *roles):
    m = SuperAdminUser(email=f"{uuid.uuid4().hex[:8]}@agencai.ci", full_name="Awa Koné",
                       hashed_password=hash_password("motdepasse-123"), roles=list(roles), active=True)
    db.add(m)
    await db.commit()
    return {"Authorization": f"Bearer {create_superadmin_access_token(m.id)}"}


ME = {"first_name": "Claire", "last_name": "Martin", "role": "Gérant ou gérante", "email": "claire@lumiere-immo.fr",
      "phone": "06 12 34 56 78", "consent": True}


async def start(client, a, **change):
    return await client.post("/api/v1/immo100/revendications", json={**ME, "agency": a.slug, **change})


def code_in(mail) -> str:
    return re.search(r"\n(\d{6})\n", mail["body"]).group(1)


async def claim_until_code(client, a, mails, method="AGENCY_EMAIL", **change):
    r = await start(client, a, **change)
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    sent = await client.post(f"/api/v1/immo100/revendications/{token}/code", json={"method": method})
    assert sent.status_code == 200, sent.text
    return token, code_in(mails[-1]), sent.json()["target"]


# --- Méthodes de vérification ----------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_methods_depend_on_the_validated_contact_and_domain(db_session):
    a = await agency(db_session)
    codes = lambda email: [m["code"] for m in immo100_claims.methods(a, email)]  # noqa: E731
    assert codes("claire@lumiere-immo.fr") == ["AGENCY_EMAIL", "DOMAIN_EMAIL", "DOCUMENT"]
    assert codes("claire@paris.lumiere-immo.fr") == ["AGENCY_EMAIL", "DOMAIN_EMAIL", "DOCUMENT"]
    assert codes("claire@faux-lumiere-immo.fr") == ["AGENCY_EMAIL", "DOCUMENT"]
    assert codes("claire@gmail.com") == ["AGENCY_EMAIL", "DOCUMENT"]
    assert immo100_claims.methods(a, "x@y.fr")[0]["target"] == "c•••••@lumiere-immo.fr"  # jamais l'adresse en clair
    gmail = await agency(db_session, "Agence Gmail", email="agence.lumiere@gmail.com", website=None)
    assert [m["code"] for m in immo100_claims.methods(gmail, "pirate@gmail.com")] == ["AGENCY_EMAIL", "DOCUMENT"]
    proposed = await agency(db_session, "Agence Proposée", status="PROPOSED")
    assert [m["code"] for m in immo100_claims.methods(proposed, "claire@lumiere-immo.fr")] == ["DOCUMENT"]
    manual = await agency(db_session, "Agence Site Saisi", status="NO_EMAIL", email=None, website_source="MANUAL")
    assert [m["code"] for m in immo100_claims.methods(manual, "claire@lumiere-immo.fr")] == ["DOMAIN_EMAIL", "DOCUMENT"]
    opted = await agency(db_session, "Agence Désinscrite", opted_out_at=NOW)
    assert "AGENCY_EMAIL" not in [m["code"] for m in immo100_claims.methods(opted, "x@y.fr")]


@pytest.mark.asyncio
async def test_step_one_checks_every_field(client, db_session, mails):
    a = await agency(db_session)
    for change, field in (({"first_name": ""}, "first_name"), ({"last_name": " "}, "last_name"),
                          ({"role": "Patron"}, "role"), ({"email": "pas-un-mail"}, "email"),
                          ({"phone": "123"}, "phone"), ({"consent": False}, "consent")):
        r = await start(client, a, **change)
        assert r.status_code == 422 and r.json()["detail"]["field"] == field, change
    assert (await start(client, a, website="robot")).status_code == 400
    db_session.add(User(tenant_id=uuid.uuid4(), email="claire@lumiere-immo.fr", hashed_password="x", full_name="Claire", role=Role.OWNER))
    await db_session.commit()
    taken = await start(client, a)
    assert taken.status_code == 409 and taken.json()["detail"]["field"] == "email"
    assert (await client.post("/api/v1/immo100/revendications", json={**ME, "agency": "inconnue"})).status_code == 404
    assert mails == []


# --- Code, puis espace créé en arrière-plan ------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_code_creates_the_agency_space_and_logs_in_directly(client, db_session, mails):
    a = await agency(db_session)
    token, code, target = await claim_until_code(client, a, mails)
    assert target == "c•••••@lumiere-immo.fr" and mails[-1]["to"] == "contact@lumiere-immo.fr"
    assert "Claire Martin" in mails[-1]["body"] and "30 minutes" in mails[-1]["body"]
    claim = (await db_session.execute(select(DirectoryClaim))).scalar_one()
    assert claim.code_hash and code not in claim.code_hash and len(token) > 20 and claim.token_hash != token
    short = await client.post(f"/api/v1/immo100/revendications/{token}/verifier", json={"code": code, "password": "court"})
    assert short.status_code == 422 and short.json()["detail"]["field"] == "password"
    ok = await client.post(f"/api/v1/immo100/revendications/{token}/verifier",
                           json={"code": f" {code} ", "password": "un-bon-mot-de-passe"})
    assert ok.status_code == 200, ok.text
    url = ok.json()["url"]
    assert "/dashboard/?connexion=" in url and url.endswith("&rubrique=immo100")
    await db_session.refresh(a)
    tenant = await db_session.get(Tenant, a.tenant_id)
    assert immo100.verified(a) and tenant.name == "Lumière Immobilier"
    assert (tenant.business_type, tenant.country, tenant.currency, tenant.plan, tenant.created_via) == \
        ("REAL_ESTATE", "FR", "EUR", TenantPlan.FREE, "IMMO100")
    assert tenant.business_type_chosen_at is not None and tenant.cgu_version and tenant.cgu_accepted_at is not None
    assert tenant.real_estate_profile["status"] == "AGENCE" and "Félix Faure" in tenant.real_estate_profile["address"]
    assert not preregistration.is_locked(tenant)  # jamais en pré-inscription
    owner = (await db_session.execute(select(User).where(User.tenant_id == tenant.id))).scalar_one()
    assert owner.role == Role.OWNER and owner.email == "claire@lumiere-immo.fr" and owner.full_name == "Claire Martin"
    login = await client.post("/api/v1/auth/login", data={"username": owner.email, "password": "un-bon-mot-de-passe"})
    assert login.status_code == 200
    magic = await client.post("/api/v1/auth/magic", json={"token": url.split("connexion=")[1].split("&")[0]})
    assert magic.status_code == 200 and magic.json()["access_token"]
    await db_session.refresh(claim)
    assert claim.status == "VERIFIED" and claim.code_hash is None
    assert any("[Immo100] Fiche vérifiée" in m["subject"] for m in mails)
    again = await client.post(f"/api/v1/immo100/revendications/{token}/verifier",
                              json={"code": code, "password": "un-bon-mot-de-passe"})
    assert again.status_code == 409


@pytest.mark.asyncio
async def test_domain_email_code_goes_to_the_claimant(client, db_session, mails):
    a = await agency(db_session)
    token, code, target = await claim_until_code(client, a, mails, method="DOMAIN_EMAIL")
    assert target == "claire@lumiere-immo.fr" and mails[-1]["to"] == "claire@lumiere-immo.fr"
    gmail = await start(client, a, email="claire@gmail.com")
    refused = await client.post(f"/api/v1/immo100/revendications/{gmail.json()['token']}/code", json={"method": "DOMAIN_EMAIL"})
    assert refused.status_code == 422
    doc = await client.post(f"/api/v1/immo100/revendications/{gmail.json()['token']}/code", json={"method": "DOCUMENT"})
    assert doc.status_code == 422


@pytest.mark.asyncio
async def test_wrong_codes_expiry_and_resend_limits(client, db_session, mails):
    a = await agency(db_session)
    token, code, _ = await claim_until_code(client, a, mails)
    soon = await client.post(f"/api/v1/immo100/revendications/{token}/code", json={"method": "AGENCY_EMAIL"})
    assert soon.status_code == 429  # une minute entre deux envois
    wrong = "000000" if code != "000000" else "111111"
    for left in (4, 3, 2, 1):
        r = await client.post(f"/api/v1/immo100/revendications/{token}/verifier", json={"code": wrong, "password": "un-bon-mot-de-passe"})
        assert r.status_code == 400 and f"{left} essai" in r.json()["detail"]["message"]
    last = await client.post(f"/api/v1/immo100/revendications/{token}/verifier", json={"code": wrong, "password": "un-bon-mot-de-passe"})
    assert last.status_code == 400 and "nouveau code" in last.json()["detail"]["message"]
    blocked = await client.post(f"/api/v1/immo100/revendications/{token}/verifier", json={"code": code, "password": "un-bon-mot-de-passe"})
    assert blocked.status_code == 429  # même le bon code ne passe plus
    claim = (await db_session.execute(select(DirectoryClaim))).scalar_one()
    claim.last_sent_at = immo100_claims.now_utc() - timedelta(minutes=2)
    await db_session.commit()
    assert (await client.post(f"/api/v1/immo100/revendications/{token}/code", json={"method": "AGENCY_EMAIL"})).status_code == 200
    fresh = code_in(mails[-1])
    claim.code_expires_at = immo100_claims.now_utc() - timedelta(seconds=1)
    await db_session.commit()
    expired = await client.post(f"/api/v1/immo100/revendications/{token}/verifier", json={"code": fresh, "password": "un-bon-mot-de-passe"})
    assert expired.status_code == 400 and "expiré" in expired.json()["detail"]["message"]
    claim.code_sends, claim.last_sent_at = immo100_claims.MAX_SENDS, None
    await db_session.commit()
    assert (await client.post(f"/api/v1/immo100/revendications/{token}/code", json={"method": "AGENCY_EMAIL"})).status_code == 429
    await db_session.refresh(a)
    assert a.tenant_id is None


@pytest.mark.asyncio
async def test_a_verified_fiche_is_not_claimed_twice_automatically(client, db_session, mails):
    a = await agency(db_session)
    token, code, _ = await claim_until_code(client, a, mails)
    assert (await client.post(f"/api/v1/immo100/revendications/{token}/verifier",
                              json={"code": code, "password": "un-bon-mot-de-passe"})).status_code == 200
    other = await start(client, a, email="paul@lumiere-immo.fr", first_name="Paul")
    assert [m["code"] for m in other.json()["methods"]] == ["DOCUMENT"]
    assert (await client.post(f"/api/v1/immo100/revendications/{other.json()['token']}/code",
                              json={"method": "AGENCY_EMAIL"})).status_code == 422
    # Deux personnes avaient reçu un code avant la vérification : la seconde attend l'équipe.
    b = await agency(db_session, "Agence Double")
    t1, c1, _ = await claim_until_code(client, b, mails, email="un@lumiere-immo.fr")
    claim2 = await start(client, b, email="deux@lumiere-immo.fr")
    t2 = claim2.json()["token"]
    await client.post(f"/api/v1/immo100/revendications/{t2}/code", json={"method": "DOMAIN_EMAIL"})
    c2 = code_in(mails[-1])
    assert (await client.post(f"/api/v1/immo100/revendications/{t1}/verifier", json={"code": c1, "password": "un-bon-mot-de-passe"})).status_code == 200
    late = await client.post(f"/api/v1/immo100/revendications/{t2}/verifier", json={"code": c2, "password": "un-bon-mot-de-passe"})
    assert late.status_code == 409 and "équipe Immo100" in late.json()["detail"]["message"]
    second = (await db_session.execute(select(DirectoryClaim).where(DirectoryClaim.email == "deux@lumiere-immo.fr"))).scalar_one()
    assert second.status == "REVIEW"
    sales = await member(db_session, "SALES")
    row = next(x for x in (await client.get("/api/v1/superadmin/immo100/claims", headers=sales)).json()["rows"]
               if x["email"] == "deux@lumiere-immo.fr")
    assert row["already_verified"]
    assert (await client.post(f"/api/v1/superadmin/immo100/claims/{second.id}/approve", headers=sales)).status_code == 409
    assert (await client.post(f"/api/v1/immo100/revendications/{t2}/code", json={"method": "DOMAIN_EMAIL"})).status_code == 409
    assert (await db_session.execute(select(User).where(User.email == "deux@lumiere-immo.fr"))).scalar_one_or_none() is None


# --- Justificatif et Super Admin ---------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_document_is_reviewed_in_superadmin_then_space_opens_by_email(client, db_session, mails):
    a = await agency(db_session, email=None, status="NO_EMAIL", website=None)
    r = await start(client, a, email="claire@gmail.com")
    token = r.json()["token"]
    url = f"/api/v1/immo100/revendications/{token}/justificatif"
    bad = await client.post(url, files={"file": ("x.txt", b"hello", "text/plain")}, data={"doc_type": "KBIS"})
    assert bad.status_code == 422 and bad.json()["detail"]["field"] == "file"
    kind = await client.post(url, files={"file": ("k.pdf", PDF, "application/pdf")}, data={"doc_type": "AUTRE"})
    assert kind.status_code == 422 and kind.json()["detail"]["field"] == "doc_type"
    ok = await client.post(url, files={"file": ("k.pdf", PDF, "application/pdf")}, data={"doc_type": "KBIS"})
    assert ok.status_code == 200 and "48 heures" in ok.json()["message"]
    claim = (await db_session.execute(select(DirectoryClaim))).scalar_one()
    assert claim.status == "REVIEW" and (immo100_claims.DOC_DIR / claim.document_path).read_bytes() == PDF
    assert "app/static" not in str(immo100_claims.DOC_DIR)
    assert {m["to"] for m in mails} == {"contact@agenc-ai.com", "claire@gmail.com"}
    reader, sales = await member(db_session, "READONLY"), await member(db_session, "SALES")
    rows = (await client.get("/api/v1/superadmin/immo100/claims", headers=reader)).json()
    assert rows["rows"][0]["status"] == "REVIEW" and rows["rows"][0]["has_document"] and rows["rows"][0]["document_type"] == "Extrait K-bis"
    o = (await client.get("/api/v1/superadmin/immo100/overview?city=lyon", headers=reader)).json()
    assert o["open_claims"] == 1 and o["verified"] == 0
    doc = await client.get(f"/api/v1/superadmin/immo100/claims/{claim.id}/document", headers=reader)
    assert doc.status_code == 200 and doc.content == PDF and doc.headers["cache-control"] == "no-store"
    assert (await client.get(f"/api/v1/superadmin/immo100/claims/{claim.id}/document")).status_code in (401, 403)
    assert (await client.post(f"/api/v1/superadmin/immo100/claims/{claim.id}/approve", headers=reader)).status_code == 403
    mails.clear()
    approved = await client.post(f"/api/v1/superadmin/immo100/claims/{claim.id}/approve", headers=sales)
    assert approved.status_code == 200
    await db_session.refresh(a)
    assert immo100.verified(a) and a.contact_email == "claire@gmail.com" and immo100.reachable(a)
    welcome = next(m for m in mails if m["to"] == "claire@gmail.com")
    assert "/dashboard/?connexion=" in welcome["body"] and "rubrique=immo100" in welcome["body"]
    assert "24 heures" in welcome["body"]
    await db_session.refresh(claim)
    assert claim.status == "VERIFIED" and claim.decided_by == "Awa Koné"
    assert (await client.post(f"/api/v1/superadmin/immo100/claims/{claim.id}/approve", headers=sales)).status_code == 409


@pytest.mark.asyncio
async def test_superadmin_refuses_with_a_reason_sent_by_email(client, db_session, mails):
    a = await agency(db_session)
    r = await start(client, a)
    await client.post(f"/api/v1/immo100/revendications/{r.json()['token']}/justificatif",
                      files={"file": ("c.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20, "image/png")}, data={"doc_type": "CARTE_PRO"})
    claim = (await db_session.execute(select(DirectoryClaim))).scalar_one()
    sales = await member(db_session, "SALES")
    bad = await client.post(f"/api/v1/superadmin/immo100/claims/{claim.id}/refuse", headers=sales, json={"reason": "BOF"})
    assert bad.status_code == 422
    mails.clear()
    ok = await client.post(f"/api/v1/superadmin/immo100/claims/{claim.id}/refuse", headers=sales, json={"reason": "ILLISIBLE"})
    assert ok.status_code == 200
    assert mails[0]["to"] == "claire@lumiere-immo.fr" and immo100_claims.REFUSAL_REASONS["ILLISIBLE"] in mails[0]["body"]
    await db_session.refresh(a)
    assert a.tenant_id is None


@pytest.mark.asyncio
async def test_purge_erases_documents_and_unfinished_claims(db_session, client, mails):
    a = await agency(db_session)
    r = await start(client, a)
    await client.post(f"/api/v1/immo100/revendications/{r.json()['token']}/justificatif",
                      files={"file": ("k.pdf", PDF, "application/pdf")}, data={"doc_type": "KBIS"})
    done = (await db_session.execute(select(DirectoryClaim))).scalar_one()
    done.status, done.decided_at = "REFUSED", NOW - timedelta(days=29)
    path = immo100_claims.DOC_DIR / done.document_path
    db_session.add(DirectoryClaim(agency_id=a.id, token_hash="a" * 64, first_name="A", last_name="B", role="Autre",
                                  email="old@x.fr", consent_at=NOW, status="STARTED", created_at=NOW - timedelta(days=8)))
    db_session.add(DirectoryClaim(agency_id=a.id, token_hash="b" * 64, first_name="A", last_name="B", role="Autre",
                                  email="new@x.fr", consent_at=NOW, status="CODE_SENT", created_at=NOW - timedelta(days=6)))
    await db_session.commit()
    first = await immo100_claims.purge(db_session, NOW)
    assert first == {"documents": 0, "unfinished": 1, "refused": 0} and path.exists()
    second = await immo100.purge(db_session, NOW + timedelta(days=2))
    assert second["claims"]["documents"] == 1 and not path.exists()
    await db_session.refresh(done)
    assert done.document_path is None
    emails = set((await db_session.execute(select(DirectoryClaim.email))).scalars())
    assert emails == {"claire@lumiere-immo.fr"}  # la demande inachevée a dépassé 7 jours à son tour


# --- Fiche vérifiée et espace de l'agence -------------------------------------------------------------------------

async def verified_agency(client, db_session, mails, name="Lumière Immobilier"):
    a = await agency(db_session, name)
    token, code, _ = await claim_until_code(client, a, mails, email=f"{uuid.uuid4().hex[:6]}@lumiere-immo.fr")
    assert (await client.post(f"/api/v1/immo100/revendications/{token}/verifier",
                              json={"code": code, "password": "un-bon-mot-de-passe"})).status_code == 200
    await db_session.refresh(a)
    owner = (await db_session.execute(select(User).where(User.tenant_id == a.tenant_id))).scalar_one()
    headers = {"Authorization": f"Bearer {create_access_token(user_id=owner.id, tenant_id=owner.tenant_id, role=owner.role.value)}"}
    return a, headers


def png(w=900, h=600) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGBA", (w, h), (10, 79, 69, 255)).save(out, "PNG")
    return out.getvalue()


@pytest.mark.asyncio
async def test_agency_completes_its_fiche_from_its_space(client, db_session, mails):
    a, headers = await verified_agency(client, db_session, mails)
    f = (await client.get("/api/v1/tenants/me/immo100", headers=headers)).json()
    assert f["linked"] and f["name"] == "Lumière Immobilier" and f["url"] == immo100.agency_url(a)
    body = {"public_phone": "04 12 34 56 78", "public_website": "lumiere-immo.fr", "hours": "Du lundi au samedi, 9 h – 19 h",
            "description": "Une équipe de quatre personnes,\n\n\n\nau cœur du 3e."}
    for change, message in (({"public_phone": "123"}, "numéro"), ({"public_website": "pas un site"}, "adresse web"),
                            ({"description": "x" * 601}, "600"), ({"hours": "x" * 201}, "200")):
        r = await client.put("/api/v1/tenants/me/immo100", headers=headers, json={**body, **change})
        assert r.status_code == 422 and message in r.json()["detail"], change
    saved = (await client.put("/api/v1/tenants/me/immo100", headers=headers, json=body)).json()
    assert saved["public_phone"] == "04 12 34 56 78" and saved["public_website"] == "https://lumiere-immo.fr"
    assert saved["description"] == "Une équipe de quatre personnes,\n\nau cœur du 3e."
    logo = await client.post("/api/v1/tenants/me/immo100/logo", headers=headers, files={"file": ("l.png", png(1200, 1200), "image/png")})
    assert logo.status_code == 200 and logo.json()["logo"].endswith(".jpg")
    name = logo.json()["logo"].rsplit("/", 1)[1]
    served = await client.get(f"/immo100/media/{name}")
    assert served.status_code == 200 and served.content[:3] == b"\xff\xd8\xff" and served.headers["content-type"] == "image/jpeg"
    from PIL import Image

    assert max(Image.open(io.BytesIO(served.content)).size) == 512
    junk = await client.post("/api/v1/tenants/me/immo100/photo", headers=headers, files={"file": ("p.png", b"pas une image", "image/png")})
    assert junk.status_code == 422
    assert (await client.get("/immo100/media/..%2F..%2Fmain.py")).status_code == 404
    (immo100.MEDIA_DIR / "notes.txt").write_text("privé")
    assert (await client.get("/immo100/media/notes.txt")).status_code == 404  # seuls les JPEG nommés par Immo100
    gone = await client.delete("/api/v1/tenants/me/immo100/logo", headers=headers)
    assert gone.json()["logo"] is None and not (immo100.MEDIA_DIR / name).exists()
    # Un autre compte n'a pas de fiche
    other = Tenant(name="Autre", country="FR", currency="EUR", email="autre@x.fr")
    db_session.add(other)
    await db_session.flush()
    u = User(tenant_id=other.id, email="autre@x.fr", hashed_password="x", full_name="Autre", role=Role.OWNER)
    db_session.add(u)
    await db_session.commit()
    h2 = {"Authorization": f"Bearer {create_access_token(user_id=u.id, tenant_id=other.id, role='OWNER')}"}
    assert (await client.get("/api/v1/tenants/me/immo100", headers=h2)).json() == {"linked": False}
    assert (await client.put("/api/v1/tenants/me/immo100", headers=h2, json=body)).status_code == 404
    agent = User(tenant_id=a.tenant_id, email="agent@lumiere-immo.fr", hashed_password="x", full_name="Agent", role=Role.AGENT)
    db_session.add(agent)
    await db_session.commit()
    h3 = {"Authorization": f"Bearer {create_access_token(user_id=agent.id, tenant_id=a.tenant_id, role='AGENT')}"}
    assert (await client.put("/api/v1/tenants/me/immo100", headers=h3, json=body)).status_code == 403


@pytest.mark.asyncio
async def test_verified_public_fiche_shows_badge_contact_and_available_listings(client, db_session, mails):
    a, headers = await verified_agency(client, db_session, mails)
    await client.put("/api/v1/tenants/me/immo100", headers=headers, json={
        "public_phone": "0412345678", "public_website": "https://lumiere-immo.fr", "hours": "9 h – 19 h",
        "description": "Votre agence du 3e <script>"})
    for name, status, price in (("T3 Part-Dieu", "Disponible", 320000), ("T2 vendu", "Vendu", 210000),
                                ("Studio loué", "Loué", 650)):
        db_session.add(Product(tenant_id=a.tenant_id, sku=uuid.uuid4().hex[:8], name=name, price=price, currency="EUR",
                               stock_quantity=1, bob_category="APARTMENT",
                               sheet={"status": status, "transaction": "Vente", "surface": "68", "rooms": "3",
                                      "district": "Part-Dieu"}))
    await db_session.commit()
    page = (await client.get(immo100.agency_url(a).replace("http://test", ""), headers={"user-agent": "Mozilla/5.0"})).text
    assert "Agence vérifiée" in page and "04 12 34 56 78" in page and 'href="tel:+33412345678"' in page
    assert "Votre agence du 3e &lt;script&gt;" in page and "<script>\n" not in page.split("Votre agence du 3e")[1][:30]
    assert "320 000 €" in page and "68 m²" in page and "Part-Dieu" in page and "210 000" not in page and "650 €" not in page
    assert "Fiche non revendiquée" not in page and "C'est mon agence" not in page
    assert '"telephone": "+33412345678"' in page


@pytest.mark.asyncio
async def test_unverified_fiche_links_to_the_claim_page(client, db_session):
    a = await agency(db_session)
    page = immo100_pages.agency_page(a, [], None)
    assert f'href="{immo100.claim_url(a)}"' in page and "Fiche non revendiquée" in page and 'id="claim"' not in page
    claim = await client.get(f"/immo100/revendiquer/{a.slug}/")
    text = claim.text
    assert claim.status_code == 200 and "Revendiquer votre fiche" in text and "noindex" in text
    for step in ("Vous", "Vérification", "Code et compte", "Valider et créer mon espace", "effacés 30 jours"):
        assert step in text
    assert (await client.get("/immo100/revendiquer/inconnue/")).status_code == 404


@pytest.mark.asyncio
async def test_ranking_puts_verified_agencies_first_without_payment(db_session):
    plain = await agency(db_session, "Agence Muette", email=None, status="TODO")
    reach = await agency(db_session, "Agence Joignable")
    ver = await agency(db_session, "Agence Vérifiée", tenant_id=uuid.uuid4(), verified_at=NOW)
    assert [x.name for x in immo100.ranked([plain, reach, ver], NOW)] == ["Agence Vérifiée", "Agence Joignable", "Agence Muette"]
    assert "Les agences vérifiées d'abord" in immo100_pages.ranking_page()
    assert "Agence vérifiée" in immo100_pages.agency_row(ver)


@pytest.mark.asyncio
async def test_agency_emails_point_to_claim_page_or_space(db_session):
    a = await agency(db_session)
    from app.models.immo100 import DirectoryRequest

    req = DirectoryRequest(agency_id=a.id, month="2026-12", project="ACHAT", message="Un T3", consent_at=NOW, outcome="SENT")
    assert immo100.pitch_url(a) in immo100.agency_request_email(a, req)[1]  # lot 150 : page « Vous êtes une agence »
    a.tenant_id, a.verified_at = uuid.uuid4(), NOW
    body = immo100.agency_notice_email(a, seller=False)[1]
    assert "/dashboard/" in body and immo100.pitch_url(a) not in body and "vous les recevez toutes" in body


# --- Écrans ---------------------------------------------------------------------------------------------------------

def test_dashboard_has_the_immo100_section_and_magic_rubrique():
    html = (ROOT / "static" / "dashboard" / "index.html").read_text()
    assert 'data-tab="immo100"' in html and 'id="tab-immo100"' in html and 'class="hidden" onclick="showTab(\'immo100\')"' in html
    assert 'pendingTab = magicRubrique === "immo100" ? "immo100" : "integrations";' in html
    assert '"overview", "immo100", "immokit", "communication", "conversations"' in html and "loadImmoLink();" in html
    assert "Vos 10 premières conversations sont offertes." in html
    section = html[html.index('<section id="tab-immo100"'):html.index('<section id="tab-conversations"')]
    assert "€" not in section  # aucun prix tant que l'offre n'est pas décidée


def test_superadmin_has_the_claims_panel():
    html = (ROOT / "static" / "superadmin" / "index.html").read_text()
    assert 'id="immo-claims"' in html and "loadImmoClaims();" in html and "immoClaimApprove(${jsArg(x.id)}" in html
    assert "/claims/${id}/document" in html and "Bearer" in html


def test_privacy_mentions_claims_and_documents():
    html = (ROOT / "static" / "legal" / "privacy.html").read_text()
    assert "C'est mon agence » (revendication d'une fiche)" in html and "30 jours après la décision" in html
    assert '"This is my agency" (claiming a listing)' in html


def test_documents_never_go_to_the_public_folder_or_git():
    from importlib import reload

    module = reload(immo100_claims)
    assert module.DOC_DIR.parts[-2:] == ("var", "immo100_docs")
    gitignore = (ROOT.parent / ".gitignore").read_text()
    assert "app/var/" in gitignore and "app/static/uploads/" in gitignore
