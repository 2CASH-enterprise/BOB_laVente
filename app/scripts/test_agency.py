"""
Agence de test (lot 146 b) : une agence immobilière en formule Pro, avec des données FICTIVES, pour voir
« Bob, votre assistant » rempli (aujourd'hui, chasse aux mandats, qualification, relances, avis de valeur).

    docker compose exec api python -m app.scripts.test_agency --email VOTRE_EMAIL_ICI
    docker compose exec api python -m app.scripts.test_agency --email VOTRE_EMAIL_ICI --reset   # repartir de zéro

- Le mot de passe est demandé au clavier (jamais affiché, jamais dans l'historique du terminal).
- Numéros de téléphone de la plage réservée à la fiction par l'Arcep (06 39 98 xx xx) et adresses @example.com :
  aucun message ne peut atteindre une vraie personne. Aucun compte WhatsApp n'est relié.
- Pas de date d'échéance (paid_until vide) : jamais de pause ni d'e-mail d'échéance.
- Lot 148 b : une fiche Immo100 de DÉMONSTRATION est rattachée à l'agence (« Ma fiche Immo100 », « Mon kit QR », accueil
  de l'espace). Elle n'est jamais publique : retirée de l'annuaire (removed_by = DEMO), donc absente des villes, quartiers,
  recherche, plan du site, sans page publique ; ses QR mènent à l'accueil d'immo100.fr ; l'import Sirene ne la touche pas
  et le Super Admin ne peut pas la remettre. Pour l'ajouter à une agence de test déjà créée (sans mot de passe) :

    docker compose exec api python -m app.scripts.test_agency --email VOTRE_EMAIL_ICI --fiche
"""
import argparse
import asyncio
import getpass
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, select

NAME = "Agence Test AgenC'AI (données fictives)"
PHONE = "3363998{:04d}"  # +33 6 39 98 xx xx : plage réservée à la fiction (Arcep)

ADS = [
    ("""Appartement T4 avec balcon, Jean-Macé
Vends T4 de 95 m² au 2e étage, quartier Jean-Macé, proche métro.
Prix : 410 000 €. DPE : D.
69007 Lyon
Tél 06 39 98 01 01""", "https://www.leboncoin.fr/ad/ventes_immobilieres/test-1", 70, Decimal(395000)),
    ("""Maison 5 pièces avec jardin
Maison de 120 m² sur terrain de 400 m2, calme, Rennes 35700. 468 000 euros. DPE classe énergie E
Contact 06 39 98 01 02""", "https://www.pap.fr/annonces/test-2", 131, None),
]


async def _reset(db, email: str) -> None:
    from app.models.tenant import Tenant
    from app.models.user import User

    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        return
    tenant = await db.get(Tenant, user.tenant_id)
    if tenant is None or tenant.name != NAME:
        sys.exit("Cette adresse appartient à un vrai compte : rien n'a été supprimé.")
    from app.models.immo100 import DirectoryAgency
    from app.services import immo100

    await db.execute(delete(DirectoryAgency).where(DirectoryAgency.tenant_id == tenant.id,
                                                   DirectoryAgency.removed_by == immo100.DEMO))  # lot 148 b
    # Lot 179 : la boutique d'abord, en une instruction (une conversation confiée à un compte bloquait sinon).
    await db.execute(delete(Tenant).where(Tenant.id == tenant.id))  # le reste suit (ON DELETE CASCADE)
    await db.execute(delete(User).where(User.tenant_id == tenant.id))
    await db.commit()
    print("Ancienne agence de test supprimée.")


async def attach_fiche(db, tenant, now: datetime):
    """Lot 148 b : fiche de démonstration (jamais publique) + chiffres fictifs pour l'accueil et le kit QR."""
    import secrets

    from app.models.immo100 import AgencyQrScan, DirectoryAgency, DirectoryRequest
    from app.services import immo100, immo100_kit

    found = (await db.execute(select(DirectoryAgency).where(DirectoryAgency.tenant_id == tenant.id))).scalars().first()
    if found is not None:
        if not immo100.is_demo(found):
            sys.exit("Cette agence est déjà reliée à une vraie fiche Immo100 : rien n'a été changé.")
        return found
    siret = "DEMO" + tenant.id.hex[:10].upper()  # jamais un vrai SIRET (lettres)
    agency = DirectoryAgency(
        siret=siret, siren=siret[:9], slug=f"agence-test-agencai-{siret.lower()}", name=NAME,
        legal_name="AGENCE TEST AGENCAI (FICTIVE)", naf="68.31Z", address="1 rue de l'Essai", postal_code="69003",
        commune="Lyon", city="lyon", zone="lyon-3e", seen_at=now, opt_out_token=secrets.token_hex(16),
        removed_at=now, removed_by=immo100.DEMO, contact_status="VALIDATED", contact_kind="GENERIC",
        contact_email=tenant.email, contact_note="Fiche de démonstration (agence de test)",
        tenant_id=tenant.id, verified_at=now, public_phone="+33639980100", hours="Lundi au samedi, 9 h – 19 h",
        description="Agence fictive pour essayer l'espace agence Immo100. Aucune donnée réelle.",
        views_total=1250, views_month=now.strftime("%Y-%m"), views_month_count=412)
    db.add(agency)
    await db.flush()
    vitrine = await immo100_kit.qr_for(db, agency, "VITRINE")
    carte = await immo100_kit.qr_for(db, agency, "CARTE")
    today = now.astimezone(immo100.PARIS).date()
    for qr, counts in ((vitrine, (4, 2, 6, 3, 5)), (carte, (1, 2, 0, 3, 1))):
        for back, count in enumerate(counts):
            if count:
                db.add(AgencyQrScan(qr_id=qr.id, day=today - timedelta(days=back), count=count))
        qr.scans = sum(counts)
        qr.last_scan_at = now
    month = now.strftime("%Y-%m")
    for n, (project, qr, hours) in enumerate((("VENTE", vitrine, 3), ("ACHAT", None, 20), ("LOCATION", carte, 30),
                                              ("VENTE", None, 52)), start=1):
        db.add(DirectoryRequest(agency_id=agency.id, month=month, project=project, client_name=f"Client fictif {n}",
                                client_email=f"client{n}@example.com", message="Demande fictive (démonstration).",
                                consent_at=now, outcome="SENT", qr_id=qr.id if qr else None,
                                created_at=now - timedelta(hours=hours)))
    await db.flush()
    return agency


async def add_fiche(email: str, now: datetime | None = None) -> None:
    """--fiche : rattache la fiche de démonstration à une agence de test existante."""
    from app.core.database import AsyncSessionLocal
    from app.models.tenant import Tenant
    from app.models.user import User

    now = now or datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        tenant = await db.get(Tenant, user.tenant_id) if user else None
        if tenant is None or tenant.name != NAME:
            sys.exit("Aucune agence de test avec cette adresse : rien n'a été changé.")
        await attach_fiche(db, tenant, now)
        await db.commit()


async def create(email: str, password: str, full_name: str, reset: bool, now: datetime | None = None) -> str:
    from app.core.database import AsyncSessionLocal
    from app.core.security import hash_password
    from app.models.appointment_request import AppointmentRequest
    from app.models.conversation import Conversation, ConversationStatus
    from app.models.customer import Customer
    from app.models.pige import PigeListing
    from app.models.product import Product
    from app.models.prospect_profile import ProspectProfile
    from app.models.tenant import Tenant, TenantPlan
    from app.models.user import Role, User
    from app.services import pige
    from app.services.cgu import CGU_VERSION

    now = now or datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        if reset:
            await _reset(db, email)
        if (await db.execute(select(User).where(User.email == email))).scalar_one_or_none() is not None:
            sys.exit("Cette adresse est déjà utilisée. Ajoutez --reset pour recréer l'agence de test.")
        tenant = Tenant(name=NAME, country="FR", currency="EUR", email=email, plan=TenantPlan.PRO, plan_assigned_by="TEST",
                        business_type="REAL_ESTATE", business_type_chosen_at=now, cgu_version=CGU_VERSION, cgu_accepted_at=now,
                        real_estate_profile={"status": "AGENCE", "card": "CPI 0000 0000 000 000 000 (test)",
                                             "address": "1 rue de l'Essai, 69003 Lyon"})
        db.add(tenant)
        await db.flush()
        db.add(User(tenant_id=tenant.id, email=email, hashed_password=hash_password(password), full_name=full_name,
                    role=Role.OWNER))

        async def person(n, first, last, *, email_=None, consent=False, projects=None, updated_days=1):
            c = Customer(tenant_id=tenant.id, whatsapp_number=PHONE.format(n), first_name=first, last_name=last,
                         email=email_, marketing_consent=consent, marketing_consent_given_at=now if consent else None,
                         marketing_consent_source="MANUAL" if consent else None, city="Lyon")
            db.add(c)
            await db.flush()
            conv = Conversation(tenant_id=tenant.id, customer_id=c.id, status=ConversationStatus.ACTIVE)
            db.add(conv)
            if projects:
                stamp = (now - timedelta(days=updated_days)).isoformat()
                db.add(ProspectProfile(tenant_id=tenant.id, customer_id=c.id, real_estate={
                    "projects": {k: {**v, "updated_at": stamp} for k, v in projects.items()}}))
            await db.flush()
            return c, conv

        def rdv(c, conv, kind, days, label, outcome=None):
            db.add(AppointmentRequest(tenant_id=tenant.id, conversation_id=conv.id, customer_id=c.id, kind=kind,
                                      availability="à convenir", status="CONFIRMED", vehicle_label=label, outcome=outcome,
                                      scheduled_at=(now + timedelta(days=days)).replace(hour=9, minute=0, second=0,
                                                                                         microsecond=0),
                                      confirmed_at=now))

        # Vendeur à estimer dans 3 jours (avis de valeur à préparer), motivation notée.
        c, conv = await person(1, "Julien", "Leroy", projects={"VENTE": {
            "address": "Rue de Fougères, 35700 Rennes", "property_type": "MAISON", "surface": 120, "rooms": 5,
            "timeline": "UN_A_3_MOIS", "motivation": "FAMILLE", "occupancy": "OCCUPE_PROPRIETAIRE", "dpe": "D"}})
        rdv(c, conv, "ESTIMATION", 3, "Maison 120 m², Rennes 35700")
        # Estimation il y a 11 jours, sans mandat : relance après estimation (e-mail, accord donné).
        c, conv = await person(2, "Martine", "Durand", email_="martine.durand@example.com", consent=True, projects={"VENTE": {
            "address": "Lyon 3e", "property_type": "APPARTEMENT", "surface": 68, "timeline": "PLUS_3_MOIS"}}, updated_days=12)
        rdv(c, conv, "ESTIMATION", -11, "T3 68 m², Lyon 3e")
        # Visite il y a 2 jours, issue non notée : relance par appel (ni WhatsApp récent ni accord e-mail).
        c, conv = await person(3, "Lina", "Benali", projects={"ACHAT": {"property_type": "APPARTEMENT", "zone": "Croix-Rousse",
                                                                        "budget": "350 000 €", "timeline": "UN_A_3_MOIS"}})
        rdv(c, conv, "VISITE", -2, "T3 Croix-Rousse")
        # Contact endormi depuis 74 jours, accord e-mail : relance « contact endormi ».
        await person(4, "Claire", "Petit", email_="claire.petit@example.com", consent=True, projects={"ACHAT": {
            "property_type": "APPARTEMENT", "zone": "Lyon 3e", "budget": "220 000 €"}}, updated_days=74)
        # Acheteur chaud : accord bancaire, achat sous 1 mois, visite la semaine prochaine.
        c, conv = await person(5, "Paul", "Martin", projects={"ACHAT": {
            "property_type": "APPARTEMENT", "zone": "Lyon 7e", "budget": "400 000 €", "financing": "ACCORD_BANCAIRE",
            "timeline": "MOINS_1_MOIS", "rooms_min": 4}})
        rdv(c, conv, "VISITE", 6, "T4 Jean-Macé")

        # Biens de l'agence (deux mandats, dont un simple qui se termine dans 20 jours).
        end_soon = (now + timedelta(days=20)).date().strftime("%d/%m/%Y")
        end_later = (now + timedelta(days=120)).date().strftime("%d/%m/%Y")
        for sku, name, price, cat, sheet in (
                ("TEST-T3", "T3 lumineux avec balcon, Lyon 3e", 339000, "APPARTEMENT",
                 {"transaction": "Vente", "city": "Lyon 3e", "fees": "4,9 % TTC à la charge de l'acquéreur", "surface": 68,
                  "rooms": 3, "dpe": "C", "reference": "TEST-014", "mandate_type": "Simple", "mandate_end": end_soon}),
                ("TEST-M5", "Maison familiale avec jardin, Rennes", 465000, "MAISON",
                 {"transaction": "Vente", "city": "Rennes", "fees": "5 % TTC à la charge de l'acquéreur", "surface": 118,
                  "rooms": 5, "dpe": "D", "reference": "TEST-021", "mandate_type": "Exclusif", "mandate_end": end_later})):
            db.add(Product(tenant_id=tenant.id, sku=sku, name=name, price=Decimal(price), currency="EUR", stock_quantity=1,
                           bob_category=cat, sheet=sheet))

        # Chasse aux mandats : une annonce dont le prix a baissé (recollée), une annonce en ligne depuis longtemps.
        for text, url, days, new_price in ADS:
            fields = pige.clean_fields(pige.extract(text, url))
            listing = PigeListing(tenant_id=tenant.id, created_by="TEST", source_url=url, site=pige.site_of(url), text=text,
                                  phone_hash=pige.phone_hash(tenant.id, fields.get("owner_phone")), online_days=days,
                                  last_activity_at=now, **fields)
            pige.first_seen(listing, now - timedelta(days=12))
            db.add(listing)
            await db.flush()
            if new_price is not None:
                pige.repaste(listing, {**fields, "price": new_price}, text.replace("410 000", "395 000"), None, False, now)
            await pige.analyze(db, tenant, listing)
        await attach_fiche(db, tenant, now)  # lot 148 b
        await db.commit()
        return str(tenant.id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Crée une agence immobilière de test (données fictives).")
    parser.add_argument("--email", required=True, help="adresse de connexion de l'agence de test (non utilisée ailleurs)")
    parser.add_argument("--name", default="Agent Test", help="nom affiché sur les avis de valeur")
    parser.add_argument("--reset", action="store_true", help="supprime l'agence de test existante et la recrée")
    parser.add_argument("--fiche", action="store_true", help="ajoute seulement la fiche Immo100 de démonstration")
    args = parser.parse_args()
    if args.fiche:
        asyncio.run(add_fiche(args.email.strip().lower()))
        print("Fiche Immo100 de démonstration rattachée (jamais publique). Rechargez l'espace agence.")
        return
    password = getpass.getpass("Mot de passe de l'agence de test (10 caractères au moins) : ")
    if len(password) < 10 or getpass.getpass("Encore une fois : ") != password:
        sys.exit("Mots de passe trop courts ou différents : rien n'a été créé.")
    asyncio.run(create(args.email.strip().lower(), password, args.name, args.reset))
    print(f"Agence de test créée : connectez-vous au tableau de bord avec {args.email.strip().lower()}.")


if __name__ == "__main__":
    main()
