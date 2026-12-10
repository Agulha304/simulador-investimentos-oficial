import importlib.util
import os

from backend.config import ROOT_DIR


def _funil():
    spec = importlib.util.spec_from_file_location("funil_video", ROOT_DIR / "scripts" / "funil_video.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _register(client, email, origem=None):
    body = {"email": email, "name": "X", "password": "segredo123", **({"origem": origem} if origem else {})}
    r = client.post("/api/auth/register", json=body)
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_funil_counts_signups_games_and_first_buy(client, db, assets, capsys, monkeypatch):
    s18 = {"source": "video", "campaign": "s18"}
    a = _register(client, "a@example.com", s18)                                   # cadastrou e comprou
    assert client.post("/api/trades/buy", headers=a, json={"asset_id": assets["PETR4"].id, "quantity": "1"}).status_code in (200, 201)
    b = _register(client, "b@example.com", s18)                                   # cadastrou e criou partida
    assert client.post("/api/games", headers=b, json={"kind": "LIFE", "name": "Vida"}).status_code in (200, 201)
    _register(client, "c@example.com", s18)                                       # só cadastrou
    _register(client, "d@example.com", {"source": "video", "campaign": "s17"})    # outra campanha
    _register(client, "e@example.com")                                            # sem origem

    assert "test" in os.environ["DATABASE_URL"]          # conftest aponta DATABASE_URL para o banco de teste
    monkeypatch.setattr("sys.argv", ["funil_video.py", "s18"])
    assert _funil().main() == 0
    out = capsys.readouterr().out
    assert "cadastros:                 3" in out
    assert "criaram partida:           1 (33%)" in out
    assert "fizeram 1ª compra (BUY):   1 (33%)" in out


def test_funil_refuses_without_database_url(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr("sys.argv", ["funil_video.py", "s18"])
    assert _funil().main() == 2
    assert "DATABASE_URL não definida" in capsys.readouterr().out
