"""Lot 144 — Immo100 : « Que cherchez-vous ? », vendeurs et alertes « nouveaux biens par e-mail ».

Revision ID: a73b5e2f4d18
Revises: f62a4d9e1c37
"""
import sqlalchemy as sa
from alembic import op

revision = "a73b5e2f4d18"
down_revision = "f62a4d9e1c37"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "immo100_alerts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("criteria", sa.JSON(), nullable=False),
        sa.Column("token", sa.String(length=32), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token"),
    )
    op.create_index(op.f("ix_immo100_alerts_email"), "immo100_alerts", ["email"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_immo100_alerts_email"), table_name="immo100_alerts")
    op.drop_table("immo100_alerts")
