from datetime import date, datetime, timedelta, timezone

import pytest

from app import db, ema_job, ema_rules, journal
from app.config import settings
from tests.test_nse_job import sent, switch  # noqa: F401 - the same in-memory database and Telegram fixture

START = datetime.fromisoformat("2026-12-22T09:15:00+05:30")


def bar(i, close, high=None, low=None, start=START):
    return {"at": (start + i * ema_rules.NSE.bar).isoformat(), "open": close, "high": high or close + 1, "low": low or close - 1, "close": close}


def rising():
    """A long fall, then one candle that lifts EMA 14 over EMA 20; it closes at 10:00."""
    day_before = START - timedelta(days=1)
    bars = [bar(i, 1000 - i * 0.5, start=day_before) for i in range(110)]
    bars += [bar(i, 945) for i in range(14)]
    return bars + [bar(14, 1100)]


BARS = rising()
BAR_1M = datetime.fromisoformat("2026-12-22T09:59:00+05:30").astimezone(timezone.utc)
NOW = BAR_1M + timedelta(seconds=80)


@pytest.fixture(autouse=True)
def table(sent):  # noqa: F811
    switch(ema_enabled=True, ema_orders_enabled=True)


class Api:
    def __init__(self, bars=BARS, expiry=False):
        self.bars, self.expiry, self.orders, self.opened, self.moved, self.closed = bars, expiry, {}, [], [], []

    def chart_symbol(self, exchange, symbol):
        return f"{symbol}-FUT"

    def candles(self, exchange, symbol, interval, first, last):
        self.asked = (exchange, symbol, interval)
        return self.bars

    def snapshot(self, symbol, as_of=None):
        return {"phase": "normal", "is_expiry_day": self.expiry}

    def open(self, body):
        self.opened.append(body)
        order = {"order_id": "o1", "status": "OPEN", "entry_spot": 1101.0, "entry_premium": 120.0, "rejection_reason": None}
        self.orders[body["client_ref"]] = order
        return order

    def get(self, ref, book="zones"):
        assert book == "ema"
        return self.orders.get(ref)

    def move(self, ref, stop=None, target=None, book="zones"):
        self.moved.append((stop, book))

    def close(self, ref, book="zones"):
        self.closed.append(book)
        return {"order_id": "o1", "status": "CLOSED", "exit_reason": "manual", "pnl": 250.0, "exit_premium": 130.0}


def check(api, state=None, bar_at=BAR_1M, now=NOW, symbol="NIFTY", profile=ema_rules.NSE):
    with db.SessionLocal() as s:
        ema_job.check(s, symbol, profile, bar_at, api, lambda m: None, now, {} if state is None else state)


def rows():
    with db.SessionLocal() as s:
        return s.query(db.EmaTrade).order_by(db.EmaTrade.id).all()


def test_a_cross_is_journaled_and_bought_with_a_stop_and_no_target():
    api, state = Api(), {}
    check(api, state)
    check(api, state)
    check(api)  # a restart
    (row,) = rows()
    assert (row.status, row.direction, row.entry, row.entry_premium) == ("open", "long", 1101.0, 120.0)
    assert len(api.opened) == 1 and api.opened[0]["book"] == "ema" and "target" not in api.opened[0]
    assert api.opened[0]["stop"] == row.initial_stop < 945


@pytest.mark.parametrize("switches, expiry, status", [
    ({"ema_orders_enabled": False}, False, "not_placed"), ({}, True, "skipped"), ({}, None, "not_placed"),
])
def test_places_nothing(switches, expiry, status):
    switch(**switches)
    api = Api(expiry=expiry)
    check(api)
    assert api.opened == [] and rows()[0].status == status


def test_switched_off_journals_nothing():
    switch(ema_enabled=False)
    check(Api())
    assert rows() == []


def test_a_missing_candle_is_retried():
    api, state = Api(bars=BARS[:-1]), {}
    check(api, state)
    api.bars = BARS
    check(api, state)
    assert len(rows()) == 1


def test_trails_after_1r_and_closes_at_three():
    api = Api()
    check(api)
    later = BARS + [bar(15, 1500, high=1600, low=1400)]
    api.bars = later
    check(api, bar_at=BAR_1M + ema_rules.NSE.bar, now=NOW + ema_rules.NSE.bar)
    (row,) = rows()
    assert api.moved == [(1101.0, "ema")] and row.stop == 1101.0 and len(row.moves) == 1
    three = datetime.fromisoformat("2026-12-22T14:59:00+05:30").astimezone(timezone.utc)
    check(api, bar_at=three, now=three + timedelta(seconds=61))
    (row,) = rows()
    assert api.closed == ["ema"] and (row.status, row.pnl, row.exit_premium) == ("closed", 250.0, 130.0)


def test_a_trade_execution_closed_is_settled():
    api = Api()
    check(api)
    (row,) = rows()
    api.orders[row.client_ref] = {"order_id": "o1", "status": "CLOSED", "exit_reason": "stop_loss", "pnl": -900.0}
    check(api, bar_at=BAR_1M + timedelta(minutes=1), now=NOW + timedelta(minutes=1))
    assert (rows()[0].status, rows()[0].exit_reason) == ("closed", "stop_loss")


def test_the_journal_lists_the_day():
    check(Api())
    assert [r["direction"] for r in journal.ema_trades(date(2026, 12, 22))] == ["long"]


def test_mcx_trades_5m_candles_of_the_near_future_on_its_own_switches():
    day_before = datetime.fromisoformat("2026-12-21T09:00:00+05:30")
    bars = [bar(i, 1000 - i * 0.5, start=day_before) for i in range(110)]
    bars = [{**b, "at": (day_before + i * ema_rules.MCX.bar).isoformat()} for i, b in enumerate(bars)]
    evening = datetime.fromisoformat("2026-12-22T20:00:00+05:30")
    bars += [{**bar(0, 945), "at": (evening + i * ema_rules.MCX.bar).isoformat()} for i in range(3)]
    bars += [{**bar(0, 1100), "at": (evening + 3 * ema_rules.MCX.bar).isoformat()}]
    one_minute = (evening + timedelta(minutes=19)).astimezone(timezone.utc)
    at = dict(bar_at=one_minute, now=one_minute + timedelta(seconds=61), symbol="GOLDM", profile=ema_rules.MCX)
    api = Api(bars=bars)
    check(api, **at)
    assert rows() == []  # the NIFTY switches do not turn MCX on
    switch(mcx_ema_enabled=True, mcx_ema_orders_enabled=True)
    check(api, **at)
    (row,) = rows()
    assert api.asked == ("MCX", "GOLDM-FUT", "5min")
    assert (row.symbol, row.status, row.rules_version) == ("GOLDM", "open", "mcx-ema-14-20-5m-v1")
