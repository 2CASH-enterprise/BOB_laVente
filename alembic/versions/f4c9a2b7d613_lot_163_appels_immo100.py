"""Lot 163 — Immo100 : téléphone des agences (lu sur leur site, validé), file d'appels et journal des appels.

Revision ID: f4c9a2b7d613
Revises: e3b8d5a1c742
"""
import sqlalchemy as sa
from alembic import op

revision = "f4c9a2b7d613"
down_revision = "e3b8d5a1c742"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("immo100_agencies", sa.Column("phone", sa.String(length=20), nullable=True))
    op.add_column("immo100_agencies", sa.Column("phone_status", sa.String(length=10), server_default="TODO", nullable=False))
    op.add_column("immo100_agencies", sa.Column("phone_source_url", sa.String(length=300), nullable=True))
    op.add_column("immo100_agencies", sa.Column("phone_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("immo100_agencies", sa.Column("phone_decided_by", sa.String(length=120), nullable=True))
    op.add_column("immo100_agencies", sa.Column("phone_decided_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("immo100_agencies", sa.Column("call_owner_id", sa.Uuid(), nullable=True))
    op.add_column("immo100_agencies", sa.Column("call_state", sa.String(length=16), nullable=True))
    op.add_column("immo100_agencies", sa.Column("call_next_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("immo100_agencies", sa.Column("call_attempts", sa.Integer(), server_default="0", nullable=False))
    op.add_column("immo100_agencies", sa.Column("last_called_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key("fk_immo100_agencies_call_owner", "immo100_agencies", "superadmin_users", ["call_owner_id"], ["id"],
                          ondelete="SET NULL")
    op.create_index(op.f("ix_immo100_agencies_call_owner_id"), "immo100_agencies", ["call_owner_id"], unique=False)
    op.create_table(
        "immo100_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("agency_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("user_name", sa.String(length=120), nullable=False),
        sa.Column("called_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("callback_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_to", sa.String(length=255), nullable=True),
        sa.Column("email_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_visit_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["agency_id"], ["immo100_agencies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["superadmin_users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_immo100_calls_agency_id"), "immo100_calls", ["agency_id"], unique=False)
    op.create_index(op.f("ix_immo100_calls_user_id"), "immo100_calls", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_immo100_calls_user_id"), table_name="immo100_calls")
    op.drop_index(op.f("ix_immo100_calls_agency_id"), table_name="immo100_calls")
    op.drop_table("immo100_calls")
    op.drop_index(op.f("ix_immo100_agencies_call_owner_id"), table_name="immo100_agencies")
    op.drop_constraint("fk_immo100_agencies_call_owner", "immo100_agencies", type_="foreignkey")
    for column in ("last_called_at", "call_attempts", "call_next_at", "call_state", "call_owner_id", "phone_decided_at",
                   "phone_decided_by", "phone_checked_at", "phone_source_url", "phone_status", "phone"):
        op.drop_column("immo100_agencies", column)
