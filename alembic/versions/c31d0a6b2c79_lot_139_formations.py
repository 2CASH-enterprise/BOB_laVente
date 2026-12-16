"""Lot 139 — formations AgenC'AI : inscriptions à la masterclass, demandes de la plaquette entreprises.

Revision ID: c31d0a6b2c79
Revises: c30c9f5a1b68
"""
import sqlalchemy as sa
from alembic import op

revision = "c31d0a6b2c79"
down_revision = "c30c9f5a1b68"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "training_registrations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_code", sa.String(length=32), nullable=False),
        sa.Column("session_starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reference", sa.String(length=12), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("whatsapp", sa.String(length=20), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("country", sa.String(length=40), nullable=False),
        sa.Column("profile", sa.String(length=40), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("transaction_ref", sa.String(length=60), nullable=True),
        sa.Column("payer_phone", sa.String(length=20), nullable=True),
        sa.Column("paid_declared_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference"),
        sa.UniqueConstraint("session_code", "email", name="uq_training_registration_email"),
    )
    op.create_table(
        "training_leads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("country", sa.String(length=40), nullable=False),
        sa.Column("token", sa.String(length=32), nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("unsubscribed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
        sa.UniqueConstraint("token"),
    )


def downgrade() -> None:
    op.drop_table("training_leads")
    op.drop_table("training_registrations")
