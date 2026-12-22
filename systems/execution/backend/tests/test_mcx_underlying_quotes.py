"""A bare MCX commodity name has no price of its own: it is quoted as the front-month contract."""

from app.adapters.quotes import client


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {"prices": {"CRUDEOIL-18Dec2026-FUT": 6100.0, "CRUDEOIL-16Dec2026-6000-CE": 120.0}}


def test_a_bare_mcx_name_is_priced_from_its_contract_and_answered_under_the_bare_name(monkeypatch):
    sent = []
    client._mcx_contracts.clear()
    monkeypatch.setattr(client, "resolve_underlying", lambda segment, symbol: {"chart_symbol": "CRUDEOIL-18Dec2026-FUT"})
    monkeypatch.setattr(client.requests, "post", lambda url, json=None, **kw: (sent.append(json["symbols"]), FakeResponse())[1])
    prices = client.get_ltp_batch("MCX", ["CRUDEOIL", "CRUDEOIL-16Dec2026-6000-CE"])
    assert prices == {"CRUDEOIL": 6100.0, "CRUDEOIL-16Dec2026-6000-CE": 120.0}
    assert sent == [["CRUDEOIL-18Dec2026-FUT", "CRUDEOIL-16Dec2026-6000-CE"]]


def test_other_exchanges_are_not_translated(monkeypatch):
    monkeypatch.setattr(client, "resolve_underlying", lambda *a: (_ for _ in ()).throw(AssertionError("not for NSE")))
    assert client._priced_symbol("NSE", "NIFTY") == "NIFTY"
    assert client._priced_symbol("CRYPTO", "BTCUSD") == "BTCUSD"
