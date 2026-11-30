"""Multiplayer e amigos: amizades entre CONTAS, links de convite, partidas multiplayer (uma sala que liga mundos de contas
diferentes), mercado de ações entre jogadores, anúncios de bens e processos de funcionário contra o empregador."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base
from backend.models.types import Money


class Friendship(Base):
    """Amizade entre duas contas. `account_a_id < account_b_id` (um registro por par). PENDING até o outro aceitar."""
    __tablename__ = "friendships"
    __table_args__ = (UniqueConstraint("account_a_id", "account_b_id", name="uq_friendship_pair"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_a_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    account_b_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(10), default="PENDING")           # PENDING | ACCEPTED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FriendLink(Base):
    """Link de convite de amizade: quem abre já vira amigo de quem o criou."""
    __tablename__ = "friend_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(40), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Match(Base):
    """Partida multiplayer: reúne os mundos (Games) de contas diferentes."""
    __tablename__ = "mp_matches"

    id: Mapped[int] = mapped_column(primary_key=True)
    host_account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(10), default="ACTIVE")            # ACTIVE | CLOSED
    rank_mode: Mapped[str] = mapped_column(String(8), default="FREE")            # FREE (livre, fora do ranking) | RANKED (só o mais rico entra)
    time_mode: Mapped[str] = mapped_column(String(12), default="INDEPENDENT")    # INDEPENDENT (cada um passa o seu tempo) | SYNC (um comanda)
    commander_account_id: Mapped[int | None] = mapped_column(Integer)            # SYNC: quem comanda a passagem do mês
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MatchMember(Base):
    __tablename__ = "mp_members"
    __table_args__ = (UniqueConstraint("match_id", "account_id", name="uq_mp_member"), Index("ix_mp_member_game", "game_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("mp_matches.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    game_id: Mapped[int | None] = mapped_column(ForeignKey("games.id", ondelete="SET NULL"))   # a partida (mundo) de quem entrou
    status: Mapped[str] = mapped_column(String(10), default="INVITED")           # INVITED | JOINED | DECLINED
    relation: Mapped[str] = mapped_column(String(10), default="NONE")            # como começa para o anfitrião: NONE|MOTHER|FATHER|BROTHER|SISTER
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ShareHolding(Base):
    """Ações de empresas de OUTROS jogadores (empresas listadas na bolsa da partida multiplayer)."""
    __tablename__ = "mp_share_holdings"
    __table_args__ = (UniqueConstraint("holder_user_id", "listing_id", name="uq_mp_holding"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    holder_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)    # mundo do investidor
    listing_id: Mapped[int] = mapped_column(ForeignKey("company_listings.id", ondelete="CASCADE"), index=True)
    shares: Mapped[int] = mapped_column(Integer, default=0)
    avg_price: Mapped[Decimal] = mapped_column(Money(), default=Decimal("0"))


class GoodOffer(Base):
    """Bem colocado à venda para os outros jogadores da mesma partida multiplayer."""
    __tablename__ = "mp_good_offers"
    __table_args__ = (Index("ix_mp_offer_match", "match_id", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("mp_matches.id", ondelete="CASCADE"))
    seller_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    good_id: Mapped[int] = mapped_column(ForeignKey("goods.id", ondelete="CASCADE"))
    price: Mapped[Decimal] = mapped_column(Money())
    status: Mapped[str] = mapped_column(String(10), default="OPEN")             # OPEN | SOLD | CANCELED
    buyer_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EmployeeLawsuit(Base):
    """Processo movido pelo jogador (como funcionário) contra o empregador."""
    __tablename__ = "employee_lawsuits"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("career_jobs.id", ondelete="CASCADE"))
    claim: Mapped[str] = mapped_column(String(20))
    won: Mapped[bool] = mapped_column(default=False)
    award: Mapped[Decimal] = mapped_column(Money(), default=Decimal("0"))
    lawyer_cost: Mapped[Decimal] = mapped_column(Money(), default=Decimal("0"))
    ref_month: Mapped[date] = mapped_column(Date)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
