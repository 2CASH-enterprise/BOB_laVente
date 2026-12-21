"""
Lot 146 — « Bob, l'assistant commercial de votre agence » (agence immobilière).

- RelanceItem : une relance PROPOSÉE par Bob (après une estimation, après une visite, contact endormi, mandat qui se
  termine). Rien n'est envoyé sans la validation de l'agent. Aucun texte ni donnée de contact n'est gardé ici : seulement
  la situation (clé unique), le canal utilisé et qui a validé.
- Valuation : un avis de valeur préparé avec les ventes DVF comparables ; c'est l'agent qui fixe la valeur et signe.
"""
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class RelanceItem(Base):
    __tablename__ = "relance_items"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_relance_items_tenant_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)          # ESTIMATION, VISITE, DORMANT, MANDAT
    key: Mapped[str] = mapped_column(String(160), nullable=False)          # la situation : jamais deux fois
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"))
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("appointment_requests.id", ondelete="CASCADE"))
    stage: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="PROPOSED", server_default="PROPOSED", nullable=False)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    channel: Mapped[str | None] = mapped_column(String(12))               # WHATSAPP, EMAIL, CALL (une fois traitée)
    handled_by: Mapped[str | None] = mapped_column(String(64))
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Valuation(Base):
    __tablename__ = "valuations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL"))
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("appointment_requests.id", ondelete="SET NULL"), index=True)
    pige_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("pige_listings.id", ondelete="SET NULL"))
    client_name: Mapped[str | None] = mapped_column(String(120))
    address: Mapped[str | None] = mapped_column(String(200))
    property_type: Mapped[str] = mapped_column(String(16), nullable=False)   # APPARTEMENT, MAISON
    postal_code: Mapped[str] = mapped_column(String(5), nullable=False)
    city: Mapped[str | None] = mapped_column(String(100))
    surface: Mapped[int] = mapped_column(Integer, nullable=False)
    rooms: Mapped[int | None] = mapped_column(Integer)
    land_surface: Mapped[int | None] = mapped_column(Integer)
    dpe: Mapped[str | None] = mapped_column(String(1))
    comparables: Mapped[list | None] = mapped_column(JSON)    # ventes DVF figées au moment de l'avis, « kept » par vente
    adjustments: Mapped[list | None] = mapped_column(JSON)    # [{"label", "detail", "pct"}]
    value_low: Mapped[Decimal | None] = mapped_column(Numeric(12, 0))
    value_mid: Mapped[Decimal | None] = mapped_column(Numeric(12, 0))
    value_high: Mapped[Decimal | None] = mapped_column(Numeric(12, 0))
    argument: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(8), default="DRAFT", server_default="DRAFT", nullable=False)
    signed_by: Mapped[str | None] = mapped_column(String(120))
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
