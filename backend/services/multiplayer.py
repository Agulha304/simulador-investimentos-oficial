"""Multiplayer: amigos entre contas, convites (busca por nome ou link), partidas multiplayer, concorrência entre empresas dos
jogadores, bolsa entre jogadores e compra de bens anunciados.

Cada jogador continua com o SEU mundo (usuário-sombra). A partida multiplayer só LIGA mundos: quem entra vira uma pessoa
(`Person` com `preferences.human_account_id`) na vida dos outros, e os mercados (ações e bens) enxergam os outros mundos."""
import secrets
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.core.money import quantize_money
from backend.models import (
    Company, CompanyListing, CompanyStatus, FlowKind, Friendship, FriendLink, Game, GameProfile, Good, GoodCost, GoodEvent, GoodEventType,
    GoodOffer, GoodStatus, GoodValue, LifeProfile, Match, MatchMember, Person, RealEstateDetails, Relationship, ShareHolding, SimMonth, User,
    ValueSource, VehicleDetails,
)
from backend.services import budget_service as bs
from backend.services import finance_ledger as fl
from backend.services import life_rules as R
from backend.services.finance_ledger import ConflictError, FinanceError, NotFoundError

D = Decimal
RELATIONS = ("NONE", "MOTHER", "FATHER", "BROTHER", "SISTER")
RELATION_LABEL = {"MOTHER": "mãe", "FATHER": "pai", "BROTHER": "irmão", "SISTER": "irmã"}
MAX_MEMBERS = 8
SHARE_FEE = D("0.005")


def display_name(u: User) -> str:
    return (u.ranking_nickname or u.name or "Jogador")[:60]


# ------------------------------------------------------------------ amigos (contas)
def _pair(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def _friendship(db: Session, a: int, b: int) -> Friendship | None:
    x, y = _pair(a, b)
    return db.scalar(select(Friendship).where(Friendship.account_a_id == x, Friendship.account_b_id == y))


def are_friends(db: Session, a: int, b: int) -> bool:
    f = _friendship(db, a, b)
    return f is not None and f.status == "ACCEPTED"


def is_online(u: User) -> bool:
    from datetime import UTC, datetime
    from backend.dependencies import ONLINE_WINDOW
    return u.last_seen_at is not None and datetime.now(UTC) - u.last_seen_at <= ONLINE_WINDOW


def search_accounts(db: Session, me: int, q: str) -> list[dict]:
    q = (q or "").strip()
    if len(q) < 2:
        return []
    like = f"%{q.lower()}%"
    rows = db.scalars(select(User).where(User.is_game_world.is_(False), User.id != me,
                                         or_(func.lower(User.ranking_nickname).like(like), func.lower(User.name).like(like)))
                      .order_by(User.name).limit(10)).all()
    out = []
    for u in rows:
        f = _friendship(db, me, u.id)
        out.append({"id": u.id, "name": display_name(u),
                    "relation": "FRIEND" if f and f.status == "ACCEPTED" else ("PENDING" if f else None)})
    return out


def request_friend(db: Session, me: int, other_id: int) -> Friendship:
    other = db.get(User, other_id)
    if other is None or other.is_game_world or other.id == me:
        raise NotFoundError("jogador não encontrado")
    f = _friendship(db, me, other_id)
    if f:
        if f.status == "PENDING" and f.requested_by != me:      # o outro já tinha pedido: aceitar
            f.status = "ACCEPTED"
            return f
        raise ConflictError("vocês já são amigos" if f.status == "ACCEPTED" else "pedido de amizade já enviado")
    a, b = _pair(me, other_id)
    f = Friendship(account_a_id=a, account_b_id=b, requested_by=me, status="PENDING")
    db.add(f)
    db.flush()
    return f


def respond_friend(db: Session, me: int, friendship_id: int, accept: bool) -> None:
    f = db.get(Friendship, friendship_id)
    if f is None or me not in (f.account_a_id, f.account_b_id) or f.status != "PENDING" or f.requested_by == me:
        raise NotFoundError("pedido não encontrado")
    if accept:
        f.status = "ACCEPTED"
    else:
        db.delete(f)
    db.flush()


def remove_friend(db: Session, me: int, other_id: int) -> None:
    f = _friendship(db, me, other_id)
    if f is None:
        raise NotFoundError("amizade não encontrada")
    db.delete(f)
    for a, b in ((me, other_id), (other_id, me)):          # dentro das partidas, a amizade com esse jogador também acaba
        for per in db.scalars(select(Person).where(Person.user_id.in_(select(Game.world_user_id).where(Game.account_id == a)))):
            if (per.preferences or {}).get("human_account_id") == b:
                r = db.scalar(select(Relationship).where(Relationship.person_id == per.id))
                if r is not None and r.stage not in ("FAMILY", "ENDED"):
                    r.stage, r.ended_month = "ENDED", _open_month(db, per.user_id)
    db.flush()


def friends_view(db: Session, me: int) -> dict:
    rows = db.scalars(select(Friendship).where(or_(Friendship.account_a_id == me, Friendship.account_b_id == me))).all()
    friends, incoming, outgoing = [], [], []
    for f in rows:
        other_id = f.account_b_id if f.account_a_id == me else f.account_a_id
        u = db.get(User, other_id)
        item = {"friendship_id": f.id, "id": other_id, "name": display_name(u)}
        if f.status == "ACCEPTED":
            item["online"] = is_online(u)                  # só amigos mostram presença
            friends.append(item)
        elif f.requested_by == me:
            outgoing.append(item)
        else:
            incoming.append(item)
    link = db.scalar(select(FriendLink).where(FriendLink.account_id == me).order_by(FriendLink.id.desc()).limit(1))
    return {"friends": friends, "incoming": incoming, "outgoing": outgoing, "link_token": link.token if link else None}


def create_link(db: Session, me: int) -> str:
    link = db.scalar(select(FriendLink).where(FriendLink.account_id == me).order_by(FriendLink.id.desc()).limit(1))
    if link is None:
        link = FriendLink(account_id=me, token=secrets.token_urlsafe(18))
        db.add(link)
        db.flush()
    return link.token


def open_link(db: Session, me: int, token: str) -> dict:
    """Abrir o link de alguém já vira amigo dessa pessoa (sem precisar de aceite)."""
    link = db.scalar(select(FriendLink).where(FriendLink.token == token))
    if link is None:
        raise NotFoundError("link de convite inválido")
    if link.account_id == me:
        raise FinanceError("esse é o seu próprio link")
    owner = db.get(User, link.account_id)
    f = _friendship(db, me, link.account_id)
    if f is None:
        a, b = _pair(me, link.account_id)
        db.add(Friendship(account_a_id=a, account_b_id=b, requested_by=link.account_id, status="ACCEPTED"))
    elif f.status != "ACCEPTED":
        f.status = "ACCEPTED"
    db.flush()
    return {"id": owner.id, "name": display_name(owner)}


# ------------------------------------------------------------------ partidas multiplayer
def _life_game(db: Session, account_id: int, game_id: int) -> Game:
    g = db.get(Game, game_id)
    if g is None or g.account_id != account_id or g.status != "ACTIVE":
        raise NotFoundError("partida não encontrada")
    if g.kind != "LIFE":
        raise FinanceError("o multiplayer usa partidas de vida completa")
    prof = db.scalar(select(GameProfile).where(GameProfile.user_id == g.world_user_id))
    if prof is None or not prof.started_month:
        raise FinanceError("comece a partida (escolha o cenário) antes de jogar com amigos")
    return g


def game_in_match(db: Session, game_id: int) -> bool:
    return _game_in_match(db, game_id)


def _game_in_match(db: Session, game_id: int) -> bool:
    return db.scalar(select(MatchMember.id).where(MatchMember.game_id == game_id, MatchMember.status == "JOINED")) is not None


RANK_MODES = ("FREE", "RANKED")
TIME_MODES = ("INDEPENDENT", "SYNC")


def _game_mode(db: Session, g: Game) -> str | None:
    return db.scalar(select(GameProfile.mode).where(GameProfile.user_id == g.world_user_id))


def create_match(db: Session, host: User, name: str, game_id: int, rank_mode: str = "FREE", time_mode: str = "INDEPENDENT",
                 commander_id: int | None = None) -> Match:
    name = (name or "").strip()[:60]
    if not name:
        raise FinanceError("dê um nome à partida multiplayer")
    if rank_mode not in RANK_MODES or time_mode not in TIME_MODES:
        raise FinanceError("modo de partida inválido")
    g = _life_game(db, host.id, game_id)
    if _game_in_match(db, g.id):
        raise ConflictError("esta partida já está em um multiplayer")
    if rank_mode == "RANKED" and _game_mode(db, g) != "RANKED":
        raise FinanceError("multiplayer ranqueado exige que todos comecem no modo ranqueado (largada igual)")
    if commander_id is not None and commander_id != host.id and not are_friends(db, host.id, commander_id):
        raise FinanceError("quem comanda o tempo precisa ser você ou um amigo seu")
    m = Match(host_account_id=host.id, name=name, rank_mode=rank_mode, time_mode=time_mode,
              commander_account_id=(commander_id or host.id) if time_mode == "SYNC" else None)
    db.add(m)
    db.flush()
    db.add(MatchMember(match_id=m.id, account_id=host.id, game_id=g.id, status="JOINED"))
    db.flush()
    return m


def _joined(db: Session, match_id: int) -> list[MatchMember]:
    return list(db.scalars(select(MatchMember).where(MatchMember.match_id == match_id, MatchMember.status == "JOINED").order_by(MatchMember.id)))


def get_match(db: Session, account_id: int, match_id: int) -> Match:
    m = db.get(Match, match_id)
    mem = db.scalar(select(MatchMember).where(MatchMember.match_id == match_id, MatchMember.account_id == account_id))
    if m is None or mem is None or m.status != "ACTIVE":
        raise NotFoundError("partida multiplayer não encontrada")
    return m


def invite(db: Session, host: User, match_id: int, friend_id: int, relation: str) -> MatchMember:
    m = get_match(db, host.id, match_id)
    if m.host_account_id != host.id:
        raise ConflictError("só o anfitrião convida")
    if relation not in RELATIONS:
        raise FinanceError("parentesco inválido")
    if not are_friends(db, host.id, friend_id):
        raise ConflictError("convide apenas amigos: adicione a pessoa primeiro")
    if len(db.scalars(select(MatchMember.id).where(MatchMember.match_id == m.id, MatchMember.status != "DECLINED")).all()) >= MAX_MEMBERS:
        raise ConflictError("a partida está cheia")
    mem = db.scalar(select(MatchMember).where(MatchMember.match_id == m.id, MatchMember.account_id == friend_id))
    if mem and mem.status in ("INVITED", "JOINED"):
        raise ConflictError("essa pessoa já foi convidada")
    if mem is None:
        mem = MatchMember(match_id=m.id, account_id=friend_id)
        db.add(mem)
    mem.status, mem.relation, mem.game_id = "INVITED", relation, None
    db.flush()
    return mem


def _open_month(db: Session, user_id: int) -> date:
    ref = db.scalar(select(SimMonth.ref_month).where(SimMonth.user_id == user_id, SimMonth.status == "OPEN"))
    return ref or date.today().replace(day=1)


def _human_person(db: Session, owner_world: int, other_world: int, other: User, *, role: str | None, stage: str, month: date) -> Person:
    """A pessoa-jogador dentro do mundo `owner_world`: aparece como amigo (ou parente) na vida de quem joga."""
    for per in db.scalars(select(Person).where(Person.user_id == owner_world)):
        if (per.preferences or {}).get("human_world") == other_world:
            return per
    prof = db.scalar(select(LifeProfile).where(LifeProfile.user_id == other_world))
    age = prof.age_years if prof else 25
    per = None
    if role:                                               # parente: assume o lugar do familiar do sorteio (se existir)
        per = db.scalar(select(Person).where(Person.user_id == owner_world, Person.role == role, Person.alive.is_(True)).order_by(Person.id))
    pref = {"human_world": other_world, "human_account_id": other.id}
    if per is not None:
        per.name = display_name(other)[:60]
        per.preferences = {**(per.preferences or {}), **pref}
        return per
    per = Person(user_id=owner_world, name=display_name(other)[:60], age=age, gender="F" if role in ("MOTHER", "SISTER") else "M", role=role,
                 personality=R.PERSONALITIES[other.id % len(R.PERSONALITIES)], interests=[], occupation="Jogador", income=D(0), assets=D(0),
                 debts=D(0), sociability=70, wants_children=50, preferences=pref, met_month=month)
    db.add(per)
    db.flush()
    db.add(Relationship(user_id=owner_world, person_id=per.id, stage=stage, affinity=70, trust=65, since_month=month, stage_since=month))
    db.flush()
    return per


def _link_worlds(db: Session, host_g: Game, host: User, new_g: Game, guest: User, relation: str) -> None:
    hw, gw = host_g.world_user_id, new_g.world_user_id
    hm, gm = _open_month(db, hw), _open_month(db, gw)
    mirror = {"BROTHER": "BROTHER", "SISTER": "SISTER"}.get(relation)          # irmãos são irmãos dos dois lados
    _human_person(db, hw, gw, guest, role=relation if relation != "NONE" else None, stage="FAMILY" if relation != "NONE" else "FRIEND", month=hm)
    _human_person(db, gw, hw, host, role=mirror, stage="FAMILY" if mirror else "FRIEND", month=gm)


def link_peers(db: Session, match: Match, new_member: MatchMember) -> None:
    """Liga o novo membro a todos os que já estão na partida (o parentesco escolhido vale só com o anfitrião)."""
    new_g = db.get(Game, new_member.game_id)
    guest = db.get(User, new_member.account_id)
    for other in _joined(db, match.id):
        if other.id == new_member.id:
            continue
        og = db.get(Game, other.game_id)
        ou = db.get(User, other.account_id)
        rel = new_member.relation if other.account_id == match.host_account_id else "NONE"
        _link_worlds(db, og, ou, new_g, guest, rel)


def respond_invite(db: Session, me: User, match_id: int, accept: bool, game_id: int | None) -> MatchMember:
    mem = db.scalar(select(MatchMember).where(MatchMember.match_id == match_id, MatchMember.account_id == me.id, MatchMember.status == "INVITED"))
    if mem is None:
        raise NotFoundError("convite não encontrado")
    m = db.get(Match, match_id)
    if not accept:
        mem.status = "DECLINED"
        db.flush()
        return mem
    if game_id is None:
        raise FinanceError("escolha a partida de vida com que você vai jogar")
    g = _life_game(db, me.id, game_id)
    if _game_in_match(db, g.id):
        raise ConflictError("esta partida já está em um multiplayer")
    if g.created_at < mem.created_at or db.scalar(select(SimMonth.id).where(SimMonth.user_id == g.world_user_id, SimMonth.status == "CLOSED").limit(1)):
        raise ConflictError("quem é convidado começa uma partida nova, do zero: não dá para usar uma partida que você já tem")
    if m.rank_mode == "RANKED" and _game_mode(db, g) != "RANKED":
        raise FinanceError("esta partida multiplayer é ranqueada: comece no modo ranqueado")
    mem.status, mem.game_id = "JOINED", g.id
    db.flush()
    link_peers(db, m, mem)
    return mem


def leave_match(db: Session, me: int, match_id: int) -> None:
    mem = db.scalar(select(MatchMember).where(MatchMember.match_id == match_id, MatchMember.account_id == me, MatchMember.status == "JOINED"))
    if mem is None:
        raise NotFoundError("você não está nessa partida")
    for off in db.scalars(select(GoodOffer).where(GoodOffer.match_id == match_id, GoodOffer.status == "OPEN",
                                                    GoodOffer.seller_user_id == db.get(Game, mem.game_id).world_user_id)):
        off.status = "CANCELED"
    mem.status = "DECLINED"
    db.flush()


def my_matches(db: Session, me: int) -> list[dict]:
    out = []
    for mem in db.scalars(select(MatchMember).where(MatchMember.account_id == me, MatchMember.status.in_(("INVITED", "JOINED"))).order_by(MatchMember.id.desc())):
        m = db.get(Match, mem.match_id)
        if m.status != "ACTIVE":
            continue
        members = []
        for x in db.scalars(select(MatchMember).where(MatchMember.match_id == m.id, MatchMember.status.in_(("INVITED", "JOINED"))).order_by(MatchMember.id)):
            u = db.get(User, x.account_id)
            g = db.get(Game, x.game_id) if x.game_id else None
            members.append({"account_id": x.account_id, "name": display_name(u), "status": x.status, "relation": x.relation,
                            "game_name": g.name if g else None, "host": x.account_id == m.host_account_id,
                            "month": (_open_month_of(db, g.world_user_id).isoformat() if g and _open_month_of(db, g.world_user_id) else None),
                            "commander": m.time_mode == "SYNC" and x.account_id == (m.commander_account_id or m.host_account_id)})
        out.append({"id": m.id, "name": m.name, "my_status": mem.status, "my_game_id": mem.game_id, "i_am_host": m.host_account_id == me,
                    "host": display_name(db.get(User, m.host_account_id)), "relation": mem.relation, "members": members,
                    "rank_mode": m.rank_mode, "time_mode": m.time_mode})
    return out


# ------------------------------------------------------------------ mundos vizinhos
def peer_worlds(db: Session, world_user_id: int) -> list[tuple[Match, MatchMember]]:
    """Outros mundos que dividem partida multiplayer com `world_user_id`: [(partida, membro)]."""
    g = db.scalar(select(Game).where(Game.world_user_id == world_user_id))
    if g is None:
        return []
    mine = db.scalars(select(MatchMember).where(MatchMember.game_id == g.id, MatchMember.status == "JOINED")).all()
    out = []
    for mm in mine:
        m = db.get(Match, mm.match_id)
        if m.status != "ACTIVE":
            continue
        for o in _joined(db, m.id):
            if o.game_id != g.id:
                out.append((m, o))
    return out


def player_row(db: Session, me_world: int, match: Match, mem: MatchMember) -> dict:
    """Outro jogador da partida, como pessoa na SUA vida (para pedir namoro/casamento ou encerrar a amizade)."""
    w = _world_of(db, mem)
    per = next((x for x in db.scalars(select(Person).where(Person.user_id == me_world)) if (x.preferences or {}).get("human_world") == w), None)
    rel = db.scalar(select(Relationship).where(Relationship.person_id == per.id)) if per else None
    return {"name": _owner_name(db, w), "game_id": mem.game_id, "person_id": per.id if per else None, "stage": rel.stage if rel else None,
            "month": (_open_month_of(db, w).isoformat() if _open_month_of(db, w) else None), "match": match.name}


def _owner_name(db: Session, world_user_id: int) -> str:
    acc = db.scalar(select(Game.account_id).where(Game.world_user_id == world_user_id))
    return display_name(db.get(User, acc)) if acc else "Jogador"


def _world_of(db: Session, member: MatchMember) -> int:
    return db.get(Game, member.game_id).world_user_id


def shares_match(db: Session, a_world: int, b_world: int) -> Match | None:
    for m, mem in peer_worlds(db, a_world):
        if _world_of(db, mem) == b_world:
            return m
    return None


# ------------------------------------------------------------------ concorrência
def on_company_created(db: Session, user_id: int, company: Company) -> int:
    """Quem abre uma empresa vira concorrente dos outros jogadores da partida: eles ganham uma decisão (se tiverem empresa do mesmo ramo)."""
    from backend.services import economy_service
    n = 0
    me = db.scalar(select(Game.account_id).where(Game.world_user_id == user_id))
    for _m, mem in peer_worlds(db, user_id):
        w = _world_of(db, mem)
        if w == user_id or (me is not None and db.scalar(select(Game.account_id).where(Game.world_user_id == w)) == me):
            continue                                    # nunca vira concorrente de si mesmo (outra empresa/partida da mesma conta)
        rival = db.scalar(select(Company).where(Company.user_id == w, Company.segment == company.segment, Company.status == CompanyStatus.ACTIVE,
                                                Company.id != company.id).order_by(Company.id))
        if rival is None:
            continue
        who = _owner_name(db, user_id)
        ref = bs.shift_month(company.founded_on, 1)
        if economy_service.spawn_company_event(db, rival, "concorrente_abriu", ref,
                                               f"{who} abriu a empresa \"{company.name}\" no mesmo ramo da sua \"{rival.name}\". Como reagir?"):
            n += 1
    return n


# ------------------------------------------------------------------ bolsa entre jogadores
def _listed_of_peers(db: Session, world_user_id: int) -> list[tuple[CompanyListing, Company, MatchMember]]:
    out = []
    for _m, mem in peer_worlds(db, world_user_id):
        w = _world_of(db, mem)
        for lst, c in db.execute(select(CompanyListing, Company).join(Company, Company.id == CompanyListing.company_id)
                                 .where(Company.user_id == w, CompanyListing.status == "LISTED")):
            out.append((lst, c, mem))
    return out


def _held(db: Session, listing_id: int) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(ShareHolding.shares), 0)).where(ShareHolding.listing_id == listing_id)) or 0)


def _float_shares(lst: CompanyListing) -> int:
    return int(lst.shares_total * lst.float_pct / 100)


def market(db: Session, world_user_id: int) -> list[dict]:
    mine = {h.listing_id: h for h in db.scalars(select(ShareHolding).where(ShareHolding.holder_user_id == world_user_id))}
    out = []
    for lst, c, mem in _listed_of_peers(db, world_user_id):
        h = mine.get(lst.id)
        out.append({"listing_id": lst.id, "ticker": lst.ticker, "company": c.name, "owner": display_name(db.get(User, mem.account_id)),
                    "price": str(lst.price), "available": max(0, _float_shares(lst) - _held(db, lst.id)),
                    "my_shares": h.shares if h else 0, "my_value": str(quantize_money(lst.price * h.shares)) if h else "0.00"})
    return out


def holdings_value(db: Session, world_user_id: int) -> Decimal:
    tot = D(0)
    for h in db.scalars(select(ShareHolding).where(ShareHolding.holder_user_id == world_user_id, ShareHolding.shares > 0)):
        lst = db.get(CompanyListing, h.listing_id)
        if lst and lst.status == "LISTED":
            tot += lst.price * h.shares
    return quantize_money(tot)


def _visible_listing(db: Session, world_user_id: int, listing_id: int) -> CompanyListing:
    for lst, _c, _mem in _listed_of_peers(db, world_user_id):
        if lst.id == listing_id:
            return lst
    raise NotFoundError("ação não disponível: a empresa precisa estar na bolsa e na sua partida multiplayer")


def buy_shares(db: Session, user_id: int, month: SimMonth, listing_id: int, shares: int) -> dict:
    bs.require_open(month)
    if shares <= 0:
        raise FinanceError("informe a quantidade de ações")
    lst = _visible_listing(db, user_id, listing_id)
    if shares > _float_shares(lst) - _held(db, lst.id):
        raise ConflictError("não há tantas ações à venda")
    gross = quantize_money(lst.price * shares)
    cost = quantize_money(gross * (1 + SHARE_FEE))
    key = f"mp-buy:{listing_id}:{month.ref_month}:{_next_op(db, user_id, listing_id)}"
    fl.post_entry(db, user_id, kind=FlowKind.EXPENSE, amount=cost, description=f"Compra de {shares} ações {lst.ticker}", ref_month=month.ref_month,
                  entry_date=month.ref_month, idempotency_key=key, capital=True)
    h = db.scalar(select(ShareHolding).where(ShareHolding.holder_user_id == user_id, ShareHolding.listing_id == listing_id))
    if h is None:
        h = ShareHolding(holder_user_id=user_id, listing_id=listing_id, shares=0, avg_price=D(0))
        db.add(h)
    total = h.avg_price * h.shares + gross
    h.shares += shares
    h.avg_price = quantize_money(total / h.shares)
    db.flush()
    return {"ticker": lst.ticker, "shares": h.shares, "paid": str(cost)}


def sell_shares(db: Session, user_id: int, month: SimMonth, listing_id: int, shares: int) -> dict:
    bs.require_open(month)
    h = db.scalar(select(ShareHolding).where(ShareHolding.holder_user_id == user_id, ShareHolding.listing_id == listing_id))
    if shares <= 0 or h is None or h.shares < shares:
        raise FinanceError("você não tem essa quantidade de ações")
    lst = db.get(CompanyListing, listing_id)
    gross = quantize_money(lst.price * shares)
    net = quantize_money(gross * (1 - SHARE_FEE))
    key = f"mp-sell:{listing_id}:{month.ref_month}:{_next_op(db, user_id, listing_id)}"
    fl.post_entry(db, user_id, kind=FlowKind.INCOME, amount=net, description=f"Venda de {shares} ações {lst.ticker}", ref_month=month.ref_month,
                  entry_date=month.ref_month, idempotency_key=key, capital=True)
    h.shares -= shares
    db.flush()
    return {"ticker": lst.ticker, "shares": h.shares, "received": str(net)}


def _next_op(db: Session, user_id: int, listing_id: int) -> int:
    from backend.models import LedgerEntry
    return int(db.scalar(select(func.count()).select_from(LedgerEntry).where(
        LedgerEntry.user_id == user_id, LedgerEntry.description.like("%ações%"))) or 0) + 1


# ------------------------------------------------------------------ bens à venda entre jogadores
def create_offer(db: Session, user_id: int, month: SimMonth, good_id: int, price: Decimal) -> GoodOffer:
    bs.require_open(month)
    good = db.get(Good, good_id)
    if good is None or good.user_id != user_id or good.status != GoodStatus.ACTIVE:
        raise NotFoundError("bem não encontrado")
    price = quantize_money(price)
    if price <= 0:
        raise FinanceError("informe o preço")
    peers = peer_worlds(db, user_id)
    if not peers:
        raise ConflictError("você não está em uma partida multiplayer")
    if db.scalar(select(GoodOffer.id).where(GoodOffer.good_id == good_id, GoodOffer.status == "OPEN")):
        raise ConflictError("este bem já está anunciado")
    off = GoodOffer(match_id=peers[0][0].id, seller_user_id=user_id, good_id=good_id, price=price)
    db.add(off)
    db.flush()
    return off


def cancel_offer(db: Session, user_id: int, offer_id: int) -> None:
    off = db.get(GoodOffer, offer_id)
    if off is None or off.seller_user_id != user_id or off.status != "OPEN":
        raise NotFoundError("anúncio não encontrado")
    off.status = "CANCELED"
    db.flush()


def offers(db: Session, user_id: int) -> dict:
    mine, others = [], []
    peer_ids = {_world_of(db, mem) for _m, mem in peer_worlds(db, user_id)}
    for off in db.scalars(select(GoodOffer).where(GoodOffer.status == "OPEN").order_by(GoodOffer.id.desc())):
        if off.seller_user_id != user_id and off.seller_user_id not in peer_ids:
            continue
        g = db.get(Good, off.good_id)
        row = {"id": off.id, "good_id": g.id, "name": g.name, "category": g.category.value, "price": str(off.price),
               "value": str(g.current_value), "seller": _owner_name(db, off.seller_user_id)}
        (mine if off.seller_user_id == user_id else others).append(row)
    return {"mine": mine, "others": others}


def buy_offer(db: Session, buyer_id: int, month: SimMonth, offer_id: int) -> Good:
    from backend.services import goods_service
    bs.require_open(month)
    off = db.get(GoodOffer, offer_id)
    if off is None or off.status != "OPEN":
        raise NotFoundError("anúncio não encontrado ou já vendido")
    if shares_match(db, buyer_id, off.seller_user_id) is None:
        raise NotFoundError("anúncio não encontrado")
    good = db.get(Good, off.good_id)
    price = off.price
    seller_month = db.scalar(select(SimMonth).where(SimMonth.user_id == off.seller_user_id, SimMonth.status == "OPEN"))
    if seller_month is None:
        raise ConflictError("o vendedor não está com o mês aberto")
    value_before = good.current_value
    fl.post_entry(db, buyer_id, kind=FlowKind.EXPENSE, amount=price, description=f"Compra de bem de outro jogador: {good.name}", ref_month=month.ref_month,
                  entry_date=month.ref_month, idempotency_key=f"mp-offer:{off.id}:buy", capital=True)
    goods_service.sell(db, off.seller_user_id, seller_month, good.id, sale_price=price)
    owner = fl.personal_account(db, buyer_id)
    new = Good(user_id=buyer_id, owner_account_id=owner.id, category=good.category, name=good.name, description=good.description,
               listing_key=good.listing_key, condition=good.condition, location=good.location, acquired_on=month.ref_month,
               purchase_price=price, acquisition_cost=price, current_value=value_before, purchase_key=f"mp-offer:{off.id}")
    db.add(new)
    db.flush()
    re = db.get(RealEstateDetails, good.id)
    if re is not None:
        db.add(RealEstateDetails(good_id=new.id, property_type=re.property_type, address=re.address, area_m2=re.area_m2, bedrooms=re.bedrooms))
    ve = db.get(VehicleDetails, good.id)
    if ve is not None:
        db.add(VehicleDetails(good_id=new.id, usage_km_month=ve.usage_km_month, km_per_liter=ve.km_per_liter))
    for cst in db.scalars(select(GoodCost).where(GoodCost.good_id == good.id)):
        db.add(GoodCost(good_id=new.id, kind=cst.kind, name=cst.name, amount=cst.amount, frequency=cst.frequency, start_month=month.ref_month, active=cst.active))
    db.add(GoodValue(good_id=new.id, ref_month=month.ref_month, value=value_before, source=ValueSource.PURCHASE))
    db.add(GoodEvent(good_id=new.id, user_id=buyer_id, ref_month=month.ref_month, type=GoodEventType.PURCHASE,
                     description=f"Comprado de outro jogador por {price}", amount=price))
    off.status, off.buyer_user_id = "SOLD", buyer_id
    db.flush()
    return new


# ------------------------------------------------------------------ amigos-jogadores contratados
def pay_friend_employees(db: Session, c: Company, ref: date, staff: list) -> None:
    """Funcionário que é outro jogador recebe o salário (líquido do mês) na própria partida; a empresa já pagou a folha."""
    for e in staff:
        pid = getattr(e, "person_id", None)
        if not pid:
            continue
        per = db.get(Person, pid)
        world = (per.preferences or {}).get("human_world") if per else None
        if not world:
            continue
        month = db.scalar(select(SimMonth).where(SimMonth.user_id == world, SimMonth.status == "OPEN"))
        if month is None:
            continue
        owner = _owner_name(db, c.user_id)
        _ensure_job(db, world, c, e, month.ref_month)
        fl.post_entry(db, world, kind=FlowKind.INCOME, amount=e.salary, description=f"Salário na empresa {c.name} ({owner})", ref_month=month.ref_month,
                      entry_date=month.ref_month, idempotency_key=f"mp-salary:{e.id}:{ref.isoformat()}")


def _ensure_job(db: Session, world: int, c: Company, e, ref: date) -> None:
    """O amigo-jogador ganha o emprego na própria partida (aparece na carreira e dá para processar o empregador)."""
    from backend.models import CareerJob
    title = e.role.replace("_", " ").capitalize()[:80]
    if db.scalar(select(CareerJob.id).where(CareerJob.user_id == world, CareerJob.employer == c.name[:80], CareerJob.title == title,
                                            CareerJob.end_month.is_(None))):
        return
    db.add(CareerJob(user_id=world, title=title, employer=c.name[:80], field="geral", kind=e.regime.value, level=0, net=e.salary,
                     start_month=ref, in_resume=True, country=c.country, work_mode=e.work_mode))
    db.flush()


# ------------------------------------------------------------------ tempo da partida
def _open_month_of(db: Session, world_user_id: int) -> date | None:
    return db.scalar(select(SimMonth.ref_month).where(SimMonth.user_id == world_user_id, SimMonth.status == "OPEN"))


def _ended(db: Session, world_user_id: int) -> bool:
    return bool(db.scalar(select(GameProfile.ended_reason).where(GameProfile.user_id == world_user_id)))


def set_commander(db: Session, host: User, match_id: int, account_id: int) -> Match:
    m = get_match(db, host.id, match_id)
    if m.host_account_id != host.id or m.time_mode != "SYNC":
        raise ConflictError("só o anfitrião muda quem comanda o tempo, e só no modo tempo junto")
    if db.scalar(select(MatchMember.id).where(MatchMember.match_id == m.id, MatchMember.account_id == account_id, MatchMember.status.in_(("JOINED", "INVITED")))) is None:
        raise NotFoundError("essa pessoa não está na partida")
    m.commander_account_id = account_id
    db.flush()
    return m


def check_month_gate(db: Session, world_user_id: int, ref_month: date) -> None:
    """Tempo junto: quem comanda só passa o mês quando todos estão no mesmo mês; os outros só passam depois que ele passou."""
    g = db.scalar(select(Game).where(Game.world_user_id == world_user_id))
    if g is None:
        return
    for mm in db.scalars(select(MatchMember).where(MatchMember.game_id == g.id, MatchMember.status == "JOINED")):
        m = db.get(Match, mm.match_id)
        if m.status != "ACTIVE" or m.time_mode != "SYNC":
            continue
        cmd_acc = m.commander_account_id or m.host_account_id
        members = [x for x in _joined(db, m.id) if not _ended(db, db.get(Game, x.game_id).world_user_id)]
        cmd = next((x for x in members if x.account_id == cmd_acc), None)
        if cmd is None:
            continue
        label = ref_month.strftime("%m/%Y")
        if mm.account_id == cmd_acc:
            behind = [display_name(db.get(User, x.account_id)) for x in members if x.id != mm.id
                      and (_open_month_of(db, db.get(Game, x.game_id).world_user_id) or ref_month) < ref_month]
            if behind:
                raise ConflictError(f"Aguarde: {', '.join(behind)} ainda não passou o mês anterior. Quem comanda só avança quando todos estão no mesmo mês.")
        else:
            cm = _open_month_of(db, db.get(Game, cmd.game_id).world_user_id)
            if cm is not None and ref_month >= cm:
                raise ConflictError(f"{display_name(db.get(User, cmd_acc))}, que comanda o tempo, ainda não passou o mês {label}. Aguarde.")


def ranking_blocked(db: Session, wealth_by_world: dict[int, Decimal]) -> set[int]:
    """Mundos que NÃO entram no ranking por causa do multiplayer: partida livre não ranqueia ninguém; na ranqueada só o mais rico."""
    blocked: set[int] = set()
    for g in db.scalars(select(Game).join(MatchMember, MatchMember.game_id == Game.id).where(MatchMember.status == "JOINED")).unique():
        for mm in db.scalars(select(MatchMember).where(MatchMember.game_id == g.id, MatchMember.status == "JOINED")):
            m = db.get(Match, mm.match_id)
            if m.rank_mode == "FREE":
                blocked.add(g.world_user_id)
            else:
                rows = [(x, db.get(Game, x.game_id).world_user_id) for x in _joined(db, m.id)]
                best = max(rows, key=lambda r: wealth_by_world.get(r[1], Decimal(-1)))[1]
                if g.world_user_id != best:
                    blocked.add(g.world_user_id)
    return blocked
