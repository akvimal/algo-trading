"""The EMA 14/20 crossovers (ema_rules): NIFTY on 3min candles, GOLDM and CRUDEOILM on 5min. Journals each cross to
watcher.ema_trades and, with that market's paper orders on, buys ATM options (sized by execution to the risk at the stop) through execution's /agent/orders in the
"ema" book, trails the stop and closes at the profile's square-off. Runs inside the NSE job's loop. Execution watches the stop
between candles.

The switches (watcher.settings) are read on every candle; open trades are managed either way."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app import db, ema_rules, nse_rules
from app.config import settings

LIVE_STATUSES = ("placing", "open")
ENTRY_STATUSES = ("placing", "open", "closed")
IST = ZoneInfo("Asia/Kolkata")
BOOK = "ema"
MIN_CANDLES = 100  # enough for both averages to have settled
HISTORY_DAYS = 7  # calendar days: enough candles for the averages over a long weekend


def _mine(session, symbol: str):
    return session.query(db.EmaTrade).filter(db.EmaTrade.user_id == settings.watch_user_id, db.EmaTrade.symbol == symbol)


def switches(cfg, profile: ema_rules.Profile) -> tuple[bool, bool]:
    """(judge crosses, place paper orders)."""
    if profile.exchange == "NSE":
        return cfg.ema_enabled, cfg.ema_orders_enabled
    return cfg.mcx_ema_enabled, cfg.mcx_ema_orders_enabled


def _adopt(row, order: dict) -> None:
    row.order_id = order.get("order_id")
    row.entry_premium, row.exit_premium = order.get("entry_premium"), order.get("exit_premium")
    row.exit_reason, row.pnl = order.get("exit_reason"), order.get("pnl")
    if order["status"] == "REJECTED":
        row.status, row.status_reason = "rejected", order.get("rejection_reason")
        return
    row.status = "open" if order["status"] == "OPEN" else "closed"
    row.entry = order.get("entry_spot") or row.entry


def _settle(session, row, order: dict, notify) -> None:
    """Execution closed it: the stop, a manual close or its own square-off."""
    _adopt(row, order)
    session.commit()
    notify(f"EMA 14/20: {row.symbol} {row.direction} closed ({row.exit_reason or row.status}), P&L {row.pnl}.")


def manage(session, symbol: str, profile: ema_rules.Profile, api, notify, now: datetime, bars: list = None) -> None:
    """Settles closed trades and closes at the square-off; with a freshly closed candle's `bars`, also trails the stop."""
    local = now.astimezone(IST)
    for row in _mine(session, symbol).filter(db.EmaTrade.status.in_(LIVE_STATUSES)).all():
        order = api.get(row.client_ref, book=BOOK)
        if order is None:
            # The process stopped between writing the row and placing: the price has moved on, so it is not placed late.
            row.status, row.status_reason = "failed", "the order was never placed"
            session.commit()
            continue
        if order["status"] != "OPEN":
            _settle(session, row, order, notify)
            continue
        if row.status == "placing":
            _adopt(row, order)
        if local.date() > row.day or local.time() >= profile.square_off:
            _settle(session, row, api.close(row.client_ref, book=BOOK), notify)
            continue
        if bars:
            since = db.aware(row.bar_at) + profile.bar
            stop = ema_rules.trail(bars, row.direction, row.entry, row.initial_stop, row.stop, since)
            if stop is not None:
                api.move(row.client_ref, stop=stop, book=BOOK)
                row.moves = [*(row.moves or []), {"at": local.isoformat(), "field": "stop", "from": row.stop, "to": stop}]
                notify(f"EMA 14/20: {row.symbol} stop moved {row.stop} -> {stop}.")
                row.stop = stop
        session.commit()


def candles(api, symbol: str, profile: ema_rules.Profile, bar_at: datetime):
    """Closed candles up to the one starting at bar_at; None while market-data does not have it yet. MCX candles are the near
    future's, under its own contract name."""
    day = bar_at.astimezone(IST).date()
    chart = symbol if profile.exchange == "NSE" else api.chart_symbol(profile.exchange, symbol)
    found = api.candles(profile.exchange, chart, f"{profile.minutes}min", day - timedelta(days=HISTORY_DAYS), day)
    bars = [b for b in found if nse_rules.at(b) <= bar_at]
    return bars if bars and nse_rules.at(bars[-1]) == bar_at else None


def judge(session, symbol: str, profile: ema_rules.Profile, bars: list, snapshot: dict, api, notify, orders_on: bool):
    """Journals the cross on the last candle, if there is one in entry hours, and places it."""
    direction = ema_rules.cross(bars)
    closed = profile.closed_at(bars[-1])
    if direction is None or not profile.entry_from <= closed.time() <= profile.entry_until:
        return None
    bar_at, day = nse_rules.at(bars[-1]).astimezone(timezone.utc), closed.date()
    ref = f"{profile.version}.{symbol}.{int(bar_at.timestamp())}"
    if session.query(db.EmaTrade).filter(db.EmaTrade.client_ref == ref).first() is not None:
        return None
    status, why = "placing", None
    if _mine(session, symbol).filter(db.EmaTrade.status.in_(LIVE_STATUSES)).first() is not None:
        status, why = "skipped", "a trade is already open"
    elif _mine(session, symbol).filter(db.EmaTrade.day == day, db.EmaTrade.status.in_(ENTRY_STATUSES)).count() >= ema_rules.MAX_ENTRIES_PER_DAY:
        status, why = "skipped", f"{ema_rules.MAX_ENTRIES_PER_DAY} entries already today"
    elif snapshot.get("is_expiry_day"):
        status, why = "skipped", "no option buying on expiry day"
    elif not orders_on:
        status, why = "not_placed", "orders are off"
    elif snapshot.get("is_expiry_day") is None:
        status, why = "not_placed", "the nearest expiry is unknown"
    stop = ema_rules.first_stop(bars, direction)
    entry = bars[-1]["close"]
    row = db.EmaTrade(
        user_id=settings.watch_user_id, symbol=symbol, rules_version=profile.version, day=day, bar_at=bar_at,
        direction=direction, entry=entry, initial_stop=stop, stop=stop, status=status, status_reason=why, client_ref=ref, moves=[],
    )
    session.add(row)
    session.commit()
    if status != "placing":
        return row
    order = api.open({"client_ref": ref, "symbol": symbol, "direction": direction, "stop": stop, "book": BOOK})
    _adopt(row, order)
    session.commit()
    if row.status == "open":
        notify(f"EMA 14/20: {direction} {symbol} opened (paper). Price {row.entry}, stop {stop}, premium {row.entry_premium}, qty {order.get('quantity')}.")
    else:
        notify(f"EMA 14/20: {direction} {symbol} cross was not placed: {row.status_reason}")
    return row


def check(
    session, symbol: str, profile: ema_rules.Profile, bar_at_1m: datetime, api, notify, now: datetime, state: dict
) -> None:
    """Called for each closed 1min candle of the market's session. `state` remembers, per symbol, what was already done."""
    done = state.setdefault(symbol, {})
    if done.get("minute") == bar_at_1m:
        return
    enabled, orders_on = switches(session.get(db.WatcherSettings, 1), profile)
    live = _mine(session, symbol).filter(db.EmaTrade.status.in_(LIVE_STATUSES)).first() is not None
    closed = bar_at_1m + timedelta(minutes=1)
    bar_at = closed - profile.bar
    ends_bar = nse_rules.ends_interval(closed.astimezone(IST), profile.minutes)
    wanted = ends_bar and done.get("bar") != bar_at and (enabled or live)
    bars = candles(api, symbol, profile, bar_at) if wanted else None
    if live:
        manage(session, symbol, profile, api, notify, now, bars)
    if wanted and bars is None:
        return  # the candle is not there yet: try again on the next poll
    if bars and enabled and len(bars) >= MIN_CANDLES:
        snapshot = api.snapshot(symbol)
        if snapshot["phase"] is not None:
            judge(session, symbol, profile, bars, snapshot, api, notify, orders_on)
    if bars:
        done["bar"] = bar_at
    done["minute"] = bar_at_1m
