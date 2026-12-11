"""Lot 136 — facturation commune avec Naomy (payeur, recharges, CGU acceptées, paiements enregistrés).

Revision ID: c28a7d3e9f46
Revises: c27f6a1b8d35
"""
import sqlalchemy as sa
from alembic import op

revision = "c28a7d3e9f46"
down_revision = "c27f6a1b8d35"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("billing_payer", sa.String(length=8), server_default="BOB", nullable=False))
    op.add_column("tenants", sa.Column("quota_extra", sa.Integer(), server_default="0", nullable=False))
    op.add_column("tenants", sa.Column("quota_extra_month", sa.String(length=7), nullable=True))
    op.add_column("tenants", sa.Column("trial_until", sa.Date(), nullable=True))
    op.add_column("tenants", sa.Column("cgu_version", sa.String(length=16), nullable=True))
    op.add_column("tenants", sa.Column("cgu_accepted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "billing_payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("reference", sa.String(length=80), nullable=False),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("amount_fcfa", sa.Integer(), nullable=True),
        sa.Column("paid_until", sa.Date(), nullable=True),
        sa.Column("conversations", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference"),
    )
    op.create_index(op.f("ix_billing_payments_tenant_id"), "billing_payments", ["tenant_id"], unique=False)
    # Indépendant : 250 conversations (décision du 11/12) si le plafond avait été enregistré au Super Admin.
    op.execute("UPDATE platform_settings SET plan_quotas = jsonb_set(plan_quotas::jsonb, '{INDEPENDANT}', '250')::json "
               "WHERE plan_quotas IS NOT NULL AND (plan_quotas::jsonb) ? 'INDEPENDANT'")


def downgrade() -> None:
    op.drop_index(op.f("ix_billing_payments_tenant_id"), table_name="billing_payments")
    op.drop_table("billing_payments")
    for column in ("cgu_accepted_at", "cgu_version", "trial_until", "quota_extra_month", "quota_extra", "billing_payer"):
        op.drop_column("tenants", column)
