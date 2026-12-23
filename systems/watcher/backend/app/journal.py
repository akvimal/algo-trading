"""Read-only routes over the NSE watch journal: an admin login, or the read-only analysis key."""

import hashlib
import hmac
import io
import json
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import Response
from openpyxl import Workbook

from app import db
from app.nse_job import IST

router = APIRouter(prefix="/journal")


def key_matches(key: Optional[str], expected_sha256: str) -> bool:
    expected = expected_sha256.strip().lower()
    return bool(key and expected) and hmac.compare_digest(hashlib.sha256(key.encode()).hexdigest().encode(), expected.encode())


def _dict(row) -> dict:
    out = {c.name: getattr(row, c.name) for c in row.__table__.columns}
    for name in ("bar_at", "created_at"):
        if out.get(name) is not None:
            out[name] = db.aware(out[name]).astimezone(IST).isoformat()
    return out


@router.get("/checks")
def checks(date: date, symbol: Optional[str] = None):
    with db.SessionLocal() as session:
        q = session.query(db.JournalCheck).filter(db.JournalCheck.day == date)
        if symbol:
            q = q.filter(db.JournalCheck.symbol == symbol.upper())
        return [_dict(r) for r in q.order_by(db.JournalCheck.bar_at, db.JournalCheck.symbol)]


@router.get("/setups")
def setups(date: date, snapshot: bool = True):
    """snapshot=false leaves the snapshots out: tens of kilobytes a row, which a list on screen does not need."""
    with db.SessionLocal() as session:
        q = session.query(db.JournalSetup).filter(db.JournalSetup.day == date)
        rows = [_dict(r) for r in q.order_by(db.JournalSetup.bar_at, db.JournalSetup.symbol)]
    return rows if snapshot else [{k: v for k, v in r.items() if k != "snapshot"} for r in rows]


@router.get("/ema")
def ema_trades(date: date):
    with db.SessionLocal() as session:
        q = session.query(db.EmaTrade).filter(db.EmaTrade.day == date)
        return [_dict(r) for r in q.order_by(db.EmaTrade.bar_at)]


def _cell(value):
    if isinstance(value, datetime):  # Excel has no time zones: write India time
        return db.aware(value).astimezone(IST).replace(tzinfo=None)
    return json.dumps(value) if isinstance(value, (dict, list)) else value


@router.get("/export.xlsx")
def export(limit: int = 20000):
    """Setups, checks and EMA trades as sheets, newest first, times in IST. The snapshots are left out (too long for a cell)."""
    book = Workbook(write_only=True)
    with db.SessionLocal() as session:
        for title, model in (("Setups", db.JournalSetup), ("Checks", db.JournalCheck), ("EMA trades", db.EmaTrade)):
            sheet = book.create_sheet(title)
            columns = [c.name for c in model.__table__.columns if c.name != "snapshot"]
            sheet.append(columns)
            for row in session.query(model).order_by(model.bar_at.desc()).limit(max(1, min(limit, 50000))):
                sheet.append([_cell(getattr(row, c)) for c in columns])
    out = io.BytesIO()
    book.save(out)
    return Response(
        out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=journal.xlsx"},
    )
