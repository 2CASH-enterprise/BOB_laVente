"""Lot 140 — Immo100, l'annuaire des agences immobilières : fiches Sirene, contacts validés, demandes, signalements.

Revision ID: d40e2b7c9a15
Revises: c31d0a6b2c79
"""
import sqlalchemy as sa
from alembic import op

revision = "d40e2b7c9a15"
down_revision = "c31d0a6b2c79"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('immo100_agencies',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('siret', sa.String(length=14), nullable=False),
    sa.Column('siren', sa.String(length=9), nullable=False),
    sa.Column('slug', sa.String(length=120), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('legal_name', sa.String(length=200), nullable=True),
    sa.Column('legal_form', sa.String(length=4), nullable=True),
    sa.Column('naf', sa.String(length=8), nullable=True),
    sa.Column('created_on', sa.Date(), nullable=True),
    sa.Column('address', sa.String(length=250), nullable=True),
    sa.Column('postal_code', sa.String(length=5), nullable=True),
    sa.Column('commune', sa.String(length=100), nullable=True),
    sa.Column('commune_code', sa.String(length=5), nullable=True),
    sa.Column('city', sa.String(length=40), nullable=False),
    sa.Column('zone', sa.String(length=40), nullable=True),
    sa.Column('lambert_x', sa.Float(), nullable=True),
    sa.Column('lambert_y', sa.Float(), nullable=True),
    sa.Column('seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('removed_by', sa.String(length=120), nullable=True),
    sa.Column('website', sa.String(length=300), nullable=True),
    sa.Column('website_source', sa.String(length=8), nullable=True),
    sa.Column('site_searched_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('contact_status', sa.String(length=10), server_default='TODO', nullable=False),
    sa.Column('contact_kind', sa.String(length=10), nullable=True),
    sa.Column('contact_email', sa.String(length=255), nullable=True),
    sa.Column('contact_source_url', sa.String(length=300), nullable=True),
    sa.Column('contact_note', sa.String(length=200), nullable=True),
    sa.Column('contact_checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('contact_decided_by', sa.String(length=120), nullable=True),
    sa.Column('contact_decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('opt_out_token', sa.String(length=32), nullable=False),
    sa.Column('opted_out_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('views_total', sa.Integer(), server_default='0', nullable=False),
    sa.Column('views_month', sa.String(length=7), nullable=True),
    sa.Column('views_month_count', sa.Integer(), server_default='0', nullable=False),
    sa.Column('notice_month', sa.String(length=7), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('opt_out_token'),
    sa.UniqueConstraint('siret'),
    sa.UniqueConstraint('slug')
    )
    op.create_index(op.f('ix_immo100_agencies_city'), 'immo100_agencies', ['city'], unique=False)
    op.create_index(op.f('ix_immo100_agencies_siren'), 'immo100_agencies', ['siren'], unique=False)
    op.create_index(op.f('ix_immo100_agencies_zone'), 'immo100_agencies', ['zone'], unique=False)
    op.create_table('immo100_imports',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('city', sa.String(length=40), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('kept', sa.Integer(), server_default='0', nullable=False),
    sa.Column('created', sa.Integer(), server_default='0', nullable=False),
    sa.Column('closed', sa.Integer(), server_default='0', nullable=False),
    sa.Column('skipped_individual', sa.Integer(), server_default='0', nullable=False),
    sa.Column('skipped_partial', sa.Integer(), server_default='0', nullable=False),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('immo100_reports',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('agency_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('message', sa.Text(), nullable=True),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('handled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('handled_by', sa.String(length=120), nullable=True),
    sa.ForeignKeyConstraint(['agency_id'], ['immo100_agencies.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_immo100_reports_agency_id'), 'immo100_reports', ['agency_id'], unique=False)
    op.create_table('immo100_requests',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('agency_id', sa.Uuid(), nullable=False),
    sa.Column('month', sa.String(length=7), nullable=False),
    sa.Column('project', sa.String(length=10), nullable=False),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('client_name', sa.String(length=80), nullable=True),
    sa.Column('client_email', sa.String(length=255), nullable=True),
    sa.Column('client_phone', sa.String(length=20), nullable=True),
    sa.Column('consent_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('outcome', sa.String(length=10), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['agency_id'], ['immo100_agencies.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_immo100_requests_agency_id'), 'immo100_requests', ['agency_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_immo100_requests_agency_id'), table_name='immo100_requests')
    op.drop_table('immo100_requests')
    op.drop_index(op.f('ix_immo100_reports_agency_id'), table_name='immo100_reports')
    op.drop_table('immo100_reports')
    op.drop_table('immo100_imports')
    op.drop_index(op.f('ix_immo100_agencies_zone'), table_name='immo100_agencies')
    op.drop_index(op.f('ix_immo100_agencies_siren'), table_name='immo100_agencies')
    op.drop_index(op.f('ix_immo100_agencies_city'), table_name='immo100_agencies')
    op.drop_table('immo100_agencies')
