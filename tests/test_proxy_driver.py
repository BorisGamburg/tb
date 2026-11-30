"""Тест ProxyDriver: свой тайм-аут и одна попытка для get_side_cashflow.

Запуск из корня проекта:
    python -m pytest tests/test_proxy_driver.py -v
"""
import logging
import sys
from pathlib import Path

import pytest
import zmq

ROOT = Path(__file__).resolve().parents[1]      # prog
sys.path.insert(0, str(ROOT.parent))            # V22: импорты вида prog.xxx

from prog.proxy_server.proxy_driver import ProxyDriver   # noqa: E402


class FakeTransport:
    """Вместо ZMQ: всегда тайм-аут, запоминает тайм-ауты запросов."""

    def __init__(self):
        self.timeouts = []

    def request(self, payload, timeout_ms=None):
        self.timeouts.append(timeout_ms)
        raise zmq.Again()

    def disconnect(self):
        pass


def make_driver(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    drv = ProxyDriver(logger=logging.getLogger("test_proxy_driver"))
    drv.runner.transport = FakeTransport()
    return drv


def test_cashflow_single_long_attempt(monkeypatch):
    drv = make_driver(monkeypatch)
    with pytest.raises(TimeoutError):
        drv.get_side_cashflow("ARIAUSDT", "Sell", "2026-10-01")
    assert drv.runner.transport.timeouts == [10 * 60 * 1000]   # одна попытка, 10 минут


def test_other_calls_unchanged(monkeypatch):
    drv = make_driver(monkeypatch)
    drv.get_balance()                       # после 3 тайм-аутов - прежнее поведение
    assert drv.runner.transport.timeouts == [None, None, None]  # 3 попытки, 30 с
