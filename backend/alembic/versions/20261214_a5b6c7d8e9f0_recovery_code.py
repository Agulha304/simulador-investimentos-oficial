"""Código de recuperação de senha (esqueci a senha sem e-mail)

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
"""
import sqlalchemy as sa
from alembic import op

revision = "a5b6c7d8e9f0"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("recovery_code_hash", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "recovery_code_hash")
