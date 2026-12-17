"""Reads from market-data over HTTP. CRYPTO data is public, so no credential is
sent: this service deliberately holds no secret that could reach a broker."""

from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import requests

from app.config import settings
from app.rules import Candle, Zone

EXCHANGE = "CRYPTO"
IST = ZoneInfo("Asia/Kolkata")
OI_MAX_AGE = timedelta(minutes=12)  # recorded every 5 minutes: two missed records is stale


def _get(path: str, **params):
    resp = requests.get(f"{settings.market_data_base_url}{path}", params=params, timeout=20)
    resp.raise_for_status()
    return resp.json()


def _range(days: int) -> dict:
    # market-data's candle days are IST days; its own default "to" is the server's (UTC) date.
    today = datetime.now(IST).date()
    return {"from": (today - timedelta(days=days)).isoformat(), "to": today.isoformat()}


def candles(symbol: str, interval: str, days: int) -> list[Candle]:
    rows = _get("/candles/history", exchange=EXCHANGE, symbol=symbol, interval=interval, **_range(days))
    return [Candle(datetime.fromisoformat(r["timestamp"]), r["open"], r["high"], r["low"], r["close"]) for r in rows]


def structure(symbol: str, interval: str, days: int, swing_lookback: int, ob_lookback: int) -> tuple[str, list[Zone]]:
    data = _get(
        "/order-blocks", exchange=EXCHANGE, symbol=symbol, interval=interval,
        swing_lookback=swing_lookback, lookback=ob_lookback, **_range(days),
    )
    zones = [
        Zone(z["kind"], z["proximal"], z["distal"], datetime.fromisoformat(z["origin_timestamp"]))
        for z in data["order_blocks"]
    ]
    return data["trend"], zones


def oi_score(symbol: str, window: str, now: Optional[datetime] = None) -> Optional[float]:
    """The latest recorded OI shift for the window ("5m" | "15m"), or None when
    there is none recent enough to trust."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    for day in (today, today - timedelta(days=1)):  # just after midnight today has no rows yet
        points = _get("/options/sentiment-history", symbol=symbol, date=day.isoformat())["points"]
        if points:
            last = points[-1]
            at = datetime.fromisoformat(last["recorded_at"].replace("Z", "+00:00"))
            return last.get(f"score_{window}") if now - at <= OI_MAX_AGE else None
    return None
