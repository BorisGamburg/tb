"""Тикеры без биржи: коровник (Cowshed), сторож (Watchman), доярки
(Milkmaid) и TickerManager на фейковом WebSocket.

Запуск из корня проекта:
    python -m pytest tests/test_ticker_mng.py -v
"""
import logging
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]      # prog
sys.path.insert(0, str(ROOT.parent))            # V22: импорты вида prog.xxx

import prog.proxy_server.cowshed as cs          # noqa: E402
import prog.proxy_server.milkmaid as mm         # noqa: E402
import prog.proxy_server.ticker_mng as tm       # noqa: E402
import prog.proxy_server.watchman as wm         # noqa: E402

LOG = logging.getLogger("test_ticker")


class FakeCow:
    """Вместо WebSocket pybit. На подписку сразу присылает снимок
    (mute=True - не присылает ничего)."""

    made = []

    def __init__(self, mute=False):
        self.mute = mute
        self.connected = True
        self.topics = {}
        self.exited = False
        self.subscribe_calls = 0
        FakeCow.made.append(self)

    def is_connected(self):
        return self.connected

    def ticker_stream(self, symbol, callback):
        topic = f"tickers.{symbol}"
        if topic in self.topics:
            raise Exception(f"You have already subscribed to this topic: {topic}")
        self.subscribe_calls += 1
        self.topics[topic] = callback
        if not self.mute:
            self.push(symbol, 1.0)

    def push(self, symbol, bid):
        callback = self.topics.get(f"tickers.{symbol}")
        if callback:
            callback({"data": {
                "symbol": symbol,
                "bid1Price": str(bid),
                "ask1Price": str(bid + 0.1),
                "lastPrice": str(bid + 0.05),
            }})

    def unsubscribe(self, topic):
        self.topics.pop(topic, None)

    def get_subscription_topics(self):
        return list(self.topics)

    def exit(self):
        self.exited = True


@pytest.fixture(autouse=True)
def fast_timings(monkeypatch):
    FakeCow.made = []
    monkeypatch.setattr(wm.Watchman, "WATCH_INTERVAL", 0.05)
    monkeypatch.setattr(wm.Watchman, "SILENCE_LIMIT", 0.4)
    monkeypatch.setattr(mm.Milkmaid, "FIRST_MILK_TIMEOUT", 0.2)
    monkeypatch.setattr(mm.Milkmaid, "STALE_MILK_LIMIT", 0.3)
    monkeypatch.setattr(mm.Milkmaid, "RETRY_PAUSE", 0.01)
    monkeypatch.setattr(mm.Milkmaid, "BUSY_WAIT_TIMEOUT", 2.0)


def last_cow():
    return FakeCow.made[-1]


def wait_until(condition, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


# ---------------------------------------------------------------- коровник


def test_cowshed_subscribe_pours_milk_into_bucket():
    cowshed = cs.Cowshed(LOG, FakeCow)
    milk = []

    assert cowshed.subscribe("BEAM", lambda b, a, l: milk.append(b)) == 0
    last_cow().push("BEAM", 2.0)

    assert milk == [1.0, 2.0]
    assert cowshed.buckets_count() == 1
    cowshed.close()


def test_cowshed_double_subscribe_refused():
    """subscribe не трогает существующую подписку."""
    cowshed = cs.Cowshed(LOG, FakeCow)
    cowshed.subscribe("BEAM", lambda *a: None)

    with pytest.raises(cs.CowshedError, match="уже подписан"):
        cowshed.subscribe("BEAM", lambda *a: None)

    # Переподписка - отписка, потом подписка
    assert cowshed.unsubscribe("BEAM")
    cowshed.subscribe("BEAM", lambda *a: None)
    cowshed.close()


def test_cowshed_refuses_when_cow_not_connected():
    """pybit ждал бы подключения вечно - коровник отказывает сразу."""
    cowshed = cs.Cowshed(LOG, FakeCow)
    last_cow().connected = False

    with pytest.raises(cs.CowshedError, match="не подключена"):
        cowshed.subscribe("BEAM", lambda *a: None)
    assert cowshed.buckets_count() == 0
    cowshed.close()


def test_cowshed_replace_cow_drops_old_milk():
    cowshed = cs.Cowshed(LOG, FakeCow)
    milk = []
    cowshed.subscribe("BEAM", lambda b, a, l: milk.append(b))
    old = last_cow()

    assert cowshed.replace_cow() == 1
    assert old.exited
    assert cowshed.buckets_count() == 0      # у новой коровы вёдер нет

    old.push("BEAM", 9.0)                    # молоко старой коровы
    assert milk == [1.0]
    cowshed.close()


# ---------------------------------------------------------------- сторож


def test_watchman_keeps_cow_that_gives_milk():
    cowshed = cs.Cowshed(LOG, FakeCow)
    watchman = wm.Watchman(cowshed, LOG, lambda k, t: True)
    cowshed.subscribe("BEAM", lambda *a: None)

    for _ in range(10):
        last_cow().push("BEAM", 2.0)
        time.sleep(0.06)

    assert cowshed.cow_number == 0
    watchman.stop()
    cowshed.close()


def test_watchman_ignores_silence_without_buckets():
    cowshed = cs.Cowshed(LOG, FakeCow)
    watchman = wm.Watchman(cowshed, LOG, lambda k, t: True)

    time.sleep(0.6)

    assert cowshed.cow_number == 0
    watchman.stop()
    cowshed.close()


def test_watchman_replaces_silent_cow_and_reports():
    alerts = []
    cowshed = cs.Cowshed(LOG, FakeCow)
    watchman = wm.Watchman(cowshed, LOG, lambda k, t: alerts.append(k) or True)
    cowshed.subscribe("BEAM", lambda *a: None)

    assert wait_until(lambda: cowshed.cow_number >= 1)
    assert "ticker_ws_dead" in alerts

    # Доярка подписалась у новой коровы - молоко пошло - «снова работает»
    cowshed.subscribe("BEAM", lambda *a: None)
    assert wait_until(lambda: "ticker_ws_ok" in alerts)
    watchman.stop()
    cowshed.close()


def test_watchman_retries_failed_replacement():
    alerts = []
    attempts = {"n": 0}

    def create_cow():
        attempts["n"] += 1
        if attempts["n"] == 2:                    # первая замена не удалась
            raise RuntimeError("bybit down")
        return FakeCow()

    cowshed = cs.Cowshed(LOG, create_cow)
    watchman = wm.Watchman(cowshed, LOG, lambda k, t: alerts.append(k) or True)
    cowshed.subscribe("BEAM", lambda *a: None)

    assert wait_until(lambda: cowshed.has_cow() and cowshed.cow_number >= 2)
    assert "ticker_ws_fail" in alerts
    watchman.stop()
    cowshed.close()


# ---------------------------------------------------------------- доярка


def test_milkmaid_subscribes_once_for_parallel_requests():
    """5 ботов одновременно спрашивают новый символ: все получают цену,
    подписка одна."""
    cowshed = cs.Cowshed(LOG, FakeCow)
    milkmaid = mm.Milkmaid("ARIA", cowshed, LOG)
    results, errors = [], []

    def worker():
        try:
            results.append(milkmaid.get())
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert all(r["bid"] == 1.0 and r["ask"] == 1.1 for r in results)
    assert last_cow().subscribe_calls == 1
    cowshed.close()


def test_milkmaid_resubscribes_stale_symbol_on_same_cow():
    cowshed = cs.Cowshed(LOG, FakeCow)
    milkmaid = mm.Milkmaid("BEAM", cowshed, LOG)
    milkmaid.get()
    last_cow().push("BEAM", 2.0)
    assert milkmaid.get()["bid"] == 2.0

    time.sleep(0.4)                         # молоко замёрзло

    assert milkmaid.get()["bid"] == 1.0     # свежий снимок после переподписки
    assert last_cow().subscribe_calls == 2
    assert milkmaid.cow_number == 0
    cowshed.close()


def test_milkmaid_moves_to_new_cow():
    cowshed = cs.Cowshed(LOG, FakeCow)
    milkmaid = mm.Milkmaid("BEAM", cowshed, LOG)
    milkmaid.get()

    cowshed.replace_cow()
    milkmaid.get()

    assert milkmaid.cow_number == 1
    assert last_cow().subscribe_calls == 1
    cowshed.close()


def test_milkmaid_error_when_no_milk_and_bucket_removed():
    cowshed = cs.Cowshed(LOG, lambda: FakeCow(mute=True))
    milkmaid = mm.Milkmaid("X", cowshed, LOG)

    with pytest.raises(mm.MilkmaidError, match="3 попытки"):
        milkmaid.get()

    assert milkmaid.state == mm.MilkmaidState.UNSUBSCRIBED
    assert cowshed.buckets_count() == 0     # коровник не ждёт молока по X
    cowshed.close()


def test_milkmaid_unsubscribe_only_when_subscribed():
    cowshed = cs.Cowshed(LOG, FakeCow)
    milkmaid = mm.Milkmaid("BEAM", cowshed, LOG)

    assert not milkmaid.unsubscribe()       # ещё не подписана
    milkmaid.get()
    assert milkmaid.unsubscribe()
    assert milkmaid.state == mm.MilkmaidState.UNSUBSCRIBED
    assert cowshed.buckets_count() == 0
    cowshed.close()


# ---------------------------------------------------------------- менеджер


def test_manager_end_to_end(monkeypatch):
    monkeypatch.setattr(tm, "Cowshed", lambda logger: cs.Cowshed(logger, FakeCow))
    monkeypatch.setattr(tm.TickerManager, "GC_INTERVAL", 0.05)
    monkeypatch.setattr(tm.TickerManager, "IDLE_TIMEOUT", 0.2)

    mng = tm.TickerManager(LOG, lambda k, t: True)

    ticker = mng.get("BEAMUSDT")
    assert ticker["symbol"] == "BEAMUSDT" and ticker["bid"] == 1.0
    assert mng.connection.buckets_count() == 1

    # Никто не спрашивает - сборщик мусора отписывает
    assert wait_until(lambda: mng.connection.buckets_count() == 0)

    # Следующий запрос подписывает снова
    assert mng.get("BEAMUSDT")["bid"] == 1.0
    mng.stop()
