"""Prisão do personagem. Uma condenação (efeito `jail` de uma decisão) tira meses da vida: perde os empregos, não recebe decisões nem
procura vaga, e a cada mês preso a saúde, o bem-estar e a vida social caem. Ao sair, sobra pouco: bem-estar, qualidade de vida,
satisfação e vida social ficam bem baixos, o mérito zera e fica o antecedente criminal."""
from datetime import date

from sqlalchemy.orm import Session

from backend.models import LifeProfile
from backend.services import life_service as ls
from backend.services.finance_ledger import ConflictError

MONTHLY_DRAIN = {"health": -2, "wellbeing": -4, "satisfaction": -4, "social": -3, "quality": -3}
RELEASE_DROP = {"health": -8, "wellbeing": -25, "satisfaction": -25, "quality": -25, "social": -15}


def in_jail(p: LifeProfile | None) -> bool:
    return bool(p and p.jail_months > 0)


def require_free(db: Session, user_id: int) -> None:
    if in_jail(ls.get_profile(db, user_id, create=False)):
        raise ConflictError("você está preso(a): não dá para fazer isso até cumprir a pena")


def _hit(p: LifeProfile, deltas: dict[str, int]) -> None:
    for attr, d in deltas.items():
        setattr(p, attr, ls._clamp(getattr(p, attr) + d))


def sentence(db: Session, p: LifeProfile, ref: date, months: int, why: str) -> None:
    """Condena: começa a cumprir a pena (somando à que já falta) e perde os empregos."""
    from backend.services import career_hub
    if months <= 0:
        return
    p.jail_months += months
    p.jail_total = months
    p.criminal_record = True
    for j in career_hub.active_jobs(db, p.user_id, ref):
        career_hub._end_job(db, j, ref, "FIRED")
    career_hub.recalc_hours(db, p.user_id)
    ls.log(db, p.user_id, ref, "JAIL", f"Condenado(a) a {months} mês(es) de prisão ({why}). Você perdeu os empregos.")


def process_month(db: Session, p: LifeProfile, ref: date) -> None:
    """Fechamento: cumpre um mês; ao terminar a pena, aplica o baque da saída."""
    if p.jail_months <= 0:
        return
    _hit(p, MONTHLY_DRAIN)
    p.jail_months -= 1
    if p.jail_months == 0:
        _hit(p, RELEASE_DROP)
        p.merit = 0
        p.stress = min(100, p.stress + 25)
        ls.log(db, p.user_id, ref, "RELEASED", f"Você saiu da prisão depois de {p.jail_total} mês(es). Sem emprego, com antecedentes e com a vida bagunçada.")
