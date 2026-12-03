"""Salário mínimo por país (muda a cada ano) e o contratador que monta PROPOSTAS para o dono aprovar."""
import datetime as dt
from decimal import Decimal

from backend.models import Employee
from backend.services import minimum_wage as mw
from sqlalchemy import select
from tests.test_company_recruiter import hire_rec, new_company, post  # noqa: F401
from tests.test_companies import C, close, create_ok, detail, hire_staff, key, rich  # noqa: F401

D = Decimal


# ------------------------------------------------------------------ salário mínimo

def test_minimum_wage_endpoint_differs_by_country_and_rejects_unknown(client, rich):
    br = client.get(f"{C}/minimum-wage", headers=rich, params={"country": "BR"}).json()
    de = client.get(f"{C}/minimum-wage", headers=rich, params={"country": "DE"}).json()
    assert D(br["monthly_local"]) > 1000 and br["currency"] == "BRL"
    assert de["currency"] == "EUR" and D(de["monthly_brl"]) > D(br["monthly_brl"])
    assert client.get(f"{C}/minimum-wage", headers=rich, params={"country": "ZZ"}).status_code == 404


def test_minimum_wage_changes_once_a_year_with_simulated_inflation(db):
    same_year = {mw.monthly_local(db, 1, "BR", dt.date(2027, m, 1)) for m in (1, 5, 11)}
    assert len(same_year) == 1                                   # dentro do ano o valor não muda
    y26, y27, y29 = (mw.monthly_local(db, 1, "BR", dt.date(y, 6, 1)) for y in (2026, 2027, 2029))
    assert y27 != y26 and y29 > y26                              # muda de ano em ano, acompanhando a inflação
    assert mw.for_hours(D("4400"), 22) == D("2200.00") and mw.for_hours(D("4400"), 60) == D("4400.00")


def _candidate(client, rich, cid, role="cleaner"):
    r = client.post(f"{C}/{cid}/candidates", headers=rich, json={"role": role, "regime": "CLT"})
    assert r.status_code == 200, r.text
    return r.json()["candidates"][0]


def test_hiring_below_minimum_wage_is_blocked_unless_risk_is_confirmed(client, rich, db):
    cid = new_company(client, rich)
    cand = _candidate(client, rich, cid, "cleaner")
    sm = D(client.get(f"{C}/minimum-wage", headers=rich, params={"country": "BR"}).json()["monthly_brl"])
    hours = cand["hours_week"]
    floor = mw.for_hours(sm, hours)
    body = {"candidate_id": cand["id"], "salary": str(max(floor - 300, D("100"))), "hours_week": hours, "schedule": cand["schedule"],
            "regime": "CLT", "idempotency_key": key()}
    low = client.post(f"{C}/{cid}/hire", headers=rich, json=body)
    assert low.status_code == 409 and "SALÁRIO MÍNIMO" in low.json()["detail"]
    assert not db.scalars(select(Employee).where(Employee.company_id == cid)).first()
    # confirmando o risco contrata, mas a empresa passa a ter risco alto de processo
    ok = client.post(f"{C}/{cid}/hire", headers=rich, json={**body, "confirm_risk": True, "idempotency_key": key(), "salary": str(floor + 5000)})
    assert ok.status_code == 200 and ok.json()["accepted"] is True
    from backend.services import company_incidents as inc
    assert inc.lawsuit_prob_values(productive_hours=[44], pj_tenures=[], has_staff=True, below_min=1) > \
        inc.lawsuit_prob_values(productive_hours=[44], pj_tenures=[], has_staff=True) * 5


# ------------------------------------------------------------------ contratador: proposta, aprovação e recusa

def _employees(db, cid):
    db.expire_all()
    return list(db.scalars(select(Employee).where(Employee.company_id == cid, Employee.status == "ACTIVE")))


def test_propose_team_hires_nobody_until_approved_then_approves_with_commission(client, rich, db):
    cid = new_company(client, rich)
    hire_rec(client, rich, cid, "ELITE", max_salary="30000", schedule="5x2")
    cash0 = D(detail(client, rich, cid)["company"]["cash"])
    r = post(client, rich, cid, "propose-team", roles=[{"role": "cleaner", "count": 1}, {"role": "accountant", "count": 1}])
    assert r.status_code == 200, r.text
    prop = r.json()
    assert prop["kind"] == "PROPOSAL" and prop["status"] == "PENDING" and prop["proposal_id"]
    assert len(prop["hired"]) == 2
    sm = D(client.get(f"{C}/minimum-wage", headers=rich, params={"country": "BR"}).json()["monthly_brl"])
    for h in prop["hired"]:
        assert D(h["salary"]) >= mw.for_hours(sm, h["hours_week"])               # nunca abaixo do mínimo
        assert D(h["asking_salary"]) > 0 and h["over_budget"] == ""
    assert not _employees(db, cid) and D(detail(client, rich, cid)["company"]["cash"]) == cash0       # nada contratado/cobrado
    assert [p["proposal_id"] for p in detail(client, rich, cid)["recruiter"]["proposals"]] == [prop["proposal_id"]]
    ok = client.post(f"{C}/{cid}/recruiter/proposals/{prop['proposal_id']}/approve", headers=rich)
    assert ok.status_code == 200, ok.text
    out = ok.json()
    assert out["status"] == "APPROVED" and len(out["hired"]) == 2 and not out["skipped"]
    assert len(_employees(db, cid)) == 2
    assert D(detail(client, rich, cid)["company"]["cash"]) < cash0                                  # comissão cobrada
    assert detail(client, rich, cid)["recruiter"]["proposals"] == []
    again = client.post(f"{C}/{cid}/recruiter/proposals/{prop['proposal_id']}/approve", headers=rich)
    assert again.status_code == 200 and again.json()["replayed"] is True and len(_employees(db, cid)) == 2


def test_rejected_proposal_hires_and_charges_nothing(client, rich, db):
    cid = new_company(client, rich)
    hire_rec(client, rich, cid, "PRO", max_salary="30000")
    prop = post(client, rich, cid, "propose-mandatory").json()
    assert prop["status"] == "PENDING" and prop["hired"]
    cash0 = D(detail(client, rich, cid)["company"]["cash"])
    rej = client.post(f"{C}/{cid}/recruiter/proposals/{prop['proposal_id']}/reject", headers=rich)
    assert rej.status_code == 200 and rej.json()["status"] == "REJECTED"
    assert not _employees(db, cid) and D(detail(client, rich, cid)["company"]["cash"]) == cash0
    assert client.post(f"{C}/{cid}/recruiter/proposals/{prop['proposal_id']}/approve", headers=rich).status_code == 409


def test_proposal_shows_someone_even_when_nobody_fits_the_briefing(client, rich, db):
    cid = new_company(client, rich)
    hire_rec(client, rich, cid, "BASIC", max_salary="2000", schedule="5x2")          # teto irreal para um advogado
    prop = post(client, rich, cid, "propose-team", roles=[{"role": "lawyer", "count": 1}]).json()
    assert len(prop["hired"]) == 1 and not prop["skipped"]
    item = prop["hired"][0]
    assert item["over_budget"] and D(item["salary"]) > D("2000")                     # fora do briefing, sinalizado
    assert not _employees(db, cid)                                                   # e só o dono decide
    ok = client.post(f"{C}/{cid}/recruiter/proposals/{prop['proposal_id']}/approve", headers=rich)
    assert ok.status_code == 200 and len(ok.json()["hired"]) == 1


# ------------------------------------------------------------------ marketeiro, gerente, CEO e contratador: pessoas com nome, nível e salário negociado

def _staff_candidates(client, h, cid, kind):
    r = client.post(f"{C}/{cid}/staff/{kind}/candidates", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["candidates"]


def test_staff_candidates_have_names_levels_and_negotiable_salaries(client, rich):
    cid = new_company(client, rich)
    for kind in ("MARKETER", "MANAGER", "CEO", "RECRUITER"):
        cands = _staff_candidates(client, rich, cid, kind)
        assert {x["level"] for x in cands} == {"LOW", "MID", "HIGH"} and all(x["name"] and D(x["asking_salary"]) > 0 for x in cands)
        by = {lv: max(D(x["asking_salary"]) for x in cands if x["level"] == lv) for lv in ("LOW", "MID", "HIGH")}
        assert by["LOW"] < by["MID"] < by["HIGH"]                                   # proficiência maior pede mais
    assert _staff_candidates(client, rich, cid, "CEO") == _staff_candidates(client, rich, cid, "CEO")        # determinístico no mês


def test_staff_hire_negotiation_counter_refusal_and_named_aide(client, rich):
    cid = new_company(client, rich)
    cand = _staff_candidates(client, rich, cid, "MARKETER")[0]
    ask = D(cand["asking_salary"])
    body = {"candidate_id": cand["id"], "salary": str((ask * D("0.5")).quantize(D("1")))}
    low = client.post(f"{C}/{cid}/staff/MARKETER/hire", headers=rich, json=body).json()
    assert low["status"] == "REFUSED" and low["accepted"] is False                  # muito abaixo: recusa e some da lista do mês
    assert cand["id"] not in {x["id"] for x in _staff_candidates(client, rich, cid, "MARKETER")}
    assert detail(client, rich, cid)["aides"]["marketer"] is None
    cand = _staff_candidates(client, rich, cid, "MARKETER")[0]
    ask = D(cand["asking_salary"])
    mid = client.post(f"{C}/{cid}/staff/MARKETER/hire", headers=rich, json={"candidate_id": cand["id"], "salary": str((ask * D("0.85")).quantize(D("1")))}).json()
    assert mid["status"] in ("COUNTER", "ACCEPTED")
    if mid["status"] == "COUNTER":
        assert D(mid["counter_offer"]) < ask and detail(client, rich, cid)["aides"]["marketer"] is None
        ok = client.post(f"{C}/{cid}/staff/MARKETER/hire", headers=rich, json={"candidate_id": cand["id"], "salary": mid["counter_offer"]}).json()
        assert ok["status"] == "ACCEPTED"
    m = detail(client, rich, cid)["aides"]["marketer"]
    assert m["name"] == cand["name"] and m["level"] == cand["level"] and D(m["fee"]) <= ask       # fee = salário negociado
    assert client.post(f"{C}/{cid}/staff/MARKETER/hire", headers=rich, json={"candidate_id": "202601-MARKETER-LOW-0", "salary": "100"}).status_code == 400


def test_staff_salary_is_charged_at_month_close_and_ceo_is_hired_by_negotiation(client, rich, db):
    cid = new_company(client, rich, extra="600000")
    d = hire_staff(client, rich, cid, "CEO", "HIGH", salary="150000")
    assert d["aides"]["ceo"]["name"] and D(d["aides"]["ceo"]["fee"]) == D("150000.00")
    assert D(d["monthly_obligations"]) >= D("150000")
    assert close(client, rich).status_code == 200


# ------------------------------------------------------------------ o contratador também traz marketeiro e CEO

def test_recruiter_proposes_marketer_and_ceo_and_approval_hires_them(client, rich, db):
    cid = new_company(client, rich, extra="600000")
    hire_rec(client, rich, cid, "ELITE", max_salary="60000")
    prop = post(client, rich, cid, "propose-team", roles=[{"role": "AIDE:MARKETER", "count": 1}, {"role": "AIDE:CEO", "count": 1}]).json()
    assert prop["status"] == "PENDING" and {h["role"] for h in prop["hired"]} == {"AIDE:MARKETER", "AIDE:CEO"}
    assert all(h["name"] and h["aide"] and D(h["salary"]) > 0 for h in prop["hired"])
    d = detail(client, rich, cid)
    assert d["aides"]["marketer"] is None and d["aides"]["ceo"] is None                     # só depois da aprovação
    ok = client.post(f"{C}/{cid}/recruiter/proposals/{prop['proposal_id']}/approve", headers=rich).json()
    assert ok["status"] == "APPROVED" and len(ok["hired"]) == 2 and not ok["skipped"]
    d = detail(client, rich, cid)
    names = {h["role"]: h["name"] for h in prop["hired"]}
    assert d["aides"]["marketer"]["name"] == names["AIDE:MARKETER"] and d["aides"]["ceo"]["name"] == names["AIDE:CEO"]
    bad = post(client, rich, cid, "propose-team", roles=[{"role": "AIDE:MARKETER", "count": 2}])
    assert bad.status_code == 400
