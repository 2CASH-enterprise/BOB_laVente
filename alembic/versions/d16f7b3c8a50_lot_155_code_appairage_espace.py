"""Lot 155 — Naomy dans l'espace Immo100 : code d'appairage marqué « ESPACE » (envoyé de serveur à serveur).

Revision ID: d16f7b3c8a50
Revises: c95d7a4b6f3a
"""
import sqlalchemy as sa
from alembic import op

revision = "d16f7b3c8a50"
down_revision = "c95d7a4b6f3a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("naomy_pairing_codes", sa.Column("origin", sa.String(length=8), server_default="BOB", nullable=False))


def downgrade() -> None:
    op.drop_column("naomy_pairing_codes", "origin")
