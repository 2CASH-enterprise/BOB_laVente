"""Lot 170 — « Bob au téléphone » : réglages de l'agent téléphonique et appels (CallBoxAI).

Revision ID: d8a4b1f6c057
Revises: c7f3a0e5b946
"""
import sqlalchemy as sa
from alembic import op

revision = "d8a4b1f6c057"
down_revision = "c7f3a0e5b946"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "phone_agents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="OFF", nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=True),
        sa.Column("hours", sa.JSON(), nullable=False),
        sa.Column("transfer_number", sa.String(length=16), nullable=True),
        sa.Column("transfer_name", sa.String(length=80), nullable=True),
        sa.Column("whatsapp_text", sa.String(length=120), nullable=True),
        sa.Column("forward_number", sa.String(length=16), nullable=True),
        sa.Column("forward_number_text", sa.String(length=32), nullable=True),
        sa.Column("minutes_cap", sa.Integer(), server_default="300", nullable=False),
        sa.Column("message", sa.String(length=300), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_error", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_phone_agents_tenant_id"), "phone_agents", ["tenant_id"], unique=True)
    op.create_table(
        "phone_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("call_ref", sa.String(length=64), nullable=False),
        sa.Column("caller", sa.String(length=16), nullable=True),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_s", sa.Integer(), nullable=True),
        sa.Column("minutes", sa.Float(), server_default="0", nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=True),
        sa.Column("project", sa.String(length=10), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("transcript", sa.JSON(), nullable=True),
        sa.Column("tools", sa.JSON(), nullable=True),
        sa.Column("messages", sa.JSON(), nullable=True),
        sa.Column("urgent", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_phone_calls_tenant_id"), "phone_calls", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_phone_calls_call_ref"), "phone_calls", ["call_ref"], unique=True)
    op.create_index(op.f("ix_phone_calls_started_at"), "phone_calls", ["started_at"], unique=False)
    op.create_index(op.f("ix_phone_calls_created_at"), "phone_calls", ["created_at"], unique=False)


def downgrade() -> None:
    for name in ("created_at", "started_at", "call_ref", "tenant_id"):
        op.drop_index(op.f(f"ix_phone_calls_{name}"), table_name="phone_calls")
    op.drop_table("phone_calls")
    op.drop_index(op.f("ix_phone_agents_tenant_id"), table_name="phone_agents")
    op.drop_table("phone_agents")
