"""Every way a live position is closed or its stop moved, end to end against a fake broker and an in-memory SQLite copy of the
tables. The thing under test is that what the app records and what Dhan holds never disagree."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.adapters.db import models as m
from app.api.routes.internal import dhan_order_update
from app.config import settings
from app.domain import broker_reconciliation, live_broker
from app.domain import position_manager as pm
from app.domain.models import ResolvedOrder


@compiles(JSONB, "sqlite")
def _jsonb(element, compiler, **kw):
    return "JSON"


@compiles(UUID, "sqlite")
def _uuid(element, compiler, **kw):
    return "CHAR(32)"


USER = uuid.UUID("66666666-6666-6666-6666-666666666666")
TABLES = [m.Settings, m.Account, m.StrategyAccount, m.OptionPositionGroup, m.Position, m.PositionEvent, m.BrokerOrder, m.InboxItem]


class FakeDhan:
    """Market orders fill at `price` unless `market` says otherwise; stop orders rest."""

    def __init__(self):
        self.price = 110.0
        self.market = "TRADED"  # or PENDING / REJECTED / TIMEOUT
        self.report_price = True
        self.book: list[dict] = []
        self.sent: list[dict] = []
        self.cancelled: list[str] = []
        self.refuse_cancel = self.refuse_modify = False
        self.held = None  # what Dhan's positions show; None = whatever has filled

    def place(self, **kw):
        self.sent.append(kw)
        if self.market == "TIMEOUT":
            raise requests.Timeout("no answer")
        order_id = f"D{len(self.sent)}"
        row = {"orderId": order_id, "correlationId": kw["correlation_id"], "orderStatus": "PENDING", "quantity": kw["quantity"]}
        if kw["order_type"] == "MARKET" and self.market != "PENDING":
            row["orderStatus"] = self.market
            if self.market == "TRADED":
                self.fill(row, kw["quantity"])
        self.book.append(row)
        return {"orderId": order_id}

    def fill(self, row, units, price=None):
        row["filledQty"] = units
        if self.report_price:
            row["averageTradedPrice"] = price or self.price
        if units >= row["quantity"]:
            row["orderStatus"] = "TRADED"

    def cancel(self, **kw):
        row = self.row(kw["broker_order_id"])
        if self.refuse_cancel or row["orderStatus"] != "PENDING":
            raise RuntimeError("cannot cancel")
        row["orderStatus"] = "CANCELLED"
        self.cancelled.append(row["orderId"])
        return dict(row)

    def modify(self, **kw):
        if self.refuse_modify:
            raise RuntimeError("bad trigger")
        self.row(kw["broker_order_id"])["triggerPrice"] = kw["trigger_price"]
        self.row(kw["broker_order_id"])["modifiedQuantity"] = kw["quantity"]
        return {}

    def net_position(self, *a):
        if self.held is not None:
            return self.held
        return sum((1 if o["transaction_type"] == "BUY" else -1) * r.get("filledQty", 0) for o, r in zip(self.sent, self.book))

    def row(self, order_id):
        return next(r for r in self.book if r["orderId"] == order_id)

    def market_orders(self):
        return [o for o in self.sent if o["order_type"] == "MARKET"]


@pytest.fixture
def dhan(monkeypatch):
    fake = FakeDhan()
    monkeypatch.setattr(live_broker, "FILL_WAIT_TIMEOUT_SECONDS", 0.02)
    monkeypatch.setattr(live_broker, "FILL_POLL_INTERVAL_SECONDS", 0.005)
    monkeypatch.setattr(live_broker, "place_broker_order", fake.place)
    monkeypatch.setattr(live_broker, "get_broker_net_position_internal", fake.net_position)
    monkeypatch.setattr(live_broker, "place_broker_order_internal", fake.place)
    monkeypatch.setattr(live_broker, "cancel_broker_order_internal", fake.cancel)
    monkeypatch.setattr(live_broker, "modify_broker_order_internal", fake.modify)
    monkeypatch.setattr(live_broker, "get_broker_order_book_internal", lambda *a: [dict(r) for r in fake.book])
    monkeypatch.setattr(broker_reconciliation, "get_broker_order_book_internal", lambda *a: [dict(r) for r in fake.book])
    monkeypatch.setattr(settings, "live_trading_kill_switch", False)
    monkeypatch.setattr(live_broker, "get_lot_size", lambda exchange, symbol: 10)  # only MCX asks
    return fake


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    engine = engine.execution_options(schema_translate_map={"execution": None})
    m.Base.metadata.create_all(engine, tables=[t.__table__ for t in TABLES])
    session = sessionmaker(bind=engine)()
    session.add(m.Settings(user_id=USER, timezone="Asia/Kolkata"))
    session.add(m.Account(
        user_id=USER, segment="NSE", book="intraday", starting_balance=100_000, current_balance=100_000,
        capital_per_trade=10_000, risk_per_trade_pct=1, square_off_time=None, live_trading_enabled=True,
    ))
    session.commit()
    yield session
    session.close()


def quotes(price=110.0):
    return lambda exchange, symbols, **k: {s: price for s in symbols}


def open_live(db, dhan, action="BUY", stop=95.0, quantity=10, **kw):
    before, dhan.price = dhan.price, 100.0
    row = pm.open_manual_position(
        USER, "NSE", "RELIANCE", action, "spot", 100.0, quantity, stop, pm.load_settings(db, USER), db,
        lambda *a: None, lambda *a, **k: 1, token="tok", **kw,
    )
    dhan.price = before
    return row


def square_off(db, pos, price=110.0):
    return pm.square_off_position(db, USER, pos.id, quotes(price), token="tok")


def stop_order(db, pos):
    return db.query(m.BrokerOrder).filter_by(position_id=pos.id, purpose="stop_loss").one()


def age(db, seconds, **filters):
    for order in db.query(m.BrokerOrder).filter_by(**filters):
        order.requested_at = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    db.commit()


def test_opening_places_the_entry_and_a_resting_stop(db, dhan):
    pos = open_live(db, dhan)
    assert (pos.status, pos.is_live_broker_order, float(pos.entry_price)) == ("OPEN", True, 100.0)
    assert [o["order_type"] for o in dhan.sent] == ["MARKET", "STOP_LOSS_MARKET"]


# --- square off -----------------------------------------------------------------------------------------------------------------------


def test_square_off_cancels_the_resting_stop_before_selling(db, dhan):
    pos = open_live(db, dhan)
    assert square_off(db, pos)["status"] == "closed"
    assert dhan.cancelled == ["D2"]
    assert (pos.status, pos.exit_reason, float(pos.exit_price)) == ("CLOSED", "manual", 110.0)
    assert [o["transaction_type"] for o in dhan.market_orders()] == ["BUY", "SELL"]


def test_square_off_all_sends_real_exits(db, dhan):
    pos = open_live(db, dhan)
    result = pm.square_off_all_open(db, USER, quotes())
    assert (result["closed"], result["failed"], pos.status) == (1, 0, "CLOSED")
    assert [o["transaction_type"] for o in dhan.market_orders()] == ["BUY", "SELL"]


def test_square_off_all_leaves_a_position_open_when_dhan_refuses(db, dhan):
    pos = open_live(db, dhan)
    dhan.market = "REJECTED"
    result = pm.square_off_all_open(db, USER, quotes())
    assert (result["closed"], result["failed"], pos.status) == (0, 1, "OPEN")
    assert "RELIANCE" in result["live_errors"][0]
    assert dhan.sent[-1]["order_type"] == "STOP_LOSS_MARKET"  # the stop pulled for the exit is put back


def test_a_stop_already_filled_at_the_exchange_sends_no_second_sell(db, dhan):
    pos = open_live(db, dhan)
    dhan.fill(dhan.row("D2"), 10, price=94.5)
    assert square_off(db, pos)["status"] == "closed"
    assert (pos.exit_reason, float(pos.exit_price)) == ("stop_loss", 94.5)
    assert len(dhan.market_orders()) == 1


def test_no_exit_is_sent_when_the_stop_cannot_be_cancelled(db, dhan):
    pos = open_live(db, dhan)
    dhan.refuse_cancel = True
    assert square_off(db, pos)["status"] == "live_order_failed"
    assert pos.status == "OPEN" and len(dhan.market_orders()) == 1


# --- no confirmation ------------------------------------------------------------------------------------------------------------------


def test_an_unconfirmed_exit_is_waited_for_not_sent_again(db, dhan):
    pos = open_live(db, dhan)
    dhan.market = "PENDING"
    assert square_off(db, pos)["status"] == "live_order_failed"
    assert "already with Dhan" in square_off(db, pos)["reason"]
    assert len(dhan.market_orders()) == 2  # the entry and one exit
    dhan.fill(dhan.book[-1], 10, price=108.0)
    assert broker_reconciliation.reconcile_stuck_broker_orders(db)["settled"] == 1
    assert (pos.status, float(pos.exit_price)) == ("CLOSED", 108.0)


def test_a_stale_exit_is_cancelled_and_only_the_rest_resent(db, dhan):
    pos = open_live(db, dhan)
    dhan.market = "PENDING"
    square_off(db, pos)
    dhan.fill(dhan.book[-1], 4, price=108.0)
    age(db, settings.broker_exit_retry_seconds + 1, purpose="exit")
    dhan.market = "TRADED"
    assert square_off(db, pos, 106.0)["status"] == "closed"
    assert dhan.market_orders()[-1]["quantity"] == 6
    assert float(pos.exit_price) == pytest.approx((4 * 108.0 + 6 * 110.0) / 10)


def test_nothing_is_resent_while_the_filled_part_of_a_cancelled_exit_is_unknown(db, dhan, monkeypatch):
    pos = open_live(db, dhan)
    dhan.market = "PENDING"
    square_off(db, pos)
    dhan.fill(dhan.book[-1], 4)
    age(db, settings.broker_exit_retry_seconds + 1, purpose="exit")
    dhan.market = "TRADED"
    book = live_broker.get_broker_order_book_internal

    def down(*a):
        raise RuntimeError("order book unavailable")

    monkeypatch.setattr(live_broker, "get_broker_order_book_internal", down)
    assert "unknown" in square_off(db, pos)["reason"]
    assert len(dhan.market_orders()) == 2
    monkeypatch.setattr(live_broker, "get_broker_order_book_internal", book)
    assert square_off(db, pos)["status"] == "closed"
    assert dhan.market_orders()[-1]["quantity"] == 6


def test_a_timeout_on_submission_counts_as_in_flight(db, dhan):
    pos = open_live(db, dhan)
    dhan.market = "TIMEOUT"
    square_off(db, pos)
    assert "already with Dhan" in square_off(db, pos)["reason"]
    assert len(dhan.market_orders()) == 2


def test_an_entry_that_does_not_fill_is_cancelled(db, dhan):
    dhan.market = "PENDING"
    pos = open_live(db, dhan)
    assert pos.status == "REJECTED" and "cancelled" in pos.rejection_reason
    assert dhan.cancelled == ["D1"]


def test_a_part_filled_entry_becomes_a_position_of_what_traded(db, dhan, monkeypatch):
    dhan.market = "PENDING"
    place = dhan.place

    def part_fill(**kw):
        out = place(**kw)
        if kw["order_type"] == "MARKET":
            dhan.fill(dhan.book[-1], 3, price=100.5)
        return out

    monkeypatch.setattr(live_broker, "place_broker_order", part_fill)
    pos = open_live(db, dhan)
    assert (pos.status, float(pos.quantity), float(pos.entry_price)) == ("OPEN", 3, 100.5)
    assert dhan.sent[-1]["quantity"] == 3  # the stop covers only what is held


def test_an_entry_that_can_be_neither_confirmed_nor_cancelled_is_reported(db, dhan):
    dhan.market = "PENDING"
    dhan.refuse_cancel = True
    assert open_live(db, dhan).status == "REJECTED"
    age(db, settings.broker_order_submit_timeout_seconds + 1, purpose="entry")
    dhan.fill(dhan.book[0], 10)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    (note,) = db.query(m.InboxItem).all()
    assert note.severity == "alert" and "RELIANCE" in note.title


# --- no price -------------------------------------------------------------------------------------------------------------------------


def test_a_fill_with_no_price_is_never_booked_at_the_entry_price(db, dhan):
    pos = open_live(db, dhan)
    dhan.report_price = False
    assert "price" in square_off(db, pos)["reason"]
    assert pos.status == "OPEN" and pos.exit_price is None
    assert "price" in square_off(db, pos)["reason"] and len(dhan.market_orders()) == 2  # and not sold twice
    dhan.book[-1]["averageTradedPrice"] = 109.0
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert (pos.status, float(pos.exit_price)) == ("CLOSED", 109.0)


# --- opposite signal ------------------------------------------------------------------------------------------------------------------


def test_an_opposite_order_closes_the_live_position_at_the_broker_first(db, dhan):
    old = open_live(db, dhan)
    new = open_live(db, dhan, action="SELL", stop=105.0)
    assert (old.status, old.exit_reason, new.status) == ("CLOSED", "counter_signal", "OPEN")
    assert [o["transaction_type"] for o in dhan.market_orders()] == ["BUY", "SELL", "SELL"]


def test_an_opposite_order_is_refused_when_the_live_position_cannot_be_closed(db, dhan):
    old = open_live(db, dhan)
    dhan.market = "REJECTED"
    new = open_live(db, dhan, action="SELL", stop=105.0)
    assert (old.status, new.status) == ("OPEN", "REJECTED")
    assert "could not be closed first" in new.rejection_reason


def test_a_paper_only_order_leaves_a_live_position_alone(db, dhan):
    old = open_live(db, dhan)
    sent = len(dhan.sent)
    new = open_live(db, dhan, action="SELL", stop=105.0, paper_only=True)
    assert (old.status, new.status, new.is_live_broker_order, len(dhan.sent)) == ("OPEN", "OPEN", False, sent)


# --- stop edits -----------------------------------------------------------------------------------------------------------------------


def test_editing_the_stop_moves_the_order_at_the_exchange(db, dhan):
    pos = open_live(db, dhan)
    _row, reason = pm.update_stop_loss(db, USER, pos.id, 97.0)
    assert reason is None and dhan.row("D2")["triggerPrice"] == 97.0
    assert float(stop_order(db, pos).trigger_price) == 97.0


def test_a_stop_dhan_will_not_move_is_not_saved(db, dhan):
    pos = open_live(db, dhan)
    dhan.refuse_modify = True
    _row, reason = pm.update_stop_loss(db, USER, pos.id, 97.0)
    assert "unchanged" in reason and float(pos.stop_loss_price) == 95.0


def test_adding_a_first_stop_places_one_at_the_exchange(db, dhan):
    db.query(m.Account).one().require_stop_loss = False
    db.commit()
    pos = open_live(db, dhan, stop=None)
    _row, reason = pm.update_stop_loss(db, USER, pos.id, 96.0)
    assert reason is None and dhan.sent[-1]["order_type"] == "STOP_LOSS_MARKET" and dhan.sent[-1]["trigger_price"] == 96.0


# --- postback -------------------------------------------------------------------------------------------------------------------------


def test_a_stop_postback_closes_the_position_at_the_fill_price(db, dhan):
    pos = open_live(db, dhan)
    order = stop_order(db, pos)
    dhan_order_update({"orderId": "D2", "correlationId": order.client_order_id, "orderStatus": "TRADED",
                       "averageTradedPrice": 94.0, "filledQty": 10}, db)
    assert (pos.status, pos.exit_reason, float(pos.exit_price)) == ("CLOSED", "stop_loss", 94.0)


# --- the automated strategy flow ----------------------------------------------------------------------------------------------------


def test_a_strategy_flip_closes_the_live_position_at_the_broker_first(db, dhan):
    strategy = uuid.uuid4()
    db.add(m.StrategyAccount(
        strategy_id=strategy, segment="NSE", starting_balance=100_000, current_balance=100_000, capital_per_trade=10_000,
        risk_per_trade_pct=1, live_trading_user_id=USER, live_trading_enabled=True, owner_user_id=USER,
    ))
    db.commit()

    def signal(action):
        order = ResolvedOrder(
            signal_id=str(uuid.uuid4()), strategy_id=str(strategy), symbol="RELIANCE", exchange="NSE", segment="NSE", action=action,
            horizon="intraday", instrument_type="spot", price=100.0, resolved_at=datetime.now(timezone.utc), status="resolved",
            owner_user_id=str(USER),
        )
        dhan.price = 100.0
        return pm.open_position(order, pm.load_settings(db, USER), db, lambda *a: None, lambda *a: 1, lambda *a, **k: [])

    old, new = signal("BUY"), signal("SELL")
    assert (old.status, old.exit_reason, new.status, new.is_live_broker_order) == ("CLOSED", "counter_signal", "OPEN", True)
    assert [o["transaction_type"] for o in dhan.market_orders()] == ["BUY", "SELL", "SELL"]


# --- MCX: Dhan counts lots, the app counts units ------------------------------------------------------------------------------------


@pytest.fixture
def mcx(db):
    db.add(m.Account(
        user_id=USER, segment="MCX", book="intraday", starting_balance=5_000_000, current_balance=5_000_000,
        capital_per_trade=1_000_000, risk_per_trade_pct=1, square_off_time=None, live_trading_enabled=True,
    ))
    db.commit()
    return db


def open_mcx(db, dhan, lots=2, stop=95.0, action="BUY"):
    before, dhan.price = dhan.price, 100.0
    row = pm.open_manual_position(
        USER, "MCX", "GOLDM-05Jan2027-FUT", action, "future", 100.0, lots, stop, pm.load_settings(db, USER), db,
        lambda segment, symbol: {"trade_symbol": symbol, "lot_size": 10}, token="tok",
    )
    dhan.price = before
    return row


def test_an_mcx_order_is_sent_in_lots_and_held_in_units(mcx, dhan):
    pos = open_mcx(mcx, dhan)
    assert (pos.status, float(pos.quantity)) == ("OPEN", 20)
    assert [o["quantity"] for o in dhan.sent] == [2, 2]  # entry and resting stop
    order = stop_order(mcx, pos)
    assert (order.quantity, order.quantity_multiplier) == (20, 10)


def test_a_filled_mcx_exit_closes_the_position_and_sends_nothing_more(mcx, dhan):
    pos = open_mcx(mcx, dhan)
    assert square_off(mcx, pos)["status"] == "closed"
    assert (pos.status, float(pos.pnl) > 0) == ("CLOSED", True)
    assert [o["quantity"] for o in dhan.market_orders()] == [2, 2]


def test_a_part_filled_mcx_exit_resends_only_the_remaining_lots(mcx, dhan):
    pos = open_mcx(mcx, dhan, lots=3)
    dhan.market = "PENDING"
    square_off(mcx, pos)
    dhan.fill(dhan.book[-1], 1)  # Dhan says 1: one lot, 10 units
    age(mcx, settings.broker_exit_retry_seconds + 1, purpose="exit")
    dhan.market = "TRADED"
    assert square_off(mcx, pos)["status"] == "closed"
    assert dhan.market_orders()[-1]["quantity"] == 2


def test_a_part_filled_mcx_entry_is_converted_to_units(mcx, dhan, monkeypatch):
    dhan.market = "PENDING"
    place = dhan.place

    def part_fill(**kw):
        out = place(**kw)
        if kw["order_type"] == "MARKET":
            dhan.fill(dhan.book[-1], 1)
        return out

    monkeypatch.setattr(live_broker, "place_broker_order", part_fill)
    pos = open_mcx(mcx, dhan)
    assert float(pos.quantity) == 10 and dhan.sent[-1]["quantity"] == 1


def test_an_mcx_stop_edit_and_its_postback_convert_too(mcx, dhan):
    pos = open_mcx(mcx, dhan)
    _row, reason = pm.update_stop_loss(mcx, USER, pos.id, 97.0)
    assert reason is None and dhan.row("D2")["modifiedQuantity"] == 2
    order = stop_order(mcx, pos)
    dhan_order_update({"orderId": "D2", "correlationId": order.client_order_id, "orderStatus": "TRADED",
                       "averageTradedPrice": 96.0, "filledQty": 2}, mcx)
    assert (pos.status, float(pos.exit_price), order.filled_quantity) == ("CLOSED", 96.0, 20)


def test_an_mcx_order_with_no_known_lot_size_is_not_sent(mcx, dhan, monkeypatch):
    monkeypatch.setattr(live_broker, "get_lot_size", lambda exchange, symbol: None)
    pos = open_mcx(mcx, dhan)
    assert pos.status == "REJECTED" and "lot size" in pos.rejection_reason
    assert dhan.sent == []


def test_closing_uses_the_multiplier_the_position_was_opened_with(mcx, dhan, monkeypatch):
    pos = open_mcx(mcx, dhan)

    def down(*a):
        raise RuntimeError("market-data down")

    monkeypatch.setattr(live_broker, "get_lot_size", down)
    assert square_off(mcx, pos)["status"] == "closed"
    assert dhan.market_orders()[-1]["quantity"] == 2


# --- an exit that dies after the request gave up -------------------------------------------------------------------------------------


def stop_orders_sent(dhan):
    return [o for o in dhan.sent if o["order_type"] == "STOP_LOSS_MARKET"]


def pending_exit(db, dhan, pos):
    dhan.market = "PENDING"
    assert square_off(db, pos)["status"] == "live_order_failed"
    return dhan.book[-1]


@pytest.mark.parametrize("ending", ["REJECTED", "CANCELLED"])
def test_an_exit_that_dies_later_gets_the_stop_put_back_once(db, dhan, ending):
    pos = open_live(db, dhan)
    pending_exit(db, dhan, pos)["orderStatus"] = ending
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert pos.status == "OPEN" and len(stop_orders_sent(dhan)) == 2
    assert (dhan.sent[-1]["order_type"], dhan.sent[-1]["trigger_price"], dhan.sent[-1]["quantity"]) == ("STOP_LOSS_MARKET", 95.0, 10)
    (note,) = db.query(m.InboxItem).all()
    assert note.severity == "alert" and "RELIANCE" in note.title and "put back" in note.body


def test_an_exit_rejected_by_postback_gets_the_stop_put_back(db, dhan):
    pos = open_live(db, dhan)
    row = pending_exit(db, dhan, pos)
    row["orderStatus"] = "REJECTED"
    dhan_order_update(dict(row), db)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert len(stop_orders_sent(dhan)) == 2


def test_the_restored_stop_covers_only_what_is_still_held(db, dhan):
    pos = open_live(db, dhan)
    row = pending_exit(db, dhan, pos)
    dhan.fill(row, 4)
    row["orderStatus"] = "CANCELLED"
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert dhan.sent[-1]["order_type"] == "STOP_LOSS_MARKET" and dhan.sent[-1]["quantity"] == 6


def test_a_stop_that_cannot_be_put_back_is_alerted_and_not_retried(db, dhan, monkeypatch):
    pos = open_live(db, dhan)
    pending_exit(db, dhan, pos)["orderStatus"] = "REJECTED"

    def refuse(**kw):
        raise RuntimeError("trigger already crossed")

    monkeypatch.setattr(live_broker, "place_broker_order_internal", refuse)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert db.query(m.BrokerOrder).filter_by(purpose="stop_loss").count() == 2
    (note,) = db.query(m.InboxItem).all()
    assert "NO stop" in note.body


def test_no_stop_is_placed_for_an_exit_from_an_earlier_day(db, dhan):
    # Dhan squares off intraday positions itself: a stop placed the next day could open a new position.
    pos = open_live(db, dhan)
    pending_exit(db, dhan, pos)["orderStatus"] = "REJECTED"
    age(db, 2 * 86_400, purpose="stop_loss")
    age(db, 86_400 + 60, purpose="exit")
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert len(stop_orders_sent(dhan)) == 1
    (note,) = db.query(m.InboxItem).all()
    assert "earlier day" in note.body


def test_no_stop_is_added_while_an_exit_is_still_working(db, dhan):
    pos = open_live(db, dhan)
    pending_exit(db, dhan, pos)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert len(stop_orders_sent(dhan)) == 1


def test_a_live_square_off_needs_no_quote(db, dhan):
    pos = open_live(db, dhan)

    def down(*a, **k):
        raise RuntimeError("market-data down")

    assert pm.square_off_position(db, USER, pos.id, down, token="tok")["status"] == "closed"
    assert (pos.status, float(pos.exit_price)) == ("CLOSED", 110.0)


# --- only what Dhan still holds gets a stop -----------------------------------------------------------------------------------------


def test_no_stop_is_placed_when_dhan_no_longer_holds_it(db, dhan):
    pos = open_live(db, dhan)
    pending_exit(db, dhan, pos)["orderStatus"] = "REJECTED"
    dhan.held = 0  # closed by hand in Dhan
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    dhan.held = 10
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert len(stop_orders_sent(dhan)) == 1
    (note,) = db.query(m.InboxItem).all()
    assert "nothing left" in note.body


def test_an_immediately_rejected_exit_places_no_stop_for_what_is_not_held(db, dhan):
    pos = open_live(db, dhan)
    dhan.market, dhan.held = "REJECTED", 0
    assert square_off(db, pos)["status"] == "live_order_failed"
    assert len(stop_orders_sent(dhan)) == 1
    (note,) = db.query(m.InboxItem).all()
    assert "nothing left" in note.body


def test_the_restored_stop_is_no_bigger_than_the_dhan_position(db, dhan):
    pos = open_live(db, dhan)
    pending_exit(db, dhan, pos)["orderStatus"] = "REJECTED"
    dhan.held = 3
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert stop_orders_sent(dhan)[-1]["quantity"] == 3
    (note,) = db.query(m.InboxItem).all()
    assert "only 3 of 10" in note.body


def test_a_dhan_position_the_other_way_gets_no_stop(db, dhan):
    pos = open_live(db, dhan)
    pending_exit(db, dhan, pos)["orderStatus"] = "REJECTED"
    dhan.held = -10
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert len(stop_orders_sent(dhan)) == 1


def test_another_positions_stop_already_claims_its_share(db, dhan):
    first, second = open_live(db, dhan), open_live(db, dhan)
    pending_exit(db, dhan, first)["orderStatus"] = "REJECTED"
    dhan.held = 10  # only one of the two is really there, and the second's stop covers it
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert second.status == "OPEN" and len(stop_orders_sent(dhan)) == 2


def test_unreadable_dhan_positions_are_alerted_and_tried_again(db, dhan, monkeypatch):
    pos = open_live(db, dhan)
    pending_exit(db, dhan, pos)["orderStatus"] = "REJECTED"

    def down(*a):
        raise RuntimeError("positions unavailable")

    monkeypatch.setattr(live_broker, "get_broker_net_position_internal", down)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert len(stop_orders_sent(dhan)) == 1 and db.query(m.InboxItem).count() == 1
    monkeypatch.setattr(live_broker, "get_broker_net_position_internal", dhan.net_position)
    broker_reconciliation.reconcile_stuck_broker_orders(db)
    assert len(stop_orders_sent(dhan)) == 2


def test_an_mcx_restore_compares_in_lots(mcx, dhan):
    pos = open_mcx(mcx, dhan, lots=3)
    pending_exit(mcx, dhan, pos)["orderStatus"] = "REJECTED"
    dhan.held = 1
    broker_reconciliation.reconcile_stuck_broker_orders(mcx)
    assert stop_orders_sent(dhan)[-1]["quantity"] == 1
