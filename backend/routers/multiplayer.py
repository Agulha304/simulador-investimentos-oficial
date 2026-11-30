"""Amigos e partidas multiplayer. `/social/*` = rotas da CONTA (sem X-Game-Id); `/multiplayer/*` e `/lawsuit/*` = rotas do JOGO."""
from decimal import Decimal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from backend.dependencies import AccountUser, CurrentUser, DbSession
from backend.routers.budget import _run
from backend.services import budget_service as bs
from backend.services import employee_lawsuit as lawsuit_svc
from backend.services import multiplayer as mp

social = APIRouter(prefix="/social", tags=["social"])
router = APIRouter(prefix="/multiplayer", tags=["multiplayer"])
lawsuit = APIRouter(prefix="/lawsuit", tags=["lawsuit"])


class UserIn(BaseModel):
    user_id: int


class RespondIn(BaseModel):
    accept: bool


class TokenIn(BaseModel):
    token: str = Field(min_length=6, max_length=60)


class MatchIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    game_id: int
    rank_mode: str = "FREE"                 # FREE | RANKED
    time_mode: str = "INDEPENDENT"          # INDEPENDENT | SYNC
    commander_id: int | None = None          # SYNC: conta que comanda a passagem do mês (padrão: anfitrião)


class CommanderIn(BaseModel):
    account_id: int


class InviteIn(BaseModel):
    friend_id: int
    relation: str = "NONE"                   # NONE | MOTHER | FATHER | BROTHER | SISTER


class JoinIn(BaseModel):
    accept: bool
    game_id: int | None = None


class SharesIn(BaseModel):
    listing_id: int
    shares: int = Field(gt=0, le=1_000_000)


class OfferIn(BaseModel):
    good_id: int
    price: Decimal = Field(gt=0)


class SueIn(BaseModel):
    job_id: int
    claim: str
    friend_lawyer_id: int | None = None      # amigo advogado: pode cobrar menos (ou nada) conforme a relação


class ProposeIn(BaseModel):
    person_id: int                            # a pessoa-jogador na SUA vida
    kind: str                                 # FRIEND | DATING | MARRIED


class AskHelpIn(BaseModel):
    person_id: int


# ------------------------------------------------------------------ conta
@social.get("/overview")
def overview(user: AccountUser, db: DbSession):
    return {**mp.friends_view(db, user.id), "matches": mp.my_matches(db, user.id), "relations": list(mp.RELATIONS)}


@social.get("/search")
def search(user: AccountUser, db: DbSession, q: str = Query(min_length=2, max_length=40)):
    return mp.search_accounts(db, user.id, q)


@social.post("/friends/request")
def friend_request(body: UserIn, user: AccountUser, db: DbSession):
    def go():
        mp.request_friend(db, user.id, body.user_id)
        return mp.friends_view(db, user.id)
    return _run(db, go)


@social.post("/friends/{friendship_id}/respond")
def friend_respond(friendship_id: int, body: RespondIn, user: AccountUser, db: DbSession):
    def go():
        mp.respond_friend(db, user.id, friendship_id, body.accept)
        return mp.friends_view(db, user.id)
    return _run(db, go)


@social.delete("/friends/{other_id}")
def friend_remove(other_id: int, user: AccountUser, db: DbSession):
    def go():
        mp.remove_friend(db, user.id, other_id)
        return mp.friends_view(db, user.id)
    return _run(db, go)


@social.post("/link")
def link_create(user: AccountUser, db: DbSession):
    return _run(db, lambda: {"token": mp.create_link(db, user.id)})


@social.post("/link/open")
def link_open(body: TokenIn, user: AccountUser, db: DbSession):
    return _run(db, lambda: mp.open_link(db, user.id, body.token))


@social.post("/matches")
def match_create(body: MatchIn, user: AccountUser, db: DbSession):
    def go():
        m = mp.create_match(db, user, body.name, body.game_id, body.rank_mode, body.time_mode, body.commander_id)
        return {"id": m.id, "matches": mp.my_matches(db, user.id)}
    return _run(db, go)


@social.put("/matches/{match_id}/commander")
def match_commander(match_id: int, body: CommanderIn, user: AccountUser, db: DbSession):
    def go():
        mp.set_commander(db, user, match_id, body.account_id)
        return mp.my_matches(db, user.id)
    return _run(db, go)


@social.post("/matches/{match_id}/invite")
def match_invite(match_id: int, body: InviteIn, user: AccountUser, db: DbSession):
    def go():
        mp.invite(db, user, match_id, body.friend_id, body.relation)
        return mp.my_matches(db, user.id)
    return _run(db, go)


@social.post("/matches/{match_id}/respond")
def match_respond(match_id: int, body: JoinIn, user: AccountUser, db: DbSession):
    def go():
        mp.respond_invite(db, user, match_id, body.accept, body.game_id)
        return mp.my_matches(db, user.id)
    return _run(db, go)


@social.post("/matches/{match_id}/leave")
def match_leave(match_id: int, user: AccountUser, db: DbSession):
    def go():
        mp.leave_match(db, user.id, match_id)
        return mp.my_matches(db, user.id)
    return _run(db, go)


# ------------------------------------------------------------------ jogo (mundo da partida)
def _state(db, user):
    peers = mp.peer_worlds(db, user.id)
    return {"in_match": bool(peers), "match": peers[0][0].name if peers else None,
            "players": [mp.player_row(db, user.id, m, mem) for m, mem in peers],
            "market": mp.market(db, user.id), "offers": mp.offers(db, user.id), "holdings_value": str(mp.holdings_value(db, user.id))}


@router.get("/state")
def state(user: CurrentUser, db: DbSession):
    return _state(db, user)


@router.post("/shares/buy")
def shares_buy(body: SharesIn, user: CurrentUser, db: DbSession):
    def go():
        res = mp.buy_shares(db, user.id, bs.ensure_setup(db, user.id), body.listing_id, body.shares)
        return {**res, "state": _state(db, user)}
    return _run(db, go)


@router.post("/shares/sell")
def shares_sell(body: SharesIn, user: CurrentUser, db: DbSession):
    def go():
        res = mp.sell_shares(db, user.id, bs.ensure_setup(db, user.id), body.listing_id, body.shares)
        return {**res, "state": _state(db, user)}
    return _run(db, go)


@router.post("/offers")
def offer_create(body: OfferIn, user: CurrentUser, db: DbSession):
    def go():
        mp.create_offer(db, user.id, bs.ensure_setup(db, user.id), body.good_id, body.price)
        return _state(db, user)
    return _run(db, go)


@router.delete("/offers/{offer_id}")
def offer_cancel(offer_id: int, user: CurrentUser, db: DbSession):
    def go():
        mp.cancel_offer(db, user.id, offer_id)
        return _state(db, user)
    return _run(db, go)


@router.post("/offers/{offer_id}/buy")
def offer_buy(offer_id: int, user: CurrentUser, db: DbSession):
    def go():
        good = mp.buy_offer(db, user.id, bs.ensure_setup(db, user.id), offer_id)
        return {"good_id": good.id, "state": _state(db, user)}
    return _run(db, go)


@router.post("/propose")
def propose(body: ProposeIn, user: CurrentUser, db: DbSession):
    """Pede amizade, namoro ou casamento a outro jogador: a decisão chega para ele no MÊS em que você está."""
    from backend.services import social_service
    def go():
        m = bs.ensure_setup(db, user.id)
        ev = social_service.propose(db, user.id, m, body.person_id, body.kind)
        return {"event_id": ev.id, "message": "Pedido enviado. Ele(a) vai ver a decisão ao chegar nesse mês."}
    return _run(db, go)


@router.post("/events/{event_id}/ask-friend")
def ask_friend(event_id: int, body: AskHelpIn, user: CurrentUser, db: DbSession):
    """Pede ajuda de um amigo numa decisão (ex.: amigo advogado num processo)."""
    from backend.services import social_service
    def go():
        m = bs.ensure_setup(db, user.id)
        return social_service.ask_friend_help(db, user.id, m, event_id, body.person_id)
    return _run(db, go)


# ------------------------------------------------------------------ processo do funcionário
@lawsuit.get("/options")
def lawsuit_options(user: CurrentUser, db: DbSession):
    def go():
        m = bs.ensure_setup(db, user.id)
        return lawsuit_svc.options(db, user.id, m.ref_month)
    return _run(db, go)


@lawsuit.post("")
def lawsuit_file(body: SueIn, user: CurrentUser, db: DbSession):
    def go():
        m = bs.ensure_setup(db, user.id)
        return lawsuit_svc.sue(db, user.id, m, body.job_id, body.claim, body.friend_lawyer_id)
    return _run(db, go)
