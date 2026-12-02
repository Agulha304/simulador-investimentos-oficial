"""Tempo do dono nas empresas.

Administrar e mexer na empresa (contratar, demitir, negociar com fornecedor, decidir, abrir filial...) toma horas do seu mês, as mesmas
horas livres da vida pessoal. Duas regras:
  * ações FEITAS POR VOCÊ gastam horas; quem faz por você (contratador, marketeiro, CEO) não gasta;
  * com um CEO ativo na empresa, ele cuida de TUDO (ações e decisões) e você não gasta tempo algum com ela, nem na administração mensal.
Todo dono ainda gasta uma administração FIXA por mês em cada empresa sem CEO (`admin_hours`), que entra nas horas comprometidas."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Company, CompanySize, CompanyStatus, Employee, EmployeeStatus
from backend.services.finance_ledger import ConflictError

ENABLED = True                      # os testes antigos (sem tempo) desligam; tests/test_company_time.py liga

HOURS = {                           # horas por ação feita pelo dono
    "hire": 4, "hire_friend": 3, "fire": 3, "negotiate_supplier": 3, "supplier_limits": 1, "end_supplier": 2, "stock": 1,
    "settings": 1, "lease": 4, "relocate": 8, "loan": 4, "capital": 1, "ipo": 10, "aide": 3, "recruiter": 3,
    "expansion": 6, "find_site": 1, "decision": 3, "acquisition": 8, "franchise": 4, "campaign": 4,
}
ADMIN_BASE = {CompanySize.SMALL: 10, CompanySize.MEDIUM: 18, CompanySize.LARGE: 30}     # horas/mês de administração por empresa


def has_ceo(db: Session, c: Company) -> bool:
    from backend.services import company_service as cs
    return cs.active_aide(db, c, "CEO") is not None


def admin_hours(db: Session, c: Company) -> int:
    """Administração mensal de UMA empresa (sem CEO): cresce com o porte, as unidades e a equipe."""
    staff = db.scalar(select(func.count()).select_from(Employee).where(Employee.company_id == c.id, Employee.status == EmployeeStatus.ACTIVE)) or 0
    return ADMIN_BASE.get(c.size, 10) + min(30, 2 * max(0, c.units - 1)) + min(20, staff // 3)


def recalc(db: Session, user_id: int) -> int:
    """Recalcula as horas/mês de administração de todas as empresas ativas do jogador (CEO zera a da empresa)."""
    from backend.services import life_service as ls
    p = ls.get_profile(db, user_id, create=False)
    if p is None or not ENABLED:
        return 0
    total = 0
    for c in db.scalars(select(Company).where(Company.user_id == user_id, Company.status == CompanyStatus.ACTIVE)):
        if not has_ceo(db, c):
            total += admin_hours(db, c)
    p.company_hours = total
    return total


def spend(db: Session, user_id: int, c: Company | None, action: str, label: str | None = None, *, hours: int | None = None) -> int:
    """Gasta as horas da ação no mês do dono. Sem CEO na empresa e sem tempo livre suficiente a ação é recusada (409)."""
    from backend.services import life_service as ls
    if not ENABLED:
        return 0
    if c is not None and has_ceo(db, c):
        return 0
    p = ls.get_profile(db, user_id, create=False, lock=True)
    if p is None:                                           # mundo sem vida pessoal (treino/testes antigos): não há tempo a gastar
        return 0
    h = HOURS[action] if hours is None else hours
    left = ls.free_hours(p) - p.hours_used
    if h > left:
        raise ConflictError(f"Você não tem tempo livre para isso neste mês: precisa de {h}h e sobram {max(0, left)}h. "
                            "Contrate um CEO (ele cuida de tudo na empresa), use o contratador/marketeiro ou deixe o mês avançar.")
    ls.spend_hours(p, h, label or f"Empresa: {action}")
    return h
