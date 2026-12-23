"""EMA 14/20 crossover: pure functions over closed candles, ported from the backtest in
docs/specs/analysis-api/backtests-2026-12-22/ema_nifty.py (exit "trailing"). Two profiles share them: NIFTY on 3min candles
(backtested) and GOLDM/CRUDEOILM on 5min candles (not backtested). A rule change means a new profile version.

Long when EMA 14 crosses above EMA 20 on a closed candle, short when it crosses below. The stop sits beyond the last 3min swing
(else the last 5 candles' extreme) by 0.5 x ATR; after 1R it moves to the entry and then behind new 3min swings. No target, and
the opposite cross is ignored. A candle is {"at": start, "open", "high", "low", "close"}; "at" is an ISO string."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Optional

from app import nse_rules

FAST, SLOW = 14, 20
MAX_ENTRIES_PER_DAY = 4  # per symbol
WINDOW = 41  # candles the stop's ATR and swings are read from
BUFFER_ATR = 0.5
FALLBACK_CANDLES = 5


@dataclass(frozen=True)
class Profile:
    version: str
    exchange: str
    symbols: tuple
    minutes: int
    entry_from: time  # India time of the candle's close
    entry_until: time
    square_off: time

    @property
    def bar(self) -> timedelta:
        return timedelta(minutes=self.minutes)

    def closed_at(self, bar: dict) -> datetime:
        return nse_rules.at(bar) + self.bar


NSE = Profile("nifty-ema-14-20-3m-v1", "NSE", ("NIFTY",), 3, time(9, 18), time(14, 0), time(15, 0))
# Ends before the watch account's 23:00 MCX square-off.
MCX = Profile("mcx-ema-14-20-5m-v1", "MCX", ("GOLDM", "CRUDEOILM"), 5, time(9, 15), time(22, 30), time(22, 50))


def ema(values: list[float], n: int) -> list[float]:
    k, out = 2 / (n + 1), [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def cross(bars: list[dict]) -> Optional[str]:
    """"long" or "short" when the last candle's close moved the fast average across the slow one."""
    closes = [b["close"] for b in bars]
    fast, slow = ema(closes, FAST), ema(closes, SLOW)
    before, now = fast[-2] - slow[-2], fast[-1] - slow[-1]
    if before <= 0 < now:
        return "long"
    return "short" if before >= 0 > now else None


def first_stop(bars: list[dict], direction: str) -> float:
    """For an entry at the last candle's close."""
    sign = 1 if direction == "long" else -1
    seen = bars[-WINDOW:]
    entry = seen[-1]["close"]
    found = [p for _, p in nse_rules.swings(seen, "low" if sign == 1 else "high") if (entry - p) * sign > 0]
    recent = seen[-FALLBACK_CANDLES:]
    edge = found[-1] if found else (min(b["low"] for b in recent) if sign == 1 else max(b["high"] for b in recent))
    return round(edge - sign * BUFFER_ATR * nse_rules.atr(seen), 2)


def trail(bars: list[dict], direction: str, entry: float, initial_stop: float, stop: float, since: datetime) -> Optional[float]:
    """The tighter stop after the last candle closed, or None. `since` is the entry: the start of the first candle after it."""
    sign = 1 if direction == "long" else -1
    after = [b for b in bars if nse_rules.at(b) >= since]
    if not after:
        return None
    best = max(b["high"] for b in after) if sign == 1 else min(b["low"] for b in after)
    if (best - entry) * sign < abs(entry - initial_stop) and (stop - entry) * sign < 0:
        return None  # not yet 1R
    seen = bars[-WINDOW:]
    buffer, price = BUFFER_ATR * nse_rules.atr(seen), seen[-1]["close"]
    swings = nse_rules.swings(seen, "low" if sign == 1 else "high")
    behind = [p - sign * buffer for t, p in swings if t >= since]
    wanted = (max if sign == 1 else min)([entry, *[p for p in behind if (price - p) * sign > 0]])
    return round(wanted, 2) if round((wanted - stop) * sign, 2) > 0 else None
