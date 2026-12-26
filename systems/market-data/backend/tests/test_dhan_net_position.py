import pytest

from app.providers import dhan


class _Response:
    status_code = 200

    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def _row(net, security_id="2885", segment="NSE_EQ", product="INTRADAY"):
    return {"securityId": security_id, "exchangeSegment": segment, "productType": product, "netQty": net}


def _net(monkeypatch, data):
    provider = dhan.DhanProvider.__new__(dhan.DhanProvider)
    monkeypatch.setattr(provider, "resolve_feed_target", lambda symbol: ("NSE_EQ", "2885"))
    monkeypatch.setattr(provider, "_order_credentials", lambda credentials: ("token", "client"))
    monkeypatch.setattr(provider, "_throttle", lambda *a: None)
    monkeypatch.setattr(dhan.requests, "get", lambda *a, **k: _Response(data))
    return provider.get_net_position("RELIANCE")


def test_only_the_intraday_position_in_that_security_counts(monkeypatch):
    rows = [_row(10), _row(5, product="CNC"), _row(7, security_id="1"), _row(3, segment="NSE_FNO")]
    assert _net(monkeypatch, rows) == 10
    assert _net(monkeypatch, [_row(-4)]) == -4
    assert _net(monkeypatch, []) == 0


@pytest.mark.parametrize("data", [{"errorCode": "DH-901"}, [{"securityId": "2885"}]])
def test_an_unreadable_answer_is_never_taken_as_nothing_held(monkeypatch, data):
    with pytest.raises(RuntimeError):
        _net(monkeypatch, data)
