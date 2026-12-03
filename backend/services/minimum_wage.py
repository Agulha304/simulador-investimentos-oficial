"""Salário mínimo mensal por país.

Cada país tem um valor-base (jornada integral de 44 h/semana, em moeda local, referente a 2026). A cada ANO ele é reajustado pela
inflação SIMULADA do país (o nível de preços acumulado até janeiro daquele ano, `world_service.price_level`), então muda de verdade
conforme o rumo da economia do jogo. Dentro do ano o valor em moeda local é fixo; só o câmbio mexe no equivalente em reais.
Funciona para qualquer jornada: a parte proporcional às horas semanais (até 44 h) é o piso do funcionário.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from backend.core.money import quantize_money
from backend.services import country_rules as cr
from backend.services import world_service as ws

D = Decimal
FULL_WEEK = 44
BASE_YEAR = 2026

# salário mínimo mensal 2026 (moeda local), jornada integral. Países sem piso nacional usam o piso de mercado/convenção mais comum.
BASE_LOCAL: dict[str, Decimal] = {
    "BR": D("1621"), "US": D("1257"), "CA": D("2800"), "GB": D("2150"), "IE": D("2282"), "DE": D("2161"), "FR": D("1802"),
    "ES": D("1381"), "IT": D("1250"), "PT": D("920"), "NL": D("2300"), "CH": D("4000"), "AU": D("4100"), "NZ": D("3900"),
    "JP": D("179000"), "KR": D("2096000"), "AR": D("322000"), "CL": D("529000"), "MX": D("8364"),
}
SUE_MULT = 3.0                  # quem recebe abaixo do mínimo tem chance de processar a empresa várias vezes maior
SUE_MONTHLY_ADD = 0.10          # e cada pessoa abaixo do mínimo soma isto à chance MENSAL de processo trabalhista
SUE_MONTHLY_CAP = 0.60
SUE_FIRE_CAP = 0.95


def _year_start(ref: date) -> date:
    y = date(ref.year, 1, 1)
    return max(y, ws.EPOCH)


def monthly_local(db: Session, user_id: int, country: str, ref: date) -> Decimal:
    """Mínimo mensal na moeda local para o ano de `ref`: valor-base x inflação simulada acumulada até janeiro do ano."""
    code = (country or cr.HOME).upper()
    base = BASE_LOCAL.get(code)
    if base is None:
        raise ValueError("país desconhecido")
    level = ws.price_level(db, user_id, code, _year_start(ref))
    return quantize_money(base * level)


def monthly_brl(db: Session, user_id: int, country: str, ref: date) -> Decimal:
    """Mínimo mensal (jornada integral) em reais, ao câmbio do mês."""
    code = (country or cr.HOME).upper()
    local = monthly_local(db, user_id, code, ref)
    return local if code == cr.HOME else quantize_money(local * ws.fx(db, user_id, code, ref))


def for_hours(full_time: Decimal, hours_week: int) -> Decimal:
    """Piso proporcional à jornada (até 44 h/semana)."""
    return quantize_money(full_time * D(min(max(hours_week, 0), FULL_WEEK)) / D(FULL_WEEK))


def floor_for(db: Session, user_id: int, country: str, ref: date, hours_week: int) -> Decimal:
    return for_hours(monthly_brl(db, user_id, country, ref), hours_week)


def info(db: Session, user_id: int, country: str, ref: date) -> dict:
    code = (country or cr.HOME).upper()
    c = cr.get(code)
    local = monthly_local(db, user_id, code, ref)
    brl = monthly_brl(db, user_id, code, ref)
    prev = monthly_local(db, user_id, code, date(ref.year - 1, 1, 1))
    return {"country": code, "country_name": c.name, "currency": c.currency, "year": ref.year,
            "monthly_local": str(local), "monthly_brl": str(brl), "full_week_hours": FULL_WEEK,
            "previous_year_local": str(prev), "change_pct": round(float((local / prev - 1) * 100), 2) if prev else 0.0}


def is_below(salary: Decimal, floor: Decimal) -> bool:
    return salary < floor
