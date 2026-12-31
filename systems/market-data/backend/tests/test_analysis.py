"""GET /analysis/snapshot (app/domain/analysis.py, app/api/routes/analysis.py): parity with the browser watcher's swing and block
rule, the order block rule, zone life, no look-ahead, and the read-only key."""

import hashlib
import json
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.api.routes import analysis as route
from app.auth import Caller, require_analysis_key
from app.config import settings
from app.domain import analysis
from app.domain.analysis import build_snapshot, mcx_phase
from app.domain.market_calendar import mcx_session
from app.domain.models import Candle
from app.main import app

IST = ZoneInfo("Asia/Kolkata")
KEY = "test-analysis-key"
USER = uuid.UUID("11111111-1111-1111-1111-111111111111")
RECORDED = json.loads((Path(__file__).parent / "fixtures" / "analysis_ts_parity.json").read_text())


def candle(at, o, h, low, c, interval="1min"):
    return Candle(exchange="NSE", symbol="BANKNIFTY", interval=interval, open=o, high=h, low=low, close=c, volume=0.0, timestamp=at.isoformat(), provider="dhan")


def series(start, rows):
    return [candle(start + timedelta(minutes=i), *r) for i, r in enumerate(rows)]


# --- parity with the TypeScript ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(RECORDED))
def test_swings_match_the_browser_watcher(name):
    want = RECORDED[name]
    at = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc)
    c = [candle(at(t), o, h, low, close) for t, o, h, low, close in want["candles"]]
    assert [[s.i, s.kind, s.price, s.known_at] for s in analysis.find_swings(c)] == want["swings"]
    assert want["swings"], "a fixture with no swings checks nothing"


# --- order blocks --------------------------------------------------------------------------------------------------------------------

# A swing low of 98 (third candle), then an up candle, then a move down through it that leaves a gap under that up candle.
BASE = [(100, 101, 99, 100), (100, 101, 99, 100), (100, 100, 98, 99), (99, 101, 99, 100), (100, 101, 99, 100)]
ORIGIN = (100, 102, 99.5, 101)


def blocks_of(*after):
    return analysis.find_blocks(series(T0, BASE + [ORIGIN, *after]))


def test_the_block_is_the_candle_before_a_move_that_breaks_a_swing_and_leaves_a_gap():
    got = blocks_of((101, 101, 96, 96.5), (96.5, 97, 95, 95.5))  # closes under 98; its high 97 stays under the origin's low 99.5
    assert got == [analysis.Block("bearish", 99.5, 102, T0 + timedelta(minutes=5), T0 + timedelta(minutes=7))]
    assert blocks_of((101, 101, 96, 96.5)) == []  # the gap is not known until the next candle closes


def test_no_block_without_a_gap_or_without_a_break():
    assert blocks_of((101, 101, 96, 96.5), (96.5, 99.8, 95, 95.5)) == []  # the third candle reaches back into the origin
    assert blocks_of((101, 101, 98.5, 98.6), (98.6, 99, 98.2, 98.4), (98.4, 98.5, 98.1, 98.2)) == []  # never closes under 98


def test_a_doji_is_part_of_the_move_and_an_opposite_candle_ends_it():
    move = [(101, 101, 96, 96.5), (96.5, 97, 95, 95.5)]
    assert [b.origin_at for b in blocks_of((101, 101.5, 100, 101), *move)] == [T0 + timedelta(minutes=5)]
    assert T0 + timedelta(minutes=5) not in [b.origin_at for b in blocks_of((101, 101.5, 100, 101.2), *move)]


def test_the_zones_read_off_the_chart_on_22_december():
    recorded = json.loads((Path(__file__).parent / "fixtures" / "banknifty_1min_2026-12-22.json").read_text())
    c = [candle(datetime.fromisoformat(f"2026-12-22T{t}:00+05:30"), *ohlc) for t, *ohlc in recorded]
    got = {b.origin_at.strftime("%H:%M"): (b.side, b.low, b.high) for b in analysis.find_blocks(c)}
    assert got["09:34"] == ("bearish", 62531.95, 62619.75)
    assert got["11:06"] == ("bearish", 62414.55, 62446.0)
    assert got["11:14"] == ("bearish", 62358.75, 62374.5)
    assert got["11:34"] == ("bearish", 62287.7, 62307.75)


# --- zone life -----------------------------------------------------------------------------------------------------------------------

T0 = datetime(2026, 12, 21, 10, 0, tzinfo=IST)
ZONE = analysis.Block("bullish", 99.0, 102.0, T0 - timedelta(minutes=2), T0 - timedelta(minutes=1))
AWAY, TOUCH = (105, 106, 104, 105), (103, 104, 101, 103)


def test_a_zone_tested_three_times_stays_live():
    one_min = series(T0, [AWAY, TOUCH, TOUCH, AWAY, TOUCH, AWAY, TOUCH] + [AWAY] * 40)
    assert analysis.zone_life(ZONE, one_min, 1) == analysis.ZoneLife(None, 3)


def test_a_1min_close_beyond_the_far_edge_ends_it_and_later_touches_do_not_count():
    one_min = series(T0, [AWAY, TOUCH, (100, 101, 97, 98), AWAY, TOUCH])
    assert analysis.zone_life(ZONE, one_min, 1) == analysis.ZoneLife(T0 + timedelta(minutes=3), 1)


def test_a_wick_beyond_the_far_edge_does_not_end_it_and_a_supply_zone_mirrors():
    assert analysis.zone_life(ZONE, series(T0, [(103, 104, 95, 103)]), 1).broken_at is None
    supply = analysis.Block("bearish", 99.0, 102.0, ZONE.origin_at, ZONE.confirmed_at)
    assert analysis.zone_life(supply, series(T0, [(100, 103, 99, 102)]), 1).broken_at is None
    assert analysis.zone_life(supply, series(T0, [(100, 103, 99, 102.5)]), 1).broken_at is not None


def test_counting_starts_after_the_confirming_candle_of_that_timeframe_has_closed():
    block = analysis.Block("bullish", 99.0, 102.0, T0 - timedelta(minutes=30), T0 - timedelta(minutes=15))
    inside = [(100, 101, 97, 98)]  # would end the zone, but is still part of the 15min confirming candle
    assert analysis.zone_life(block, series(T0 - timedelta(minutes=1), inside + [AWAY]), 15) == analysis.ZoneLife(None, 0)


# --- phase and OI --------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "clock, phase",
    [("09:14", None), ("09:15", "gap"), ("09:30", "reversal"), ("10:30", "normal"), ("14:00", "late"), ("15:30", None)],
)
def test_phase(clock, phase):
    assert analysis.phase_of(datetime.fromisoformat(f"2026-12-21T{clock}:00+05:30"), False) == phase
    assert analysis.phase_of(datetime.fromisoformat(f"2026-12-21T{clock}:00+05:30"), True) is None


def rows(ce, pe, expiry="2026-12-29", strikes=(100, 200)):
    return [{"expiry": expiry, "strike": s, "ce_oi": ce, "pe_oi": pe} for s in strikes]


def test_oi_shift_is_put_change_less_call_change_over_total_now():
    snapshots = {T0 - timedelta(minutes=15): rows(100, 100), T0 - timedelta(minutes=5, seconds=20): rows(100, 110), T0: rows(110, 130)}
    got = analysis.oi_shift(snapshots, T0 + timedelta(seconds=30))
    assert got == {"age_seconds": 30, "shift_5m": round((40 - 20) / 480 * 100, 2), "shift_15m": round((60 - 20) / 480 * 100, 2)}


def test_oi_shift_is_null_without_a_snapshot_near_enough_or_across_expiries():
    gap = {T0 - timedelta(minutes=40): rows(100, 100), T0: rows(110, 130)}
    assert analysis.oi_shift(gap, T0)["shift_5m"] is None
    rolled = {T0 - timedelta(minutes=5): rows(100, 100, expiry="2026-12-22"), T0: rows(110, 130)}
    assert analysis.oi_shift(rolled, T0)["shift_5m"] is None
    assert analysis.oi_shift({T0: rows(1, 1)}, T0 - timedelta(seconds=1)) == {"shift_5m": None, "shift_15m": None, "age_seconds": None}


# --- no look-ahead -------------------------------------------------------------------------------------------------------------------


def session(day, seed_name):
    """A full 375-minute session made from a recorded walk."""
    values = RECORDED[seed_name]["candles"][:375]
    return series(datetime.combine(day, analysis.SESSION_OPEN, tzinfo=IST), [tuple(v[1:]) for v in values])


DAY1, DAY2 = datetime(2026, 12, 18).date(), datetime(2026, 12, 21).date()


def snapshot_at(as_of, one_min, daily, oi):
    return analysis.build_snapshot("BANKNIFTY", as_of, one_min, daily, oi, "2026-12-29", False, 5)


@pytest.mark.parametrize("clock", ["09:16", "10:47", "13:02", "15:29"])
def test_candles_after_as_of_do_not_change_the_response(clock):
    as_of = datetime.fromisoformat(f"2026-12-21T{clock}:30+05:30")
    everything = session(DAY1, "walk_1") + session(DAY2, "walk_2")
    daily = [candle(datetime.combine(d, datetime.min.time(), tzinfo=IST), 1, 2, 0.5, 1.5, "daily") for d in (DAY1, DAY2)]
    oi = {datetime.fromisoformat(f"2026-12-21T{t}:00+05:30"): rows(100 + i, 200 + 3 * i) for i, t in enumerate(["09:15", "09:20", "10:45", "15:30"])}
    then = [c for c in everything if analysis.start_of(c) + timedelta(minutes=1) <= as_of]
    full = snapshot_at(as_of, everything, daily, oi)
    assert full == snapshot_at(as_of, then, daily[:1], {t: r for t, r in oi.items() if t <= as_of})
    assert full["zones"] or clock == "09:16"
    assert all(datetime.fromisoformat(s["known_at"]) <= as_of for s in full["swings"])
    assert full["previous_day"]["date"] == DAY1.isoformat()


def test_snapshot_reports_missing_data_as_warnings():
    got = analysis.build_snapshot("NIFTY", datetime(2026, 12, 20, 11, tzinfo=IST), [], [], {}, None, True, 5)
    assert got["price"] is None and got["phase"] is None and got["is_expiry_day"] is None and got["zones"] == []
    for expected in ("market closed", "no candles", "no previous day candle", "missing OI", "nearest expiry unknown"):
        assert any(w.startswith(expected) for w in got["warnings"]), expected


def test_stale_candles_and_dropped_buckets_are_warned_about():
    one_min = session(DAY2, "walk_2")[:60]
    del one_min[10]
    got = snapshot_at(datetime(2026, 12, 21, 10, 30, tzinfo=IST), one_min, [], {})
    assert any(w.startswith("stale data: the last closed 1min candle is 15 minutes old") for w in got["warnings"])
    assert any(w.startswith("1 3min candle(s) left out") for w in got["warnings"])


# --- the route and the key -----------------------------------------------------------------------------------------------------------


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr(settings, "analysis_key_sha256", hashlib.sha256(KEY.encode()).hexdigest())
    monkeypatch.setattr(settings, "analysis_key_user_id", str(USER))


@pytest.fixture
def client():
    return TestClient(app)  # no "with": the startup jobs must not run


def test_missing_or_wrong_key_is_401(key, client):
    url = "/analysis/snapshot?exchange=NSE&symbol=BANKNIFTY"
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"X-Analysis-Key": "nope"}).status_code == 401
    assert client.get(url, headers={"Authorization": f"Bearer {KEY}"}).status_code == 401


@pytest.mark.parametrize("field", ["analysis_key_sha256", "analysis_key_user_id"])
def test_unset_means_off(key, monkeypatch, field):
    monkeypatch.setattr(settings, field, "")
    with pytest.raises(HTTPException) as err:
        require_analysis_key(KEY)
    assert err.value.status_code == 401


def test_only_the_snapshot_get_accepts_the_key():
    def uses_key(dependant):
        return any(d.call is require_analysis_key or uses_key(d) for d in dependant.dependencies)

    found = [(r.path, sorted(r.methods)) for r in app.routes if isinstance(r, APIRoute) and uses_key(r.dependant)]
    assert found == [("/analysis/snapshot", ["GET"])]


@pytest.mark.parametrize(
    "method, path",
    [
        ("post", "/dhan/orders"),
        ("put", "/dhan/orders/1?exchange=NSE"),
        ("delete", "/dhan/orders/1?exchange=NSE"),
        ("post", "/internal/dhan/orders"),
        ("put", "/dhan/credentials"),
        ("post", "/dhan/renew-token"),
        ("post", "/dhan/feed/subscribe"),
    ],
)
def test_the_key_is_refused_on_protected_write_routes(key, client, method, path):
    response = client.request(method, path, headers={"X-Analysis-Key": KEY}, json={})
    assert response.status_code in (401, 403)


@pytest.mark.parametrize("query", ["exchange=NSE&symbol=RELIANCE", "exchange=MCX&symbol=NIFTY", "exchange=NSE&symbol=GOLDM", "exchange=NSE&symbol=NIFTY&as_of=2999-01-01T10:00:00"])
def test_unsupported_requests_are_422(key, client, query):
    assert client.get(f"/analysis/snapshot?{query}", headers={"X-Analysis-Key": KEY}).status_code == 422


def test_a_past_request_uses_the_key_users_credentials_and_the_recorded_expiry(monkeypatch):
    seen = []
    provider = SimpleNamespace(
        resolve_underlying=lambda s: SimpleNamespace(chart_symbol=s),
        get_expiry_list=lambda *a: pytest.fail("a past request must not ask for today's expiries"),
        get_ltp=lambda *a: pytest.fail("a past request has no live price"),
    )
    monkeypatch.setattr(route, "get_provider", lambda exchange: provider)
    monkeypatch.setattr(route, "data_credentials", lambda caller, exchange: seen.append(caller.user_id) or "creds")
    monkeypatch.setattr(route, "is_nse_closed", lambda day: False)

    def fetch(p, exchange, symbol, interval, from_date, to_date, credentials):
        seen.append(credentials)
        return session(DAY2, "walk_2") if interval == "1min" else []

    monkeypatch.setattr(route, "fetch_candle_history_cached", fetch)
    recorded = SimpleNamespace(recorded_at=datetime(2026, 12, 21, 5, 25, tzinfo=timezone.utc), expiry="2026-12-29", strike=100.0, ce_oi=1, pe_oi=2)
    monkeypatch.setattr(route, "_oi_snapshots", lambda db, exchange, symbol, as_of: {recorded.recorded_at.astimezone(IST): rows(1, 2)})

    got = route.get_snapshot("nse", "banknifty", datetime(2026, 12, 21, 11, 0), Caller(user_id=USER), db=None)
    assert seen == [USER, "creds", "creds"]
    assert got["symbol"] == "BANKNIFTY" and got["as_of"] == "2026-12-21T11:00:00+05:30"
    assert got["nearest_expiry"] == "2026-12-29" and got["is_expiry_day"] is False
    assert got["oi"]["age_seconds"] == 300 and got["price"] is not None and got["ltp"] is None


@pytest.mark.parametrize("day, expected", [
    ("2026-12-22", (time(9, 0), time(23, 55))),
    ("2026-10-09", (time(9, 0), time(23, 30))),  # US summer time
    ("2026-10-20", (time(17, 0), time(23, 30))),  # Dussehra: morning closed
    ("2026-12-25", None),
    ("2026-12-19", None),  # Saturday
])
def test_mcx_session(day, expected):
    assert mcx_session(date.fromisoformat(day)) == expected


@pytest.mark.parametrize("clock, phase", [("08:59", None), ("09:00", "morning"), ("17:00", "evening"), ("23:54", "evening"), ("23:55", None)])
def test_mcx_phase(clock, phase):
    assert mcx_phase(datetime.fromisoformat(f"2026-12-22T{clock}:00+05:30"), (time(9, 0), time(23, 55))) == phase
    assert mcx_phase(datetime.fromisoformat(f"2026-12-22T{clock}:00+05:30"), None) is None


def test_the_bucket_the_mcx_close_cuts_short_is_not_reported_missing():
    start = datetime.fromisoformat("2026-12-21T23:30:00+05:30")
    one_min = [candle(start + timedelta(minutes=i), 100, 101, 99, 100) for i in range(25)]  # 23:30 to 23:54
    as_of = datetime.fromisoformat("2026-12-22T09:00:00+05:30")
    hours = lambda _: (time(9, 0), time(23, 55))
    got = build_snapshot("GOLDM", as_of, one_min, [], {}, None, False, 3, hours=hours)
    assert not any("left out" in w for w in got["warnings"]) and got["phase"] == "morning"
    nse = build_snapshot("GOLDM", as_of, one_min, [], {}, None, False, 3)
    assert any("left out" in w for w in nse["warnings"])


def test_only_an_mcx_snapshot_carries_5min_data():
    start = datetime.fromisoformat("2026-12-22T09:00:00+05:30")
    one_min = [candle(start + timedelta(minutes=i), 100, 101, 99, 100) for i in range(12)]
    as_of = start + timedelta(minutes=12)
    got = build_snapshot("GOLDM", as_of, one_min, [], {}, None, False, 3, hours=lambda _: (time(9, 0), time(23, 55)))
    assert [c["at"][11:16] for c in got["candles_5min"]] == ["09:00", "09:05"]
    assert "candles_5min" not in build_snapshot("NIFTY", as_of, one_min, [], {}, None, False, 3)
