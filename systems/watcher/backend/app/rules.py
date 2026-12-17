"""The setup rules: pure functions, no requests, no database, no clock.

Structure (the higher interval) gives the direction and the zones, the entry
interval confirms a rejection at a zone, and option open interest confirms or
blocks it. Nothing here places or describes an order.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

STOP_BUFFER_ATR = 0.5
MIN_WICK_RATIO = 1.0
ATR_PERIOD = 14


@dataclass(frozen=True)
class Candle:
    at: datetime
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Zone:
    kind: str  # "demand" | "supply"
    proximal: float
    distal: float
    origin_at: datetime


@dataclass(frozen=True)
class Params:
    min_risk_reward: float = 1.5
    oi_rule: str = "agree"  # "agree" | "not_oppose" | "off"


@dataclass(frozen=True)
class Result:
    outcome: str  # "setup" | "blocked" | "watching"
    reason: str
    direction: Optional[str] = None
    zone: Optional[Zone] = None
    entry: Optional[float] = None
    stop_loss: Optional[float] = None
    target: Optional[float] = None
    risk_reward: Optional[float] = None


def atr(candles: list[Candle], period: int = ATR_PERIOD) -> float:
    ranges = [
        max(c.high - c.low, abs(c.high - prev.close), abs(c.low - prev.close))
        for prev, c in zip(candles[:-1], candles[1:])
    ][-period:]
    return sum(ranges) / len(ranges) if ranges else 0.0


def rejects(kind: str, candles: list[Candle], proximal: float) -> bool:
    """The last candle rejects the zone: it closes back beyond the zone's near
    edge, with a wick on the zone's side at least as long as its body, or by
    engulfing the previous body. Same definition as market-data's chart setups."""
    c, prev = candles[-1], candles[-2]
    demand = kind == "demand"
    if (demand and c.close <= proximal) or (not demand and c.close >= proximal):
        return False
    body = abs(c.close - c.open)
    if body <= 0:
        return False
    if demand:
        wick = min(c.open, c.close) - c.low
        engulf = c.close > c.open and c.open <= min(prev.open, prev.close) and c.close >= max(prev.open, prev.close)
    else:
        wick = c.high - max(c.open, c.close)
        engulf = c.close < c.open and c.open >= max(prev.open, prev.close) and c.close <= min(prev.open, prev.close)
    return wick >= MIN_WICK_RATIO * body or engulf


def oi_block(direction: str, score: Optional[float], rule: str) -> Optional[str]:
    """Why open interest blocks this direction, or None. A positive score is a
    bullish shift. Missing data blocks unless the rule is off."""
    if rule == "off":
        return None
    if score is None:
        return "no recent OI reading"
    lean = score if direction == "long" else -score
    if lean < 0:
        return "OI is shifting against it"
    if rule == "agree" and lean == 0:
        return "OI is flat"
    return None


def evaluate(
    trend: str, zones: list[Zone], entry_candles: list[Candle], structure_candles: list[Candle],
    oi_score: Optional[float], params: Params,
) -> Result:
    """Judges the LAST entry candle only, so an old candle is never acted on."""
    if trend not in ("up", "down"):
        return Result("watching", "structure is ranging")
    if len(entry_candles) < ATR_PERIOD + 1:
        return Result("watching", "not enough entry candles yet")
    direction, kind = ("long", "demand") if trend == "up" else ("short", "supply")
    long = direction == "long"
    bar = entry_candles[-1]
    touched = [
        z for z in zones
        if z.kind == kind and (bar.low <= z.proximal and bar.high >= z.distal if long else bar.high >= z.proximal and bar.low <= z.distal)
    ]
    if not touched:
        return Result("watching", f"no {kind} zone touched", direction)
    zone = max(touched, key=lambda z: z.origin_at)
    if not rejects(kind, entry_candles, zone.proximal):
        return Result("watching", f"at a {kind} zone, no rejection candle", direction, zone)

    buffer = STOP_BUFFER_ATR * atr(entry_candles)
    entry = bar.close
    stop = min(zone.distal, bar.low) - buffer if long else max(zone.distal, bar.high) + buffer
    since = [c for c in structure_candles if c.at > zone.origin_at]
    if not since:
        return Result("watching", "no price history since the zone formed", direction, zone)
    target = max(c.high for c in since) if long else min(c.low for c in since)
    risk = entry - stop if long else stop - entry
    reward = target - entry if long else entry - target
    if risk <= 0 or reward <= 0:
        return Result("blocked", "no room to a target", direction, zone)
    rr = round(reward / risk, 2)
    levels = dict(direction=direction, zone=zone, entry=entry, stop_loss=round(stop, 2), target=target, risk_reward=rr)
    if rr < params.min_risk_reward:
        return Result("blocked", f"reward to risk {rr} is under {params.min_risk_reward}", **levels)
    why = oi_block(direction, oi_score, params.oi_rule)
    if why:
        return Result("blocked", why, **levels)
    return Result("setup", f"{direction} off a {kind} zone", **levels)


def setup_id(symbol: str, structure_interval: str, zone: Zone) -> str:
    return f"{symbol}:{structure_interval}:{zone.kind}:{zone.origin_at.isoformat()}"
