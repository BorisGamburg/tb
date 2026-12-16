"""
Бухгалтер и Хранитель даты: закрытая прибыль и незакрытые лоты для
компенсации. Биржа, база и прокси - подставные.
"""
import logging
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_server.bookkeeper import CHECK_ATTEMPTS, Bookkeeper
from api_server.config_shelf import ConfigShelf
from api_server.librarian import Librarian
from api_server.timekeeper import Timekeeper
from common.closed_lots.lot_matcher import (
    COMP_LINK_PREFIX,
    compensation_order,
    match_lots,
)

logger = logging.getLogger(__name__)
D = Decimal
T0 = datetime(2026, 10, 2, tzinfo=timezone.utc)


def ex(i, side, price, qty, fee="0", link=None):
    return {"exec_id": f"e{i}", "exec_time": T0 + timedelta(minutes=i), "side": side,
            "price": D(str(price)), "qty": D(str(qty)), "fee": D(fee), "link": link}


# Шорт: 100@1, 100@2, 100@5; сетка закрыла верхний лот по 3 (+200),
# компенсация закрыла 50 нижних по 3 (-100). Остались 50@1 и 100@2.
SHORT = [
    ex(1, "Sell", 1, 100, fee="1"), ex(2, "Sell", 2, 100, fee="1"),
    ex(3, "Sell", 5, 100, fee="1"), ex(4, "Buy", 3, 100, fee="1"),
    ex(5, "Buy", 3, 50, fee="1", link="comp-1"),
]
# Лонг: 10@4, 10@3; открыт целиком
LONG = [ex(6, "Buy", 4, 10), ex(7, "Buy", 3, 10)]


# --- Порядок лотов ----------------------------------------------------------

def check_order(execs, direction, close_side, close_price):
    """Порядок списка = порядок, в котором лоты реально спишет компенсация."""
    _, lots = match_lots(execs, direction=direction)
    expected = [lot["exec_id"] for lot in compensation_order(lots, direction)]
    total = sum(lot["qty"] for lot in lots)
    comp = ex(99, close_side, close_price, total, link=COMP_LINK_PREFIX + "9")
    closed, left = match_lots(execs + [comp], direction=direction)
    assert [c["open_exec_id"] for c in closed] == expected and not left
    return expected


def test_order_is_the_order_of_compensation():
    prices = [5, 2, 7, 2, 9, 1, 7]
    sells = [ex(i, "Sell", p, 10) for i, p in enumerate(prices)]
    assert check_order(sells, "Short", "Buy", 10) == ["e5", "e3", "e1", "e0", "e6", "e2", "e4"]
    buys = [ex(i, "Buy", p, 10) for i, p in enumerate(prices)]
    assert check_order(buys, "Long", "Sell", 1) == ["e4", "e6", "e2", "e0", "e3", "e1", "e5"]


# --- Дата -------------------------------------------------------------------

def make_timekeeper(tmp_path, configs):
    folder = tmp_path / "ARIAUSDT"
    folder.mkdir()
    for name, text in configs.items():
        (folder / f"{name}.yaml").write_text(text, encoding="utf-8")
    return Timekeeper(ConfigShelf(tmp_path), Librarian(tmp_path))


def test_since_from_hedge_config(tmp_path):
    keeper = make_timekeeper(tmp_path, {
        "grid": "strategy: grid_mtf\n",
        "hedge_a": "strategy: hedge_3\ncashflow_since: '2026-10-01'\n",
        "hedge_b": "strategy: hedge_3\ncashflow_since: 2026-10-01\n",  # без кавычек
    })
    assert keeper.since("ARIAUSDT") == ("2026-10-01", None)


def test_since_refusals(tmp_path):
    for i, (configs, reason) in enumerate([
        ({"grid": "strategy: grid_mtf\n"}, "no Hedge 3"),
        ({"a": "strategy: hedge_3\ncashflow_since: '2026-10-01'\n",
          "b": "strategy: hedge_3\ncashflow_since: '2026-11-01'\n"}, "different"),
        ({"a": "strategy: hedge_3\n"}, "no valid cashflow_since"),
        ({"a": ""}, "unreadable"),
    ]):
        root = tmp_path / str(i)
        root.mkdir()
        since, error = make_timekeeper(root, configs).since("ARIAUSDT")
        assert since is None and reason in error


# --- Расчёт -----------------------------------------------------------------

class FixedDate:
    def since(self, symbol):
        return "2026-10-01", None


class FakeProxy:
    def __init__(self, short=150, long=20, status="ok", error=None):
        self.qty = {"Sell": short, "Buy": long}
        self.status, self.error, self.calls = status, error, []

    def get_side_cashflow(self, symbol, side, since):
        self.calls.append((symbol, side, since))
        if self.error:
            raise TimeoutError(self.error)
        if self.status == "error":
            return {"status": "error", "message": "нет базы"}
        return {"status": self.status, "exchange_qty": float(self.qty[side])}


def make(proxy=None, short=SHORT, long=LONG, **kw):
    """short может быть функцией: данные меняются от попытки к попытке."""
    def load_execs(dsn, table, symbol, direction, since):
        assert since == datetime(2026, 10, 1, tzinfo=timezone.utc)
        rows = {"Short": short, "Long": long}[direction]
        return rows() if callable(rows) else rows

    args = dict(
        timekeeper=FixedDate(), proxy_driver=proxy or FakeProxy(), dsn="dsn", logger=logger,
        load_execs=load_execs,
        load_funding=lambda d, t, s, direction, since: {"Short": D(5), "Long": D(-2)}[direction],
        fetch_ticker=lambda symbol: {"lastPrice": D(3)},
        sleep=lambda sec: None)
    args.update(kw)
    return Bookkeeper(**args)


def test_profit():
    rep = make().report("ARIAUSDT")
    assert rep["ok"] and rep["since"] == "2026-10-01" and rep["price"] == 3
    # Комиссии закрытого: верхний лот 1+1, компенсация 0.5 (половина входа) + 1
    assert rep["profit"]["Short"] == {
        "gross": 100, "fees": -3.5, "net": 96.5, "funding": 5, "available": 101.5}
    assert rep["profit"]["Long"] == {
        "gross": 0, "fees": 0, "net": 0, "funding": -2, "available": -2}
    assert rep["profit"]["Total"] == {
        "gross": 100, "fees": -3.5, "net": 96.5, "funding": 3, "available": 99.5}


def test_open_lots_with_running_total():
    rep = make().report("ARIAUSDT")
    short = rep["open"]["Short"]
    assert [(x["price"], x["qty"], x["pnl"], x["total_qty"], x["total_pnl"])
            for x in short["lots"]] == [(1, 50, -100, 50, -100), (2, 100, -100, 150, -200)]
    assert short["qty"] == 150 and short["pnl"] == -200 and short["matched"]
    long = rep["open"]["Long"]
    assert [x["price"] for x in long["lots"]] == [4, 3]
    assert long["pnl"] == -10 and long["matched"]


def test_empty_sides():
    rep = make(FakeProxy(0, 0), short=[], long=[]).report("ARIAUSDT")
    assert rep["ok"] and rep["open"]["Short"]["lots"] == [] and rep["open"]["Short"]["matched"]


def test_waits_for_fresh_execution():
    answers = [SHORT[:4], SHORT]  # исполнение компенсации дошло до базы не сразу
    rep = make(short=lambda: answers.pop(0)).report("ARIAUSDT")
    assert rep["open"]["Short"]["matched"] and answers == []


def test_mismatch_is_reported():
    proxy = FakeProxy(short=140, status="mismatch")
    rep = make(proxy).report("ARIAUSDT")
    assert rep["ok"] and rep["open"]["Short"]["matched"] is False
    assert rep["open"]["Short"]["exchange_qty"] == 140 and rep["open"]["Long"]["matched"]
    assert len(proxy.calls) == 2 * CHECK_ATTEMPTS


def test_refusals_are_answers_not_exceptions():
    def broken(*a):
        raise RuntimeError("нет соединения")

    for keeper, reason in [
        (make(dsn=None), "PG_DSN"),
        (make(fetch_ticker=lambda s: None), "no price"),
        (make(FakeProxy(status="error")), "нет базы"),
        (make(FakeProxy(error="proxy молчит")), "proxy молчит"),
        (make(load_execs=broken), "нет соединения"),
        (make(short=[ex(1, "Buy", 3, 10)]), "без открытого лота"),
    ]:
        rep = keeper.report("ARIAUSDT")
        assert rep["ok"] is False and reason in rep["error"]


def test_api_endpoint():
    from fastapi.testclient import TestClient
    from api_server.api_app import create_app

    class Shelf:
        def bot_configs(self, symbol):
            return [] if symbol == "ARIAUSDT" else None

    class Roster:
        shelf = Shelf()

    client = TestClient(create_app(Roster(), None, None, None, None, None, None, None, make()))
    r = client.get("/symbols/ARIAUSDT/compensation")
    assert r.status_code == 200 and r.json()["profit"]["Total"]["available"] == 99.5
    assert client.get("/symbols/NOPEUSDT/compensation").status_code == 404
