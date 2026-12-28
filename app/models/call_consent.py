"""
Lot 165 — accord d'appel d'un particulier (démarchage téléphonique : accord préalable obligatoire depuis le 11/08/2026,
article L223-1 du code de la consommation). Une ligne par réponse (oui ou non), gardée comme preuve 3 ans ; le numéro
n'est gardé que sous forme d'empreinte propre à l'agence.
"""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class CallConsent(Base):
    __tablename__ = "call_consents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    phone_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL"))
    pige_listing_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("pige_listings.id",
                                                                                            ondelete="SET NULL"))
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)    # WHATSAPP, INBOUND_CALL, WRITTEN, IN_AGENCY
    detail: Mapped[str | None] = mapped_column(String(300))
    question: Mapped[str | None] = mapped_column(String(400))           # le texte accepté, mot pour mot
    recorded_by: Mapped[str] = mapped_column(String(64), nullable=False)  # BOB ou l'identifiant de l'agent
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_source: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
