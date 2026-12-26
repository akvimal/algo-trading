"""Catches up execution.broker_orders with Dhan's order book, for whatever the request or job that sent an order did not see
through: a crash or timeout mid-submission ('submitting'), an order that filled after its wait ran out, and a resting
stop-loss that filled on the exchange with no postback. It never sends, changes or cancels an order.

Matching is by client_order_id, sent to Dhan as its correlationId (whether Dhan echoes it back is still unconfirmed, so
broker_order_id is matched too). user_id is required on every real broker_orders row because there is no way to ask Dhan
about an order without that person's own credentials."""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.adapters.db import models
from app.adapters.quotes.client import get_broker_order_book_internal
from app.config import settings
from app.domain import inbox
from app.domain.live_broker import OPEN_STATUSES, apply_dhan_update, filled_quantity
from app.domain.position_manager import restore_stop_after_dead_exit, settle_from_fills

logger = logging.getLogger(__name__)

# Orders are valid for the day only, so one Dhan no longer lists after this long can never fill.
_DAY_ORDER_LIFETIME = timedelta(hours=24)


def reconcile_stuck_broker_orders(db: Session) -> dict:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=settings.broker_order_submit_timeout_seconds)
    B = models.BrokerOrder
    open_orders = (
        db.query(B)
        .filter(B.user_id.isnot(None))
        .filter((B.status == "pending") | ((B.status == "submitting") & (B.requested_at < cutoff)))
        .all()
    )

    books: dict = {}
    resolved = 0
    still_stuck = 0
    for order in open_orders:
        key = (order.user_id, order.exchange)
        if key not in books:
            try:
                books[key] = get_broker_order_book_internal(order.exchange, str(order.user_id))
            except Exception:
                logger.exception("reconciliation: could not fetch Dhan order book for user %s / exchange %s", order.user_id, order.exchange)
                books[key] = None
        if books[key] is None:
            still_stuck += 1
            continue

        match = next(
            (
                row for row in books[key]
                if row.get("correlationId") == order.client_order_id
                or (order.broker_order_id and str(row.get("orderId")) == order.broker_order_id)
            ),
            None,
        )
        before = order.status
        if match is not None:
            apply_dhan_update(order, match)
            order.raw_response = match
        elif before == "submitting":
            order.status = "failed"
            order.failure_reason = "not found in Dhan's order book after submit timeout"
        elif _requested_before(order, now - _DAY_ORDER_LIFETIME):
            order.status = "cancelled"
            order.failure_reason = "day order no longer in Dhan's order book"
        if order.status == before:
            continue
        resolved += 1
        db.commit()
        if order.purpose == "stop_loss" and order.status in ("rejected", "cancelled", "failed") and match is not None:
            _warn(db, order, f"stop-lost-{order.id}", f"Stop-loss for {order.symbol} is no longer at the exchange",
                  f"Dhan reports the stop order as {order.status}. The position is watched by the app only until a new stop is set.")

    settled = _settle_filled_positions(db)
    _protect_positions_with_dead_exits(db)
    _report_orphan_entries(db, cutoff, now)
    if resolved or still_stuck or settled:
        logger.info("broker-order reconciliation: resolved=%s still_stuck=%s settled=%s", resolved, still_stuck, settled)
    return {"resolved": resolved, "still_stuck": still_stuck, "settled": settled}


def _settle_filled_positions(db: Session) -> int:
    """Live positions still OPEN here although their closing orders have traded."""
    B, P = models.BrokerOrder, models.Position
    rows = (
        db.query(P)
        .join(B, B.position_id == P.id)
        .filter(P.status == "OPEN", B.purpose.in_(("exit", "stop_loss")), (B.status == "traded") | (B.filled_quantity > 0))
        .all()
    )
    settled = 0
    for pos in {p.id: p for p in rows}.values():
        problem = settle_from_fills(db, pos, "square_off")
        if problem is None:
            settled += 1
        else:
            logger.warning("reconciliation: position %s stays open: %s", pos.id, problem)
    return settled


def _protect_positions_with_dead_exits(db: Session) -> None:
    """Looks at the positions, not at what changed in this pass: a postback or a later close can also be what ended the exit."""
    B, P = models.BrokerOrder, models.Position
    rows = (
        db.query(P)
        .join(B, B.position_id == P.id)
        .filter(P.status == "OPEN", P.stop_loss_price.isnot(None), B.purpose == "exit", B.status.in_(("rejected", "cancelled", "failed")))
        .all()
    )
    for pos in {p.id: p for p in rows}.values():
        restore_stop_after_dead_exit(db, pos)


def _report_orphan_entries(db: Session, cutoff: datetime, now: datetime) -> None:
    """A real entry that traded, or may still trade, with no position here: only a person can put that right, so say so."""
    B = models.BrokerOrder
    rows = (
        db.query(B)
        .filter(B.user_id.isnot(None), B.purpose == "entry", B.position_id.is_(None))
        .filter(B.requested_at < cutoff, B.requested_at > now - _DAY_ORDER_LIFETIME)
        .filter((B.status.in_(("traded", *OPEN_STATUSES))) | (B.filled_quantity > 0))
        .all()
    )
    for order in rows:
        units = filled_quantity(order)
        _warn(db, order, f"orphan-entry-{order.id}", f"Check Dhan: {order.action} {order.symbol} is not tracked here",
              f"A real order for {order.quantity} units ({units} filled, status {order.status}) has no position in the app. "
              "It will not be watched or squared off by the app. Close it in Dhan if you do not want it.")


def _warn(db: Session, order: models.BrokerOrder, key: str, title: str, body: str) -> None:
    logger.error("%s - %s (client_order_id=%s)", title, body, order.client_order_id)
    try:
        inbox.post(db, order.user_id, "live-trading", title, body, severity="alert", dedupe_key=key)
    except Exception:
        logger.exception("could not post a live-trading warning to the inbox")
        db.rollback()


def _requested_before(order: models.BrokerOrder, moment: datetime) -> bool:
    requested = order.requested_at
    if requested is None:
        return False
    if requested.tzinfo is None:
        requested = requested.replace(tzinfo=timezone.utc)
    return requested < moment
