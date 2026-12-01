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
    recovery_code_hash: Mapped[str | None] = mapped_column(String(255))       # hash do código de recuperação (esqueci a senha sem e-mail)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def has_recovery_code(self) -> bool:
        return bool(self.recovery_code_hash)

    portfolio: Mapped["Portfolio"] = relationship(back_populates="user", uselist=False)  # noqa: F821
