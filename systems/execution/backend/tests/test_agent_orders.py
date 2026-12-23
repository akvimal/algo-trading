"""The watch job's paper orders (api/routes/agent_orders.py) and the read-only analysis key (app/auth.py).

Unlike most of this suite these run the real open path and routes against an in-memory SQLite copy of the tables involved,
because what matters here is which rows a query picks up."""

import hashlib
import inspect
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.adapters.db import models as m
from app.adapters.db.session import get_db
from app.api.routes import agent_orders
from app.config import settings
from app.domain import option_position_manager as opm
from app.domain import position_manager as pm
from app.main import app


@compiles(JSONB, "sqlite")
def _jsonb(element, compiler, **kw):
    return "JSON"


@compiles(UUID, "sqlite")
def _uuid(element, compiler, **kw):
    return "CHAR(32)"  # as "UUID" SQLite gives it number affinity and mangles an all-digit id


WATCH = uuid.UUID("44444444-4444-4444-4444-444444444444")
OWNER = uuid.UUID("55555555-5555-5555-5555-555555555555")
SECRET = "watch-secret-for-tests-only"
KEY = "read-key-for-tests"
TABLES = [m.Settings, m.Account, m.OptionPositionGroup, m.Position, m.PositionEvent]

CHAIN = {
    "underlying_last_price": 100.0,
    "expiry": "2099-01-01",
    "strikes": [
        {"strike": s, "ce": {"security_id": f"C{s}", "moneyness": mny, "oi": 5000}, "pe": {"security_id": f"P{s}", "moneyness": mny, "oi": 5000}}
        for s, mny in ((95, "ITM"), (100, "ATM"), (105, "OTM"))
    ],
}


def _resolve(segment, symbol):
    return {"chart_symbol": symbol, "chart_exchange": "NSE"}


MARKET = dict(
    resolve_underlying=_resolve,
    get_expiry_list=lambda *a, **k: ["2099-01-01"],
    get_option_chain=lambda *a, **k: CHAIN,
    get_ltp_batch=lambda exchange, symbols, **k: {s: (100.0 if s in ("NIFTY", "BANKNIFTY", "GOLDM") else 10.0) for s in symbols},
    resolve_symbol_by_security_id=lambda segment, sid: f"OPT-{sid}",
    get_lot_size=lambda *a: 25,
)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    engine = engine.execution_options(schema_translate_map={"execution": None})
    m.Base.metadata.create_all(engine, tables=[t.__table__ for t in TABLES])
    session = sessionmaker(bind=engine)()
    for user in (WATCH, OWNER):
        session.add(m.Settings(user_id=user, timezone="Asia/Kolkata"))
        session.add(m.Account(
            # 2% of 5,000 is 100: room for one lot of the fake option (5 points to the stop x 0.5 delta x 25 = 62.5).
            user_id=user, segment="NSE", book="intraday", starting_balance=5_000, current_balance=5_000,
            capital_per_trade=50000, risk_per_trade_pct=1, square_off_time=None,
        ))
    session.commit()
    monkeypatch.setattr(settings, "watch_order_secret", SECRET)
    monkeypatch.setattr(settings, "watch_user_id", str(WATCH))
    monkeypatch.setattr(settings, "analysis_key_sha256", hashlib.sha256(KEY.encode()).hexdigest())
    monkeypatch.setattr(settings, "analysis_key_user_id", str(OWNER))
    for name, fake in MARKET.items():
        monkeypatch.setattr(agent_orders, name, fake)
    app.dependency_overrides[get_db] = lambda: session
    yield session
    app.dependency_overrides.clear()
    session.close()


@pytest.fixture
def client(db):
    return TestClient(app)  # no "with": the scheduler and consumer must not start


AGENT = {"X-Watch-Order-Secret": SECRET}


def order(ref="nse-ref-0001", symbol="NIFTY", direction="long", stop=95.0, target=115.0):
    return {"client_ref": ref, "symbol": symbol, "direction": direction, "stop": stop, "target": target}


def groups(db, **kw):
    return db.query(m.OptionPositionGroup).filter_by(**kw).all()


def manual(db, user, action, symbol="NIFTY"):
    f = MARKET
    return opm.open_manual_option_group(
        user, "NSE", symbol, action, "naked", "ATM", None, "combined", 1, pm.load_settings(db, user), db,
        f["resolve_underlying"], f["get_expiry_list"], f["get_option_chain"], f["get_ltp_batch"],
        f["resolve_symbol_by_security_id"], f["get_lot_size"],
    )


# --- orders --------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("direction, stop, target, leg", [("long", 95.0, 115.0, "OPT-C100"), ("short", 105.0, 85.0, "OPT-P100")])
def test_open_buys_lots_with_stop_and_target_already_on_it(db, client, direction, stop, target, leg):
    got = client.post("/agent/orders", json=order(direction=direction, stop=stop, target=target), headers=AGENT)
    assert got.status_code == 201 and got.json()["status"] == "OPEN"
    (group,) = groups(db)
    assert (group.user_id, group.source, group.auto_traded, float(group.quantity)) == (WATCH, "agent", True, 25)
    assert (float(group.spot_stop_loss_price), float(group.spot_target_price)) == (stop, target)
    (row,) = db.query(m.Position).all()
    assert (row.symbol, row.action, row.source) == (leg, "BUY", "agent")


def test_a_repeat_returns_the_first_order_and_places_nothing(db, client):
    first = client.post("/agent/orders", json=order(), headers=AGENT).json()
    again = client.post("/agent/orders", json=order(), headers=AGENT).json()
    assert again["order_id"] == first["order_id"] and len(groups(db)) == 1


def test_one_open_agent_trade_per_symbol(db, client):
    client.post("/agent/orders", json=order(), headers=AGENT)
    assert client.post("/agent/orders", json=order("nse-ref-0002"), headers=AGENT).status_code == 409
    assert client.post("/agent/orders", json=order("nse-ref-0003", "BANKNIFTY"), headers=AGENT).status_code == 201


def test_a_stop_already_passed_leaves_no_open_trade(db, client):
    got = client.post("/agent/orders", json=order(stop=101.0), headers=AGENT).json()
    assert got["status"] == "REJECTED" and groups(db, status="OPEN") == []
    assert client.post("/agent/orders", json=order(stop=101.0), headers=AGENT).json()["order_id"] == got["order_id"]


def test_move_only_tightens_then_close(db, client):
    client.post("/agent/orders", json=order(), headers=AGENT)
    moved = client.put("/agent/orders/nse-ref-0001", json={"stop": 99.0, "target": 130.0}, headers=AGENT).json()
    assert (moved["stop"], moved["target"]) == (99.0, 130.0)
    assert client.put("/agent/orders/nse-ref-0001", json={"stop": 90.0}, headers=AGENT).status_code == 409
    closed = client.post("/agent/orders/nse-ref-0001/close", headers=AGENT).json()
    assert closed["status"] == "CLOSED" and client.get("/agent/orders?open_only=true", headers=AGENT).json() == []


@pytest.mark.parametrize("user", [OWNER, WATCH])
def test_manual_and_agent_trades_never_close_each_other(db, client, user):
    """Even on the same account, which the setup should not do."""
    mine = manual(db, user, "SELL")
    client.post("/agent/orders", json=order(), headers=AGENT)  # opposite direction, same symbol
    db.refresh(mine)
    assert mine.status == "OPEN"
    manual(db, WATCH, "SELL")
    assert groups(db, source="agent")[0].status == "OPEN"


def test_the_routes_only_see_agent_orders(db, client):
    mine = manual(db, WATCH, "BUY")
    mine.client_ref = "not-an-agent-order"
    db.commit()
    assert client.get("/agent/orders", headers=AGENT).json() == []
    assert client.post("/agent/orders/not-an-agent-order/close", headers=AGENT).status_code == 404


@pytest.mark.parametrize("headers, code", [
    ({}, 401), ({"X-Watch-Order-Secret": "wrong"}, 401), ({"X-Analysis-Key": KEY}, 401),
    ({**AGENT, "X-Forwarded-For": "203.0.113.9"}, 404),
])
def test_order_routes_need_the_secret_and_no_proxy(db, client, headers, code):
    assert client.post("/agent/orders", json=order(), headers=headers).status_code == code
    assert client.get("/agent/orders", headers=headers).status_code == code
    assert groups(db) == []


def test_unset_secret_means_off(db, client, monkeypatch):
    monkeypatch.setattr(settings, "watch_order_secret", "")
    assert client.get("/agent/orders", headers={"X-Watch-Order-Secret": ""}).status_code == 401


def test_the_order_secret_opens_no_other_route(client):
    for method, path in (("get", "/positions"), ("get", "/option-groups"), ("post", "/positions/square-off")):
        assert client.request(method, path, headers=AGENT).status_code == 401


# --- sizing to 2% of the account at the stop -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("balance, per_trade, delta, lots", [
    (20_000, 50_000, None, 6),  # 400 budget, 62.5 a lot
    (20_000, 50_000, -0.8, 4),  # the chain's delta: 100 a lot
    (1_000_000, 1_000, None, 4),  # the premium paid (250 a lot) stays within the capital per trade
])
def test_lots_are_sized_to_the_loss_at_the_stop(db, client, monkeypatch, balance, per_trade, delta, lots):
    account = db.query(m.Account).filter_by(user_id=WATCH).one()
    account.current_balance, account.capital_per_trade = balance, per_trade
    db.commit()
    if delta is not None:
        strikes = [{**s, "ce": {**s["ce"], "greeks": {"delta": delta}}} for s in CHAIN["strikes"]]
        monkeypatch.setattr(agent_orders, "get_option_chain", lambda *a, **k: {**CHAIN, "strikes": strikes})
    got = client.post("/agent/orders", json=order(), headers=AGENT).json()
    assert (got["status"], got["quantity"]) == ("OPEN", lots * 25)


def test_no_order_when_one_lot_is_over_the_risk_limit(db, client):
    db.query(m.Account).filter_by(user_id=WATCH).one().current_balance = 3_000  # 60 budget, 62.5 a lot
    db.commit()
    got = client.post("/agent/orders", json=order(), headers=AGENT).json()
    assert got["status"] == "REJECTED" and "over 2% of the account" in got["rejection_reason"]
    assert groups(db, status="OPEN") == [] and db.query(m.Position).count() == 0


# --- never the broker ------------------------------------------------------------------------------------------------------------------


@pytest.fixture
def live_account(db, monkeypatch):
    called = []
    for module in (pm,):
        monkeypatch.setattr(module, "submit_live_order", lambda *a, **k: called.append(a) or (None, "refused by test"))
        monkeypatch.setattr(module, "is_live_enabled", lambda account: True)
    return called


def test_agent_orders_make_no_broker_call_with_live_trading_on(db, client, live_account):
    client.post("/agent/orders", json=order(), headers=AGENT)
    client.put("/agent/orders/nse-ref-0001", json={"stop": 99.0}, headers=AGENT)
    client.post("/agent/orders/nse-ref-0001/close", headers=AGENT)
    assert live_account == []


def test_option_groups_have_no_live_path():
    for module in (opm, agent_orders):
        source = inspect.getsource(module)
        assert "submit_live_order" not in source and "live_broker" not in source


@pytest.mark.parametrize("paper_only, calls", [(True, 0), (False, 1)])
def test_paper_only_never_enters_the_live_branch(db, live_account, paper_only, calls):
    row = pm.open_manual_position(
        OWNER, "NSE", "TCS", "BUY", "spot", 100.0, 1, 95.0, pm.load_settings(db, OWNER), db, _resolve, token="t",
        paper_only=paper_only,
    )
    assert len(live_account) == calls
    assert (row.status == "OPEN") is paper_only


def test_agent_losses_do_not_count_against_the_daily_loss_cap(db):
    for source, pnl in ((None, -100), ("agent", -5000)):
        db.add(m.Position(
            user_id=OWNER, signal_id=uuid.uuid4(), symbol="X", exchange="NSE", segment="NSE", action="BUY", horizon="intraday",
            instrument_type="option", quantity=1, entry_price=10, status="CLOSED", pnl=pnl, source=source,
            exit_time=datetime.now(timezone.utc),
        ))
    db.commit()
    assert pm._today_realized_pnl(db, OWNER, "NSE", "Asia/Kolkata") == -100


# --- the read key ----------------------------------------------------------------------------------------------------------------------


def test_the_read_key_reads_its_users_rows_on_the_allowed_routes(db, client):
    manual(db, OWNER, "BUY")
    manual(db, WATCH, "BUY", "BANKNIFTY")
    headers = {"X-Analysis-Key": KEY}
    assert [g["underlying_symbol"] for g in client.get("/option-groups", headers=headers).json()] == ["NIFTY"]
    assert len(client.get("/positions", headers=headers).json()) == 1
    leg = db.query(m.Position).filter_by(user_id=OWNER).one()
    assert client.get(f"/positions/{leg.id}/events", headers=headers).status_code == 200


def test_the_read_key_passes_auth_on_study_notes(client, monkeypatch):
    from app.api.routes import study_notes

    monkeypatch.setattr(study_notes, "list_notes", lambda db, user_id, *a, **k: [] if user_id == OWNER else None)
    assert client.get("/study-notes", headers={"X-Analysis-Key": KEY}).json() == []


@pytest.mark.parametrize("method, path", [
    ("get", "/positions/platform"), ("get", "/option-groups/platform"), ("get", "/accounts"), ("get", "/study-notes/instruments"),
    ("post", "/study-notes"), ("post", "/positions/square-off"), ("post", "/option-groups/square-off"),
    ("post", "/positions/manual"), ("put", "/positions/x/stop-loss"), ("delete", "/positions/x"), ("get", "/agent/orders"),
])
def test_the_read_key_is_refused_everywhere_else(client, method, path):
    assert client.request(method, path, headers={"X-Analysis-Key": KEY}, json={}).status_code in (401, 404, 405)


def test_a_wrong_or_unset_read_key_is_401(db, client, monkeypatch):
    assert client.get("/positions", headers={"X-Analysis-Key": "nope"}).status_code == 401
    monkeypatch.setattr(settings, "analysis_key_sha256", "")
    assert client.get("/positions", headers={"X-Analysis-Key": KEY}).status_code == 401


# --- the EMA book ----------------------------------------------------------------------------------------------------------------------


def test_the_two_books_do_not_block_close_or_see_each_other(db, client):
    client.post("/agent/orders", json=order(), headers=AGENT)
    ema = {"client_ref": "ema-ref-0001", "symbol": "NIFTY", "direction": "short", "stop": 105.0, "book": "ema"}
    got = client.post("/agent/orders", json=ema, headers=AGENT).json()
    assert (got["status"], got["target"], got["entry_premium"]) == ("OPEN", None, 10.0)
    assert {g.source: g.status for g in groups(db)} == {"agent": "OPEN", "agent-ema": "OPEN"}
    assert client.post("/agent/orders", json={**ema, "client_ref": "ema-ref-0002"}, headers=AGENT).status_code == 409
    assert client.post("/agent/orders/ema-ref-0001/close", headers=AGENT).status_code == 404
    closed = client.post("/agent/orders/ema-ref-0001/close?book=ema", headers=AGENT).json()
    assert (closed["status"], closed["exit_premium"]) == ("CLOSED", 10.0)


def test_only_the_ema_book_may_omit_the_target(db, client):
    body = {k: v for k, v in order().items() if k != "target"}
    assert client.post("/agent/orders", json=body, headers=AGENT).status_code == 422


def test_an_mcx_order_opens_on_the_mcx_account(db, client):
    db.add(m.Account(
        user_id=WATCH, segment="MCX", book="intraday", starting_balance=200_000, current_balance=200_000,
        capital_per_trade=50000, risk_per_trade_pct=1, square_off_time=None,
    ))
    db.commit()
    got = client.post("/agent/orders", json={**order(symbol="GOLDM"), "book": "ema", "target": None}, headers=AGENT).json()
    assert got["status"] == "OPEN"
    assert [g.segment for g in groups(db)] == ["MCX"]
