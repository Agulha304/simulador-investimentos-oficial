"""Filiais: é preciso ACHAR um ponto/terreno (nem sempre há), a burocracia leva no mínimo 1 mês e só se abre uma filial de cada vez."""
from sqlalchemy import select

from backend.models import Company, CompanyUnit
from backend.services import company_expansion as xp
from tests.conftest import credit
from tests.test_companies import C, close, create_ok, expand, force_options, force_rolls, mature


def _setup(client, auth_headers, db, monkeypatch):
    credit(client, auth_headers, "50000000")
    cid = create_ok(client, auth_headers, extra="2000000")["company"]["id"]
    mature(db, cid, 40)
    force_options(monkeypatch, "NEW_UNIT", "filial_rua", "quiosque", "shopping")
    force_rolls(monkeypatch)
    return cid


SITE = {"channel": "PHYSICAL", "site_mode": "RENT", "location": "bairro"}


def _find(client, h, cid, **over):
    r = client.post(f"{C}/{cid}/expansion/find-site", headers=h, json={**SITE, **over})
    assert r.status_code == 200, r.text
    return r.json()


def test_without_a_site_found_the_branch_cannot_open(client, auth_headers, db, monkeypatch):
    cid = _setup(client, auth_headers, db, monkeypatch)
    monkeypatch.setattr(xp, "_site_roll", lambda *a: 0.99)                        # não há nada disponível
    res = _find(client, auth_headers, cid)
    assert res["found"] is False and "não achou" in res["message"]
    r = expand(client, auth_headers, cid, "NEW_UNIT", "MEDIO", option_key="filial_rua", expect=409, **SITE)
    assert "não achou" in r.json()["detail"]
    assert db.scalars(select(CompanyUnit).where(CompanyUnit.company_id == cid)).first() is None       # nada foi aberto nem cobrado
    monkeypatch.setattr(xp, "_site_roll", lambda *a: 0.0)                         # agora há
    assert _find(client, auth_headers, cid)["found"] is True
    assert expand(client, auth_headers, cid, "NEW_UNIT", "MEDIO", option_key="filial_rua", **SITE)["success"] is True


def test_buying_land_is_harder_to_find_than_renting_and_the_search_is_stable(client, auth_headers, db, monkeypatch):
    cid = _setup(client, auth_headers, db, monkeypatch)
    rent = _find(client, auth_headers, cid, site_mode="RENT")
    buy = _find(client, auth_headers, cid, site_mode="BUY")
    assert rent["p"] > buy["p"]
    assert _find(client, auth_headers, cid, site_mode="BUY") == buy               # repetir a busca no mês não muda o resultado


def test_online_unit_needs_no_site():
    from backend.models import CompanyChannel
    res = xp.site_search(1, type("X", (), {"id": 1, "units": 3, "relevance": 10})(), __import__("datetime").date(2026, 12, 1), CompanyChannel.ONLINE, None, "online")
    assert res["found"] is True and res["p"] == 1.0


def test_branch_bureaucracy_is_at_least_one_month_and_grows_with_size(client, auth_headers, db, monkeypatch):
    cid = _setup(client, auth_headers, db, monkeypatch)
    monkeypatch.setattr(xp, "_site_roll", lambda *a: 0.0)
    res = _find(client, auth_headers, cid)
    assert res["bureaucracy_months"] >= 1 and res["opens_in_months"] >= 1
    expand(client, auth_headers, cid, "NEW_UNIT", "MEDIO", option_key="filial_rua", **SITE)
    u = db.scalars(select(CompanyUnit).where(CompanyUnit.company_id == cid)).one()
    assert u.opens_month > u.opened_month                                         # nunca abre no mesmo mês
    c = db.get(Company, cid)
    from backend.models import CompanySize
    small = xp.bureaucracy_months(type("X", (), {"size": CompanySize.SMALL, "units": 1})())
    large = xp.bureaucracy_months(type("X", (), {"size": CompanySize.LARGE, "units": 1})())
    many = xp.bureaucracy_months(type("X", (), {"size": CompanySize.SMALL, "units": 25})())
    assert small == 1 and large > small and many > small and c.units >= 2


def test_only_one_branch_at_a_time(client, auth_headers, db, monkeypatch):
    cid = _setup(client, auth_headers, db, monkeypatch)
    monkeypatch.setattr(xp, "_site_roll", lambda *a: 0.0)
    assert expand(client, auth_headers, cid, "NEW_UNIT", "MEDIO", option_key="filial_rua", **SITE)["success"] is True
    again = expand(client, auth_headers, cid, "NEW_UNIT", "MEDIO", option_key="filial_rua", expect=409, **SITE)
    assert "em abertura" in again.json()["detail"]
    for _ in range(4):                                                            # passa o tempo até a burocracia acabar
        assert close(client, auth_headers).status_code == 200
        if db.scalars(select(CompanyUnit).where(CompanyUnit.company_id == cid)).first().opens_month <= xp_ref(db, auth_headers, client):
            break
    assert expand(client, auth_headers, cid, "NEW_UNIT", "MEDIO", option_key="filial_rua", **SITE)["success"] is True


def xp_ref(db, h, client):
    from datetime import date
    return date.fromisoformat(client.get("/api/budget/overview", headers=h).json()["month"]["ref_month"][:10])


def test_fifty_branches_in_one_month_is_impossible(client, auth_headers, db, monkeypatch):
    cid = _setup(client, auth_headers, db, monkeypatch)
    monkeypatch.setattr(xp, "_site_roll", lambda *a: 0.0)
    ok = 0
    for _ in range(5):
        r = client.post(f"{C}/{cid}/expansion/options", headers=auth_headers, json={"kind": "NEW_UNIT", "tier": "BARATO"}).json()
        body = {"kind": "NEW_UNIT", "tier": "BARATO", "option_key": r["options"][0]["key"], "idempotency_key": f"idem-{_}-abcdefgh", **SITE}
        ok += client.post(f"{C}/{cid}/expansion/execute", headers=auth_headers, json=body).status_code == 200
    assert ok == 1                                                                 # só uma filial por mês
