"""Lot 142 — « Le journal Immo100 » : articles préparés par l'IA, relus, publiés le mardi, partagés par Naomy.

Revision ID: f62a4d9e1c37
Revises: e51f3c8d0b26
"""
import sqlalchemy as sa
from alembic import op

revision = "f62a4d9e1c37"
down_revision = "e51f3c8d0b26"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "immo100_articles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=140), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("topic", sa.String(length=60), nullable=False),
        sa.Column("city", sa.String(length=40), nullable=True),
        sa.Column("zone", sa.String(length=40), nullable=True),
        sa.Column("publish_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="PLANNED", nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("facts", sa.JSON(), nullable=True),
        sa.Column("key_points", sa.JSON(), nullable=True),
        sa.Column("sources", sa.JSON(), nullable=True),
        sa.Column("to_check", sa.JSON(), nullable=True),
        sa.Column("checks", sa.JSON(), nullable=True),
        sa.Column("social", sa.JSON(), nullable=True),
        sa.Column("instruction", sa.String(length=500), nullable=True),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("draft_attempted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("draft_error", sa.String(length=300), nullable=True),
        sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ai_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("validated_by", sa.String(length=120), nullable=True),
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index(op.f("ix_immo100_articles_publish_on"), "immo100_articles", ["publish_on"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_immo100_articles_publish_on"), table_name="immo100_articles")
    op.drop_table("immo100_articles")
