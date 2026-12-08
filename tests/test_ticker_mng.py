"""Тест TickerManager без биржи: одновременные запросы нового тикера.

Запуск из корня проекта:
    python -m pytest tests/test_ticker_mng.py -v
"""
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]      # prog
sys.path.insert(0, str(ROOT.parent))            # V22: импорты вида prog.xxx

import prog.proxy_server.ticker_mng as tm       # noqa: E402


class FakeWS:
    """Вместо WebSocket Bybit: первая цена приходит через delay секунд."""

    def __init__(self, testnet=False):
        self.callback = None
        self.subscribe_calls = 0
        self.fail_first = False
        self.delay = 0.3

    def set_callback(self, cb):
        self.callback = cb

    def subscribe_ticker(self, symbol):
        self.subscribe_calls += 1
        if self.fail_first and self.subscribe_calls == 1:
            raise RuntimeError("биржа не ответила")

        def push():
            time.sleep(self.delay)
            self.callback(symbol=symbol, bid=1.0, ask=1.1, last=1.05)
        threading.Thread(target=push, daemon=True).start()

    def unsubscribe_ticker(self, symbol, timeout=5.0):
        return True


def make_manager(monkeypatch):
    monkeypatch.setattr(tm, "BybitWS", FakeWS)
    return tm.TickerManager(gc_interval=3600)


def run_parallel(mng, n=5):
    results, errors = [], []

    def worker():
        try:
            results.append(mng.get("ARIAUSDT"))
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results, errors


def test_parallel_requests_wait_instead_of_error(monkeypatch):
    """5 ботов одновременно спрашивают новый тикер: все получают цену,
    подписка выполняется один раз."""
    mng = make_manager(monkeypatch)
    results, errors = run_parallel(mng)
    assert errors == []
    assert len(results) == 5
    assert all(r["bid"] == 1.0 and r["ask"] == 1.1 for r in results)
    assert mng.websocket.subscribe_calls == 1
    mng.stop()


def test_failed_subscription_is_retried_by_waiting_request(monkeypatch):
    """Первая подписка упала: первый запрос получает ошибку,
    ожидающие запросы подписываются заново и получают цену."""
    mng = make_manager(monkeypatch)
    mng.websocket.fail_first = True
    results, errors = run_parallel(mng)
    assert len(errors) <= 1
    assert len(results) + len(errors) == 5
    assert len(results) >= 4
    mng.stop()


def test_timeout_when_subscription_hangs(monkeypatch):
    """Подписка зависла дольше BUSY_WAIT_TIMEOUT: ожидающий запрос
    получает TimeoutError, а не вечное ожидание."""
    mng = make_manager(monkeypatch)
    mng.BUSY_WAIT_TIMEOUT = 0.5
    entry = mng._get_entry("ARIAUSDT")
    entry.state = tm.SubscriptionState.SUBSCRIBING    # «кто-то подписывается»
    start = time.time()
    try:
        mng.get("ARIAUSDT")
    except TimeoutError:
        pass
    else:
        raise AssertionError("ожидался TimeoutError")
    assert time.time() - start < 2
    mng.stop()
