"""Lot 146 — Bob, l'assistant commercial de l'agence : relances proposées, avis de valeur, annonces de pige recollées.

Revision ID: c95d7a4b6f3a
Revises: b84c6f3a5e29
"""
import sqlalchemy as sa
from alembic import op

revision = "c95d7a4b6f3a"
down_revision = "b84c6f3a5e29"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "relance_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("key", sa.String(length=160), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("appointment_id", sa.Uuid(), nullable=True),
        sa.Column("stage", sa.Integer(), server_default="1", nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="PROPOSED", nullable=False),
        sa.Column("snoozed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("channel", sa.String(length=12), nullable=True),
        sa.Column("handled_by", sa.String(length=64), nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointment_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "key", name="uq_relance_items_tenant_key"),
    )
    op.create_index("ix_relance_items_tenant_id", "relance_items", ["tenant_id"])
    op.create_index("ix_relance_items_customer_id", "relance_items", ["customer_id"])
    op.create_table(
        "valuations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("appointment_id", sa.Uuid(), nullable=True),
        sa.Column("pige_id", sa.Uuid(), nullable=True),
        sa.Column("client_name", sa.String(length=120), nullable=True),
        sa.Column("address", sa.String(length=200), nullable=True),
        sa.Column("property_type", sa.String(length=16), nullable=False),
        sa.Column("postal_code", sa.String(length=5), nullable=False),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("surface", sa.Integer(), nullable=False),
        sa.Column("rooms", sa.Integer(), nullable=True),
        sa.Column("land_surface", sa.Integer(), nullable=True),
        sa.Column("dpe", sa.String(length=1), nullable=True),
        sa.Column("comparables", sa.JSON(), nullable=True),
        sa.Column("adjustments", sa.JSON(), nullable=True),
        sa.Column("value_low", sa.Numeric(12, 0), nullable=True),
        sa.Column("value_mid", sa.Numeric(12, 0), nullable=True),
        sa.Column("value_high", sa.Numeric(12, 0), nullable=True),
        sa.Column("argument", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=8), server_default="DRAFT", nullable=False),
        sa.Column("signed_by", sa.String(length=120), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointment_requests.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["pige_id"], ["pige_listings.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_valuations_tenant_id", "valuations", ["tenant_id"])
    op.create_index("ix_valuations_appointment_id", "valuations", ["appointment_id"])
    op.add_column("pige_listings", sa.Column("price_history", sa.JSON(), nullable=True))
    op.add_column("pige_listings", sa.Column("changes", sa.JSON(), nullable=True))
    op.add_column("pige_listings", sa.Column("seen_count", sa.Integer(), server_default="1", nullable=False))
    op.add_column("pige_listings", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pige_listings", sa.Column("recheck_on", sa.Date(), nullable=True))


def downgrade() -> None:
    for column in ("recheck_on", "last_seen_at", "seen_count", "changes", "price_history"):
        op.drop_column("pige_listings", column)
    op.drop_index("ix_valuations_appointment_id", table_name="valuations")
    op.drop_index("ix_valuations_tenant_id", table_name="valuations")
    op.drop_table("valuations")
    op.drop_index("ix_relance_items_customer_id", table_name="relance_items")
    op.drop_index("ix_relance_items_tenant_id", table_name="relance_items")
    op.drop_table("relance_items")
