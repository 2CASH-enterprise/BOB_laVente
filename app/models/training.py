"""Lot 139 — formations AgenC'AI : inscriptions à la masterclass et demandes de la plaquette des formations entreprises."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class TrainingRegistration(Base):
    """Une inscription à une session (masterclass). Le paiement Mobile Money est vérifié à la main par l'équipe."""

    __tablename__ = "training_registrations"
    __table_args__ = (UniqueConstraint("session_code", "email", name="uq_training_registration_email"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_code: Mapped[str] = mapped_column(String(32), nullable=False)
    session_starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reference: Mapped[str] = mapped_column(String(12), nullable=False, unique=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    whatsapp: Mapped[str] = mapped_column(String(20), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    country: Mapped[str] = mapped_column(String(40), nullable=False)
    profile: Mapped[str] = mapped_column(String(40), nullable=False)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    transaction_ref: Mapped[str | None] = mapped_column(String(60))
    payer_phone: Mapped[str | None] = mapped_column(String(20))
    paid_declared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrainingLead(Base):
    """Une personne qui a téléchargé la plaquette des formations entreprises : un prospect suivi par l'équipe."""

    __tablename__ = "training_leads"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    country: Mapped[str] = mapped_column(String(40), nullable=False)
    token: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    requests: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    unsubscribed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
