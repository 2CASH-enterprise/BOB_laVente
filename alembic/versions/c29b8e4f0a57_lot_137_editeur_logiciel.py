"""Lot 137 — éditeur de logiciel (fiche de l'éditeur, liens d'essai suivis).

Revision ID: c29b8e4f0a57
Revises: c28a7d3e9f46
"""
import sqlalchemy as sa
from alembic import op

revision = "c29b8e4f0a57"
down_revision = "c28a7d3e9f46"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("software_profile", sa.JSON(), nullable=True))
    op.create_table(
        "software_trial_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("token", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("clicked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "customer_id", name="uq_software_trial_customer"),
        sa.UniqueConstraint("token"),
    )
    op.create_index(op.f("ix_software_trial_links_tenant_id"), "software_trial_links", ["tenant_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_software_trial_links_tenant_id"), table_name="software_trial_links")
    op.drop_table("software_trial_links")
    op.drop_column("tenants", "software_profile")
