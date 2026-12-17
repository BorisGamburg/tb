from datetime import datetime, timezone
from typing import Callable

from common.closed_lots.execution_loader import DEFAULT_TABLE, load_bot_trades

MAX_TRADES = 5000


class Registrar:
    """
    Регистратор: сделки одного бота для отметок на графике клиента.
    Исполнения с биржи (bybit_executions), чьи ордера бот записал
    в bot_orders под своим именем. Только читает.
    """

    def __init__(self, dsn: str | None, logger, load_trades: Callable = load_bot_trades):
        self.dsn = dsn
        self.logger = logger
        self.load_trades = load_trades

    # since - unix-секунды: с какой свечи графика нужны сделки
    def trades(self, symbol: str, bot: str, since: int) -> dict:
        if not self.dsn:
            return {"ok": False, "error": "no database"}

        start = datetime.fromtimestamp(max(since, 0), tz=timezone.utc)
        try:
            rows = self.load_trades(self.dsn, DEFAULT_TABLE, symbol, bot, start, MAX_TRADES)
        except Exception as e:
            self.logger.exception(f"[REGISTRAR] trades failed | {symbol} {bot}")
            return {"ok": False, "error": f"database error: {e}"}

        return {
            "ok": True,
            "trades": [
                {
                    "id": r["exec_id"],
                    "time": int(r["exec_time"].timestamp()),
                    "side": r["side"],
                    "price": float(r["price"]),
                    "qty": float(r["qty"]),
                }
                for r in rows
            ],
        }
