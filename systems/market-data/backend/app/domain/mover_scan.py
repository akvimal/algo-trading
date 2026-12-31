"""The end-of-day mover scan and its price watch.

Each evening: every Nifty 500 stock that closed MOVE_PCT or more up gets a fundamental score (reused for REUSE_DAYS) and, unless
it already has a live plan, a fresh price plan. The same pass trails open stops and drops stale waiting plans. During market hours
`watch` runs live plans against completed 15-minute candles. Paper only: every trade lives in market_data.stock_plans; no order is
placed anywhere (execution squares off paper positions daily, so it cannot hold a multi-week one). Alerts go to the platform
Telegram chat and are sent only after the change is committed.
"""

import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.adapters.db.models import EquityDailyBar, EquityScreenerSnapshot, StockFundamentals, StockPlan, StockPlanEvent
from app.config import settings
from app.domain import fundamentals, price_plan
from app.domain.models import Candle
from app.domain.notify import send_telegram
from app.domain.order_blocks import _atr
from app.providers import dhan, yahoo_fundamentals

logger = logging.getLogger(__name__)

MOVE_PCT = 3.0
UNIVERSE = "NIFTY500"
REUSE_DAYS = 30
HISTORY_DAYS = 5 * 365
MIN_COVERED = 0.9  # of the universe with the day's bar, else the screener has not finished
WATCH_INTERVAL = "15min"


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def _candle(b: EquityDailyBar) -> Candle:
    return Candle(exchange=b.exchange, symbol=b.symbol, interval="daily", open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume, timestamp=f"{b.bar_date.isoformat()}T00:00:00", provider="cache")


def _stored(db: Session, symbol: str, since: date) -> list[Candle]:
    rows = db.query(EquityDailyBar).filter(EquityDailyBar.symbol == symbol, EquityDailyBar.bar_date >= since).order_by(EquityDailyBar.bar_date).all()
    return [_candle(b) for b in rows]


def find_movers(db: Session, today: date) -> tuple[date, list[tuple[str, float]]]:
    """(the trading day scanned, [(symbol, day change %)] biggest first). Raises when the day's bars are not all in yet."""
    recent = db.query(EquityScreenerSnapshot.symbol, EquityScreenerSnapshot.index_memberships).filter(EquityScreenerSnapshot.snapshot_date >= today - timedelta(days=10))
    members = sorted({s for s, idx in recent if UNIVERSE in (idx or "").split(",")})
    if not members:
        raise RuntimeError("no Nifty 500 stocks in the screener snapshot yet")
    bars: dict[str, list] = {}
    q = db.query(EquityDailyBar.symbol, EquityDailyBar.bar_date, EquityDailyBar.close).filter(EquityDailyBar.symbol.in_(members), EquityDailyBar.bar_date >= today - timedelta(days=15))
    for symbol, day, close in q.order_by(EquityDailyBar.symbol, EquityDailyBar.bar_date):
        bars.setdefault(symbol, []).append((day, close))
    if not bars:
        raise RuntimeError("no recent daily bars are stored")
    day = max(series[-1][0] for series in bars.values())
    covered = {s: series for s, series in bars.items() if series[-1][0] == day}
    if day != today:
        raise RuntimeError(f"no bar for today ({today}) is stored, the latest is {day}: did the screener run?")
    if len(covered) < MIN_COVERED * len(members):
        raise RuntimeError(f"only {len(covered)} of {len(members)} stocks have the bar for {day}: the screener has not finished")
    movers = []
    for symbol, series in covered.items():
        if len(series) >= 2 and series[-2][1]:
            change = (series[-1][1] / series[-2][1] - 1) * 100
            if change >= MOVE_PCT:
                movers.append((symbol, round(change, 2)))
    return day, sorted(movers, key=lambda m: -m[1])


def _score(db: Session, symbol: str, day: date) -> StockFundamentals | None:
    """The stock's score from the last REUSE_DAYS under the same scale, else a new one. None when Yahoo could not be read."""
    last = db.query(StockFundamentals).filter(StockFundamentals.symbol == symbol).order_by(StockFundamentals.scored_on.desc(), StockFundamentals.id.desc()).first()
    if last is not None and last.scale_version == fundamentals.SCALE_VERSION and (day - last.scored_on).days <= REUSE_DAYS:
        return last
    try:
        figures = yahoo_fundamentals.fetch(symbol)
    except Exception:
        logger.exception("mover scan: could not read fundamentals for %s", symbol)
        return None
    result = fundamentals.score(figures)
    # Kept beside the score for reading; the score itself uses only the Yahoo figures under this scale.
    try:
        figures["dhan"] = dhan.fetch_company_info(symbol)
    except Exception:
        logger.warning("mover scan: no Dhan company info for %s", symbol, exc_info=True)
    row = StockFundamentals(
        symbol=symbol, scored_on=day, scale_version=fundamentals.SCALE_VERSION, total=result["total"], coverage=result["coverage"],
        parts=result["parts"], inputs=figures, source="yahoo", reason=result["reason"],
    )
    db.add(row)
    db.flush()
    return row


def _event(db: Session, plan: StockPlan, event: str, detail: str) -> None:
    db.add(StockPlanEvent(plan_id=plan.id, event=event, detail=detail))


def scan_one(db: Session, provider, symbol: str, change: float, day: date, now: datetime) -> str:
    """One mover: "kept" (already analysed today, or a live plan stays as it is), "armed" or "not_armed". Commits."""
    if db.query(StockPlan.id).filter(StockPlan.symbol == symbol, StockPlan.analysed_on == day).first():
        return "kept"
    score = _score(db, symbol, day)
    if db.query(StockPlan.id).filter(StockPlan.symbol == symbol, StockPlan.status.in_(price_plan.LIVE)).first():
        db.commit()
        return "kept"
    since = day - timedelta(days=HISTORY_DAYS)
    history = [c for c in provider.get_candle_history(symbol, "daily", since, day) if c.timestamp[:10] <= day.isoformat()]
    # Dhan's history lags the day just ended, which the screener has already stored.
    last = history[-1].timestamp[:10] if history else ""
    history += [c for c in _stored(db, symbol, since) if c.timestamp[:10] > last]
    plan, zones = price_plan.build_plan(history)
    row = StockPlan(
        symbol=symbol, analysed_on=day, fundamentals_id=score.id if score else None, day_change_pct=change, close=plan.close, atr=plan.atr,
        entry_lo=plan.entry_lo, entry_hi=plan.entry_hi, entry=plan.entry, stop=plan.stop, initial_stop=plan.stop, target1=plan.target1,
        target2=plan.target2, reward_risk=plan.reward_risk, status="waiting" if plan.armed else "not_armed", status_reason=plan.reason,
        expires_on=day + timedelta(days=price_plan.PLAN_DAYS), last_bar_at=now,
        zones=[{"lo": z.lo, "hi": z.hi, "touches": z.touches} for z in zones],
    )
    db.add(row)
    db.flush()
    _event(db, row, "analysed", plan.reason or f"waiting for {plan.entry:g}, stop {plan.stop:g}, first target {plan.target1:g}")
    db.commit()
    return row.status if row.status == "not_armed" else "armed"


def _adjusted(db: Session, plan: StockPlan) -> bool:
    """True when the stored daily bars show the stock's prices changed scale since the plan was made."""
    bars = _stored(db, plan.symbol, plan.analysed_on)
    if bars and bars[0].timestamp[:10] == plan.analysed_on.isoformat():
        if abs(bars[0].close / plan.close - 1) > price_plan.RESTATED:
            return True
        bars = bars[1:]
    closes = [plan.close] + [b.close for b in bars]
    return any(price_plan.is_break(a, b) for a, b in zip(closes, closes[1:]))


def evening(db: Session, day: date) -> list[str]:
    """Trails stops and drops stale waiting plans using the day's bar. Returns the alert lines; commits."""
    lines = []
    for plan in db.query(StockPlan).filter(StockPlan.status.in_(price_plan.LIVE), StockPlan.analysed_on < day).all():
        if _adjusted(db, plan):
            happened = price_plan.void(plan, datetime.combine(day, datetime.min.time(), _tz()))
            _event(db, plan, *happened)
            lines.append(f"{plan.symbol}: {happened[1]}")
            continue
        history = price_plan.since_last_break(_stored(db, plan.symbol, day - timedelta(days=60)))
        if not history or history[-1].timestamp[:10] != day.isoformat():
            continue
        atr = _atr([c.high for c in history], [c.low for c in history], [c.close for c in history], 14) if len(history) > 15 else 0.0
        happened = price_plan.end_of_day(plan, day, history[-1].close, atr)
        if happened:
            _event(db, plan, *happened)
            lines.append(f"{plan.symbol}: {happened[1]}")
    db.commit()
    return lines


def _when(bar: Candle) -> datetime:
    at = datetime.fromisoformat(bar.timestamp)
    return at if at.tzinfo else at.replace(tzinfo=_tz())


def watch(db: Session, provider, now: datetime, send=send_telegram) -> dict:
    """Every live plan against the 15-minute candles completed since it was last looked at."""
    tally = {"checked": 0, "events": 0, "failed": 0}
    ids = [r[0] for r in db.query(StockPlan.id).filter(StockPlan.status.in_(price_plan.LIVE)).order_by(StockPlan.analysed_on, StockPlan.id)]
    for plan_id in ids:
        plan = db.get(StockPlan, plan_id)
        symbol = plan.symbol
        try:
            seen = plan.last_bar_at
            start = max(seen.astimezone(_tz()).date(), now.date() - timedelta(days=60))
            bars = provider.get_candle_history(symbol, WATCH_INTERVAL, start, now.date())
            lines = []
            adjusted = _adjusted(db, plan)
            before = [c for c in _stored(db, symbol, plan.analysed_on) if c.timestamp[:10] < start.isoformat()]
            price = before[-1].close if before else plan.close
            for bar in bars:
                at = _when(bar)
                broke, price = price_plan.is_break(price, bar.open), bar.close
                if at <= seen or plan.status not in price_plan.LIVE:
                    continue
                plan.last_bar_at = at
                if adjusted or broke:
                    happened = price_plan.void(plan, at)
                    _event(db, plan, *happened)
                    lines.append(f"{symbol}: {happened[1]}")
                    continue
                if plan.status == "waiting" and bar.low <= plan.entry:
                    held = db.query(StockPlan.id).filter(StockPlan.status.in_(("open", "trailing"))).count()
                    if held >= price_plan.MAX_OPEN:
                        continue  # no room for another paper trade: the plan keeps waiting
                happened = price_plan.step(plan, bar, at)
                if happened:
                    _event(db, plan, *happened)
                    lines.append(f"{symbol}: {happened[1]}")
            db.commit()
            tally["checked"] += 1
            tally["events"] += len(lines)
            if lines:
                send("Price watch (paper)\n" + "\n".join(lines))
        except Exception:
            tally["failed"] += 1
            logger.exception("price watch failed for %s", symbol)
            db.rollback()
    return tally


def scan_message(day: date, found: int, armed: list[str], changes: list[str], failed: int) -> str:
    text = [f"Mover scan {day:%d %b}: {found} Nifty 500 stocks up {MOVE_PCT:g}% or more, {len(armed)} new plan(s) armed."]
    text += armed + changes
    if failed:
        text.append(f"{failed} stock(s) could not be analysed.")
    return "\n".join(text)
