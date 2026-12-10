"""Funil de um vídeo: quantos se cadastraram pela campanha, quantos criaram partida e quantos fizeram a 1ª compra.

SÓ LEITURA (transação READ ONLY). Exige DATABASE_URL no ambiente: recusa rodar sem ela, para nunca cair
no padrão/.env por engano. Não lê o .env.

Uso:  DATABASE_URL=postgresql+psycopg://... .venv/bin/python scripts/funil_video.py s18
      DATABASE_URL=postgresql+psycopg://... .venv/bin/python scripts/funil_video.py          # resumo de todas as campanhas
"""
import os
import sys

from sqlalchemy import create_engine, text

# portfólios da conta: o próprio + o do usuário-sombra de cada partida (dentro da partida, compra-se no portfólio do sombra)
PER_USER = text("""
    WITH u AS (
        SELECT id, created_at FROM users
        WHERE signup_campaign = :campaign AND NOT is_game_world
    ), carteiras AS (
        SELECT u.id AS user_id, p.id AS portfolio_id
        FROM u JOIN portfolios p ON p.user_id = u.id
        UNION ALL
        SELECT u.id, p.id
        FROM u JOIN games g ON g.account_id = u.id JOIN portfolios p ON p.user_id = g.world_user_id
    )
    SELECT u.id, u.created_at,
           (SELECT min(g.created_at) FROM games g WHERE g.account_id = u.id) AS primeira_partida,
           (SELECT string_agg(DISTINCT g.kind, '+') FROM games g WHERE g.account_id = u.id) AS modos,
           (SELECT min(t.created_at) FROM carteiras c JOIN transactions t ON t.portfolio_id = c.portfolio_id
             WHERE c.user_id = u.id AND t.type = 'BUY') AS primeira_compra,
           (SELECT min(t.created_at) FROM carteiras c JOIN transactions t ON t.portfolio_id = c.portfolio_id
             WHERE c.user_id = u.id AND t.type = 'FIXED_INCOME_APPLY') AS primeira_renda_fixa
    FROM u ORDER BY u.created_at
""")

SUMMARY = text("""
    SELECT signup_campaign, coalesce(signup_source, '-') AS source, count(*) AS n, min(created_at) AS primeiro, max(created_at) AS ultimo
    FROM users WHERE signup_campaign IS NOT NULL AND NOT is_game_world
    GROUP BY 1, 2 ORDER BY primeiro DESC
""")


def _url() -> str | None:
    url = os.environ.get("DATABASE_URL", "").strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url or None


def _d(v) -> str:
    return v.strftime("%Y-%m-%d %H:%M") if v else "-"


def main() -> int:
    url = _url()
    if not url:
        print("DATABASE_URL não definida: defina explicitamente o banco a consultar (este script não usa o padrão nem o .env).")
        return 2
    campaign = sys.argv[1] if len(sys.argv) > 1 else None
    engine = create_engine(url)
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        if campaign is None:
            rows = conn.execute(SUMMARY).all()
            if not rows:
                print("Nenhum cadastro com campanha ainda.")
            for r in rows:
                print(f"{r.signup_campaign:<24} source={r.source:<12} cadastros={r.n:<5} de {_d(r.primeiro)} a {_d(r.ultimo)}")
            return 0
        rows = conn.execute(PER_USER, {"campaign": campaign}).all()

    n = len(rows)
    jogou = sum(1 for r in rows if r.primeira_partida)
    comprou = sum(1 for r in rows if r.primeira_compra)
    rf = sum(1 for r in rows if r.primeira_renda_fixa)
    pct = (lambda k: f"{100 * k / n:.0f}%") if n else (lambda k: "-")
    print(f"Campanha {campaign}")
    print(f"  cadastros:                 {n}")
    print(f"  criaram partida:           {jogou} ({pct(jogou)})")
    print(f"  fizeram 1ª compra (BUY):   {comprou} ({pct(comprou)})")
    print(f"  aplicaram em renda fixa:   {rf} ({pct(rf)})")
    if rows:
        print(f"  1º cadastro {_d(rows[0].created_at)} | último {_d(rows[-1].created_at)}")
        print("\n  user_id  cadastro          1ª partida (modo)            1ª compra         1ª renda fixa")
        for r in rows:
            print(f"  {r.id:<8} {_d(r.created_at)}  {_d(r.primeira_partida)} ({r.modos or '-'}){'':<4} {_d(r.primeira_compra)}  {_d(r.primeira_renda_fixa)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
