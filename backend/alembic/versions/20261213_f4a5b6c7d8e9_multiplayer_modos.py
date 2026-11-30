"""Multiplayer: modo (livre/ranqueado), tempo (independente/junto) e carisma

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
"""
import sqlalchemy as sa
from alembic import op

revision = "f4a5b6c7d8e9"
down_revision = "e3f4a5b6c7d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mp_matches", sa.Column("rank_mode", sa.String(8), nullable=False, server_default="FREE"))
    op.add_column("mp_matches", sa.Column("time_mode", sa.String(12), nullable=False, server_default="INDEPENDENT"))
    op.add_column("mp_matches", sa.Column("commander_account_id", sa.Integer(), nullable=True))
    op.add_column("life_profiles", sa.Column("charisma", sa.Integer(), nullable=False, server_default="30"))
    op.add_column("life_profiles", sa.Column("charisma_xp", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("life_profiles", "charisma_xp")
    op.drop_column("life_profiles", "charisma")
    op.drop_column("mp_matches", "commander_account_id")
    op.drop_column("mp_matches", "time_mode")
    op.drop_column("mp_matches", "rank_mode")
