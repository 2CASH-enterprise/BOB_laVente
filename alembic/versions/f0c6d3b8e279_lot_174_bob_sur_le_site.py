"""Lot 174 — Bob sur le site de l'agence : fenêtre de discussion (site_widgets), canal des conversations, visiteurs.

Revision ID: f0c6d3b8e279
Revises: e9b5c2a7d168
"""
import sqlalchemy as sa
from alembic import op

revision = "f0c6d3b8e279"
down_revision = "e9b5c2a7d168"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("channel", sa.String(length=12), server_default="WHATSAPP", nullable=False))
    op.add_column("customers", sa.Column("site_visitor", sa.String(length=40), nullable=True))
    op.create_index(op.f("ix_customers_site_visitor"), "customers", ["site_visitor"], unique=False)
    op.create_table(
        "site_widgets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=16), nullable=False),
        sa.Column("color", sa.String(length=7), server_default="#0A4F45", nullable=False),
        sa.Column("position", sa.String(length=5), server_default="RIGHT", nullable=False),
        sa.Column("origins", sa.JSON(), server_default="[]", nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("seen_host", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
        sa.UniqueConstraint("tenant_id"),
    )


def downgrade() -> None:
    op.drop_table("site_widgets")
    op.drop_index(op.f("ix_customers_site_visitor"), table_name="customers")
    op.drop_column("customers", "site_visitor")
    op.drop_column("conversations", "channel")
