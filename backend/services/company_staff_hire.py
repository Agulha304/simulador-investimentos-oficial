"""Contratação NEGOCIADA de marketeiro, gerente, CEO e contratador.

Eles agora são PESSOAS: têm nome, experiência e um nível de proficiência (baixo, médio e alto; no contratador: básico, profissional e
elite). Para contratar, o dono procura candidatos, escolhe um e NEGOCIA o salário mensal, do mesmo jeito que com um funcionário comum
(aceita, contrapropõe ou recusa; quem recusa fica indisponível no mês). O salário negociado substitui a taxa fixa por nível.

Parte PURA (candidatos e avaliação da oferta) + a orquestração com banco no fim. Nenhuma função aqui faz commit.
"""
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.money import quantize_money
from backend.models import Company, CompanyAide, CompanyEventType, CompanyRecruiter, SimMonth
from backend.services import company_aides as aides
from backend.services import company_recruiter as rec
from backend.services import company_rules as rules
from backend.services import company_team as team
from backend.services import company_time
from backend.services.budget_service import require_open
from backend.services.finance_ledger import ConflictError, FinanceError
from backend.services.goods_rules import hash01

D = Decimal
KINDS = ("MARKETER", "MANAGER", "CEO", "RECRUITER")
LABEL = {**aides.KIND_LABEL, "RECRUITER": "Contratador"}
TIER_OF_LEVEL = {"LOW": "BASIC", "MID": "PRO", "HIGH": "ELITE"}
LEVEL_OF_TIER = {v: k for k, v in TIER_OF_LEVEL.items()}
LEVEL_LABEL = {"LOW": "Baixo nível", "MID": "Médio nível", "HIGH": "Alto nível"}
RECRUITER_LEVEL_LABEL = {"LOW": "Básico", "MID": "Profissional", "HIGH": "Elite"}
EXPERIENCE = {"LOW": (1, 4), "MID": (4, 9), "HIGH": (9, 18)}
POOL_SIZE = 9                       # 3 candidatos por nível na lista manual
COUNTER_FLOOR = 0.80                # abaixo de 80% da pretensão: recusa (a contraproposta só vale acima disso)


def level_label(kind: str, level: str) -> str:
    return (RECRUITER_LEVEL_LABEL if kind == "RECRUITER" else LEVEL_LABEL)[level]


@dataclass(frozen=True)
class Person:
    id: str
    kind: str
    level: str
    name: str
    experience_years: int
    asking: Decimal
    flex: float                     # folga: aceita até `flex` abaixo da pretensão


def base_fee(kind: str, level: str, size) -> Decimal:
    """Salário de referência do nível (a antiga taxa mensal): base da pretensão dos candidatos."""
    if kind == "RECRUITER":
        return rec.monthly_fee(TIER_OF_LEVEL[level], size)
    return aides.monthly_fee(kind, level, size)


def token(ref: date, kind: str, level: str, idx: int) -> str:
    return f"{ref:%Y%m}-{kind}-{level}-{idx}"


def parse(tok: str) -> tuple[str, str, str, int]:
    try:
        ym, kind, level, idx = tok.split("-")
        if len(ym) != 6 or not ym.isdigit() or kind not in KINDS or level not in aides.LEVELS:
            raise ValueError
        return ym, kind, level, int(idx)
    except ValueError:
        raise ValueError("candidato inválido") from None


def person(seed: int, company_id: int, ref: date, kind: str, size, idx: int) -> Person:
    """Candidato `idx` da vaga (determinístico). O nível roda de 3 em 3: 0 baixo, 1 médio, 2 alto, 3 baixo..."""
    def h(tag: str) -> float:
        return hash01(seed, "staff", tag, company_id, f"{ref:%Y-%m}", kind, idx)

    level = aides.LEVELS[idx % 3]
    lo, hi = EXPERIENCE[level]
    name = f"{team.FIRST_NAMES[int(h('fn') * len(team.FIRST_NAMES))]} {team.LAST_NAMES[int(h('ln') * len(team.LAST_NAMES))]}"
    asking = base_fee(kind, level, size) * D(str(round(0.90 + 0.25 * h("var"), 4)))
    asking = D(int(round(float(asking) / 10.0)) * 10).quantize(D("0.01"))
    return Person(token(ref, kind, level, idx), kind, level, name, lo + int(h("exp") * (hi - lo + 1)), asking, 0.03 + 0.07 * h("flex"))


def pool(seed: int, company_id: int, ref: date, kind: str, size, n: int = POOL_SIZE) -> list[Person]:
    return [person(seed, company_id, ref, kind, size, i) for i in range(n)]


def min_acceptable(p: Person, extra_flex: float = 0.0) -> Decimal:
    """Menor salário que a pessoa aceita (a contraproposta é este valor)."""
    v = float(p.asking) * (1 - p.flex - extra_flex)
    return D(int((v + 9.999) // 10) * 10).quantize(D("0.01"))


def evaluate(p: Person, salary: Decimal, extra_flex: float = 0.0) -> tuple[str, Decimal | None]:
    """(status, contraproposta): ACCEPTED | COUNTER | REFUSED."""
    need = min_acceptable(p, extra_flex)
    if salary >= need:
        return "ACCEPTED", None
    if salary >= p.asking * D(str(COUNTER_FLOOR)):
        return "COUNTER", need
    return "REFUSED", None


def public(p: Person) -> dict:
    return {"id": p.id, "kind": p.kind, "name": p.name, "level": p.level, "level_label": level_label(p.kind, p.level),
            "experience_years": p.experience_years, "asking_salary": str(p.asking)}


# ------------------------------------------------------------------ banco

def _seed(db: Session, user_id: int) -> int:
    from backend.services import company_service as cs
    return cs._seed(db, user_id)


def _kind(kind: str) -> str:
    kind = kind.upper()
    if kind not in KINDS:
        raise FinanceError("tipo inexistente (MARKETER, MANAGER, CEO ou RECRUITER)")
    return kind


def _block_key(tok: str) -> str:
    return f"STAFF-{tok}"


def candidates(db: Session, user_id: int, month: SimMonth, company_id: int, kind: str) -> list[dict]:
    from backend.services import company_service as cs
    kind = _kind(kind)
    c = cs.get_company(db, user_id, company_id)
    cs._active(c)
    blocked = cs._blocked(db, c)
    ref = month.ref_month
    return [public(p) for p in pool(_seed(db, user_id), c.id, ref, kind, c.size) if _block_key(p.id) not in blocked]


def current(db: Session, c: Company, kind: str):
    if kind == "RECRUITER":
        return db.scalar(select(CompanyRecruiter).where(CompanyRecruiter.company_id == c.id, CompanyRecruiter.status == "ACTIVE"))
    return db.scalar(select(CompanyAide).where(CompanyAide.company_id == c.id, CompanyAide.kind == kind, CompanyAide.status == "ACTIVE"))


def hire_person(db: Session, user_id: int, month: SimMonth, company_id: int, kind: str, candidate_id: str, salary: Decimal) -> dict:
    """Proposta a UM candidato: contrata se o salário cobrir a pretensão (com a folga dele), contrapropõe ou recusa (e bloqueia a pessoa
    no mês). Contratar quem já ocupa o cargo TROCA a pessoa (o briefing é mantido). Cada proposta toma tempo do dono, como com funcionários."""
    from backend.services import company_aides_service as aidesvc
    from backend.services import company_recruiter_service as recsvc
    from backend.services import company_service as cs
    require_open(month)
    kind = _kind(kind)
    c = cs.get_company(db, user_id, company_id, lock=True)
    cs._active(c)
    ref = month.ref_month
    try:
        ym, k2, _lv, idx = parse(candidate_id)
    except ValueError as e:
        raise FinanceError(str(e)) from None
    if k2 != kind or ym != f"{ref:%Y%m}":
        raise FinanceError("candidato inválido ou de outro mês: procure de novo")
    p = person(_seed(db, user_id), c.id, ref, kind, c.size, idx)
    if p.id != candidate_id:
        raise FinanceError("candidato inválido")
    salary = quantize_money(salary)
    if salary <= 0:
        raise FinanceError("informe um salário positivo")
    if _block_key(p.id) in cs._blocked(db, c):
        return {"status": "REFUSED", "message": f"{p.name} não está mais disponível neste mês.", "counter_offer": None, "company_id": c.id}
    cur = current(db, c, kind)
    if cur is not None and cur.name == p.name and cur.hired_month == ref:
        return {"status": "ACCEPTED", "message": f"{p.name}: contratação já registrada.", "counter_offer": None, "company_id": c.id}
    if kind == "CEO":
        company_time.spend(db, user_id, None, "aide", "Empresa: entrevistar candidato a CEO")
    else:
        company_time.spend(db, user_id, c, "recruiter" if kind == "RECRUITER" else "aide", f"Empresa: entrevistar {p.name} ({LABEL[kind].lower()})")
    status, counter = evaluate(p, salary)
    if status == "REFUSED":
        cs._block(db, c, cs._TokenBlock(_block_key(p.id)), ref, "REFUSED")
        return {"status": "REFUSED", "message": f"{p.name} recusou: a proposta ficou muito abaixo da pretensão (R$ {p.asking}).",
                "counter_offer": None, "company_id": c.id}
    if status == "COUNTER":
        return {"status": "COUNTER", "message": f"{p.name} aceita por R$ {counter} (pretendia R$ {p.asking}).", "counter_offer": counter, "company_id": c.id}
    activate(db, user_id, c, kind, p, salary, ref)
    cs._block(db, c, cs._TokenBlock(_block_key(p.id)), ref, "HIRED")
    return {"status": "ACCEPTED", "message": f"{p.name} aceitou: {LABEL[kind].lower()} ({level_label(kind, p.level)}) por R$ {salary}/mês.",
            "counter_offer": None, "company_id": c.id}


def activate(db: Session, user_id: int, c: Company, kind: str, p: Person, salary: Decimal, ref: date, via: str = "") -> None:
    """Coloca a pessoa no cargo (cria/reativa/troca a linha) sem cobrar nada agora: o salário é cobrado no fechamento de cada mês."""
    from backend.services import company_aides_service as aidesvc
    from backend.services import company_recruiter_service as recsvc
    from backend.services import company_service as cs
    if kind == "RECRUITER":
        recsvc.activate_person(db, c, p, salary, ref, via)
    else:
        aidesvc.activate_person(db, user_id, c, kind, p, salary, ref, via)
    company_time.recalc(db, user_id)
