"""Redefine a senha de uma conta direto no banco (para quem perdeu a senha E o código de recuperação). Sem e-mail.

Uso:  .venv/bin/python scripts/reset_password.py <email> <nova_senha>
Gera também um código de recuperação novo e o imprime (guarde-o)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.core.security import hash_password  # noqa: E402
from backend.database import SessionLocal  # noqa: E402
from backend.services import auth_service  # noqa: E402


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    email, password = sys.argv[1], sys.argv[2]
    if not 8 <= len(password) <= 72:
        print("A senha precisa ter de 8 a 72 caracteres.")
        return 2
    with SessionLocal() as db:
        user = auth_service.get_user_by_email(db, email)
        if user is None or user.is_game_world:
            print("Conta não encontrada.")
            return 1
        user.password_hash = hash_password(password)
        db.commit()
        print(f"Senha de {user.email} redefinida.")
        print("Novo código de recuperação (guarde!):", auth_service.issue_recovery_code(db, user))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
