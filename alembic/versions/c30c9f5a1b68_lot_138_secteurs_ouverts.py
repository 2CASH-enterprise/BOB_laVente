"""Lot 138 — secteurs ouverts à l'inscription et à la prospection, invitations.

Revision ID: c30c9f5a1b68
Revises: c29b8e4f0a57
"""
import sqlalchemy as sa
from alembic import op

revision = "c30c9f5a1b68"
down_revision = "c29b8e4f0a57"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("platform_settings", sa.Column("open_sectors", sa.JSON(), nullable=True))
    op.add_column("platform_settings", sa.Column("sectors_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("platform_settings", sa.Column("sectors_changed_by", sa.String(length=120), nullable=True))
    op.add_column("prospects", sa.Column("invited_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("prospects", sa.Column("invited_by", sa.String(length=255), nullable=True))
    op.create_table(
        "sector_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("token", sa.String(length=32), nullable=False),
        sa.Column("sector", sa.String(length=32), nullable=False),
        sa.Column("company", sa.String(length=120), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token"),
    )
    # Restaurant reprend l'état de l'interrupteur « restaurants » de la prospection (lot 130) ; le reste est fermé.
    op.execute("INSERT INTO platform_settings (id) VALUES (1) ON CONFLICT (id) DO NOTHING")
    op.execute("UPDATE platform_settings SET open_sectors = CASE WHEN EXISTS (SELECT 1 FROM prospection_settings "
               "WHERE restaurants_enabled) THEN '[\"RESTAURANT\"]'::json ELSE '[]'::json END WHERE id = 1")


def downgrade() -> None:
    op.drop_table("sector_invitations")
    op.drop_column("prospects", "invited_by")
    op.drop_column("prospects", "invited_at")
    op.drop_column("platform_settings", "sectors_changed_by")
    op.drop_column("platform_settings", "sectors_changed_at")
    op.drop_column("platform_settings", "open_sectors")
