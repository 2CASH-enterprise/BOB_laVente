"""
Lot 170 (28/12) — « Bob au téléphone » : l'agent téléphonique des agences (voix et ligne chez CallBoxAI, contrat
Bob ↔ CallBoxAI v1, docs/callboxai). Bob garde les réglages, les appels et leurs transcriptions (12 mois, jamais
d'audio). Appels entrants seulement, en débordement.
"""
import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PhoneAgent(Base):
    """Réglages de l'agent téléphonique d'une agence (un par agence)."""

    __tablename__ = "phone_agents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"),
                                                 nullable=False, unique=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OFF", server_default="OFF")
    # OFF (jamais activé ou coupé), EN_PREPARATION (numéro en cours d'attribution), ACTIF, ERREUR (CallBoxAI injoignable)
    display_name: Mapped[str | None] = mapped_column(String(80))
    hours: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # même forme que les horaires d'agenda
    transfer_number: Mapped[str | None] = mapped_column(String(16))  # E.164
    transfer_name: Mapped[str | None] = mapped_column(String(80))
    whatsapp_text: Mapped[str | None] = mapped_column(String(120))  # ce que Bob dit à voix haute
    forward_number: Mapped[str | None] = mapped_column(String(16))  # numéro CallBoxAI vers lequel l'agence renvoie
    forward_number_text: Mapped[str | None] = mapped_column(String(32))
    minutes_cap: Mapped[int] = mapped_column(Integer, nullable=False, default=300, server_default="300")
    message: Mapped[str | None] = mapped_column(String(300))  # dernier message de CallBoxAI pour l'agence
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sync_error: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PhoneCall(Base):
    """Un appel décroché par Bob : créé au premier outil appelé (ou à la fin), complété par fin-appel."""

    __tablename__ = "phone_calls"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    call_ref: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)  # appel_id CallBoxAI
    caller: Mapped[str | None] = mapped_column(String(16))  # E.164, null si masqué
    customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    duration_s: Mapped[int | None] = mapped_column(Integer)
    minutes: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0")
    outcome: Mapped[str | None] = mapped_column(String(20))
    project: Mapped[str | None] = mapped_column(String(10))
    summary: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[list | None] = mapped_column(JSON)
    tools: Mapped[list | None] = mapped_column(JSON)
    messages: Mapped[list | None] = mapped_column(JSON)  # messages laissés pendant l'appel (message_agence)
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # récapitulatif (ou urgent) envoyé
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class CallboxExchange(Base):
    """Lot 171 — journal des échanges Bob ↔ CallBoxAI (200 derniers) : jamais de contenu, de numéro ni de secret."""

    __tablename__ = "callbox_exchanges"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(4), nullable=False)  # OUT = Bob → CallBoxAI, IN = CallBoxAI → Bob
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    path: Mapped[str] = mapped_column(String(80), nullable=False)  # identifiants remplacés par « … »
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    status: Mapped[int | None] = mapped_column(Integer)
    ms: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(String(160))
