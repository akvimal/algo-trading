"""The crossover tick must not replay old flips as fresh orders: after skipped
ticks it posts at most the latest one, only while recent, at the live price."""

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.domain.generation import engine
from app.domain.generation.rules import CandleClose

LTP = 250.0


def _tick(monkeypatch, crossovers, *, newest_age_minutes=0, interval="5min", seed=False, last_signal=True):
    """Ten candles, the newest closed `newest_age_minutes` ago; `crossovers` are
    (index, bias) pairs the scan finds. Returns (posted payloads, candles, run)."""
    step = timedelta(days=1) if interval == "daily" else timedelta(minutes=5)
    newest_start = datetime.now(timezone.utc) - step - timedelta(minutes=newest_age_minutes)
    candles = [
        CandleClose(timestamp=(newest_start - step * (9 - i)).isoformat(), close=100 + i, high=101 + i, low=99 + i)
        for i in range(10)
    ]
    run = SimpleNamespace(
        last_signal_candle_ts=newest_start - step * 9 if last_signal else None,
        pending_signal_id=None, pending_signal_prior_ts=None, last_checked_at=None,
    )
    indicator = SimpleNamespace(type="supertrend", params={"period": 10, "multiplier": 3}, name="st")
    db = SimpleNamespace(get=lambda model, key: run if model.__name__ == "EngineRun" else indicator)
    strategy = SimpleNamespace(id=uuid.uuid4(), segment="NSE", instrument_type="future", contract_day_filter="any", seed_on_activation=seed)
    rule_row = SimpleNamespace(
        id=uuid.uuid4(), interval=interval, underlying="X", underlying_type="symbol", regime_indicator_ids=[],
        rule_config={"type": "crossover", "indicator_id": str(uuid.uuid4())},
    )
    resolved = SimpleNamespace(chart_symbol="X", chart_exchange="NSE", trade_symbol="X-FUT", trade_exchange="NSE", lot_size=1, expiry=None)
    monkeypatch.setattr(engine, "find_crossovers_since", lambda *a: list(crossovers))
    monkeypatch.setattr(engine, "current_bias_at", lambda *a: "bullish")
    posted = []

    def post(payload):
        posted.append(payload)
        return {"signal_id": str(uuid.uuid4())}

    engine._run_one(db, strategy, rule_row, "X", newest_start.date(), lambda *a: resolved, lambda *a: candles, lambda *a: LTP, post)
    return posted, candles, run


def test_a_backlog_posts_only_the_latest_flip_at_the_live_price(monkeypatch):
    posted, candles, run = _tick(monkeypatch, [(2, "bullish"), (4, "bearish"), (6, "bullish"), (9, "bearish")])
    assert [(p["action"], p["price"]) for p in posted] == [("SELL", LTP)]
    assert run.last_signal_candle_ts == datetime.fromisoformat(candles[9].timestamp)


def test_a_flip_one_candle_back_still_trades(monkeypatch):
    posted, _, _ = _tick(monkeypatch, [(8, "bullish")])
    assert [p["action"] for p in posted] == ["BUY"]


def test_an_old_flip_is_not_traded(monkeypatch):
    posted, _, _ = _tick(monkeypatch, [(3, "bullish")])
    assert posted == []


def test_yesterdays_last_bar_is_not_traded_before_todays_first(monkeypatch):
    posted, _, _ = _tick(monkeypatch, [(9, "bullish")], newest_age_minutes=17 * 60)
    assert posted == []


@pytest.mark.parametrize("index, expected", [(9, 1), (8, 0)])
def test_a_daily_flip_trades_only_on_the_latest_bar(monkeypatch, index, expected):
    posted, _, _ = _tick(monkeypatch, [(index, "bullish")], interval="daily", newest_age_minutes=2 * 24 * 60)
    assert len(posted) == expected


def test_seeding_still_joins_the_current_trend_on_an_old_bar(monkeypatch):
    posted, _, _ = _tick(monkeypatch, [], newest_age_minutes=60, seed=True, last_signal=False)
    assert [p["action"] for p in posted] == ["BUY"]
