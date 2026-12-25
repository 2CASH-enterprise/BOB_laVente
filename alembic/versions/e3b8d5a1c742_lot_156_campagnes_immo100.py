"""Lot 156 — campagnes Immo100 : taille et réseau des agences, vagues d'invitations et étape de chaque agence.

Revision ID: e3b8d5a1c742
Revises: d16f7b3c8a50
"""
import sqlalchemy as sa
from alembic import op

revision = "e3b8d5a1c742"
down_revision = "d16f7b3c8a50"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("immo100_agencies", sa.Column("staff_band", sa.String(length=2), nullable=True))
    op.add_column("immo100_agencies", sa.Column("company_staff_band", sa.String(length=2), nullable=True))
    op.add_column("immo100_agencies", sa.Column("network", sa.String(length=40), nullable=True))
    op.add_column("immo100_agencies", sa.Column("network_source", sa.String(length=6), nullable=True))
    op.create_table(
        "immo100_waves",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("city", sa.String(length=40), nullable=False),
        sa.Column("zones", sa.JSON(), nullable=False),
        sa.Column("segments", sa.JSON(), nullable=False),
        sa.Column("start_on", sa.Date(), nullable=False),
        sa.Column("daily_cap", sa.Integer(), server_default="30", nullable=False),
        sa.Column("status", sa.String(length=8), server_default="DRAFT", nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "immo100_wave_members",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("wave_id", sa.Uuid(), nullable=False),
        sa.Column("agency_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=6), nullable=False),
        sa.Column("bounced", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("step", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_1_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_2_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_3_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("letter_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stop_reason", sa.String(length=10), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("visits_1", sa.Integer(), server_default="0", nullable=False),
        sa.Column("visits_2", sa.Integer(), server_default="0", nullable=False),
        sa.Column("visits_3", sa.Integer(), server_default="0", nullable=False),
        sa.Column("visits_letter", sa.Integer(), server_default="0", nullable=False),
        sa.Column("first_visit_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("call_done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("call_done_by", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["agency_id"], ["immo100_agencies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["wave_id"], ["immo100_waves.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("agency_id"),
    )
    op.create_index(op.f("ix_immo100_wave_members_wave_id"), "immo100_wave_members", ["wave_id"], unique=False)
    op.create_index(op.f("ix_immo100_wave_members_next_at"), "immo100_wave_members", ["next_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_immo100_wave_members_next_at"), table_name="immo100_wave_members")
    op.drop_index(op.f("ix_immo100_wave_members_wave_id"), table_name="immo100_wave_members")
    op.drop_table("immo100_wave_members")
    op.drop_table("immo100_waves")
    op.drop_column("immo100_agencies", "network_source")
    op.drop_column("immo100_agencies", "network")
    op.drop_column("immo100_agencies", "company_staff_band")
    op.drop_column("immo100_agencies", "staff_band")
