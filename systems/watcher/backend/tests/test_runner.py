from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace

from app import db, runner
from app.rules import Candle, Zone

NOW = datetime(2026, 12, 16, 10, 3, 9, tzinfo=timezone.utc)
BAR = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
ZONE = Zone("demand", 100.0, 98.0, BAR - timedelta(hours=2))
CFG = SimpleNamespace(
    entry_interval="3min", structure_interval="15min", swing_lookback=5, ob_lookback=20,
    min_risk_reward=1.5, oi_rule="agree", oi_window="15m",
)


class Session:
    """Keeps added rows by primary key."""

    def __init__(self):
        self.rows = {}

    def get(self, model, key):
        return self.rows.get((model, key))

    def add(self, row):
        key = tuple(getattr(row, c.name) for c in row.__table__.primary_key.columns)
        self.rows[(type(row), key if len(key) > 1 else key[0])] = row

    def commit(self):
        pass

    def of(self, model):
        return [r for (m, _), r in self.rows.items() if m is model]


def _source(bar_at, score=1.0):
    quiet = [Candle(bar_at - timedelta(minutes=3 * (20 - i)), 102, 102.5, 101.5, 102) for i in range(20)]
    entry = quiet + [Candle(bar_at, 101, 101.6, 99, 101.4)]
    higher = [Candle(bar_at - timedelta(hours=1), 105, 120, 104, 110)]
    return SimpleNamespace(
        candles=lambda s, i, d: entry if i == "3min" else higher,
        structure=lambda *a: ("up", [ZONE]),
        oi_score=lambda *a: score,
    )


def test_the_last_closed_bar_waits_for_the_provider_to_settle():
    assert runner.last_closed_bar(NOW, "3min") == BAR
    assert runner.last_closed_bar(NOW - timedelta(seconds=5), "3min") == BAR - timedelta(minutes=3)


def test_a_setup_is_recorded_once_per_zone():
    session = Session()
    assert runner.check_symbol(session, CFG, "BTCUSD", BAR, _source(BAR))
    later = BAR + timedelta(minutes=3)
    assert runner.check_symbol(session, CFG, "BTCUSD", later, _source(later))
    assert len(session.of(db.SetupRow)) == 1
    assert sorted(o.outcome for o in session.of(db.ObservationRow)) == ["setup", "watching"]


def test_a_missing_candle_records_nothing_and_asks_to_retry():
    session = Session()
    assert not runner.check_symbol(session, CFG, "BTCUSD", BAR + timedelta(minutes=3), _source(BAR))
    assert session.rows == {}


def test_the_time_window_is_india_time_and_may_span_midnight():
    assert runner.in_window(NOW, None, None)
    assert runner.in_window(NOW, time(15, 0), time(16, 0))  # 10:03 UTC is 15:33 IST
    assert not runner.in_window(NOW, time(9, 0), time(10, 0))
    assert runner.in_window(NOW, time(14, 0), time(2, 0))


def test_a_stall_alerts_once_and_says_when_data_returns(monkeypatch):
    sent = []
    monkeypatch.setattr(runner, "send_telegram", sent.append)
    stall = runner.Stall()
    for minutes in (0, 4, 6, 8):
        stall.bad("BTCUSD", NOW + timedelta(minutes=minutes))
    stall.good("BTCUSD")
    stall.good("BTCUSD")
    assert len(sent) == 2 and "no market data" in sent[0] and "again" in sent[1]
