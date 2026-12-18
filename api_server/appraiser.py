from datetime import datetime, timezone
from typing import Callable

from action_resolver.hedge_3_strategy.protect_calc import calc_breakeven, calc_side_result
from api_server.timekeeper import Timekeeper
from common.closed_lots.ticker import fetch_ticker

# Сторона символа на графике -> сторона позиции Bybit (режим двух позиций)
SIDES = {"Short": "Sell", "Long": "Buy"}


def num(value: float) -> float:
    """12 значащих цифр: без хвостов float от деления."""
    return float(f"{float(value):.12g}")


class Appraiser:
    """
    Оценщик: позиции сторон символа по реальному денежному потоку (кэшфлоу)
    для графика клиента, а не так, как их показывает Bybit.

    Сторона символа - это все боты на ней. Суммы с даты cashflow_since
    (Хранитель даты) берёт proxy (get_side_cashflow), как и Hedge 3:
        cash - продажи +, покупки -, комиссии, funding;
        qty  - объём стороны по исполнениям.

    Позиция на графике - цена безубытка: результат стороны при закрытии
    по этой цене = 0. В неё входят все реализованные убытки и прибыли
    частичных закрытий, комиссии и funding с даты:
        шорт: breakeven = cash / qty      лонг: breakeven = -cash / qty
    Результат при закрытии сейчас (как считает бот, по стороне стакана):
        шорт: pnl = cash - qty * ask      лонг: pnl = cash + qty * bid
    То есть pnl = qty * (breakeven - ask) у шорта и qty * (bid - breakeven)
    у лонга.

    breakeven_kind:
        price          - линия на цене breakeven;
        flat           - позиции нет (qty = 0), pnl = итог стороны с даты;
        always_profit  - безубыток <= 0: в плюсе при любой цене (только лонг);
        always_loss    - безубыток <= 0: в минусе при любой цене (только шорт).
    В последних трёх breakeven = null.

    Результат всегда словарь (исключений наружу нет):
      {"ok": true, "symbol", "since", "bid", "ask", "last", "calculated_at",
       "positions": {"Short": {...}, "Long": {...}}}
      {"ok": false, "error"}
    Позиция: status ok | mismatch | error, message, qty, exchange_qty,
      qty_diff, cash, trades_cash, fees, funding, breakeven, breakeven_kind,
      close_price, pnl. При error - только status и message: вторая сторона
      всё равно показывается.
    mismatch - объём по исполнениям не совпал с биржей: суммы последние
      правильные (их отдаёт proxy), клиент помечает позицию.
    """

    def __init__(
        self,
        timekeeper: Timekeeper,
        proxy_driver,
        logger,
        fetch_ticker: Callable = fetch_ticker,
    ):
        self.timekeeper = timekeeper
        self.proxy_driver = proxy_driver
        self.logger = logger
        self.fetch_ticker = fetch_ticker

    def report(self, symbol: str) -> dict:
        since, error = self.timekeeper.since(symbol)
        if error:
            return self._refuse(symbol, error)

        ticker = self.fetch_ticker(symbol)
        if ticker is None:
            return self._refuse(symbol, "no price from the exchange")
        bid = float(ticker["bid1Price"])
        ask = float(ticker["ask1Price"])

        return {
            "ok": True,
            "symbol": symbol,
            "since": since,
            "bid": num(bid),
            "ask": num(ask),
            "last": num(ticker["lastPrice"]),
            "calculated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "positions": {
                name: self._side(symbol, name, side, since, bid, ask)
                for name, side in SIDES.items()
            },
        }

    def _refuse(self, symbol: str, error: str) -> dict:
        self.logger.warning(f"[APPRAISER] {symbol} | {error}")
        return {"ok": False, "error": error}

    def _side(self, symbol: str, name: str, side: str, since: str,
              bid: float, ask: float) -> dict:
        try:
            cf = self.proxy_driver.get_side_cashflow(symbol, side, since)
        except Exception as e:  # proxy не ответил
            return self._side_error(symbol, name, f"proxy: {type(e).__name__}: {e}")
        status = cf.get("status")
        if status not in ("ok", "mismatch"):
            return self._side_error(symbol, name, f"proxy: {cf.get('message')}")

        cash, qty = float(cf["cash"]), float(cf["qty"])
        pnl = calc_side_result(side, cash, qty, bid, ask)
        breakeven, kind = self.breakeven(side, cash, qty)
        return {
            "status": status,
            "message": cf.get("message", ""),
            "qty": num(qty),
            "exchange_qty": num(cf["exchange_qty"]),
            "qty_diff": num(cf.get("qty_diff", 0.0)),
            "cash": num(cash),
            "trades_cash": num(cf["trades_cash"]),
            "fees": num(cf["fees"]),
            "funding": num(cf["funding"]),
            "breakeven": None if breakeven is None else num(breakeven),
            "breakeven_kind": kind,
            "close_price": num(ask if side == "Sell" else bid),
            "pnl": num(pnl),
        }

    def _side_error(self, symbol: str, name: str, message: str) -> dict:
        self.logger.warning(f"[APPRAISER] {symbol} {name} | {message}")
        return {"status": "error", "message": message}

    # Объём по исполнениям, меньше которого позиции нет
    QTY_EPS = 1e-12

    @classmethod
    def breakeven(cls, side: str, cash: float, qty: float) -> tuple[float | None, str]:
        """(цена безубытка, breakeven_kind) - см. описание класса."""
        if qty <= cls.QTY_EPS:
            return None, "flat"
        price = calc_breakeven(side, cash, qty)
        if price > 0:
            return price, "price"
        return None, "always_loss" if side == "Sell" else "always_profit"
