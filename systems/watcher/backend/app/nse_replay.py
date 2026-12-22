"""Replays one past NSE day through the watch job and writes the journal. Never places or manages an order, sends no alert.

    python -m app.nse_replay 2026-12-22
"""

import sys
from datetime import date, datetime, time, timedelta, timezone

from app import db, nse_job


def replay(day: date, api=None, out=print) -> None:
    api = api or nse_job.Api()
    with db.SessionLocal() as session:
        for symbol in nse_job.SYMBOLS:
            closed = datetime.combine(day, time(9, 16), tzinfo=nse_job.IST)
            judged = 0
            while closed.time() <= nse_job.LAST_CLOSE:
                bar_at = closed - timedelta(minutes=1)
                judged += nse_job.check_symbol(session, symbol, bar_at.astimezone(timezone.utc), api, lambda _: None, closed, as_of=closed)
                closed += timedelta(minutes=1)
            out(f"{symbol}: {judged} candles checked")


if __name__ == "__main__":
    replay(date.fromisoformat(sys.argv[1]))
