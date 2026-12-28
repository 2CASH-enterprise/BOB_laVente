"""Lot 171 — canaux de Bob (abonnement multicanal par défaut) et journal des échanges avec CallBoxAI.

Revision ID: e9b5c2a7d168
Revises: d8a4b1f6c057
"""
import sqlalchemy as sa
from alembic import op

revision = "e9b5c2a7d168"
down_revision = "d8a4b1f6c057"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("bob_plan", sa.String(length=12), server_default="MULTI", nullable=False))
    op.add_column("tenants", sa.Column("channels_off", sa.JSON(), server_default="[]", nullable=False))
    op.create_table(
        "callbox_exchanges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("direction", sa.String(length=4), nullable=False),
        sa.Column("method", sa.String(length=8), nullable=False),
        sa.Column("path", sa.String(length=80), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.Integer(), nullable=True),
        sa.Column("ms", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(length=160), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_callbox_exchanges_at"), "callbox_exchanges", ["at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_callbox_exchanges_at"), table_name="callbox_exchanges")
    op.drop_table("callbox_exchanges")
    op.drop_column("tenants", "channels_off")
    op.drop_column("tenants", "bob_plan")
