"""
Lot 174 (29/12, maquette « Lot U » validée par Thérèse) — « Bob sur votre site » : la fenêtre de discussion que
l'agence colle sur son site. Une par agence : sa clé publique, ses sites autorisés, sa couleur, sa position, et la
dernière fois qu'elle a été vue (sans aucune donnée de visiteur).
"""
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class SiteWidget(Base):
    __tablename__ = "site_widgets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True)
    key: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    color: Mapped[str] = mapped_column(String(7), nullable=False, default="#0A4F45", server_default="#0A4F45")
    position: Mapped[str] = mapped_column(String(5), nullable=False, default="RIGHT", server_default="RIGHT")
    origins: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seen_host: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
