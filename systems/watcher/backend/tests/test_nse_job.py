import hashlib
from datetime import date, datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import db, journal, main, nse_job, nse_replay, runner
from app.config import settings
from tests.test_nse_rules import snapshot, zone

NOW = datetime(2026, 12, 22, 4, 50, 20, tzinfo=timezone.utc)  # 10:20:20 India time, the candle of 10:19 just closed
BAR = datetime(2026, 12, 22, 4, 49, tzinfo=timezone.utc)
KEY = "read-key-for-tests"


@pytest.fixture(autouse=True)
def sent(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    engine = engine.execution_options(schema_translate_map={"watcher": None})
    db.Base.metadata.create_all(engine, tables=[m.__table__ for m in (db.WatcherSettings, db.JournalCheck, db.JournalSetup, db.EmaTrade)])
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, autoflush=False))
    with db.SessionLocal() as s:
        s.add(db.WatcherSettings(id=1, nse_orders_enabled=True))
        s.commit()
    monkeypatch.setattr(settings, "watch_user_id", "watch-user")
    monkeypatch.setattr(settings, "analysis_key_sha256", hashlib.sha256(KEY.encode()).hexdigest())
    messages = []
    monkeypatch.setattr(runner, "send_telegram", messages.append)
    return messages


class Api:
    def __init__(self, snap=None):
        self.snap, self.orders, self.opened, self.moved = snap or snapshot(), {}, [], []

    def snapshot(self, symbol, as_of=None):
        return self.snap

    def open(self, body):
        self.opened.append(body)
        order = {"order_id": f"o{len(self.opened)}", "status": "OPEN", "entry_spot": 502.0, "rejection_reason": None}
        self.orders[body["client_ref"]] = order
        return order

    def get(self, ref):
        return self.orders.get(ref)

    def move(self, ref, stop=None, target=None):
        self.moved.append((ref, stop, target))


def switch(**kw):
    with db.SessionLocal() as s:
        cfg = s.get(db.WatcherSettings, 1)
        for name, value in kw.items():
            setattr(cfg, name, value)
        s.commit()


def check(api, symbol="NIFTY", bar=BAR, now=NOW, **kw):
    with db.SessionLocal() as s:
        return nse_job.check_symbol(s, symbol, bar, api, runner.send_telegram, now, **kw)


def with_candle(api, minute):
    """The candle of 10:<minute> arrives."""
    api.snap["candles"].append(dict(api.snap["candles"][-1], at=f"2026-12-22T10:{minute}:00+05:30"))
    return api


def rows(model=db.JournalSetup):
    with db.SessionLocal() as s:
        return s.query(model).order_by(model.id).all()


def test_a_setup_is_journaled_placed_and_announced(sent):
    api = Api()
    assert check(api) is True
    (row,), (seen,) = rows(), rows(db.JournalCheck)
    assert (row.status, row.direction, row.order_id, row.test_number, row.zone_tf) == ("open", "long", "o1", 1, "3min")
    assert row.snapshot["candles"] and "candles" not in seen.snapshot and seen.verdict == "setup"
    assert api.opened[0]["stop"] < 502 < api.opened[0]["target"] and len(sent) == 1


def test_a_restart_places_no_duplicate_order():
    api = Api()
    check(api)
    check(api)
    check(api, bar=BAR + timedelta(seconds=0))
    assert len(api.opened) == 1 and len(rows()) == 1


def test_stopping_between_journaling_and_placing_does_not_place_late():
    class Dies(Api):
        def open(self, body):
            raise ConnectionError("down")

    with pytest.raises(ConnectionError):
        check(Dies())
    assert rows()[0].status == "placing"
    api = with_candle(Api(), 20)
    check(api, bar=BAR + timedelta(minutes=1), now=NOW + timedelta(minutes=1))
    assert api.opened == [] and rows()[0].status == "failed"


@pytest.mark.parametrize("enabled, change, status", [
    (False, {}, "not_placed"),
    (True, {"is_expiry_day": True}, "skipped"),
    (True, {"is_expiry_day": None}, "not_placed"),
])
def test_places_nothing(enabled, change, status):
    switch(nse_orders_enabled=enabled)
    api = Api(snapshot(**change))
    check(api)
    assert api.opened == [] and rows()[0].status == status


@pytest.mark.parametrize("change, journaled", [
    ({"phase": None}, 0),  # holiday or out of hours
    ({"warnings": ["stale data: the last closed 1min candle is 5 minutes old"]}, 1),
])
def test_holiday_and_stale_data_place_nothing(change, journaled):
    api = Api(snapshot(**change))
    check(api)
    assert api.opened == [] and rows() == [] and len(rows(db.JournalCheck)) == journaled


def test_after_1400_places_nothing():
    api = Api()
    for c in api.snap["candles"]:
        c["at"] = (datetime.fromisoformat(c["at"]) + timedelta(hours=4)).isoformat()
    check(api, bar=BAR + timedelta(hours=4), now=NOW + timedelta(hours=4))
    assert api.opened == [] and rows() == []


def test_waits_for_the_candle():
    assert check(Api(), bar=BAR + timedelta(minutes=5)) is False
    assert rows(db.JournalCheck) == []


def test_stop_and_target_moves_are_sent_and_kept(sent):
    api = Api()
    check(api)
    later = snapshot()
    later["candles"] += [dict(later["candles"][-1], at=f"2026-12-22T10:{m}:00+05:30", low=505, high=527, close=520) for m in (20, 21)]
    later["swings"].append({"tf": "3min", "kind": "high", "price": 545})
    api.snap = later
    check(api, bar=BAR + timedelta(minutes=2), now=NOW + timedelta(minutes=2))
    row = rows()[0]
    assert (row.stop, row.target) == (502.0, 545)
    assert [m["field"] for m in row.moves] == ["stop", "target"] and api.moved == [(row.client_ref, 502.0, 545)]
    assert any("stop moved" in m for m in sent)


def test_the_time_stop_only_alerts_once(sent):
    api = Api()
    check(api)
    for minutes in (31, 32):
        later = snapshot()
        later["candles"].append(dict(later["candles"][-1], at=f"2026-12-22T10:{19 + minutes}:00+05:30"))
        api.snap = later
        check(api, bar=BAR + timedelta(minutes=minutes), now=NOW + timedelta(minutes=minutes))
    assert sum("has not reached 1R" in m for m in sent) == 1 and api.moved == [] and rows()[0].status == "open"


def test_an_exit_is_recorded_and_announced(sent):
    api = Api()
    check(api)
    next(iter(api.orders.values())).update(status="CLOSED", exit_reason="spot_stop_loss", pnl=-250.0)
    check(with_candle(api, 20), bar=BAR + timedelta(minutes=1), now=NOW + timedelta(minutes=1))
    row = rows()[0]
    assert (row.status, row.exit_reason, row.pnl) == ("closed", "spot_stop_loss", -250.0)
    assert any("closed (spot_stop_loss)" in m for m in sent)


def test_a_failing_job_alerts_once(sent):
    class Broken(Api):
        def snapshot(self, symbol, as_of=None):
            raise ConnectionError("down")

    stall, failure = runner.Stall(), nse_job.Failure()
    for _ in range(3):
        nse_job.cycle(stall, failure, NOW, Broken())
    assert sum("job is failing" in m for m in sent) == 2  # one per index


@pytest.mark.parametrize("now", [datetime(2026, 12, 19, 5, 0, tzinfo=timezone.utc), datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)])
def test_weekends_and_after_hours_read_nothing(now):
    class Never(Api):
        def snapshot(self, symbol, as_of=None):
            raise AssertionError("must not be called")

    nse_job.cycle(runner.Stall(), nse_job.Failure(), now, Never())


def test_replay_journals_and_never_orders(sent):
    class NoOrders(Api):
        def open(self, body):
            raise AssertionError("replay must not place")

        get = move = open

    nse_replay.replay(date(2026, 12, 22), NoOrders(), out=lambda _: None)
    assert {r.status for r in rows()} == {"not_placed"} and {r.symbol for r in rows()} == {"NIFTY", "BANKNIFTY"}
    assert rows(db.JournalCheck) and sent == []


def test_journal_routes_take_the_read_key_or_an_admin():
    check(Api())
    client = TestClient(main.app)  # no "with": the loops must not start
    headers = {"X-Analysis-Key": KEY}
    assert client.get("/journal/setups?date=2026-12-22", headers=headers).json()[0]["symbol"] == "NIFTY"
    assert "snapshot" not in client.get("/journal/setups?date=2026-12-22&snapshot=false", headers=headers).json()[0]
    assert client.get("/journal/checks?date=2026-12-22&symbol=banknifty", headers=headers).json() == []
    assert client.get("/journal/export.xlsx", headers=headers).status_code == 200
    for path in ("/journal/setups?date=2026-12-22", "/journal/export.xlsx"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"X-Analysis-Key": "nope"}).status_code == 401
    for method, path in (("get", "/status"), ("get", "/setups"), ("put", "/running"), ("get", "/browser/observations")):
        assert client.request(method, path, headers=headers).status_code in (401, 404)


def test_the_job_is_off_without_a_key(monkeypatch):
    monkeypatch.setattr(settings, "analysis_key", "")
    monkeypatch.setattr(nse_job.threading, "Thread", lambda *a, **k: pytest.fail("no thread without a key"))
    nse_job.start()


def test_a_longer_interval_judges_only_on_its_boundary_and_still_manages(monkeypatch, sent):
    api = Api()
    check(api)  # opened on the 1min profile
    switch(nse_interval_minutes=3)
    next(iter(api.orders.values())).update(status="CLOSED", exit_reason="manual", pnl=1.0)
    check(with_candle(api, 20), bar=BAR + timedelta(minutes=1), now=NOW + timedelta(minutes=1))  # closes 10:21, a boundary
    assert rows()[0].status == "closed"
    before = len(rows(db.JournalCheck))
    check(with_candle(api, 21), bar=BAR + timedelta(minutes=2), now=NOW + timedelta(minutes=2))  # closes 10:22
    assert len(rows(db.JournalCheck)) == before
    assert rows(db.JournalCheck)[-1].rules_version.endswith("+3min-trigger")


def test_switched_off_judges_nothing_but_still_manages_an_open_trade(sent):
    api = Api()
    check(api)
    switch(nse_enabled=False, nse_orders_enabled=False)
    next(iter(api.orders.values())).update(status="CLOSED", exit_reason="manual", pnl=1.0)
    before = len(rows(db.JournalCheck))
    check(with_candle(api, 20), bar=BAR + timedelta(minutes=1), now=NOW + timedelta(minutes=1))
    assert rows()[0].status == "closed" and len(rows(db.JournalCheck)) == before


def test_the_switches_are_admin_only_and_need_the_server_settings(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "a-test-signing-secret-of-some-length")
    token = jwt.encode({"is_admin": True}, settings.jwt_secret, algorithm="HS256")
    admin, client = {"Authorization": f"Bearer {token}"}, TestClient(main.app)
    body = {"enabled": False, "orders_enabled": False, "interval_minutes": 5}
    assert client.put("/nse", json=body).status_code == 401
    assert client.put("/nse", json=body, headers={"X-Analysis-Key": KEY}).status_code == 401
    got = client.put("/nse", json=body, headers=admin).json()["nse"]
    assert (got["enabled"], got["orders_enabled"], got["interval_minutes"]) == (False, False, 5)
    monkeypatch.setattr(settings, "watch_order_secret", "")
    assert client.put("/nse", json=dict(body, orders_enabled=True), headers=admin).status_code == 422
    assert client.put("/nse", json=dict(body, interval_minutes=2), headers=admin).status_code == 422


def mcx_snapshot(hours=0, **change):
    """The NSE fixture's long, as MCX sees it: a 15min zone, rising 15min swings and 5min candles."""
    base = snapshot(**{"is_expiry_day": True, "phase": "morning", **change})
    moved = [dict(c, at=(datetime.fromisoformat(c["at"]) + timedelta(hours=hours)).isoformat()) for c in base["candles"]]
    swing = [("low", 470), ("high", 520), ("low", 480), ("high", 530)]
    return dict(base, candles=moved, candles_5min=moved, zones=[zone("15min")],
                swings=[{"tf": "15min", "kind": k, "price": p} for k, p in swing])


def test_mcx_is_off_until_switched_on():
    class Never(Api):
        def snapshot(self, symbol, as_of=None):
            raise AssertionError("must not be called")

    assert check(Never(), symbol="GOLDM") is True and rows(db.JournalCheck) == []


def test_mcx_journals_a_setup_and_never_orders_even_with_nse_orders_on(sent):
    switch(mcx_enabled=True)
    api = Api(mcx_snapshot())
    assert check(api, symbol="GOLDM") is True
    (row,), (seen,) = rows(), rows(db.JournalCheck)
    assert (row.exchange, row.status, row.status_reason) == ("MCX", "not_placed", "journal only")
    assert seen.rules_version == "mcx-15m-5m-v2" and api.opened == [] and sent == []
    assert not any(k.startswith("candles") for k in seen.snapshot) and row.snapshot["candles_5min"]


def test_mcx_enters_in_the_evening():
    snap = mcx_snapshot(hours=10, phase="evening")
    switch(mcx_enabled=True)
    check(Api(snap), symbol="CRUDEOILM", bar=BAR + timedelta(hours=10), now=NOW + timedelta(hours=10))
    assert rows(db.JournalCheck)[0].verdict == "setup"


def test_after_the_nse_close_only_mcx_is_read_and_a_closed_market_is_asked_once_a_candle():
    asked = []

    class Record(Api):
        def snapshot(self, symbol, as_of=None):
            asked.append(symbol)
            return mcx_snapshot(phase=None)

    switch(mcx_enabled=True)
    managed, evening = {}, datetime(2026, 12, 22, 14, 30, 30, tzinfo=timezone.utc)  # 20:00 India, a 5min close
    for _ in range(2):
        nse_job.cycle(runner.Stall(), nse_job.Failure(), evening, Record(), managed)
    assert asked == ["GOLDM", "CRUDEOILM"]


def test_replaying_mcx_journals_only_mcx(sent):
    nse_replay.replay(date(2026, 12, 22), Api(mcx_snapshot()), out=lambda _: None, market=nse_job.MCX)
    assert {r.exchange for r in rows(db.JournalCheck)} == {"MCX"} and sent == []


def test_the_mcx_switches(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "a-test-signing-secret-of-some-length")
    token = jwt.encode({"is_admin": True}, settings.jwt_secret, algorithm="HS256")
    admin, client = {"Authorization": f"Bearer {token}"}, TestClient(main.app)
    body = {"enabled": True}
    assert client.put("/mcx", json=body).status_code == 401
    assert client.put("/mcx", json=body, headers={"X-Analysis-Key": KEY}).status_code == 401
    got = client.put("/mcx", json=body, headers=admin).json()
    assert got["mcx"]["enabled"] is True and "interval_minutes" not in got["mcx"] and got["nse"]["interval_minutes"] == 1
