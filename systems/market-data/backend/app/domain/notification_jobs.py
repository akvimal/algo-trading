"""The triggers behind the notification categories (app/domain/notifications.py): what the scheduler calls when the pre-market report
is saved, when the end-of-day OI scan finishes, and on the operator-alerts and retry timers. Each opens its own session, never
raises into the job that called it (a notification problem must not fail a snapshot), and returns what it did."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.adapters.db.models import JobRun, NotificationLog, OiEodSnapshot, OiStrikeSnapshot
from app.adapters.db.session import SessionLocal
from app.config import settings
from app.domain import notifications as n
from app.domain import oi_index_shift, oi_shifts

logger = logging.getLogger(__name__)

JOB_FAILURES_LOOKBACK = timedelta(hours=24)
JOB_FAILURES_PER_PASS = 5  # distinct jobs per pass (several runs of one job are one problem)
_RUNS_SCANNED = 100


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def _safely(name: str, fn, *args) -> n.Tally:
    db = SessionLocal()
    try:
        return fn(db, *args)
    except Exception:
        logger.exception("notifications: %s failed", name)
        db.rollback()
        return n.Tally()
    finally:
        db.close()


# ---- pre-market -----------------------------------------------------------------------------------------------------------------


def premarket_card_for(report: dict, day: date) -> tuple[Optional[bytes], Optional[str]]:
    """The morning picture and its short caption, or (None, None) when it cannot be drawn (the text goes out instead)."""
    try:
        from app.domain.premarket_card import render_premarket_card

        return render_premarket_card(report, day), n.premarket_caption(report, day)
    except Exception:
        logger.exception("pre-market: the card could not be drawn; sending the text")
        return None, None


def premarket_to_subscribers(db: Session, report: dict, day: date) -> n.Tally:
    text = n.premarket_message(report, day)
    image, caption = premarket_card_for(report, day)  # one picture for everyone: the report is the same for all
    return n.broadcast(db, "premarket", f"premarket:{day.isoformat()}", lambda params: text, image=image, caption=caption)


def send_premarket(report: dict, day: Optional[date] = None) -> n.Tally:
    """Called once the morning report has been built and saved. Once per day per subscriber, whatever happens later."""
    return _safely("pre-market push", premarket_to_subscribers, report, day or datetime.now(_tz()).date())


# ---- post-session summaries -----------------------------------------------------------------------------------------------------


def session_card_for(segment: str, day: date, market: dict, trader: Optional[dict], bias: Optional[str], zones: Optional[list] = None) -> tuple[Optional[bytes], Optional[str]]:
    """The summary's picture and its short caption, or (None, None) when the picture cannot be drawn (the text message goes out instead)."""
    try:
        from app.domain.session_card import render_session_card

        png = render_session_card(segment, day, market, trader, n.session_bias_held(segment, market, bias), trader_known=trader is not None, zones=zones)
        return png, n.session_caption(segment, day, market, trader, bias)
    except Exception:
        logger.exception("session summary: the card could not be drawn; sending the text")
        return None, None


def zone_recap_for(db: Session, user_id, segment: str, day: date) -> list:
    """What became of the person's zones on this exchange that day. A problem here must never stop their summary going out."""
    try:
        from app.domain.zone_watch import zone_recap

        return zone_recap(db, user_id, segment, day)
    except Exception:
        logger.exception("session summary: the zone recap could not be built for %s", user_id)
        return []


def session_to_subscribers(db: Session, segment: str, day: Optional[date] = None) -> n.Tally:
    """The market half is read once; each subscriber then gets it with their own trades for that day (asked of execution one person at a
    time). Skipped quietly when the market has no session for `day` (a holiday)."""
    from app.adapters import execution_client
    from app.domain.premarket_report import get_report
    from app.providers import session_market

    category = {"NSE": "session_nse", "MCX": "session_mcx"}.get(segment, "session_crypto")
    if segment in ("NSE", "MCX"):
        market = session_market.fetch_nse(day) if segment == "NSE" else session_market.fetch_mcx(day)
        if market is None:
            logger.info("session summary: no %s session on %s (a holiday): nothing sent", segment, day)
            return n.Tally()
        session_day = market["day"]
    else:
        market = session_market.fetch_crypto(day)
        session_day = market["day"]
    bias = None
    if segment == "NSE":
        report = get_report(db, session_day)
        if report is not None:
            bias = ((report.ai or {}).get("bias")) or (report.rules or {}).get("bias")

    tally = n.Tally()
    for sub in n.subscribers(db, category):
        trader = execution_client.trader_day(sub.user_id, segment, session_day)
        zones = zone_recap_for(db, sub.user_id, segment, session_day)
        text = n.session_message(segment, session_day, market, trader, bias, trader_known=trader is not None, zones=zones)
        image, caption = session_card_for(segment, session_day, market, trader, bias, zones)
        outcome = n.deliver(db, sub.user_id, sub.chat_id, category, f"session:{segment}:{session_day.isoformat()}", text, image=image, caption=caption)
        setattr(tally, outcome, getattr(tally, outcome) + 1)
    return tally


def send_session_summary(segment: str, day: Optional[date] = None) -> n.Tally:
    """Called by the schedule after the NSE close and late in the evening for crypto. Once per person per day."""
    return _safely(f"{segment} post-session summary", session_to_subscribers, segment, day)


# ---- strong OI buildup ----------------------------------------------------------------------------------------------------------


def latest_oi_rows(db: Session) -> tuple[list[dict], Optional[date]]:
    """Every F&O stock's most recent end-of-day snapshot, as plain dicts, with the date they are for."""
    latest = db.query(OiEodSnapshot.snapshot_date).order_by(OiEodSnapshot.snapshot_date.desc()).limit(1).scalar()
    if latest is None:
        return [], None
    rows = db.query(OiEodSnapshot).filter(OiEodSnapshot.snapshot_date == latest).all()
    return [
        {
            "symbol": r.symbol, "total_call_oi": r.total_call_oi, "total_put_oi": r.total_put_oi, "call_oi_change_pct": r.call_oi_change_pct,
            "put_oi_change_pct": r.put_oi_change_pct, "price_change_pct": r.price_change_pct, "call_buildup": r.call_buildup, "put_buildup": r.put_buildup,
            "pcr": r.pcr, "call_activity": r.call_activity, "put_activity": r.put_activity,
        }
        for r in rows
    ], latest


def oi_card_for(rows: list[dict], snapshot_date: date, top_n: int) -> tuple[Optional[bytes], Optional[str]]:
    """The digest's picture and short caption, or (None, None) when it cannot be drawn (the text goes out instead)."""
    try:
        from app.domain.oi_card import render_oi_card

        return render_oi_card(rows, snapshot_date, top_n), n.oi_caption(rows, snapshot_date, top_n)
    except Exception:
        logger.exception("OI digest: the card could not be drawn; sending the text")
        return None, None


def oi_digest_to_subscribers(db: Session, today: Optional[date] = None) -> n.Tally:
    """Only a scan for TODAY is announced. The "latest snapshot" can be days old (a scan that wrote nothing new leaves yesterday's or last
    week's rows as the latest), and telling someone last week's OI buildup as if it were the day's news is worse than saying nothing."""
    rows, snapshot_date = latest_oi_rows(db)
    if snapshot_date is None or snapshot_date != (today or datetime.now(_tz()).date()):
        if snapshot_date is not None:
            logger.info("notifications: the latest OI snapshot is %s, not today - no digest sent", snapshot_date)
        return n.Tally()
    cards: dict[int, tuple[Optional[bytes], Optional[str]]] = {}  # one picture per distinct top-N, not one per person

    def card(params: dict):
        top_n = params.get("top_n", 5)
        if top_n not in cards:
            cards[top_n] = oi_card_for(rows, snapshot_date, top_n)
        return cards[top_n]

    def build(params: dict) -> Optional[str]:
        if params.get("mode", "shifts") not in ("digest", "both"):
            return None  # this person asked for the major shifts only
        return n.oi_digest_message(rows, snapshot_date, params.get("top_n", 5))

    return n.broadcast(db, "oi_buildup", f"oi:{snapshot_date.isoformat()}", build, card=card)


HISTORY_DAYS = 45


def oi_history_by_symbol(db: Session, before: date) -> dict[str, list[dict]]:
    """Each stock's earlier snapshots (up to HISTORY_DAYS back), for the shifts' own-history checks."""
    out: dict[str, list[dict]] = {}
    for h in db.query(OiEodSnapshot).filter(OiEodSnapshot.snapshot_date < before, OiEodSnapshot.snapshot_date >= before - timedelta(days=HISTORY_DAYS)):
        out.setdefault(h.symbol, []).append({
            "snapshot_date": h.snapshot_date, "pcr": h.pcr, "call_oi_change_pct": h.call_oi_change_pct, "put_oi_change_pct": h.put_oi_change_pct,
            "call_activity": h.call_activity, "put_activity": h.put_activity, "call_buildup": h.call_buildup, "put_buildup": h.put_buildup,
        })
    return out


def latest_shifts(db: Session) -> tuple[list[dict], Optional[date]]:
    """The major shifts in the latest scan (any age: the caller decides whether that is fresh enough) and the date it is for."""
    rows, snapshot_date = latest_oi_rows(db)
    if snapshot_date is None:
        return [], None
    return oi_shifts.pick_major_shifts(rows, oi_history_by_symbol(db, snapshot_date), snapshot_date, oi_shifts.DEFAULT_LIMIT), snapshot_date


def oi_shifts_to_subscribers(db: Session, today: Optional[date] = None) -> n.Tally:
    """The major-shifts message, for everyone whose OI alerts are set to shifts or both. Only a scan for TODAY, and nothing at all on a quiet day."""
    shifts, snapshot_date = latest_shifts(db)
    if snapshot_date is None or snapshot_date != (today or datetime.now(_tz()).date()):
        return n.Tally()
    text = n.oi_shifts_message(shifts, snapshot_date)
    return n.broadcast(db, "oi_buildup", f"oi-shifts:{snapshot_date.isoformat()}", lambda params: text if params.get("mode", "shifts") in ("shifts", "both") else None)


def send_oi_digest() -> n.Tally:
    """Called when the end-of-day OI scan has finished, so the messages reflect the whole day's data, not a half-written scan. Sends the full digest to
    those who asked for it and the major shifts to those who asked for those (the default); each is its own message and fails on its own."""
    digest = _safely("OI digest", oi_digest_to_subscribers)
    shifts = _safely("OI major shifts", oi_shifts_to_subscribers)
    return n.Tally(sent=digest.sent + shifts.sent, failed=digest.failed + shifts.failed, skipped=digest.skipped + shifts.skipped)


# ---- the intraday index shift ---------------------------------------------------------------------------------------------------


def _snapshots(db: Session, symbol: str, now: datetime) -> list[dict]:
    """The last ~100 minutes of strike snapshots for one index, oldest first, each {"at", "spot", "rows"}; only the expiry the latest one is for."""
    since = now - timedelta(minutes=100)
    rows = db.query(OiStrikeSnapshot).filter(OiStrikeSnapshot.symbol == symbol, OiStrikeSnapshot.recorded_at >= since).order_by(OiStrikeSnapshot.recorded_at.asc()).all()
    if not rows:
        return []
    expiry = rows[-1].expiry
    by_time: dict[datetime, list] = {}
    for r in rows:
        if r.expiry == expiry:
            by_time.setdefault(r.recorded_at, []).append(r)
    return [
        {"at": at, "spot": group[0].spot_price, "rows": [{"strike": r.strike, "ce_oi": r.ce_oi, "pe_oi": r.pe_oi, "ce_ltp": r.ce_ltp, "pe_ltp": r.pe_ltp} for r in group]}
        for at, group in sorted(by_time.items())
    ]


def detect_index_shift(db: Session, symbol: str, now: datetime) -> Optional[dict]:
    """The shift now under way in one index, or None. Reads the strike snapshots only; sends nothing."""
    snaps = _snapshots(db, symbol, now)
    picked = oi_index_shift.pick_snapshots([s["at"] for s in snaps], now)
    if picked is None:
        return None
    before, then, last = picked
    return oi_index_shift.detect(snaps[before] if before is not None else None, snaps[then], snaps[last])


def _recently_alerted(db: Session, symbol: str, now: datetime) -> bool:
    cutoff = now - timedelta(minutes=oi_index_shift.COOLDOWN_MINUTES)
    return db.query(NotificationLog).filter(
        NotificationLog.category == "oi_index_shift", NotificationLog.dedupe_key.like(f"{symbol}:%"), NotificationLog.created_at >= cutoff, ~NotificationLog.dedupe_key.like("%manual%"),
    ).first() is not None


def check_oi_index_shift(db: Session, now: Optional[datetime] = None) -> dict:
    """The scheduler's pass: for NIFTY and BANKNIFTY, detect a shift and tell the subscribers, at most one alert per index per cooldown.
    Returns {"checked", "detected", "sent"} for the job's own record."""
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(_tz())
    out = {"checked": 0, "detected": 0, "sent": 0}
    if not oi_index_shift.active_now(local):
        return out
    for symbol in oi_index_shift_symbols():
        out["checked"] += 1
        w = detect_index_shift(db, symbol, now)
        if w is None or _recently_alerted(db, symbol, now):
            continue
        out["detected"] += 1
        text = n.oi_index_message(symbol, w, local)
        tally = n.broadcast(db, "oi_index_shift", f"{symbol}:{local:%Y%m%d%H%M}", lambda params: text, now)
        out["sent"] += tally.sent
    return out


def oi_index_shift_symbols() -> list[str]:
    from app.domain.oi_strikes import RECORDED_UNDERLYINGS

    return list(RECORDED_UNDERLYINGS["NSE"])  # the alert is about the indices; MCX is recorded but not alerted


def send_oi_index_check() -> dict:
    db = SessionLocal()
    try:
        return check_oi_index_shift(db)
    except Exception:
        logger.exception("notifications: the OI index shift check failed")
        db.rollback()
        return {"checked": 0, "detected": 0, "sent": 0}
    finally:
        db.close()


# ---- operator alerts ------------------------------------------------------------------------------------------------------------


def _latest_success_by_job(db: Session, job_ids: list[str]) -> dict[str, datetime]:
    """When each job last ran to a good end (succeeded, or partly done), so a failure it has since recovered from is not reported."""
    if not job_ids:
        return {}
    latest: dict[str, datetime] = {}
    for r in db.query(JobRun).filter(JobRun.job_id.in_(job_ids), JobRun.status.in_(("succeeded", "partial"))).order_by(JobRun.started_at.desc()).all():
        latest.setdefault(r.job_id, r.started_at)
    return latest


def ops_messages(db: Session, now: datetime, token_expires_at: Optional[datetime]) -> list[tuple[str, str]]:
    """(dedupe key, text) for each CURRENT operator problem: the Dhan token, and any job that failed recently and has not run to a good
    end since (a job that failed and then recovered is history, not a problem to raise or to list as one)."""
    out: list[tuple[str, str]] = []
    if token_expires_at is not None:
        t = n.token_message(token_expires_at, now, _tz())
        if t:
            out.append(t)
    runs = (
        db.query(JobRun)
        .filter(JobRun.status == "failed", JobRun.started_at >= now - JOB_FAILURES_LOOKBACK)
        .order_by(JobRun.started_at.desc())
        .limit(_RUNS_SCANNED)
        .all()
    )
    # A job that fails every few minutes (the Dhan token renewal does, once the token has expired) is ONE problem, told once a day:
    # group the failed runs by job and IST day, newest first, and send each group once with its count and latest reason.
    groups: dict[tuple[str, date], list[JobRun]] = {}
    for r in runs:
        groups.setdefault((r.job_id, r.started_at.astimezone(_tz()).date()), []).append(r)
    recovered = _latest_success_by_job(db, sorted({job_id for job_id, _ in groups}))
    today = now.astimezone(_tz()).date()
    still_failing = [(k, g) for k, g in groups.items() if not (k[0] in recovered and recovered[k[0]] > g[0].started_at)]
    for (job_id, day), group in still_failing[:JOB_FAILURES_PER_PASS]:
        latest = group[0]
        out.append((f"job-failed:{job_id}:{day.isoformat()}", n.job_failed_message(latest.label, latest.message, latest.started_at, _tz(), len(group), today)))
    return out


def ops_status_text(db: Session, now: datetime) -> str:
    """A one-off status line for "send me the latest now": the token's state and any job that is still failing, good or bad."""
    try:
        expiry = _token_expiry()
    except Exception:
        expiry = None
    problems = [text for _, text in ops_messages(db, now, expiry)]
    if problems:
        return "Operator check:\n" + "\n".join(problems)
    until = f" (valid until {expiry.astimezone(_tz()).strftime('%d %b %H:%M')} IST)" if expiry else ""
    return f"✅ Operator check: the Dhan token is fine{until} and no background job is currently failing."


def _token_expiry() -> Optional[datetime]:
    from app.providers.dhan import renew_token_status

    raw = renew_token_status().get("token_expires_at")
    if not raw:
        return None
    dt = datetime.fromisoformat(raw)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def ops_to_subscribers(db: Session, now: Optional[datetime] = None, token_expires_at: Optional[datetime] = None) -> n.Tally:
    now = now or datetime.now(timezone.utc)
    total = n.Tally()
    for key, text in ops_messages(db, now, token_expires_at):
        t = n.broadcast(db, "ops", key, lambda params, text=text: text, now)
        total.sent, total.failed, total.skipped = total.sent + t.sent, total.failed + t.failed, total.skipped + t.skipped
    return total


def check_ops() -> n.Tally:
    """Called every few minutes. A problem is sent once (its key is the token's expiry time, or the failed run's id)."""
    try:
        expiry = _token_expiry()
    except Exception:
        logger.warning("notifications: could not read the Dhan token expiry", exc_info=True)
        expiry = None
    return _safely("operator alerts", ops_to_subscribers, None, expiry)


# ---- retries --------------------------------------------------------------------------------------------------------------------


def retry_failed() -> n.Tally:
    return _safely("retry", n.retry_pending)
