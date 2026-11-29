"""Vida no exterior: intercâmbio, morar fora, voltar, reações dos relacionamentos, custo de vida convertido pelo câmbio e salário de vagas
internacionais. Nenhuma função daqui faz commit.

Regras:
  * Intercâmbio e mudança de país exigem largar os empregos PRESENCIAIS no Brasil (os remotos continuam e pagam em reais).
  * Custos: passagem + visto + instalação (2 aluguéis) no 1º mês e, todo mês, curso + custo de vida do país (convertidos pelo câmbio do mês,
    com IOF e spread). Todos os valores vêm de `country_rules`/`exchange_rules`.
  * Relacionamentos podem esfriar ou terminar (parceiros mais que amigos; família nunca termina).
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.money import quantize_money
from backend.models import Education, Exchange, Person, Relationship, SimMonth
from backend.services import budget_service
from backend.services import country_rules as cr
from backend.services import exchange_rules as xr
from backend.services import life_service as ls
from backend.services import world_service as ws
from backend.services.finance_ledger import ConflictError, FinanceError, NotFoundError
from backend.services.life_rules import hash01

D = Decimal
ZERO = D("0.00")
CUT_P = {"ACQUAINTANCE": 0.20, "FRIEND": 0.12, "DATING": 0.35, "COHABITING": 0.45, "MARRIED": 0.22}
STRAIN = {"ACQUAINTANCE": 3, "FRIEND": 8, "DATING": 12, "COHABITING": 15, "MARRIED": 12, "FAMILY": 10}
TEMP_MULT = 0.6                      # intercâmbio (temporário) assusta menos que mudar de vez


# ------------------------------------------------------------------ custos
def upfront_brl(db: Session, user_id: int, code: str, ref: date) -> dict:
    """Passagem, visto/seguro e instalação (2 aluguéis de caução), em reais ao câmbio do mês."""
    c = cr.get(code)
    deposit = ws.convert(db, user_id, code, c.living["rent"] * 2 * float(ws.price_level(db, user_id, code, ref)), ref, friction=True)
    out = {"flight": D(c.flight), "visa": D(c.visa), "deposit": deposit}
    out["total"] = quantize_money(sum(out.values(), ZERO))
    return {k: str(quantize_money(v)) for k, v in out.items()}


def monthly_brl(db: Session, user_id: int, code: str, ref: date, lifestyle: str = "NORMAL") -> Decimal:
    return D(ws.living_brl(db, user_id, code, ref, lifestyle)["total"])


def preview(db: Session, user_id: int, ref: date, program_key: str | None = None, country: str | None = None) -> dict:
    p = xr.PROGRAMS.get(program_key) if program_key else None
    code = p.country if p else country
    c = cr.get(code)
    lifestyle = "NORMAL"
    up = upfront_brl(db, user_id, code, ref)
    pl = float(ws.price_level(db, user_id, code, ref))
    tuition = ws.convert(db, user_id, code, p.tuition * pl, ref, friction=True) if p else ZERO
    stipend = ws.convert(db, user_id, code, p.stipend * pl, ref) if p else ZERO
    living = ws.living_brl(db, user_id, code, ref, lifestyle)
    month_net = D(living["total"]) + tuition - stipend
    months = p.months if p else 0
    return {"country": code, "country_name": c.name, "currency": c.currency, "rate": str(ws.fx(db, user_id, code, ref)), "upfront": up,
            "tuition_month": str(tuition), "stipend_month": str(stipend), "living_month": living, "month_total": str(quantize_money(month_net)),
            "months": months, "total": str(quantize_money(D(up["total"]) + month_net * months)) if months else None}


# ------------------------------------------------------------------ reações dos relacionamentos
def reactions(db: Session, user_id: int, ref: date, *, temporary: bool, where: str, skip: set[int] | frozenset = frozenset()) -> list[str]:
    p = ls.get_profile(db, user_id)
    out = []
    rels = list(db.scalars(select(Relationship).where(Relationship.user_id == user_id, Relationship.stage != "ENDED").order_by(Relationship.id)))
    for r in rels:
        person = db.get(Person, r.person_id)
        if person is None or not person.alive or r.id in skip:
            continue
        cut = CUT_P.get(r.stage, 0.0) * (TEMP_MULT if temporary else 1.0) * (1.25 if r.affinity < 40 else 0.7 if r.affinity >= 75 else 1.0)
        if cut and hash01("abroad-cut", user_id, r.id, ref.isoformat()) < cut:
            r.stage, r.ended_month = "ENDED", ref
            ls._hit_mood(p, -4, -3)
            ls.log(db, user_id, ref, "ABROAD_BREAKUP", f"{person.name} não aguentou a distância ({where}) e cortou relações com você")
            out.append(f"{person.name} cortou relações")
        else:
            drop = int(STRAIN.get(r.stage, 5) * (TEMP_MULT if temporary else 1.0)) or 1
            r.affinity = max(0, r.affinity - drop)
            r.trust = max(0, r.trust - drop // 2)
            if r.stage != "FAMILY":
                out.append(f"{person.name} ficou chateado(a) (afinidade −{drop})")
            ls.log(db, user_id, ref, "ABROAD_STRAIN", f"{person.name} sentiu a sua ida para o exterior ({where}): a relação esfriou um pouco")
    db.flush()
    return out


def _leave_brazil_jobs(db: Session, user_id: int, ref: date) -> list[str]:
    """Quem vai morar fora larga os empregos presenciais do Brasil; os remotos (e os do país de destino) continuam."""
    from backend.services import career_hub
    ended = []
    for j in career_hub.active_jobs(db, user_id, ref):
        if j.country == "BR" and j.work_mode != "REMOTE":
            career_hub._end_job(db, j, ref, "ABROAD")
            ended.append(f"{j.title} ({j.employer})")
    career_hub.recalc_hours(db, user_id)
    return ended


def _require_can_leave(p) -> None:
    if p.country != "BR":
        raise ConflictError("você já mora fora do Brasil")
    if p.degree_field:
        raise ConflictError("tranque a faculdade antes de ir para o exterior")


# ------------------------------------------------------------------ intercâmbio
def active_exchange(db: Session, user_id: int) -> Exchange | None:
    return db.scalar(select(Exchange).where(Exchange.user_id == user_id, Exchange.status == "ACTIVE"))


def start_exchange(db: Session, user_id: int, month: SimMonth, program_key: str) -> Exchange:
    budget_service.require_open(month)
    prog = xr.PROGRAMS.get(program_key)
    if prog is None:
        raise NotFoundError("programa de intercâmbio não encontrado")
    p = ls.get_profile(db, user_id, lock=True)
    _require_can_leave(p)
    if active_exchange(db, user_id):
        raise ConflictError("você já está em um intercâmbio")
    ref = month.ref_month
    ended = _leave_brazil_jobs(db, user_id, ref)
    pre = preview(db, user_id, ref, program_key=program_key)
    ex = Exchange(user_id=user_id, program_key=prog.key, country=prog.country, field=prog.field, months_total=prog.months, points=prog.points,
                  start_month=ref, upfront_brl=D(pre["upfront"]["total"]), detail={"upfront": pre["upfront"], "name": prog.name})
    db.add(ex)
    p.country, p.abroad_since = prog.country, ref
    p.satisfaction = ls._clamp(p.satisfaction + 4)
    c = cr.get(prog.country)
    ls.log(db, user_id, ref, "EXCHANGE_START", f"Você foi para {c.name} ({prog.name}, {prog.months} meses)" + (f"; largou: {', '.join(ended)}" if ended else ""))
    reactions(db, user_id, ref, temporary=True, where=f"intercâmbio em {c.name}")
    db.flush()
    ls.sync_month(db, user_id, month)
    return ex


def cancel_exchange(db: Session, user_id: int, month: SimMonth) -> Exchange:
    budget_service.require_open(month)
    ex = active_exchange(db, user_id)
    if ex is None:
        raise ConflictError("você não está em intercâmbio")
    p = ls.get_profile(db, user_id, lock=True)
    ex.status, ex.end_month = "CANCELED", month.ref_month
    p.country, p.abroad_since = "BR", None
    ls.log(db, user_id, month.ref_month, "EXCHANGE_CANCEL", "Você interrompeu o intercâmbio e voltou ao Brasil (sem pontos no currículo)")
    db.flush()
    ls.sync_month(db, user_id, month)
    return ex


def _finish_exchange(db: Session, p, ex: Exchange, ref: date) -> None:
    prog = xr.PROGRAMS[ex.program_key]
    ex.status, ex.end_month, ex.progress = "DONE", ref, ex.months_total
    p.country, p.abroad_since = "BR", None
    db.add(Education(user_id=p.user_id, key=f"intercambio:{ex.id}", name=f"Intercâmbio — {prog.name}"[:80], field=ex.field, kind="COURSE", months_total=ex.months_total,
                     progress=ex.months_total, cost_month=ZERO, hours=0, points=ex.points, status="DONE", start_month=ex.start_month, end_month=ref, in_resume=True))
    p.satisfaction = ls._clamp(p.satisfaction + 6)
    ls.log(db, p.user_id, ref, "EXCHANGE_DONE", f"Você concluiu o intercâmbio ({prog.name}) e voltou ao Brasil: +{ex.points} pontos "
           f"{'gerais' if ex.field == 'geral' else 'na área de ' + ex.field} no currículo")


# ------------------------------------------------------------------ morar fora
HOUSEHOLD = ("COHABITING", "MARRIED")
PARTNER_PLANS = ("TOGETHER", "ALONE")


def household_partner(db: Session, user_id: int) -> tuple[Relationship, Person] | None:
    """Quem mora com você (união estável ou casamento)."""
    for r in db.scalars(select(Relationship).where(Relationship.user_id == user_id, Relationship.stage.in_(HOUSEHOLD)).order_by(Relationship.id)):
        per = db.get(Person, r.person_id)
        if per is not None and per.alive:
            return r, per
    return None


def partner_reaction(db: Session, user_id: int, ref: date, rel: Relationship, per: Person, code: str) -> str:
    """WANTS_TO_GO (quer ir junto) | UNDERSTANDS (aceita, mas fica) | ANGRY (briga por você querer sair)."""
    h = hash01("abroad-partner", user_id, rel.id, ref.isoformat(), code)
    go_p = max(0.05, min(0.85, 0.10 + rel.affinity / 200 + (per.sociability - 50) / 300))
    if h < go_p:
        return "WANTS_TO_GO"
    return "ANGRY" if (rel.affinity < 60 or h > 0.75) else "UNDERSTANDS"


def _partner_text(per: Person, reaction: str) -> str:
    n = per.name.split()[0]
    return {"WANTS_TO_GO": f"{n} quer ir com você!", "UNDERSTANDS": f"{n} entende, mas prefere ficar.",
            "ANGRY": f"{n} ficou bravo(a): não quer que você vá embora."}[reaction]


def _apply_partner_plan(db: Session, user_id: int, ref: date, rel: Relationship, per: Person, reaction: str, plan: str, where: str) -> str:
    n = per.name.split()[0]
    if plan == "TOGETHER" and reaction != "ANGRY":
        rel.affinity, rel.trust = min(100, rel.affinity + 5), min(100, rel.trust + 3)
        per.preferences = {**(per.preferences or {}), "abroad_with_you": where}
        ls.log(db, user_id, ref, "ABROAD_PARTNER", f"{n} foi morar com você em {where}")
        return f"{n} foi junto"
    # sozinho (ou o parceiro recusou ir): a briga depende do que ele sentia
    drop, cut_p = (25, 0.50) if reaction == "ANGRY" else (20, 0.35) if reaction == "WANTS_TO_GO" else (10, 0.15)
    if plan == "TOGETHER":
        drop, cut_p = 15, 0.30                      # insistiu para ele ir e ele não quis
    rel.affinity, rel.trust = max(0, rel.affinity - drop), max(0, rel.trust - drop // 2)
    if hash01("abroad-partner-cut", user_id, rel.id, ref.isoformat()) < cut_p or rel.affinity < 15:
        rel.stage, rel.ended_month = "ENDED", ref
        ls.log(db, user_id, ref, "ABROAD_BREAKUP", f"{n} terminou com você por causa da sua ida para {where}")
        return f"{n} terminou o relacionamento"
    ls.log(db, user_id, ref, "ABROAD_STRAIN", f"{n} ficou magoado(a) com a sua ida para {where} (afinidade −{drop})")
    return f"{n} ficou magoado(a) (afinidade −{drop})"


def move_abroad(db: Session, user_id: int, month: SimMonth, code: str, partner_plan: str | None = None) -> dict:
    budget_service.require_open(month)
    code = code.upper()
    if code == cr.HOME:
        raise FinanceError("escolha um país diferente do Brasil")
    try:
        c = cr.get(code)
    except ValueError as e:
        raise FinanceError(str(e)) from None
    p = ls.get_profile(db, user_id, lock=True)
    _require_can_leave(p)
    if active_exchange(db, user_id):
        raise ConflictError("termine o intercâmbio antes de mudar de país")
    ref = month.ref_month
    hp = household_partner(db, user_id)
    reaction = partner_reaction(db, user_id, ref, hp[0], hp[1], code) if hp else None
    if hp and partner_plan is None:                    # quem mora com você opina antes: a decisão é sua
        return {"needs_partner_decision": True, "country": code,
                "partner": {"person_id": hp[1].id, "name": hp[1].name, "stage": hp[0].stage, "reaction": reaction, "message": _partner_text(hp[1], reaction)},
                "plans": list(PARTNER_PLANS)}
    if partner_plan is not None and partner_plan not in PARTNER_PLANS:
        raise FinanceError("escolha ir junto ou ir sozinho")
    ended = _leave_brazil_jobs(db, user_id, ref)
    pre = upfront_brl(db, user_id, code, ref)
    p.country, p.abroad_since = code, ref
    ls.log(db, user_id, ref, "MOVE_ABROAD", f"Você se mudou para {c.name}" + (f"; largou os empregos presenciais: {', '.join(ended)}" if ended else ""))
    out = []
    if hp:
        out.append(_apply_partner_plan(db, user_id, ref, hp[0], hp[1], reaction, partner_plan, c.name))
    out += reactions(db, user_id, ref, temporary=False, where=f"mudança para {c.name}", skip={hp[0].id} if hp else frozenset())
    db.flush()
    ls.sync_month(db, user_id, month)
    return {"country": code, "upfront": pre, "ended_jobs": ended, "reactions": out}


# ------------------------------------------------------------------ viagem de lazer com quem você ama
TRIP_BASE_BRL = D("1800")           # por pessoa, para um país com custo de vida igual ao do Brasil
TRIP_DOMESTIC_BRL = D("1200")


def trip_quote(code: str, people: int) -> Decimal:
    code = code.upper()
    base = TRIP_DOMESTIC_BRL if code == cr.HOME else TRIP_BASE_BRL * D(str(round(cr.get(code).cost_index, 3))) * D("1.6")
    return quantize_money(base * people)


def take_trip(db: Session, user_id: int, month: SimMonth, code: str, companion_ids: list[int]) -> dict:
    """Viagem curta: você chama pessoas das suas relações. Elas aceitam conforme a afinidade; todo mundo volta mais perto (ou nem tanto)."""
    from backend.models import FlowKind
    from backend.services import finance_ledger as fl
    budget_service.require_open(month)
    try:
        c = cr.get(code.upper())
    except ValueError as e:
        raise FinanceError(str(e)) from None
    p = ls.get_profile(db, user_id, lock=True)
    ref = month.ref_month
    ids = list(dict.fromkeys(companion_ids))[:4]
    going, declined = [], []
    for pid in ids:
        per = db.get(Person, pid)
        rel = db.scalar(select(Relationship).where(Relationship.person_id == pid, Relationship.user_id == user_id)) if per else None
        if per is None or rel is None or per.user_id != user_id or rel.stage == "ENDED" or not per.alive:
            raise NotFoundError("pessoa não encontrada")
        if hash01("trip-accept", user_id, pid, ref.isoformat(), code) < 0.35 + rel.affinity / 150:
            going.append((per, rel))
        else:
            declined.append(per.name.split()[0])
    cost = trip_quote(code, 1 + len(going))
    p.activity_seq += 1
    fl.post_entry(db, user_id, kind=FlowKind.EXPENSE, amount=cost, description=f"Viagem para {c.name}" + (f" com {len(going)} acompanhante(s)" if going else ""),
                  ref_month=ref, entry_date=ref, idempotency_key=f"trip:{p.activity_seq}")
    ls._hit_mood(p, wellbeing=5 + 2 * len(going), satisfaction=6 + 2 * len(going), social=2 * len(going))
    for per, rel in going:
        rel.affinity, rel.trust = min(100, rel.affinity + 6), min(100, rel.trust + 3)
        rel.last_interaction_month, rel.last_story = ref, f"Viagem para {c.name}"[:200]
    names = ", ".join(per.name.split()[0] for per, _ in going)
    ls.log(db, user_id, ref, "TRIP", f"Você viajou para {c.name}" + (f" com {names}" if names else ""))
    db.flush()
    ls.sync_month(db, user_id, month)
    return {"country": c.code if hasattr(c, "code") else code.upper(), "cost": str(cost), "went": [per.name for per, _ in going], "declined": declined}


def return_home(db: Session, user_id: int, month: SimMonth) -> dict:
    budget_service.require_open(month)
    p = ls.get_profile(db, user_id, lock=True)
    if p.country == "BR":
        raise ConflictError("você já mora no Brasil")
    if active_exchange(db, user_id):
        raise ConflictError("você está em intercâmbio: interrompa-o ou espere terminar")
    from backend.services import career_hub
    ref = month.ref_month
    old = p.country
    for j in career_hub.active_jobs(db, user_id, ref):
        if j.country != "BR" and j.work_mode != "REMOTE":
            career_hub._end_job(db, j, ref, "ABROAD")
    p.country, p.abroad_since = "BR", None
    back = quantize_money(D(cr.get(old).flight) * D(str(xr.RESIDENT_FLIGHT_BACK)))
    p.one_offs = {**(p.one_offs or {}), f"life:return:{ref:%Y-%m}": {"name": f"Passagem de volta de {cr.get(old).name}", "amount": str(back), "cat": "Moradia", "month": ref.isoformat()}}
    ls.log(db, user_id, ref, "RETURN_HOME", f"Você voltou para o Brasil (saiu de {cr.get(old).name})")
    db.flush()
    ls.sync_month(db, user_id, month)
    return {"country": "BR", "flight_brl": str(back)}


# ------------------------------------------------------------------ orçamento e fechamento
def desired_items(db: Session, user_id: int, ref: date, want) -> None:
    p = ls.get_profile(db, user_id, create=False)
    if p is None:
        return
    for k, v in (p.one_offs or {}).items():                       # despesas pontuais (ex.: passagem de volta) do mês
        if v.get("month") == ref.isoformat():
            want(k, v["name"], ls.FlowKind.INCOME if v.get("kind") == "INCOME" else ls.FlowKind.EXPENSE, v.get("cat", "Moradia"), D(v["amount"]))
    if p.country == "BR":
        return
    ex = active_exchange(db, user_id)
    code = p.country
    c = cr.get(code)
    living = ws.living_brl(db, user_id, code, ref, "NORMAL")
    want(f"life:abroad:{code}", f"Vida em {c.name} (aluguel, comida, contas e transporte)", ls.FlowKind.EXPENSE, "Moradia", D(living["total"]))
    if ex is not None:
        prog = xr.PROGRAMS[ex.program_key]
        if prog.tuition:
            want(f"life:exchange:{ex.id}:tuition", f"Curso: {prog.name}", ls.FlowKind.EXPENSE, "Educação", ws.convert(db, user_id, code, prog.tuition * float(ws.price_level(db, user_id, code, ref)), ref, friction=True))
        if prog.stipend:
            want(f"life:exchange:{ex.id}:stipend", f"Bolsa/estágio: {prog.name}", ls.FlowKind.INCOME, "Renda extra", ws.convert(db, user_id, code, prog.stipend * float(ws.price_level(db, user_id, code, ref)), ref))
        if ref == ex.start_month:
            want(f"life:exchange:{ex.id}:start", "Intercâmbio: passagem, visto e instalação", ls.FlowKind.EXPENSE, "Educação", ex.upfront_brl)
    elif p.abroad_since == ref:
        want(f"life:abroad:{code}:start", f"Mudança para {c.name}: passagem, visto e instalação", ls.FlowKind.EXPENSE, "Moradia", D(upfront_brl(db, user_id, code, ref)["total"]))


def process_month(db: Session, p, ref: date) -> None:
    ex = active_exchange(db, p.user_id)
    if ex is None:
        return
    ex.progress += 1
    if ex.progress >= ex.months_total:
        _finish_exchange(db, p, ex, ref)


def view(db: Session, user_id: int, ref: date) -> dict:
    p = ls.get_profile(db, user_id)
    ex = active_exchange(db, user_id)
    c = cr.get(p.country or "BR")
    return {
        "country": c.code, "country_name": c.name, "flag": c.flag, "currency": c.currency, "since": p.abroad_since,
        "rate": str(ws.fx(db, user_id, c.code, ref)),
        "living_month": ws.living_brl(db, user_id, c.code, ref) if c.code != "BR" else None,
        "exchange": ({"id": ex.id, "program": ex.program_key, "name": xr.PROGRAMS[ex.program_key].name, "country": ex.country, "progress": ex.progress,
                      "months": ex.months_total, "points": ex.points, "field": ex.field} if ex else None),
        "programs": [{"key": q.key, "country": q.country, "country_name": cr.get(q.country).name, "flag": cr.get(q.country).flag, "name": q.name, "kind": q.kind,
                      "months": q.months, "field": q.field, "points": q.points, "note": q.note, "language": cr.get(q.country).language,
                      "cost": preview(db, user_id, ref, program_key=q.key)} for q in xr.PROGRAMS.values()],
        "countries": [{"code": x.code, "name": x.name, "flag": x.flag, "currency": x.currency, "language": x.language,
                       "cost": preview(db, user_id, ref, country=x.code)} for x in cr.COUNTRIES.values() if x.code != "BR"],
        "done": [{"id": e.id, "name": e.detail.get("name"), "country": e.country, "months": e.months_total, "points": e.points, "field": e.field, "status": e.status}
                 for e in db.scalars(select(Exchange).where(Exchange.user_id == user_id, Exchange.status != "ACTIVE").order_by(Exchange.id.desc()))],
    }
