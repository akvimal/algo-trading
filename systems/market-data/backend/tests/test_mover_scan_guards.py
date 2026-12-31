"""The mover scan must not pass off yesterday as today, and a split or bonus must void a paper plan, not stop it out."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.adapters.db import models as m
from app.domain import mover_scan
from app.domain.models import Candle

IST = ZoneInfo("Asia/Kolkata")
MON, TUE, WED = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)


@compiles(JSONB, "sqlite")
def _jsonb(element, compiler, **kw):
    return "JSON"


@compiles(BigInteger, "sqlite")
def _bigint(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    engine = engine.execution_options(schema_translate_map={m.SCHEMA: None})
    tables = [t.__table__ for t in (m.EquityDailyBar, m.EquityScreenerSnapshot, m.StockPlan, m.StockPlanEvent)]
    m.Base.metadata.create_all(engine, tables=tables)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


def store(db, day, close, symbol="X"):
    db.add(m.EquityDailyBar(symbol=symbol, exchange="NSE", bar_date=day, open=close, high=close + 1, low=close - 1, close=close, volume=1.0))
    db.commit()


def plan(db, status="open", **over):
    held = dict(quantity=100, entry_price=1000.0, highest_close=1000.0) if status != "waiting" else {}
    row = m.StockPlan(**{**dict(
        symbol="X", analysed_on=MON, day_change_pct=4.0, close=1010.0, atr=20.0, entry=1000.0, stop=940.0, initial_stop=940.0,
        target1=1150.0, status=status, expires_on=date(2027, 1, 20), zones=[], last_bar_at=datetime(2026, 12, 21, 17, 20, tzinfo=IST),
    ), **held, **over})
    db.add(row)
    db.commit()
    return row


class Feed:
    def __init__(self, *bars):
        self.bars = [Candle(exchange="NSE", symbol="X", interval="15min", open=c, high=c + 1, low=c - 1, close=c, volume=1.0,
                            timestamp=at.isoformat(), provider="test") for at, c in bars]

    def get_candle_history(self, *a):
        return self.bars


def watch(db, *bars):
    sent = []
    mover_scan.watch(db, Feed(*bars), datetime(2026, 12, 22, 9, 35, tzinfo=IST), send=sent.append)
    return sent


NINE_THIRTY = datetime(2026, 12, 22, 9, 30, tzinfo=IST)


@pytest.mark.parametrize("status", ["open", "waiting"])
def test_a_split_seen_intraday_voids_the_plan_instead_of_stopping_it_out(db, status):
    store(db, MON, 1010.0)
    row = plan(db, status)
    sent = watch(db, (NINE_THIRTY, 202.0))
    assert row.status == ("closed" if status == "open" else "cancelled")
    assert row.pnl is None and row.exit_price is None and "split or bonus" in row.status_reason
    assert "split or bonus" in sent[0]


def test_a_real_fall_through_the_stop_is_still_a_stop(db):
    store(db, MON, 1010.0)
    row = plan(db)
    watch(db, (NINE_THIRTY, 850.0))
    assert (row.status, row.exit_reason, row.pnl) == ("closed", "stop", -15000.0)


def test_restated_history_voids_the_plan_although_nothing_jumps(db):
    store(db, MON, 505.0)  # the screener refetched it: a 1:1 bonus halves the old close
    row = plan(db)
    watch(db, (NINE_THIRTY, 506.0))
    assert row.status == "closed" and row.pnl is None and row.exit_reason == "price_adjusted"


def test_a_small_difference_in_the_official_close_is_not_an_adjustment(db):
    store(db, MON, 1025.0)
    row = plan(db)
    watch(db, (NINE_THIRTY, 1030.0))
    assert row.status == "open"


def test_the_evening_pass_voids_on_a_split_and_keeps_the_half_already_sold(db):
    store(db, MON, 1010.0)
    store(db, TUE, 1100.0)
    store(db, WED, 222.0)
    row = plan(db, "trailing", half_exit_price=1150.0, stop=1000.0)
    lines = mover_scan.evening(db, WED)
    assert (row.status, row.pnl) == ("closed", 7500.0) and "split or bonus" in lines[0]


def _universe(db, last_day):
    db.add(m.EquityScreenerSnapshot(symbol="X", exchange="NSE", snapshot_date=last_day, index_memberships="NIFTY500", close=104.0))
    store(db, date(2026, 12, 18), 100.0)
    store(db, last_day, 104.0)


def test_movers_are_refused_when_todays_bar_never_arrived(db):
    _universe(db, MON)
    with pytest.raises(RuntimeError, match="today"):
        mover_scan.find_movers(db, TUE)
    assert mover_scan.find_movers(db, MON) == (MON, [("X", 4.0)])
