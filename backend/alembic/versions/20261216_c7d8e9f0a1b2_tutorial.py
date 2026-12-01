"""Tutorial da primeira partida (concluído/pulado)

Revision ID: c7d8e9f0a1b2
Revises: b6c7d8e9f0a1
"""
import sqlalchemy as sa
from alembic import op

revision = "c7d8e9f0a1b2"
down_revision = "b6c7d8e9f0a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("tutorial_done_at", sa.DateTime(timezone=True), nullable=True))
    # quem já tem alguma partida não precisa do tutorial da primeira partida
    op.execute("UPDATE users SET tutorial_done_at = now() WHERE id IN (SELECT account_id FROM games)")


def downgrade() -> None:
    op.drop_column("users", "tutorial_done_at")
