"""Lot 165 — accord d'appel des particuliers (démarchage téléphonique : accord préalable, preuve 3 ans).

Revision ID: b6e2f9d4a835
Revises: a5d1e8c3f924
"""
import sqlalchemy as sa
from alembic import op

revision = "b6e2f9d4a835"
down_revision = "a5d1e8c3f924"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "call_consents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("phone_key", sa.String(length=64), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("pige_listing_id", sa.Uuid(), nullable=True),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("detail", sa.String(length=300), nullable=True),
        sa.Column("question", sa.String(length=400), nullable=True),
        sa.Column("recorded_by", sa.String(length=64), nullable=False),
        sa.Column("given_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_source", sa.String(length=16), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["pige_listing_id"], ["pige_listings.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_call_consents_tenant_id"), "call_consents", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_call_consents_phone_key"), "call_consents", ["phone_key"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_call_consents_phone_key"), table_name="call_consents")
    op.drop_index(op.f("ix_call_consents_tenant_id"), table_name="call_consents")
    op.drop_table("call_consents")
