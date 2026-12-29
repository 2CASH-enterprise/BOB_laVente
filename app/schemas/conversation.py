from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ConversationResponse(BaseModel):
    id: UUID
    customer_id: UUID
    status: str
    assigned_agent: UUID | None
    last_message_at: datetime | None
    channel: str = "WHATSAPP"  # lot 174 : WHATSAPP ou SITE
    origin: str | None = None  # lot 175 : IMMO100 si la discussion du site vient de la fiche Immo100

    model_config = ConfigDict(from_attributes=True)


class MessageResponse(BaseModel):
    id: UUID
    sender: str
    message_type: str
    content: str
    created_at: datetime
    # Étiquettes déduites (messages du client uniquement) : {intents, objections, offered_amount}
    signals: dict | None = None

    model_config = ConfigDict(from_attributes=True)


class ConversationDetailResponse(ConversationResponse):
    messages: list[MessageResponse]
    # Lot 23b : jusqu'à quand un humain peut envoyer un message libre (24 h après le dernier message du client).
    reply_window_closes_at: datetime | None = None
    # Lot 52 — derniers échanges repris du téléphone (coexistence), avant Bob : affichés à part.
    phone_history: list[dict] = []
