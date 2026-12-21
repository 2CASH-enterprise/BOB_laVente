"""Lot 145 — Immo100 : kit QR des agences (QR par support et par bien, scans par jour, origine des demandes).

Revision ID: b84c6f3a5e29
Revises: a73b5e2f4d18
"""
import sqlalchemy as sa
from alembic import op

revision = "b84c6f3a5e29"
down_revision = "a73b5e2f4d18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "immo100_qr_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("agency_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=10), nullable=False),
        sa.Column("support", sa.String(length=12), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("label", sa.String(length=160), nullable=True),
        sa.Column("scans", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_scan_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["agency_id"], ["immo100_agencies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    op.create_index(op.f("ix_immo100_qr_codes_agency_id"), "immo100_qr_codes", ["agency_id"], unique=False)
    op.create_table(
        "immo100_qr_scans",
        sa.Column("qr_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("count", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(["qr_id"], ["immo100_qr_codes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("qr_id", "day"),
    )
    op.add_column("immo100_requests", sa.Column("qr_id", sa.Uuid(), nullable=True))
    op.create_foreign_key("fk_immo100_requests_qr_id", "immo100_requests", "immo100_qr_codes", ["qr_id"], ["id"],
                          ondelete="SET NULL")
    op.add_column("immo100_agencies", sa.Column("qr_report_month", sa.String(length=7), nullable=True))


def downgrade() -> None:
    op.drop_column("immo100_agencies", "qr_report_month")
    op.drop_constraint("fk_immo100_requests_qr_id", "immo100_requests", type_="foreignkey")
    op.drop_column("immo100_requests", "qr_id")
    op.drop_table("immo100_qr_scans")
    op.drop_index(op.f("ix_immo100_qr_codes_agency_id"), table_name="immo100_qr_codes")
    op.drop_table("immo100_qr_codes")
