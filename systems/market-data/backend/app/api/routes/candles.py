import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.data_access import data_credentials
from app.auth import Caller, get_caller
from app.domain.dhan_retry import interactive_retry
from app.domain.models import Candle, CandleCacheStatus, DataAvailability
from app.providers import yahoo
from app.providers.router import get_provider

router = APIRouter()

# GET /candles/history is called with the EXACT same (exchange, symbol,
# interval, from, to) repeatedly whenever a caller re-runs a backtest
# after changing only an exit-config knob (stop-loss, target%, entry
# window, ...) - none of those affect what candles get fetched, so
# without this cache every minor tweak re-fetches the whole series from
# the real provider (Dhan/Delta) again, even seconds later. Cached here
# (the route layer), not inside either provider, so one implementation
# covers both - same "cheap to rebuild on restart, no DB" in-memory-only
# philosophy this whole system already uses for its other caches (see its
# README), just extended to a full range instead of one candle. Safe to
# return the cached list as-is: nothing downstream mutates it (FastAPI
# serializes it to JSON per request; every caller parses that into its
# own fresh objects).
#
# Stores both a monotonic fetch time (TTL comparisons - immune to wall-
# clock adjustments) and a wall-clock one (GET /candles/cache-status'
# human-readable fetched_at - monotonic time has no fixed epoch, so it
# can't be rendered as a timestamp).
_history_cache_lock = threading.Lock()
_history_cache: dict[tuple[str, str, str, date, date, Optional[str]], tuple[list[Candle], float, datetime]] = {}

# A range ending strictly before today is a genuinely completed, immutable
# series - nothing about it will ever change, so it's safe to cache far
# longer than any live-trailing-edge concern would allow.
_HISTORICAL_RANGE_TTL_SECONDS = 24 * 3600
_INTERVAL_MINUTES_RE = re.compile(r"^(\d+)")


_SETTLE_SECONDS = 20
_UNSETTLED_TTL_SECONDS = 5


def _is_cache_fresh(interval: str, to_date: date, fetched_at_monotonic: float, fetched_at_wall: datetime) -> bool:
    """Whether a cached (interval, to_date) entry is still usable. A
    completed range (to_date before today) is immutable, so a flat,
    long, monotonic-clock TTL is safe (immune to wall-clock adjustments).

    A live range (reaching up to today) gains a newly-completed candle at
    each bar's own close boundary - a flat "one interval's worth of
    elapsed seconds since fetch" TTL let a fetch made mid-bar stay valid
    well past the *next* bar's actual close (up to a full interval late),
    so the live chart's own reconciliation poll (LiveChartPanel.tsx's
    histTimer) could silently miss the just-closed candle for nearly a
    full interval. Comparing bar-boundary indices against the stored
    wall-clock fetch time instead invalidates exactly when a new bar
    closes, regardless of how far into the previous bar the fetch landed."""
    if to_date < date.today():
        return (time.monotonic() - fetched_at_monotonic) < _HISTORICAL_RANGE_TTL_SECONDS
    match = _INTERVAL_MINUTES_RE.match(interval)
    minutes = int(match.group(1)) if match else 1440  # "daily" (or anything unparsed) - new bars are rare either way
    interval_seconds = minutes * 60
    now = datetime.now(timezone.utc)
    if int(fetched_at_wall.timestamp() // interval_seconds) != int(now.timestamp() // interval_seconds):
        return False
    # Fetched just after a close, the provider may not have published the last minute yet (a 3min bar is built
    # from 1min ones and dropped if one is missing) - such a result is only trusted briefly.
    if fetched_at_wall.timestamp() % interval_seconds < _SETTLE_SECONDS:
        return (time.monotonic() - fetched_at_monotonic) < _UNSETTLED_TTL_SECONDS
    return True


@router.get("/candles/previous", response_model=Candle)
def get_previous_candle(exchange: str, symbol: str, interval: str, caller: Caller = Depends(get_caller)):
    """The most recently completed candle only - not a historical range,
    see app/providers/dhan.py get_previous_candle for scope/rationale.
    404 if unavailable (unknown symbol, or no completed candle yet e.g.
    just after market open) - same "not found" semantics as GET
    /quotes/ltp for an unknown symbol. BYO Dhan credentials (Phase 3) -
    see GET /quotes/ltp/batch's own docstring."""
    try:
        provider = get_provider(exchange)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        credentials = data_credentials(caller, exchange)
        candle = interactive_retry(provider.get_previous_candle, symbol, interval, credentials)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if candle is None:
        raise HTTPException(status_code=404, detail=f"no completed candle available for '{symbol}' at '{interval}' yet")

    return candle


@router.get("/candles/history", response_model=list[Candle])
def get_candle_history(
    exchange: str,
    symbol: str,
    interval: str,
    from_: Optional[date] = Query(default=None, alias="from"),
    to: Optional[date] = None,
    source: Optional[str] = None,
    caller: Caller = Depends(get_caller),
):
    """A general multi-bar series over [from_, to] - used to warm up
    indicator state (signal-generation's RSI/SMA engine) and for
    backtesting, unlike GET /candles/previous which only ever returns
    one value. `from_` (query param `from`) defaults to 7 days back,
    `to` defaults to today, if omitted. Cached per exact (exchange,
    symbol, interval, from_date, to_date, source) tuple - see
    _is_cache_fresh for how long. Note: this route-level cache
    isn't credential-aware (a cache hit returns the same candle DATA
    regardless of who fetched it originally, so this is harmless - it
    just means a cache hit never even resolves BYO credentials, which is
    fine since candle values don't depend on whose token fetched them).

    `source=yahoo` bypasses the exchange's own quote provider (Dhan/Delta)
    entirely and serves daily/weekly history from Yahoo Finance instead
    (see app/providers/yahoo.py) - for long-history (>90 day) NSE OHLCV,
    which Dhan's own history endpoint doesn't reliably carry that far
    back. Any other interval, or a non-NSE exchange, 422s - Yahoo isn't
    wired for intraday bars or MCX/CRYPTO."""
    provider = None
    if source != "yahoo":
        try:
            provider = get_provider(exchange)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    to_date = to or date.today()
    from_date = from_ or date.fromordinal(to_date.toordinal() - 7)

    try:
# source=yahoo is public data and never needs (or is gated on) Dhan keys
        credentials = data_credentials(caller, exchange) if source != "yahoo" else None
        candles = fetch_candle_history_cached(provider, exchange, symbol, interval, from_date, to_date, credentials, source=source)
        if source == "yahoo" and exchange == "NSE" and interval in ("daily", "weekly"):
            candles = _fill_yahoo_gaps(candles, caller, symbol, interval, from_date, to_date)
        return candles
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


_GAP_FILL_DAYS = 21
_IST_MIDNIGHT = "T00:00:00+05:30"


def _fill_yahoo_gaps(candles: list[Candle], caller: Caller, symbol: str, interval: str, from_date: date, to_date: date) -> list[Candle]:
    """Yahoo's NSE daily feed sometimes skips a whole trading day (confirmed
    2026-10-13: TATAELXSI had no 2026-10-12 row, so the daily chart lost a
    candle and the weekly bar opened on Tuesday). Dhan's completed daily bars
    for the last few weeks fill those days in; the current weekly bar is then
    rebuilt from the filled dailies. Best-effort - any Dhan failure (no token,
    rate limit) returns Yahoo's series untouched."""
    if not candles or to_date < date.today() - timedelta(days=3):
        return candles  # a range that ended long ago has no recent day to fill
    try:
        recent_from = max(from_date, date.fromordinal(to_date.toordinal() - _GAP_FILL_DAYS))
        daily = candles if interval == "daily" else fetch_candle_history_cached(
            None, "NSE", symbol, "daily", recent_from, to_date, None, source="yahoo"
        )
        have = {c.timestamp[:10] for c in daily}
        dhan = fetch_candle_history_cached(
            get_provider("NSE"), "NSE", symbol, "daily", recent_from, to_date, data_credentials(caller, "NSE")
        )
        added = [
            c.model_copy(update={"timestamp": c.timestamp[:10] + _IST_MIDNIGHT, "interval": "daily"})
            for c in dhan if c.timestamp[:10] not in have
        ]
        if not added:
            return candles
        filled = sorted(daily + added, key=lambda c: c.timestamp)
        if interval == "daily":
            return filled
        last = candles[-1]
        week_start = date.fromisoformat(last.timestamp[:10])
        week = [c for c in filled if date.fromisoformat(c.timestamp[:10]) >= week_start]
        if not any(c in added for c in week):
            return candles
        rebuilt = last.model_copy(update={
            "open": week[0].open,
            "high": max(c.high for c in week),
            "low": min(c.low for c in week),
            "close": week[-1].close,
            "volume": sum(c.volume for c in week),
        })
        return candles[:-1] + [rebuilt]
    except Exception:  # noqa: BLE001 - enrichment only; never break the chart over it
        logging.getLogger(__name__).warning("Dhan gap-fill for %s %s failed; serving Yahoo as-is", symbol, interval, exc_info=True)
        return candles


def fetch_candle_history_cached(provider, exchange, symbol, interval, from_date, to_date, credentials=None, source: Optional[str] = None) -> list[Candle]:
    """The cached (exchange, symbol, interval, from, to, source) fetch
    behind GET /candles/history - also reused by GET /order-blocks, which
    needs the same series (usually at a coarser interval than the chart is
    showing) and benefits from the same cache. Takes an already-resolved
    `provider` (the caller owns the unknown-exchange 404) - None when
    `source="yahoo"`, since that path never touches Dhan/Delta at all.
    Raises ValueError (bad interval) / RuntimeError (provider error) for
    the caller to map. The cache isn't credential-aware - see GET
    /candles/history's docstring."""
    cache_key = (exchange, symbol, interval, from_date, to_date, source)
    with _history_cache_lock:
        cached = _history_cache.get(cache_key)
    if cached is not None:
        candles, fetched_at_monotonic, fetched_at_wall = cached
        if _is_cache_fresh(interval, to_date, fetched_at_monotonic, fetched_at_wall):
            return candles

    if source == "yahoo":
        candles = yahoo.get_candle_history(exchange, symbol, interval, from_date, to_date)
    else:
        candles = interactive_retry(provider.get_candle_history, symbol, interval, from_date, to_date, credentials)
    with _history_cache_lock:
        _history_cache[cache_key] = (candles, time.monotonic(), datetime.now(timezone.utc))
    return candles


@router.get("/candles/cache-status", response_model=CandleCacheStatus)
def get_candle_cache_status(
    exchange: str,
    symbol: str,
    interval: str,
    from_: Optional[date] = Query(default=None, alias="from"),
    to: Optional[date] = None,
    source: Optional[str] = None,
):
    """Whether GET /candles/history currently holds a live (not yet TTL-
    expired) cache entry for this exact tuple, and when it was fetched -
    backs the signal-generation backtest form's "data cached at HH:MM"
    hint. Same from_/to/source defaulting as GET /candles/history itself,
    so a caller passing the same args to both always asks about the same
    key - doesn't validate exchange/interval against a real provider (an
    unknown/malformed one just reports cached=False, same as a genuine
    miss, since there's nothing more specific to say)."""
    to_date = to or date.today()
    from_date = from_ or date.fromordinal(to_date.toordinal() - 7)

    cache_key = (exchange, symbol, interval, from_date, to_date, source)
    with _history_cache_lock:
        cached = _history_cache.get(cache_key)
    if cached is None:
        return CandleCacheStatus(cached=False)

    _, fetched_at_monotonic, fetched_at_wall = cached
    if not _is_cache_fresh(interval, to_date, fetched_at_monotonic, fetched_at_wall):
        return CandleCacheStatus(cached=False)
    return CandleCacheStatus(cached=True, fetched_at=fetched_at_wall.isoformat())


@router.post("/candles/cache/clear", status_code=204)
def clear_candle_cache_entry(
    exchange: str,
    symbol: str,
    interval: str,
    from_: Optional[date] = Query(default=None, alias="from"),
    to: Optional[date] = None,
    source: Optional[str] = None,
):
    """Evicts one exact cache entry (same tuple/defaulting as GET
    /candles/history and /candles/cache-status) - a manual "force refresh"
    for a caller who wants the next GET /candles/history for these exact
    args to genuinely re-fetch from the provider instead of serving the
    cached copy, e.g. after suspecting a provider-side correction to
    historical data. A no-op (still 204) if nothing was cached for this
    key - clearing something already absent isn't an error."""
    to_date = to or date.today()
    from_date = from_ or date.fromordinal(to_date.toordinal() - 7)

    cache_key = (exchange, symbol, interval, from_date, to_date, source)
    with _history_cache_lock:
        _history_cache.pop(cache_key, None)


@router.get("/candles/availability", response_model=DataAvailability)
def get_data_availability(exchange: str, symbol: str, interval: str):
    """Backs the signal-generation backtest form's data-availability hint -
    see DataAvailability's own docstring for why Dhan (NSE/MCX) and Delta
    (CRYPTO) report genuinely different things here."""
    try:
        provider = get_provider(exchange)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        return provider.get_data_availability(symbol, interval)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
