"""Lot 135 — journal des SMS du relais (un par moment et par objet : la référence est unique par boutique).
Jamais le texte complet ni le numéro en clair : le texte reste dans la conversation de la boutique."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class SmsMessage(Base):
    __tablename__ = "sms_messages"
    __table_args__ = (UniqueConstraint("tenant_id", "ref", name="uq_sms_messages_tenant_ref"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    ref: Mapped[str] = mapped_column(String(80), nullable=False)        # « ready:<commande> », « rdv:<rendez-vous> »…
    kind: Mapped[str] = mapped_column(String(24), nullable=False)       # moment : ready, shipped, payment, reminder…
    country: Mapped[str] = mapped_column(String(2), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)      # SENT, FAILED
    segments: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    error: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
