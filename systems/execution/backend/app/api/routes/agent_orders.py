"""Paper option orders for the watch jobs (systems/watcher): open, move stop and target, close, list.

Authorised only by WATCH_ORDER_SECRET, which opens nothing else. Refuses anything that came through a reverse proxy: the job
calls this service directly on the private network. Orders belong to WATCH_USER_ID, a separate paper-only account, and every
one carries source='agent'; these routes never read, change or close anything else. Options have no live-broker path at all
(tests/test_agent_orders.py keeps it that way).

ATM, naked, nearest expiry, as many lots as keep the estimated loss at the stop within RISK_PCT of the account (see _lots): long buys a call, short buys a put. The stop and target are on the underlying's price and
are written in the same commit as the trade; the exit monitor and the square-off job then treat it like any other group.

Two books, kept apart by `source`: "zones" (the zone watch, which sets a target) and "ema" (the EMA crossover, stop only). A call
sees only its own book, so neither blocks or closes the other's trade."""

import hmac
import logging
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.adapters.db import models as db_models
from app.adapters.db.session import get_db
from app.adapters.quotes.client import (
    get_expiry_list,
    get_ltp_batch,
    get_lot_size,
    get_option_chain,
    resolve_symbol_by_security_id,
    resolve_underlying,
)
from app.config import settings
from app.domain import stop_rules
from app.domain.option_position_manager import (
    open_manual_option_group,
    square_off_option_group,
    update_group_spot_stop_loss,
    update_group_spot_target,
)
from app.domain.position_manager import load_settings

logger = logging.getLogger(__name__)

SOURCES = {"zones": "agent", "ema": "agent-ema"}
Book = Literal["zones", "ema"]
MCX_SYMBOLS = ("GOLDM", "CRUDEOILM")
RISK_PCT = 2.0  # of the account's current balance
ATM_DELTA = 0.5  # when the chain has none


def _lots(stop: float):
    """The `size_lots` for one order. The loss at the stop is estimated as the underlying's distance to it times the option's
    delta, never more than the premium. It is an estimate: a gap, time decay or a fall in volatility can lose more. The premium
    paid is also held within the account's capital per trade."""

    def size(chain, leg, premium, spot, lot_size, account):
        if spot is None:
            return "no quote for the underlying - can't estimate the loss at the stop"
        quote = next(
            (q for s in chain["strikes"] for q in (s.get("ce"), s.get("pe")) if q and q.get("security_id") == leg["security_id"]), {}
        )
        delta = abs((quote.get("greeks") or {}).get("delta") or 0.0)
        delta = delta if 0 < delta <= 1 else ATM_DELTA
        loss = min(premium, abs(spot - stop) * delta) * lot_size
        balance = float(account.current_balance)
        budget = balance * RISK_PCT / 100
        if loss > budget:
            return f"one lot would lose about {loss:.0f} at the stop, over {RISK_PCT:g}% of the account ({budget:.0f})"
        affordable = int(min(balance, float(account.capital_per_trade)) // (premium * lot_size))
        # At least one, so that "can't afford a lot" is refused by the order's own capital check, with its own reason.
        return max(1, min(int(budget // loss), affordable))

    return size


def require_watch_secret(request: Request, x_watch_order_secret: Optional[str] = Header(default=None)) -> uuid.UUID:
    """The account the agent's orders belong to, for a caller holding WATCH_ORDER_SECRET directly (not through a proxy)."""
    if request.headers.get("x-forwarded-for") or request.headers.get("forwarded"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    secret = settings.watch_order_secret
    given = x_watch_order_secret or ""
    if len(secret) < 16 or not hmac.compare_digest(given.encode(), secret.encode()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid watch order secret")
    try:
        return uuid.UUID(settings.watch_user_id.strip())
    except ValueError:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="WATCH_USER_ID is not set")


router = APIRouter(prefix="/agent/orders")


class AgentOrder(BaseModel):
    client_ref: str = Field(min_length=8, max_length=200)
    symbol: Literal["NIFTY", "BANKNIFTY", "GOLDM", "CRUDEOILM"]
    direction: Literal["long", "short"]
    stop: float = Field(gt=0)
    target: Optional[float] = Field(default=None, gt=0)
    book: Book = "zones"


class AgentLevels(BaseModel):
    stop: Optional[float] = Field(default=None, gt=0)
    target: Optional[float] = Field(default=None, gt=0)


def _num(v) -> Optional[float]:
    return None if v is None else float(v)


def _out(db: Session, g) -> dict:
    # Naked: the group has exactly one leg, whose prices are the option's premiums.
    leg = db.query(db_models.Position).filter(db_models.Position.option_group_id == g.id).first()
    return {
        "entry_premium": _num(leg.entry_price) if leg else None,
        "exit_premium": _num(leg.exit_price) if leg else None,
        "order_id": str(g.id),
        "client_ref": g.client_ref,
        "symbol": g.underlying_symbol,
        "quantity": _num(g.quantity),
        "direction": "long" if g.action == "BUY" else "short",
        "status": g.status,
        "rejection_reason": g.rejection_reason,
        "entry_spot": _num(g.entry_spot_price),
        "stop": _num(g.spot_stop_loss_price),
        "target": _num(g.spot_target_price),
        "pnl": _num(g.pnl),
        "exit_reason": g.exit_reason,
        "exit_time": g.exit_time.isoformat() if g.exit_time else None,
    }


def _mine(db: Session, user_id: uuid.UUID, book: str):
    G = db_models.OptionPositionGroup
    return db.query(G).filter(G.user_id == user_id, G.source == SOURCES[book])


def _find(db: Session, user_id: uuid.UUID, client_ref: str, book: str):
    return _mine(db, user_id, book).filter(db_models.OptionPositionGroup.client_ref == client_ref).first()


def _open_order(db: Session, user_id: uuid.UUID, client_ref: str, book: str):
    group = _find(db, user_id, client_ref, book)
    if group is None:
        raise HTTPException(status_code=404, detail="no agent order with that client_ref")
    if group.status != "OPEN":
        raise HTTPException(status_code=409, detail=f"order is {group.status}")
    return group


@router.post("", status_code=201)
def open_order(payload: AgentOrder, user_id: uuid.UUID = Depends(require_watch_secret), db: Session = Depends(get_db)):
    """A repeat of client_ref returns the first order, open, closed or rejected."""
    first = _find(db, user_id, payload.client_ref, payload.book)
    if first is not None:
        return _out(db, first)
    G = db_models.OptionPositionGroup
    if _mine(db, user_id, payload.book).filter(G.underlying_symbol == payload.symbol, G.status == "OPEN").first() is not None:
        raise HTTPException(status_code=409, detail=f"an agent trade is already open on {payload.symbol}")
    long = payload.direction == "long"
    if payload.target is None and payload.book == "zones":
        raise HTTPException(status_code=422, detail="a target is required")
    if payload.target is not None and not (payload.stop < payload.target if long else payload.stop > payload.target):
        raise HTTPException(status_code=422, detail="stop and target are the wrong way round")
    segment = "MCX" if payload.symbol in MCX_SYMBOLS else "NSE"
    group = open_manual_option_group(
        user_id, segment, payload.symbol, "BUY" if long else "SELL", "naked", "ATM", None, "combined", 1,
        load_settings(db, user_id), db, resolve_underlying, get_expiry_list, get_option_chain, get_ltp_batch,
        resolve_symbol_by_security_id, get_lot_size,
        order_type="market", auto_traded=True, source=SOURCES[payload.book], client_ref=payload.client_ref,
        spot_stop_loss_price=payload.stop, spot_target_price=payload.target, size_lots=_lots(payload.stop),
    )
    if group.status == "REJECTED":
        # The rejection row is written without these; set them so a repeat finds it.
        group.source, group.client_ref = SOURCES[payload.book], payload.client_ref
        db.commit()
    return _out(db, group)


@router.put("/{client_ref}")
def move_levels(
    client_ref: str, payload: AgentLevels, book: Book = "zones",
    user_id: uuid.UUID = Depends(require_watch_secret), db: Session = Depends(get_db),
):
    group = _open_order(db, user_id, client_ref, book)
    if payload.stop is not None:
        try:
            group = update_group_spot_stop_loss(db, user_id, group.id, payload.stop, source="system")
        except stop_rules.StopWidenRefused:
            raise HTTPException(status_code=409, detail="a stop can only be tightened")
    if payload.target is not None:
        group = update_group_spot_target(db, user_id, group.id, payload.target, source="system")
    return _out(db, group)


@router.post("/{client_ref}/close")
def close_order(
    client_ref: str, book: Book = "zones", user_id: uuid.UUID = Depends(require_watch_secret), db: Session = Depends(get_db)
):
    group = _open_order(db, user_id, client_ref, book)
    result = square_off_option_group(db, user_id, group.id, get_ltp_batch)
    if result["status"] != "closed":
        raise HTTPException(status_code=502, detail=f"could not close: {result['status']}")
    return _out(db, _find(db, user_id, client_ref, book))


@router.get("")
def list_orders(
    client_ref: Optional[str] = None,
    open_only: bool = False,
    book: Book = "zones",
    user_id: uuid.UUID = Depends(require_watch_secret),
    db: Session = Depends(get_db),
):
    G = db_models.OptionPositionGroup
    query = _mine(db, user_id, book)
    if client_ref is not None:
        query = query.filter(G.client_ref == client_ref)
    if open_only:
        query = query.filter(G.status == "OPEN")
    return [_out(db, g) for g in query.order_by(G.created_at.desc()).limit(100).all()]
