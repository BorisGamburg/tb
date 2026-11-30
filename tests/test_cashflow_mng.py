"""Тест CashflowMng без биржи и без базы.

Запуск из корня проекта:
    python -m pytest tests/test_cashflow_mng.py -v
"""
import logging
import time
from datetime import datetime, timezone

import pytest

from proxy_server.cashflow_mng import CashflowMng

SINCE = "2026-10-01"
T0 = int(datetime(2026, 10, 1, tzinfo=timezone.utc).timestamp() * 1000)


def ex(i, side, price, qty, fee="0", closed="0", etype="Trade", symbol="ARIAUSDT", t=None):
    return {"category": "linear", "symbol": symbol, "execId": f"e{i}",
            "execTime": str(t if t is not None else T0 + i * 1000), "execType": etype,
            "side": side, "execPrice": str(price), "execQty": str(qty),
            "execFee": str(fee), "closedSize": str(closed)}


# Пример из обсуждения: шорт
HISTORY = [
    ex(1, "Sell", "0.30", 100, fee="0.05"),                  # открыли 100 по 0.30
    ex(2, "Buy", "0.40", 50, fee="0.03", closed=50),         # откупили 50 по 0.40
    ex(3, "Sell", "0.40", 50, fee="0.02"),                   # снова продали 50 по 0.40
    ex(4, "Buy", "0.33", 10),                                # лонг другого бота - не шорт
    ex(5, "Sell", "0", 0, fee="0.5", etype="Funding"),       # funding шорта: заплатили 0.5
    ex(6, "Buy", "0", 0, fee="-0.2", etype="Funding"),       # funding лонга - не шорт
    ex(7, "Sell", "0.20", 999, t=T0 - 1000),                 # до даты начала - не считается
]


class FakeHttp:
    def __init__(self, records):
        self.records = records
        self.calls = 0

    def get_executions(self, category, symbol, startTime, endTime, limit, cursor=None):
        self.calls += 1
        lst = [r for r in self.records
               if r["symbol"] == symbol and startTime <= int(r["execTime"]) <= endTime]
        return {"retCode": 0, "result": {"list": lst, "nextPageCursor": None}}


class FakeDriver:
    def __init__(self, records):
        self.http_client = FakeHttp(records)

    def retry_api_call(self, func):
        return func()

    def get_symbol_info(self, symbol):
        return {"result": {"list": [{"lotSizeFilter": {"qtyStep": "1"}}]}}


class FakeProxy:
    def __init__(self, records):
        self.logger = logging.getLogger("test_cashflow")
        self.exchange_driver = FakeDriver(records)
        self.alerts = []

    def telegram_alert(self, key, text, force=False):
        self.alerts.append(text)
        return True


class FakeRecorder:
    enabled = True

    def __init__(self):
        self.listeners, self.enqueued = [], []

    def add_listener(self, cb):
        self.listeners.append(cb)

    def enqueue_records(self, recs):
        self.enqueued += recs


class FakePositions:
    def __init__(self, size):
        self.size = size

    def get_pos(self, symbol, side):
        return {"size": self.size}


def make(records=HISTORY, exchange_qty=100):
    proxy = FakeProxy(records)
    rec = FakeRecorder()
    pos = FakePositions(exchange_qty)
    mng = CashflowMng(proxy, rec, pos, start_thread=False)
    return mng, rec, pos, proxy


def get_ready(mng, side="Sell"):
    for _ in range(200):
        r = mng.get("ARIAUSDT", side, SINCE)
        if r["status"] != "loading":
            return r
        time.sleep(0.01)
    raise AssertionError("не дождались загрузки")


def test_short_example_from_discussion():
    mng, rec, _, _ = make()
    r = get_ready(mng)
    assert r["status"] == "ok"
    assert r["trades_cash"] == pytest.approx(30.0)     # +30 -20 +20
    assert r["fees"] == pytest.approx(-0.10)
    assert r["funding"] == pytest.approx(-0.5)
    assert r["cash"] == pytest.approx(29.4)
    assert r["qty"] == pytest.approx(100)
    assert r["qty_diff"] == 0.0
    # результат шорта при ask = 0.35: 29.4 - 100 * 0.35 = -5.6
    assert r["cash"] - r["qty"] * 0.35 == pytest.approx(-5.6)
    assert len(rec.enqueued) == 6          # в базу ушло всё, что после даты


def test_long_side_separate():
    mng, _, pos, _ = make(exchange_qty=10)
    r = get_ready(mng, side="Buy")
    assert r["qty"] == pytest.approx(10)
    assert r["trades_cash"] == pytest.approx(-3.3)
    assert r["funding"] == pytest.approx(0.2)


def test_ws_and_rest_counted_once():
    mng, rec, pos, _ = make()
    get_ready(mng)
    new = ex(8, "Sell", "0.36", 5, fee="0.01", t=int(time.time() * 1000))
    rec.listeners[0]([new])
    rec.listeners[0]([new])                 # повтор из WebSocket
    pos.size = 105
    r = mng.get("ARIAUSDT", "Sell", SINCE)
    assert r["qty"] == pytest.approx(105)
    assert r["cash"] == pytest.approx(29.4 + 1.8 - 0.01)
    # сверка через REST находит то же исполнение - второй раз не считается
    mng._qty_steps["ARIAUSDT"] = 1
    mng.driver.http_client.records = HISTORY + [new]
    mng._reconcile("ARIAUSDT")
    assert mng.get("ARIAUSDT", "Sell", SINCE)["qty"] == pytest.approx(105)


def test_mismatch_grace_then_status():
    mng, rec, pos, _ = make()
    get_ready(mng)
    pos.size = 103                          # на бирже больше, исполнение не пришло
    r = mng.get("ARIAUSDT", "Sell", SINCE)
    assert r["status"] == "ok"              # короткое расхождение - последние суммы
    assert "ARIAUSDT" in mng._urgent        # внеочередная сверка запрошена
    mng.MISMATCH_GRACE = 0
    r = mng.get("ARIAUSDT", "Sell", SINCE)
    assert r["status"] == "mismatch"
    assert r["qty"] == pytest.approx(100)   # последние правильные суммы
    assert r["exchange_qty"] == pytest.approx(103)
    assert r["qty_diff"] == pytest.approx(-3)
    pos.size = 100                          # расхождение ушло
    assert mng.get("ARIAUSDT", "Sell", SINCE)["status"] == "ok"


def test_noise_below_half_step_is_ok():
    mng, _, pos, _ = make()
    get_ready(mng)
    pos.size = 100.4                        # шаг 1, разница 0.4 < 0.5
    assert mng.get("ARIAUSDT", "Sell", SINCE)["status"] == "ok"


def test_position_not_zero_at_since_is_error():
    records = [ex(1, "Buy", "0.30", 50, closed=50)]   # только откуп - шорт открыт раньше
    mng, _, _, _ = make(records, exchange_qty=0)
    r = get_ready(mng)
    assert r["status"] == "error"
    assert "не была нулевой" in r["message"]


def test_bad_arguments():
    mng, _, _, _ = make()
    assert mng.get("ARIAUSDT", "Short", SINCE)["status"] == "error"
    assert mng.get("ARIAUSDT", "Sell", "01.10.2026")["status"] == "error"
    assert mng.get("ARIAUSDT", "Sell", "2099-01-01")["status"] == "error"


def test_self_trade_both_sides_counted():
    """Самосделка: наш Sell (закрытие лонга) исполнился против нашего Buy
    (закрытие шорта). execId общий, ордера разные - это два исполнения."""
    sell = ex(20, "Sell", "0.36", 1, fee="0.0001", closed=1)
    buy = ex(20, "Buy", "0.36", 1, fee="0.0004", closed=1)
    sell["orderId"], buy["orderId"] = "o-sell", "o-buy"
    mng, rec, pos, _ = make(HISTORY + [sell, buy], exchange_qty=99)
    r = get_ready(mng)                       # шорт: 100 - 1 (Buy закрыл шорт)
    assert r["status"] == "ok"
    assert r["qty"] == pytest.approx(99)
    # повтор той же пары из WebSocket не считается
    rec.listeners[0]([sell, buy])
    assert mng.get("ARIAUSDT", "Sell", SINCE)["qty"] == pytest.approx(99)


def test_funding_long_and_short_same_exec_id():
    """Funding лонга и шорта приходят с одним execId - учитываются оба."""
    f_long = ex(30, "Buy", "0", 0, fee="-0.3", etype="Funding")
    f_short = ex(30, "Sell", "0", 0, fee="0.4", etype="Funding")
    # лонг первым: раньше он «занимал» execId, и funding шорта терялся
    mng, _, _, _ = make(HISTORY + [f_long, f_short])
    r = get_ready(mng)
    assert r["funding"] == pytest.approx(-0.5 - 0.4)
