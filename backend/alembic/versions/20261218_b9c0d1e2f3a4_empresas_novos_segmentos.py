"""empresas: 8 novos segmentos (Padaria, Farmácia, Pet shop, Salão, Academia, Clínica, Hotel, Escola)

`companies.segment` é Enum NÃO nativo (VARCHAR + CHECK `company_segment`): o CHECK é recriado com a lista completa.
ADITIVO e REAPLICÁVEL (DROP CONSTRAINT IF EXISTS); nenhuma linha existente é alterada.

Revision ID: b9c0d1e2f3a4
Revises: d8e9f0a1b2c3
"""
from alembic import op

revision = "b9c0d1e2f3a4"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None

OLD = ["RESTAURANT", "CAFE", "CLOTHING", "SUPERMARKET", "WORKSHOP", "TECH", "AGENCY", "INDUSTRY", "CONSTRUCTION", "TRANSPORT",
       "REAL_ESTATE_AGENCY", "ECOMMERCE", "AGRIBUSINESS"]
NEW = ["BAKERY", "PHARMACY", "PETSHOP", "BEAUTY_SALON", "GYM", "CLINIC", "HOTEL", "SCHOOL"]


def _recreate(values: list[str]) -> None:
    op.execute("ALTER TABLE companies DROP CONSTRAINT IF EXISTS company_segment")
    op.create_check_constraint("company_segment", "companies", "segment IN (" + ", ".join(f"'{v}'" for v in values) + ")")


def upgrade() -> None:
    _recreate(OLD + NEW)


def downgrade() -> None:
    op.execute("DELETE FROM companies WHERE segment IN (" + ", ".join(f"'{v}'" for v in NEW) + ")")
    _recreate(OLD)
