"""Lot 137 — lien d'essai personnel d'un client d'un éditeur de logiciel (premier clic noté, jamais l'adresse IP)."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class SoftwareTrialLink(Base):
    __tablename__ = "software_trial_links"
    __table_args__ = (UniqueConstraint("tenant_id", "customer_id", name="uq_software_trial_customer"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE"),
                                                   nullable=False)
    token: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    clicked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
