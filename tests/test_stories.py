"""Situações com 4 opções, consequências futuras em cadeia, coerência com o perfil e cadeia (prisão)."""
from sqlalchemy import select

from backend.database import SessionLocal
from backend.models import LifeProfile, SimMonth, WorldEvent
from backend.services import economy_events as E
from tests.test_engine import _advance, _mk_world
from tests.test_life import uid

EC = "/api/economy"
MACRO = {"inflation": 4.5, "interest": 10.5, "unemployment": 8, "growth": 2, "demand": 100, "confidence": 55}
CTX = {"companies": [], "health": 70, "work_level": "NORMAL", "salary": 5000, "months": 24, "children": False, "partner": False, "friends": 2,
       "relationships": False, "has_vehicle": True, "has_rented": False, "housing_kind": "RENT", "age": 30, "has_degree": False, "enrolled": False, "in_jail": False, "stress": 0, "merit": 0}


def _give(client, h, key):
    """Cria a decisão `key` pendente para o jogador (como se o sorteio mensal a tivesse trazido)."""
    d = E.MONTHLY_BY_KEY[key]
    u = uid(client, h)
    with SessionLocal() as s:
        ref = s.scalar(select(SimMonth.ref_month).where(SimMonth.user_id == u, SimMonth.status == "OPEN"))
        for old in s.scalars(select(WorldEvent).where(WorldEvent.user_id == u, WorldEvent.status == "PENDING")):
            s.delete(old)
        ev = WorldEvent(user_id=u, key=key, name=d.name, description=d.description, category=d.category, scope="USER", positive=d.positive, intensity=d.intensity,
                        start_month=ref, end_month=ref, effects={}, status="PENDING", options=[{"key": o.key, "label": o.label, "hint": o.hint, "cost": o.cost} for o in d.options])
        s.add(ev)
        s.commit()
        return ev.id


def _decide(client, h, key, option):
    r = client.post(f"{EC}/events/{_give(client, h, key)}/decide", headers=h, json={"option": option})
    assert r.status_code == 200, r.text
    return r.json()["event"]


def _prof(client, h):
    u = uid(client, h)
    with SessionLocal() as s:
        p = s.scalar(select(LifeProfile).where(LifeProfile.user_id == u))
        s.expunge(p)
        return p


def test_mba_only_for_people_with_a_degree():
    d = E.MONTHLY_BY_KEY["d_pos_graduacao"]
    assert d.cond(MACRO, CTX) == 0.0
    assert d.cond(MACRO, {**CTX, "has_degree": True}) > 0


def test_stories_have_four_options_and_valid_chains():
    stories = [d for k, d in E.MONTHLY_BY_KEY.items() if k.startswith("s_")]
    assert len(stories) >= 15
    for d in stories:
        assert len(d.options) == 4, d.key
        assert sum(1 for o in d.options if o.default) == 1, d.key
        for o in d.options:
            assert abs(sum(oc.prob for oc in o.outcomes) - 1.0) < 1e-9, (d.key, o.key)
            for oc in o.outcomes:
                f = oc.effects.get("follow")
                if f:
                    assert f["key"] in E.MONTHLY_BY_KEY, (d.key, f)
    chain = [d for d in stories if d.cond(MACRO, CTX) == 0.0]
    assert {d.key for d in chain} >= {"s_pacote_corte", "s_recomeco", "s_esgotamento"}      # só surgem como consequência


def test_choosing_an_intense_job_changes_the_working_hours(client, auth_headers):
    g, h = _mk_world(client, auth_headers, seed=8)
    ev = _decide(client, h, "s_vaga_horas", "intensa")
    assert _prof(client, h).work_level == "INTENSE"
    assert any("Jornada" in c for c in ev["consequences"]) and any("Aumento" in c for c in ev["consequences"])
    _decide(client, h, "s_reducao_jornada", "reduzir")
    p = _prof(client, h)
    assert p.work_level in ("REDUCED", "INTENSE")                                             # 25%: pedido negado, jornada mantida


def test_package_favor_creates_a_future_court_hearing_and_confession_sends_to_jail(client, auth_headers):
    g, h = _mk_world(client, auth_headers, seed=8)
    ev = _decide(client, h, "s_pacote", "levar")
    u = uid(client, h)
    with SessionLocal() as s:
        stored = s.get(WorldEvent, ev["id"]).effects
        assert stored["follow"]["key"] == "s_pacote_corte" and stored["follow_done"] is False if "follow_done" in stored else stored["follow"]["key"] == "s_pacote_corte"
    before = _prof(client, h)
    court = _decide(client, h, "s_pacote_corte", "confessar")
    p = _prof(client, h)
    assert p.jail_months >= 4 and p.criminal_record and any("prisão" in c for c in court["consequences"])
    assert p.merit == before.merit                                                             # só zera na saída
    assert client.get(f"{EC}/decisions", headers=h).json()["pending"] == []                  # preso: sem novas decisões


def test_jail_costs_months_and_leaves_the_person_in_bad_shape(client, auth_headers):
    g, h = _mk_world(client, auth_headers, seed=8)
    before = _prof(client, h)
    _decide(client, h, "s_pacote_corte", "confessar")
    months = _prof(client, h).jail_months
    assert client.get("/api/career", headers=h).json()["jail"]["months_left"] == months
    _advance(client, h, months)
    p = _prof(client, h)
    assert p.jail_months == 0 and p.criminal_record
    assert p.wellbeing < before.wellbeing - 20 and p.satisfaction < before.satisfaction - 20 and p.quality < before.quality - 20
    assert p.merit == 0
    again = client.get(f"{EC}/decisions", headers=h).json()["pending"]
    assert again and again[0]["key"] == "s_recomeco"                                          # ao sair: decisão de recomeço
    assert len(again[0]["options"]) == 4
