from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from app.domain import fundamentals, price_plan as p
from app.domain.models import Candle

NOW = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)


def bar(o, h, low, c, day=date(2026, 1, 1)):
    return Candle(exchange="NSE", symbol="X", interval="daily", open=o, high=h, low=low, close=c, volume=1.0, timestamp=f"{day.isoformat()}T00:00:00", provider="test")


def weekdays(prices):
    day, out = date(2025, 1, 6), []
    for price in prices:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        out.append(bar(price, price + 1, price - 1, price, day))
        day += timedelta(days=1)
    return out


def swinging(low, high, last, legs=8):
    """Price walking between `low` and `high`, then on to `last`: each end is a weekly turning point."""
    prices = [low + (high - low) / 2]
    targets = [low, high] * legs + [last]
    for target in targets:
        start = prices[-1]
        prices += [start + (target - start) * i / 30 for i in range(1, 31)]
    return weekdays(prices)


def plan_row(**over):
    base = dict(status="waiting", entry=100.0, stop=90.0, target1=130.0, expires_on=date(2027, 1, 20), quantity=None, entry_price=None,
                half_exit_price=None, highest_close=None, exit_price=None, pnl=None)
    return SimpleNamespace(**{**base, **over})


def test_zones_come_from_repeated_turns():
    plan, zones = p.build_plan(swinging(100, 200, 130))
    assert [(round(z.lo), round(z.hi)) for z in zones] == [(99, 99), (201, 201)]
    assert plan.armed and plan.entry == 99 and plan.target1 == 201 and plan.stop < 99


def test_a_plan_with_nothing_above_is_not_armed():
    plan, _ = p.build_plan(swinging(100, 200, 260))
    assert not plan.armed and plan.reason == "no zone above to aim at"


def test_short_history_gives_no_plan():
    plan, zones = p.build_plan(weekdays([100] * 40))
    assert not plan.armed and zones == [] and plan.reason == "too little price history"


def test_history_before_an_unadjusted_split_is_dropped():
    history = weekdays([1000, 1010, 100, 101])
    assert [c.close for c in p.since_last_break(history)] == [100, 101]


def test_entry_needs_a_touch_and_a_close_that_holds():
    row = plan_row()
    assert p.step(row, bar(105, 106, 101, 104), NOW) is None  # never reached the level
    assert p.step(row, bar(101, 102, 88, 89), NOW) is None  # touched, then closed under the stop
    assert p.step(row, bar(101, 106, 99, 105), NOW) is None  # ran away before the close
    assert p.step(row, bar(101, 102, 99, 100.5), NOW)[0] == "entry"
    assert row.status == "open" and row.quantity == p.quantity(100.5, 90)


def test_half_off_at_the_target_then_the_stop_trails_up_only():
    row = plan_row(status="open", entry_price=100.0, quantity=100, highest_close=100.0)
    assert p.step(row, bar(125, 131, 124, 129), NOW)[0] == "target"
    assert row.status == "trailing" and row.stop == 100 and row.half_exit_price == 130

    assert p.end_of_day(row, date(2026, 12, 29), 150, atr=10)[0] == "trail"
    assert row.stop == 130
    assert p.end_of_day(row, date(2026, 12, 30), 140, atr=10) is None  # a lower close never lowers it
    assert row.stop == 130

    event, detail = p.step(row, bar(132, 133, 128, 129), NOW)
    assert event == "exit" and row.status == "closed" and row.pnl == 50 * 30 + 50 * 30 and "trailing stop" in detail


def test_a_candle_reaching_both_counts_as_the_stop_and_a_gap_fills_at_the_open():
    row = plan_row(status="open", entry_price=100.0, quantity=10, highest_close=100.0)
    assert p.step(row, bar(85, 140, 80, 120), NOW)[0] == "exit"
    assert row.exit_price == 85 and row.pnl == -150


def test_waiting_plans_cancel_or_expire():
    row = plan_row()
    assert p.end_of_day(row, date(2026, 12, 28), 89, atr=5)[0] == "cancelled"
    row = plan_row()
    assert p.end_of_day(row, date(2027, 1, 20), 120, atr=5)[0] == "expired"


def test_quantity_risks_one_percent_capped_by_position_size():
    assert p.quantity(630, 598) == 312
    assert p.quantity(1000, 999) == 200


FIGURES = dict(sector="Basic Materials", sales_growth_1y=5.0, sales_growth_3y=-2.8, profit_growth_1y=10.7, profit_growth_3y=-3.3,
               roce=10.7, margin_change=0.2, debt_to_equity=0.25, cfo_to_profit=1.9, pe=30.0, loss=False)


def test_score_leaves_out_what_could_not_be_read_and_rescales():
    result = fundamentals.score(FIGURES)
    assert result["coverage"] == 90 and result["parts"]["ownership"]["available"] == 0
    assert result["parts"]["growth"]["points"] == 7.5 and result["total"] == round(53.5 / 90 * 100, 1)


def test_banks_and_thin_data_are_not_scored():
    assert fundamentals.score({**FIGURES, "sector": "Financial Services"})["total"] is None
    thin = fundamentals.score({"pe": 10.0, "roce": 30.0})
    assert thin["total"] is None and thin["coverage"] == 30


def test_a_loss_scores_nothing_for_valuation():
    assert fundamentals.score({**FIGURES, "pe": None, "loss": True})["parts"]["valuation"] == {"points": 0, "weight": 15, "available": 15, "items": [{"key": "pe", "value": None, "points": 0, "weight": 15, "rule": "up to 15 = 15, 25 = 10, 40 = 6, above = 2, loss = 0"}]}


def test_the_scheduled_job_runs_to_the_end(monkeypatch):
    from app import scheduler

    class Friday(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 24, 17, 20, tzinfo=tz)

    sent = []
    monkeypatch.setattr(scheduler, "datetime", Friday)
    monkeypatch.setattr(scheduler, "SessionLocal", lambda: SimpleNamespace(close=lambda: None, rollback=lambda: None))
    monkeypatch.setattr(scheduler, "get_provider", lambda exchange: None)
    monkeypatch.setattr(scheduler, "send_telegram", sent.append)
    monkeypatch.setattr(scheduler.mover_scan, "find_movers", lambda db, today: (date(2026, 12, 24), [("X", 5.0)]))
    monkeypatch.setattr(scheduler.mover_scan, "evening", lambda db, day: [])
    monkeypatch.setattr(scheduler.mover_scan, "scan_one", lambda *args: "armed")
    scheduler._record_mover_scan.__wrapped__()
    assert "X +5%: armed" in sent[0]



def test_the_scheduled_job_skips_a_market_holiday(monkeypatch):
    from app import scheduler

    class Christmas(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 25, 17, 20, tzinfo=tz)

    def unexpected(*args):
        raise AssertionError("the scan ran on a holiday")

    monkeypatch.setattr(scheduler, "datetime", Christmas)
    monkeypatch.setattr(scheduler.mover_scan, "find_movers", unexpected)
    scheduler._record_mover_scan.__wrapped__()
