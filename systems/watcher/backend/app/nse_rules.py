"""Rules profile nse-3m-1m-v1 (docs/specs/analysis-api/phase-2-watch-job.md): pure functions over a market-data analysis
snapshot, with no requests, database or clock, so a stored day can be replayed. A rule change means a new PROFILE name and a
new module or version, never an edit in place.

Long at a demand zone, short at a supply zone, on a closed 1min candle that touches a live 1min or 3min order block and closes
back outside its near edge. The stop sits beyond the extreme of this test; the target is the next level beyond the nearest
1min swing. The 15min trend is not used: 15min data only supplies zones and levels."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Optional

from app.rules import STOP_BUFFER_ATR

PROFILE = "nse-3m-1m-v1"
ENTRY_FROM, ENTRY_UNTIL = time(9, 17), time(14, 0)
TRADE_TIMEFRAMES = ("3min", "1min")  # in order of preference when several trigger on one candle
LEVEL_TIMEFRAMES = ("3min", "15min")
ZONE_LEVEL_TIMEFRAME = "15min"
ATR_PERIOD = 14
MINOR_SWING_SIZE = 2  # the browser watcher's
FIRST_TRADABLE_TEST = 1  # the stay that is still going on when the zone is confirmed is not a test
MIN_REWARD_RISK = 2.0
MAX_SETUPS_PER_ZONE = 3  # entries and skipped setups together
MAX_OPEN_PER_SYMBOL = 1
MAX_ENTRIES_PER_DAY = 4  # per symbol
MOVE_TARGET_AT = 0.8  # share of the way from entry to target
TIME_STOP = timedelta(minutes=30)  # alert only
STALE_CANDLES = "stale data: the last closed 1min candle"
# The trigger candle's length is the one setting outside the profile (WATCH_INTERVAL_MINUTES); zones, swings, ATR and test
# counting stay on 1min. Anything but 1 is journaled under its own version name, see version().
INTERVALS = (1, 3, 5)
SESSION_OPEN = time(9, 15)


@dataclass(frozen=True)
class Profile:
    """What differs between markets; the zone, stop and target logic is shared. MCX's is app/mcx_rules.py."""

    name: str
    entry_from: time
    entry_until: time
    session_open: time  # longer trigger candles are counted from here
    skip_expiry_day: bool
    trade_timeframes: tuple = TRADE_TIMEFRAMES  # in order of preference when several trigger on one candle
    level_timeframes: tuple = LEVEL_TIMEFRAMES
    bars: str = "candles"  # the snapshot's candles the stop's ATR and the nearest swing are read from
    trigger_minutes: Optional[int] = None  # fixed trigger candle; None means the caller chooses one of INTERVALS
    trend_timeframe: Optional[str] = None  # trade only with this timeframe's swings; None means no trend filter


NSE = Profile(PROFILE, ENTRY_FROM, ENTRY_UNTIL, SESSION_OPEN, skip_expiry_day=True)


def version(minutes: int = 1, profile: Profile = NSE) -> str:
    return profile.name if minutes == 1 or profile.trigger_minutes else f"{profile.name}+{minutes}min-trigger"


def ends_interval(closed_at: datetime, minutes: int, profile: Profile = NSE) -> bool:
    """Whether a `minutes` candle, counted from the session open, closes at this India time."""
    opened = profile.session_open
    return ((closed_at.hour - opened.hour) * 60 + closed_at.minute - opened.minute) % minutes == 0


def trigger_candle(candles: list[dict], minutes: int) -> Optional[dict]:
    """The last `minutes` 1min candles as one; None if any of them is missing."""
    part = candles[-minutes:]
    if len(part) < minutes or at(part[-1]) - at(part[0]) != timedelta(minutes=minutes - 1):
        return None
    return {"at": part[0]["at"], "open": part[0]["open"], "high": max(c["high"] for c in part),
            "low": min(c["low"] for c in part), "close": part[-1]["close"]}

SIDES = {"demand": "long", "supply": "short"}


@dataclass(frozen=True)
class ZoneKey:
    tf: str
    kind: str
    origin_at: str


@dataclass(frozen=True)
class History:
    """What the journal already holds for this symbol."""

    used_tests: dict  # ZoneKey -> set of test numbers with an entry or a skipped setup
    open_zones: frozenset = frozenset()  # zones with a trade still open
    open_count: int = 0
    entries_today: int = 0


@dataclass(frozen=True)
class Verdict:
    verdict: str  # "setup" | "skipped" | "watching" | "no_data"
    reason: str
    zone: Optional[ZoneKey] = None
    test_number: Optional[int] = None
    direction: Optional[str] = None
    entry: Optional[float] = None
    stop: Optional[float] = None
    target: Optional[float] = None


def at(candle: dict) -> datetime:
    return datetime.fromisoformat(candle["at"])


def atr(candles: list[dict], period: int = ATR_PERIOD) -> float:
    ranges = [
        max(c["high"] - c["low"], abs(c["high"] - p["close"]), abs(c["low"] - p["close"])) for p, c in zip(candles[:-1], candles[1:])
    ][-period:]
    return sum(ranges) / len(ranges) if ranges else 0.0


def swings(candles: list[dict], kind: str, size: int = MINOR_SWING_SIZE) -> list[tuple[datetime, float]]:
    """(candle start, price) of each confirmed swing high or low, oldest first."""
    out = []
    for i in range(size, len(candles) - size):
        around = candles[i - size : i] + candles[i + 1 : i + size + 1]
        if kind == "high" and all(candles[i]["high"] > x["high"] for x in around):
            out.append((at(candles[i]), candles[i]["high"]))
        if kind == "low" and all(candles[i]["low"] < x["low"] for x in around):
            out.append((at(candles[i]), candles[i]["low"]))
    return out


def levels(snapshot: dict, profile: Profile = NSE) -> list[float]:
    """Support and resistance: 3min and 15min swings, 15min zone edges, the previous day's high, low and close."""
    out = [s["price"] for s in snapshot["swings"] if s["tf"] in profile.level_timeframes]
    for z in snapshot["zones"]:
        if z["tf"] == ZONE_LEVEL_TIMEFRAME and z["status"] == "live":
            out += [z["low"], z["high"]]
    previous = snapshot.get("previous_day")
    if previous:
        out += [previous["high"], previous["low"], previous["close"]]
    return sorted(set(out))


def next_level(snapshot: dict, direction: str, beyond: float, profile: Profile = NSE) -> Optional[float]:
    if direction == "long":
        return next((v for v in levels(snapshot, profile) if v > beyond), None)
    return next((v for v in reversed(levels(snapshot, profile)) if v < beyond), None)


def trend(snapshot: dict, timeframe: str) -> Optional[str]:
    """"long" when the last two swing highs and the last two swing lows both rose, "short" when both fell, else None."""
    last = {kind: [s["price"] for s in snapshot["swings"] if s["tf"] == timeframe and s["kind"] == kind][-2:] for kind in ("high", "low")}
    if any(len(v) < 2 for v in last.values()):
        return None
    if all(v[1] > v[0] for v in last.values()):
        return "long"
    return "short" if all(v[1] < v[0] for v in last.values()) else None


def _target(snapshot: dict, direction: str, entry: float, profile: Profile = NSE) -> Optional[float]:
    """The next level beyond the nearest 1min swing ahead of the entry (beyond the entry itself if there is none)."""
    long = direction == "long"
    ahead = [p for _, p in swings(snapshot[profile.bars], "high" if long else "low") if (p > entry if long else p < entry)]
    minor = (min(ahead) if long else max(ahead)) if ahead else entry
    return next_level(snapshot, direction, minor, profile)


def test_extreme(candles: list[dict], zone: dict, minutes: int = 1) -> float:
    """Lowest low (demand) or highest high (supply) of the trigger candle's 1min candles and the unbroken run of candles
    touching the zone just before them."""
    run = candles[-minutes:]
    for c in reversed(candles[:-minutes]):
        if not (c["low"] <= zone["high"] and c["high"] >= zone["low"]):
            break
        run.append(c)
    return min(c["low"] for c in run) if zone["kind"] == "demand" else max(c["high"] for c in run)


def triggers(candle: dict, zone: dict) -> bool:
    """The candle touches the zone and closes outside its near edge, on the trade's side."""
    if zone["kind"] == "demand":
        return candle["low"] <= zone["high"] < candle["close"]
    return candle["high"] >= zone["low"] > candle["close"]


def evaluate(snapshot: dict, history: History, minutes: int = 1, profile: Profile = NSE) -> Verdict:
    """Judges the last closed `minutes` candle. At most one setup per symbol per candle."""
    candles = snapshot["candles"]
    if snapshot["phase"] is None:
        return Verdict("no_data", "market closed")
    if len(candles) < 2:
        return Verdict("no_data", "not enough candles")
    stale = next((w for w in snapshot["warnings"] if w.startswith(STALE_CANDLES)), None)
    if stale:
        return Verdict("no_data", stale)
    bar = trigger_candle(candles, minutes)
    if bar is None:
        return Verdict("no_data", f"1min candles are missing from the {minutes}min candle")
    closed_at = at(candles[-1]) + timedelta(minutes=1)
    if not profile.entry_from <= closed_at.time() <= profile.entry_until:
        return Verdict("watching", "outside entry hours")

    buffer = STOP_BUFFER_ATR * atr(snapshot[profile.bars])
    with_trend = trend(snapshot, profile.trend_timeframe) if profile.trend_timeframe else None
    candidates, waiting = [], None
    for z in snapshot["zones"]:
        if z["tf"] not in profile.trade_timeframes or z["status"] != "live" or not triggers(bar, z):
            continue
        key = ZoneKey(z["tf"], z["kind"], z["origin_at"])
        used = history.used_tests.get(key, set())
        if z["tests"] < FIRST_TRADABLE_TEST:
            waiting = "price has not left the zone since it formed"
        elif z["tests"] in used:
            waiting = "this test of the zone already gave its setup"
        elif len(used) >= MAX_SETUPS_PER_ZONE:
            waiting = f"the zone already gave {MAX_SETUPS_PER_ZONE} setups"
        elif key in history.open_zones:
            waiting = "the earlier trade from this zone is still open"
        else:
            extreme = test_extreme(candles, z, minutes)
            stop = extreme - buffer if z["kind"] == "demand" else extreme + buffer
            against = bool(profile.trend_timeframe) and SIDES[z["kind"]] != with_trend
            candidates.append((against, profile.trade_timeframes.index(z["tf"]), abs(bar["close"] - stop), key, z, stop))
    if not candidates:
        return Verdict("watching", waiting or f"no rejection at a {' or '.join(reversed(profile.trade_timeframes))} zone")

    against, _, _, key, zone, stop = min(candidates, key=lambda c: c[:3])
    direction = SIDES[zone["kind"]]
    entry = snapshot.get("ltp") or bar["close"]
    target = _target(snapshot, direction, entry, profile)
    found = dict(zone=key, test_number=zone["tests"], direction=direction, entry=round(entry, 2), stop=round(stop, 2),
                 target=None if target is None else round(target, 2))
    risk = entry - stop if direction == "long" else stop - entry
    why = None
    if risk <= 0:
        why = "price is already beyond the stop"
    elif target is None:
        why = "no support or resistance beyond the nearest swing"
    elif abs(target - entry) / risk < MIN_REWARD_RISK:
        why = f"reward to risk {abs(target - entry) / risk:.2f} is under {MIN_REWARD_RISK:g}"
    elif against:
        why = f"not with the {profile.trend_timeframe} trend ({ {'long': 'up', 'short': 'down', None: 'mixed'}[with_trend] })"
    elif profile.skip_expiry_day and snapshot.get("is_expiry_day"):
        why = "no option buying on expiry day"
    elif history.open_count >= MAX_OPEN_PER_SYMBOL:
        why = "a trade is already open on this index"
    elif history.entries_today >= MAX_ENTRIES_PER_DAY:
        why = f"{MAX_ENTRIES_PER_DAY} entries already today"
    return Verdict("skipped" if why else "setup", why or f"{direction} at the {zone['tf']} {zone['kind']} zone", **found)


@dataclass(frozen=True)
class Trade:
    direction: str
    entry: float
    initial_stop: float
    stop: float
    target: float
    since: datetime  # start of the first 1min candle after the entry


def manage(snapshot: dict, trade: Trade) -> tuple[Optional[float], Optional[float], bool]:
    """(new stop, new target, reached 1R). None means leave it. At 1R the stop goes to the entry, then trails beyond each new
    1min swing and never loosens; at MOVE_TARGET_AT of the way the target moves to the next level."""
    long = trade.direction == "long"
    sign = 1 if long else -1
    after = [c for c in snapshot["candles"] if at(c) >= trade.since]
    if not after:
        return None, None, False
    best = max(c["high"] for c in after) if long else min(c["low"] for c in after)
    risk = abs(trade.entry - trade.initial_stop)
    # A stop already at or past the entry means 1R was reached earlier, even if that candle has left the snapshot.
    one_r = (best - trade.entry) * sign >= risk or (trade.stop - trade.entry) * sign >= 0

    stop = None
    if one_r:
        price = snapshot["candles"][-1]["close"]
        buffer = STOP_BUFFER_ATR * atr(snapshot["candles"])
        trails = [p - sign * buffer for t, p in swings(snapshot["candles"], "low" if long else "high") if t >= trade.since]
        trails = [p for p in trails if (price - p) * sign > 0]
        wanted = (max if long else min)([trade.entry, *trails])
        if round((wanted - trade.stop) * sign, 2) > 0:
            stop = round(wanted, 2)

    target = None
    if (best - trade.entry) * sign >= MOVE_TARGET_AT * (trade.target - trade.entry) * sign:
        further = next_level(snapshot, trade.direction, trade.target)
        if further is not None:
            target = round(further, 2)
    return stop, target, one_r
