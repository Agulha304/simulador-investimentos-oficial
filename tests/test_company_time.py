"""Tempo do dono nas empresas, CEO que decide sozinho, marketeiro que faz campanhas iguais às do dono, e logs."""
import uuid
from datetime import date

from sqlalchemy import select

from backend.models import Company, CompanyEvent, CompanyEventType, LifeProfile, WorldEvent
from backend.services import economy_service
from tests.conftest import credit
from tests.test_companies import C, close, create, detail
from tests.test_multiplayer import life


def _world(db, game):
    from backend.models import Game
    return db.get(Game, game["id"]).world_user_id


def _setup(client, auth_headers, db):
    g, h = life(client, auth_headers)
    credit(client, h, "20000000")
    r = create(client, h, extra="500000")
    assert r.status_code == 201, r.text
    return g, h, r.json()["company"]["id"]


def _profile(db, world):
    db.expire_all()
    return db.scalar(select(LifeProfile).where(LifeProfile.user_id == world))


def _candidates(client, h, cid):
    seg = client.get(f"{C}/{cid}", headers=h).json()
    role = next(r["key"] for r in seg["roles"] if not r.get("generic"))
    cs = client.post(f"{C}/{cid}/candidates", headers=h, json={"role": role, "regime": "CLT"}).json()["candidates"]
    return role, cs[0]


def _propose(client, h, cid):
    role, cand = _candidates(client, h, cid)
    body = {"candidate_id": cand["id"], "salary": str(float(cand["asking_salary"]) * 1.3), "hours_week": 40, "schedule": "5x2", "regime": "CLT",
            "idempotency_key": uuid.uuid4().hex, "confirm_risk": True}
    return client.post(f"{C}/{cid}/hire", headers=h, json=body)


def test_owner_actions_spend_time_and_admin_hours_are_fixed_each_month(client, auth_headers, db):
    g, h, cid = _setup(client, auth_headers, db)
    w = _world(db, g)
    p = _profile(db, w)
    assert p.company_hours >= 10                                                       # administração mensal de uma empresa pequena
    used0 = p.hours_used
    r = _propose(client, h, cid)
    assert r.status_code == 200, r.text
    assert _profile(db, w).hours_used == used0 + 4                                    # cada proposta de contratação toma 4h


def test_without_free_time_the_owner_cannot_act_and_ceo_fixes_it(client, auth_headers, db):
    g, h, cid = _setup(client, auth_headers, db)
    w = _world(db, g)
    p = _profile(db, w)
    p.hours_used = 10_000                                                              # sem tempo nenhum
    db.commit()
    r = _propose(client, h, cid)
    assert r.status_code == 409 and "tempo livre" in r.json()["detail"] and "CEO" in r.json()["detail"]
    p = _profile(db, w)
    p.hours_used = 0
    db.commit()
    assert client.post(f"{C}/{cid}/aides/CEO", headers=h, json={"level": "MID"}).status_code == 200      # contratar o CEO (3h)
    p = _profile(db, w)
    assert p.company_hours == 0                                                       # CEO: a administração mensal some
    p.hours_used = 10_000
    db.commit()
    assert _propose(client, h, cid).status_code == 200                                # e as ações não gastam mais tempo nenhum


def test_recruiter_hiring_costs_the_owner_no_time(client, auth_headers, db):
    g, h, cid = _setup(client, auth_headers, db)
    w = _world(db, g)
    assert client.post(f"{C}/{cid}/recruiter", headers=h, json={"tier": "BASIC", "idempotency_key": uuid.uuid4().hex}).status_code == 200
    assert client.put(f"{C}/{cid}/recruiter/settings", headers=h, json={"max_salary": "20000", "hours_week": 40, "regime_policy": "BOTH"}).status_code == 200
    used = _profile(db, w).hours_used
    r = client.post(f"{C}/{cid}/recruiter/hire-mandatory", headers=h, json={"idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 200, r.text
    assert _profile(db, w).hours_used == used                                         # quem contrata é o contratador


def test_ceo_decides_pending_company_decisions_alone_and_logs_them(client, auth_headers, db):
    g, h, cid = _setup(client, auth_headers, db)
    w = _world(db, g)
    assert client.post(f"{C}/{cid}/aides/CEO", headers=h, json={"level": "HIGH"}).status_code == 200
    c = db.get(Company, cid)
    month = db.scalar(select(__import__("backend.models", fromlist=["SimMonth"]).SimMonth.ref_month).where(
        __import__("backend.models", fromlist=["SimMonth"]).SimMonth.user_id == w, __import__("backend.models", fromlist=["SimMonth"]).SimMonth.status == "OPEN"))
    ev = economy_service.spawn_company_event(db, c, "processo_trabalhista", month, "Um funcionário processou a empresa.")
    db.commit()
    ev_id = ev.id
    assert close(client, h).status_code == 200
    db.expire_all()
    assert db.get(WorldEvent, ev_id).status != "PENDING"                               # o CEO decidiu sozinho
    log = [e for e in db.scalars(select(CompanyEvent).where(CompanyEvent.company_id == cid)) if e.type == CompanyEventType.CEO]
    assert any("decidiu" in e.description for e in log)
    types = {e["type"] for e in detail(client, h, cid)["events"]}
    assert "CEO" in types                                                              # aparece na linha do tempo da empresa


def test_marketer_runs_the_same_campaign_as_the_owner_and_logs_it(client, auth_headers, db):
    g, h, cid = _setup(client, auth_headers, db)
    r = client.post(f"{C}/{cid}/aides/MARKETER", headers=h, json={"level": "HIGH"})
    assert r.status_code == 200, r.text
    mk = (r.json()["aides"] or {}).get("MARKETER") or {}
    if mk:
        assert float((mk.get("settings") or mk.get("briefing") or {}).get("monthly_budget", 1)) > 0      # nasce com orçamento (antes: R$ 0, nunca rodava)
    c = db.get(Company, cid)
    c.opens_month = None                                                               # empresa já operando
    c.relevance = 20
    db.commit()
    assert close(client, h).status_code == 200
    db.expire_all()
    events = list(db.scalars(select(CompanyEvent).where(CompanyEvent.company_id == cid, CompanyEvent.type == CompanyEventType.MARKETING)))
    assert events and any("Marketeiro" in e.description for e in events)
    from backend.models import CompanyExpansion
    exp = db.scalars(select(CompanyExpansion).where(CompanyExpansion.company_id == cid, CompanyExpansion.kind == "MARKETING")).all()
    assert exp                                                                         # registrada como qualquer aporte de marketing do dono
    c = db.get(Company, cid)
    if exp[0].outcome != "FAIL":
        assert c.marketing_until is not None and float(c.marketing_boost) > 0          # mesmos efeitos da campanha do dono


def test_marketer_without_budget_says_so_in_the_log(client, auth_headers, db):
    g, h, cid = _setup(client, auth_headers, db)
    assert client.post(f"{C}/{cid}/aides/MARKETER", headers=h, json={"level": "MID"}).status_code == 200
    r = client.put(f"{C}/{cid}/aides/MARKETER/briefing", headers=h, json={"monthly_budget": "0"})
    assert r.status_code == 200, r.text
    c = db.get(Company, cid)
    c.opens_month = None
    db.commit()
    assert close(client, h).status_code == 200
    db.expire_all()
    txt = [e.description for e in db.scalars(select(CompanyEvent).where(CompanyEvent.company_id == cid, CompanyEvent.type == CompanyEventType.MARKETING))]
    assert any("orçamento" in t for t in txt)
