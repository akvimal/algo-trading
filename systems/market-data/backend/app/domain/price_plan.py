"""Price plan for a stock that moved: zones from weekly turning points, an entry/stop/target read off them, and the paper trade's
life (entry, half off at the first target, then a trailing stop). Pure: no database, no provider. app/domain/mover_scan.py drives it.

A zone here is a band where price has TURNED at least twice (weekly swing highs and lows within ZONE_WIDTH_PCT of each other).
That is deliberately not app/domain/order_blocks.py's order block, which only marks the candle before a structure break and so
misses a level price has simply been rejected from again and again.

`step` works on any object carrying the plan's fields (the ORM row, or a test stand-in). Paper only: nothing here places an order.
"""

from dataclasses import dataclass
from datetime import date
from typing import Optional

from app.domain.indicators import resample_weekly
from app.domain.models import Candle
from app.domain.order_blocks import _atr

PIVOT_BARS = 3  # weeks either side a turning point has to beat
ZONE_WIDTH_PCT = 6.0
MIN_TOUCHES = 2
MIN_WEEKS = 30
STOP_ATR = 0.5  # stop sits this many daily ATRs under the entry zone
TRAIL_ATR = 2.0
MIN_REWARD_RISK = 2.0
ENTRY_SLACK = 1.01  # a confirming candle may close this far above the planned entry
PLAN_DAYS = 30
CAPITAL = 1_000_000.0
RISK_PER_TRADE = 0.01
MAX_POSITION = 0.20  # of capital, so a very tight stop does not buy the whole account
MAX_OPEN = 10
# The same day's close as stored now, against the close the plan was built on. Past this the history has been restated; the
# official close can differ a little from the price seen at scan time.
RESTATED = 0.05

LIVE = ("waiting", "open", "trailing")


@dataclass(frozen=True)
class Zone:
    lo: float
    hi: float
    touches: int


@dataclass(frozen=True)
class Plan:
    armed: bool
    reason: Optional[str]
    close: float
    atr: float
    entry_lo: Optional[float] = None
    entry_hi: Optional[float] = None
    entry: Optional[float] = None
    stop: Optional[float] = None
    target1: Optional[float] = None
    target2: Optional[float] = None
    reward_risk: Optional[float] = None


def is_break(before: float, after: float) -> bool:
    """A jump that looks like an unadjusted split or bonus. A smaller one (a 1:2 bonus is 0.67) is not told apart from a move."""
    return not 0.6 <= after / before <= 1.6


def since_last_break(daily: list[Candle]) -> list[Candle]:
    """The history after the last jump that looks like an unadjusted split or bonus (a close under 60% or over 160% of the one before)."""
    start = 0
    for i in range(1, len(daily)):
        if is_break(daily[i - 1].close, daily[i].close):
            start = i
    return daily[start:]


def find_zones(weekly: list[Candle]) -> list[Zone]:
    """Bands with at least MIN_TOUCHES turns, lowest first, the busiest bands taken first."""
    k = PIVOT_BARS
    pivots: list[float] = []
    for i in range(k, len(weekly) - k):
        around = weekly[i - k : i + k + 1]
        if weekly[i].high == max(c.high for c in around):
            pivots.append(weekly[i].high)
        if weekly[i].low == min(c.low for c in around):
            pivots.append(weekly[i].low)
    pivots.sort()

    zones: list[Zone] = []
    while pivots:
        best: list[float] = []
        for p in pivots:
            group = [q for q in pivots if p <= q <= p * (1 + ZONE_WIDTH_PCT / 100)]
            if len(group) > len(best):
                best = group
        if len(best) < MIN_TOUCHES:
            break
        zones.append(Zone(round(best[0], 2), round(best[-1], 2), len(best)))
        for q in best:
            pivots.remove(q)
    return sorted(zones, key=lambda z: z.lo)


def build_plan(daily: list[Candle]) -> tuple[Plan, list[Zone]]:
    """`daily` oldest-first completed bars, ending with the day the stock moved."""
    daily = since_last_break(daily)
    close = daily[-1].close
    atr = _atr([c.high for c in daily], [c.low for c in daily], [c.close for c in daily], 14) if len(daily) > 15 else 0.0
    weekly = resample_weekly(daily)
    if len(weekly) < MIN_WEEKS or atr <= 0:
        return Plan(False, "too little price history", close, atr), []

    zones = find_zones(weekly)
    below = [z for z in zones if z.lo < close]
    if not below:
        return Plan(False, "no zone below the price", close, atr), zones
    base = max(below, key=lambda z: z.lo)
    entry = round(min((base.lo + base.hi) / 2, close), 2)
    stop = round(base.lo - STOP_ATR * atr, 2)
    above = sorted((z for z in zones if z.lo > max(base.hi, close)), key=lambda z: z.lo)
    fields = dict(close=close, atr=round(atr, 2), entry_lo=base.lo, entry_hi=base.hi, entry=entry, stop=stop)
    if not above:
        return Plan(False, "no zone above to aim at", **fields), zones
    target1 = above[0].lo
    target2 = above[1].lo if len(above) > 1 else None
    reward_risk = round((target1 - entry) / (entry - stop), 2)
    armed = reward_risk >= MIN_REWARD_RISK
    reason = None if armed else f"reward to risk {reward_risk} is under {MIN_REWARD_RISK:g}"
    return Plan(armed, reason, target1=target1, target2=target2, reward_risk=reward_risk, **fields), zones


def quantity(entry: float, stop: float) -> int:
    by_risk = CAPITAL * RISK_PER_TRADE / (entry - stop)
    by_value = CAPITAL * MAX_POSITION / entry
    return max(1, int(min(by_risk, by_value)))


def _close_out(plan, price: float, when, reason: str) -> str:
    plan.exit_price, plan.exit_at, plan.exit_reason, plan.status = round(price, 2), when, reason, "closed"
    sold = plan.quantity // 2 if plan.half_exit_price else 0
    half = sold * (plan.half_exit_price - plan.entry_price) if sold else 0.0
    plan.pnl = round(half + (plan.quantity - sold) * (plan.exit_price - plan.entry_price), 2)
    return f"closed at {plan.exit_price:g} ({reason}), paper P&L {plan.pnl:+,.0f} before charges"


def void(plan, when) -> tuple[str, str]:
    """The stock's prices are no longer comparable with the plan's levels (a split or bonus): drop it, booking no price move. A
    half already sold keeps its profit."""
    plan.status_reason = "prices changed scale (a split or bonus), so the plan's levels no longer apply"
    if plan.status == "waiting":
        plan.status = "cancelled"
        return "cancelled", plan.status_reason
    if plan.half_exit_price:
        plan.pnl = round(plan.quantity // 2 * (plan.half_exit_price - plan.entry_price), 2)
    plan.status, plan.exit_at, plan.exit_reason = "closed", when, "price_adjusted"
    return "void", f"{plan.status_reason}; the trade was voided, check the stock yourself"


def step(plan, bar: Candle, when) -> Optional[tuple[str, str]]:
    """One completed candle against a live plan: (event, detail) when something happened. A candle that reaches both the stop and
    the target counts as the stop, and the entry candle is never also an exit."""
    if plan.status == "waiting":
        if bar.low <= plan.entry and plan.stop < bar.close <= plan.entry * ENTRY_SLACK:
            plan.status, plan.entry_price, plan.entry_at = "open", round(bar.close, 2), when
            plan.quantity = quantity(plan.entry_price, plan.stop)
            plan.highest_close = plan.entry_price
            return "entry", f"bought {plan.quantity} at {plan.entry_price:g}, stop {plan.stop:g}, first target {plan.target1:g}"
        return None
    if plan.status in ("open", "trailing") and bar.low <= plan.stop:
        reason = "trailing stop" if plan.status == "trailing" else "stop"
        return "exit", _close_out(plan, min(bar.open, plan.stop), when, reason)
    if plan.status == "open" and bar.high >= plan.target1:
        plan.status, plan.half_exit_price, plan.half_exit_at = "trailing", round(max(bar.open, plan.target1), 2), when
        plan.stop = max(plan.stop, plan.entry_price)
        return "target", f"first target: sold {plan.quantity // 2} at {plan.half_exit_price:g}, stop on the rest raised to {plan.stop:g}"
    return None


def end_of_day(plan, day: date, close: float, atr: float) -> Optional[tuple[str, str]]:
    """The evening pass: drop a waiting plan that broke down or ran out of time, and move a trailing stop up (never down)."""
    if plan.status == "waiting":
        if close < plan.stop:
            plan.status = "cancelled"
            return "cancelled", f"closed at {close:g}, under the stop {plan.stop:g}, before any entry"
        if day >= plan.expires_on:
            plan.status = "expired"
            return "expired", f"no entry in {PLAN_DAYS} days"
        return None
    if plan.status in ("open", "trailing"):
        plan.highest_close = max(plan.highest_close or plan.entry_price, close)
    if plan.status == "trailing" and atr > 0:
        trail = round(plan.highest_close - TRAIL_ATR * atr, 2)
        if trail > plan.stop:
            old, plan.stop = plan.stop, trail
            return "trail", f"stop raised from {old:g} to {trail:g}"
    return None
