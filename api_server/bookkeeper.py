import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable

from api_server.timekeeper import Timekeeper
from common.closed_lots.execution_loader import DEFAULT_TABLE, load_execs, load_funding
from common.closed_lots.lot_matcher import (
    DIRECTIONS,
    D,
    OrphanCloseError,
    PositionReversalError,
    compensation_order,
    match_lots,
    unrealized_pnl,
)
from common.closed_lots.ticker import fetch_ticker

# Сразу после ордера исполнение может ещё не дойти до базы: если объём по
# лотам не совпал с биржей, пересчитываем через паузу
CHECK_ATTEMPTS = 3
CHECK_PAUSE_SEC = 1.0

MONEY_KEYS = ("gross", "fees", "net", "funding", "available")


def num(value: Decimal) -> float:
    """Decimal -> float с 12 значащими цифрами (без хвостов от деления)."""
    return float(f"{float(value):.12g}")


class Bookkeeper:
    """
    Бухгалтер: считает, что нужно знать перед компенсацией, - закрытую прибыль
    (её можно пустить на закрытие) и незакрытые лоты. Расчёт тот же, что
    у tools/calc_closed_lots.py (common/closed_lots). Только читает: ни ордеров,
    ни записи в таблицы closed_lots / open_lots.

    Результат всегда словарь (исключений наружу нет):
      {"ok": true, "symbol", "since", "price", "calculated_at",
       "profit": {"Short": {...}, "Long": {...}, "Total": {...}},
       "open": {"Short": {...}, "Long": {...}}}
      {"ok": false, "error"}
    profit: gross, fees, net, funding, available = net + funding.
    open: qty, pnl, lots (в порядке, в котором их спишет компенсация),
      exchange_qty, matched (объём по лотам = позиция на бирже).
    """

    def __init__(
        self,
        timekeeper: Timekeeper,
        proxy_driver,
        dsn: str | None,
        logger,
        load_execs: Callable = load_execs,
        load_funding: Callable = load_funding,
        fetch_ticker: Callable = fetch_ticker,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.timekeeper = timekeeper
        self.proxy_driver = proxy_driver
        self.dsn = dsn
        self.logger = logger
        self.load_execs = load_execs
        self.load_funding = load_funding
        self.fetch_ticker = fetch_ticker
        self.sleep = sleep

    def report(self, symbol: str) -> dict:
        if not self.dsn:
            return self._refuse(symbol, "PG_DSN is not set for api_server")

        since, error = self.timekeeper.since(symbol)
        if error:
            return self._refuse(symbol, error)

        ticker = self.fetch_ticker(symbol)
        if ticker is None:
            return self._refuse(symbol, "no price from the exchange")
        price = ticker["lastPrice"]

        for attempt in range(CHECK_ATTEMPTS):
            if attempt > 0:
                self.sleep(CHECK_PAUSE_SEC)
            sides, error = self._count_sides(symbol, since, price)
            if error:
                return self._refuse(symbol, error)
            if all(side["open"]["matched"] for side in sides.values()):
                break

        profit = {name: side["profit"] for name, side in sides.items()}
        profit["Total"] = {
            key: sum(side["profit"][key] for side in sides.values()) for key in MONEY_KEYS}
        return {
            "ok": True,
            "symbol": symbol,
            "since": since,
            "price": num(price),
            "calculated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "profit": {name: {key: num(row[key]) for key in MONEY_KEYS}
                       for name, row in profit.items()},
            "open": {name: side["open"] for name, side in sides.items()},
        }

    def _refuse(self, symbol: str, error: str) -> dict:
        self.logger.warning(f"[BOOKKEEPER] {symbol} | {error}")
        return {"ok": False, "error": error}

    # ({"Short": {...}, "Long": {...}}, None) или (None, причина)
    def _count_sides(self, symbol: str, since: str, price: Decimal):
        sides = {}
        for direction in DIRECTIONS:
            try:
                sides[direction], error = self._count_side(symbol, direction, since, price)
            except (OrphanCloseError, PositionReversalError) as e:
                return None, f"{direction}: {e}"
            except Exception as e:  # proxy не ответил, база недоступна
                return None, f"{direction}: {type(e).__name__}: {e}"
            if error:
                return None, f"{direction}: {error}"
        return sides, None

    def _count_side(self, symbol: str, direction: str, since: str, price: Decimal):
        # Сначала proxy: он догружает в базу недостающие исполнения
        # и говорит, сколько сейчас на бирже
        cashflow = self.proxy_driver.get_side_cashflow(
            symbol, DIRECTIONS[direction]["open_side"], since)
        if cashflow.get("status") not in ("ok", "mismatch"):
            return None, f"proxy: {cashflow.get('message')}"

        start = datetime.fromisoformat(since).replace(tzinfo=timezone.utc)
        execs = self.load_execs(self.dsn, DEFAULT_TABLE, symbol, direction, start)
        funding = self.load_funding(self.dsn, DEFAULT_TABLE, symbol, direction, start)
        closed_lots, open_lots = match_lots(execs, direction=direction)

        net = sum((c["net_pnl"] for c in closed_lots), Decimal(0))
        return {
            "profit": {
                "gross": sum((c["gross_pnl"] for c in closed_lots), Decimal(0)),
                "fees": sum((c["fees"] for c in closed_lots), Decimal(0)),
                "net": net,
                "funding": funding,
                "available": net + funding,
            },
            "open": self._open_side(
                compensation_order(open_lots, direction), price, D(cashflow["exchange_qty"])),
        }, None

    # Незакрытые лоты с нарастающим итогом: total_* - сколько уйдёт вместе
    # с этим лотом и всеми до него
    @staticmethod
    def _open_side(lots: list[dict], price: Decimal, exchange_qty: Decimal) -> dict:
        rows = []
        total_qty = total_pnl = Decimal(0)
        for lot in lots:
            pnl = unrealized_pnl(lot, price)
            total_qty += lot["qty"]
            total_pnl += pnl
            rows.append({
                "time": lot["time"].isoformat(timespec="seconds"),
                "price": num(lot["price"]),
                "qty": num(lot["qty"]),
                "pnl": num(pnl),
                "total_qty": num(total_qty),
                "total_pnl": num(total_pnl),
            })
        return {
            "qty": num(total_qty),
            "pnl": num(total_pnl),
            "exchange_qty": num(exchange_qty),
            "matched": num(total_qty) == num(exchange_qty),
            "lots": rows,
        }
