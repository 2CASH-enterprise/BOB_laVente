"""Lot 141 — Immo100 : revendication des fiches (« C'est mon agence ») et fiche vérifiée complétée par l'agence.

Revision ID: e51f3c8d0b26
Revises: d40e2b7c9a15
"""
import sqlalchemy as sa
from alembic import op

revision = "e51f3c8d0b26"
down_revision = "d40e2b7c9a15"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("immo100_agencies", sa.Column("tenant_id", sa.Uuid(), nullable=True))
    op.add_column("immo100_agencies", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("immo100_agencies", sa.Column("public_phone", sa.String(length=20), nullable=True))
    op.add_column("immo100_agencies", sa.Column("public_website", sa.String(length=300), nullable=True))
    op.add_column("immo100_agencies", sa.Column("hours", sa.String(length=200), nullable=True))
    op.add_column("immo100_agencies", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("immo100_agencies", sa.Column("logo_url", sa.String(length=500), nullable=True))
    op.add_column("immo100_agencies", sa.Column("photo_url", sa.String(length=500), nullable=True))
    op.create_unique_constraint("uq_immo100_agencies_tenant_id", "immo100_agencies", ["tenant_id"])
    op.create_foreign_key("fk_immo100_agencies_tenant_id", "immo100_agencies", "tenants", ["tenant_id"], ["id"],
                          ondelete="SET NULL")
    op.create_table(
        "immo100_claims",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("agency_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("first_name", sa.String(length=60), nullable=False),
        sa.Column("last_name", sa.String(length=60), nullable=False),
        sa.Column("role", sa.String(length=60), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="STARTED", nullable=False),
        sa.Column("method", sa.String(length=14), nullable=True),
        sa.Column("code_hash", sa.String(length=64), nullable=True),
        sa.Column("code_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("code_sends", sa.Integer(), server_default="0", nullable=False),
        sa.Column("code_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("document_path", sa.String(length=200), nullable=True),
        sa.Column("document_type", sa.String(length=40), nullable=True),
        sa.Column("refused_reason", sa.String(length=300), nullable=True),
        sa.Column("decided_by", sa.String(length=120), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["agency_id"], ["immo100_agencies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(op.f("ix_immo100_claims_agency_id"), "immo100_claims", ["agency_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_immo100_claims_agency_id"), table_name="immo100_claims")
    op.drop_table("immo100_claims")
    op.drop_constraint("fk_immo100_agencies_tenant_id", "immo100_agencies", type_="foreignkey")
    op.drop_constraint("uq_immo100_agencies_tenant_id", "immo100_agencies", type_="unique")
    for column in ("photo_url", "logo_url", "description", "hours", "public_website", "public_phone", "verified_at",
                   "tenant_id"):
        op.drop_column("immo100_agencies", column)
