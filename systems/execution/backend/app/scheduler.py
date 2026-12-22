"""Two independent periodic jobs, self-contained in this service so
neither depends on a second service being up at a safety-critical
moment - see docs/architecture.md.

square-off used to be a single daily CronTrigger fired at
execution.settings.square_off_time. Now that square_off_time is
per-segment (execution.accounts.square_off_time, possibly NULL - e.g.
CRYPTO never squares off), a single fire time no longer covers every
position - square_off_due_positions instead checks, every
square_off_poll_seconds, whether local time has passed EACH OPEN
position's own stored square_off_time (copied from its segment's account
row once at open time - see position_manager.open_position). This also
means account/settings changes never need an explicit reschedule
anymore: both jobs run on a fixed interval and read current
settings/position data fresh each run.

The exit-monitor job (stop-loss/target/trailing) runs the same way, on
its own independent interval - see position_manager.check_exits.
"""

import logging
import time
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.adapters.db.session import SessionLocal
from app.adapters.quotes.client import get_candle_history, get_ltp_batch, get_previous_candle
from app.config import settings
from app.domain.broker_reconciliation import reconcile_stuck_broker_orders
from app.domain.equity_history import record_equity_snapshots
from app.domain.pending_orders import default_deps, process_pending_orders
from app.domain.spread_bot import default_deps as spread_bot_deps, run_spread_bot
from app.domain.option_position_manager import check_option_group_exits, record_option_group_pnl_snapshots, square_off_due_option_groups
from app.domain.position_manager import check_exits, record_position_pnl_snapshots, square_off_due_positions

logger = logging.getLogger(__name__)

_scheduler = BackgroundScheduler()
_SQUARE_OFF_JOB_ID = "square-off-due"
_EXIT_MONITOR_JOB_ID = "exit-monitor"
_PNL_SNAPSHOT_JOB_ID = "pnl-snapshots"
_BROKER_RECONCILIATION_JOB_ID = "broker-order-reconciliation"
_EQUITY_SNAPSHOT_JOB_ID = "equity-snapshot"
_SPREAD_BOT_JOB_ID = "spread-bot"
_PENDING_ORDERS_JOB_ID = "pending-orders"


def run_square_off_due() -> dict:
    with SessionLocal() as db:
        result = square_off_due_positions(db, get_ltp_batch)
        # Multi-leg option groups (Phase 4d) run on the same poll interval
        # - no separate job/setting needed, see docs/architecture.md.
        option_result = square_off_due_option_groups(db, get_ltp_batch)
    if result["closed"] or result["failed"]:
        logger.info("square-off run: %s", result)
    if option_result["closed"] or option_result["failed"]:
        logger.info("option-group square-off run: %s", option_result)
    return result


def get_ltp_batch_live(exchange: str, symbols: list[str], **kwargs) -> dict[str, float]:
    """The stop-loss / target check reads prices from market-data's live tick feed (falling back to the ordinary quote for what the feed does not
    hold yet): a stop should fire on the price now, and the rate-limited REST quote it used to wait on took anywhere from 1 to 9 seconds."""
    since = _previous_exit_check
    if since is not None:
        kwargs["range_seconds"] = min(time.monotonic() - since, 30.0)
    return get_ltp_batch(exchange, symbols, live=True, **kwargs)


# time.monotonic() at the start of the previous and the current exit check: ticks since the previous one have not been looked at.
_previous_exit_check: Optional[float] = None
_current_exit_check: Optional[float] = None


def run_check_exits() -> dict:
    global _previous_exit_check, _current_exit_check
    _previous_exit_check, _current_exit_check = _current_exit_check, time.monotonic()
    with SessionLocal() as db:
        result = check_exits(db, get_ltp_batch_live, get_previous_candle, get_candle_history)
        option_result = check_option_group_exits(db, get_ltp_batch_live, get_candle_history)
    if result["closed_stop_loss"] or result["closed_target"] or result.get("closed_exit_condition") or result["trailed"]:
        logger.info("exit-monitor run: %s", result)
    if option_result["closed_stop_loss"] or option_result["closed_target"] or option_result["trailed"]:
        logger.info("option-group exit-monitor run: %s", option_result)
    return result


def run_pnl_snapshots() -> None:
    """P&L history snapshots, against EVERY open position/group (not just the stop-loss/target/liquidation-having subset the exit monitor scopes
    its own candidate query to) - see position_manager.record_position_pnl_snapshots' own docstring. They used to ride on the exit-monitor
    tick; a job of their own means the (slower) recording can never hold up a stop-loss check."""
    with SessionLocal() as db:
        record_position_pnl_snapshots(db, get_ltp_batch)
        record_option_group_pnl_snapshots(db, get_ltp_batch)


def run_broker_reconciliation() -> dict:
    with SessionLocal() as db:
        return reconcile_stuck_broker_orders(db)


def run_equity_snapshots() -> dict:
    with SessionLocal() as db:
        result = record_equity_snapshots(db, get_ltp_batch)
    if result["failed"]:
        logger.warning("equity snapshot run: %s", result)
    return result


def run_bot() -> dict:
    with SessionLocal() as db:
        result = run_spread_bot(db, spread_bot_deps())
    if result["entered"] or result["failed"]:
        logger.info("spread bot run: %s", result)
    return result


def run_pending_orders() -> dict:
    with SessionLocal() as db:
        result = process_pending_orders(db, default_deps())
    if result["triggered"] or result["rejected"] or result["failed"] or result["expired"]:
        logger.info("pending-orders run: %s", result)
    return result


def start_scheduler() -> None:
    _scheduler.add_job(
        run_square_off_due,
        IntervalTrigger(seconds=settings.square_off_poll_seconds),
        id=_SQUARE_OFF_JOB_ID,
        replace_existing=True,
    )
    _scheduler.add_job(
        run_check_exits,
        IntervalTrigger(seconds=settings.exit_monitor_poll_seconds),
        id=_EXIT_MONITOR_JOB_ID,
        replace_existing=True,
        max_instances=1,  # a run still going when the next is due is not stacked on: it would only re-read the same prices
        coalesce=True,
    )
    _scheduler.add_job(
        run_pnl_snapshots,
        IntervalTrigger(seconds=settings.pnl_snapshot_poll_seconds),
        id=_PNL_SNAPSHOT_JOB_ID,
        replace_existing=True,
    )
    _scheduler.add_job(
        run_broker_reconciliation,
        IntervalTrigger(seconds=settings.broker_order_reconciliation_poll_seconds),
        id=_BROKER_RECONCILIATION_JOB_ID,
        replace_existing=True,
    )
    if settings.equity_snapshot_poll_seconds > 0:
        _scheduler.add_job(
            run_equity_snapshots,
            IntervalTrigger(seconds=settings.equity_snapshot_poll_seconds),
            id=_EQUITY_SNAPSHOT_JOB_ID,
            replace_existing=True,
        )
    if settings.pending_order_poll_seconds > 0:
        _scheduler.add_job(
            run_pending_orders,
            IntervalTrigger(seconds=settings.pending_order_poll_seconds),
            id=_PENDING_ORDERS_JOB_ID,
            replace_existing=True,
        )
    _scheduler.add_job(
        run_bot,
        CronTrigger(day_of_week="mon-fri", minute="*/5", timezone="Asia/Kolkata"),
        id=_SPREAD_BOT_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    if not _scheduler.running:
        _scheduler.start()
