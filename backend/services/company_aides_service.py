"""Marketeiro e gerente opcionais: contratar/trocar de nível, dispensar e briefing. Regras em `company_aides`; efeitos mensais em
`company_service` (fechamento). Nenhuma função aqui faz commit."""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.money import quantize_money
from backend.models import Company, CompanyAide, CompanyEventType, SimMonth
from backend.services import company_aides as aides
from backend.services import company_rules as rules
from backend.services import company_time
from backend.services import company_service as cs
from backend.services.budget_service import require_open
from backend.services.finance_ledger import ConflictError, FinanceError


def _row(db: Session, c: Company, kind: str) -> CompanyAide | None:
    return db.scalar(select(CompanyAide).where(CompanyAide.company_id == c.id, CompanyAide.kind == kind))


def _kind(kind: str) -> str:
    kind = kind.upper()
    if kind not in aides.KINDS:
        raise FinanceError("tipo inexistente (MARKETER ou MANAGER)")
    return kind


def hire(db: Session, user_id: int, month: SimMonth, company_id: int, kind: str, level: str) -> CompanyAide:
    """Contrata o profissional no nível pedido ou TROCA o nível se já houver um ativo. Sem custo imediato: taxa mensal no fechamento."""
    require_open(month)
    kind = _kind(kind)
    c = cs.get_company(db, user_id, company_id, lock=True)
    cs._active(c)
    if kind != "CEO":                                      # contratar o CEO é a única forma de se livrar do tempo da empresa: ele tem entrevista, mas o dono não "gasta" com a empresa depois
        company_time.spend(db, user_id, c, "aide", f"Empresa: contratar {aides.KIND_LABEL[kind].lower()}")
    else:
        company_time.spend(db, user_id, None, "aide", "Empresa: contratar o CEO")
    try:
        aides.check_level(level)
    except ValueError as e:
        raise FinanceError(str(e)) from None
    return _apply(db, user_id, c, kind, level, month.ref_month)


def activate_person(db: Session, user_id: int, c: Company, kind: str, p, salary: Decimal, ref, via: str = "") -> CompanyAide:
    """Contrata uma PESSOA (candidato negociado): guarda nome, salário e experiência. Quem já ocupa o cargo é substituído."""
    return _apply(db, user_id, c, kind, p.level, ref, person={"name": p.name, "salary": quantize_money(salary), "experience_years": p.experience_years})


def _apply(db: Session, user_id: int, c: Company, kind: str, level: str, ref, person: dict | None = None) -> CompanyAide:
    label = aides.KIND_LABEL[kind]
    fee = person["salary"] if person else aides.monthly_fee(kind, level, c.size)
    who = f" {person['name']}" if person else ""
    row = _row(db, c, kind)
    if row is None:
        row = CompanyAide(company_id=c.id, kind=kind, level=level, status="ACTIVE", hired_month=ref, settings=dict(aides.BRIEFING_DEFAULT[kind]))
        db.add(row)
        text = f"{label} contratado{who} ({aides.LEVEL_LABEL[level]}): {'salário' if person else 'taxa'} mensal de {fee}"
    elif row.status == "ACTIVE":
        if row.level == level and not person:
            return row
        text = f"{label} trocado{' por' + who if person else ''} ({aides.LEVEL_LABEL[row.level]} → {aides.LEVEL_LABEL[level]}): {'salário' if person else 'taxa'} mensal de {fee}"
        row.level, row.hired_month = level, ref
    else:
        row.status, row.level, row.hired_month, row.ended_month = "ACTIVE", level, ref, None
        row.settings = dict(aides.BRIEFING_DEFAULT[kind])
        text = f"{label} contratado{who} ({aides.LEVEL_LABEL[level]}): {'salário' if person else 'taxa'} mensal de {fee}"
    row.name = person["name"] if person else None
    row.salary = person["salary"] if person else None
    row.experience_years = person["experience_years"] if person else None
    if kind == "MARKETER" and Decimal(str(row.settings.get("monthly_budget", "0"))) <= 0:      # nasce com orçamento: antes ficava em R$ 0 e ele nunca rodava campanha
        ref_cost = rules.expansion_cost(rules.SEGMENTS[c.segment], "MARKETING", c.size, c.units, "MEDIO")
        row.settings = {**row.settings, "monthly_budget": str(quantize_money(ref_cost))}
        text += f"; orçamento de campanhas inicial {quantize_money(ref_cost)} (ajuste no briefing)"
    db.flush()
    cs._event(db, c, ref, CompanyEventType.HIRE, text, fee)
    company_time.recalc(db, user_id)                        # CEO ativo: some a administração mensal da empresa
    return row


def dismiss(db: Session, user_id: int, month: SimMonth, company_id: int, kind: str) -> CompanyAide:
    require_open(month)
    kind = _kind(kind)
    c = cs.get_company(db, user_id, company_id, lock=True)
    cs._active(c)
    row = _row(db, c, kind)
    if row is None or row.status != "ACTIVE":
        raise ConflictError(f"a empresa não tem {aides.KIND_LABEL[kind].lower()} ativo")
    row.status, row.ended_month = "ENDED", month.ref_month
    db.flush()
    cs._event(db, c, month.ref_month, CompanyEventType.HIRE, f"{aides.KIND_LABEL[kind]}{' ' + row.name if row.name else ''} dispensado (sem multa)")
    company_time.recalc(db, user_id)
    return row


def update_briefing(db: Session, user_id: int, month: SimMonth, company_id: int, kind: str, raw: dict) -> CompanyAide:
    require_open(month)
    kind = _kind(kind)
    c = cs.get_company(db, user_id, company_id, lock=True)
    cs._active(c)
    row = _row(db, c, kind)
    if row is None or row.status != "ACTIVE":
        raise ConflictError(f"Contrate {'um marketeiro' if kind == 'MARKETER' else 'um gerente'} antes de definir o briefing")
    try:
        new = aides.build_briefing(kind, raw)
        if kind == "CEO":
            new["reports"] = list(row.settings.get("reports", []))                # o briefing não apaga os relatórios
        row.settings = new
    except ValueError as e:
        raise FinanceError(str(e)) from None
    db.flush()
    cs._event(db, c, month.ref_month, CompanyEventType.SETTINGS,
              f"Briefing do marketeiro: orçamento mensal {row.settings['monthly_budget']}" if kind == "MARKETER"
              else f"Briefing do CEO: foco {aides.CEO_FOCUS[row.settings['focus']]}, orçamento mensal {row.settings['monthly_budget']}" if kind == "CEO"
              else f"Briefing do gerente: rigidez {row.settings['rigor']}/100"
                   + (" (alta: risco de pedidos de demissão)" if row.settings["rigor"] >= 70 else ""))
    return row


def view(db: Session, c: Company) -> dict:
    out = {}
    for kind in aides.KINDS:
        row = _row(db, c, kind)
        if row is None or row.status != "ACTIVE":
            out[kind.lower()] = None
            continue
        d = {"kind": kind, "level": row.level, "label": aides.LEVEL_LABEL[row.level], "fee": str(aides.fee_for(row, c.size)),
             "settings": row.settings, "hired_month": row.hired_month, "name": row.name, "experience_years": row.experience_years}
        if kind == "CEO":
            d["focus"] = row.settings.get("focus", "GROWTH")
            d["focus_label"] = aides.CEO_FOCUS[d["focus"]]
            d["reports"] = list(row.settings.get("reports", []))[-12:][::-1]
        if kind == "MANAGER":
            rigor = int(row.settings.get("rigor", 40))
            d["productivity_pct"] = round((aides.productivity_boost(row.level, rigor) - 1) * 100, 1)
            d["quit_chance_pct"] = round(aides.quit_probability(row.level, rigor) * 100, 2)
        out[kind.lower()] = d
    return out


def options(c: Company) -> dict:
    return {k.lower(): [{"level": lv, "label": aides.LEVEL_LABEL[lv], "fee": str(aides.monthly_fee(k, lv, c.size))} for lv in aides.LEVELS]
            for k in aides.KINDS}
