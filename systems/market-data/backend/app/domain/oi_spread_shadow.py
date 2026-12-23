"""A paper record of bear call spreads after two days of short build-up (price down, total futures OI up), for a fixed list of stocks.

It places no orders. The rule comes from docs/specs/analysis-api/backtests-2026-12-23 (stock_oi_shortlist.py): these fourteen beat their
own ordinary days in both halves of the history, but no more stocks did than random entry dates would give - so this record exists
to see whether they keep doing it, with real option prices. Judge after 40-50 settled rows.

Fixed before the first row: sell the first call strike at least 3% above the price at the time of recording, buy the next strike up,
on the first expiry at least 16 days away; sell at the bid, buy at the ask; settle after 10 trading days.

Pure computation: no database, no provider."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from app.domain.market_calendar import _last_tuesday, _nse_closed_days, _previous_trading_day

SYMBOLS = ("ONGC", "IDFCFIRSTB", "BIOCON", "FEDERALBNK", "ASTRAL", "BANKBARODA", "HINDUNILVR", "OFSS", "BANDHANBNK", "ADANIPORTS",
           "ADANIENT", "TATACONSUM", "M&M", "AUBANK")
SHORT_DISTANCE = 0.03
MIN_EXPIRY_DAYS = 16
HOLD_DAYS = 10


def near_expiry(day: date) -> bool:
    """The monthly F&O expiry day or a trading day beside it, when open interest moves because contracts lapse."""
    closed = _nse_closed_days()
    for offset in (-1, 0, 1):
        month = day.year * 12 + day.month - 1 + offset
        expiry = _previous_trading_day(_last_tuesday(month // 12, month % 12 + 1), closed)
        before = _previous_trading_day(expiry - timedelta(days=1), closed)
        after = expiry + timedelta(days=1)
        while after.weekday() >= 5 or after in closed:
            after += timedelta(days=1)
        if day in (before, expiry, after):
            return True
    return False


def signal(closes: dict[date, float], oi: dict[date, float], before: date) -> Optional[dict]:
    """The reading for the last completed day before `before`, when it and the day before it were both short build-ups; else None."""
    days = sorted(d for d in closes if d < before and d in oi)[-3:]
    if len(days) < 3 or near_expiry(days[1]) or near_expiry(days[2]):
        return None
    for previous, day in zip(days, days[1:]):
        if not (closes[day] < closes[previous] and oi[day] > oi[previous] > 0):
            return None
    return {
        "snapshot_date": days[2],
        "ref_close": closes[days[2]],
        "price_change_pct": round((closes[days[2]] / closes[days[0]] - 1) * 100, 2),
        "oi_change_pct": round((oi[days[2]] / oi[days[0]] - 1) * 100, 2),
    }


def pick_expiry(expiries: list[str], today: date) -> Optional[str]:
    return next((e for e in sorted(expiries) if (date.fromisoformat(e) - today).days >= MIN_EXPIRY_DAYS), None)


def pick_strikes(strikes: list[float], spot: float) -> Optional[tuple[float, float]]:
    above = [s for s in sorted(strikes) if s >= spot * (1 + SHORT_DISTANCE)]
    return (above[0], above[1]) if len(above) > 1 else None


def credit(short_bid: float, long_ask: float) -> Optional[float]:
    """Per share, selling at the bid and buying at the ask; None when either side has no quote."""
    return round(short_bid - long_ask, 2) if short_bid > 0 and long_ask > 0 else None


def close_cost(short_ask: float, long_bid: float) -> Optional[float]:
    """Per share, to buy back the short at the ask and sell the long at the bid. A worthless long leg has no bid."""
    return round(short_ask - long_bid, 2) if short_ask > 0 else None
