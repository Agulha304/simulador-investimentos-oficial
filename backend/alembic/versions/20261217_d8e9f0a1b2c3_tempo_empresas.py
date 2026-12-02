"""Tempo de administração das empresas e eventos de CEO/marketeiro na linha do tempo

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
"""
import sqlalchemy as sa
from alembic import op

revision = "d8e9f0a1b2c3"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None

TYPES = ["CREATED", "CAPITAL", "HIRE", "FIRE", "STOCK", "EXPANSION", "LEASE", "LOAN", "DISTRIBUTION", "EQUIPMENT", "SETTINGS", "MONTH", "CLOSED", "COMPLIANCE"]


def upgrade() -> None:
    op.add_column("life_profiles", sa.Column("company_hours", sa.Integer(), nullable=False, server_default="0"))
    op.execute("ALTER TABLE company_events DROP CONSTRAINT IF EXISTS company_event_type")
    op.create_check_constraint("company_event_type", "company_events", "type IN (" + ", ".join(f"'{v}'" for v in TYPES + ["CEO", "MARKETING"]) + ")")


def downgrade() -> None:
    op.execute("UPDATE company_events SET type = 'SETTINGS' WHERE type IN ('CEO', 'MARKETING')")
    op.execute("ALTER TABLE company_events DROP CONSTRAINT IF EXISTS company_event_type")
    op.create_check_constraint("company_event_type", "company_events", "type IN (" + ", ".join(f"'{v}'" for v in TYPES) + ")")
    op.drop_column("life_profiles", "company_hours")
