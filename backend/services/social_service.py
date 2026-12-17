"""Vida social: carisma, pedidos (amizade, namoro, casamento), fim de amizade, contatos que oferecem oportunidades e ajuda de amigos.

Carisma (0..100, começa em 30) cresce com a convivência (conversar e sair), cursos de comunicação e trabalhos com gente. Com mais carisma:
mais gente quer ser sua amiga, é mais fácil se relacionar, e rendem mais campanhas políticas, trabalhos artísticos, canais de vídeo e a sua
imagem na propaganda das empresas (multiplicador de 0,8 a 1,2: `charisma_factor`)."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import LifeProfile, Person, Relationship, WorldEvent
from backend.services import budget_service
from backend.services import economy_events as E
from backend.services import life_rules as R
from backend.services.finance_ledger import ConflictError, FinanceError, NotFoundError

CHARISMA_BASE = 30
XP_PER_POINT = 20
CONTACT_STAGES = ("FRIEND", "DATING", "COHABITING", "MARRIED")
STAGE_OF = {"pedido_amizade": "FRIEND", "pedido_namoro": "DATING", "pedido_casamento": "MARRIED"}
OPPORTUNITIES = (("um trabalho extra", "freela"), ("uma sociedade", "sociedade"), ("um negócio que promete", "negócio"))


# ------------------------------------------------------------------ carisma
def charisma_factor(p: LifeProfile | None) -> float:
    """Multiplicador de carisma: 1,00 no carisma inicial (30), cerca de 0,9 sem nenhum e 1,25 no máximo."""
    c = getattr(p, "charisma", None)
    return 1.0 + 0.0035 * ((CHARISMA_BASE if c is None else c) - CHARISMA_BASE)


def add_xp(p: LifeProfile, xp: int) -> None:
    if xp > 0:
        p.charisma_xp += xp
        p.charisma = min(100, CHARISMA_BASE + p.charisma_xp // XP_PER_POINT)


def factor_of(db: Session, user_id: int) -> float:
    return charisma_factor(db.scalar(select(LifeProfile).where(LifeProfile.user_id == user_id)))


def _human_world(per: Person) -> int | None:
    return (per.preferences or {}).get("human_world")


def contacts(db: Session, user_id: int) -> list[tuple[Person, Relationship]]:
    rows = db.execute(select(Person, Relationship).join(Relationship, Relationship.person_id == Person.id)
                      .where(Person.user_id == user_id, Person.alive.is_(True), Relationship.stage.in_(CONTACT_STAGES))).all()
    return [(p, r) for p, r in rows]


# ------------------------------------------------------------------ eventos sociais (decisões)
def _spawn(db: Session, user_id: int, key: str, start: date, per: Person, desc: str, ctx: dict | None = None) -> WorldEvent | None:
    d = E.CATALOG_BY_KEY[key]
    if db.scalar(select(WorldEvent.id).where(WorldEvent.user_id == user_id, WorldEvent.key == key, WorldEvent.start_month == start)):
        return None
    ev = WorldEvent(user_id=user_id, key=key, name=f"{d.name} — {per.name.split()[0]}"[:80], description=desc[:400], category=d.category, scope=d.scope,
                    positive=d.positive, intensity=d.intensity, start_month=start, end_month=start, status="PENDING",
                    effects={"social_ctx": {"person_id": per.id, **(ctx or {})}},
                    options=[{"key": o.key, "label": o.label, "hint": o.hint, "cost": o.cost} for o in d.options])
    db.add(ev)
    db.flush()
    return ev


def monthly(db: Session, user_id: int, ref: date) -> None:
    """Chamado ao abrir cada mês: amizades que esfriam, pedidos de gente nova ou dos seus contatos e oportunidades da sua rede."""
    from backend.services import life_service as ls
    p = db.scalar(select(LifeProfile).where(LifeProfile.user_id == user_id))
    if p is None:
        return
    cf = charisma_factor(p)
    for per, rel in contacts(db, user_id):                       # amigo que esfriou pode encerrar a amizade (jogadores usam o botão próprio)
        if rel.stage == "FRIEND" and rel.affinity < 30 and not _human_world(per) and R.hash01("friend-ends", user_id, rel.id, ref.isoformat()) < 0.15:
            rel.stage, rel.ended_month, rel.stage_since = "ENDED", ref, ref
            ls.log(db, user_id, ref, "FRIEND_ENDED", f"{per.name} encerrou a amizade com você: vocês se afastaram", person_id=per.id)
    _quarrel(db, user_id, ref)
    n = len(contacts(db, user_id))
    h = R.hash01("social-month", user_id, ref.isoformat())
    p_request = min(0.45, 0.04 + p.social / 1500 + (cf - 1.0) * 0.6)
    p_opp = min(0.35, 0.04 * (n ** 0.5) * cf) if n else 0.0
    if h < p_request:
        _spawn_request(db, p, user_id, ref, cf)
    elif h < p_request + p_opp:
        _spawn_opportunity(db, user_id, ref)


def _quarrel(db: Session, user_id: int, ref: date) -> None:
    """Encrenca com familiares e amigos: discussões, ciúmes e mal-entendidos esfriam a relação e pesam no humor."""
    import random
    from backend.services import life_service as ls
    pool = [(per, rel) for per, rel in contacts(db, user_id) if not _human_world(per) and rel.stage in ("FAMILY", "FRIEND", "DATING", "COHABITING", "MARRIED")]
    if not pool or random.random() > 0.14:
        return
    per, rel = random.choice(pool)
    motive = random.choice(["uma discussão por dinheiro", "ciúmes de um(a) amigo(a)", "um mal-entendido numa mensagem", "uma promessa que você não cumpriu",
                            "uma opinião política", "uma fofoca que chegou até a pessoa", "o tempo que vocês não passam juntos"])
    d = random.randint(6, 16)
    rel.affinity = max(0, rel.affinity - d)
    rel.trust = max(0, rel.trust - d // 2)
    p = db.scalar(select(LifeProfile).where(LifeProfile.user_id == user_id))
    if p is not None:
        ls._hit_mood(p, -2, -2)
    ls.log(db, user_id, ref, "QUARREL", f"⚡ Encrenca com {per.name}: {motive}. A afinidade caiu {d} pontos. Converse ou passe um tempo juntos para reparar.", person_id=per.id)


def _spawn_request(db: Session, p: LifeProfile, user_id: int, ref: date, cf: float) -> None:
    from backend.services import life_service as ls
    pool = [(per, rel) for per, rel in contacts(db, user_id) if not _human_world(per)]
    partner = ls.active_partner(db, user_id)
    pick = R.hash01("social-kind", user_id, ref.isoformat())
    marry = [(per, rel) for per, rel in pool if rel.stage in ("DATING", "COHABITING") and rel.affinity >= 70 and rel.trust >= 60]
    date_ = [] if partner else [(per, rel) for per, rel in pool if rel.stage == "FRIEND" and rel.affinity >= 55 and rel.trust >= 40]
    if marry and pick < 0.45:
        per, _ = marry[int(R.hash01("social-who", user_id, ref.isoformat()) * len(marry))]
        _spawn(db, user_id, "pedido_casamento", ref, per, f"{per.name} quer se casar com você.")
    elif date_ and pick < 0.8:
        per, _ = date_[int(R.hash01("social-who", user_id, ref.isoformat()) * len(date_))]
        _spawn(db, user_id, "pedido_namoro", ref, per, f"{per.name} gosta de você e pediu você em namoro.")
    else:                                                          # gente nova que se interessou: quanto mais carisma, mais gente
        per = ls.meet_person(db, p, ref, where="e a pessoa gostou de você", interest=None)
        _spawn(db, user_id, "pedido_amizade", ref, per, f"{per.name} ({per.occupation.lower()}, {per.age} anos) gostou de você e quer ser seu(sua) amigo(a).")


def _spawn_opportunity(db: Session, user_id: int, ref: date) -> None:
    pool = contacts(db, user_id)
    if not pool:
        return
    per, _rel = pool[int(R.hash01("opp-who", user_id, ref.isoformat()) * len(pool))]
    text, _kind = OPPORTUNITIES[int(R.hash01("opp-kind", user_id, ref.isoformat()) * len(OPPORTUNITIES))]
    _spawn(db, user_id, "oportunidade_contato", ref, per, f"{per.name} ({per.occupation.lower()}) lembrou de você e ofereceu {text}. Quanto mais contatos, mais ofertas.")


def apply(db: Session, ev: WorldEvent, soc: dict, ctx: dict, ref: date) -> None:
    """Efeito `social` de uma decisão: aceitar/recusar pedido, ou reforçar o contato numa oportunidade."""
    from backend.services import life_service as ls
    per = db.get(Person, ctx.get("person_id")) if ctx.get("person_id") else None
    rel = db.scalar(select(Relationship).where(Relationship.person_id == per.id, Relationship.user_id == ev.user_id)) if per else None
    if per is None or rel is None or rel.stage == "ENDED":
        return
    do = soc.get("do")
    if do == "boost":
        rel.affinity = min(100, rel.affinity + 4)
        return
    target = STAGE_OF.get(ev.key)
    if target is None:
        return
    if do == "accept":
        if target == "MARRIED" and rel.stage not in ("DATING", "COHABITING"):
            return
        if target == "DATING" and rel.stage not in ("FRIEND", "ACQUAINTANCE"):
            return
        rel.stage, rel.stage_since = target, ref
        rel.affinity, rel.trust = min(100, rel.affinity + 8), min(100, rel.trust + 5)
        ls.log(db, ev.user_id, ref, target, {"FRIEND": f"{per.name} agora é seu amigo(a)", "DATING": f"Você começou a namorar {per.name}",
                                              "MARRIED": f"Você se casou com {per.name}"}[target], person_id=per.id)
        _mirror(db, ev.user_id, per, target, ref, accepted=True)
    else:
        if rel.stage == "ACQUAINTANCE":
            rel.stage, rel.ended_month = "ENDED", ref
        else:
            rel.affinity = max(0, rel.affinity - (15 if target == "MARRIED" else 10))
        ls.log(db, ev.user_id, ref, "REFUSED", f"Você recusou o pedido de {per.name}", person_id=per.id)
        _mirror(db, ev.user_id, per, target, ref, accepted=False)


def _mirror(db: Session, world: int, per: Person, target: str, ref: date, *, accepted: bool) -> None:
    """Pessoa que é outro JOGADOR: a resposta chega na vida dele (mesma relação, com o mesmo estágio, ou a recusa)."""
    from backend.services import life_service as ls
    other = _human_world(per)
    if not other:
        return
    mine = next((x for x in db.scalars(select(Person).where(Person.user_id == other)) if _human_world(x) == world), None)
    r = db.scalar(select(Relationship).where(Relationship.person_id == mine.id)) if mine else None
    if r is None:
        return
    if accepted:
        r.stage, r.stage_since = target, ref
        r.affinity, r.trust = min(100, r.affinity + 8), min(100, r.trust + 5)
        ls.log(db, other, ref, target, f"{mine.name} aceitou o seu pedido ({ {'FRIEND': 'amizade', 'DATING': 'namoro', 'MARRIED': 'casamento'}[target] })", person_id=mine.id)
    else:
        r.affinity = max(0, r.affinity - 10)
        ls.log(db, other, ref, "REFUSED", f"{mine.name} recusou o seu pedido", person_id=mine.id)


# ------------------------------------------------------------------ jogadores pedindo uns aos outros
def propose(db: Session, user_id: int, month, person_id: int, kind: str) -> WorldEvent:
    """Pede amizade, namoro ou casamento a outro JOGADOR (uma pessoa do tipo jogador na sua vida). A decisão chega para ele no mês em que
    VOCÊ está: se ele estiver atrasado no tempo, só a vê quando chegar lá."""
    budget_service.require_open(month)
    key = {"FRIEND": "pedido_amizade", "DATING": "pedido_namoro", "MARRIED": "pedido_casamento"}.get(kind)
    if key is None:
        raise FinanceError("escolha amizade, namoro ou casamento")
    per = db.get(Person, person_id)
    rel = db.scalar(select(Relationship).where(Relationship.person_id == person_id, Relationship.user_id == user_id)) if per else None
    other = _human_world(per) if per else None
    if per is None or rel is None or per.user_id != user_id or not other:
        raise NotFoundError("jogador não encontrado")
    if kind == "FRIEND" and rel.stage not in ("ENDED", "ACQUAINTANCE"):
        raise ConflictError("vocês já são amigos")
    if kind == "DATING" and rel.stage != "FRIEND":
        raise ConflictError("só dá para pedir em namoro quem é seu amigo")
    if kind == "MARRIED" and rel.stage not in ("DATING", "COHABITING"):
        raise ConflictError("só dá para pedir em casamento quem é seu namorado(a)")
    theirs = next((x for x in db.scalars(select(Person).where(Person.user_id == other)) if _human_world(x) == user_id), None)
    if theirs is None:
        raise NotFoundError("jogador não encontrado")
    ev = _spawn(db, other, key, month.ref_month, theirs, f"{theirs.name} fez um pedido para você (ele(a) está em {month.ref_month:%m/%Y}).",
                {"from_world": user_id})
    if ev is None:
        raise ConflictError("você já fez esse pedido neste mês")
    return ev


# ------------------------------------------------------------------ terminar amizade (a ação "end" da vida pessoal usa mirror_end)
def mirror_end(db: Session, world: int, per: Person, ref: date) -> None:
    """Quem encerra a relação com um JOGADOR: do lado dele a relação também acaba (e fica registrado)."""
    from backend.services import life_service as ls
    other = _human_world(per)
    if not other:
        return
    mine = next((x for x in db.scalars(select(Person).where(Person.user_id == other)) if _human_world(x) == world), None)
    r = db.scalar(select(Relationship).where(Relationship.person_id == mine.id)) if mine else None
    if r is not None and r.stage not in ("FAMILY", "ENDED"):
        r.stage, r.ended_month, r.stage_since = "ENDED", ref, ref
        ls.log(db, other, ref, "FRIEND_ENDED", f"{mine.name} encerrou a relação com você", person_id=mine.id)


# ------------------------------------------------------------------ pedir ajuda a amigos
HELP_SKILLS = {"processo_trabalhista": "advog", "justica": "advog", "calote_socio": "advog"}


def ask_friend_help(db: Session, user_id: int, month, event_id: int, person_id: int) -> dict:
    """Pede ajuda a um amigo numa decisão (ex.: amigo advogado num processo). A resposta depende da relação: pode recusar, ajudar cobrando
    metade ou ajudar de graça. Só vale uma vez por decisão."""
    budget_service.require_open(month)
    ev = db.scalar(select(WorldEvent).where(WorldEvent.id == event_id, WorldEvent.user_id == user_id).with_for_update())
    if ev is None or ev.status != "PENDING":
        raise NotFoundError("decisão não encontrada")
    skill = HELP_SKILLS.get(ev.key)
    if skill is None:
        raise ConflictError("esta decisão não aceita ajuda de amigos")
    if (ev.effects or {}).get("helper"):
        raise ConflictError("você já pediu ajuda nesta decisão")
    per = db.get(Person, person_id)
    rel = db.scalar(select(Relationship).where(Relationship.person_id == person_id, Relationship.user_id == user_id)) if per else None
    if per is None or rel is None or per.user_id != user_id or rel.stage not in CONTACT_STAGES + ("FAMILY",):
        raise NotFoundError("amigo não encontrado")
    if skill not in per.occupation.lower():
        return {"helped": False, "message": f"{per.name.split()[0]} não entende do assunto ({per.occupation.lower()})."}
    r = R.hash01("ask-help", user_id, ev.id, person_id)
    willing = rel.affinity / 100 * 0.9 + 0.1 * charisma_factor(db.scalar(select(LifeProfile).where(LifeProfile.user_id == user_id)))
    n = per.name.split()[0]
    if r > willing:
        rel.affinity = max(0, rel.affinity - 2)
        out = {"helped": False, "message": f"{n} não pôde ajudar agora."}
    else:
        free = rel.affinity >= 75 or rel.stage in ("FAMILY", "DATING", "COHABITING", "MARRIED")
        ev.effects = {**(ev.effects or {}), "helper": {"person_id": per.id, "name": per.name, "free": free}}
        rel.affinity = min(100, rel.affinity + 3)
        out = {"helped": True, "free": free, "message": f"{n} vai te ajudar{' sem cobrar nada' if free else ', cobrando metade do advogado'}."}
    db.flush()
    return out


def helper_factor(ev: WorldEvent) -> float:
    """Quanto do custo do advogado sobra: 0 (amigo ajuda de graça), 0,5 (cobra metade) ou 1 (sem ajuda)."""
    h = (ev.effects or {}).get("helper")
    return 1.0 if not h else (0.0 if h.get("free") else 0.5)
