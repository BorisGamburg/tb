"""
Компенсатор: рыночный ордер с меткой comp-, ожидание исполнения, ответы
без исключений. Вместо прокси - подставной, биржа не нужна.
"""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_server.compensator import COMP_LINK_PREFIX, Compensator, format_qty

logger = logging.getLogger(__name__)


class FakeProxy:
    """place_market_order -> place_answer (или исключение);
    get_order_execution_details -> по очереди из fills (последний повторяется)."""

    def __init__(self, place_answer=None, fills=None, place_error=None):
        self.place_answer = place_answer or {"retCode": 0, "result": {"orderId": "OID1"}}
        self.place_error = place_error
        self.fills = list(fills or [])
        self.calls = []

    def execute(self, method, **kwargs):
        self.calls.append((method, kwargs))
        if method == "place_market_order":
            if self.place_error:
                raise RuntimeError(self.place_error)
            return self.place_answer
        if method == "get_order_execution_details":
            if not self.fills:
                return None
            return self.fills.pop(0) if len(self.fills) > 1 else self.fills[0]
        raise AssertionError(f"unexpected method {method}")


def fill(qty, price=0.0036, fee=0.001):
    return {"totalQty": qty, "avgPrice": price, "execFee": fee, "lastExecTime": 1}


def make(proxy, retries=5):
    return Compensator(
        proxy_driver=proxy, logger=logger,
        clock=lambda: 1765720000.123, sleep=lambda s: None,
        fill_retries=retries,
    )


def test_short_closed_by_buy_with_comp_link():
    proxy = FakeProxy(fills=[fill(3000)])
    res = make(proxy).close("BEAMUSDT", "Short", 3000.0)

    method, kw = proxy.calls[0]
    assert method == "place_market_order"
    assert kw == {"symbol": "BEAMUSDT", "side": "Buy", "position_idx": 2,
                  "qty": "3000", "orderLinkId": "comp-1765720000123"}
    assert kw["orderLinkId"].startswith(COMP_LINK_PREFIX)
    assert len(kw["orderLinkId"]) <= 36
    assert res == {"ok": True, "order_id": "OID1", "order_link_id": "comp-1765720000123",
                   "qty_requested": 3000.0, "qty_filled": 3000.0, "avg_price": 0.0036,
                   "fee": 0.001, "complete": True}


def test_long_closed_by_sell():
    proxy = FakeProxy(fills=[fill(2.5)])
    res = make(proxy).close("ARIAUSDT", "Long", 2.5)
    _, kw = proxy.calls[0]
    assert kw["side"] == "Sell" and kw["position_idx"] == 1 and kw["qty"] == "2.5"
    assert res["ok"] and res["complete"]


def test_waits_until_whole_qty_filled():
    proxy = FakeProxy(fills=[None, fill(1000), fill(3000)])
    res = make(proxy).close("BEAMUSDT", "Short", 3000)
    assert res["qty_filled"] == 3000 and res["complete"]


def test_partial_fill_reported():
    proxy = FakeProxy(fills=[fill(1200)])
    res = make(proxy, retries=3).close("BEAMUSDT", "Short", 3000)
    assert res["ok"] and res["qty_filled"] == 1200 and res["complete"] is False


def test_no_executions():
    proxy = FakeProxy(fills=[])
    res = make(proxy, retries=3).close("BEAMUSDT", "Short", 3000)
    assert res == {"ok": False, "error": "order placed, executions not found",
                   "order_id": "OID1", "order_link_id": "comp-1765720000123"}


def test_exchange_refused():
    proxy = FakeProxy(place_answer={"retCode": 110017, "retMsg": "reduce-only"})
    res = make(proxy).close("BEAMUSDT", "Short", 3000)
    assert res["ok"] is False and "bad answer" in res["error"]
    assert [m for m, _ in proxy.calls] == ["place_market_order"]


def test_proxy_error_is_answer_not_exception():
    proxy = FakeProxy(place_error="ProxyDriver: timeout")
    res = make(proxy).close("BEAMUSDT", "Short", 3000)
    assert res == {"ok": False, "error": "ProxyDriver: timeout",
                   "order_link_id": "comp-1765720000123"}


def test_bad_input_no_order():
    proxy = FakeProxy()
    comp = make(proxy)
    assert comp.close("BEAMUSDT", "Both", 1)["ok"] is False
    assert comp.close("BEAMUSDT", "Short", 0)["ok"] is False
    assert proxy.calls == []


def test_format_qty():
    assert format_qty(3000.0) == "3000"
    assert format_qty(2.5) == "2.5"
    assert format_qty(1000000) == "1000000"


def test_link_prefix_same_as_calc_closed_lots():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import calc_closed_lots
    assert calc_closed_lots.COMP_LINK_PREFIX == COMP_LINK_PREFIX


def test_api_endpoint():
    from fastapi.testclient import TestClient
    from api_server.api_app import create_app

    class Shelf:
        def bot_configs(self, symbol):
            return ["x.yaml"] if symbol == "BEAMUSDT" else None

    class Roster:
        shelf = Shelf()

    proxy = FakeProxy(fills=[fill(100)])
    app = create_app(Roster(), None, None, None, None, None, None, make(proxy), None)
    client = TestClient(app)

    r = client.post("/symbols/BEAMUSDT/compensate", json={"position": "Short", "qty": 100})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["qty_filled"] == 100

    assert client.post("/symbols/NOPEUSDT/compensate",
                       json={"position": "Short", "qty": 100}).status_code == 404
    assert client.post("/symbols/BEAMUSDT/compensate",
                       json={"position": "Open", "qty": 100}).status_code == 422
    assert client.post("/symbols/BEAMUSDT/compensate",
                       json={"position": "Short", "qty": 0}).status_code == 422
