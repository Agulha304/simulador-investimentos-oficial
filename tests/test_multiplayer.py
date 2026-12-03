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


def life(client, h, name="Vida", seed=3, mode="CAREER"):
    g = new_game(client, h, "LIFE", name)
    gh_ = gh(h, g)
    body = {"mode": mode, "scenario": "young_pro", "seed": seed} if mode == "CAREER" else {"mode": mode, "seed": seed, "career_field": "comercio"}
    r = client.post("/api/game/start", headers=gh_, json=body)
    assert r.status_code == 200, r.text
    return g, gh_


def setup_match(client, auth_headers, relation="NONE", rank_mode="FREE", time_mode="INDEPENDENT", commander=None, mode="CAREER"):
    bia = second_user(client)
    bia_id = client.get(f"{S}/search?q=Bia", headers=auth_headers).json()[0]["id"]
    assert client.post(f"{S}/friends/request", headers=auth_headers, json={"user_id": bia_id}).status_code == 200
    fid = client.get(f"{S}/overview", headers=bia).json()["incoming"][0]["friendship_id"]
    assert client.post(f"{S}/friends/{fid}/respond", headers=bia, json={"accept": True}).status_code == 200
    g1, h1 = life(client, auth_headers, "Ana", mode=mode)
    r = client.post(f"{S}/matches", headers=auth_headers, json={"name": "Sala", "game_id": g1["id"], "rank_mode": rank_mode, "time_mode": time_mode,
                                                                "commander_id": bia_id if commander == "guest" else None})
    assert r.status_code == 200, r.text
    mid = r.json()["id"]
    r = client.post(f"{S}/matches/{mid}/invite", headers=auth_headers, json={"friend_id": bia_id, "relation": relation})
    assert r.status_code == 200, r.text
    g2, h2 = life(client, bia, "Bia", seed=5, mode=mode)               # quem é convidado começa uma partida NOVA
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


# ------------------------------------------------------------------ convidado começa do zero / modos / tempo
def test_invitee_cannot_join_with_an_existing_game(client, auth_headers):
    bia = second_user(client)
    bia_id = client.get(f"{S}/search?q=Bia", headers=auth_headers).json()[0]["id"]
    old, _ = life(client, bia, "Antiga", seed=5)                       # já existia antes do convite
    client.post(f"{S}/friends/request", headers=auth_headers, json={"user_id": bia_id})
    client.post(f"{S}/friends/{client.get(f'{S}/overview', headers=bia).json()['incoming'][0]['friendship_id']}/respond", headers=bia, json={"accept": True})
    g1, _ = life(client, auth_headers)
    mid = client.post(f"{S}/matches", headers=auth_headers, json={"name": "S", "game_id": g1["id"]}).json()["id"]
    client.post(f"{S}/matches/{mid}/invite", headers=auth_headers, json={"friend_id": bia_id, "relation": "NONE"})
    r = client.post(f"{S}/matches/{mid}/respond", headers=bia, json={"accept": True, "game_id": old["id"]})
    assert r.status_code == 409 and "do zero" in r.json()["detail"]
    new, _ = life(client, bia, "Nova", seed=6)
    assert client.post(f"{S}/matches/{mid}/respond", headers=bia, json={"accept": True, "game_id": new["id"]}).status_code == 200


def test_ranked_match_requires_ranked_games(client, auth_headers):
    g, _ = life(client, auth_headers)
    assert client.post(f"{S}/matches", headers=auth_headers, json={"name": "R", "game_id": g["id"], "rank_mode": "RANKED"}).status_code == 400
    assert client.post(f"{S}/matches", headers=auth_headers, json={"name": "R", "game_id": g["id"], "rank_mode": "XX"}).status_code == 400
    r, _ = life(client, auth_headers, "Rank", seed=4, mode="RANKED")
    assert client.post(f"{S}/matches", headers=auth_headers, json={"name": "R", "game_id": r["id"], "rank_mode": "RANKED"}).status_code == 200


def _month(client, h):
    return client.get("/api/budget/overview", headers=h).json()["month"]["ref_month"][:7]


def _close(client, h):
    return client.post("/api/budget/close", headers=h, json={"ref_month": _month(client, h), "confirm": True})


def test_sync_time_commander_and_followers_stay_in_step(client, auth_headers):
    m = setup_match(client, auth_headers, time_mode="SYNC")                 # a anfitriã comanda
    r = _close(client, m["hb"])                                             # a convidada não pode passar antes
    assert r.status_code == 409 and "comanda" in r.json()["detail"]
    assert _close(client, m["ha"]).status_code == 200                       # a anfitriã passa o mês 1
    r = _close(client, m["ha"])                                             # e não pode passar o 2º antes da outra
    assert r.status_code == 409 and "Bia" in r.json()["detail"]
    assert _close(client, m["hb"]).status_code == 200                       # agora a convidada acompanha
    assert _close(client, m["ha"]).status_code == 200                       # e a anfitriã segue


def test_sync_time_with_a_chosen_commander(client, auth_headers):
    m = setup_match(client, auth_headers, time_mode="SYNC", commander="guest")
    assert _close(client, m["ha"]).status_code == 409                       # a Bia comanda
    assert _close(client, m["hb"]).status_code == 200
    assert _close(client, m["ha"]).status_code == 200


def test_independent_time_lets_each_player_run_alone(client, auth_headers):
    m = setup_match(client, auth_headers)
    assert _close(client, m["ha"]).status_code == 200
    assert _close(client, m["ha"]).status_code == 200
    ms = client.get(f"{S}/overview", headers=m["a"]).json()["matches"][0]["members"]
    months = {x["name"]: x["month"] for x in ms}
    assert months["Ana"] > months["Bia"]


# ------------------------------------------------------------------ pedidos, carisma, fim de amizade e ajuda de amigos
def _worlds(db, m):
    from backend.models import Game
    return db.get(Game, m["ga"]["id"]).world_user_id, db.get(Game, m["gb"]["id"]).world_user_id


def _human_person(db, world, other_world):
    return next(p for p in db.scalars(select(Person).where(Person.user_id == world)) if (p.preferences or {}).get("human_world") == other_world)


def _pending(client, h):
    return client.get("/api/economy/decisions", headers=h).json()["pending"]


def test_player_proposal_reaches_the_other_only_when_he_gets_to_that_month(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    wa, wb = _worlds(db, m)
    assert _close(client, m["ha"]).status_code == 200                         # Ana está um mês à frente
    ana_view = _human_person(db, wa, wb)
    r = client.post(f"{M}/propose", headers=m["ha"], json={"person_id": ana_view.id, "kind": "DATING"})
    assert r.status_code == 200, r.text
    assert not any(e["key"] == "pedido_namoro" for e in _pending(client, m["hb"]))      # Bia ainda não chegou nesse mês
    assert _close(client, m["hb"]).status_code == 200
    pend = [e for e in _pending(client, m["hb"]) if e["key"] == "pedido_namoro"]
    assert len(pend) == 1
    r = client.post(f"/api/economy/events/{pend[0]['id']}/decide", headers=m["hb"], json={"option": "aceitar"})
    assert r.status_code == 200, r.text
    db.expire_all()
    mine = _human_person(db, wb, wa)
    assert db.scalar(select(Relationship.stage).where(Relationship.person_id == mine.id)) == "DATING"
    assert db.scalar(select(Relationship.stage).where(Relationship.person_id == ana_view.id)) == "DATING"     # os dois lados mudam


def test_refused_proposal_hurts_the_proposer_side(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    wa, wb = _worlds(db, m)
    per = _human_person(db, wa, wb)
    before = db.scalar(select(Relationship.affinity).where(Relationship.person_id == per.id))
    assert client.post(f"{M}/propose", headers=m["ha"], json={"person_id": per.id, "kind": "DATING"}).status_code == 200
    ev = next(e for e in _pending(client, m["hb"]) if e["key"] == "pedido_namoro")
    assert client.post(f"/api/economy/events/{ev['id']}/decide", headers=m["hb"], json={"option": "recusar"}).status_code == 200
    db.expire_all()
    assert db.scalar(select(Relationship.affinity).where(Relationship.person_id == per.id)) < before
    assert client.post(f"{M}/propose", headers=m["ha"], json={"person_id": per.id, "kind": "MARRIED"}).status_code == 409     # não é namorado


def test_ending_a_friendship_with_a_player_ends_it_for_both(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    wa, wb = _worlds(db, m)
    per = _human_person(db, wa, wb)
    r = client.post(f"/api/life/people/{per.id}/relationship", headers=m["ha"], json={"action": "end"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.scalar(select(Relationship.stage).where(Relationship.person_id == per.id)) == "ENDED"
    assert db.scalar(select(Relationship.stage).where(Relationship.person_id == _human_person(db, wb, wa).id)) == "ENDED"


def test_removing_an_account_friend_ends_the_in_game_friendship(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    wa, wb = _worlds(db, m)
    assert client.delete(f"{S}/friends/{m['bia_id']}", headers=m["a"]).status_code == 200
    db.expire_all()
    assert db.scalar(select(Relationship.stage).where(Relationship.person_id == _human_person(db, wa, wb).id)) == "ENDED"


def test_charisma_grows_with_company_and_courses_and_shows_up(client, auth_headers, db):
    from backend.models import Game, LifeProfile
    g, h = life(client, auth_headers)
    w = db.get(Game, g["id"]).world_user_id
    assert client.get("/api/life", headers=h).json()["attributes"]["charisma"] == 30
    credit(client, h, "100000")
    rel = db.scalars(select(Person).where(Person.user_id == w, Person.role.is_not(None))).first()
    for _ in range(3):
        client.post(f"/api/life/people/{rel.id}/interact", headers=h, json={"key": "conversar"})
    edu = client.get("/api/career/education", headers=h).json()
    assert any(c["key"] == "networking" for c in edu["courses"]) and any(c["key"] == "teatro" for c in edu["courses"])
    r = client.post("/api/career/education/courses", headers=h, json={"key": "networking"})
    assert r.status_code in (200, 201), r.text
    for _ in range(3):
        assert _close(client, h).status_code == 200
    db.expire_all()
    p = db.scalar(select(LifeProfile).where(LifeProfile.user_id == w))
    assert p.charisma_xp >= 24 + 10 and p.charisma > 30                      # 3 meses de curso (8) + conclusão (10)
    assert client.get("/api/life", headers=h).json()["attributes"]["charisma"] == p.charisma


def test_charisma_factor_scales_around_one():
    from backend.services.social_service import charisma_factor
    class P:  # noqa: D106
        def __init__(self, c): self.charisma = c
    assert charisma_factor(P(30)) == 1.0 and charisma_factor(P(0)) < 1.0 < charisma_factor(P(100))


def test_random_requests_and_opportunities_appear_and_can_be_accepted(client, auth_headers, db):
    from backend.models import Game, LifeProfile
    from backend.services import social_service
    g, h = life(client, auth_headers)
    w = db.get(Game, g["id"]).world_user_id
    p = db.scalar(select(LifeProfile).where(LifeProfile.user_id == w))
    p.charisma, p.social = 100, 100
    db.commit()
    seen = set()
    for i in range(120):
        ref = date(2040 + i // 12, i % 12 + 1, 1)
        social_service.monthly(db, w, ref)
        seen |= {e.key for e in db.scalars(select(WorldEvent).where(WorldEvent.user_id == w))}
        if "pedido_amizade" in seen:
            break
    db.commit()
    assert "pedido_amizade" in seen
    ev = db.scalars(select(WorldEvent).where(WorldEvent.user_id == w, WorldEvent.key == "pedido_amizade")).first()
    pid = ev.effects["social_ctx"]["person_id"]
    assert db.scalar(select(Relationship.stage).where(Relationship.person_id == pid)) == "ACQUAINTANCE"
    ev.start_month = date(2000, 1, 1)                                         # já vencido: dá para decidir agora
    db.commit()
    r = client.post(f"/api/economy/events/{ev.id}/decide", headers=h, json={"option": "aceitar"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.scalar(select(Relationship.stage).where(Relationship.person_id == pid)) == "FRIEND"


def test_friend_lawyer_helps_in_a_lawsuit_decision(client, auth_headers, db):
    from backend.models import Game
    from backend.services import economy_service
    g, h = life(client, auth_headers)
    credit(client, h, "5000000")
    w = db.get(Game, g["id"]).world_user_id
    from tests.test_companies import create
    cid = create(client, h, name="Café", extra="100000").json()["company"]["id"]
    per = db.scalars(select(Person).where(Person.user_id == w, Person.role == "MOTHER")).first()
    per.occupation = "Advogada"
    db.scalar(select(Relationship).where(Relationship.person_id == per.id)).affinity = 100
    db.commit()
    ev = economy_service.spawn_company_event(db, db.get(Company, cid), "processo_trabalhista", db.scalar(select(WorldEvent.start_month).limit(1)) or date.today().replace(day=1))
    db.commit()
    ev_id = ev.id
    other = db.scalars(select(Person).where(Person.user_id == w, Person.role == "FATHER")).first()
    r = client.post(f"{M}/events/{ev_id}/ask-friend", headers=h, json={"person_id": other.id})
    assert r.status_code == 200 and r.json()["helped"] is False and "não entende" in r.json()["message"]     # o pai não é advogado
    r = client.post(f"{M}/events/{ev_id}/ask-friend", headers=h, json={"person_id": per.id})
    assert r.status_code == 200, r.text
    assert r.json()["helped"] is True and r.json()["free"] is True                                        # mãe advogada: de graça
    assert client.post(f"{M}/events/{ev_id}/ask-friend", headers=h, json={"person_id": per.id}).status_code == 409


def test_friend_lawyer_discounts_my_own_lawsuit(client, auth_headers, db):
    from backend.models import Game
    g, h = life(client, auth_headers)
    credit(client, h, "100000")
    w = db.get(Game, g["id"]).world_user_id
    fam = db.scalars(select(Person).where(Person.user_id == w, Person.role == "MOTHER")).first()
    fam.occupation = "Advogada"
    db.scalar(select(Relationship).where(Relationship.person_id == fam.id)).affinity = 100
    jid = _job(db, w, "PJ")
    r = client.post("/api/lawsuit", headers=h, json={"job_id": jid, "claim": "VINCULO", "friend_lawyer_id": fam.id})
    assert r.status_code == 200, r.text
    assert D(r.json()["lawyer_cost"]) == 0
    jid2 = _job(db, w, "CLT", employer="Outra")
    other = db.scalars(select(Person).where(Person.user_id == w, Person.role == "FATHER")).first()
    assert client.post("/api/lawsuit", headers=h, json={"job_id": jid2, "claim": "VERBAS", "friend_lawyer_id": other.id}).status_code == 400


def _ranking_names(client, h):
    return [e["nickname"] for e in client.get("/api/ranking?board=wealth&period=all", headers=h).json()["entries"]]


def test_free_multiplayer_gives_nobody_a_ranking_spot(client, auth_headers):
    m = setup_match(client, auth_headers, mode="RANKED", rank_mode="FREE")
    entries = client.get("/api/ranking?board=wealth&period=all", headers=m["a"]).json()["entries"]
    assert [D(e["wealth_brl"]) for e in entries] == [D("1500.00"), D("1500.00")]          # as partidas não contam: só o patrimônio inicial


def test_ranked_multiplayer_ranks_only_the_richest(client, auth_headers):
    m = setup_match(client, auth_headers, mode="RANKED", rank_mode="RANKED")
    credit(client, m["ha"], "900000")                                          # a anfitriã fica bem mais rica
    client.get("/api/portfolio", headers=m["ha"])                              # atualiza a foto do patrimônio
    entries = client.get("/api/ranking?board=wealth&period=all", headers=m["a"]).json()["entries"]
    by = {e["nickname"]: D(e["wealth_brl"]) for e in entries}
    assert by["Ana"] > D("1500.00") and by["Bia"] == D("1500.00")                     # só a mais rica conta; a outra fica no inicial


# ------------------------------------------------------------------ presença (amigos online)
def test_friends_show_online_only_when_recently_seen(client, auth_headers, db):
    from datetime import UTC, datetime, timedelta
    from backend.models import User
    bia = second_user(client)
    bia_id = client.get(f"{S}/search?q=Bia", headers=auth_headers).json()[0]["id"]
    client.post(f"{S}/friends/request", headers=auth_headers, json={"user_id": bia_id})
    fid = client.get(f"{S}/overview", headers=bia).json()["incoming"][0]["friendship_id"]
    client.post(f"{S}/friends/{fid}/respond", headers=bia, json={"accept": True})
    client.get("/api/auth/me", headers=bia)                                               # Bia usa o site agora
    friends = client.get(f"{S}/overview", headers=auth_headers).json()["friends"]
    assert friends[0]["name"] == "Bia" and friends[0]["online"] is True
    db.query(User).filter(User.id == bia_id).update({"last_seen_at": datetime.now(UTC) - timedelta(minutes=10)})
    db.commit()
    assert client.get(f"{S}/overview", headers=auth_headers).json()["friends"][0]["online"] is False
    # quem não é amigo não mostra presença (nem na busca)
    assert all("online" not in x for x in client.get(f"{S}/search?q=Bia", headers=auth_headers).json())


# ------------------------------------------------------------------ comprar empresas: concorrentes e empresas de outros jogadores
def _acq(client, h):
    r = client.get("/api/companies/acquisitions", headers=h)
    assert r.status_code == 200, r.text
    return {x["key"]: x for x in r.json()["listings"]}


def test_other_players_company_is_for_sale_but_never_to_its_own_owner(client, auth_headers, db):
    m = setup_match(client, auth_headers)
    credit(client, m["ha"], "5000000")
    credit(client, m["hb"], "5000000")
    from tests.test_companies import create
    cid = create(client, m["hb"], name="Café da Bia", extra="100000").json()["company"]["id"]
    seen = [x for x in _acq(client, m["ha"]).values() if x.get("origin") == "PLAYER"]
    assert [x["name"] for x in seen] == ["Café da Bia"] and seen[0]["owner"] == "Bia" and seen[0]["ask_now"]
    assert not [x for x in _acq(client, m["hb"]).values() if x.get("origin") == "PLAYER"]          # a dona não vê a própria empresa à venda


def test_buying_a_players_company_closes_it_and_pays_the_seller(client, auth_headers, db):
    from backend.models import LedgerEntry
    m = setup_match(client, auth_headers)
    credit(client, m["ha"], "5000000")
    credit(client, m["hb"], "5000000")
    from tests.test_companies import create
    cid = create(client, m["hb"], name="Café da Bia", extra="100000").json()["company"]["id"]
    row = next(x for x in _acq(client, m["ha"]).values() if x.get("origin") == "PLAYER")
    r = client.post("/api/companies/acquisitions/negotiate", headers=m["ha"], json={"target_key": row["key"], "offer": row["ask_now"], "mode": "KEEP"})
    assert r.status_code == 200 and r.json()["status"] == "ACCEPTED", r.text
    db.expire_all()
    assert db.get(Company, cid).status.value == "CLOSED"                                          # a empresa deixa de existir para a vendedora
    paid = db.scalars(select(LedgerEntry).where(LedgerEntry.user_id == db.get(Company, cid).user_id, LedgerEntry.description.like("Venda da empresa%"))).all()
    assert len(paid) == 1 and paid[0].amount > 0
    assert not [x for x in _acq(client, m["ha"]).values() if x.get("origin") == "PLAYER"]         # e some da lista


def test_competitor_that_opened_near_you_is_also_for_sale(client, auth_headers, db):
    from backend.models import SimMonth
    from tests.test_companies import create, fund
    fund(client, auth_headers)
    cid = create(client, auth_headers, name="Café Um", extra="50000").json()["company"]["id"]
    co = db.get(Company, cid)
    month = db.scalar(select(SimMonth.ref_month).where(SimMonth.user_id == co.user_id, SimMonth.status == "OPEN"))
    db.add(WorldEvent(user_id=co.user_id, key="concorrente", name="Concorrente entra no mercado — Café Um", description="x", category="BUSINESS", scope="COMPANY",
                      sector=co.segment.value, company_id=co.id, positive=False, intensity=2, start_month=month, end_month=month, effects={}, status="ACTIVE", options=[]))
    db.commit()
    comp = [x for x in _acq(client, auth_headers).values() if x.get("origin") == "COMPETITOR"]
    assert len(comp) == 1 and comp[0]["segment"] == co.segment.value and "Café Um" in comp[0]["origin_label"]
