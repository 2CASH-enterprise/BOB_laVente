"""
Lot 144 (21/12, validé par Thérèse) — Immo100, « Que cherchez-vous ? » : phrase → critères (règles sûres, l'IA ne
fait que compléter et ne répond jamais), pastilles retirables, carrousel des biens DISPONIBLES des agences VÉRIFIÉES
seulement, prix et agences du quartier, alerte « nouveaux biens par e-mail » (double accord, arrêt en un clic,
6 mois), parcours vendeur (3 agences vérifiées au plus ; décision du 21/12 : en attendant l'abonnement Bob, les
estimations vont aux agences vérifiées), bande « Vous êtes une agence ? » avec suggestions.
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.immo100 import DirectoryAgency, DirectoryAlert, DirectoryRequest
from app.models.product import Product
from app.models.tenant import Tenant
from app.services import email_service, immo100, immo100_alerts, immo100_pages, immo100_search as find, immo100_sirene

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw) or True)
    return sent


@pytest.fixture(autouse=True)
def _no_cache():
    find._CACHE.clear()


async def agency(db, name="Lumière Immobilier", *, zone="lyon-4e", verified=True, email="contact@lumiere-immo.fr", **extra):
    siret = f"{uuid.uuid4().int % 10 ** 14:014d}"
    tenant_id = None
    if verified:
        tenant = Tenant(name=name, country="FR", currency="EUR", email=f"{uuid.uuid4().hex[:6]}@x.fr", business_type="REAL_ESTATE")
        db.add(tenant)
        await db.flush()
        tenant_id = tenant.id
    a = DirectoryAgency(siret=siret, siren=siret[:9], slug=immo100_sirene.slug_for(name, siret), name=name, city=zone.split("-")[0],
                        zone=zone, postal_code="69004", commune="Lyon 4e", address="1 rue X", seen_at=NOW,
                        opt_out_token=uuid.uuid4().hex, contact_status="VALIDATED" if email else "TODO", contact_email=email,
                        tenant_id=tenant_id, verified_at=NOW if verified else None, **extra)
    db.add(a)
    await db.commit()
    return a


async def listing(db, a, *, price=339000, kind="APPARTEMENT", rooms="3", surface="68", district="Croix-Rousse",
                  transaction="Vente", status="Disponible", text="Beau T3 avec balcon", created=None):
    p = Product(tenant_id=a.tenant_id, sku=uuid.uuid4().hex[:8], name=text, description=text, price=Decimal(price),
                currency="EUR", stock_quantity=1, bob_category=kind,
                sheet={"transaction": transaction, "rooms": rooms, "surface": surface, "district": district, "status": status})
    if created:
        p.created_at = created
    db.add(p)
    await db.commit()
    return p


# --- Lecture de la phrase --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("Un T3 avec balcon à la Croix-Rousse, 350 000 € maximum",
     {"type": "APPARTEMENT", "zone": "lyon-4e", "budget": 350000, "pieces": 3, "options": ["balcon"]}),
    ("maison 5 pièces jardin Rennes 450k€", {"type": "MAISON", "zone": "rennes", "budget": 450000, "pieces": 5, "options": ["jardin"]}),
    ("studio meublé à louer Lyon 7 800 €", {"projet": "LOCATION", "type": "APPARTEMENT", "zone": "lyon-7e", "budget": 800,
                                             "pieces": 1, "options": ["meuble"]}),
    ("appartement 60 m2 Lyon 6e budget 1,2 million", {"type": "APPARTEMENT", "zone": "lyon-6e", "budget": 1200000, "surface": 60}),
    ("T2 Rennes 35000 loyer 750 euros", {"projet": "LOCATION", "type": "APPARTEMENT", "zone": "rennes-35000", "budget": 750, "pieces": 2}),
    ("", {}),
])
def test_rules_read_the_sentence(text, expected):
    assert find.parse_rules(text) == expected


@pytest.mark.asyncio
async def test_ai_only_fills_what_rules_missed_and_is_checked():
    async def ai(text):
        return {"projet": "ACHAT", "type": "MAISON", "lieu": "Brotteaux", "budget": "900000", "pieces": 99,
                "surface": "75", "options": ["piscine", "jardin"]}
    c = await find.understand("Un T3 au calme dans le 6e côté parc", "ACHAT", ai)
    # Règles : T3 → appartement 3 pièces ; l'IA complète budget, surface, jardin ; « 99 pièces » et « piscine » écartés.
    assert c == {"projet": "ACHAT", "type": "APPARTEMENT", "zone": "lyon-6e", "budget": 900000, "pieces": 3, "surface": 75,
                 "options": ["jardin"]}
    calls = []

    async def counting(text):
        calls.append(text)
        return None
    await find.understand("maison Rennes", None, counting)
    await find.understand("maison Rennes", None, counting)
    assert len(calls) == 1  # même phrase : lue une seule fois


def test_criteria_round_trip_and_chips():
    c = {"projet": "LOCATION", "type": "APPARTEMENT", "zone": "lyon-4e", "budget": 900, "pieces": 2, "options": ["balcon", "meuble"]}
    from urllib.parse import parse_qsl
    params = dict(parse_qsl(find.to_query(c, "ma phrase")))
    assert find.from_query(params) == c and params["q"] == "ma phrase"
    labels = [label for _, label, _ in find.chips(c)]
    assert labels == ["Louer", "Appartement", "2 pièces et plus", "Lyon 4e", "900 € / mois max", "Balcon ou terrasse", "Meublé"]
    assert find.without(c, "options", "balcon")["options"] == ["meuble"] and "budget" not in find.without(c, "budget", "900")
    assert find.from_query({"zone": "paris-1er", "budget": "abc", "type": "CHATEAU"}) == {}
    assert find.clean({"pieces": 12, "surface": 3, "budget": 50}) == {} and find.clean({"pieces": "9"}) == {"pieces": 9}


# --- Biens -------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_only_available_listings_of_verified_agencies_match(db_session):
    a = await agency(db_session)
    other = await agency(db_session, "Agence Non Vérifiée", verified=False)
    good = await listing(db_session, a)
    await listing(db_session, a, status="Vendu", text="T3 vendu balcon")
    await listing(db_session, a, price=420000, text="T3 trop cher balcon")
    await listing(db_session, a, rooms="2", text="T2 balcon")
    await listing(db_session, a, district="Lyon 3e", text="T3 balcon dans le 3e")
    await listing(db_session, a, text="T3 sans extérieur")
    await listing(db_session, a, transaction="Location", price=1200, text="T3 à louer balcon")
    other_tenant = Tenant(name="x", country="FR", currency="EUR", email="y@x.fr")
    db_session.add(other_tenant)
    await db_session.flush()
    other.tenant_id = other_tenant.id  # rattachée mais pas vérifiée : ses biens n'apparaissent pas
    await db_session.commit()
    await listing(db_session, other, text="T3 balcon d'une agence non vérifiée")
    c = {"projet": "ACHAT", "type": "APPARTEMENT", "zone": "lyon-4e", "budget": 350000, "pieces": 3, "options": ["balcon"]}
    items = await find.search(db_session, c)
    assert [i["id"] for i in items] == [str(good.id)]
    assert items[0]["price"] == "339 000 €" and "T3" in items[0]["title"] and items[0]["visit_url"].endswith(f"?bien={good.id}#ask")
    rent = await find.search(db_session, {"projet": "LOCATION"})
    assert [i["price"] for i in rent] == ["1 200 € / mois"]
    city = await find.search(db_session, {"zone": "lyon"})
    assert len(city) == 6  # toute la ville : tous les biens disponibles de l'agence vérifiée (pas le vendu)


@pytest.mark.asyncio
async def test_search_flow_and_results_page(client, db_session, mails):
    a = await agency(db_session)
    await listing(db_session, a)
    r = await client.get("/immo100/chercher/", params={"projet": "ACHAT", "q": "T3 balcon Croix-Rousse 350 000 €"})
    assert r.status_code == 303 and "/immo100/biens/?" in r.headers["location"] and "zone=lyon-4e" in r.headers["location"]
    page = await client.get(r.headers["location"].replace("http://test", ""))
    html = page.text
    assert page.status_code == 200 and "1 bien correspond" in html and "339 000 €" in html and "Demander une visite" in html
    assert "Retirer : Lyon 4e" in html and "noindex" in html and "Recevoir les nouveaux biens par e-mail" in html
    assert "Les agences à Lyon 4e" in html
    empty = (await client.get("/immo100/biens/?zone=lyon-8e&type=MAISON")).text
    assert "Aucun bien ne correspond pour l'instant" in empty and "carousel" not in empty.split("<main")[1].split("Recevoir")[0]
    seller = await client.get("/immo100/chercher/", params={"projet": "ESTIMER", "q": "mon appartement de 68 m2 à Lyon 3e"})
    assert seller.status_code == 303 and "/immo100/vendre/?" in seller.headers["location"]
    assert "zone=lyon-3e" in seller.headers["location"] and "objectif=estimer" in seller.headers["location"] and "surface=68" in seller.headers["location"]


@pytest.mark.asyncio
async def test_visit_request_prefills_the_agency_form(client, db_session):
    a = await agency(db_session)
    p = await listing(db_session, a)
    sold = await listing(db_session, a, status="Vendu")
    page = (await client.get(f"{immo100.agency_url(a).replace('http://test', '')}?bien={p.id}")).text
    assert "Bien choisi" in page and "Je souhaite visiter ce bien" in page
    other = await agency(db_session, "Autre Agence")
    foreign = await listing(db_session, other)
    for bad in (str(sold.id), "pas-un-id", str(uuid.uuid4()), str(foreign.id)):
        assert "Bien choisi" not in (await client.get(f"{immo100.agency_url(a).replace('http://test', '')}?bien={bad}")).text


# --- Alertes -----------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_alert_double_opt_in_then_new_listings_only(client, db_session, mails):
    a = await agency(db_session)
    await listing(db_session, a, created=NOW - timedelta(days=3), text="Ancien T3 balcon")
    c = {"projet": "ACHAT", "zone": "lyon-4e", "options": ["balcon"]}
    bad = await client.post("/api/v1/immo100/alertes", json={"criteria": c, "email": "awa@exemple.fr", "consent": False})
    assert bad.status_code == 422 and bad.json()["detail"]["field"] == "consent"
    r = await client.post("/api/v1/immo100/alertes", json={"criteria": {**c, "zone": "paris"}, "email": "Awa@Exemple.fr", "consent": True})
    assert r.status_code == 201 and "confirmer" in r.json()["message"]
    alert = (await db_session.execute(select(DirectoryAlert))).scalar_one()
    assert alert.email == "awa@exemple.fr" and alert.criteria == {"projet": "ACHAT", "options": ["balcon"]}  # « paris » écarté
    assert mails[-1]["subject"] == "Confirmez votre alerte Immo100" and alert.token in mails[-1]["body"]
    assert (await immo100_alerts.run(db_session, NOW))["sent"] == 0  # pas confirmée : rien
    page = await client.get(f"/api/v1/immo100/alertes/{alert.token}/confirmer")
    assert page.status_code == 200 and "Alerte confirmée" in page.text
    await db_session.refresh(alert)
    alert.confirmed_at = alert.last_checked_at = NOW - timedelta(days=1)
    await db_session.commit()
    mails.clear()
    assert (await immo100_alerts.run(db_session, NOW))["sent"] == 0  # le bien d'avant la confirmation n'est pas envoyé
    await listing(db_session, a, created=NOW + timedelta(minutes=30), text="Nouveau T3 balcon")
    report = await immo100_alerts.run(db_session, NOW + timedelta(hours=1))
    assert report["sent"] == 1 and "1 nouveau bien" in mails[-1]["subject"] and "Nouveau" not in mails[-1]["subject"]
    assert f"/alertes/{alert.token}/arreter" in mails[-1]["body"] and mails[-1]["extra_headers"]["List-Unsubscribe"].endswith("arreter>")
    assert (await immo100_alerts.run(db_session, NOW + timedelta(hours=2)))["sent"] == 0  # déjà envoyé
    stop = await client.get(f"/api/v1/immo100/alertes/{alert.token}/arreter")
    assert stop.status_code == 200 and (await db_session.execute(select(DirectoryAlert))).scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_alert_limits_and_purge(db_session, mails):
    for _ in range(5):
        await immo100_alerts.create(db_session, "a@x.fr", {"zone": "lyon"}, NOW)
    with pytest.raises(immo100_alerts.AlertError):
        await immo100_alerts.create(db_session, "a@x.fr", {"zone": "lyon"}, NOW)
    rows = (await db_session.execute(select(DirectoryAlert))).scalars().all()
    rows[0].confirmed_at = NOW
    rows[1].expires_at = NOW - timedelta(seconds=1)
    for r in rows[2:]:
        r.created_at = NOW - timedelta(days=8)
    await db_session.commit()
    report = await immo100_alerts.run(db_session, NOW)
    assert report["expired"] == 1 and report["unconfirmed"] == 3
    assert len((await db_session.execute(select(DirectoryAlert))).scalars().all()) == 1


# --- Vendeurs ------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_seller_page_lists_verified_agencies_to_pick(client, db_session):
    a = await agency(db_session, zone="lyon-3e")
    b = await agency(db_session, "Saxe Transactions", zone="lyon-6e")
    plain_agency = await agency(db_session, "Part-Dieu Habitat", zone="lyon-3e", verified=False)
    html = (await client.get("/immo100/vendre/?zone=lyon-3e&type=APPARTEMENT&pieces=3&delai=MOIS&objectif=estimer")).text
    assert "Faire estimer votre appartement à Lyon 3e" in html and f'value="{a.slug}"' in html
    assert f'value="{b.slug}"' in html and "proche, Lyon 6e" in html  # moins de 3 vérifiées dans le quartier : les plus proches
    assert plain_agency.name in html and f'value="{plain_agency.slug}"' not in html
    assert "Choisissez d'abord le quartier" in (await client.get("/immo100/vendre/")).text


@pytest.mark.asyncio
async def test_estimation_goes_to_up_to_three_verified_agencies(client, db_session, mails):
    a = await agency(db_session, zone="lyon-3e")
    b = await agency(db_session, "Saxe Transactions", zone="lyon-3e", email="contact@saxe.fr")
    c = await agency(db_session, "Troisième", zone="lyon-3e", email="contact@trois.fr")
    d = await agency(db_session, "Quatrième", zone="lyon-3e", email="contact@quatre.fr")
    unclaimed = await agency(db_session, "Non Revendiquée", zone="lyon-3e", verified=False, email="contact@nr.fr")
    body = {"details": {"type": "APPARTEMENT", "zone": "lyon-3e", "surface": 68, "pieces": 3, "delai": "MOIS"},
            "name": "Awa", "email": "awa@exemple.fr", "phone": "", "message": "Libre en juin", "consent": True}
    too_many = await client.post("/api/v1/immo100/estimations", json={**body, "agencies": [a.slug, b.slug, c.slug, d.slug]})
    assert too_many.status_code == 422
    refused = await client.post("/api/v1/immo100/estimations", json={**body, "agencies": [a.slug, unclaimed.slug]})
    assert refused.status_code == 409 and mails == []
    no_consent = await client.post("/api/v1/immo100/estimations", json={**body, "consent": False, "agencies": [a.slug]})
    assert no_consent.json()["detail"]["field"] == "consent"
    ok = await client.post("/api/v1/immo100/estimations", json={**body, "agencies": [a.slug, b.slug]})
    assert ok.status_code == 201 and "Lumière Immobilier, Saxe Transactions" in ok.json()["message"]
    to_agencies = [m for m in mails if m["to"] in ("contact@lumiere-immo.fr", "contact@saxe.fr")]
    assert len(to_agencies) == 2 and "Demande d'estimation — Appartement, 3 pièces, 68 m², Lyon 3e, projet : dans 3 à 6 mois." in to_agencies[0]["body"]
    to_client = [m for m in mails if m["to"] == "awa@exemple.fr"]
    assert len(to_client) == 1 and "Lumière Immobilier, Saxe Transactions" in to_client[0]["body"]  # une seule confirmation
    reqs = (await db_session.execute(select(DirectoryRequest))).scalars().all()
    assert {r.outcome for r in reqs} == {"SENT"} and {r.project for r in reqs} == {"VENTE"}
    again = await client.post("/api/v1/immo100/estimations", json={**body, "agencies": [a.slug]})
    assert again.status_code == 201  # hors quota mensuel : les estimations ne sont pas limitées


@pytest.mark.asyncio
async def test_unclaimed_agency_still_never_gets_seller_data(db_session, mails):
    a = await agency(db_session, verified=False)
    req = await immo100.submit_request(db_session, a, project="VENTE", message="Estimer mon T3", name="Awa",
                                       email="awa@exemple.fr", phone=None, now=NOW)
    assert req.outcome == "SELLER" and all("Awa" not in m["body"] for m in mails)
    assert "revendiqué leur fiche (c'est gratuit)" in mails[0]["body"]


# --- Agences : la bande et les suggestions -----------------------------------------------------------------------

@pytest.mark.asyncio
async def test_agency_band_suggestions(client, db_session):
    a = await agency(db_session, verified=False)
    v = await agency(db_session, "Lumière & Associés", zone="lyon-6e")
    r = (await client.get("/api/v1/immo100/agences", params={"nom": "lumiere"})).json()["agences"]
    names = {x["name"]: x for x in r}
    assert names["Lumière Immobilier"]["claim_url"] == immo100.claim_url(a) and not names["Lumière Immobilier"]["verified"]
    assert names["Lumière & Associés"]["verified"] and names["Lumière & Associés"]["place"] == "Lyon 6e"
    assert (await client.get("/api/v1/immo100/agences", params={"nom": "l"})).json() == {"agences": []}
    home = (await client.get("/immo100/")).text
    assert "Que cherchez-vous ?" in home and 'name="projet" value="ESTIMER"' in home and "Votre agence est déjà dans l'annuaire." in home
    assert 'id="find-agency"' in home and "Toutes les agences immobilières de votre ville." in home
    place = (await client.get("/immo100/agences-immobilieres/lyon-6e/")).text
    assert "Votre agence est déjà dans l'annuaire." in place


def test_privacy_and_tasks():
    privacy = (ROOT / "static" / "legal" / "privacy.html").read_text()
    assert "Alerte « nouveaux biens par e-mail »" in privacy and "Recherche « Que cherchez-vous ? »" in privacy
    assert '"New properties by email" alert' in privacy
    worker = (ROOT / "workers" / "celery_app.py").read_text()
    assert '"app.workers.immo100.alerts_task"' in worker
