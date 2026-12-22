"""The facts behind GET /analysis/snapshot: swings, order blocks, zone life, session phase and OI shift. Pure functions over plain
candles, no network or database (docs/specs/analysis-api/phase-1-data-api.md).

find_swings is a port of the browser watcher's systems/web/frontend/src/watcher/structure.ts. tests/test_analysis.py checks it
against output recorded from a run of the TypeScript (scripts/gen-analysis-fixtures.ts) - change one side and regenerate.

The order block rule (find_blocks) belongs to this API alone: NOT the watcher's blocks.ts (a large candle right after the block)
and NOT order_blocks.py, which draws the chart's structure overlay (a 20-candle range break, no gap needed). A zone stays live
until a 1min candle closes beyond its far edge (zone_life), with no rejection, leaving or expiry rule.

No look-ahead: every function only sees what it is given, so the caller passes candles closed, and OI recorded, at or before
`as_of`. A swing is only listed once the candles to its right have closed (`known_at`)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable, NamedTuple, Optional

from app.domain.candle_aggregation import aggregate_candles
from app.domain.models import Candle

SWING_SIZE = 2  # swingSize in watcher/types.ts

TIMEFRAMES = {"1min": 1, "3min": 3, "15min": 15}
SWINGS_PER_TIMEFRAME = 10
RECENT_CANDLES = 60
MCX_TIMEFRAMES = {**TIMEFRAMES, "5min": 5}  # MCX rules trade 5min zones; NSE responses are unchanged
STALE_CANDLE_SECONDS = 3 * 60
STALE_OI_SECONDS = 10 * 60
# How far from exactly 5 / 15 minutes earlier a snapshot may be: the recorder runs every 5 minutes, give or take its own run time.
OI_MATCH_TOLERANCE_SECONDS = 90

SESSION_OPEN, SESSION_CLOSE = time(9, 15), time(15, 30)
_PHASES = ((time(9, 30), "gap"), (time(10, 30), "reversal"), (time(14, 0), "normal"))


class Swing(NamedTuple):
    i: int
    kind: str  # "high" | "low"
    price: float
    known_at: int  # index of the candle whose close confirms it


@dataclass(frozen=True)
class Block:
    side: str  # "bullish" | "bearish"
    low: float
    high: float
    origin_at: datetime
    confirmed_at: datetime  # start of the candle whose close completed the break and the gap


@dataclass(frozen=True)
class ZoneLife:
    broken_at: Optional[datetime]  # the close of the 1min candle that ended it, None while live
    tests: int


def start_of(c: Candle) -> datetime:
    return datetime.fromisoformat(c.timestamp)


def closed_by(candles: list[Candle], minutes: int, as_of: datetime) -> list[Candle]:
    width = timedelta(minutes=minutes)
    return [c for c in candles if start_of(c) + width <= as_of]


def find_swings(c: list[Candle], size: int = SWING_SIZE) -> list[Swing]:
    out: list[Swing] = []
    for i in range(size, len(c) - size):
        around = c[i - size : i] + c[i + 1 : i + size + 1]
        if all(c[i].high > x.high for x in around):
            out.append(Swing(i, "high", c[i].high, i + size))
        if all(c[i].low < x.low for x in around):
            out.append(Swing(i, "low", c[i].low, i + size))
    return out


def _colour(c: Candle) -> int:
    """1 for an up candle, -1 for a down one, 0 for a doji."""
    return (c.close > c.open) - (c.close < c.open)


def find_blocks(c: list[Candle]) -> list[Block]:
    """Every order block in the series: the last opposite-colour candle before a move that both
      1. closes beyond the latest swing on the other side (known by then; an earlier candle may already have closed beyond it), and
      2. leaves a fair value gap: the candles either side of one of the move's candles do not overlap.
    The move is every candle after the origin until one of the origin's colour. The block is known once the breaking candle and the
    candle completing the gap have both closed (`confirmed_at` is the later of the two)."""
    levels: dict[str, list[Optional[float]]] = {"high": [None] * len(c), "low": [None] * len(c)}
    swings = find_swings(c)
    for kind, known in levels.items():
        of_kind = [s for s in swings if s.kind == kind]
        level, n = None, 0
        for i in range(len(c)):
            while n < len(of_kind) and of_kind[n].known_at < i:
                level, n = of_kind[n].price, n + 1
            known[i] = level

    out: list[Block] = []
    for o, ob in enumerate(c):
        way = -_colour(ob)  # the direction of the move: 1 up (demand), -1 down (supply)
        if not way:
            continue
        kind = "high" if way > 0 else "low"
        broke = gapped = None
        i = o + 1
        while i < len(c) and _colour(c[i]) != -way:
            level = levels[kind][i]
            if broke is None and level is not None and (c[i].close - level) * way > 0:
                broke = i
            if gapped is None and i + 1 < len(c):
                gap = c[i + 1].low - c[i - 1].high if way > 0 else c[i - 1].low - c[i + 1].high
                if gap > 0:
                    gapped = i + 1
            if broke is not None and gapped is not None:
                side = "bullish" if way > 0 else "bearish"
                out.append(Block(side, ob.low, ob.high, start_of(ob), start_of(c[max(broke, gapped)])))
                break
            i += 1
    return out


def zone_life(block: Block, one_min: list[Candle], tf_minutes: int) -> ZoneLife:
    """A test starts when a 1min candle touches the zone and the candle before it did not. The zone ends at the first 1min close
    beyond its far edge. Counting starts once the block is confirmed."""
    known = block.confirmed_at + timedelta(minutes=tf_minutes)
    bull = block.side == "bullish"

    def touches(x: Candle) -> bool:
        return x.low <= block.high and x.high >= block.low

    tests = 0
    for k, bar in enumerate(one_min):
        if start_of(bar) < known:
            continue
        if touches(bar) and not (k > 0 and touches(one_min[k - 1])):
            tests += 1
        if bar.close < block.low if bull else bar.close > block.high:
            return ZoneLife(start_of(bar) + timedelta(minutes=1), tests)
    return ZoneLife(None, tests)


# A day's (open, close), or None when the exchange does not trade: market_calendar.mcx_session for MCX.
Hours = Callable[[date], Optional[tuple[time, time]]]
MCX_EVENING = time(17, 0)


def mcx_phase(as_of: datetime, session: Optional[tuple[time, time]]) -> Optional[str]:
    """A label only, None outside the day's session."""
    t = as_of.time()
    if session is None or not session[0] <= t < session[1]:
        return None
    return "morning" if t < MCX_EVENING else "evening"


def _past_close(bucket: int, minutes: int, session: Optional[tuple[time, time]]) -> bool:
    """A bucket the session ends inside can never be complete (MCX's 23:55 is not on a 15min boundary)."""
    return session is not None and (bucket + 1) * minutes > session[1].hour * 60 + session[1].minute


def phase_of(as_of: datetime, market_closed_today: bool) -> Optional[str]:
    """A label only. None outside 09:15-15:30 and on days the exchange does not trade."""
    t = as_of.time()
    if market_closed_today or not SESSION_OPEN <= t < SESSION_CLOSE:
        return None
    return next((name for until, name in _PHASES if t < until), "late")


# --- open interest -----------------------------------------------------------------------------------------------------------------


def _shift(then: list[dict], now: list[dict]) -> Optional[float]:
    """The browser watcher's OI shift (watcher/oi.ts): (put change - call change) as a percent of total OI now, here over the strikes
    both snapshots hold."""
    before = {r["strike"]: r for r in then}
    pairs = [(before[r["strike"]], r) for r in now if r["strike"] in before]
    pairs = [(a, b) for a, b in pairs if None not in (a["ce_oi"], a["pe_oi"], b["ce_oi"], b["pe_oi"])]
    total = sum(b["ce_oi"] + b["pe_oi"] for _, b in pairs)
    if not total:
        return None
    put = sum(b["pe_oi"] - a["pe_oi"] for a, b in pairs)
    call = sum(b["ce_oi"] - a["ce_oi"] for a, b in pairs)
    return round((put - call) / total * 100, 2)


def oi_shift(snapshots: dict[datetime, list[dict]], as_of: datetime) -> dict:
    """{"shift_5m", "shift_15m", "age_seconds"} from strike snapshots keyed by the moment each was recorded (rows carry expiry,
    strike, ce_oi, pe_oi). All None without a snapshot at or before `as_of`."""
    usable = sorted(t for t in snapshots if t <= as_of)
    if not usable:
        return {"shift_5m": None, "shift_15m": None, "age_seconds": None}
    latest = usable[-1]
    now = snapshots[latest]
    out: dict = {"age_seconds": int((as_of - latest).total_seconds())}
    for minutes in (5, 15):
        target = latest - timedelta(minutes=minutes)
        near = [t for t in usable if abs((t - target).total_seconds()) <= OI_MATCH_TOLERANCE_SECONDS]
        then = snapshots[min(near, key=lambda t: abs((t - target).total_seconds()))] if near else None
        same_expiry = then is not None and then[0]["expiry"] == now[0]["expiry"]
        out[f"shift_{minutes}m"] = _shift(then, now) if same_expiry else None
    return out


# --- the snapshot ------------------------------------------------------------------------------------------------------------------


def build_snapshot(
    symbol: str,
    as_of: datetime,
    one_min: list[Candle],
    daily: list[Candle],
    oi_snapshots: dict[datetime, list[dict]],
    nearest_expiry: Optional[str],
    market_closed_today: bool,
    lookback_days: int,
    ltp: Optional[float] = None,
    hours: Optional[Hours] = None,
) -> dict:
    """Assembles the response. Trims every input to `as_of` itself, so anything later the caller passes in cannot change it. `hours` is for MCX; without it the day is NSE's."""
    closed = closed_by(one_min, 1, as_of)
    days = sorted({start_of(c).date() for c in closed})[-lookback_days:]
    window = [c for c in closed if start_of(c).date() in days]
    phase = phase_of(as_of, market_closed_today) if hours is None else mcx_phase(as_of, hours(as_of.date()))
    warnings: list[str] = []

    if phase is None:
        warnings.append("market closed")
    if not window:
        warnings.append("no candles")
    else:
        age = (as_of - start_of(window[-1]) - timedelta(minutes=1)).total_seconds()
        if phase is not None and age > STALE_CANDLE_SECONDS:
            warnings.append(f"stale data: the last closed 1min candle is {int(age // 60)} minutes old")

    zones: list[dict] = []
    swings: list[dict] = []
    recent_5min: list[Candle] = []
    for tf, minutes in (TIMEFRAMES if hours is None else MCX_TIMEFRAMES).items():
        series = window if minutes == 1 else closed_by(aggregate_candles(window, tf, minutes), minutes, as_of)
        width = timedelta(minutes=minutes)
        if minutes > 1:
            # A bucket missing any 1min candle is dropped by the aggregation; only buckets whose time has fully passed count.
            expected = {(start_of(c).date(), (start_of(c).hour * 60 + start_of(c).minute) // minutes) for c in window}
            unfinished = (as_of.date(), (as_of.hour * 60 + as_of.minute) // minutes)
            if hours is not None:
                expected = {(d, n) for d, n in expected if not _past_close(n, minutes, hours(d))}
            missing = len(expected - {unfinished}) - len(series)
            if missing > 0:
                warnings.append(f"{missing} {tf} candle(s) left out because 1min candles are missing")
        if tf == "5min":
            recent_5min = series[-RECENT_CANDLES:]
        for block in find_blocks(series):
            life = zone_life(block, window, minutes)
            if life.broken_at is not None and life.broken_at.date() != as_of.date():
                continue
            zones.append({
                "tf": tf,
                "kind": "demand" if block.side == "bullish" else "supply",
                "low": block.low,
                "high": block.high,
                "origin_at": block.origin_at.isoformat(),
                "status": "live" if life.broken_at is None else "broken",
                "tests": life.tests,
            })
        for s in find_swings(series)[-SWINGS_PER_TIMEFRAME:]:
            swings.append({
                "tf": tf,
                "kind": s.kind,
                "price": s.price,
                "at": series[s.i].timestamp,
                "known_at": (start_of(series[s.known_at]) + width).isoformat(),
            })

    earlier = [c for c in daily if start_of(c).date() < as_of.date()]
    previous = max(earlier, key=start_of) if earlier else None
    previous_day = None
    if previous is None:
        warnings.append("no previous day candle")
    else:
        previous_day = {"date": start_of(previous).date().isoformat(), "high": previous.high, "low": previous.low, "close": previous.close}
        last_session = max((d for d in days if d < as_of.date()), default=None)
        if last_session is not None and start_of(previous).date() < last_session:
            warnings.append(f"previous day candle is from {previous_day['date']}, not the last session ({last_session.isoformat()})")

    oi = oi_shift(oi_snapshots, as_of)
    if oi["age_seconds"] is None:
        warnings.append("missing OI: nothing recorded on this day up to as_of")
    else:
        if phase is not None and oi["age_seconds"] > STALE_OI_SECONDS:
            warnings.append(f"stale data: the last OI snapshot is {oi['age_seconds'] // 60} minutes old")
        for key, label in (("shift_5m", "5m"), ("shift_15m", "15m")):
            if oi[key] is None:
                warnings.append(f"missing OI: no {label} change")

    if nearest_expiry is None:
        warnings.append("nearest expiry unknown")

    out = {
        "symbol": symbol,
        "as_of": as_of.isoformat(),
        "phase": phase,
        "price": window[-1].close if window else None,
        "ltp": ltp,  # the underlying's live price; only a request without as_of has one
        "zones": zones,
        "swings": swings,
        "previous_day": previous_day,
        "oi": oi,
        "candles": [
            {"at": c.timestamp, "open": c.open, "high": c.high, "low": c.low, "close": c.close, "volume": c.volume}
            for c in window[-RECENT_CANDLES:]
        ],
        "nearest_expiry": nearest_expiry,
        "is_expiry_day": None if nearest_expiry is None else nearest_expiry == as_of.date().isoformat(),
        "warnings": warnings,
    }
    if hours is not None:
        out["candles_5min"] = [
            {"at": c.timestamp, "open": c.open, "high": c.high, "low": c.low, "close": c.close, "volume": c.volume} for c in recent_5min
        ]
    return out
