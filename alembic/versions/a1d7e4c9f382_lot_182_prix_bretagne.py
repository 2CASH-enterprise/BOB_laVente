"""Lot 182 — prix au m² en Bretagne : code INSEE des ventes DVF, liste d'attente des agences.

Revision ID: a1d7e4c9f382
Revises: f0c6d3b8e279
"""
import sqlalchemy as sa
from alembic import op

revision = "a1d7e4c9f382"
down_revision = "f0c6d3b8e279"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("dvf_sales", sa.Column("commune_code", sa.String(length=5), nullable=True))
    op.create_index(op.f("ix_dvf_sales_commune_code"), "dvf_sales", ["commune_code"], unique=False)
    op.create_table(
        "immo100_waitlist",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("commune_code", sa.String(length=5), nullable=False),
        sa.Column("commune", sa.String(length=100), nullable=False),
        sa.Column("agency_name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", "commune_code", name="uq_immo100_waitlist_email_commune"),
    )
    op.create_index(op.f("ix_immo100_waitlist_commune_code"), "immo100_waitlist", ["commune_code"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_immo100_waitlist_commune_code"), table_name="immo100_waitlist")
    op.drop_table("immo100_waitlist")
    op.drop_index(op.f("ix_dvf_sales_commune_code"), table_name="dvf_sales")
    op.drop_column("dvf_sales", "commune_code")
