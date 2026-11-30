"""Тест CashflowMng без биржи и без базы (поддельные REST и база).

Запуск из корня проекта:
    python -m pytest tests/test_cashflow_mng.py -v
"""
import logging
import sys
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]      # prog
sys.path.insert(0, str(ROOT.parent))            # V22: импорты вида prog.xxx

from prog.proxy_server.cashflow_mng import CashflowMng, contribution  # noqa: E402

SINCE = "2026-10-01"
T0 = int(datetime(2026, 10, 1, tzinfo=timezone.utc).timestamp() * 1000)
DAY = 24 * 60 * 60 * 1000


def now_ms():
    return int(time.time() * 1000)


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
        self.calls = []          # (startTime, endTime)
        self.delay = 0.0
        self.fail = False

    def get_executions(self, category, symbol, startTime, endTime, limit, cursor=None):
        if self.fail:
            raise RuntimeError("сеть недоступна")
        self.calls.append((startTime, endTime))
        time.sleep(self.delay)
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
        self.listeners = []

    def add_listener(self, cb):
        self.listeners.append(cb)


class FakeStore:
    """Имитация базы: исполнения по ключу (execId, side) и отметки."""

    def __init__(self):
        self.rows = {}
        self.sync = {}
        self.fail = False

    def get_sync(self, symbol):
        return self.sync.get(symbol)

    def set_sync(self, symbol, from_ms, until_ms):
        self.sync[symbol] = (from_ms, until_ms)

    def insert(self, records):
        if self.fail:
            raise RuntimeError("база недоступна")
        new = 0
        for r in records:
            key = (r["execId"], r.get("side"))
            if key not in self.rows:
                self.rows[key] = r
                new += 1
        return new

    def side_sums(self, symbol, side, from_ms, until_ms):
        s = {"trades_cash": Decimal(0), "fees": Decimal(0),
             "funding": Decimal(0), "qty": Decimal(0)}
        for r in self.rows.values():
            if r["symbol"] == symbol and from_ms <= int(r["execTime"]) <= until_ms:
                c = contribution(r, side)
                if c:
                    s["trades_cash"] += c.trades_cash
                    s["fees"] += c.fees
                    s["funding"] += c.funding
                    s["qty"] += c.qty
        return s


class FakePositions:
    def __init__(self, size):
        self.size = size

    def get_pos(self, symbol, side):
        return {"size": self.size}


def make(records=HISTORY, exchange_qty=100, store=None):
    proxy = FakeProxy(records)
    rec = FakeRecorder()
    pos = FakePositions(exchange_qty)
    store = store or FakeStore()
    mng = CashflowMng(proxy, rec, pos, store=store)
    mng.http = proxy.exchange_driver.http_client
    return mng, rec, pos, store


def get(mng, side="Sell", since=SINCE):
    return mng.get("ARIAUSDT", side, since)


# --- Первый запуск ----------------------------------------------------------

def test_first_load_short_example():
    mng, _, _, store = make()
    r = get(mng)
    assert r["status"] == "ok"
    assert r["trades_cash"] == pytest.approx(30.0)     # +30 -20 +20
    assert r["fees"] == pytest.approx(-0.10)
    assert r["funding"] == pytest.approx(-0.5)
    assert r["cash"] == pytest.approx(29.4)
    assert r["qty"] == pytest.approx(100)
    # результат шорта при ask = 0.35: 29.4 - 100 * 0.35 = -5.6
    assert r["cash"] - r["qty"] * 0.35 == pytest.approx(-5.6)
    assert len(store.rows) == 6                        # в базу - всё, что после даты
    v_from, v_until = store.sync["ARIAUSDT"]
    assert v_from == T0
    assert now_ms() - 70_000 < v_until <= now_ms() - 59_000   # минута на задержку REST


def test_long_side_separate():
    mng, _, _, _ = make(exchange_qty=10)
    r = get(mng, side="Buy")
    assert r["qty"] == pytest.approx(10)
    assert r["trades_cash"] == pytest.approx(-3.3)
    assert r["funding"] == pytest.approx(0.2)


# --- Перезапуск proxy -------------------------------------------------------

def test_restart_uses_db_and_loads_only_downtime():
    mng1, _, _, store = make()
    r1 = get(mng1)
    _, v_until = store.sync["ARIAUSDT"]

    mng2, _, _, _ = make(store=store)                  # «перезапуск»: память пустая
    r2 = get(mng2)
    assert r2["cash"] == pytest.approx(r1["cash"])
    assert r2["qty"] == pytest.approx(r1["qty"])
    # через REST - только от отметки (с запасом 10 минут), а не с даты
    assert mng2.http.calls
    assert min(c[0] for c in mng2.http.calls) >= v_until - 10 * 60 * 1000


def test_since_earlier_than_verified_loads_only_start():
    early = ex(90, "Sell", "0.25", 20, t=T0 - 5 * DAY)     # шорт открыт и закрыт до 1.10
    close = ex(91, "Buy", "0.25", 20, closed=20, t=T0 - 4 * DAY)
    records = HISTORY[:-1] + [early, close]
    mng1, _, _, store = make(records)
    get(mng1)                                             # проверено с 2026-10-01

    mng2, _, _, _ = make(records, store=store)
    r = get(mng2, since="2026-09-20")
    start_new = T0 - 11 * DAY
    assert store.sync["ARIAUSDT"][0] == start_new          # отметка сдвинута в начало
    first = min(mng2.http.calls)
    assert first[0] == start_new and first[1] <= T0        # догружено только начало
    assert r["status"] == "ok"
    assert r["qty"] == pytest.approx(100)


# --- WebSocket и повторы -----------------------------------------------------

def test_ws_and_reconcile_counted_once():
    mng, rec, pos, _ = make()
    get(mng)
    new = ex(8, "Sell", "0.36", 5, fee="0.01", t=now_ms())
    rec.listeners[0]([new])
    rec.listeners[0]([new])                 # повтор из WebSocket
    pos.size = 105
    r = get(mng)
    assert r["qty"] == pytest.approx(105)
    assert r["cash"] == pytest.approx(29.4 + 1.8 - 0.01)
    # сверка через REST находит то же исполнение - второй раз не считается
    mng.http.records = HISTORY + [new]
    mng._next_reconcile["ARIAUSDT"] = 0
    assert get(mng)["qty"] == pytest.approx(105)


def test_execution_inside_base_not_counted_twice():
    """Исполнение из проверенного периода уже в базовой сумме - WebSocket его не добавит."""
    mng, rec, _, _ = make()
    get(mng)
    rec.listeners[0]([HISTORY[0]])          # старое исполнение пришло ещё раз
    assert get(mng)["qty"] == pytest.approx(100)


def test_ws_during_load_is_kept():
    mng, rec, pos, _ = make()
    mng.http.delay = 0.1
    new = ex(8, "Sell", "0.36", 5, t=now_ms() + 1000)
    t = threading.Thread(target=lambda: get(mng))
    t.start()
    time.sleep(0.05)
    rec.listeners[0]([new])                 # пришло во время загрузки
    t.join()
    pos.size = 105
    assert get(mng)["qty"] == pytest.approx(105)


# --- Сверки ------------------------------------------------------------------

def test_planned_reconcile_inside_request():
    mng, _, _, _ = make()
    get(mng)
    calls = len(mng.http.calls)
    get(mng)
    assert len(mng.http.calls) == calls     # рано - сверки нет
    mng._next_reconcile["ARIAUSDT"] = 0
    get(mng)
    assert len(mng.http.calls) > calls      # пора - сверка прямо в запросе


def test_reconcile_failure_is_not_error():
    mng, _, _, _ = make()
    get(mng)
    mng.http.fail = True
    mng._next_reconcile["ARIAUSDT"] = 0
    r = get(mng)
    assert r["status"] == "ok"
    assert mng._next_reconcile["ARIAUSDT"] - time.time() == pytest.approx(60, abs=2)


def test_mismatch_grace_then_status_and_urgent_reconcile():
    mng, _, pos, _ = make()
    get(mng)
    pos.size = 103                          # на бирже больше, исполнение не пришло
    r = get(mng)
    assert r["status"] == "ok"              # короткое расхождение - последние суммы
    assert "ARIAUSDT" in mng._urgent        # внеочередная сверка запрошена
    calls = len(mng.http.calls)
    mng.MISMATCH_GRACE = 0
    r = get(mng)                            # сверка прошла прямо в этом запросе
    assert len(mng.http.calls) > calls
    assert r["status"] == "mismatch"
    assert r["qty"] == pytest.approx(100)   # последние правильные суммы
    assert r["exchange_qty"] == pytest.approx(103)
    assert r["qty_diff"] == pytest.approx(-3)
    pos.size = 100
    assert get(mng)["status"] == "ok"


def test_noise_below_half_step_is_ok():
    mng, _, pos, _ = make()
    get(mng)
    pos.size = 100.4                        # шаг 1, разница 0.4 < 0.5
    assert get(mng)["status"] == "ok"


# --- Самосделки и funding ----------------------------------------------------

def test_self_trade_both_sides_counted():
    sell = ex(20, "Sell", "0.36", 1, fee="0.0001", closed=1)
    buy = ex(20, "Buy", "0.36", 1, fee="0.0004", closed=1)
    mng, _, _, _ = make(HISTORY + [sell, buy], exchange_qty=99)
    r = get(mng)                            # шорт: 100 - 1 (Buy закрыл шорт)
    assert r["status"] == "ok"
    assert r["qty"] == pytest.approx(99)


def test_funding_long_and_short_same_exec_id():
    f_long = ex(30, "Buy", "0", 0, fee="-0.3", etype="Funding")
    f_short = ex(30, "Sell", "0", 0, fee="0.4", etype="Funding")
    mng, _, _, _ = make(HISTORY + [f_long, f_short])
    assert get(mng)["funding"] == pytest.approx(-0.5 - 0.4)


# --- Одновременные запросы и ошибки -----------------------------------------

def test_concurrent_requests_single_load():
    mng, _, _, _ = make()
    mng.http.delay = 0.05
    results = []
    threads = [threading.Thread(target=lambda: results.append(get(mng))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    calls_two = len(mng.http.calls)

    mng2, _, _, _ = make()
    get(mng2)
    assert [r["status"] for r in results] == ["ok", "ok"]
    assert results[0]["cash"] == results[1]["cash"]
    assert calls_two == len(mng2.http.calls)    # вторая загрузка не запускалась


def test_db_error_gives_error_and_no_sync():
    mng, _, _, store = make()
    store.fail = True
    r = get(mng)
    assert r["status"] == "error"
    assert "запись в базу" in r["message"]
    assert "ARIAUSDT" not in store.sync      # отметка не поставлена


def test_position_not_zero_at_since_is_error():
    records = [ex(1, "Buy", "0.30", 50, closed=50)]   # только откуп - шорт открыт раньше
    mng, _, _, _ = make(records, exchange_qty=0)
    r = get(mng)
    assert r["status"] == "error"
    assert "не была нулевой" in r["message"]


def test_bad_arguments():
    mng, _, _, _ = make()
    assert mng.get("ARIAUSDT", "Short", SINCE)["status"] == "error"
    assert mng.get("ARIAUSDT", "Sell", "01.10.2026")["status"] == "error"
    assert mng.get("ARIAUSDT", "Sell", "2099-01-01")["status"] == "error"
