"""Тест ExecutionRecorder без биржи и без базы.

Запуск из корня проекта:
    python -m pytest tests/test_execution_recorder.py -v
"""
import logging
import time

from proxy_server.execution_recorder import (
    COLUMNS,
    ExecutionRecorder,
    rows_from_ws_message,
)

# Пример сообщения приватного потока execution (формат Bybit v5)
WS_MSG = {
    "topic": "execution",
    "creationTime": 1764500000000,
    "data": [
        {
            "category": "linear", "symbol": "ARIAUSDT", "execId": "e-1",
            "execTime": "1764500000000", "execType": "Trade", "side": "Buy",
            "execPrice": "0.34481", "execQty": "2", "execValue": "0.68962",
            "execFee": "0.00037929", "feeRate": "0.00055", "isMaker": False,
            "orderId": "o-1", "orderLinkId": "", "orderType": "Market",
            "closedSize": "2",
        },
        {   # опцион - не пишем
            "category": "option", "symbol": "BTC-1DEC26-90000-C", "execId": "e-2",
            "execTime": "1764500000000", "execType": "Trade", "side": "Buy",
        },
    ],
}


class FakeProxy:
    def __init__(self):
        self.logger = logging.getLogger("test_exec_recorder")
        self.alerts = []

    def telegram_alert(self, key, text, force=False):
        self.alerts.append(text)
        return True


class FakeWriter:
    """Имитирует базу: помнит exec_id, умеет «падать» заданное число раз."""

    def __init__(self, fail_times=0):
        self.ids = set()
        self.calls = 0
        self.fail_times = fail_times

    def insert(self, rows):
        self.calls += 1
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("база недоступна")
        new = [r[0] for r in rows if r[0] not in self.ids]
        self.ids.update(new)
        return new

    def close(self):
        pass


def _wait(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_parse_ws_message():
    rows = rows_from_ws_message(WS_MSG)
    assert len(rows) == 1                       # опцион отброшен
    row = dict(zip(COLUMNS, rows[0]))
    assert row["exec_id"] == "e-1"
    assert row["symbol"] == "ARIAUSDT"
    assert row["side"] == "Buy"
    assert row["exec_qty"] == "2"
    assert row["closed_size"] == "2"
    assert row["order_link_id"] is None         # пустая строка -> NULL
    assert row["is_maker"] is False
    assert row["exec_time"].year == 2025 or row["exec_time"].year == 2026


def test_write_and_duplicates():
    writer = FakeWriter()
    rec = ExecutionRecorder(FakeProxy(), writer=writer, start_ws=False)
    try:
        rec.on_ws_message(WS_MSG)
        rec.on_ws_message(WS_MSG)               # то же исполнение второй раз
        assert _wait(lambda: rec.inserted + rec.duplicates == 2)
        assert rec.received == 2
        assert rec.inserted == 1
        assert rec.duplicates == 1
        assert writer.ids == {"e-1"}
    finally:
        rec.stop()


def test_db_error_does_not_lose_data():
    writer = FakeWriter(fail_times=2)
    rec = ExecutionRecorder(FakeProxy(), writer=writer, start_ws=False)
    rec.RETRY_DELAY = 0.1
    try:
        rec.on_ws_message(WS_MSG)
        assert _wait(lambda: rec.inserted == 1)
        assert writer.calls == 3                # 2 неудачи + успешная запись
        assert rec.last_error is None
    finally:
        rec.stop()


def test_disabled_without_writer():
    rec = ExecutionRecorder(FakeProxy(), writer=None, start_ws=False)
    rec.on_ws_message(WS_MSG)                   # не падает, ничего не делает
    assert rec.enabled is False
    rec.stop()


def test_self_trade_two_rows():
    """Самосделка: один execId, разные orderId - в базу идут обе строки."""
    import copy
    msg = copy.deepcopy(WS_MSG)
    other = copy.deepcopy(msg["data"][0])
    other["orderId"], other["side"] = "o-2", "Sell"
    msg["data"] = [msg["data"][0], other]
    writer = FakeWriterByOrder()
    rec = ExecutionRecorder(FakeProxy(), writer=writer, start_ws=False)
    try:
        rec.on_ws_message(msg)
        assert _wait(lambda: rec.inserted == 2)
    finally:
        rec.stop()


class FakeWriterByOrder(FakeWriter):
    def insert(self, rows):
        idx = COLUMNS.index("order_id")
        new = [r for r in rows if (r[0], r[idx]) not in self.ids]
        self.ids.update((r[0], r[idx]) for r in new)
        return [r[0] for r in new]
