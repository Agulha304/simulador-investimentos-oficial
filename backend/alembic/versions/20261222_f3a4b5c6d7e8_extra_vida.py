"""vida: coluna extra (popularidade no trabalho, elogios de freela, moradia por distrito)

ADITIVO e REAPLICÁVEL: coluna nula com padrão vazio, nenhum dado existente muda.

Revision ID: f3a4b5c6d7e8
Revises: e2f3a4b5c6d7
"""
import sqlalchemy as sa
from alembic import op

revision = "f3a4b5c6d7e8"
down_revision = "e2f3a4b5c6d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "extra" not in {c["name"] for c in insp.get_columns("life_profiles")}:
        op.add_column("life_profiles", sa.Column("extra", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("life_profiles", "extra")
