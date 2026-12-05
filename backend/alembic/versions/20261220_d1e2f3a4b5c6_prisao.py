"""prisão do personagem: meses de pena restantes, pena total e antecedentes

ADITIVO e REAPLICÁVEL.

Revision ID: d1e2f3a4b5c6
Revises: c0d1e2f3a4b5
"""
import sqlalchemy as sa
from alembic import op

revision = "d1e2f3a4b5c6"
down_revision = "c0d1e2f3a4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("life_profiles")}
    for name, col in (("jail_months", sa.Column("jail_months", sa.Integer(), nullable=False, server_default="0")),
                      ("jail_total", sa.Column("jail_total", sa.Integer(), nullable=False, server_default="0")),
                      ("criminal_record", sa.Column("criminal_record", sa.Boolean(), nullable=False, server_default=sa.false()))):
        if name not in have:
            op.add_column("life_profiles", col)


def downgrade() -> None:
    for name in ("criminal_record", "jail_total", "jail_months"):
        op.drop_column("life_profiles", name)
