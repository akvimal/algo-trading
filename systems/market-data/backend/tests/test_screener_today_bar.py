"""The screener job takes today's bar from the bulk quote, because Dhan's daily history does not have the day just ended."""

from datetime import date, datetime, timedelta
from itertools import count
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app import scheduler
from app.adapters.db.models import EquityDailyBar, EquityScreenerSnapshot
from app.domain.models import Candle
from app.providers import dhan

TZ = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 10, 15, 16, 30, tzinfo=TZ)  # a Thursday
TODAY = NOW.date()


def _bar(day: date, close: float) -> Candle:
    return Candle(exchange="NSE", symbol="INDOCO", interval="daily", open=close, high=close, low=close, close=close, volume=1000,
                  timestamp=f"{day.isoformat()}T00:00:00", provider="fake")


def test_today_bars_keeps_only_stocks_that_traded_today(monkeypatch):
    monkeypatch.setattr(dhan, "_now", lambda tz: NOW)
    monkeypatch.setattr(dhan, "current_access_token", lambda: "t")
    provider = dhan.DhanProvider()
    provider._symbol_to_security_id = {"INDOCO": "1", "STALE": "2"}
    quote = {"last_price": 250.0, "volume": 10, "ohlc": {"open": 222.0, "high": 260.0, "low": 221.0, "close": 250.0}}

    class Resp:
        status_code = 200

        def json(self):
            return {"data": {"NSE_EQ": {"1": {**quote, "last_trade_time": "15/10/2026 15:58:20"},
                                        "2": {**quote, "last_trade_time": "14/10/2026 15:58:20"}}}}

    monkeypatch.setattr(dhan.requests, "post", lambda *a, **k: Resp())
    bars = provider.get_today_bars(["INDOCO", "STALE"])

    assert list(bars) == ["INDOCO"]
    assert (bars["INDOCO"].high, bars["INDOCO"].close, bars["INDOCO"].timestamp[:10]) == (260.0, 250.0, "2026-10-15")


def test_today_bars_is_empty_while_the_market_is_open(monkeypatch):
    monkeypatch.setattr(dhan, "_now", lambda tz: NOW.replace(hour=11))
    assert dhan.DhanProvider().get_today_bars(["INDOCO"]) == {}


def test_job_adds_todays_bar_and_replaces_an_earlier_quote_bar_with_history(monkeypatch):
    engine = create_engine("sqlite://", execution_options={"schema_translate_map": {"market_data": None}})
    EquityDailyBar.__table__.create(engine)
    EquityScreenerSnapshot.__table__.create(engine)
    Session = sessionmaker(bind=engine)
    ids = count(10_000)  # SQLite does not number a BigInteger key itself

    @event.listens_for(Session, "before_flush")
    def _number(session, *_):
        for obj in session.new:
            obj.id = obj.id or next(ids)

    days = [TODAY - timedelta(days=n) for n in range(260, 0, -1)]
    with Session() as db:
        for i, day in enumerate(days, start=1):
            # yesterday's stored bar came from the quote (101); history now says 102
            close = 101.0 if day == days[-1] else 100.0
            db.add(EquityDailyBar(id=i, symbol="INDOCO", exchange="NSE", bar_date=day, open=close, high=close, low=close, close=close, volume=1000))
        db.commit()

    class Provider:
        def list_nse_equities(self):
            return ["INDOCO"]

        def list_fno_stock_underlyings(self):
            return []

        def get_today_bars(self, symbols):
            return {"INDOCO": _bar(TODAY, 250.0)}

        def get_candle_history(self, symbol, interval, from_date, to_date):
            return [_bar(d, 102.0 if d == days[-1] else 100.0) for d in days if d >= from_date]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(scheduler, "datetime", Clock)
    monkeypatch.setattr(scheduler, "SessionLocal", Session)
    monkeypatch.setattr(scheduler, "get_provider", lambda exchange: Provider())
    monkeypatch.setattr(scheduler.nse_indices, "list_universes", lambda: [])

    scheduler._record_equity_screener_snapshot.__wrapped__()

    with Session() as db:
        stored = {b.bar_date: b.close for b in db.query(EquityDailyBar)}
        row = db.query(EquityScreenerSnapshot).one()
    assert (stored[days[-1]], stored[TODAY]) == (102.0, 250.0)
    assert row.close == 250.0
