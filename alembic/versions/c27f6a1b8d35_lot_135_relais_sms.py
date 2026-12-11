"""Lot 135 — relais SMS (journal des SMS envoyés quand WhatsApp est impossible).

Revision ID: c27f6a1b8d35
Revises: c26e5b9f7a24
"""
import sqlalchemy as sa
from alembic import op

revision = "c27f6a1b8d35"
down_revision = "c26e5b9f7a24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sms_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("ref", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("country", sa.String(length=2), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("segments", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "ref", name="uq_sms_messages_tenant_ref"),
    )
    op.create_index(op.f("ix_sms_messages_tenant_id"), "sms_messages", ["tenant_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_sms_messages_tenant_id"), table_name="sms_messages")
    op.drop_table("sms_messages")
