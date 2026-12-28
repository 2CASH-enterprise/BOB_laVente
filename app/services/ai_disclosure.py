"""
Lot 166 — AI Act, article 50 (applicable depuis le 2 août 2026) : une personne qui écrit à Bob doit savoir qu'elle
échange avec une intelligence artificielle, dès le premier message.

Les menus d'accueil le disent déjà (« Je suis Bob, l'assistant IA de … »). Quand Bob répond librement sans être passé
par un menu, sa toute première réponse de la conversation commence par cette ligne, sauf si elle le dit déjà.
"""
import re

from app.models.conversation import MessageSender

ENABLED = True  # coupé seulement dans les anciens tests (conftest)

MENTION_RE = re.compile(r"assistant\s+IA|intelligence\s+artificielle|\bune\s+IA\b|\bun\s+robot\b", re.IGNORECASE)


def line(tenant) -> str:
    return f"Je suis Bob, l'assistant IA de {tenant.name}."


def already_told(history) -> bool:
    """Bob a déjà écrit dans cette conversation (menu d'accueil ou réponse) : le client a vu la présentation.
    Un message d'un conseiller ne compte pas : quand Bob prend le relais, il se présente."""
    return any(getattr(m, "sender", None) == MessageSender.AI for m in history or [])


def mentions(text: str | None) -> bool:
    return bool(MENTION_RE.search(text or ""))


def with_disclosure(text: str, tenant, history) -> str:
    if not ENABLED or not text or already_told(history) or mentions(text):
        return text
    return f"{line(tenant)}\n{text}"
