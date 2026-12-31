"""Rules profile mcx-15m-5m-v2 (GOLDM, CRUDEOILM): a 5min candle rejecting a 5min or 15min order block, only with the 15min
trend (both of the last two swing highs and lows rising, or both falling). Stops use the 5min ATR, targets the next level beyond
the nearest 5min swing. The rest is nse_rules; zones still end on a 1min close beyond them, as market-data counts it. No
expiry-day skip: the job only journals MCX. Untested on commodities. A rule change is a new name."""

from datetime import time

from app.nse_rules import Profile

PROFILE = "mcx-15m-5m-v2"
MCX = Profile(
    PROFILE, entry_from=time(9, 15), entry_until=time(23, 0), session_open=time(9, 0), skip_expiry_day=False,
    trade_timeframes=("15min", "5min"), level_timeframes=("5min", "15min"), bars="candles_5min", trigger_minutes=5,
    trend_timeframe="15min",
)
