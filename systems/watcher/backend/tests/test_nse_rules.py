"""Rules profile nse-3m-1m-v1. Each case is written for a long at a demand zone; `mirror` turns it into the short."""

from datetime import datetime, timedelta

import pytest

from app import nse_rules as r
from app.mcx_rules import MCX

START = datetime.fromisoformat("2026-12-22T10:00:00+05:30")


def candle(i, low, high, close):
    return {"at": (START + timedelta(minutes=i)).isoformat(), "open": close, "high": high, "low": low, "close": close, "volume": 1}


def mirror_price(p):
    return None if p is None else 1000 - p


def mirror(snapshot):
    other = {"high": "low", "low": "high", "demand": "supply", "supply": "demand"}
    s = dict(snapshot)
    s["candles"] = [dict(c, open=1000 - c["open"], high=1000 - c["low"], low=1000 - c["high"], close=1000 - c["close"]) for c in s["candles"]]
    s["zones"] = [dict(z, kind=other[z["kind"]], low=1000 - z["high"], high=1000 - z["low"]) for z in s["zones"]]
    s["swings"] = [dict(w, kind=other[w["kind"]], price=1000 - w["price"]) for w in s["swings"]]
    p = s["previous_day"]
    s["previous_day"] = None if p is None else {"high": 1000 - p["low"], "low": 1000 - p["high"], "close": 1000 - p["close"]}
    s["price"], s["ltp"] = mirror_price(s["price"]), mirror_price(s["ltp"])
    return s


def zone(tf="3min", low=495, high=500, tests=1, status="live", kind="demand", origin="2026-12-22T09:30:00+05:30"):
    return {"tf": tf, "kind": kind, "low": low, "high": high, "origin_at": origin, "status": status, "tests": tests}


def snapshot(**kw):
    """Price falls from 510, wicks into the 495-500 zone and closes at 502. The last candle's test low is 498."""
    candles = [candle(i, 505, 507, 506) for i in range(18)] + [candle(18, 501, 506, 502), candle(19, 498, 503, 502)]
    base = dict(
        phase="normal", warnings=[], candles=candles, zones=[zone()], price=502, ltp=None, is_expiry_day=False,
        swings=[{"tf": "3min", "kind": "high", "price": 530}], previous_day=None,
    )
    base.update(kw)
    return base


NONE = r.History({})
KEY = r.ZoneKey("3min", "demand", "2026-12-22T09:30:00+05:30")


def both(snap, history=NONE):
    """The verdict for the long, after checking the mirrored short agrees."""
    long = r.evaluate(snap, history)
    short_history = r.History(
        {r.ZoneKey(k.tf, "supply", k.origin_at): v for k, v in history.used_tests.items()},
        frozenset(r.ZoneKey(k.tf, "supply", k.origin_at) for k in history.open_zones), history.open_count, history.entries_today,
    )
    short = r.evaluate(mirror(snap), short_history)
    assert (short.verdict, short.test_number) == (long.verdict, long.test_number)
    if long.direction:
        assert (long.direction, short.direction) == ("long", "short")
        for a, b in ((long.entry, short.entry), (long.stop, short.stop), (long.target, short.target)):
            assert b == pytest.approx(mirror_price(a), abs=0.02) if a is not None else b is None
    return long


def test_setup_with_stop_beyond_this_test_and_the_next_level_as_target():
    got = both(snapshot())
    assert (got.verdict, got.direction, got.entry, got.target) == ("setup", "long", 502, 530)
    assert got.stop == pytest.approx(498 - 0.5 * r.atr(snapshot()["candles"]), abs=0.01)  # not the zone's far edge, 495


def test_the_live_price_is_the_entry():
    assert both(snapshot(ltp=503)).entry == 503


@pytest.mark.parametrize("test_number, used, verdict", [(1, set(), "setup"), (2, {1}, "setup"), (3, {1, 2}, "setup"), (4, {1, 2, 3}, "watching")])
def test_second_and_third_tests_trigger_and_the_fourth_does_not(test_number, used, verdict):
    assert both(snapshot(zones=[zone(tests=test_number)]), r.History({KEY: used})).verdict == verdict


@pytest.mark.parametrize("change, history", [
    (dict(zones=[zone(tests=0)]), NONE),
    (dict(), r.History({KEY: {1}})),
    (dict(zones=[zone(tests=2)]), r.History({KEY: {1}}, frozenset({KEY}), 1, 1)),
    (dict(zones=[zone(status="broken")]), NONE),
    (dict(zones=[zone(tf="15min")]), NONE),
    (dict(zones=[zone(high=497, low=495)]), NONE),  # not touched
    (dict(zones=[zone(high=504)]), NONE),  # touched but closed inside
])
def test_no_setup(change, history):
    assert both(snapshot(**change), history).verdict == "watching"


@pytest.mark.parametrize("change, history, reason", [
    (dict(swings=[{"tf": "3min", "kind": "high", "price": 508}]), NONE, "under 2"),
    (dict(swings=[]), NONE, "no support or resistance"),
    (dict(is_expiry_day=True), NONE, "expiry day"),
    (dict(), r.History({}, open_count=1), "already open"),
    (dict(), r.History({}, entries_today=4), "4 entries already"),
])
def test_skipped_setups(change, history, reason):
    got = both(snapshot(**change), history)
    assert got.verdict == "skipped" and reason in got.reason


def test_target_is_beyond_the_nearest_minor_swing():
    candles = snapshot()["candles"]
    candles[5] = candle(5, 505, 515, 506)  # a 1min swing high at 515
    swings = [{"tf": "3min", "kind": "high", "price": 512}, {"tf": "15min", "kind": "high", "price": 540}]
    assert both(snapshot(candles=candles, swings=swings)).target == 540


def test_levels_include_15min_zone_edges_and_the_previous_day():
    s = snapshot(zones=[zone(), zone("15min", 520, 524, kind="supply")], previous_day={"high": 560, "low": 400, "close": 517})
    assert r.levels(s) == [400, 517, 520, 524, 530, 560]


def test_3min_is_preferred_over_1min_and_then_the_nearer_stop():
    assert both(snapshot(zones=[zone("1min"), zone("3min")])).zone.tf == "3min"


@pytest.mark.parametrize("minute, verdict", [(-61, "watching"), (-44, "setup"), (239, "setup"), (240, "watching")])
def test_entry_hours_are_0917_to_1400(minute, verdict):
    """The last candle closes at START + minute + 1: 09:00, 09:17, 14:00, 14:01."""
    candles = [dict(c, at=(START + timedelta(minutes=minute - 19 + i)).isoformat()) for i, c in enumerate(snapshot()["candles"])]
    assert both(snapshot(candles=candles)).verdict == verdict


@pytest.mark.parametrize("change", [dict(phase=None), dict(warnings=["stale data: the last closed 1min candle is 5 minutes old"])])
def test_closed_market_and_stale_candles_give_nothing(change):
    assert both(snapshot(**change)).verdict == "no_data"


def test_stale_oi_does_not_matter():
    assert both(snapshot(warnings=["stale data: the last OI snapshot is 20 minutes old"])).verdict == "setup"


# --- managing --------------------------------------------------------------------------------------------------------------------------


def managed(candles, direction="long", stop=496.0, target=530.0, swings=()):
    trade = r.Trade("long", 502.0, 496.0, stop, target, START)
    snap = snapshot(candles=candles, swings=[{"tf": "3min", "kind": "high", "price": p} for p in swings])
    long = r.manage(snap, trade)
    short = r.manage(mirror(snap), r.Trade("short", 498.0, 504.0, 1000 - stop, 1000 - target, START))
    assert short == (mirror_price(long[0]), mirror_price(long[1]), long[2])
    return long


def test_nothing_moves_before_1r():
    assert managed([candle(i, 501, 507, 505) for i in range(5)]) == (None, None, False)


def test_at_1r_the_stop_goes_to_the_entry():
    assert managed([candle(i, 505, 508.5, 507) for i in range(5)]) == (502.0, None, True)


def test_trails_beyond_a_new_1min_swing_and_never_loosens():
    lows = [510, 509, 506, 509, 511, 512]
    candles = [candle(i, low, low + 4, low + 3) for i, low in enumerate(lows)]
    stop, _, _ = managed(candles, stop=502.0)
    assert 502 < stop < 506
    assert managed(candles, stop=509.0)[0] is None


def test_at_80_percent_the_target_moves_to_the_next_level():
    candles = [candle(i, 505, 525, 524) for i in range(5)]
    assert managed(candles, swings=[530, 545])[1] == 545
    assert managed([candle(i, 505, 523, 522) for i in range(5)], swings=[545])[1] is None


@pytest.mark.parametrize("minutes", [3, 5])
def test_a_longer_trigger_candle_uses_its_whole_range(minutes):
    """The wick into the zone is in an earlier minute of the candle; the last minute does not touch it."""
    candles = snapshot()["candles"]
    candles[-2], candles[-1] = candle(18, 498, 503, 501), candle(19, 501, 503, 502)
    assert r.evaluate(snapshot(candles=candles), NONE, 1).verdict == "watching"
    got = r.evaluate(snapshot(candles=candles), NONE, minutes)
    assert (got.verdict, got.direction) == ("setup", "long")
    assert got.stop == pytest.approx(498 - 0.5 * r.atr(candles), abs=0.01)


def test_a_trigger_candle_with_a_missing_minute_is_not_judged():
    candles = snapshot()["candles"]
    del candles[-2]
    assert r.evaluate(snapshot(candles=candles), NONE, 3).verdict == "no_data"


def test_interval_boundaries_are_counted_from_the_open():
    assert [m for m in range(16, 25) if r.ends_interval(START.replace(hour=9, minute=m), 3)] == [18, 21, 24]
    assert r.version(1) == r.PROFILE and r.version(3) != r.PROFILE


@pytest.mark.parametrize("prices, expected", [
    ((470, 520, 480, 530), "long"),
    ((480, 530, 470, 520), "short"),
    ((470, 530, 480, 520), None),  # higher low, lower high
])
def test_trend_is_the_last_two_swings_of_each_kind(prices, expected):
    swings = [{"tf": "15min", "kind": k, "price": p} for k, p in zip(("low", "high", "low", "high"), prices)]
    assert r.trend({"swings": swings}, "15min") == expected


def test_mcx_only_takes_a_setup_with_the_15min_trend():
    def judged(prices):
        swings = [{"tf": "15min", "kind": k, "price": p} for k, p in zip(("low", "high", "low", "high"), prices)]
        s = snapshot(zones=[zone("15min")], swings=swings)
        return r.evaluate(dict(s, candles_5min=s["candles"]), NONE, 5, MCX)

    up, down = judged((470, 520, 480, 530)), judged((480, 530, 470, 520))
    assert (up.verdict, up.direction) == ("setup", "long")
    assert down.verdict == "skipped" and down.reason == "not with the 15min trend (down)"


def test_mcx_ignores_1min_and_3min_zones():
    for tf in ("1min", "3min"):
        s = snapshot(zones=[zone(tf)])
        got = r.evaluate(dict(s, candles_5min=s["candles"]), NONE, 5, MCX)
        assert got.verdict == "watching" and got.reason == "no rejection at a 5min or 15min zone"
