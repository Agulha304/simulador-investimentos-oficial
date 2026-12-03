"""marketeiro, gerente, CEO e contratador viram PESSOAS: nome, salário negociado e experiência

ADITIVO e REAPLICÁVEL: colunas nulas; contratos antigos (por nível) seguem cobrando a taxa da tabela.

Revision ID: c0d1e2f3a4b5
Revises: b9c0d1e2f3a4
"""
import sqlalchemy as sa
from alembic import op

revision = "c0d1e2f3a4b5"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None

TABLES = ("company_aides", "company_recruiters")


def _cols(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for t in TABLES:
        have = _cols(t)
        if "name" not in have:
            op.add_column(t, sa.Column("name", sa.String(80), nullable=True))
        if "salary" not in have:
            op.add_column(t, sa.Column("salary", sa.Numeric(14, 2), nullable=True))
        if "experience_years" not in have:
            op.add_column(t, sa.Column("experience_years", sa.Integer, nullable=True))


def downgrade() -> None:
    for t in TABLES:
        have = _cols(t)
        for c in ("experience_years", "salary", "name"):
            if c in have:
                op.drop_column(t, c)
