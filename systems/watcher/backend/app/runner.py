"""The watcher loop. Every few seconds it beats the heartbeat and, when an
entry candle has just closed, judges that one candle for each symbol. Only the
latest closed candle is ever judged, so a restart or an outage replays nothing."""

import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from app import db, market, rules
from app.config import settings

logger = logging.getLogger("watcher")

MINUTES = {"1min": 1, "3min": 3, "5min": 5, "15min": 15, "30min": 30, "60min": 60}
SYMBOLS = ["BTCUSD", "ETHUSD"]
_HISTORY_DAYS = {"1min": 1, "3min": 2, "5min": 3, "15min": 7, "30min": 15, "60min": 30}

POLL_SECONDS = 5
SETTLE = timedelta(seconds=8)  # let the provider publish the closing bar
STALL_AFTER = timedelta(minutes=5)  # no usable data this long: alert
HUNG_AFTER_SECONDS = 180  # loop not turning: exit so Docker restarts the service
KEEP_DAYS = 30


def last_closed_bar(now: datetime, interval: str) -> datetime:
    """Start of the newest candle that closed at least SETTLE ago."""
    size = MINUTES[interval] * 60
    closed = int((now - SETTLE).timestamp()) // size * size
    return datetime.fromtimestamp(closed - size, tz=timezone.utc)


def in_window(now: datetime, start, end) -> bool:
    """India time. No window set means always; start after end spans midnight."""
    if start is None or end is None:
        return True
    t = now.astimezone(ZoneInfo("Asia/Kolkata")).time()
    return start <= t <= end if start <= end else t >= start or t <= end


def send_telegram(text: str) -> None:
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
            json={"chat_id": settings.telegram_chat_id, "text": text}, timeout=10,
        ).raise_for_status()
    except requests.RequestException as exc:
        logger.warning("telegram alert failed: %s", type(exc).__name__)  # the message would contain the token


class Stall:
    """One alert when data stops for a symbol, one when it returns."""

    def __init__(self):
        self.since: dict[str, datetime] = {}
        self.alerted: set[str] = set()

    def bad(self, symbol: str, now: datetime) -> None:
        since = self.since.setdefault(symbol, now)
        if now - since >= STALL_AFTER and symbol not in self.alerted:
            self.alerted.add(symbol)
            send_telegram(f"TradeRight watcher: no market data for {symbol} for {int(STALL_AFTER.total_seconds() // 60)} minutes.")

    def good(self, symbol: str) -> None:
        self.since.pop(symbol, None)
        if symbol in self.alerted:
            self.alerted.discard(symbol)
            send_telegram(f"TradeRight watcher: {symbol} data is arriving again.")


def check_symbol(session, cfg, symbol: str, bar_at: datetime, source=market) -> bool:
    """Judges the candle starting at bar_at and records it. False means the
    candle is not there yet, so try again."""
    interval, higher = cfg.entry_interval, cfg.structure_interval
    if session.get(db.ObservationRow, (symbol, interval, bar_at)) is not None:
        return True
    entry = source.candles(symbol, interval, _HISTORY_DAYS[interval])
    if not entry or entry[-1].at < bar_at:
        return False
    entry = [c for c in entry if c.at <= bar_at]
    days = _HISTORY_DAYS[higher]
    trend, zones = source.structure(symbol, higher, days, cfg.swing_lookback, cfg.ob_lookback)
    score = None if cfg.oi_rule == "off" else source.oi_score(symbol, cfg.oi_window)
    result = rules.evaluate(
        trend, zones, entry, source.candles(symbol, higher, days), score,
        rules.Params(cfg.min_risk_reward, cfg.oi_rule),
    )

    now = datetime.now(timezone.utc)
    for z in zones:
        row = session.get(db.OrderBlockRow, (symbol, higher, z.kind, z.origin_at))
        if row is None:
            session.add(db.OrderBlockRow(symbol=symbol, interval=higher, kind=z.kind, origin_at=z.origin_at, proximal=z.proximal, distal=z.distal))
        else:
            row.proximal, row.distal, row.last_seen = z.proximal, z.distal, now

    outcome, reason = result.outcome, result.reason
    if outcome == "setup":
        key = rules.setup_id(symbol, higher, result.zone)
        if session.get(db.SetupRow, key) is None:
            session.add(db.SetupRow(
                setup_id=key, symbol=symbol, direction=result.direction, bar_at=bar_at, entry=result.entry,
                stop_loss=result.stop_loss, target=result.target, risk_reward=result.risk_reward, oi_score=score,
            ))
        else:
            outcome, reason = "watching", "this zone already gave its one setup"
    session.add(db.ObservationRow(
        symbol=symbol, interval=interval, bar_at=bar_at, outcome=outcome, reason=reason, trend=trend,
        oi_score=score, close=entry[-1].close,
    ))
    session.commit()
    return True


def cycle(stall: Stall, now: datetime) -> None:
    with db.SessionLocal() as session:
        cfg = session.get(db.WatcherSettings, 1)
        cfg.heartbeat_at = now
        session.commit()
        if not cfg.running or not in_window(now, cfg.window_from, cfg.window_to):
            stall.since.clear()
            stall.alerted.clear()
            return
        bar_at = last_closed_bar(now, cfg.entry_interval)
        for symbol in [s for s in cfg.symbols.split(",") if s in SYMBOLS]:
            try:
                if check_symbol(session, cfg, symbol, bar_at):
                    stall.good(symbol)
                else:
                    stall.bad(symbol, now)
            except Exception:  # noqa: BLE001 - one symbol's failure must not stop the other
                session.rollback()
                logger.exception("watcher cycle failed for %s", symbol)
                stall.bad(symbol, now)


def prune(now: datetime) -> None:
    with db.SessionLocal() as session:
        session.query(db.ObservationRow).filter(db.ObservationRow.bar_at < now - timedelta(days=KEEP_DAYS)).delete()
        session.commit()


def start() -> None:
    beat = [time.monotonic()]

    def loop():
        stall, pruned_on = Stall(), None
        while True:
            now = datetime.now(timezone.utc)
            try:
                cycle(stall, now)
                if pruned_on != now.date():
                    prune(now)
                    pruned_on = now.date()
            except Exception:  # noqa: BLE001
                logger.exception("watcher cycle failed")
            beat[0] = time.monotonic()
            time.sleep(POLL_SECONDS)

    def watchdog():
        while True:
            time.sleep(30)
            if time.monotonic() - beat[0] > HUNG_AFTER_SECONDS:
                logger.critical("watcher loop is stuck - exiting so it gets restarted")
                os._exit(1)

    threading.Thread(target=loop, daemon=True, name="watcher").start()
    threading.Thread(target=watchdog, daemon=True, name="watchdog").start()
