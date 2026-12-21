"""
Lot 140 — Immo100, l'annuaire des agences immobilières : fiches importées de la base Sirene (Insee), contacts
trouvés sur le site de chaque agence et validés dans le Super Admin, demandes des clients, signalements.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, String, Text, Uuid, func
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DirectoryReport(Base):
    """« Signaler une erreur », « Demander le retrait » ou « C'est mon agence » : traité par l'équipe."""

    __tablename__ = "immo100_reports"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agency_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("immo100_agencies.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)            # ERROR, REMOVAL, CLAIM
    message: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handled_by: Mapped[str | None] = mapped_column(String(120))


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
