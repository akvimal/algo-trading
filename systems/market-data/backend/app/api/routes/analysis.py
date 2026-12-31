"""GET /analysis/snapshot: read-only market facts for an outside reader holding the analysis key (app/auth.py's require_analysis_key).
Fetches the inputs and hands them to app/domain/analysis.py. No trade suggestion, no order path, no writes.

OI comes from market_data.oi_strike_snapshot (app/scheduler.py's recorder, platform credential), the only OI history there is, for
both a live and a past request. Dhan lists no expiries in the past, so a past request takes the expiry from those rows."""

import logging
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.adapters.db.models import OiStrikeSnapshot
from app.adapters.db.session import get_db
from app.api.routes.candles import fetch_candle_history_cached
from app.auth import Caller, require_analysis_key
from app.config import settings
from app.data_access import data_credentials
from app.domain.analysis import build_snapshot
from app.domain.dhan_retry import interactive_retry
from app.domain.market_calendar import is_nse_closed, mcx_session
from app.providers.router import get_provider

router = APIRouter()
logger = logging.getLogger(__name__)

SYMBOLS = {"NSE": ("NIFTY", "BANKNIFTY"), "MCX": ("GOLDM", "CRUDEOILM")}
_DAILY_LOOKBACK_DAYS = 20


def _oi_snapshots(db: Session, exchange: str, symbol: str, as_of: datetime) -> dict[datetime, list[dict]]:
    """This day's strike snapshots at or before `as_of`, by the moment recorded. Empty if the table cannot be read."""
    tz = as_of.tzinfo
    day_start = as_of.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        rows = (
            db.query(OiStrikeSnapshot)
            .filter(
                OiStrikeSnapshot.exchange == exchange,
                OiStrikeSnapshot.symbol == symbol,
                OiStrikeSnapshot.recorded_at >= day_start,
                OiStrikeSnapshot.recorded_at <= as_of,
            )
            .all()
        )
    except Exception:  # noqa: BLE001 - OI is reported as missing rather than losing the candles and zones
        logger.exception("analysis snapshot: could not read OI snapshots for %s", symbol)
        return {}
    out: dict[datetime, list[dict]] = {}
    for r in rows:
        out.setdefault(r.recorded_at.astimezone(tz), []).append(
            {"expiry": r.expiry, "strike": r.strike, "ce_oi": r.ce_oi, "pe_oi": r.pe_oi}
        )
    return out


@router.get("/analysis/snapshot")
def get_snapshot(
    exchange: str,
    symbol: str,
    as_of: Optional[datetime] = Query(default=None, description="IST when no offset is given; a '+' in an offset must be sent as %2B"),
    caller: Caller = Depends(require_analysis_key),
    db: Session = Depends(get_db),
):
    exchange, symbol = exchange.strip().upper(), symbol.strip().upper()
    if symbol not in SYMBOLS.get(exchange, ()):
        supported = "; ".join(f"{', '.join(names)} on {name}" for name, names in SYMBOLS.items())
        raise HTTPException(status_code=422, detail=f"only {supported} are supported")
    tz = ZoneInfo(settings.timezone)
    now = datetime.now(tz)
    live = as_of is None
    moment = now if as_of is None else (as_of.replace(tzinfo=tz) if as_of.tzinfo is None else as_of.astimezone(tz))
    if moment > now:
        raise HTTPException(status_code=422, detail="as_of is in the future")

    credentials = data_credentials(caller, exchange)
    provider = get_provider(exchange)
    lookback = settings.analysis_zone_lookback_days
    day = moment.date()
    try:
        resolved = provider.resolve_underlying(symbol)
        if resolved is None:
            raise HTTPException(status_code=502, detail=f"'{symbol}' is not in the instrument master")
        chart = resolved.chart_symbol
        # Calendar days that certainly hold `lookback` trading days, holidays included.
        one_min = fetch_candle_history_cached(
            provider, exchange, chart, "1min", day - timedelta(days=lookback * 2 + 7), day, credentials
        )
        daily = fetch_candle_history_cached(
            provider, exchange, chart, "daily", day - timedelta(days=_DAILY_LOOKBACK_DAYS), day, credentials
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    snapshots = _oi_snapshots(db, exchange, symbol, moment)
    expiry = snapshots[max(snapshots)][0]["expiry"] if snapshots else None
    ltp = None
    if live:
        try:
            ltp = interactive_retry(provider.get_ltp, chart, credentials)
        except (RuntimeError, ValueError):
            logger.warning("analysis snapshot: no live price for %s", symbol, exc_info=True)
        try:
            listed = interactive_retry(provider.get_expiry_list, chart, credentials) or []
            expiry = min((e for e in listed if e >= day.isoformat()), default=expiry)
        except RuntimeError:
            logger.warning("analysis snapshot: could not list expiries for %s", symbol, exc_info=True)

    hours = mcx_session if exchange == "MCX" else None
    return build_snapshot(symbol, moment, one_min, daily, snapshots, expiry, is_nse_closed(day), lookback, ltp, hours)
