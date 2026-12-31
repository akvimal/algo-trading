"""Replays one past day through the watch job and writes the journal. Never places or manages an order, sends no alert.

    python -m app.nse_replay 2026-12-22 [--exchange MCX]

MCX is read from today's front contract, so only the days since it became the front month are reliable.
"""

import argparse
from datetime import date, datetime, time, timedelta, timezone

from app import db, nse_job


def replay(day: date, api=None, out=print, market: nse_job.Market = nse_job.NSE) -> None:
    api = api or nse_job.Api()
    with db.SessionLocal() as session:
        for symbol in market.symbols:
            closed = datetime.combine(day, market.first_close, tzinfo=nse_job.IST)
            judged = 0
            while closed.date() == day and closed.time() <= market.last_close:
                bar_at = closed - timedelta(minutes=1)
                judged += nse_job.check_symbol(session, symbol, bar_at.astimezone(timezone.utc), api, lambda _: None, closed, as_of=closed)
                closed += timedelta(minutes=1)
            out(f"{symbol}: {judged} candles checked")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--exchange", choices=[m.exchange for m in nse_job.MARKETS], default="NSE")
    args = parser.parse_args()
    replay(args.day, market=next(m for m in nse_job.MARKETS if m.exchange == args.exchange))
