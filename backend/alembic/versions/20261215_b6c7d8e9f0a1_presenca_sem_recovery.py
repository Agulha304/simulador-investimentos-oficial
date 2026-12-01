"""Presença (amigos online) e remoção do código de recuperação

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
"""
import sqlalchemy as sa
from alembic import op

revision = "b6c7d8e9f0a1"
down_revision = "a5b6c7d8e9f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_column("users", "recovery_code_hash")


def downgrade() -> None:
    op.add_column("users", sa.Column("recovery_code_hash", sa.String(255), nullable=True))
    op.drop_column("users", "last_seen_at")
