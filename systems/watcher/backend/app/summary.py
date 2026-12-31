"""One Telegram message per market per day, after its square-off, on the watch jobs' paper trades (both the zone watch and the EMA
crossover). Trades are not announced one by one. Nothing is sent for a day with no order placed or refused."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app import db, ema_rules
from app.config import settings

IST = ZoneInfo("Asia/Kolkata")
AFTER = timedelta(minutes=5)  # time for the square-off to settle
GIVE_UP = timedelta(minutes=30)  # send even if a trade is still open
ORDERS = ("placing", "open", "closed", "rejected", "failed")  # skipped and not-placed signals are left to the journal
LIVE = ("placing", "open")


def _rows(session, profile: ema_rules.Profile, day):
    ema = session.query(db.EmaTrade).filter(
        db.EmaTrade.user_id == settings.watch_user_id, db.EmaTrade.symbol.in_(profile.symbols), db.EmaTrade.day == day,
        db.EmaTrade.status.in_(ORDERS)).order_by(db.EmaTrade.bar_at).all()
    zones = session.query(db.JournalSetup).filter(
        db.JournalSetup.user_id == settings.watch_user_id, db.JournalSetup.exchange == profile.exchange,
        db.JournalSetup.day == day, db.JournalSetup.status.in_(ORDERS)).order_by(db.JournalSetup.bar_at).all()
    return [("EMA", r) for r in ema] + [("zone", r) for r in zones]


def message(exchange: str, day, rows: list) -> str:
    closed = [r for _, r in rows if r.status == "closed"]
    total = sum(r.pnl or 0 for r in closed)
    lines = [f"{exchange} paper session {day:%d %b}: {len(closed)} closed trade{'' if len(closed) == 1 else 's'}, P&L {total:+.0f}."]
    for watch, r in rows:
        what = f"{watch} {r.symbol} {r.direction}"
        if r.status == "closed":
            pnl = "P&L unknown" if r.pnl is None else f"{r.pnl:+.0f}"
            lines.append(f"{what}: {pnl} ({r.exit_reason or 'closed'})")
        elif r.status in LIVE:
            lines.append(f"{what}: still open")
        else:
            lines.append(f"{what}: not placed, {r.status_reason}")
    return "\n".join(lines)


def send_due(session, now: datetime, notify) -> None:
    local = now.astimezone(IST)
    day = local.date()
    cfg = session.get(db.WatcherSettings, 1)
    for profile, field in ((ema_rules.NSE, "nse_summary_day"), (ema_rules.MCX, "mcx_summary_day")):
        over = datetime.combine(day, profile.square_off, IST)
        if local < over + AFTER or getattr(cfg, field) == day:
            continue
        rows = _rows(session, profile, day)
        if local < over + GIVE_UP and any(r.status in LIVE for _, r in rows):
            continue
        setattr(cfg, field, day)  # marked first: a lost message is better than one on every poll
        session.commit()
        if rows:
            notify(message(profile.exchange, day, rows))
