"""Lot 136 — paiements enregistrés pour Bob (venus de Naomy ou saisis au Super Admin) : abonnement ou recharge.
La référence de paiement est unique : un même paiement envoyé deux fois n'est compté qu'une fois."""
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class BillingPayment(Base):
    __tablename__ = "billing_payments"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    reference: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    source: Mapped[str] = mapped_column(String(8), nullable=False)       # NAOMY, ADMIN
    kind: Mapped[str] = mapped_column(String(12), nullable=False)        # SUBSCRIPTION, RECHARGE
    amount_fcfa: Mapped[int | None] = mapped_column(Integer)
    paid_until: Mapped[date | None] = mapped_column(Date)                # abonnement : nouvelle échéance
    conversations: Mapped[int | None] = mapped_column(Integer)          # recharge : conversations ajoutées
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
