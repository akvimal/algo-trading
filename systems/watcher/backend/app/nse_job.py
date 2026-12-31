"""The NSE and MCX watch job: on each closed 1min candle of a trading day, reads market-data's analysis snapshot for NIFTY and
BANKNIFTY (GOLDM and CRUDEOILM on MCX), judges it (nse_rules, with the market's profile), journals the result and, for NSE only
and with paper orders switched on, places and manages paper option trades through execution's /agent/orders. MCX is
journal only. Runs beside the BTC/ETH loop (runner.py) with its own thread and watchdog.

The switches (judging on/off, NSE paper orders, trigger interval) are read from watcher.settings on every candle.
This service places no order anywhere else and holds no broker credential. Off unless ANALYSIS_KEY is set."""

import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, time as clock, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from app import db, ema_job, ema_rules, mcx_rules, nse_rules, runner, summary
from app.config import settings

logger = logging.getLogger("watcher.nse")

IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class Market:
    exchange: str
    symbols: tuple
    profile: nse_rules.Profile
    first_close: clock  # India time of the first and last 1min closes that are looked at
    last_close: clock
    orders: bool  # whether paper orders exist for this market at all


NSE = Market("NSE", ("NIFTY", "BANKNIFTY"), nse_rules.NSE, clock(9, 16), clock(15, 30), orders=True)
# The snapshot knows the day's real MCX hours (US summer time, morning-closed holidays); these are the outer bounds.
MCX = Market("MCX", ("GOLDM", "CRUDEOILM"), mcx_rules.MCX, clock(9, 1), clock(23, 55), orders=False)
MARKETS = (NSE, MCX)
MARKET_OF = {symbol: m for m in MARKETS for symbol in m.symbols}
LIVE_STATUSES = ("placing", "open")
ENTRY_STATUSES = ("placing", "open", "closed")


class Api:
    """The two services this job talks to."""

    def snapshot(self, symbol: str, as_of: datetime = None) -> dict:
        params = {"exchange": MARKET_OF[symbol].exchange, "symbol": symbol}
        if as_of is not None:
            params["as_of"] = as_of.astimezone(IST).isoformat()
        r = requests.get(
            f"{settings.market_data_base_url}/analysis/snapshot", params=params,
            headers={"X-Analysis-Key": settings.analysis_key}, timeout=30,
        )
        r.raise_for_status()
        return r.json()

    def chart_symbol(self, exchange: str, symbol: str) -> str:
        """What the underlying's candles are stored under: the near future for MCX."""
        r = requests.get(
            f"{settings.market_data_base_url}/instruments/resolve", params={"segment": exchange, "underlying": symbol}, timeout=30,
        )
        r.raise_for_status()
        return r.json()["chart_symbol"]

    def candles(self, exchange: str, symbol: str, interval: str, first, last) -> list[dict]:
        r = requests.get(
            f"{settings.market_data_base_url}/candles/history",
            params={"exchange": exchange, "symbol": symbol, "interval": interval, "from": first.isoformat(), "to": last.isoformat()},
            headers={"X-Analysis-Key": settings.analysis_key}, timeout=60,
        )
        r.raise_for_status()
        return [{"at": c["timestamp"], **{k: c[k] for k in ("open", "high", "low", "close")}} for c in r.json()]

    def _orders(self, method: str, path: str = "", **kw):
        return requests.request(
            method, f"{settings.execution_base_url}/agent/orders{path}",
            headers={"X-Watch-Order-Secret": settings.watch_order_secret}, timeout=30, **kw,
        )

    def open(self, body: dict) -> dict:
        r = self._orders("post", json=body)
        if r.status_code == 409 or r.status_code == 422:
            return {"status": "REJECTED", "rejection_reason": r.json().get("detail"), "order_id": None}
        r.raise_for_status()
        return r.json()

    def get(self, client_ref: str, book: str = "zones"):
        r = self._orders("get", params={"client_ref": client_ref, "book": book})
        r.raise_for_status()
        return next(iter(r.json()), None)

    def move(self, client_ref: str, stop: float = None, target: float = None, book: str = "zones") -> None:
        self._orders("put", f"/{client_ref}", params={"book": book}, json={"stop": stop, "target": target}).raise_for_status()

    def close(self, client_ref: str, book: str = "zones") -> dict:
        r = self._orders("post", f"/{client_ref}/close", params={"book": book})
        r.raise_for_status()
        return r.json()


def bar_closed_in_session(bar_at: datetime, market: Market = NSE) -> bool:
    closed = (bar_at + timedelta(minutes=1)).astimezone(IST)
    return closed.weekday() < 5 and market.first_close <= closed.time() <= market.last_close


def client_ref(version: str, symbol: str, zone: nse_rules.ZoneKey, test_number: int) -> str:
    origin = int(datetime.fromisoformat(zone.origin_at).timestamp())
    return f"{version}.{symbol}.{zone.tf}.{zone.kind}.{origin}.{test_number}"


def _mine(session, model, symbol: str):
    """Every version's rows: a trade opened before an interval change is still managed and still counts as open."""
    return session.query(model).filter(
        model.user_id == settings.watch_user_id, model.exchange == MARKET_OF[symbol].exchange, model.symbol == symbol)


def history(session, symbol: str, day, version: str) -> nse_rules.History:
    used, open_zones, open_count, entries = {}, set(), 0, 0
    for row in _mine(session, db.JournalSetup, symbol):
        key = nse_rules.ZoneKey(row.zone_tf, row.zone_kind, row.zone_origin_at)
        if row.rules_version == version:
            used.setdefault(key, set()).add(row.test_number)
        if row.status in LIVE_STATUSES:
            open_zones.add(key)
            open_count += 1
        if row.day == day and row.status in ENTRY_STATUSES:  # the day's cap holds across versions
            entries += 1
    return nse_rules.History(used, frozenset(open_zones), open_count, entries)


def _move_record(at: datetime, field: str, old: float, new: float) -> dict:
    return {"at": at.astimezone(IST).isoformat(), "field": field, "from": old, "to": new}


def _place(session, row, api, notify) -> None:
    order = api.open({"client_ref": row.client_ref, "symbol": row.symbol, "direction": row.direction,
                      "stop": row.stop, "target": row.target})
    _adopt(row, order)
    session.commit()
    if row.status == "open":
        notify(f"NSE watch: {row.direction} {row.symbol} opened (paper). Entry {row.entry}, stop {row.stop}, target {row.target}, qty {order.get('quantity')}.")
    else:
        notify(f"NSE watch: {row.direction} {row.symbol} setup was not placed: {row.status_reason}")


def _adopt(row, order: dict) -> None:
    row.order_id = order.get("order_id")
    if order["status"] == "REJECTED":
        row.status, row.status_reason = "rejected", order.get("rejection_reason")
        return
    row.status = "open" if order["status"] == "OPEN" else "closed"
    row.entry = order.get("entry_spot") or row.entry


def manage_open(session, symbol: str, snapshot: dict, api, notify, now: datetime) -> None:
    """Every live trade of this symbol: settle what execution already closed, move stop and target, warn on the time stop."""
    for row in _mine(session, db.JournalSetup, symbol).filter(db.JournalSetup.status.in_(LIVE_STATUSES)).all():
        order = api.get(row.client_ref)
        if order is None:
            # The process stopped between writing the row and placing: the price has moved on, so it is not placed late.
            row.status, row.status_reason = "failed", "the order was never placed"
            session.commit()
            continue
        if order["status"] != "OPEN":
            _adopt(row, order)
            row.exit_reason, row.pnl = order.get("exit_reason"), order.get("pnl")
            session.commit()
            notify(f"NSE watch: {row.symbol} {row.direction} closed ({row.exit_reason or row.status}), P&L {row.pnl}.")
            continue
        if row.status == "placing":
            _adopt(row, order)
        since = db.aware(row.bar_at) + timedelta(minutes=1)
        trade = nse_rules.Trade(row.direction, row.entry, row.initial_stop, row.stop, row.target, since)
        stop, target, one_r = nse_rules.manage(snapshot, trade)
        if stop is not None or target is not None:
            api.move(row.client_ref, stop=stop, target=target)
            moves = list(row.moves or [])
            if stop is not None:
                moves.append(_move_record(now, "stop", row.stop, stop))
                notify(f"NSE watch: {row.symbol} stop moved {row.stop} -> {stop}.")
                row.stop = stop
            if target is not None:
                moves.append(_move_record(now, "target", row.target, target))
                row.target = target
            row.moves = moves
        if not one_r and not row.time_stop_alerted and now - since >= nse_rules.TIME_STOP:
            row.time_stop_alerted = True
            minutes = int(nse_rules.TIME_STOP.total_seconds() // 60)
            notify(f"NSE watch: {row.symbol} {row.direction} has not reached 1R in {minutes} minutes. Nothing was changed.")
        session.commit()


def check_symbol(
    session, symbol: str, bar_at: datetime, api, notify, now: datetime, as_of: datetime = None, managed: dict = None
) -> bool:
    """Judges the candle starting at bar_at and journals it. False means the candle is not there yet, so try again.
    `as_of` replays a past moment: orders are never placed or managed then."""
    replay = as_of is not None
    cfg = session.get(db.WatcherSettings, 1)
    market = MARKET_OF[symbol]
    if market is NSE:
        enabled, minutes, orders_on = cfg.nse_enabled, cfg.nse_interval_minutes, cfg.nse_orders_enabled
    else:
        enabled, minutes, orders_on = cfg.mcx_enabled, market.profile.trigger_minutes, False
    version = nse_rules.version(minutes, market.profile)
    closed_at = (bar_at + timedelta(minutes=1)).astimezone(IST)
    # A replay is asked for explicitly, so it judges whether or not the job is switched on.
    judge = (replay or enabled) and nse_rules.ends_interval(closed_at, minutes, market.profile)
    managed = {} if managed is None else managed  # symbol -> last candle managed, for the minutes that are not judged
    if judge:
        seen = _mine(session, db.JournalCheck, symbol).filter(
            db.JournalCheck.bar_at == bar_at, db.JournalCheck.rules_version == version)
        if seen.first() is not None:
            return True
    elif replay or managed.get(symbol) == bar_at or _mine(session, db.JournalSetup, symbol).filter(
            db.JournalSetup.status.in_(LIVE_STATUSES)).first() is None:
        return True  # nothing to judge or manage on this candle
    if managed.get(("closed", symbol)) == bar_at:
        return True
    snapshot = api.snapshot(symbol, as_of)
    if snapshot["phase"] is None:
        managed[("closed", symbol)] = bar_at  # holiday or out of hours: do not ask again for this candle
        return True
    candles = snapshot["candles"]
    if not candles or nse_rules.at(candles[-1]) < bar_at:
        return False
    if not replay:
        manage_open(session, symbol, snapshot, api, notify, now)
        managed[symbol] = bar_at
    if not judge:
        return True

    day = bar_at.astimezone(IST).date()
    verdict = nse_rules.evaluate(snapshot, history(session, symbol, day, version), minutes, market.profile)
    common = dict(
        user_id=settings.watch_user_id, exchange=market.exchange, symbol=symbol, rules_version=version, day=day, bar_at=bar_at,
        verdict=verdict.verdict, reason=verdict.reason, test_number=verdict.test_number, entry=verdict.entry,
        stop=verdict.stop, target=verdict.target, zone_tf=verdict.zone.tf if verdict.zone else None,
    )
    row = None
    if verdict.zone is not None:
        status, why = "skipped", None
        if verdict.verdict == "setup":
            if replay or not orders_on:
                status, why = "not_placed", "replay" if replay else ("orders are off" if market.orders else "journal only")
            elif snapshot.get("is_expiry_day") is None:
                status, why = "not_placed", "the nearest expiry is unknown"
            else:
                status = "placing"
        row = db.JournalSetup(
            **common, client_ref=client_ref(version, symbol, verdict.zone, verdict.test_number), zone_kind=verdict.zone.kind,
            zone_origin_at=verdict.zone.origin_at, direction=verdict.direction, initial_stop=verdict.stop, status=status,
            status_reason=why, snapshot=snapshot, moves=[],
        )
        session.add(row)
    # The check keeps the snapshot without its candles (market-data can give those again); a setup keeps all of it.
    session.add(db.JournalCheck(**common, snapshot={k: v for k, v in snapshot.items() if not k.startswith("candles")}))
    session.commit()
    if row is not None and row.status == "placing":
        _place(session, row, api, notify)
    return True


class Failure:
    """One alert when the job starts failing, one when it works again."""

    def __init__(self):
        self.failing: set[str] = set()

    def bad(self, symbol: str, exc: Exception) -> None:
        if symbol not in self.failing:
            self.failing.add(symbol)
            runner.send_telegram(f"{MARKET_OF[symbol].exchange} watch: the job is failing for {symbol} ({type(exc).__name__}).")

    def good(self, symbol: str) -> None:
        if symbol in self.failing:
            self.failing.discard(symbol)
            runner.send_telegram(f"{MARKET_OF[symbol].exchange} watch: {symbol} is being checked again.")


def _log(text: str) -> None:
    """Trades are not sent to Telegram one by one (see summary.py); this keeps them in the service's log."""
    logger.info("%s", text)


def cycle(stall: runner.Stall, failure: Failure, now: datetime, api=None, managed: dict = None, ema: dict = None) -> None:
    api = api or Api()
    with db.SessionLocal() as session:
        cfg = session.get(db.WatcherSettings, 1)
        cfg.nse_heartbeat_at = now
        session.commit()
        bar_at = runner.last_closed_bar(now, "1min")
        for symbol, market in MARKET_OF.items():
            if not bar_closed_in_session(bar_at, market):
                stall.since.pop(symbol, None)
                stall.alerted.discard(symbol)
                continue
            try:
                if check_symbol(session, symbol, bar_at, api, _log, now, managed=managed):
                    stall.good(symbol)
                else:
                    stall.bad(symbol, now)
                failure.good(symbol)
            except Exception as exc:  # noqa: BLE001 - one symbol's failure must not stop the other
                session.rollback()
                logger.error("nse watch failed for %s: %s", symbol, exc)
                failure.bad(symbol, exc)
                stall.bad(symbol, now)
        for profile in (ema_rules.NSE, ema_rules.MCX) if ema is not None else ():
            for symbol in profile.symbols:
                if not bar_closed_in_session(bar_at, MARKET_OF[symbol]):
                    continue
                try:
                    ema_job.check(session, symbol, profile, bar_at, api, _log, now, ema)
                    failure.good(symbol)
                except Exception as exc:  # noqa: BLE001 - one symbol's failure must not stop the others
                    session.rollback()
                    logger.error("ema watch failed for %s: %s", symbol, exc)
                    failure.bad(symbol, exc)
        try:
            summary.send_due(session, now, runner.send_telegram)
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            logger.error("session summary failed: %s", exc)


def start() -> None:
    if not settings.analysis_key:
        logger.info("nse watch is off: ANALYSIS_KEY is not set")
        return
    beat = [time.monotonic()]

    def loop():
        stall, failure, managed, ema = runner.Stall(), Failure(), {}, {}
        while True:
            try:
                cycle(stall, failure, datetime.now(timezone.utc), managed=managed, ema=ema)
            except Exception:  # noqa: BLE001
                logger.exception("nse watch cycle failed")
            beat[0] = time.monotonic()
            time.sleep(runner.POLL_SECONDS)

    def watchdog():
        while True:
            time.sleep(30)
            if time.monotonic() - beat[0] > runner.HUNG_AFTER_SECONDS:
                logger.critical("nse watch loop is stuck - exiting so it gets restarted")
                os._exit(1)

    threading.Thread(target=loop, daemon=True, name="nse-watch").start()
    threading.Thread(target=watchdog, daemon=True, name="nse-watchdog").start()
