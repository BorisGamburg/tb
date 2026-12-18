"""
Оценщик: позиции сторон символа по кэшфлоу для графика. Proxy и биржа -
подставные.
"""
import logging
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_server.appraiser import Appraiser

LOG = logging.getLogger("test")
D = Decimal


def cf(cash, qty, status="ok", trades_cash=None, fees=0.0, funding=0.0, **kw):
    """Ответ proxy get_side_cashflow."""
    row = {"status": status, "message": "", "cash": cash, "qty": qty,
           "trades_cash": cash if trades_cash is None else trades_cash,
           "fees": fees, "funding": funding, "exchange_qty": qty, "qty_diff": 0.0}
    row.update(kw)
    return row


class FakeProxy:
    def __init__(self, sides):
        self.sides, self.calls = sides, []

    def get_side_cashflow(self, symbol, side, since):
        self.calls.append((symbol, side, since))
        answer = self.sides[side]
        if isinstance(answer, Exception):
            raise answer
        return answer


class FixedDate:
    def __init__(self, since="2026-10-01", error=None):
        self.result = (None, error) if error else (since, None)

    def since(self, symbol):
        return self.result


TICKER = {"lastPrice": D("2.05"), "markPrice": D("2.05"),
          "bid1Price": D("2.0"), "ask1Price": D("2.1")}


def make(short, long, timekeeper=None, ticker=TICKER):
    proxy = FakeProxy({"Sell": short, "Buy": long})
    appraiser = Appraiser(timekeeper or FixedDate(), proxy, LOG,
                          fetch_ticker=lambda symbol: ticker)
    return appraiser, proxy


def test_short_and_long_breakeven_and_pnl():
    # Шорт: продал 100@2 и 100@3 (+500), откупил 50@4 (-200), комиссии -1,
    # funding +0.5 -> cash 299.5 на 150. Лонг: купил 10@4 -> cash -40 на 10.
    short = cf(299.5, 150, trades_cash=300, fees=-1, funding=0.5)
    appraiser, proxy = make(short, cf(-40, 10))
    rep = appraiser.report("ARIAUSDT")

    assert rep["ok"] and rep["since"] == "2026-10-01"
    assert (rep["bid"], rep["ask"], rep["last"]) == (2.0, 2.1, 2.05)
    assert proxy.calls == [("ARIAUSDT", "Sell", "2026-10-01"),
                           ("ARIAUSDT", "Buy", "2026-10-01")]

    s = rep["positions"]["Short"]
    assert s["status"] == "ok" and s["breakeven_kind"] == "price"
    assert s["breakeven"] == num(299.5 / 150)          # 1.99666...
    assert s["close_price"] == 2.1                      # шорт закрывается по ask
    assert s["pnl"] == -15.5                            # 299.5 - 150 * 2.1
    assert (s["trades_cash"], s["fees"], s["funding"]) == (300, -1, 0.5)

    lng = rep["positions"]["Long"]
    assert lng["breakeven"] == 4.0 and lng["breakeven_kind"] == "price"
    assert lng["close_price"] == 2.0                    # лонг закрывается по bid
    assert lng["pnl"] == -20.0                          # -40 + 10 * 2.0


def test_pnl_is_distance_to_breakeven():
    """pnl = qty * (BE - ask) у шорта и qty * (bid - BE) у лонга;
    по цене безубытка результат 0."""
    for side, cash, qty in [("Sell", 299.5, 150), ("Buy", -40, 10), ("Buy", -7.3, 3.7)]:
        be, kind = Appraiser.breakeven(side, cash, qty)
        assert kind == "price"
        short = cf(cash, qty) if side == "Sell" else cf(0, 0)
        long = cf(cash, qty) if side == "Buy" else cf(0, 0)
        for price in (be, be * 0.8, be * 1.3):
            ticker = {"lastPrice": price, "bid1Price": price, "ask1Price": price}
            pos = make(short, long, ticker=ticker)[0].report("X")["positions"]
            pos = pos["Short" if side == "Sell" else "Long"]
            sign = 1 if side == "Buy" else -1
            assert abs(pos["pnl"] - sign * qty * (price - be)) < 1e-9


def test_no_position_and_breakeven_not_a_price():
    # Шорт закрыт целиком: остался итог стороны. Лонг уже в плюсе при любой цене.
    appraiser, _ = make(cf(12.5, 0), cf(5, 10))
    pos = appraiser.report("ARIAUSDT")["positions"]
    assert pos["Short"]["breakeven"] is None and pos["Short"]["breakeven_kind"] == "flat"
    assert pos["Short"]["pnl"] == 12.5
    assert pos["Long"]["breakeven"] is None
    assert pos["Long"]["breakeven_kind"] == "always_profit"
    assert pos["Long"]["pnl"] == 25.0                   # 5 + 10 * 2.0

    # Шорт с cash <= 0 при открытом объёме - в минусе при любой цене
    assert Appraiser.breakeven("Sell", -5, 10) == (None, "always_loss")
    assert Appraiser.breakeven("Buy", 0, 0) == (None, "flat")


def test_mismatch_passed_through():
    short = cf(100, 50, status="mismatch", message="объём 50 != на бирже 60",
               exchange_qty=60, qty_diff=-10)
    pos = make(short, cf(-40, 10))[0].report("ARIAUSDT")["positions"]["Short"]
    assert pos["status"] == "mismatch" and "60" in pos["message"]
    assert (pos["qty"], pos["exchange_qty"], pos["qty_diff"]) == (50, 60, -10)
    assert pos["breakeven"] == 2.0


def test_side_error_keeps_other_side():
    rep = make(TimeoutError("proxy молчит"),
               {"status": "error", "message": "нет базы"})[0].report("ARIAUSDT")
    assert rep["ok"]
    assert rep["positions"]["Short"]["status"] == "error"
    assert "молчит" in rep["positions"]["Short"]["message"]
    assert rep["positions"]["Long"] == {"status": "error", "message": "proxy: нет базы"}

    rep = make(cf(299.5, 150), {"status": "error", "message": "x"})[0].report("ARIAUSDT")
    assert rep["positions"]["Short"]["status"] == "ok"


def test_refusals():
    rep = make(cf(0, 0), cf(0, 0), timekeeper=FixedDate(error="no Hedge 3"))[0].report("X")
    assert rep == {"ok": False, "error": "no Hedge 3"}
    appraiser, proxy = make(cf(0, 0), cf(0, 0), ticker=None)
    assert appraiser.report("X") == {"ok": False, "error": "no price from the exchange"}
    assert proxy.calls == []


def num(value):
    return float(f"{value:.12g}")
