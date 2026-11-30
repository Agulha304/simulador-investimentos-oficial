"""Processo do jogador (funcionário) contra o empregador: o jogador escolhe O QUE ALEGAR. Quem trabalha como PJ e alega vínculo
empregatício tem a causa mais fácil (é a fraude trabalhista mais comum). O resultado é determinístico (hash do job, da alegação e do mês)."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.money import quantize_money
from backend.models import Company, CareerJob, EmployeeLawsuit, FlowKind, SimMonth
from backend.services import budget_service as bs
from backend.services import finance_ledger as fl
from backend.services.finance_ledger import ConflictError, FinanceError, NotFoundError
from backend.services.goods_rules import hash01

D = Decimal

# chave: (rótulo, dica, chance base, meses de salário líquido pedidos, só PJ?)
CLAIMS = {
    "VINCULO": ("Reconhecimento de vínculo empregatício", "Para quem trabalha como PJ: pede férias, 13º, FGTS e verbas como se fosse CLT.", 0.35, 6, True),
    "HORAS_EXTRAS": ("Horas extras não pagas", "Jornada acima do combinado sem pagamento.", 0.45, 3, False),
    "VERBAS": ("Verbas rescisórias e direitos atrasados", "Direitos que não foram pagos corretamente.", 0.40, 2, False),
    "ASSEDIO": ("Assédio moral", "Difícil de provar, mas a indenização é alta.", 0.28, 4, False),
    "DESVIO_FUNCAO": ("Desvio de função", "Você fazia um trabalho de cargo mais alto sem receber por isso.", 0.35, 2, False),
}
PJ_VINCULO_BONUS = 0.35          # PJ + vínculo: causa bem mais fácil
PJ_OTHER_MALUS = 0.10            # PJ alegando outra coisa: menos direitos
WIN_LAWYER_PCT = D("0.20")       # advogado de êxito: 20% do que for ganho
LOSS_COST = D("2500")            # custas e advogado quando perde


def options(db: Session, user_id: int, ref: date) -> list[dict]:
    out = []
    used = set(db.scalars(select(EmployeeLawsuit.job_id).where(EmployeeLawsuit.user_id == user_id)))
    for j in db.scalars(select(CareerJob).where(CareerJob.user_id == user_id).order_by(CareerJob.start_month.desc())):
        if j.id in used:
            continue
        active = j.end_month is None or j.end_month >= ref
        claims = [{"key": k, "label": v[0], "hint": v[1], "chance": round(_chance(j, k, ref) * 100)} for k, v in CLAIMS.items() if not v[4] or j.kind == "PJ"]
        out.append({"job_id": j.id, "title": j.title, "employer": j.employer, "kind": j.kind, "net": str(j.net), "active": active, "claims": claims})
    return out


def _chance(j: CareerJob, claim: str, ref: date) -> float:
    base = CLAIMS[claim][2]
    if j.kind == "PJ":
        base = min(0.9, base + PJ_VINCULO_BONUS) if claim == "VINCULO" else max(0.05, base - PJ_OTHER_MALUS)
    if claim == "HORAS_EXTRAS" and j.hours > 0:
        base += 0.15
    months = max(1, (ref.year - j.start_month.year) * 12 + ref.month - j.start_month.month)
    base += min(0.10, months / 240)                                  # quem ficou mais tempo tem mais provas
    return min(0.92, base)


def sue(db: Session, user_id: int, month: SimMonth, job_id: int, claim: str, friend_lawyer_id: int | None = None) -> dict:
    bs.require_open(month)
    claim = (claim or "").upper()
    spec = CLAIMS.get(claim)
    if spec is None:
        raise FinanceError("escolha o que alegar")
    j = db.get(CareerJob, job_id)
    if j is None or j.user_id != user_id:
        raise NotFoundError("emprego não encontrado")
    if spec[4] and j.kind != "PJ":
        raise FinanceError("só quem trabalha como PJ pode alegar vínculo (CLT já tem vínculo)")
    if db.scalar(select(EmployeeLawsuit.id).where(EmployeeLawsuit.user_id == user_id, EmployeeLawsuit.job_id == j.id)):
        raise ConflictError("você já processou esse empregador por esse emprego")
    ref = month.ref_month
    chance = _chance(j, claim, ref)
    won = hash01("emp-lawsuit", user_id, j.id, claim, ref.isoformat()) < chance
    base = quantize_money(j.net * spec[3])
    award = base if won else D(0)
    lawyer = quantize_money(award * WIN_LAWYER_PCT) if won else LOSS_COST
    friend_note = ""
    if friend_lawyer_id is not None:                                   # amigo advogado: a relação decide se ajuda e se cobra
        from backend.models import Person, Relationship
        per = db.get(Person, friend_lawyer_id)
        rel = db.scalar(select(Relationship).where(Relationship.person_id == friend_lawyer_id, Relationship.user_id == user_id)) if per else None
        if per is None or rel is None or per.user_id != user_id or rel.stage == "ENDED":
            raise NotFoundError("amigo não encontrado")
        if "advog" not in per.occupation.lower():
            raise FinanceError(f"{per.name.split()[0]} não é advogado(a)")
        if hash01("friend-lawyer", user_id, j.id, per.id) < rel.affinity / 100 * 0.95:
            free = rel.affinity >= 75 or rel.stage in ("FAMILY", "DATING", "COHABITING", "MARRIED")
            lawyer = D(0) if free else quantize_money(lawyer / 2)
            friend_note = f" {per.name.split()[0]} te ajudou{' sem cobrar' if free else ' cobrando metade'}."
        else:
            friend_note = f" {per.name.split()[0]} não pôde ajudar, e você pagou o advogado normal."
    if won:
        fl.post_entry(db, user_id, kind=FlowKind.INCOME, amount=award, description=f"Indenização trabalhista: {spec[0]} ({j.employer})", ref_month=ref,
                      entry_date=ref, idempotency_key=f"emp-lawsuit:{j.id}:award", capital=True)
    if lawyer > 0:
        fl.post_entry(db, user_id, kind=FlowKind.EXPENSE, amount=lawyer, description=f"Advogado e custas do processo contra {j.employer}", ref_month=ref,
                      entry_date=ref, idempotency_key=f"emp-lawsuit:{j.id}:lawyer", capital=True)
    if j.end_month is None or j.end_month >= ref:                      # processar o empregador atual encerra a relação de trabalho
        if j.recurring_item_id or j.legacy:
            from backend.services import career_hub
            career_hub._end_job(db, j, ref, "SUED")
            career_hub.recalc_hours(db, user_id)
        else:
            j.end_month, j.end_reason = max(j.start_month, ref), "SUED"
    row = EmployeeLawsuit(user_id=user_id, job_id=j.id, claim=claim, won=won, award=award, lawyer_cost=lawyer, ref_month=ref,
                          detail={"employer": j.employer, "chance": round(chance, 3), "regime": j.kind})
    db.add(row)
    db.flush()
    _notify_employer(db, user_id, j, claim, ref)
    return {"won": won, "claim": claim, "award": str(award), "lawyer_cost": str(lawyer), "net": str(quantize_money(award - lawyer)),
            "message": (f"Você ganhou: {spec[0].lower()}. Indenização {award}, advogado {lawyer}." if won
                        else f"Você perdeu o processo e pagou {lawyer} de advogado e custas.") + friend_note}


def _notify_employer(db: Session, user_id: int, j: CareerJob, claim: str, ref: date) -> None:
    """Se o empregador é a empresa de OUTRO jogador da mesma partida, ele recebe a decisão do processo trabalhista."""
    from backend.services import economy_service, multiplayer
    for _m, mem in multiplayer.peer_worlds(db, user_id):
        w = multiplayer._world_of(db, mem)
        c = db.scalar(select(Company).where(Company.user_id == w, Company.name == j.employer))
        if c is not None:
            who = multiplayer._owner_name(db, user_id)
            economy_service.spawn_company_event(db, c, "processo_trabalhista", bs.shift_month(ref, 1),
                                                f"{who} (funcionário) entrou com um processo alegando {CLAIMS[claim][0].lower()}. Como reagir?")
            return
