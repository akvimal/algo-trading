"""Which open rows a new order may close or be blocked by: only its own book's.

A book is one strategy's rows, the person's manual rows, or (option groups
only) the spread bot's. Each open path is run as far as the conflict check,
against a fake db whose filter_by really filters, and the rows it was handed
are captured.
"""

import uuid
from types import SimpleNamespace

import pytest

from app.domain import option_position_manager as opm
from app.domain import position_manager as pm

ME = uuid.UUID("11111111-1111-1111-1111-111111111111")
STRATEGY = uuid.UUID("22222222-2222-2222-2222-222222222222")
OTHER = uuid.UUID("33333333-3333-3333-3333-333333333333")


class Reached(Exception):
    pass


class Query:
    def __init__(self, rows):
        self.rows = rows

    def filter_by(self, **kw):
        return Query([r for r in self.rows if all(getattr(r, k) == v for k, v in kw.items())])

    def all(self):
        return self.rows

    def one_or_none(self):
        return None


class Db:
    def __init__(self, rows):
        self.rows = rows

    def query(self, model):
        return Query(self.rows)

    def get(self, *args):
        return None


def _row(name, strategy_id, auto_traded=False, source=None):
    return SimpleNamespace(
        name=name, user_id=ME, symbol="NIFTY", underlying_symbol="NIFTY", status="OPEN", horizon="intraday",
        strategy_id=strategy_id, auto_traded=auto_traded, signal_id=None, source=source,
    )


ROWS = [_row("mine", None), _row("bot", None, auto_traded=True), _row("strategy", STRATEGY), _row("other", OTHER)]


def _seen_by(monkeypatch, module, call):
    seen = []

    def capture(open_rows, order):
        seen.extend(r.name for r in open_rows)
        raise Reached

    monkeypatch.setattr(module, "_resolve_signal_conflicts", capture)
    monkeypatch.setattr(module, "load_account", lambda *a, **k: SimpleNamespace(square_off_time=None, require_stop_loss=False))
    monkeypatch.setattr(module, "is_within_intraday_window", lambda *a, **k: True)
    with pytest.raises(Reached):
        call(Db(ROWS))
    return seen


def _order(instrument_type):
    return SimpleNamespace(
        signal_id=str(uuid.uuid4()), strategy_id=str(STRATEGY), owner_user_id=str(ME), symbol="NIFTY", segment="NSE",
        exchange="NSE", action="SELL", horizon="intraday", instrument_type=instrument_type, stop_loss_method=None,
        status="resolved", strategy={"type": "naked_put", "legs": [{"action": "BUY", "security_id": "1", "strike": 100}]},
    )


SETTINGS = SimpleNamespace(timezone="Asia/Kolkata", usdinr_rate=None)


def test_a_strategy_order_sees_only_its_own_positions(monkeypatch):
    monkeypatch.setattr(pm, "is_supported", lambda *a: True, raising=False)
    monkeypatch.setattr(pm, "load_capital_account", lambda *a: None)
    seen = _seen_by(monkeypatch, pm, lambda db: pm.open_position(_order("spot"), SETTINGS, db, None, None, None))
    assert seen == ["strategy"]


def test_a_strategy_option_order_sees_only_its_own_groups(monkeypatch):
    monkeypatch.setattr(opm, "load_capital_account", lambda *a: None)
    seen = _seen_by(monkeypatch, opm, lambda db: opm.open_option_group(_order("option"), SETTINGS, db, None, None, None, None, None))
    assert seen == ["strategy"]


def test_a_manual_order_sees_no_strategy_positions(monkeypatch):
    seen = _seen_by(monkeypatch, pm, lambda db: pm.open_manual_position(
        user_id=ME, segment="NSE", symbol="NIFTY", action="SELL", instrument_type="spot", price=100.0, quantity=None,
        stop_loss_price=None, settings=SETTINGS, db=db, resolve_underlying=lambda *a: None,
    ))
    # positions carry no bot rows in practice (the bot only opens option groups)
    assert seen == ["mine", "bot"]


@pytest.mark.parametrize("auto_traded, expected", [(False, ["mine"]), (True, ["bot"])])
def test_manual_and_spread_bot_option_orders_keep_to_themselves(monkeypatch, auto_traded, expected):
    monkeypatch.setattr(opm, "naked_call", lambda *a, **k: [{"action": "BUY"}])
    seen = _seen_by(monkeypatch, opm, lambda db: opm.open_manual_option_group(
        ME, "NSE", "NIFTY", "BUY", "naked", "ATM", None, "combined", 1, SETTINGS, db,
        lambda *a: {"chart_symbol": "NIFTY", "chart_exchange": "NSE"}, lambda *a: ["2099-01-01"], lambda *a: {},
        None, None, None, auto_traded=auto_traded,
    ))
    assert seen == expected
