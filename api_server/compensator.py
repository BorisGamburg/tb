import time
from typing import Callable

# Метка компенсационного ордера (orderLinkId). calc_closed_lots по ней
# гасит такими закрытиями дальние лоты, а не ближние.
COMP_LINK_PREFIX = "comp-"

# Закрытие позиции в хедж-режиме: сторона ордера и positionIdx позиции.
# Ордер с positionIdx позиции может её только уменьшить.
POSITIONS = {
    "Short": {"side": "Buy", "position_idx": 2},
    "Long": {"side": "Sell", "position_idx": 1},
}

FILL_RETRIES = 50     # опросов исполнения
FILL_DELAY_SEC = 0.2  # пауза между опросами
QTY_EPS = 1e-9


def format_qty(qty: float) -> str:
    """3000.0 -> '3000', 2.5 -> '2.5' (без '3000.0' и без '3e+03')."""
    if float(qty).is_integer():
        return str(int(qty))
    return repr(float(qty))


class Compensator:
    """
    Компенсатор: закрывает часть позиции рыночным ордером с меткой
    comp-<мс> и ждет исполнения. Сколько и что закрывать, решает человек;
    Компенсатор только исполняет и докладывает, что исполнилось.

    Результат всегда словарь (исключений наружу нет):
      {"ok": true, "order_id", "order_link_id", "qty_requested",
       "qty_filled", "avg_price", "fee", "complete"}
      {"ok": false, "error", "order_link_id", ["order_id"]}
    complete = false - исполнено меньше заказанного.
    """

    def __init__(
        self,
        proxy_driver,
        logger,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        fill_retries: int = FILL_RETRIES,
        fill_delay: float = FILL_DELAY_SEC,
    ):
        self.proxy_driver = proxy_driver
        self.logger = logger
        self.clock = clock
        self.sleep = sleep
        self.fill_retries = fill_retries
        self.fill_delay = fill_delay

    def close(self, symbol: str, position: str, qty: float) -> dict:
        if position not in POSITIONS:
            return {"ok": False, "error": f"unknown position {position!r}"}
        if not qty > 0:
            return {"ok": False, "error": f"qty must be > 0, got {qty}"}

        side = POSITIONS[position]["side"]
        link = self._new_link()
        self.logger.info(
            f"[COMPENSATOR] {symbol} close {position} qty={qty} | market {side} | link={link}")

        order_id, error = self._place(symbol, position, qty, link)
        if error:
            self.logger.error(f"[COMPENSATOR] {symbol} link={link} | order failed: {error}")
            return {"ok": False, "error": error, "order_link_id": link}

        fill = self._wait_fill(symbol, order_id, qty)
        if fill is None:
            error = "order placed, executions not found"
            self.logger.error(f"[COMPENSATOR] {symbol} order={order_id} link={link} | {error}")
            return {"ok": False, "error": error, "order_id": order_id, "order_link_id": link}

        complete = fill["qty"] >= qty - QTY_EPS
        result = {
            "ok": True,
            "order_id": order_id,
            "order_link_id": link,
            "qty_requested": qty,
            "qty_filled": fill["qty"],
            "avg_price": fill["avg_price"],
            "fee": fill["fee"],
            "complete": complete,
        }
        self.logger.info(
            f"[COMPENSATOR] {symbol} order={order_id} link={link} | filled "
            f"{fill['qty']} of {qty} @ {fill['avg_price']} | fee={fill['fee']}"
            + ("" if complete else " | NOT COMPLETE"))
        return result

    def _new_link(self) -> str:
        # Ретраи прокси и драйвера шлют тот же orderLinkId: дубль ордера
        # биржа отклонит
        return f"{COMP_LINK_PREFIX}{int(self.clock() * 1000)}"

    # (order_id, None) или (None, причина)
    def _place(self, symbol: str, position: str, qty: float, link: str):
        try:
            res = self.proxy_driver.execute(
                "place_market_order",
                symbol=symbol,
                side=POSITIONS[position]["side"],
                position_idx=POSITIONS[position]["position_idx"],
                qty=format_qty(qty),
                orderLinkId=link,
            )
        except Exception as e:
            return None, str(e)

        if not isinstance(res, dict) or res.get("retCode") != 0:
            return None, f"bad answer: {res}"
        return res["result"]["orderId"], None

    # {"qty", "avg_price", "fee"} или None - исполнений не найдено.
    # Ждем, пока исполнится весь объем; не дождались - последнее, что есть.
    def _wait_fill(self, symbol: str, order_id: str, qty: float) -> dict | None:
        last = None
        for _ in range(self.fill_retries):
            try:
                details = self.proxy_driver.execute(
                    "get_order_execution_details",
                    symbol=symbol,
                    order_id=order_id,
                )
            except Exception as e:
                self.logger.warning(f"[COMPENSATOR] order={order_id} | details error: {e}")
                details = None

            if details:
                last = {
                    "qty": float(details["totalQty"]),
                    "avg_price": float(details["avgPrice"]),
                    "fee": float(details["execFee"]),
                }
                if last["qty"] >= qty - QTY_EPS:
                    return last
            self.sleep(self.fill_delay)
        return last
