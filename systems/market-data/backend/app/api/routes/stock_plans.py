"""GET /stock-plans - the mover scan's price watch: each analysed stock's plan, fundamental score and paper trade
(app/domain/mover_scan.py writes them). Read only."""

from datetime import date, datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.adapters.db.models import StockFundamentals, StockPlan, StockPlanEvent
from app.adapters.db.session import get_db
from app.domain import price_plan

router = APIRouter()


class FundamentalsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    scored_on: date
    scale_version: str
    total: Optional[float] = None
    coverage: int
    parts: dict
    inputs: dict
    source: str
    reason: Optional[str] = None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    at: datetime
    event: str
    detail: str


class StockPlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    analysed_on: date
    day_change_pct: float
    close: float
    entry_lo: Optional[float] = None
    entry_hi: Optional[float] = None
    entry: Optional[float] = None
    stop: Optional[float] = None
    target1: Optional[float] = None
    target2: Optional[float] = None
    reward_risk: Optional[float] = None
    status: str
    status_reason: Optional[str] = None
    expires_on: date
    quantity: Optional[int] = None
    entry_price: Optional[float] = None
    half_exit_price: Optional[float] = None
    exit_price: Optional[float] = None
    exit_reason: Optional[str] = None
    pnl: Optional[float] = None
    fundamentals: Optional[FundamentalsOut] = None
    events: list[EventOut] = []


@router.get("/stock-plans", response_model=list[StockPlanOut])
def list_stock_plans(
    show: Literal["live", "closed", "all"] = Query("live", description="live: waiting or holding; closed: finished paper trades"),
    limit: int = Query(100, ge=1, le=300),
    db: Session = Depends(get_db),
):
    q = db.query(StockPlan)
    if show == "live":
        q = q.filter(StockPlan.status.in_(price_plan.LIVE))
    elif show == "closed":
        q = q.filter(StockPlan.status == "closed")
    plans = q.order_by(StockPlan.analysed_on.desc(), StockPlan.id.desc()).limit(limit).all()
    scores = {f.id: f for f in db.query(StockFundamentals).filter(StockFundamentals.id.in_([p.fundamentals_id for p in plans if p.fundamentals_id]))}
    events: dict[int, list] = {}
    for e in db.query(StockPlanEvent).filter(StockPlanEvent.plan_id.in_([p.id for p in plans])).order_by(StockPlanEvent.id):
        events.setdefault(e.plan_id, []).append(EventOut.model_validate(e))
    out = []
    for p in plans:
        row = StockPlanOut.model_validate(p)
        score = scores.get(p.fundamentals_id)
        row.fundamentals = FundamentalsOut.model_validate(score) if score else None
        row.events = events.get(p.id, [])
        out.append(row)
    return out
