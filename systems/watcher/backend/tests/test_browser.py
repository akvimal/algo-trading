import io

import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import browser, db, runner

AT = "2026-12-16T10:00:00Z"


@pytest.fixture(autouse=True)
def sent(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool).execution_options(schema_translate_map={"watcher": None})
    db.Base.metadata.create_all(engine, tables=[m.__table__ for m in (db.BrowserObservation, db.BrowserSetup, db.BrowserBlock)])
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, autoflush=False))
    messages = []
    monkeypatch.setattr(runner, "send_telegram", messages.append)
    browser._alerted.clear()
    return messages


def _observation(outcome, reason):
    return browser.Observation(symbol="BTCUSD", bar_at=AT, outcome=outcome, reason=reason, data={"close": 1})


def test_the_first_reading_of_a_candle_wins():
    assert browser.add_observations([_observation("watching", "seen live")]) == {"added": 1}
    assert browser.add_observations([_observation("missed", "later")]) == {"added": 0}
    assert browser.observations()[0]["reason"] == "seen live"
    assert browser.last_bars()["BTCUSD"].hour == 10
    assert browser.last_bars()["ETHUSD"] is None


def test_a_setup_is_stored_and_announced_once(sent):
    setup = browser.Setup(setup_id="BTCUSD:x", symbol="BTCUSD", bar_at=AT, data={"grade": "B"}, text="grade B short")
    assert browser.add_setup(setup) == {"new": True}
    assert browser.add_setup(setup) == {"new": False}
    assert sent == ["TradeRight watcher: grade B short"]


def test_an_alert_key_is_sent_once(sent):
    alert = browser.Alert(key="data:BTCUSD:1", text="no data")
    browser.alert(alert)
    browser.alert(alert)
    assert len(sent) == 1


def test_the_export_has_three_sheets_in_india_time():
    browser.add_observations([_observation("watching", "r")])
    browser.put_blocks([browser.Block(symbol="BTCUSD", origin_at=AT, side="bullish", data={"low": 1})])
    book = load_workbook(io.BytesIO(browser.export().body))
    assert book.sheetnames == ["Observations", "Setups", "Order blocks"]
    header, row = list(book["Observations"].values)
    assert header == ("symbol", "bar_at", "outcome", "reason", "close")
    assert (row[1].hour, row[1].minute) == (15, 30)
