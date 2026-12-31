"""Service-to-service routes - never called by a browser or by a user's own
bearer token, only by market-data relaying Dhan's own order-status postback
(live-broker-adapter P0, see docs/architecture.md). Protected by a shared
secret header, not a user JWT, since the caller here is a trusted service,
not a person - mirrors systems/accounts' identical app/api/routes/internal.py
pattern. Must be included in main.py WITHOUT the app-wide get_current_user
dependency (same as health.router) - market-data has no user bearer token to
forward here, only the shared secret."""

import logging
from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.adapters.db import models
from app.adapters.db.session import get_db
from app.config import settings
from app.domain import inbox
from app.domain.live_broker import FILL_WAIT_TIMEOUT_SECONDS, apply_dhan_update
from app.domain.position_manager import _order_age_seconds, settle_from_fills
from app.domain.session_summary import trader_day

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal", tags=["internal"])


def _require_internal_secret(x_internal_secret: str = Header(default="")) -> None:
    if x_internal_secret != settings.internal_service_secret:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="invalid internal service secret")


@router.post("/dhan/order-update", dependencies=[Depends(_require_internal_secret)])
def dhan_order_update(payload: dict, db: Session = Depends(get_db)):
    """Relayed as-is by market-data's POST /dhan/order-update/{secret} -
    see that route's own docstring on why market-data itself validates only
    the shared-secret path segment and holds no order state of its own.
    Matches the update to a broker_orders row by correlationId (which we
    always send as our own client_order_id, see BrokerOrder's own comment) -
    silently ignored (not a 404/500) if no such row exists, since a
    postback for an order this service didn't originate (e.g. a stale
    secret shared with a decommissioned deployment) must never crash this
    endpoint - Dhan itself doesn't retry postbacks in a way that tolerates
    a non-2xx cleanly."""
    correlation_id = payload.get("correlationId")
    broker_order_id = payload.get("orderId")
    order_status = payload.get("orderStatus")

    order = None
    if correlation_id:
        order = db.query(models.BrokerOrder).filter(models.BrokerOrder.client_order_id == correlation_id).one_or_none()
    if order is None and broker_order_id:
        order = db.query(models.BrokerOrder).filter(models.BrokerOrder.broker_order_id == broker_order_id).one_or_none()
    if order is None:
        logger.warning("Dhan order-update postback matched no broker_orders row: %s", payload)
        return {"matched": False}

    # Best-effort: Dhan's exact postback field names are not confirmed live yet, and the order book is polled as well.
    apply_dhan_update(order, payload)  # never the order's own 'price': that is its limit, not what traded
    order.raw_response = payload
    db.commit()

    # A resting stop-loss fills on Dhan's own schedule, so this is often the first we hear of it. A fresh 'exit' order is left
    # to the request or job that is still waiting on it, which knows why it was closing; a late one is settled here.
    if order.status == "traded" and order.position_id is not None and order.purpose in ("stop_loss", "exit"):
        pos = db.get(models.Position, order.position_id)
        waiter_gone = order.purpose == "stop_loss" or _order_age_seconds(order) > 2 * FILL_WAIT_TIMEOUT_SECONDS
        if pos is not None and waiter_gone:
            problem = settle_from_fills(db, pos, "square_off")
            if problem is not None:
                logger.warning("position %s not closed yet after postback for order %s: %s", order.position_id, order.id, problem)

    return {"matched": True, "broker_order_id": order.broker_order_id, "status": order.status}


@router.get("/session-summary", dependencies=[Depends(_require_internal_secret)])
def session_summary(user_id: UUID, segment: str, day: date, db: Session = Depends(get_db)):
    """One user's trading for one IST day (paper and live apart, what is still open, the discipline score): what market-data's post-session
    Telegram summary reports. Service-to-service only, so a user id is taken as given."""
    seg = segment.upper()
    if seg not in ("NSE", "MCX", "CRYPTO"):
        raise HTTPException(status_code=404, detail=f"unknown segment {segment}")
    out = trader_day(db, user_id, seg, day)
    if not inbox.reminders_on(db, user_id):
        out["unreviewed"] = 0  # reminders switched off: the summary does not nag
    return out


class InboxPost(BaseModel):
    user_id: UUID
    category: str
    title: str
    body: Optional[str] = None
    link: Optional[str] = None
    severity: str = "info"
    dedupe_key: Optional[str] = None


@router.post("/inbox", dependencies=[Depends(_require_internal_secret)])
def post_inbox(payload: InboxPost, db: Session = Depends(get_db)):
    """Another service (market-data's alerts and messages) puts a line in one person's inbox. Posting the same dedupe key twice adds it once."""
    try:
        item = inbox.post(db, payload.user_id, payload.category, payload.title, payload.body, payload.link, payload.severity, payload.dedupe_key)
    except inbox.InboxError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"created": item is not None}
