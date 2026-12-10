from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    ranking_nickname: Mapped[str | None] = mapped_column(String(24))          # apelido público no ranking
    show_in_ranking: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_game_world: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")   # usuário-sombra de uma partida
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))     # presença: última requisição autenticada (amigos online)
    tutorial_done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # tutorial da primeira partida concluído ou pulado
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # origem do cadastro (first-touch: UTM ou link curto /v/<código> de um vídeo); nulas quando não veio de link marcado
    signup_source: Mapped[str | None] = mapped_column(String(64))
    signup_medium: Mapped[str | None] = mapped_column(String(64))
    signup_campaign: Mapped[str | None] = mapped_column(String(64), index=True)
    signup_content: Mapped[str | None] = mapped_column(String(64))

    @property
    def tutorial_done(self) -> bool:
        return self.tutorial_done_at is not None

    portfolio: Mapped["Portfolio"] = relationship(back_populates="user", uselist=False)  # noqa: F821
