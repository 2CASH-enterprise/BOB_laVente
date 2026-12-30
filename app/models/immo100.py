"""
Lot 140 — Immo100, l'annuaire des agences immobilières : fiches importées de la base Sirene (Insee), contacts
trouvés sur le site de chaque agence et validés dans le Super Admin, demandes des clients, signalements.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, Uuid, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class DirectoryAgency(Base):
    """Un établissement « agence immobilière » (code 68.31Z / 68.31Y) d'une ville de l'annuaire."""

    __tablename__ = "immo100_agencies"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    siret: Mapped[str] = mapped_column(String(14), nullable=False, unique=True)
    siren: Mapped[str] = mapped_column(String(9), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    legal_name: Mapped[str | None] = mapped_column(String(200))
    legal_form: Mapped[str | None] = mapped_column(String(4))
    naf: Mapped[str | None] = mapped_column(String(8))
    created_on: Mapped[date | None] = mapped_column(Date)
    address: Mapped[str | None] = mapped_column(String(250))
    postal_code: Mapped[str | None] = mapped_column(String(5))
    commune: Mapped[str | None] = mapped_column(String(100))
    commune_code: Mapped[str | None] = mapped_column(String(5))
    city: Mapped[str] = mapped_column(String(40), nullable=False, index=True)      # lyon, rennes
    zone: Mapped[str | None] = mapped_column(String(40), index=True)               # lyon-3e, rennes-35000
    lambert_x: Mapped[float | None] = mapped_column(Float)
    lambert_y: Mapped[float | None] = mapped_column(Float)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))      # absente du dernier import
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))     # retrait demandé et accepté
    removed_by: Mapped[str | None] = mapped_column(String(120))
    # Contact trouvé sur le site de l'agence (jamais deviné), utilisé seulement une fois validé par l'équipe.
    website: Mapped[str | None] = mapped_column(String(300))
    website_source: Mapped[str | None] = mapped_column(String(8))                    # SEARCH, MANUAL
    site_searched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    contact_status: Mapped[str] = mapped_column(String(10), nullable=False, default="TODO", server_default="TODO")
    contact_kind: Mapped[str | None] = mapped_column(String(10))                     # GENERIC, NOMINATIVE, FORM, NONE
    contact_email: Mapped[str | None] = mapped_column(String(255))
    contact_source_url: Mapped[str | None] = mapped_column(String(300))
    contact_note: Mapped[str | None] = mapped_column(String(200))
    contact_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    contact_decided_by: Mapped[str | None] = mapped_column(String(120))
    contact_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opt_out_token: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    views_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    views_month: Mapped[str | None] = mapped_column(String(7))
    views_month_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    notice_month: Mapped[str | None] = mapped_column(String(7))   # mois du dernier message « sans données » envoyé
    # Lot 141 — fiche revendiquée : rattachée au compte de l'agence (créé en arrière-plan) et complétée par elle.
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="SET NULL"),
                                                        unique=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    public_phone: Mapped[str | None] = mapped_column(String(20))
    public_website: Mapped[str | None] = mapped_column(String(300))
    hours: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    logo_url: Mapped[str | None] = mapped_column(String(500))
    photo_url: Mapped[str | None] = mapped_column(String(500))
    qr_report_month: Mapped[str | None] = mapped_column(String(7))  # lot 145 : dernier rapport mensuel des QR codes
    # Lot 156 — taille (tranches d'effectif Sirene de l'établissement et de l'entreprise) et réseau (nom de l'enseigne ;
    # corrigé à la main dans le Super Admin : source MANUAL, alors l'import n'y touche plus). network vide = indépendante.
    staff_band: Mapped[str | None] = mapped_column(String(2))
    company_staff_band: Mapped[str | None] = mapped_column(String(2))
    network: Mapped[str | None] = mapped_column(String(40))
    network_source: Mapped[str | None] = mapped_column(String(6))
    # Lot 163 — téléphone lu sur le site de l'agence (jamais deviné, ligne fixe d'abord), appelé seulement une fois validé.
    phone: Mapped[str | None] = mapped_column(String(20))
    phone_status: Mapped[str] = mapped_column(String(10), nullable=False, default="TODO", server_default="TODO")
    phone_source_url: Mapped[str | None] = mapped_column(String(300))
    phone_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    phone_decided_by: Mapped[str | None] = mapped_column(String(120))
    phone_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Lot 163 — file d'appels : une agence n'est que dans une file à la fois (celle d'un membre de l'équipe).
    call_owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("superadmin_users.id",
                                                                                         ondelete="SET NULL"), index=True)
    call_state: Mapped[str | None] = mapped_column(String(16))
    call_next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    call_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DirectoryRequest(Base):
    """Une demande d'un client sur la fiche d'une agence (effacée 6 mois après)."""

    __tablename__ = "immo100_requests"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agency_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_agencies.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    month: Mapped[str] = mapped_column(String(7), nullable=False)
    project: Mapped[str] = mapped_column(String(10), nullable=False)        # ACHAT, LOCATION, VENTE, AUTRE
    message: Mapped[str] = mapped_column(Text, nullable=False)
    client_name: Mapped[str | None] = mapped_column(String(80))
    client_email: Mapped[str | None] = mapped_column(String(255))
    client_phone: Mapped[str | None] = mapped_column(String(20))
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    outcome: Mapped[str] = mapped_column(String(10), nullable=False)        # SENT, QUOTA, SELLER
    qr_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_qr_codes.id", ondelete="SET NULL"))  # lot 145
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DirectoryReport(Base):
    """« Signaler une erreur », « Demander le retrait », « C'est mon agence » ou (lot 169, DSA) « Signaler un contenu
    illicite » : traité par l'équipe."""

    __tablename__ = "immo100_reports"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Lot 169 : un contenu illicite peut être signalé sur une page qui n'est pas une fiche (bien, page de quartier…).
    agency_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_agencies.id", ondelete="CASCADE"),
                                                        nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)            # ERROR, REMOVAL, CLAIM, ILLEGAL
    message: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handled_by: Mapped[str | None] = mapped_column(String(120))
    # Lot 169 — DSA, articles 16 et 17 : référence donnée à l'auteur, page visée, nom, déclaration de bonne foi,
    # décision motivée (REMOVED, CORRECTED, NONE) et date du message de décision envoyé à l'agence.
    reference: Mapped[str | None] = mapped_column(String(12), unique=True, index=True)
    page_url: Mapped[str | None] = mapped_column(String(300))
    name: Mapped[str | None] = mapped_column(String(120))
    good_faith_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision: Mapped[str | None] = mapped_column(String(10))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decision_basis: Mapped[str | None] = mapped_column(String(300))
    decision_target: Mapped[str | None] = mapped_column(Text)
    agency_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DirectoryImport(Base):
    """Un passage de l'import Sirene pour une ville (affiché dans le Super Admin)."""

    __tablename__ = "immo100_imports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city: Mapped[str] = mapped_column(String(40), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    kept: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    closed: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    skipped_individual: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    skipped_partial: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(300))


class DirectoryClaim(Base):
    """Lot 141 — « C'est mon agence » : une personne, une méthode de vérification, une décision."""

    __tablename__ = "immo100_claims"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agency_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_agencies.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    first_name: Mapped[str] = mapped_column(String(60), nullable=False)
    last_name: Mapped[str] = mapped_column(String(60), nullable=False)
    role: Mapped[str] = mapped_column(String(60), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20))
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # STARTED (étape 1 faite), CODE_SENT, REVIEW (justificatif ou fiche déjà revendiquée), VERIFIED, REFUSED
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="STARTED", server_default="STARTED")
    method: Mapped[str | None] = mapped_column(String(14))           # AGENCY_EMAIL, DOMAIN_EMAIL, DOCUMENT
    code_hash: Mapped[str | None] = mapped_column(String(64))
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    code_sends: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    code_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    document_path: Mapped[str | None] = mapped_column(String(200))
    document_type: Mapped[str | None] = mapped_column(String(40))
    refused_reason: Mapped[str | None] = mapped_column(String(300))
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class JournalArticle(Base):
    """Lot 142 — « Le journal Immo100 » : 4 articles par mois (prix ×2, guide, portrait), préparés par l'IA à partir des
    données publiques, relus et validés par l'équipe, publiés le mardi à 8 h, partagés par Naomy (2 publications)."""

    __tablename__ = "immo100_articles"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(140), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)          # PRIX, GUIDE, QUARTIER
    topic: Mapped[str] = mapped_column(String(60), nullable=False)         # ville, code du guide ou zone du portrait
    city: Mapped[str | None] = mapped_column(String(40))
    zone: Mapped[str | None] = mapped_column(String(40))
    publish_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    # PLANNED (sujet prévu), DRAFT (brouillon à relire), VALIDATED (publication automatique), PUBLISHED
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PLANNED", server_default="PLANNED")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    facts: Mapped[dict | None] = mapped_column(JSON)                       # chiffres calculés (DVF), jamais par l'IA
    key_points: Mapped[list | None] = mapped_column(JSON)
    sources: Mapped[list | None] = mapped_column(JSON)
    to_check: Mapped[list | None] = mapped_column(JSON)                    # points à vérifier signalés par l'IA
    checks: Mapped[list | None] = mapped_column(JSON)                      # vérifications automatiques
    social: Mapped[list | None] = mapped_column(JSON)                      # 2 textes de publication (Naomy)
    instruction: Mapped[str | None] = mapped_column(String(500))           # consigne pour une nouvelle version
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    draft_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    draft_error: Mapped[str | None] = mapped_column(String(300))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    validated_by: Mapped[str | None] = mapped_column(String(120))
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
                                                 nullable=False)


class DirectoryAlert(Base):
    """Lot 144 — « Recevoir les nouveaux biens par e-mail » : critères d'une recherche, adresse confirmée (double
    accord), un e-mail quand de nouveaux biens d'agences vérifiées correspondent ; 6 mois, désinscription en un clic."""

    __tablename__ = "immo100_alerts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    criteria: Mapped[dict] = mapped_column(JSON, nullable=False)
    token: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AgencyQrCode(Base):
    """Lot 145 — un QR code d'une agence vérifiée : un par support (vitrine, carte de visite…) et un par affiche de bien.
    Adresse courte /q/<code> qui ne change jamais ; la destination, elle, peut changer (fiche aujourd'hui, Bob demain)."""

    __tablename__ = "immo100_qr_codes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agency_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_agencies.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(10), nullable=False, unique=True)
    support: Mapped[str] = mapped_column(String(12), nullable=False)
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"))
    label: Mapped[str | None] = mapped_column(String(160))
    scans: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AgencyQrScan(Base):
    """Lot 145 — scans comptés par jour et par QR code : aucun identifiant, aucune adresse IP."""

    __tablename__ = "immo100_qr_scans"

    qr_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_qr_codes.id", ondelete="CASCADE"),
                                             primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class ProspectWave(Base):
    """Lot 156 — une vague d'invitations à revendiquer sa fiche : une ville, des quartiers, des types d'agences."""

    __tablename__ = "immo100_waves"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    city: Mapped[str] = mapped_column(String(40), nullable=False)
    zones: Mapped[list] = mapped_column(JSON, nullable=False)
    segments: Mapped[list] = mapped_column(JSON, nullable=False)          # SMALL, NETWORK, LARGE
    start_on: Mapped[date] = mapped_column(Date, nullable=False)
    daily_cap: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30")
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="DRAFT", server_default="DRAFT")  # DRAFT, RUNNING, PAUSED
    created_by: Mapped[str | None] = mapped_column(String(120))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ProspectWaveMember(Base):
    """Lot 156 — une agence dans une vague (une seule vague par agence, jamais deux séquences) : étape, arrêts, visites
    de sa page personnalisée par origine (aucun pixel de suivi), lettre, appel."""

    __tablename__ = "immo100_wave_members"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    wave_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_waves.id", ondelete="CASCADE"),
                                               nullable=False, index=True)
    agency_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_agencies.id", ondelete="CASCADE"),
                                                 nullable=False, unique=True)
    channel: Mapped[str] = mapped_column(String(6), nullable=False)      # EMAIL, POSTAL
    bounced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    step: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")  # e-mails envoyés (0 à 3)
    next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_1_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_2_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_3_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    letter_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stop_reason: Mapped[str | None] = mapped_column(String(10))           # CLAIMED, VERIFIED, OPTOUT, CLOSED, REPLIED, REMOVED
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    visits_1: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    visits_2: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    visits_3: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    visits_letter: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    first_visit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    call_done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    call_done_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AgencyCall(Base):
    """Lot 163 — un appel d'une agence par un membre de l'équipe (jamais un particulier, jamais automatique)."""

    __tablename__ = "immo100_calls"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agency_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_agencies.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("superadmin_users.id",
                                                                                   ondelete="SET NULL"), index=True)
    user_name: Mapped[str] = mapped_column(String(120), nullable=False)
    called_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(String(300))
    callback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_to: Mapped[str | None] = mapped_column(String(255))
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_visit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgencyWaitlist(Base):
    """Lot 182 — « Être prévenue à l'ouverture » : une agence d'une commune pas encore dans l'annuaire (pages « Prix au
    m² » de Bretagne) laisse son nom et son e-mail professionnel ; on la prévient le jour où sa ville ouvre. Effacée
    24 mois après l'inscription si la ville n'a pas ouvert, ou sur simple demande."""

    __tablename__ = "immo100_waitlist"
    __table_args__ = (UniqueConstraint("email", "commune_code", name="uq_immo100_waitlist_email_commune"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    commune_code: Mapped[str] = mapped_column(String(5), nullable=False, index=True)
    commune: Mapped[str] = mapped_column(String(100), nullable=False)
    agency_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
