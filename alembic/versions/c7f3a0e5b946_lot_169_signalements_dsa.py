"""Lot 169 — signalement des contenus illicites sur Immo100 (DSA, articles 16 et 17).

Revision ID: c7f3a0e5b946
Revises: b6e2f9d4a835
"""
import sqlalchemy as sa
from alembic import op

revision = "c7f3a0e5b946"
down_revision = "b6e2f9d4a835"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("immo100_reports", "agency_id", existing_type=sa.Uuid(), nullable=True)
    op.add_column("immo100_reports", sa.Column("reference", sa.String(length=12), nullable=True))
    op.add_column("immo100_reports", sa.Column("page_url", sa.String(length=300), nullable=True))
    op.add_column("immo100_reports", sa.Column("name", sa.String(length=120), nullable=True))
    op.add_column("immo100_reports", sa.Column("good_faith_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("immo100_reports", sa.Column("decision", sa.String(length=10), nullable=True))
    op.add_column("immo100_reports", sa.Column("decision_reason", sa.Text(), nullable=True))
    op.add_column("immo100_reports", sa.Column("decision_basis", sa.String(length=300), nullable=True))
    op.add_column("immo100_reports", sa.Column("decision_target", sa.Text(), nullable=True))
    op.add_column("immo100_reports", sa.Column("agency_notified_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f("ix_immo100_reports_reference"), "immo100_reports", ["reference"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_immo100_reports_reference"), table_name="immo100_reports")
    for column in ("agency_notified_at", "decision_target", "decision_basis", "decision_reason", "decision",
                   "good_faith_at", "name", "page_url", "reference"):
        op.drop_column("immo100_reports", column)
    op.execute("DELETE FROM immo100_reports WHERE agency_id IS NULL")
    op.alter_column("immo100_reports", "agency_id", existing_type=sa.Uuid(), nullable=False)
