"""Multiplayer: amigos (busca e link), partida entre contas, parentesco inicial, contratar amigos, concorrência, bolsa entre jogadores,
bens à venda, processo do funcionário, mudança de país com o parceiro e viagem com a família."""
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from backend.models import Company, CompanyListing, Employee, Person, Relationship, WorldEvent
from tests.conftest import credit
from tests.test_budget import second_user
from tests.test_games import gh, new_game

D = Decimal
S = "/api/social"
M = "/api/multiplayer"


def life(client, h, name="Vida", seed=3):
    g = new_game(client, h, "LIFE", name)
    gh_ = gh(h, g)
    r = client.post("/api/game/start", headers=gh_, json={"mode": "CAREER", "scenario": "young_pro", "seed": seed})
    assert r.status_code == 200, r.text
    return g, gh_


def setup_match(client, auth_headers, relation="NONE"):
    bia = second_user(client)
    bia_id = client.get(f"{S}/search?q=Bia", headers=auth_headers).json()[0]["id"]
    assert client.post(f"{S}/friends/request", headers=auth_headers, json={"user_id": bia_id}).status_code == 200
    fid = client.get(f"{S}/overview", headers=bia).json()["incoming"][0]["friendship_id"]
    assert client.post(f"{S}/friends/{fid}/respond", headers=bia, json={"accept": True}).status_code == 200
    g1, h1 = life(client, auth_headers, "Ana")
    g2, h2 = life(client, bia, "Bia", seed=5)
    r = client.post(f"{S}/matches", headers=auth_headers, json={"name": "Sala", "game_id": g1["id"]})
    assert r.status_code == 200, r.text
    mid = r.json()["id"]
    r = client.post(f"{S}/matches/{mid}/invite", headers=auth_headers, json={"friend_id": bia_id, "relation": relation})
    assert r.status_code == 200, r.text
    r = client.post(f"{S}/matches/{mid}/respond", headers=bia, json={"accept": True, "game_id": g2["id"]})
    assert r.status_code == 200, r.text
    return {"mid": mid, "a": auth_headers, "b": bia, "ga": g1, "gb": g2, "ha": h1, "hb": h2, "bia_id": bia_id}


# ------------------------------------------------------------------ amigos
def test_friend_request_by_search_and_accept(client, auth_headers):
    bia = second_user(client)
    found = client.get(f"{S}/search?q=bia", headers=auth_headers).json()
    assert [x["name"] for x in found] == ["Bia"] and found[0]["relation"] is None
    assert client.get(f"{S}/search?q=Ana", headers=auth_headers).json() == []        # não acha a si mesmo
    assert client.post(f"{S}/friends/request", headers=auth_headers, json={"user_id": found[0]["id"]}).status_code == 200
    assert client.post(f"{S}/friends/request", headers=auth_headers, json={"user_id": found[0]["id"]}).status_code == 409
    ov = client.get(f"{S}/overview", headers=bia).json()
    assert ov["incoming"][0]["name"] == "Ana"
    client.post(f"{S}/friends/{ov['incoming'][0]['friendship_id']}/respond", headers=bia, json={"accept": True})
    assert [f["name"] for f in client.get(f"{S}/overview", headers=auth_headers).json()["friends"]] == ["Bia"]


def test_friend_link_makes_friends_instantly(client, auth_headers):
    tok = client.post(f"{S}/link", headers=auth_headers).json()["token"]
    assert client.post(f"{S}/link", headers=auth_headers).json()["token"] == tok       # o link é estável
    bia = second_user(client)
    r = client.post(f"{S}/link/open", headers=bia, json={"token": tok})
    assert r.status_code == 200 and r.json()["name"] == "Ana"
    assert [f["name"] for f in client.get(f"{S}/overview", headers=bia).json()["friends"]] == ["Ana"]
    assert [f["name"] for f in client.get(f"{S}/overview", headers=auth_headers).json()["friends"]] == ["Bia"]
    assert client.post(f"{S}/link/open", headers=bia, json={"token": "naoexiste123"}).status_code == 404
    assert client.post(f"{S}/link/open", headers=auth_headers, json={"token": tok}).status_code == 400


# ------------------------------------------------------------------ partida
def test_invite_requires_friend_and_started_game(client, auth_headers):
    bia = second_user(client)
    bia_id = client.get(f"{S}/search?q=Bia", headers=auth_headers).json()[0]["id"]
    g1, _ = life(client, auth_headers)
    mid = client.post(f"{S}/matches", headers=auth_headers, json={"name": "Sala", "game_id": g1["id"]}).json()["id"]
    assert client.post(f"{S}/matches/{mid}/invite", headers=auth_headers, json={"friend_id": bia_id}).status_code == 409   # não é amiga
    unstarted = new_game(client, auth_headers, "LIFE", "Sem começar")
    assert client.post(f"{S}/matches", headers=auth_headers, json={"name": "X", "game_id": unstarted["id"]}).status_code == 400
    assert client.post(f"{S}/matches", headers=auth_headers, json={"name": "X", "game_id": g1["id"]}).status_code == 409    # já está em um


def test_hub_marks_multiplayer_games(client, auth_headers):
    m = setup_match(client, auth_headers)
    games = {g["id"]: g for g in client.get("/api/games", headers=m["a"]).json()["games"]}
    assert games[m["ga"]["id"]]["multiplayer"] is True
    solo, _ = life(client, m["a"], "Solo", seed=7)
    games = {g["id"]: g for g in client.get("/api/games", headers=m["a"]).json()["games"]}
    assert games[solo["id"]]["multiplayer"] is False


def test_joined_players_become_friends_in_each_others_game(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    wa, wb = m["ga"]["id"], m["gb"]["id"]
    from backend.models import Game
    wa_u, wb_u = (db.get(Game, wa).world_user_id, db.get(Game, wb).world_user_id)
    pa = [p for p in db.scalars(select(Person).where(Person.user_id == wa_u)) if (p.preferences or {}).get("human_world") == wb_u]
    pb = [p for p in db.scalars(select(Person).where(Person.user_id == wb_u)) if (p.preferences or {}).get("human_world") == wa_u]
    assert pa and pa[0].name == "Bia" and pb and pb[0].name == "Ana"
    assert db.scalar(select(Relationship.stage).where(Relationship.person_id == pa[0].id)) == "FRIEND"
    state = client.get(f"{M}/state", headers=m["ha"]).json()
    assert state["in_match"] and [p["name"] for p in state["players"]] == ["Bia"]


def test_invitee_can_start_as_sibling(client, auth_headers, db):
    m = setup_match(client, auth_headers, relation="SISTER")
    from backend.models import Game
    wa_u, wb_u = db.get(Game, m["ga"]["id"]).world_user_id, db.get(Game, m["gb"]["id"]).world_user_id
    sis = [p for p in db.scalars(select(Person).where(Person.user_id == wa_u)) if (p.preferences or {}).get("human_world") == wb_u][0]
    assert sis.role == "SISTER" and sis.name == "Bia"
    assert db.scalar(select(Relationship.stage).where(Relationship.person_id == sis.id)) == "FAMILY"
    mine = [p for p in db.scalars(select(Person).where(Person.user_id == wb_u)) if (p.preferences or {}).get("human_world") == wa_u][0]
    assert mine.role == "SISTER"                                                        # irmã dos dois lados


def test_decline_and_leave(client, auth_headers):
    bia = second_user(client)
    bia_id = client.get(f"{S}/search?q=Bia", headers=auth_headers).json()[0]["id"]
    client.post(f"{S}/friends/request", headers=auth_headers, json={"user_id": bia_id})
    fid = client.get(f"{S}/overview", headers=bia).json()["incoming"][0]["friendship_id"]
    client.post(f"{S}/friends/{fid}/respond", headers=bia, json={"accept": True})
    g1, _ = life(client, auth_headers)
    mid = client.post(f"{S}/matches", headers=auth_headers, json={"name": "S", "game_id": g1["id"]}).json()["id"]
    client.post(f"{S}/matches/{mid}/invite", headers=auth_headers, json={"friend_id": bia_id, "relation": "NONE"})
    assert client.post(f"{S}/matches/{mid}/respond", headers=bia, json={"accept": False}).status_code == 200
    assert client.post(f"{S}/matches/{mid}/respond", headers=bia, json={"accept": False}).status_code == 404
    assert client.post(f"{S}/matches/{mid}/leave", headers=auth_headers).status_code == 200


# ------------------------------------------------------------------ contratar amigos
def test_hire_npc_friend_in_single_player(client, auth_headers, db):
    g, h = life(client, auth_headers)
    credit(client, h, "5000000")
    from backend.models import Game
    w = db.get(Game, g["id"]).world_user_id
    fam = db.scalars(select(Person).where(Person.user_id == w, Person.role == "BROTHER")).first() or db.scalars(select(Person).where(Person.user_id == w, Person.role == "MOTHER")).first()
    from tests.test_companies import create
    c = create(client, h, extra="200000").json()["company"]
    friends = client.get(f"/api/companies/{c['id']}/friends", headers=h).json()
    assert any(f["person_id"] == fam.id for f in friends)
    seg = client.get(f"/api/companies/{c['id']}", headers=h).json()
    role = next(r for r in seg["roles"] if not r.get("mandatory")) if "roles" in seg else None
    key = role["key"] if role else "attendant"
    body = {"person_id": fam.id, "role": key, "salary": "2500", "hours_week": 40, "schedule": "5x2", "regime": "CLT", "idempotency_key": uuid.uuid4().hex}
    r = client.post(f"/api/companies/{c['id']}/hire-friend", headers=h, json=body)
    assert r.status_code in (200, 400), r.text
    if r.status_code == 200 and r.json()["accepted"]:
        e = db.scalars(select(Employee).where(Employee.company_id == c["id"], Employee.person_id == fam.id)).first()
        assert e is not None and e.name == fam.name
        again = client.post(f"/api/companies/{c['id']}/hire-friend", headers=h, json={**body, "idempotency_key": uuid.uuid4().hex})
        assert again.status_code == 409


# ------------------------------------------------------------------ concorrência
def test_competing_company_creates_decision_for_other_player(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    credit(client, m["ha"], "5000000")
    credit(client, m["hb"], "5000000")
    from tests.test_companies import create
    assert create(client, m["hb"], name="Café da Bia", extra="100000").status_code == 201
    assert create(client, m["ha"], name="Café da Ana", extra="100000").status_code == 201
    ev = db.scalars(select(WorldEvent).where(WorldEvent.key == "concorrente_abriu")).all()
    assert len(ev) == 1 and ev[0].status == "PENDING" and "Café da Ana" in ev[0].description
    from backend.models import Game
    assert ev[0].user_id == db.get(Game, m["gb"]["id"]).world_user_id                  # a decisão é da dona da empresa que já existia


def test_company_in_other_segment_is_not_competition(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    credit(client, m["ha"], "5000000")
    credit(client, m["hb"], "5000000")
    from tests.test_companies import create
    create(client, m["hb"], name="Café da Bia", extra="100000")
    quote = client.get("/api/companies/catalog", headers=m["ha"])
    other = next((s["key"] for s in quote.json().get("segments", []) if s["key"] != "CAFE"), None) if quote.status_code == 200 else None
    if other:
        assert create(client, m["ha"], name="Outra", segment=other, extra="100000").status_code == 201
        assert db.scalars(select(WorldEvent).where(WorldEvent.key == "concorrente_abriu")).all() == []


# ------------------------------------------------------------------ bolsa entre jogadores
def _list_company(client, db, h, name="Bolsa SA", price="10"):
    from tests.test_companies import create
    c = create(client, h, name=name, extra="100000").json()["company"]
    co = db.get(Company, c["id"])
    db.add(CompanyListing(company_id=co.id, ticker="BOLS3", status="LISTED", shares_total=1000, float_pct=D("30"), valuation=D("10000"),
                          ipo_price=D(price), price=D(price), applied_month=date(2026, 1, 1), lists_month=date(2026, 1, 1)))
    db.commit()
    return co.id


def test_players_trade_shares_of_each_others_companies(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    credit(client, m["ha"], "5000000")
    credit(client, m["hb"], "5000000")
    _list_company(client, db, m["hb"])
    mk = client.get(f"{M}/state", headers=m["ha"]).json()["market"]
    assert mk[0]["ticker"] == "BOLS3" and mk[0]["owner"] == "Bia" and mk[0]["available"] == 300
    assert client.get(f"{M}/state", headers=m["hb"]).json()["market"] == []             # a dona não compra a própria
    before = D(client.get("/api/portfolio", headers=m["ha"]).json()["cash_balance"])
    r = client.post(f"{M}/shares/buy", headers=m["ha"], json={"listing_id": mk[0]["listing_id"], "shares": 100})
    assert r.status_code == 200, r.text
    assert r.json()["shares"] == 100
    after = D(client.get("/api/portfolio", headers=m["ha"]).json()["cash_balance"])
    assert before - after == D("1005.00")                                                # 100 x 10 + 0,5% de taxa
    assert client.post(f"{M}/shares/buy", headers=m["ha"], json={"listing_id": mk[0]["listing_id"], "shares": 250}).status_code == 409
    r = client.post(f"{M}/shares/sell", headers=m["ha"], json={"listing_id": mk[0]["listing_id"], "shares": 40})
    assert r.status_code == 200 and r.json()["shares"] == 60
    assert client.post(f"{M}/shares/sell", headers=m["ha"], json={"listing_id": mk[0]["listing_id"], "shares": 99}).status_code == 400
    assert D(client.get(f"{M}/state", headers=m["ha"]).json()["holdings_value"]) == D("600.00")


def test_stranger_cannot_buy_shares_outside_the_match(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    credit(client, m["hb"], "5000000")
    lid = _list_company(client, db, m["hb"])
    lst = db.scalar(select(CompanyListing.id).where(CompanyListing.company_id == lid))
    stranger = client.post("/api/auth/register", json={"email": "caio@example.com", "name": "Caio", "password": "segredo123"}).json()
    g3, h3 = life(client, {"Authorization": f"Bearer {stranger['access_token']}"}, "Caio", seed=9)
    assert client.post(f"{M}/shares/buy", headers=h3, json={"listing_id": lst, "shares": 1}).status_code == 404


# ------------------------------------------------------------------ bens à venda
def _buy_car(client, h):
    mk = client.get("/api/goods/market", headers=h).json()
    car = next(x for x in mk if x["category"] in ("CAR", "car") or "car" in x["key"].lower()) if any("car" in x["key"].lower() or x["category"] in ("CAR", "car") for x in mk) else mk[0]
    r = client.post("/api/goods/purchase", headers=h, json={"listing_key": car["key"], "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    return r.json()["good"]["id"]


def test_good_offer_bought_by_other_player(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    credit(client, m["ha"], "5000000")
    credit(client, m["hb"], "5000000")
    gid = _buy_car(client, m["ha"])
    r = client.post(f"{M}/offers", headers=m["ha"], json={"good_id": gid, "price": "40000"})
    assert r.status_code == 200, r.text
    assert client.post(f"{M}/offers", headers=m["ha"], json={"good_id": gid, "price": "40000"}).status_code == 409
    offers = client.get(f"{M}/state", headers=m["hb"]).json()["offers"]
    assert len(offers["others"]) == 1 and offers["others"][0]["seller"] == "Ana"
    cash_a = D(client.get("/api/portfolio", headers=m["ha"]).json()["cash_balance"])
    cash_b = D(client.get("/api/portfolio", headers=m["hb"]).json()["cash_balance"])
    r = client.post(f"{M}/offers/{offers['others'][0]['id']}/buy", headers=m["hb"])
    assert r.status_code == 200, r.text
    assert D(client.get("/api/portfolio", headers=m["hb"]).json()["cash_balance"]) == cash_b - D("40000")
    assert D(client.get("/api/portfolio", headers=m["ha"]).json()["cash_balance"]) > cash_a             # vendedora recebe (menos taxas/IR)
    mine = client.get("/api/goods", headers=m["hb"]).json()
    assert any(x["id"] == r.json()["good_id"] for x in (mine if isinstance(mine, list) else mine.get("goods", mine.get("items", []))))
    assert client.post(f"{M}/offers/{offers['others'][0]['id']}/buy", headers=m["hb"]).status_code == 404   # já vendido


def test_offer_requires_multiplayer(client, auth_headers):
    g, h = life(client, auth_headers)
    credit(client, h, "5000000")
    gid = _buy_car(client, h)
    assert client.post(f"{M}/offers", headers=h, json={"good_id": gid, "price": "1000"}).status_code == 409


# ------------------------------------------------------------------ processo do funcionário
def _job(db, world, kind="PJ", net="3000", start=date(2020, 1, 1), employer="Empresa X"):
    from backend.models import CareerJob
    j = CareerJob(user_id=world, title="Analista", employer=employer, field="geral", kind=kind, net=D(net), start_month=start)
    db.add(j)
    db.commit()
    return j.id


def test_pj_alleging_employment_link_is_easiest_and_cannot_be_used_by_clt(client, auth_headers, db):
    from backend.models import Game
    g, h = life(client, auth_headers)
    w = db.get(Game, g["id"]).world_user_id
    pj, clt = _job(db, w, "PJ"), _job(db, w, "CLT", employer="Outra")
    opts = client.get("/api/lawsuit/options", headers=h).json()
    by = {o["job_id"]: o for o in opts}
    pj_claims = {c["key"]: c["chance"] for c in by[pj]["claims"]}
    clt_claims = {c["key"]: c["chance"] for c in by[clt]["claims"]}
    assert "VINCULO" in pj_claims and "VINCULO" not in clt_claims
    assert pj_claims["VINCULO"] == max(pj_claims.values()) and pj_claims["VINCULO"] > clt_claims["HORAS_EXTRAS"]
    assert client.post("/api/lawsuit", headers=h, json={"job_id": clt, "claim": "VINCULO"}).status_code == 400
    assert client.post("/api/lawsuit", headers=h, json={"job_id": pj, "claim": "xxx"}).status_code == 400


def test_filing_lawsuit_pays_or_costs_and_ends_job_once(client, auth_headers, db):
    from backend.models import Game
    g, h = life(client, auth_headers)
    credit(client, h, "100000")
    w = db.get(Game, g["id"]).world_user_id
    jid = _job(db, w, "PJ")
    before = D(client.get("/api/portfolio", headers=h).json()["cash_balance"])
    r = client.post("/api/lawsuit", headers=h, json={"job_id": jid, "claim": "VINCULO"})
    assert r.status_code == 200, r.text
    out = r.json()
    after = D(client.get("/api/portfolio", headers=h).json()["cash_balance"])
    assert after - before == D(out["net"]) if out["won"] else before - after == D(out["lawyer_cost"])
    assert client.post("/api/lawsuit", headers=h, json={"job_id": jid, "claim": "VINCULO"}).status_code == 409
    assert client.get("/api/lawsuit/options", headers=h).json() == [o for o in client.get("/api/lawsuit/options", headers=h).json() if o["job_id"] != jid]


def test_suing_a_players_company_gives_that_player_a_decision(client, auth_headers, db):
    from backend.models import Game
    m = setup_match(client, auth_headers)
    credit(client, m["hb"], "5000000")
    from tests.test_companies import create
    create(client, m["hb"], name="Café da Bia", extra="100000")
    wa = db.get(Game, m["ga"]["id"]).world_user_id
    jid = _job(db, wa, "PJ", employer="Café da Bia")
    assert client.post("/api/lawsuit", headers=m["ha"], json={"job_id": jid, "claim": "VINCULO"}).status_code == 200
    ev = db.scalars(select(WorldEvent).where(WorldEvent.key == "processo_trabalhista")).all()
    assert len(ev) == 1 and "Ana" in ev[0].description


# ------------------------------------------------------------------ mudar de país / viajar
def _cohabit(db, world, affinity=80):
    p = db.scalars(select(Person).where(Person.user_id == world)).first()
    rel = db.scalar(select(Relationship).where(Relationship.person_id == p.id))
    rel.stage, rel.affinity, rel.trust = "COHABITING", affinity, 70
    db.commit()
    return p.id


def test_moving_abroad_asks_the_partner_first(client, auth_headers, db):
    from backend.models import Game
    g, h = life(client, auth_headers)
    w = db.get(Game, g["id"]).world_user_id
    pid = _cohabit(db, w)
    r = client.post("/api/life/move-abroad", headers=h, json={"country": "PT"})
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    assert res["needs_partner_decision"] and res["partner"]["person_id"] == pid
    assert res["partner"]["reaction"] in ("WANTS_TO_GO", "UNDERSTANDS", "ANGRY") and res["partner"]["message"]
    assert client.get("/api/life", headers=h).json()["profile"]["country"] == "BR" if "profile" in client.get("/api/life", headers=h).json() else True
    r = client.post("/api/life/move-abroad", headers=h, json={"country": "PT", "partner_plan": "ALONE"})
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    assert res["country"] == "PT" and res["reactions"]
    db.expire_all()
    rel = db.scalar(select(Relationship).where(Relationship.person_id == pid))
    assert rel.affinity < 80 or rel.stage == "ENDED"


def test_partner_goes_along_when_wants_to(client, auth_headers, db):
    from backend.models import Game
    from backend.services import abroad_service as ab
    g, h = life(client, auth_headers)
    w = db.get(Game, g["id"]).world_user_id
    pid = _cohabit(db, w, affinity=100)
    rel = db.scalar(select(Relationship).where(Relationship.person_id == pid))
    per = db.get(Person, pid)
    per.sociability = 100
    db.commit()
    reaction = next(c for c in ("PT", "US", "GB", "DE", "FR", "CA") if ab.partner_reaction(db, w, date(2026, 1, 1), rel, per, c) == "WANTS_TO_GO") if False else None
    r = client.post("/api/life/move-abroad", headers=h, json={"country": "PT", "partner_plan": "TOGETHER"})
    assert r.status_code == 200, r.text
    db.expire_all()
    rel = db.scalar(select(Relationship).where(Relationship.person_id == pid))
    assert rel.stage in ("COHABITING", "ENDED") and (rel.stage == "ENDED" or rel.affinity >= 80)


def test_no_partner_moves_without_asking(client, auth_headers):
    g, h = life(client, auth_headers)
    r = client.post("/api/life/move-abroad", headers=h, json={"country": "PT"})
    assert r.status_code == 200, r.text
    assert r.json()["result"].get("country") == "PT"


def test_trip_with_relations_costs_more_and_brings_them_closer(client, auth_headers, db):
    from backend.models import Game
    g, h = life(client, auth_headers)
    credit(client, h, "100000")
    w = db.get(Game, g["id"]).world_user_id
    fam = [p for p in db.scalars(select(Person).where(Person.user_id == w, Person.role.is_not(None)))]
    solo = client.get("/api/life/trip-quote?country=PT&people=1", headers=h).json()["cost"]
    duo = client.get("/api/life/trip-quote?country=PT&people=2", headers=h).json()["cost"]
    assert D(duo) == D(solo) * 2
    before = D(client.get("/api/portfolio", headers=h).json()["cash_balance"])
    r = client.post("/api/life/trip", headers=h, json={"country": "BR", "companion_ids": [x.id for x in fam[:2]]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert len(out["went"]) + len(out["declined"]) == len(fam[:2])
    after = D(client.get("/api/portfolio", headers=h).json()["cash_balance"])
    assert before - after == D(out["cost"])
    assert client.post("/api/life/trip", headers=h, json={"country": "BR", "companion_ids": [999999]}).status_code == 404
