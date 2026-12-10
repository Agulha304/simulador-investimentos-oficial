"""origem do cadastro: signup_source/medium/campaign/content (first-touch de UTM ou link curto /v/<código>)

ADITIVO e REAPLICÁVEL: colunas nulas, nenhum dado existente muda.

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
"""
import sqlalchemy as sa
from alembic import op

revision = "e2f3a4b5c6d7"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None

COLUMNS = ("signup_source", "signup_medium", "signup_campaign", "signup_content")
INDEX = "ix_users_signup_campaign"


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    have = {c["name"] for c in insp.get_columns("users")}
    for name in COLUMNS:
        if name not in have:
            op.add_column("users", sa.Column(name, sa.String(64), nullable=True))
    if INDEX not in {i["name"] for i in insp.get_indexes("users")}:
        op.create_index(INDEX, "users", ["signup_campaign"])


def downgrade() -> None:
    op.drop_index(INDEX, table_name="users")
    for name in reversed(COLUMNS):
        op.drop_column("users", name)
