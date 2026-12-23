"""
Lot 154 (23/12, maquette « Lot J » validée par Thérèse) — contrat Bob ↔ Naomy 1.11 : mentions d'annonce immobilière en
champs typés (`Produit.annonce`), identité de l'agence dans /boutique, bien.statut_modifie à la création,
bien.annonce_complete, encadrement des loyers décidé par Bob, préremplissage depuis les anciens textes.
"""
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.immo100 import DirectoryAgency
from app.models.naomy import NaomyEvent
from app.models.product import Product
from app.models.tenant import Tenant, TenantPlan
from app.models.user import Role, User
from app.services import naomy_bridge, product_sheets as ps, property_ad as pa

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime.now(timezone.utc)
SALE = {"transaction": "Vente", "surface": "68", "rooms": "3", "dpe": "C", "ges": "B", "commune": "Lyon 4e",
        "fees_pct": "4", "fees_payer": "Acquéreur", "price_excl_fees": "307 692", "energy_min": "780",
        "energy_max": "1 100", "energy_year": "2025", "condo_yn": "Oui", "condo_lots": "42", "condo_charges_year": "1800",
        "condo_procedure_yn": "Non"}
RENT = {"transaction": "Location", "surface": "45", "rooms": "2", "dpe": "D", "ges": "D", "furnished": "Meublé",
        "commune": "Lyon 7e", "charges_amount": "80", "charges_kind": "Provision", "deposit_amount": "1680",
        "tenant_fees": "412", "inventory_fees": "135", "rent_ref_m2": "19,20", "energy_min": "610", "energy_max": "860",
        "energy_year": "2025"}


def bien(raw, price, code="APPARTEMENT", stock=1):
    return N(bob_category=code, sheet=ps.normalize_sheet(code, raw), price=Decimal(price), currency="EUR", stock_quantity=stock)


def test_complete_sale_and_rent():
    ad = pa.build(bien(SALE, 320000))
    assert ad["complete"] is True and ad["manquants"] == []
    assert ad["transaction"] == "VENTE" and ad["type_bien"] == "APPARTEMENT" and ad["ville_libelle"] == "Lyon"
    assert ad["zone_libelle"] == "Lyon 4e" and ad["surface_m2"] == 68 and ad["pieces"] == 3
    assert ad["vente"] == {"prix_honoraires_inclus": {"montant": "320000", "devise": "EUR"},
                           "prix_hors_honoraires": {"montant": "307692", "devise": "EUR"},
                           "honoraires_pourcentage": "4", "honoraires_a_charge": "ACQUEREUR"}
    assert ad["dpe"]["classe_energie"] == "C" and ad["dpe"]["annee_reference"] == 2025
    assert ad["copropriete"] == {"lots": 42, "charges_annuelles": {"montant": "1800", "devise": "EUR"}, "procedure_en_cours": False}
    assert ad["location"] is None
    rent = pa.build(bien(RENT, 920))
    assert rent["complete"] is True and rent["vente"] is None and rent["copropriete"] is None
    loc = rent["location"]
    assert loc["charges_nature"] == "PROVISION" and loc["meuble"] is True
    assert loc["encadrement"] == {"loyer_reference_majore_m2": {"montant": "19.2", "devise": "EUR"},
                                  "loyer_reference_majore": {"montant": "864", "devise": "EUR"}, "complement_loyer": None}
    lines = pa.preview(rent, "Lumière Immobilier · SIREN 912 345 678")
    assert any("19,20 €/m²" in line and "864 €" in line for line in lines) and pa.GEORISQUES in lines
    assert lines[-1] == "Lumière Immobilier · SIREN 912 345 678"


def test_missing_mentions_block_the_post():
    ad = pa.build(bien(dict(SALE, energy_year=""), 320000))
    assert ad["complete"] is False and ad["manquants"] == ["Année de référence des prix de l'énergie"]
    # Prix hors honoraires incohérent avec le pourcentage.
    assert "Prix hors honoraires et pourcentage à vérifier" in pa.build(bien(dict(SALE, price_excl_fees="300000"), 320000))["manquants"][0]
    # Honoraires à la charge du vendeur : ni pourcentage ni prix hors honoraires exigés (prix = prix hors honoraires).
    seller = pa.build(bien(dict(SALE, fees_payer="Vendeur", fees_pct="", price_excl_fees=""), 320000))
    assert seller["complete"] and seller["vente"]["prix_hors_honoraires"]["montant"] == "320000"
    # Aperçu : qui paie les honoraires n'est jamais supposé.
    unknown = pa.build(bien(dict(SALE, fees_payer=""), 320000))
    assert "Honoraires : …" in pa.preview(unknown, None)[0] and "vendeur" not in pa.preview(unknown, None)[0]
    assert "à la charge du vendeur" in pa.preview(seller, None)[0]
    # Copropriété : il faut répondre ; « Non » = pas de bloc.
    assert "Bien en copropriété : oui ou non" in pa.build(bien(dict(SALE, condo_yn=""), 320000))["manquants"]
    assert pa.build(bien(dict(SALE, condo_yn="Non"), 320000))["copropriete"] is None
    # DPE vierge : ni GES ni dépenses exigées.
    blank = pa.build(bien(dict(SALE, dpe="DPE vierge", ges="", energy_min="", energy_max="", energy_year=""), 320000))
    assert blank["complete"] and blank["dpe"]["classe_energie"] == "VIERGE" and blank["dpe"]["depenses_min"] is None
    # Location : chaque mention obligatoire.
    for key, label in (("charges_amount", "Charges"), ("charges_kind", "Charges : provision ou forfait"),
                       ("deposit_amount", "Dépôt de garantie"), ("tenant_fees", "Honoraires du locataire"),
                       ("inventory_fees", "Honoraires d'état des lieux"), ("rent_ref_m2", "Loyer de référence majoré"),
                       ("furnished", "Meublé ou vide")):
        assert label in pa.build(bien(dict(RENT, **{key: ""}), 920))["manquants"], key
    # Loyer hors charges au-dessus du plafond sans complément : bloqué ; avec complément : accepté.
    over = pa.build(bien(RENT, 1000))
    assert any("au-dessus du loyer de référence majoré" in m for m in over["manquants"])
    assert pa.build(bien(dict(RENT, rent_complement="60"), 1000))["complete"]
    assert "Surface" in pa.build(bien(dict(SALE, surface=""), 320000))["manquants"]
    # Pas de prix, pas de commune, pas de transaction.
    assert {"Prix", "Commune du bien"} <= set(pa.build(bien(dict(SALE, commune=""), 0))["manquants"])
    assert "Vente ou location" in pa.build(bien(dict(SALE, transaction=""), 320000))["manquants"]
    # Un produit qui n'est pas un bien : pas d'annonce.
    assert pa.build(N(bob_category="FASHION", sheet={}, price=Decimal(10), currency="EUR", stock_quantity=1)) is None


def test_rent_control_is_decided_by_bob():
    assert pa.rent_control("Lyon") == "FULL" and pa.rent_control("Villeurbanne") == "FULL"
    assert pa.rent_control("Rennes") == "NONE" and pa.rent_control("Saint-Martin-d’Hères") == "PARTIAL"
    assert len(pa.RENT_CONTROL_FULL - {"hellemmes", "lomme"}) + len(pa.RENT_CONTROL_PARTIAL) == 68
    rennes = pa.build(bien(dict(RENT, commune="Rennes", rent_ref_m2=""), 920))
    assert rennes["complete"] and rennes["location"]["encadrement"] is None
    partial = dict(RENT, commune="Grenoble", rent_ref_m2="")
    assert "Zone à loyer encadré : oui ou non" in pa.build(bien(partial, 920))["manquants"]
    assert pa.build(bien(dict(partial, rent_zone_yn="Non"), 920))["complete"]
    assert "Loyer de référence majoré" in pa.build(bien(dict(partial, rent_zone_yn="Oui"), 920))["manquants"]
    assert pa.commune_of("69004 Lyon") == ("Lyon", "Lyon 4e") and pa.commune_of("Lyon 1") == ("Lyon", "Lyon 1er")
    assert pa.commune_of("Rennes 35700") == ("Rennes", "Rennes 35700") and pa.commune_of("") == (None, None)


def test_typed_fields_are_cleaned_and_old_text_only_prefills():
    sheet = ps.normalize_sheet("APPARTEMENT", {"fees_pct": "quatre", "fees_payer": "le client", "price_excl_fees": "-5",
                                               "energy_year": "1999", "condo_lots": "4,5", "commune": "  Lyon   4e "})
    assert sheet == {"commune": "Lyon 4e"}
    assert ps.normalize_sheet("APPARTEMENT", {"condo_lots": "0"}) is None
    assert ps.normalize_sheet("APPARTEMENT", {"condo_lots": "250000"}) is None
    seller = N(bob_category="APPARTEMENT", currency="EUR", stock_quantity=1, price=Decimal(320000),
               sheet={"transaction": "Vente", "fees": "5 % TTC à la charge du vendeur"})
    assert pa.suggestions(seller) == {"fees_pct": 5, "fees_payer": "Vendeur"}  # pas de prix hors honoraires calculé
    old = N(bob_category="APPARTEMENT", currency="EUR", stock_quantity=1, price=Decimal(320000),
            sheet={"transaction": "Vente", "city": "Lyon 4e", "fees": "4 % TTC à la charge de l'acquéreur",
                   "energy_cost": "Entre 780 € et 1 100 € par an", "condo_lots": "42", "condo_procedure": "aucune"})
    assert pa.suggestions(old) == {"commune": "Lyon 4e", "fees_pct": 4, "fees_payer": "Acquéreur", "price_excl_fees": 307692,
                                   "condo_yn": "Oui", "condo_procedure_yn": "Non", "energy_min": 780, "energy_max": 1100}
    # Les anciens textes ne comptent jamais pour l'annonce.
    assert "Pourcentage des honoraires" not in pa.build(old)["manquants"] and not pa.build(old)["complete"]
    assert "Honoraires : à la charge de l'acquéreur ou du vendeur" in pa.build(old)["manquants"]
    rent = N(bob_category="APPARTEMENT", currency="EUR", stock_quantity=1, price=Decimal(900),
             sheet={"transaction": "Location", "charges": "80 € par mois", "deposit": "1 740 €", "rent_reference": "14,20 €/m²",
                    "fees": "12 €/m² à la charge du locataire"})
    assert pa.suggestions(rent) == {"charges_amount": 80, "deposit_amount": 1740, "rent_ref_m2": 14.2}
    # Une valeur déjà saisie n'est jamais remplacée par une proposition.
    assert "fees_pct" not in pa.suggestions(N(**{**vars(old), "sheet": dict(old.sheet, fees_pct=5)}))


async def _agency(db, card="CPI 6901 2024 000 012 345", guarantor="Caisse de garantie Exemple"):
    mail = f"a{uuid.uuid4().hex[:8]}@agence.fr"
    t = Tenant(name="Lumière Immobilier", country="FR", currency="EUR", email=mail, plan=TenantPlan.FREE,
               business_type="REAL_ESTATE", business_type_chosen_at=NOW,
               real_estate_profile={"status": "AGENCE", "card": card, "guarantor": guarantor} if card else None)
    db.add(t)
    await db.flush()
    db.add(User(tenant_id=t.id, email=mail, hashed_password=hash_password("motdepasse-123"), full_name="Claire", role=Role.OWNER))
    siret = "912345678" + str(uuid.uuid4().int)[:5]
    db.add(DirectoryAgency(siret=siret, siren=siret[:9], slug=f"lumiere-{siret}", name="LUMIERE IMMOBILIER", city="lyon",
                           zone="lyon-4e", postal_code="69004", seen_at=NOW, opt_out_token=uuid.uuid4().hex, tenant_id=t.id,
                           verified_at=NOW, contact_status="VALIDATED", contact_email=mail))
    await db.commit()
    return t


@pytest.mark.asyncio
async def test_boutique_identity_and_product_view(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")
    agency = await _agency(db_session)
    shop = (await naomy_bridge.shop_view(db_session, agency))["immo100"]
    assert shop["raison_sociale"] == "LUMIERE IMMOBILIER" and shop["siren"] == "912345678"
    assert shop["carte_professionnelle"] == "CPI 6901 2024 000 012 345" and shop["garant"] == "Caisse de garantie Exemple"
    assert shop["identite_complete"] is True and shop["identite_manquants"] == []
    bare = await _agency(db_session, card=None)
    shop = (await naomy_bridge.shop_view(db_session, bare))["immo100"]
    assert shop["identite_complete"] is False
    assert shop["identite_manquants"] == ["Numéro de carte professionnelle", "Garant financier"]
    p = Product(tenant_id=agency.id, sku="M1", name="T3", price=Decimal(320000), currency="EUR", stock_quantity=1,
                bob_category="APPARTEMENT", sheet=ps.normalize_sheet("APPARTEMENT", SALE), active=True)
    view = naomy_bridge.product_view(p, insurance=False)
    assert view["annonce"]["complete"] is True and view["annonce"]["vente"]["honoraires_a_charge"] == "ACQUEREUR"
    shoe = Product(tenant_id=agency.id, sku="S1", name="Chaussure", price=Decimal(10), currency="EUR", stock_quantity=1,
                   bob_category="FASHION", sheet={}, active=True)
    assert naomy_bridge.product_view(shoe, insurance=False)["annonce"] is None


@pytest.mark.asyncio
async def test_events_first_online_and_annonce_complete(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")
    agency = await _agency(db_session)
    p = Product(tenant_id=agency.id, sku="M1", name="T3", price=Decimal(320000), currency="EUR", stock_quantity=1,
                bob_category="APPARTEMENT", sheet=ps.normalize_sheet("APPARTEMENT", dict(SALE, energy_year="")), active=True)
    db_session.add(p)
    await db_session.commit()

    async def events(kind):
        rows = (await db_session.execute(select(NaomyEvent).where(NaomyEvent.tenant_id == agency.id,
                                                                  NaomyEvent.type == kind))).scalars().all()
        return [e.data for e in rows]

    assert await events("bien.statut_modifie") == [{"produit_id": str(p.id), "ancien": None, "nouveau": "DISPONIBLE"}]
    assert await events("bien.annonce_complete") == []
    p.sheet = dict(p.sheet, highlights="Balcon")  # toujours incomplet : rien
    await db_session.commit()
    assert await events("bien.annonce_complete") == []
    p.sheet = dict(p.sheet, energy_year=2025)  # devient complet
    await db_session.commit()
    assert await events("bien.annonce_complete") == [{"produit_id": str(p.id)}]
    p.sheet = dict(p.sheet, highlights="Balcon, cave")  # déjà complet : pas de nouvel événement
    await db_session.commit()
    assert len(await events("bien.annonce_complete")) == 1
    # Un bien vendu qui devient complet : pas d'événement (Naomy ne publie pas « Nouveau »).
    sold = Product(tenant_id=agency.id, sku="M2", name="T2", price=Decimal(200000), currency="EUR", stock_quantity=0,
                   bob_category="APPARTEMENT", sheet=ps.normalize_sheet("APPARTEMENT", dict(SALE, energy_year="", status="Vendu")),
                   active=True)
    db_session.add(sold)
    await db_session.commit()
    sold.sheet = dict(sold.sheet, energy_year=2025, price_excl_fees=192308)
    await db_session.commit()
    assert len(await events("bien.annonce_complete")) == 1
    assert len(await events("bien.statut_modifie")) == 1  # le bien vendu n'est pas « mis en ligne »
    # Un prix qui change et rend l'annonce cohérente déclenche aussi l'événement.
    q = Product(tenant_id=agency.id, sku="M3", name="T4", price=Decimal(400000), currency="EUR", stock_quantity=1,
                bob_category="APPARTEMENT", sheet=ps.normalize_sheet("APPARTEMENT", SALE), active=True)
    db_session.add(q)
    await db_session.commit()
    q.price = Decimal(320000)
    await db_session.commit()
    assert len(await events("bien.annonce_complete")) == 2


@pytest.mark.asyncio
async def test_annonce_endpoint_and_sheet_definitions(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "immo100_site_url", "https://immo100.fr")
    agency = await _agency(db_session)
    token = (await client.post("/api/v1/auth/login", data={"username": agency.email, "password": "motdepasse-123"})).json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}
    p = Product(tenant_id=agency.id, sku="M1", name="T3", price=Decimal(320000), currency="EUR", stock_quantity=1,
                bob_category="APPARTEMENT", sheet={"transaction": "Vente", "fees": "4 % TTC à la charge de l'acquéreur"},
                active=True)
    db_session.add(p)
    await db_session.commit()
    r = (await client.get(f"/api/v1/products/{p.id}/annonce", headers=h)).json()
    assert r["annonce"]["complete"] is False and r["suggestions"]["fees_pct"] == 4
    assert r["identite"]["complete"] is True and r["apercu"][-1].startswith("LUMIERE IMMOBILIER · SIREN 912 345 678")
    defs = (await client.get("/api/v1/products/sheets", headers=h)).json()
    assert {f["key"] for f in defs["ad_fields"]} == set(pa.AD_FIELDS)
    assert "lyon" in defs["rent_control"]["full"] and "grenoble" in defs["rent_control"]["partial"]
    shoe = Product(tenant_id=agency.id, sku="S1", name="x", price=Decimal(10), currency="EUR", stock_quantity=1,
                   bob_category=None, sheet=None, active=True)
    db_session.add(shoe)
    await db_session.commit()
    assert (await client.get(f"/api/v1/products/{shoe.id}/annonce", headers=h)).status_code == 404
    # Le profil de l'agence garde la carte délivrée par et le garant.
    r = await client.put("/api/v1/tenants/me/real-estate-profile", headers=h, json={
        "status": "AGENCE", "activities": ["VENTE"], "card": "CPI 1", "card_issuer": "CCI Lyon Métropole", "guarantor": "Garant X"})
    assert r.status_code == 200 and r.json()["card_issuer"] == "CCI Lyon Métropole" and r.json()["guarantor"] == "Garant X"


def test_dashboard_and_contract():
    html = (ROOT / "static" / "dashboard" / "index.html").read_text(encoding="utf-8")
    assert "async function loadAdPanel(productId)" in html and "function renderAdPanel(productId)" in html
    assert '`/api/v1/products/${encodeURIComponent(productId)}/annonce`' in html
    assert 'fields.filter((f) => !adKeys.has(f.key))' in html  # champs typés seulement dans « Annonce »
    assert "panneau pas encore affiché → on garde celles déjà enregistrées" in html
    # Le conteneur « …-ad-box » n'est jamais lu comme un champ (seulement input et select).
    assert html.count('input[id^="${prefix}-ad-"], select[id^="${prefix}-ad-"]') == 3
    assert 'card_issuer: "estate-card-issuer", guarantor: "estate-guarantor"' in html
    doc = (ROOT.parent / "docs" / "naomy" / "bob-naomy-openapi-v1.11.yaml").read_text(encoding="utf-8")
    for marker in ("version: 1.11.0", "Annonce:", "bien.annonce_complete", "identite_manquants", "loyer_reference_majore_m2",
                   "NON_SOUMIS", "Géorisques"):
        assert marker in doc, marker
