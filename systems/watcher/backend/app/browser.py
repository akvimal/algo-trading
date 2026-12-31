"""Storage and Telegram alerts for the browser watcher (systems/web/frontend/src/watcher).

The rules run in the browser; this only keeps what it saw and sends the message, so the bot token
never reaches a page. Admin only (the router is mounted with that dependency). No order code.
"""

import io
import json
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Response
from openpyxl import Workbook
from pydantic import BaseModel, Field
from sqlalchemy import func

from app import db, runner

router = APIRouter(prefix="/browser")
Symbol = Literal["BTCUSD", "ETHUSD"]
_alerted: set[str] = set()


class Observation(BaseModel):
    symbol: Symbol
    bar_at: datetime
    outcome: Literal["setup", "watching", "missed", "data_failure"]
    reason: str = Field(max_length=500)
    data: dict[str, Any]


class Setup(BaseModel):
    setup_id: str = Field(max_length=200)
    symbol: Symbol
    bar_at: datetime
    data: dict[str, Any]
    text: str = Field(max_length=500)


class Block(BaseModel):
    symbol: Symbol
    origin_at: datetime
    side: Literal["bullish", "bearish"]
    data: dict[str, Any]


class Alert(BaseModel):
    key: str = Field(max_length=200)  # one message per key
    text: str = Field(max_length=500)


@router.get("/last-bars")
def last_bars():
    """The newest candle already logged per symbol, so a reload knows what it missed."""
    with db.SessionLocal() as session:
        row = db.BrowserObservation
        found = dict(session.query(row.symbol, func.max(row.bar_at)).group_by(row.symbol).all())
    return {s: found.get(s) and _utc(found[s]) for s in runner.SYMBOLS}


@router.post("/observations")
def add_observations(rows: list[Observation]):
    """The first reading of a candle wins: a later "missed" must not overwrite what was seen live."""
    added = 0
    with db.SessionLocal() as session:
        for r in rows[:1000]:
            if session.get(db.BrowserObservation, (r.symbol, r.bar_at)) is None:
                session.add(db.BrowserObservation(**r.model_dump()))
                session.flush()
                added += 1
        session.commit()
    return {"added": added}


@router.post("/setups")
def add_setup(body: Setup):
    with db.SessionLocal() as session:
        if session.get(db.BrowserSetup, body.setup_id) is not None:
            return {"new": False}
        session.add(db.BrowserSetup(setup_id=body.setup_id, symbol=body.symbol, bar_at=body.bar_at, data=body.data))
        session.commit()
    runner.send_telegram(f"TradeRight watcher: {body.text}")
    return {"new": True}


@router.post("/blocks")
def put_blocks(rows: list[Block]):
    with db.SessionLocal() as session:
        for r in rows[:1000]:
            session.merge(db.BrowserBlock(**r.model_dump(), updated_at=datetime.now(timezone.utc)))
        session.commit()
    return {"ok": True}


@router.post("/alert")
def alert(body: Alert):
    if body.key in _alerted:
        return {"sent": False}
    _alerted.add(body.key)
    runner.send_telegram(f"TradeRight watcher: {body.text}")
    return {"sent": True}


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _rows(query) -> list[dict]:
    return [{c.name: getattr(r, c.name) for c in r.__table__.columns} for r in query]


@router.get("/setups")
def setups(limit: int = 50):
    with db.SessionLocal() as session:
        q = session.query(db.BrowserSetup).order_by(db.BrowserSetup.bar_at.desc())
        return _rows(q.limit(max(1, min(limit, 200))))


@router.get("/observations")
def observations(limit: int = 100):
    with db.SessionLocal() as session:
        q = session.query(db.BrowserObservation).order_by(db.BrowserObservation.bar_at.desc(), db.BrowserObservation.symbol)
        return _rows(q.limit(max(1, min(limit, 500))))


def _cell(value):
    if isinstance(value, datetime):  # Excel has no time zones: write India time
        return _utc(value).astimezone(runner.ZoneInfo("Asia/Kolkata")).replace(tzinfo=None)
    return json.dumps(value) if isinstance(value, (dict, list)) else value


@router.get("/export.xlsx")
def export(limit: int = 20000):
    """Observations, setups and order blocks as three sheets, newest first, times in IST."""
    book = Workbook(write_only=True)
    with db.SessionLocal() as session:
        for title, model, order in (
            ("Observations", db.BrowserObservation, db.BrowserObservation.bar_at),
            ("Setups", db.BrowserSetup, db.BrowserSetup.bar_at),
            ("Order blocks", db.BrowserBlock, db.BrowserBlock.origin_at),
        ):
            rows = _rows(session.query(model).order_by(order.desc()).limit(max(1, min(limit, 50000))))
            columns = [c.name for c in model.__table__.columns if c.name != "data"]
            keys = list(dict.fromkeys(k for r in rows for k in r["data"]))  # the data fields become columns
            sheet = book.create_sheet(title)
            sheet.append(columns + keys)
            for r in rows:
                sheet.append([_cell(r[c]) for c in columns] + [_cell(r["data"].get(k)) for k in keys])
    out = io.BytesIO()
    book.save(out)
    return Response(
        out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=watcher.xlsx"},
    )
