"""Lot 164 — équipe : périmètre de chaque membre (AgenC'AI, Immo100), commercial indépendant, charte acceptée.

Revision ID: a5d1e8c3f924
Revises: f4c9a2b7d613
"""
import sqlalchemy as sa
from alembic import op

revision = "a5d1e8c3f924"
down_revision = "f4c9a2b7d613"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("superadmin_users", sa.Column("scopes", sa.JSON(), server_default='["AGENCAI", "IMMO100"]', nullable=False))
    op.add_column("superadmin_users", sa.Column("independent", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("superadmin_users", sa.Column("charter_accepted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("superadmin_users", sa.Column("charter_version", sa.String(length=20), nullable=True))


def downgrade() -> None:
    for column in ("charter_version", "charter_accepted_at", "independent", "scopes"):
        op.drop_column("superadmin_users", column)
