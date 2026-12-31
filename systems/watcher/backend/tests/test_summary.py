from datetime import date, datetime, timezone

from app import db, summary
from app.config import settings
from tests.test_nse_job import sent  # noqa: F401 - the same in-memory database and Telegram fixture

DAY = date(2026, 12, 23)


def at(hour, minute):
    return datetime(2026, 12, 23, hour, minute, tzinfo=summary.IST).astimezone(timezone.utc)


def trade(symbol, status, pnl=None, why=None, ref="r"):
    with db.SessionLocal() as s:
        s.add(db.EmaTrade(
            user_id=settings.watch_user_id, symbol=symbol, rules_version="v", day=DAY, bar_at=at(10, 0), direction="long",
            entry=1.0, initial_stop=0.5, stop=0.5, status=status, status_reason=why, pnl=pnl, client_ref=ref + symbol + status, moves=[],
        ))
        s.commit()


def run(now, sent):
    with db.SessionLocal() as s:
        summary.send_due(s, now, sent.append)


def test_one_message_after_the_square_off(sent):  # noqa: F811
    trade("NIFTY", "closed", pnl=500)
    trade("NIFTY", "rejected", why="too big", ref="x")
    trade("GOLDM", "closed", pnl=-20)
    run(at(15, 4), sent)
    assert sent == []
    run(at(15, 5), sent)
    run(at(15, 6), sent)
    (text,) = sent
    assert "1 closed trade, P&L +500" in text and "not placed, too big" in text and "GOLDM" not in text


def test_waits_for_an_open_trade_then_reports_it(sent):  # noqa: F811
    trade("GOLDM", "open")
    run(at(22, 56), sent)
    assert sent == []
    run(at(23, 20), sent)
    assert "still open" in sent[0]


def test_a_day_without_orders_sends_nothing(sent):  # noqa: F811
    trade("NIFTY", "skipped", why="a trade is already open")
    run(at(23, 30), sent)
    assert sent == []
