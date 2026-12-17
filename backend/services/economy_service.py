"""Economia simulada e eventos (etapa 5).

Uma única economia por usuário/partida, consultada por TODOS os módulos (orçamento, família, empresas, bens,
financiamentos) — nunca há valores econômicos independentes por módulo.

Ordem na abertura de cada mês (`advance_to_month`, chamada pelo fechamento mensal):
  1. condições econômicas (processo latente determinístico)  2. fim/decisão automática de eventos
  3. novos eventos (probabilidades condicionadas ao estado)  4. índices de preços por categoria
  5. reajuste das recorrências indexadas  6. itens do orçamento gerados pelos eventos.
Os módulos dependentes (itens recorrentes, bens, família) rodam DEPOIS no fechamento, já com os novos índices.

Idempotência: `EconomyState` é único por (usuário, mês) e `WorldEvent` por (usuário, chave, início): reprocessar o
mês não repete nada. Reprodutibilidade: toda aleatoriedade usa `hash01(seed, ...)`.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core import qcache
from backend.core.money import quantize_money
from backend.models import (
    Company, CompanyPartner, CompanySegment, CompanyStatus, EconomicCrisis, EconomyState, Employee, EmployeeStatus, Good, GoodCategory,
    GoodStatus, Occupancy, RealEstateDetails, Relationship, EntryOrigin, FlowKind, GameProfile, REAL_ESTATE, RecurringItem,
    RecurringItemVersion, SimMonth, TransactionSource, WorldEvent,
)
from backend.services import budget_service, finance_ledger, item_sync
from backend.services import partners as partners_mod
from backend.services import economy_events as E
from backend.services.engine import crises as engine_crises
from backend.services.engine import world as engine_world
from backend.services.engine.params import SimParams
from backend.services.finance_ledger import ConflictError, FinanceError, NotFoundError
from backend.services.life_rules import hash01
from backend.models import Person

ONE = Decimal("1.0000")
D = Decimal
PREFIX = ("econ:",)
RANGES = {"inflation": (-2, 40), "interest": (1, 30), "unemployment": (2, 30), "growth": (-10, 10),
          "demand": (50, 150), "confidence": (0, 100)}
# nomes públicos (colunas) -> nomes do motor
ENGINE_KEY = {"interest": "policy", "confidence": "consumer_conf"}
EXTRA_START = {"fx": (2.0, 30.0), "credit": (5, 95), "liquidity": (5, 100), "household_debt": (20, 130), "firm_debt": (20, 160),
               "business_conf": (0, 100), "commodity": (30, 400), "risk_appetite": (0, 100)}
CAT_NAME = {"saude": "Saúde", "alimentacao": "Alimentação", "moradia": "Moradia", "transporte": "Transporte",
            "educacao": "Educação", "lazer": "Lazer", "vestuario": "Vestuário"}


def rules_payroll(salary, regime=None):
    """Custo mensal real de um funcionário (CLT 2x, PJ 1x). Sem regime: CLT."""
    from backend.services import company_rules
    return company_rules.payroll_cost(salary, regime) if regime is not None else company_rules.payroll_cost(salary)


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


# ------------------------------------------------------------------ perfil da partida
def get_game(db: Session, user_id: int, *, create: bool = True) -> GameProfile | None:
    g = qcache.memo(db, ("game", user_id), lambda: db.scalar(select(GameProfile).where(GameProfile.user_id == user_id)))
    if g is None and create:
        g = GameProfile(user_id=user_id, mode="FREE", economy_mode="STATIC", seed=user_id)
        db.add(g)
        db.flush()
    return g


def is_dynamic(db: Session, user_id: int) -> bool:
    g = get_game(db, user_id, create=False)
    return g is not None and g.economy_mode == "DYNAMIC"


def get_state(db: Session, user_id: int, ref: date) -> EconomyState | None:
    """Estado vigente no mês (o mais recente até `ref`)."""
    return qcache.memo(db, ("state", user_id, ref), lambda: db.scalar(select(EconomyState).where(
        EconomyState.user_id == user_id, EconomyState.ref_month <= ref).order_by(EconomyState.ref_month.desc()).limit(1)))


def history(db: Session, user_id: int, limit: int = 36) -> list[EconomyState]:
    rows = list(db.scalars(select(EconomyState).where(EconomyState.user_id == user_id)
                           .order_by(EconomyState.ref_month.desc()).limit(limit)))
    return rows[::-1]


# ------------------------------------------------------------------ consultas usadas pelos outros módulos
def index_value(db: Session, user_id: int, ref_month: date, category: str) -> Decimal:
    st = get_state(db, user_id, ref_month)
    if st is None:
        return ONE
    return D(str(st.indices.get(category, 1)))


def financing_rate_add(db: Session, user_id: int, ref_month: date) -> Decimal:
    """Pontos percentuais somados às taxas de financiamento/empréstimo (juros acima/abaixo do nível inicial)."""
    st = get_state(db, user_id, ref_month)
    if st is None:
        return D("0")
    return (st.interest - D(str(E.INITIAL["interest"]))).quantize(D("0.0001"))


def active_events(db: Session, user_id: int, ref: date) -> list[WorldEvent]:
    return list(db.scalars(select(WorldEvent).where(
        WorldEvent.user_id == user_id, WorldEvent.status == "ACTIVE", WorldEvent.start_month <= ref,
        WorldEvent.end_month >= ref).order_by(WorldEvent.id)))


def engine_of(st: EconomyState | None) -> dict:
    return (st.engine or {}) if st is not None else {}


def asset_adjust(db: Session, user_id: int, ref: date, category) -> Decimal:
    """Variação extra (% no mês) do valor de um bem: imóveis seguem o índice imobiliário do motor (juros, crescimento,
    crédito e crises); eventos de valorização/desvalorização entram direto."""
    st = get_state(db, user_id, ref)
    if st is None:
        return D("0")
    pct = 0.0
    eng = engine_of(st)
    if category in REAL_ESTATE:
        if "house_ret" in eng.get("info", {}):
            pct += eng["info"]["house_ret"]
        else:                                                    # estado antigo (sem motor): regra simples
            pct += (float(st.growth) - 2.0) * 0.03 - (float(st.interest) - 10.5) * 0.04
    for ev in active_events(db, user_id, ref):
        pct += ev.effects.get("assets_all_pct", 0)
        if category in REAL_ESTATE:
            pct += ev.effects.get("assets_pct", 0)
    return D(str(round(pct, 4)))


def vacancy_boost(db: Session, user_id: int, ref: date) -> float:
    """Pressão de vacância (crise imobiliária): 0 = normal."""
    return float(engine_of(get_state(db, user_id, ref)).get("info", {}).get("crisis_effects", {}).get("vacancy", 0.0))


def _company_events(db: Session, c: Company, ref: date) -> list[WorldEvent]:
    out = []
    for ev in active_events(db, c.user_id, ref):
        if ev.scope == "WORLD" or (ev.scope == "SECTOR" and ev.sector == c.segment.value) or \
                (ev.scope == "COMPANY" and ev.company_id == c.id):
            out.append(ev)
    return out


CRISIS_SECTOR_AMPLIFIER = 3.0       # o efeito setorial do motor (-14% na recessão) vale x3 nas VENDAS: crise derruba dezenas de %


def sector_crisis_pct(db: Session, c: Company, ref: date) -> float:
    """Efeito das crises ativas sobre a demanda do setor da empresa (% , negativo), já ampliado para as vendas."""
    st = get_state(db, c.user_id, ref)
    if st is None:
        return 0.0
    return float(engine_of(st).get("info", {}).get("sector", {}).get(c.segment.value, 0.0)) * CRISIS_SECTOR_AMPLIFIER


def company_crisis_info(db: Session, c: Company, ref: date) -> dict:
    """Aviso para a tela da empresa: crises ativas que atingem o setor e quanto elas tiram das vendas."""
    st = get_state(db, c.user_id, ref)
    pct = sector_crisis_pct(db, c, ref)
    crises = [{"type": x.type, "label": x.label, "phase": x.phase, "intensity": float(x.intensity),
               "sector_pct_at_peak": float(x.sectors.get(c.segment.value, 0.0)) * CRISIS_SECTOR_AMPLIFIER}
              for x in db.scalars(select(EconomicCrisis).where(EconomicCrisis.user_id == c.user_id, EconomicCrisis.status == "ACTIVE",
                                                              EconomicCrisis.start_month <= ref))
              if c.segment.value in (x.sectors or {})]
    demand_index = float(st.demand) if st is not None else 100.0
    active = bool(crises) and (pct < -0.5 or demand_index < 97)
    return {"active": active, "sector_pct": round(pct, 1), "demand_index": round(demand_index, 1),
            "sales_mult": round(company_demand_mult(db, c, ref), 3), "crises": crises if active else []}


def company_demand_mult(db: Session, c: Company, ref: date) -> float:
    st = get_state(db, c.user_id, ref)
    if st is None:
        return 1.0
    mult = float(st.demand) / 100.0
    mult *= max(0.2, 1 + sector_crisis_pct(db, c, ref) / 100.0)                 # efeito das crises no setor
    for ev in _company_events(db, c, ref):
        mult *= 1 + ev.effects.get("company_demand_pct", 0) / 100.0
    return mult


def supplier_category(c: Company) -> str:
    if c.segment.value in E.FOOD_SEGMENTS:
        return "alimentacao"
    return "materiais_construcao" if c.segment.value == "CONSTRUCTION" else "insumos"


def supplier_mult(db: Session, c: Company, ref: date) -> Decimal:
    st = get_state(db, c.user_id, ref)
    if st is None:
        return D(1)
    m = D(str(st.indices.get(supplier_category(c), 1)))
    for ev in _company_events(db, c, ref):
        m *= 1 + D(str(ev.effects.get("supplier_pct", 0))) / 100
    return m


# ------------------------------------------------------------------ início do mundo
def sim_params(db: Session, user_id: int) -> SimParams:
    g = get_game(db, user_id, create=False)
    return SimParams.from_dict((g.config or {}).get("sim") if g else None)


def _persist_state(db: Session, user_id: int, ref: date, ws, info) -> EconomyState:
    m = ws.macro
    eng = ws.to_dict()
    eng["info"] = {"factors": info.factors if info else {}, "class_ret": info.crisis_effects.get("class_ret", {}) if info else {},
                   "sector": info.crisis_effects.get("sector", {}) if info else {}, "house_ret": info.house_ret if info else 0.0,
                   "crisis_effects": {k: v for k, v in (info.crisis_effects if info else {}).items() if k not in ("class_ret", "sector")}}
    st = EconomyState(user_id=user_id, ref_month=ref, inflation=D(str(round(m["inflation"], 4))), interest=D(str(round(m["policy"], 4))),
                      unemployment=D(str(round(m["unemployment"], 4))), growth=D(str(round(m["growth"], 4))),
                      demand=D(str(round(m["demand"], 4))), confidence=D(str(round(m["consumer_conf"], 4))),
                      monthly_changes={k: round(v, 4) for k, v in ws.changes.items()}, indices=ws.indices, engine=eng)
    eng["regime"] = ws.regime
    db.add(st)
    db.flush()
    cache = qcache.active(db)
    if cache is not None:                                     # estado novo: as leituras guardadas de `get_state` ficaram velhas
        for k in [k for k in cache if isinstance(k, tuple) and k and k[0] == "state"]:
            del cache[k]
    return st


def _persist_crises(db: Session, user_id: int, ws, ref: date) -> None:
    for d in ws.crises:
        c = engine_crises.Crisis.from_dict(d)
        start = date.fromisoformat(c.start + "-01")
        row = db.scalar(select(EconomicCrisis).where(EconomicCrisis.user_id == user_id, EconomicCrisis.type == c.type,
                                                     EconomicCrisis.start_month == start))
        label, _, _, _, sectors, classes = engine_crises.TYPES[c.type]
        if row is None:
            row = EconomicCrisis(user_id=user_id, type=c.type, label=label, start_month=start, sectors=sectors, assets=classes,
                                 triggers=c.triggers)
            db.add(row)
        row.phase, row.intensity, row.peak, row.path = c.phase, D(str(round(c.intensity, 3))), D(str(round(c.peak, 3))), c.path
        if c.ended:
            row.status, row.end_month = "ENDED", date.fromisoformat(c.ended + "-01")
    db.flush()


def start_world(db: Session, user_id: int, month: SimMonth, *, seed: int, initial: dict | None = None,
                sim: dict | None = None) -> GameProfile:
    """Liga a economia dinâmica (uma vez) com semente, condições iniciais e parâmetros de simulação configuráveis."""
    g = get_game(db, user_id)
    if db.scalar(select(EconomyState.id).where(EconomyState.user_id == user_id).limit(1)):
        raise ConflictError("a economia desta partida já foi iniciada")
    over: dict = {}
    for k, v in (initial or {}).items():
        if k in RANGES:
            lo, hi = RANGES[k]
        elif k in EXTRA_START:
            lo, hi = EXTRA_START[k]
        else:
            raise FinanceError(f"condição econômica desconhecida: {k}")
        if not lo <= float(v) <= hi:
            raise FinanceError(f"{k} deve estar entre {lo} e {hi}")
        over[ENGINE_KEY.get(k, k)] = float(v)
    if "growth" in over:                                         # crescimento inicial vira hiato do produto equivalente
        over["gap"] = (over.pop("growth") - 2.0) / 0.8
    g.economy_mode, g.seed = "DYNAMIC", seed
    g.config = {**(g.config or {}), "sim": SimParams.from_dict(sim).__dict__}
    ws = engine_world.initial_world(over)
    ws.macro["growth"] = float(initial["growth"]) if initial and "growth" in initial else ws.macro["growth"]
    _persist_state(db, user_id, month.ref_month, ws, None)
    return g


def ws_of(st: EconomyState) -> engine_world.WorldState:
    """Estado do motor guardado no mês (ou conversão de um estado antigo, anterior ao motor)."""
    if st.engine and "macro" in st.engine:
        return engine_world.WorldState.from_dict({k: v for k, v in st.engine.items() if k not in ("info",)})
    over = {"inflation": float(st.inflation), "policy": float(st.interest), "unemployment": float(st.unemployment),
            "consumer_conf": float(st.confidence), "demand": float(st.demand), "gap": (float(st.growth) - 2.0) / 0.8}
    ws = engine_world.initial_world(over)
    for c, v in (st.indices or {}).items():
        ws.indices[c] = v
    return ws


# ------------------------------------------------------------------ eventos
def _context(db: Session, user_id: int, ref: date) -> dict:
    from backend.services import life_service
    g = get_game(db, user_id)
    prof = life_service.get_profile(db, user_id, create=False)
    partner = life_service.active_partner(db, user_id) if prof else None
    return {
        "companies": list(db.scalars(select(Company).where(Company.user_id == user_id, Company.status == CompanyStatus.ACTIVE)
                                     .order_by(Company.id))),
        "health": prof.health if prof else 70, "work_level": prof.work_level if prof else "NORMAL",
        "housing_kind": prof.housing_kind if prof else "EXISTING", "partner": partner is not None,
        "children": bool(prof and life_service.children(db, user_id)),
        "relationships": bool(prof and db.scalar(select(func.count(Relationship.id)).where(
            Relationship.user_id == user_id, Relationship.stage != "ENDED"))),
        "friends": (db.scalar(select(func.count(Relationship.id)).where(
            Relationship.user_id == user_id, Relationship.stage.in_(("FRIEND", "DATING", "COHABITING", "MARRIED")))) or 0) if prof else 0,
        "salary": item_sync.salary_total(db, user_id, ref),
        "co_employees": {c: n for c, n in db.execute(select(Employee.company_id, func.count(Employee.id)).join(Company, Company.id == Employee.company_id).where(
            Company.user_id == user_id, Employee.status == EmployeeStatus.ACTIVE).group_by(Employee.company_id))},
        "co_partners": {c: n for c, n in db.execute(select(CompanyPartner.company_id, func.count(CompanyPartner.id)).join(
            Company, Company.id == CompanyPartner.company_id).where(Company.user_id == user_id, CompanyPartner.status == "ACTIVE")
            .group_by(CompanyPartner.company_id))},
        "has_vehicle": bool(db.scalar(select(func.count(Good.id)).where(
            Good.user_id == user_id, Good.status == GoodStatus.ACTIVE, Good.category.in_((GoodCategory.CAR, GoodCategory.MOTORCYCLE))))),
        "has_rented": bool(db.scalar(select(func.count(RealEstateDetails.good_id)).join(Good, Good.id == RealEstateDetails.good_id).where(
            Good.user_id == user_id, Good.status == GoodStatus.ACTIVE, RealEstateDetails.occupancy.in_((Occupancy.RENTED, Occupancy.SHORT_STAY))))),
        "months": budget_service.months_between(g.started_month, ref) if g.started_month else 12,
        "has_degree": bool(prof and prof.degrees), "enrolled": bool(prof and prof.degree_field), "age": prof.age_years if prof else 28,
        "in_jail": bool(prof and prof.jail_months > 0), "stress": prof.stress if prof else 0, "merit": prof.merit if prof else 0,
    }


def _make_event(db: Session, user_id: int, d: E.EventDef, ref: date, seed: int, ctx: dict) -> WorldEvent | None:
    sector = company = None
    name = d.name
    if d.scope == "SECTOR":
        pool = d.sectors or tuple(s.value for s in CompanySegment)
        sector = pool[int(hash01(seed, "sector", d.key, ref.isoformat()) * len(pool)) % len(pool)]
        name = f"{d.name} ({sector.lower()})"
    elif d.scope == "COMPANY":
        cs = ctx["companies"]
        if d.company_needs:                       # ex.: processo trabalhista só em empresa com funcionários; calote só com sócios
            have = ctx.get("co_employees" if d.company_needs == "employees" else "co_partners", {})
            cs = [c for c in cs if have.get(c.id, 0) > 0]
        if not cs:
            return None
        co = cs[int(hash01(seed, "co", d.key, ref.isoformat(), user_id) * len(cs)) % len(cs)]
        company, sector, name = co.id, co.segment.value, f"{d.name} — {co.name}"
    lo, hi = d.duration
    who = user_id if d.scope in ("USER", "COMPANY") else 0           # eventos de mundo: iguais para quem divide a semente
    dur = lo + int(hash01(seed, "dur", d.key, ref.isoformat(), who) * (hi - lo + 1))
    ev = WorldEvent(user_id=user_id, key=d.key, name=name[:80], description=d.description, category=d.category,
                    scope=d.scope, sector=sector, company_id=company, positive=d.positive, intensity=d.intensity,
                    start_month=ref, end_month=budget_service.shift_month(ref, dur - 1), effects=dict(d.effects))
    if d.options:
        ev.status = "PENDING"
        ev.options = [{"key": o.key, "label": o.label, "hint": o.hint, "cost": o.cost} for o in d.options]
    db.add(ev)
    db.flush()
    if d.effects.get("on_spawn") == "partner_default" and ev.company_id:
        _partner_default(db, ev, ref, seed)
    return ev


def spawn_company_event(db: Session, c: Company, key: str, start: date, description: str | None = None) -> WorldEvent | None:
    """Cria SOB DEMANDA um evento com opções para uma empresa específica (ex.: processo trabalhista depois de uma demissão),
    a decidir a partir do mês `start`. Sem sorteio: quem chama decide. Idempotente por (usuário, evento, mês): se o mês já tem
    esse evento, tenta o seguinte (até 3 meses depois) e devolve None se todos estiverem ocupados."""
    d = E.CATALOG_BY_KEY[key]
    for k in range(4):
        ref = budget_service.shift_month(start, k)
        if db.scalar(select(WorldEvent.id).where(WorldEvent.user_id == c.user_id, WorldEvent.key == key, WorldEvent.start_month == ref)):
            continue
        ev = WorldEvent(user_id=c.user_id, key=key, name=f"{d.name} — {c.name}"[:80], description=(description or d.description)[:400],
                        category=d.category, scope=d.scope, sector=c.segment.value, company_id=c.id, positive=d.positive,
                        intensity=d.intensity, start_month=ref, end_month=ref, effects=dict(d.effects), status="PENDING",
                        options=[{"key": o.key, "label": o.label, "hint": o.hint, "cost": o.cost} for o in d.options])
        db.add(ev)
        db.flush()
        return ev
    return None


def _partner_default(db: Session, ev: WorldEvent, ref: date, seed: int) -> None:
    """O calote ACONTECE na criação do evento (o sócio sai com dinheiro); a decisão do jogador é sobre como reagir."""
    from backend.services import company_service, life_service
    c = db.get(Company, ev.company_id)
    actives = [p for p in partners_mod.partners_of(db, c.id) if p.status == "ACTIVE"]
    if not actives:
        return
    p = actives[int(hash01(seed, "default", c.id, ref.isoformat()) * len(actives)) % len(actives)]
    person = db.get(Person, p.person_id)
    loss = quantize_money(p.contribution * D("0.5"))
    p.status, p.left_month = "DEFAULTED", ref
    c.owner_share_pct = min(D(100), c.owner_share_pct + p.share_pct)         # as cotas dele(a) voltam para você
    company_service._post(db, c, ref, kind=FlowKind.EXPENSE, amount=loss, desc=f"Calote do sócio {person.name}", line="FIXED",
                          key=f"econ:ev:{ev.id}:calote", overdraft=True)
    ev.description = f"{person.name} retirou {loss} da empresa {c.name} e deixou a sociedade sem avisar. Como reagir?"
    ev.effects = {**ev.effects, "loss": str(loss), "partner_person_id": person.id}
    rel = db.scalar(select(Relationship).where(Relationship.user_id == ev.user_id, Relationship.person_id == person.id))
    if rel is not None:
        rel.affinity, rel.trust = life_service._clamp(rel.affinity - 30), life_service._clamp(rel.trust - 35)
    life_service.log(db, ev.user_id, ref, "LEGAL", f"{person.name} deu um calote na sociedade da empresa {c.name} (prejuízo de {loss})", person_id=person.id)
    prof = life_service.get_profile(db, ev.user_id, create=False)
    if prof is not None:
        life_service._hit_mood(prof, -6, -5)                              # ser traído por um sócio abala muito


def _activate(db: Session, ev: WorldEvent, ref: date) -> None:
    """Efeitos de ativação (uma única vez, protegidos pelo status): vida pessoal e despesas únicas."""
    from backend.services import life_service
    fx = dict(ev.effects)
    life_fx = fx.get("life")
    if life_fx:
        prof = life_service.get_profile(db, ev.user_id, create=False)
        if prof is not None:
            for attr, delta in life_fx.items():
                setattr(prof, attr, life_service._clamp(getattr(prof, attr) + delta))
            life_service.log(db, ev.user_id, ref, "EVENT", f"{ev.name}: {ev.description}", event_id=ev.id)
    if fx.get("work_level") or fx.get("lose_job") or fx.get("jail"):
        prof = life_service.get_profile(db, ev.user_id, create=False)
        if prof is not None:
            from backend.services import career_hub, jail_service
            if fx.get("work_level"):
                prof.work_level = fx["work_level"]
                life_service.log(db, ev.user_id, ref, "EVENT", f"{ev.name}: sua jornada passou a ser {WORK_LABEL.get(prof.work_level, prof.work_level)}.", event_id=ev.id)
            if fx.get("lose_job"):
                for j in career_hub.active_jobs(db, ev.user_id, ref):
                    career_hub._end_job(db, j, ref, "FIRED")
                career_hub.recalc_hours(db, ev.user_id)
                life_service.log(db, ev.user_id, ref, "JOB_QUIT", f"{ev.name}: você ficou sem emprego.", event_id=ev.id)
            if fx.get("jail"):
                jail_service.sentence(db, prof, ref, int(fx["jail"]), str(fx.get("why") or ev.name))
    wk = fx.get("merit") or fx.get("raise_pct")
    if wk:
        from backend.services import career_hub
        prof = life_service.get_profile(db, ev.user_id, create=False)
        if prof is not None:
            if fx.get("merit"):
                career_hub.add_merit(prof, fx["merit"])
            if fx.get("raise_pct"):
                job = career_hub._top_job(db, ev.user_id, ref)
                if job is not None:
                    career_hub.raise_salary(db, ev.user_id, job, budget_service.shift_month(ref, 1), fx["raise_pct"])
                    prof.last_raise_month = ref
                    life_service.log(db, ev.user_id, ref, "RAISE", f"Aumento de {fx['raise_pct']}% concedido ({ev.name})")
    jo = fx.pop("job_offer", None)
    if jo:
        from backend.services import career_hub
        off = career_hub.create_event_offer(db, ev.user_id, ref, ev.id, float(jo) if not isinstance(jo, bool) else 18.0)
        if off:
            ev.outcome = f"{ev.outcome or ''} O cargo: {off['title']} na {off['employer']} ({'remoto' if off.get('work_mode') == 'REMOTE' else 'presencial'}). Vá em Carreira para fechar o contrato (CLT ou PJ); se precisar, peça demissão do emprego atual.".strip()
    meet = fx.pop("meet", None)
    if meet:
        prof = life_service.get_profile(db, ev.user_id, create=False)
        if prof is not None and hash01("meetfx", ev.user_id, ev.id, ref.isoformat()) < meet["prob"]:
            life_service.meet_person(db, prof, ref, where=meet["where"], interest=meet.get("interest"))
    soc = fx.pop("social", None)
    if soc:
        from backend.services import social_service
        social_service.apply(db, ev, soc, fx.get("social_ctx") or {}, ref)
    if not fx.get("life") and ev.scope in ("USER", "COMPANY"):               # todo acontecimento mexe com o bem-estar e a satisfação
        w, sat = _default_mood(fx)
        prof = life_service.get_profile(db, ev.user_id, create=False)
        if prof is not None and (w or sat):
            life_service._hit_mood(prof, w, sat)
            life_service.log(db, ev.user_id, ref, "EVENT", f"{ev.name}: {ev.outcome or ev.description}", event_id=ev.id)
    aff = fx.get("relationship_affinity")
    if aff:
        for r in db.scalars(select(Relationship).where(Relationship.user_id == ev.user_id, Relationship.stage != "ENDED")):
            r.affinity = life_service._clamp(r.affinity + aff)
            r.last_interaction_month = ref if aff > 0 else r.last_interaction_month
    oneoff = []
    for i, o in enumerate(fx.get("oneoff", [])):
        amt = quantize_money(D(str(o["amount"])) * index_value(db, ev.user_id, ref, o.get("price_cat", "insumos")))
        oneoff.append({**o, "amount": str(amt), "month": ref.isoformat(), "i": i})
    if oneoff:
        fx["oneoff"] = oneoff
    co = fx.pop("company_oneoff", None)
    if co and ev.company_id:
        c = db.get(Company, ev.company_id)
        from backend.services import company_service
        if "payroll_mult" in co:                       # valores jurídicos proporcionais ao tamanho da folha da empresa
            payroll = sum((rules_payroll(e.salary, e.regime) for e in company_service._employees(db, c)), D("0.00"))
            amt = max(D("3000"), quantize_money(payroll * D(str(co["payroll_mult"])) * D(str((ev.effects or {}).get("claim_mult", 1.0)))))
        elif "setup_mult" in co:                       # quebra de equipamento: proporcional ao custo de estruturação do porte
            from backend.services import company_rules
            amt = max(D("500"), quantize_money(company_rules.setup_cost(company_rules.SEGMENTS[c.segment], c.size, c.channel) * D(str(co["setup_mult"]))))
        elif "rent_mult" in co:                        # despejo: múltiplos do aluguel do ponto
            lease = company_service._lease(db, c)
            amt = max(D("1500"), quantize_money((lease.monthly_rent if lease else D("0")) * D(str(co["rent_mult"]))))
        else:
            amt = quantize_money(D(str(co["amount"])) * index_value(db, ev.user_id, ref, co.get("price_cat", "insumos")))
        company_service._post(db, c, ref, kind=FlowKind.EXPENSE, amount=amt, desc=f"{co['label']} (evento)", line="FIXED",
                              key=f"econ:ev:{ev.id}:company", overdraft=True)
        if ev.category == "BUSINESS" and ev.key == "processo_trabalhista":
            life_service.log(db, ev.user_id, ref, "LEGAL", f"Processo trabalhista na empresa {c.name}: {co['label'].lower()} ({amt})")
    act = fx.pop("company_action", None)
    if act and ev.company_id:
        from backend.services import company_service
        company_service.apply_incident_action(db, db.get(Company, ev.company_id), ev.id, ref, act)
    ci = fx.pop("company_income", None)
    if ci and ev.company_id:                           # ressarcimento de um calote (acordo ou justiça)
        c = db.get(Company, ev.company_id)
        from backend.services import company_service
        loss = D(str((ev.effects or {}).get("loss", "0")))
        amt = quantize_money(loss * D(str(ci["loss_mult"])))
        if amt > 0:
            company_service._post(db, c, ref, kind=FlowKind.INCOME, amount=amt, desc=f"{ci['label']} (evento)", line="REVENUE",
                                  key=f"econ:ev:{ev.id}:recovery")
    ev.effects = fx


def _default_mood(fx: dict) -> tuple[int, int]:
    """Efeito padrão no humor quando o resultado não define um: dinheiro perdido pesa, ganho e conquistas animam, processos pesam mais."""
    exp = sum(float(o["amount"]) for o in fx.get("oneoff", []) if o.get("kind") == "EXPENSE")
    inc = sum(float(o["amount"]) for o in fx.get("oneoff", []) if o.get("kind") == "INCOME")
    w = sat = 0
    if fx.get("company_oneoff"):
        w, sat = (-4, -3) if "label" in fx["company_oneoff"] and any(k in fx["company_oneoff"]["label"].lower() for k in ("trabalhista", "advogado", "condenação", "acordo")) else (-2, -2)
    elif exp >= 1500:
        w, sat = -3, -2
    elif exp > 0 and inc == 0:
        w, sat = -2, -1
    elif inc > 0 and exp == 0:
        w, sat = 2, 2
    if fx.get("company_income"):
        w, sat = w + 2, sat + 2
    pct = fx.get("income_pct", 0) or fx.get("raise_pct", 0)
    if pct > 0:
        w, sat = w + 2, sat + 3
    elif pct < 0:
        w, sat = w - 3, sat - 3
    return w, sat


def _spawn(db: Session, user_id: int, ref: date, seed: int, macro: dict, freq: float = 1.0) -> list[WorldEvent]:
    ctx = _context(db, user_id, ref)
    new: list[WorldEvent] = []
    cap = {"world": 2, "user": 1}
    count = {"world": 0, "user": 0}
    for d in E.CATALOG:
        bucket = "world" if d.scope in ("WORLD", "SECTOR") else "user"
        if count[bucket] >= cap[bucket]:
            continue
        p = d.prob * d.cond(macro, ctx) * freq
        if p <= 0:
            continue
        busy = db.scalar(select(WorldEvent.id).where(
            WorldEvent.user_id == user_id, WorldEvent.key == d.key,
            WorldEvent.end_month >= budget_service.shift_month(ref, -6)).limit(1))     # sem repetição imediata
        if busy:
            continue
        who = user_id if bucket == "user" else 0
        if hash01(seed, "ev", d.key, ref.isoformat(), who) >= min(0.6, p):
            continue
        ev = _make_event(db, user_id, d, ref, seed, ctx)
        if ev is None:
            continue
        count[bucket] += 1
        if ev.status == "ACTIVE":
            _activate(db, ev, ref)
        new.append(ev)
    new.extend(_spawn_incidents(db, user_id, ref, seed, freq))
    return new


def _spawn_incidents(db: Session, user_id: int, ref: date, seed: int, freq: float = 1.0) -> list[WorldEvent]:
    """Imprevistos POR EMPRESA (fase 5): despejo, processo trabalhista e quebra de equipamento. A probabilidade mensal depende do estado
    de cada empresa (`company_incidents`) e o sorteio é `hash01(semente, ...)`. No máximo `INCIDENT_CAP` por mês na carteira; o
    mesmo imprevisto não se repete na mesma empresa em 6 meses. A decisão aparece ANTES do fechamento do mês (PENDING)."""
    from backend.services import company_incidents as inc
    comps = list(db.scalars(select(Company).where(Company.user_id == user_id, Company.status == CompanyStatus.ACTIVE).order_by(Company.id)))
    out: list[WorldEvent] = []
    for d in E.CATALOG:
        if d.co_prob is None:
            continue
        for c in comps:
            if len(out) >= inc.INCIDENT_CAP:
                return out
            p = d.co_prob(db, c, ref) * freq
            if p <= 0:
                continue
            if db.scalar(select(WorldEvent.id).where(WorldEvent.user_id == user_id, WorldEvent.key == d.key, WorldEvent.company_id == c.id,
                                                     WorldEvent.end_month >= budget_service.shift_month(ref, -6)).limit(1)):
                continue
            if hash01(seed, "inc", d.key, ref.isoformat(), c.id) >= min(1.0, p):
                continue
            text, extra = inc.describe(db, c, d.key, ref)
            ev = spawn_company_event(db, c, d.key, ref, text or None)
            if ev is None:
                continue
            if extra:
                ev.effects = {**ev.effects, **extra}
            out.append(ev)
    return out


WORK_LABEL = {"REDUCED": "reduzida", "NORMAL": "normal", "INTENSE": "intensa"}
LIFE_LABEL = {"health": "saúde", "wellbeing": "bem-estar", "satisfaction": "satisfação", "quality": "qualidade de vida", "social": "vida social"}


def consequences(fx: dict) -> list[str]:
    """O que a escolha mudou, em linguagem do jogador (mostrado no popup de resultado). Cadeias futuras (`follow`) ficam ocultas."""
    out: list[str] = []
    if fx.get("jail"):
        out.append(f"⛓️ Condenado(a): {fx['jail']} mês(es) de prisão e perda dos empregos")
    if fx.get("lose_job"):
        out.append("📤 Você ficou sem emprego")
    if fx.get("work_level"):
        out.append(f"🕒 Jornada de trabalho {WORK_LABEL.get(fx['work_level'], fx['work_level'])}")
    if fx.get("raise_pct"):
        out.append(f"💼 Aumento de {fx['raise_pct']}% no salário (a partir do mês seguinte)")
    if fx.get("merit"):
        out.append(f"⭐ Reputação no trabalho {'+' if fx['merit'] > 0 else ''}{fx['merit']}")
    inc = sum(float(o["amount"]) for o in fx.get("oneoff", []) if o.get("kind") == "INCOME")
    exp = sum(float(o["amount"]) for o in fx.get("oneoff", []) if o.get("kind") != "INCOME")
    if inc:
        out.append(f"💰 Entrada de cerca de R$ {inc:,.0f}".replace(",", "."))
    if exp:
        out.append(f"💸 Gasto de cerca de R$ {exp:,.0f}".replace(",", "."))
    for k, v in (fx.get("life") or {}).items():
        if v:
            out.append(f"{'📈' if v > 0 else '📉'} {LIFE_LABEL.get(k, k).capitalize()} {'+' if v > 0 else ''}{v}")
    if fx.get("relationship_affinity"):
        v = fx["relationship_affinity"]
        out.append(f"{'💞' if v > 0 else '💔'} Afinidade com quem convive {'+' if v > 0 else ''}{v}")
    return out


def _vary_effects(fx: dict, k: float) -> dict:
    """Escala a intensidade dos efeitos (percentuais, valores e humor) por um fator sorteado: decisões iguais têm resultados diferentes."""
    out = dict(fx)
    for key in ("income_pct", "raise_pct"):
        if isinstance(out.get(key), (int, float)) and out[key]:
            out[key] = round(out[key] * k, 1)
    if out.get("life"):
        out["life"] = {a: (int(round(v * k)) or (1 if v > 0 else -1 if v < 0 else 0)) for a, v in out["life"].items()}
    if out.get("oneoff"):
        out["oneoff"] = [{**o, "amount": round(o["amount"] * (k if o.get("kind") == "EXPENSE" else 1 / k if k else 1), 2)} for o in out["oneoff"]]
    return out


def _resolve(db: Session, ev: WorldEvent, option_key: str, month_ref: date, seed: int) -> WorldEvent:
    d = E.CATALOG_BY_KEY[ev.key]
    opt = next((o for o in d.options if o.key == option_key), None)
    if opt is None:
        raise FinanceError("opção inválida para este evento")
    r, acc, chosen = hash01(seed, "dec", ev.key, ev.start_month.isoformat(), opt.key, ev.user_id), 0.0, opt.outcomes[-1]
    for oc in opt.outcomes:
        acc += oc.prob
        if r < acc:
            chosen = oc
            break
    fx = _vary_effects(dict(chosen.effects), 0.65 + 0.85 * hash01(seed, "var", ev.key, ev.id, option_key))      # a mesma escolha não rende sempre o mesmo
    outcome_text = chosen.text
    jo = fx.pop("job_offer", None)
    if jo:                                             # a proposta aparece já com o cargo; o contrato (CLT/PJ) é fechado em Carreira
        from backend.services import career_hub
        off = career_hub.create_event_offer(db, ev.user_id, month_ref, ev.id, float(jo))
        if off:
            outcome_text += f" O cargo: {off['title']} na {off['employer']} ({'remoto' if off.get('work_mode') == 'REMOTE' else 'presencial'}). Vá em Carreira > Procurar emprego para fechar o contrato (CLT ou PJ); se precisar, peça demissão do emprego atual."
    oneoff = list(fx.get("oneoff", []))
    if opt.cost:
        if ev.category == "BUSINESS":
            fx["company_oneoff"] = {"amount": opt.cost, "price_cat": "insumos", "label": opt.label}
        else:
            oneoff.append({"kind": "EXPENSE", "amount": opt.cost, "price_cat": "lazer", "label": f"{opt.label} — {ev.name}"})
    if oneoff:
        fx["oneoff"] = oneoff
    from backend.services import social_service
    hf = social_service.helper_factor(ev)
    co = fx.get("company_oneoff")
    if hf < 1.0 and co and "dvogado" in str(co.get("label", "")) and "ondena" not in str(co.get("label", "")):
        fx["company_oneoff"] = {**co, **{k: round(co[k] * hf, 2) for k in ("amount", "payroll_mult") if k in co}}
    keep = {k: v for k, v in (ev.effects or {}).items() if k in ("loss", "partner_person_id", "claim_mult", "social_ctx", "helper")}
    summary = consequences({**fx, "oneoff": oneoff})
    ev.effects, ev.choice, ev.outcome = {**fx, **keep, "summary": summary}, opt.key, outcome_text
    ev.start_month = min(ev.start_month, month_ref)
    ev.end_month = budget_service.shift_month(month_ref, max(chosen.duration, 1) - 1)
    ev.status = "ACTIVE"
    _activate(db, ev, month_ref)
    db.flush()
    return ev


def _guard_option(db: Session, ev: WorldEvent, option_key: str) -> None:
    """Pré-condições de opções de imprevistos: brigar na justiça contra o despejo exige advogado ATIVO na empresa."""
    if ev.key == "despejo" and option_key == "justica" and ev.company_id:
        from backend.services import company_service
        from backend.services import company_rules
        c = db.get(Company, ev.company_id)
        if not any(e.role == "lawyer" and company_rules.counts_as_filled(e.hours_week) for e in company_service._employees(db, c)):
            raise FinanceError("Para brigar na justiça é preciso ter um advogado ativo na empresa: contrate um antes ou escolha outra opção.")


def decide(db: Session, user_id: int, month: SimMonth, event_id: int, option_key: str) -> WorldEvent:
    budget_service.require_open(month)
    ev = db.scalar(select(WorldEvent).where(WorldEvent.id == event_id, WorldEvent.user_id == user_id).with_for_update())
    if ev is None:
        raise NotFoundError("evento não encontrado")
    if ev.status != "PENDING":
        raise ConflictError("este evento não aguarda decisão")
    if ev.start_month > month.ref_month:
        raise ConflictError("este evento só acontece num mês futuro")
    _guard_option(db, ev, option_key)
    if ev.company_id:                                          # decisão da empresa: toma tempo do dono (com CEO ele decide sozinho, no fechamento)
        from backend.services import company_time
        company_time.spend(db, user_id, db.get(Company, ev.company_id), "decision", f"Empresa: decidir «{ev.name}»")
    _resolve(db, ev, option_key, month.ref_month, get_game(db, user_id).seed)
    sync_month(db, user_id, month)
    return ev


# ------------------------------------------------------------------ itens do orçamento gerados pelos eventos
def sync_month(db: Session, user_id: int, month: SimMonth) -> None:
    if month.status.value != "OPEN" or not is_dynamic(db, user_id):
        return
    ref = month.ref_month
    desired: dict[str, dict] = {}
    salary = item_sync.salary_total(db, user_id, ref)
    for ev in db.scalars(select(WorldEvent).where(WorldEvent.user_id == user_id, WorldEvent.status.in_(("ACTIVE", "ENDED")))):
        for o in ev.effects.get("oneoff", []):
            if o.get("month") == ref.isoformat():
                amt = D(o["amount"])
                if amt > 0:
                    kind = FlowKind(o["kind"])
                    desired[f"econ:{ev.id}:oneoff:{o['i']}"] = {
                        "name": o["label"], "kind": kind, "amount": amt,
                        "cat": CAT_NAME.get(o.get("price_cat"), "Outros") if kind == FlowKind.EXPENSE else "Renda extra"}
        pct = ev.effects.get("income_pct")
        if pct and ev.status == "ACTIVE" and ev.start_month <= ref <= ev.end_month and salary > 0:
            amt = quantize_money(salary * D(str(abs(pct))) / 100)
            up = pct > 0
            desired[f"econ:{ev.id}:income"] = {
                "name": f"{ev.name}: {'ganho' if up else 'perda'} de renda", "kind": FlowKind.INCOME if up else FlowKind.EXPENSE,
                "amount": amt, "cat": "Renda extra" if up else "Outros"}
    item_sync.reconcile(db, user_id, month, desired, PREFIX)


# ------------------------------------------------------------------ indexação das recorrências
def set_indexation(db: Session, user_id: int, item_id: int, mode: str, category: str | None) -> RecurringItem:
    r = db.get(RecurringItem, item_id)
    if r is None or r.user_id != user_id:
        raise NotFoundError("item recorrente não encontrado")
    if mode not in ("NONE", "MONTHLY", "ANNUAL"):
        raise FinanceError("modo de reajuste inválido")
    if mode != "NONE" and category not in E.PRICE_CATEGORIES:
        raise FinanceError("informe uma categoria de preços válida")
    r.indexation, r.index_category = mode, (category if mode != "NONE" else None)
    db.flush()
    return r


def _apply_indexation(db: Session, user_id: int, ref: date) -> None:
    prev_ref = budget_service.shift_month(ref, -1)
    for r in db.scalars(select(RecurringItem).where(
            RecurringItem.user_id == user_id, RecurringItem.active.is_(True), RecurringItem.indexation != "NONE")):
        if r.start_month >= ref or (r.end_month and r.end_month < ref):
            continue
        cat = r.index_category
        now = index_value(db, user_id, ref, cat)
        if r.indexation == "MONTHLY":
            base = index_value(db, user_id, prev_ref, cat)
        else:
            if budget_service.months_between(r.start_month, ref) % 12 != 0:
                continue
            base = index_value(db, user_id, budget_service.shift_month(ref, -12), cat)
        if base <= 0 or now == base:
            continue
        if db.scalar(select(RecurringItemVersion.id).where(
                RecurringItemVersion.item_id == r.id, RecurringItemVersion.effective_from == ref)):
            continue
        cur = budget_service.version_amount(db, r.id, ref)
        if cur is None:
            continue
        new = quantize_money(cur * now / base)
        if new > 0 and new != cur:
            db.add(RecurringItemVersion(item_id=r.id, amount=new, effective_from=ref))
    db.flush()


def _due_follow(db: Session, user_id: int, ref: date, seed: int) -> "E.EventDef | None":
    """Consequência de uma escolha passada que chegou a hora (cadeia de situações). Sorteio determinístico pela `prob` da cadeia; a
    cadeia é marcada como resolvida, caia ela ou não."""
    for ev in db.scalars(select(WorldEvent).where(WorldEvent.user_id == user_id, WorldEvent.choice.is_not(None),
                                                  WorldEvent.start_month >= budget_service.shift_month(ref, -24)).order_by(WorldEvent.id)):
        f = (ev.effects or {}).get("follow")
        if not f or (ev.effects or {}).get("follow_done"):
            continue
        if budget_service.shift_month(ev.start_month, int(f["delay"])) > ref:
            continue
        ev.effects = {**ev.effects, "follow_done": True}
        d = E.MONTHLY_BY_KEY.get(f["key"])
        if d is not None and hash01(seed, "follow", ev.id, f["key"]) < float(f.get("prob", 1.0)):
            return d
    return None


def ensure_monthly_decision(db: Session, user_id: int, month: SimMonth) -> WorldEvent | None:
    """Garante UMA decisão (financeira ou pessoal) para o mês. Alterna o tipo mês a mês e não repete nos últimos 6 meses. Idempotente."""
    g = get_game(db, user_id, create=False)
    if g is None or g.economy_mode != "DYNAMIC" or month.status.value != "OPEN":
        return None
    ref = month.ref_month
    existing = db.scalar(select(WorldEvent).where(WorldEvent.user_id == user_id, WorldEvent.start_month == ref,
                                                  WorldEvent.key.in_(list(E.MONTHLY_BY_KEY))))
    if existing is not None:
        return existing
    from backend.services import jail_service, life_service
    if jail_service.in_jail(life_service.get_profile(db, user_id, create=False)):
        return None                                           # preso(a): não há decisões até cumprir a pena
    follow = _due_follow(db, user_id, ref, g.seed)
    if follow is not None:
        return _make_event(db, user_id, follow, ref, g.seed, _context(db, user_id, ref))
    recent = set(db.scalars(select(WorldEvent.key).where(WorldEvent.user_id == user_id,
                                                         WorldEvent.start_month >= budget_service.shift_month(ref, -6))))
    st = get_state(db, user_id, ref)
    macro = _macro_view(ws_of(st)) if st else {"inflation": 4.5, "interest": 10.5, "unemployment": 8, "growth": 2, "demand": 100, "confidence": 55}
    ctx = _context(db, user_id, ref)
    want = "FINANCIAL" if (ref.year * 12 + ref.month) % 2 == 0 else "PERSONAL"
    for cat in (want, "PERSONAL" if want == "FINANCIAL" else "FINANCIAL"):
        pool = [(d, d.cond(macro, ctx)) for d in E.MONTHLY if d.category == cat and d.key not in recent]
        pool = [(d, w) for d, w in pool if w > 0]
        if not pool:
            continue
        total = sum(w for _, w in pool)
        r, acc = hash01(g.seed, "monthly", ref.isoformat(), user_id) * total, 0.0
        for d, w in pool:
            acc += w
            if r <= acc:
                return _make_event(db, user_id, d, ref, g.seed, ctx)
        return _make_event(db, user_id, pool[-1][0], ref, g.seed, ctx)
    return None


# ------------------------------------------------------------------ avanço mensal
def _event_shocks(events: list[WorldEvent]) -> dict:
    """Efeitos dos eventos de MUNDO viram choques nas equações do motor (não deslocamentos da tela): persistem pela dinâmica."""
    sh: dict = {"price_pp": {}}
    for ev in events:
        if ev.scope != "WORLD":
            continue
        fx = ev.effects
        sh["demand"] = sh.get("demand", 0.0) + 0.25 * fx.get("growth", 0) + 0.05 * fx.get("demand", 0)
        sh["conf"] = sh.get("conf", 0.0) + 0.4 * fx.get("confidence", 0)
        sh["unemp"] = sh.get("unemp", 0.0) + 0.08 * fx.get("unemployment", 0)
        sh["policy"] = sh.get("policy", 0.0) + 0.25 * fx.get("interest", 0)
        sh["supply"] = sh.get("supply", 0.0) + 0.5 * fx.get("inflation", 0)
        sh["assets_all"] = sh.get("assets_all", 0.0) + fx.get("assets_all_pct", 0)
        for c, v in fx.get("prices", {}).items():
            sh["price_pp"][c] = sh["price_pp"].get(c, 0.0) + v
    return sh


def _macro_view(ws) -> dict:
    m = ws.macro
    return {"inflation": m["inflation"], "interest": m["policy"], "unemployment": m["unemployment"], "growth": m["growth"],
            "demand": m["demand"], "confidence": m["consumer_conf"]}


def advance_to_month(db: Session, user_id: int, new_month: SimMonth) -> None:
    g = get_game(db, user_id, create=False)
    if g is None or g.economy_mode != "DYNAMIC":
        return
    ref = new_month.ref_month
    if db.scalar(select(EconomyState.id).where(EconomyState.user_id == user_id, EconomyState.ref_month == ref)):
        sync_month(db, user_id, new_month)               # reprocessamento: nada de novo, só garante os itens
        return
    prev = db.scalar(select(EconomyState).where(
        EconomyState.user_id == user_id, EconomyState.ref_month < ref).order_by(EconomyState.ref_month.desc()).limit(1))
    seed, params = g.seed, sim_params(db, user_id)
    # 1) fim de eventos e decisão automática dos pendentes
    for ev in db.scalars(select(WorldEvent).where(WorldEvent.user_id == user_id, WorldEvent.status != "ENDED")):
        if ev.status == "PENDING" and ev.start_month < ref:
            default = next(o for o in E.CATALOG_BY_KEY[ev.key].options if o.default)
            _resolve(db, ev, default.key, ref, seed)
        if ev.status == "ACTIVE" and ev.end_month < ref:
            ev.status = "ENDED"
    db.flush()
    ws = ws_of(prev) if prev else engine_world.initial_world()
    # 2) novos eventos aleatórios (probabilidade condicionada ao estado econômico atual)
    _spawn(db, user_id, ref, seed, _macro_view(ws), params.event_frequency)
    ensure_monthly_decision(db, user_id, new_month)                      # a decisão do mês (aparece antes do resumo do fechamento)
    from backend.services import social_service
    social_service.monthly(db, user_id, ref)                             # pedidos de amizade/namoro/casamento e oportunidades dos contatos
    shocks = _event_shocks(active_events(db, user_id, ref))
    # 3) motor: crises, regimes, macro, inflação por categoria, câmbio, crédito e fatores de mercado
    ws2, info = engine_world.step(ws, seed, f"{ref.year:04d}-{ref.month:02d}", params, shocks)
    st = _persist_state(db, user_id, ref, ws2, info)
    _persist_crises(db, user_id, ws2, ref)
    # 4) preços dos ativos já em uso e relógio da requisição
    from backend.core.clock import get_clock
    from backend.services import sim_market
    sim_market.roll_forward(db, user_id, st, seed)
    clock = get_clock()
    if clock is not None and clock.kind == "SIMULATED" and getattr(clock, "world", None) is not None:
        clock.world.advance(ref, D(str(round(ws2.macro["fx"], 4))))
    # 5) recorrências indexadas e itens do orçamento gerados por eventos
    _apply_indexation(db, user_id, ref)
    sync_month(db, user_id, new_month)
