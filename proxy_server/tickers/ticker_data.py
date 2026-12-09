"""Данные тикера: bid, ask, last и время прихода.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model.md).

Только хранение под своей блокировкой. Пишет поток pybit (через пул и
тикер), читают запросы ботов. Блокировка держится доли миллисекунды и
снаружи не видна.
"""
import math
import threading
import time


class TickerData:
    def __init__(self, symbol: str):
        self.symbol = symbol

        # Охраняет всё ниже
        self._lock = threading.Lock()

        self._bid: float | None = None
        self._ask: float | None = None
        self._last: float | None = None
        self._time = 0.0          # когда пришли последние данные (0 - не было)

    def put(self, bid: float, ask: float, last: float) -> None:
        """Записать данные."""
        with self._lock:
            self._bid = bid
            self._ask = ask
            self._last = last
            self._time = time.time()

    def snapshot(self) -> dict:
        """Снимок цены: все поля из одной записи, никогда не вперемешку."""
        with self._lock:
            return {
                "symbol": self.symbol,
                "bid": self._bid,
                "ask": self._ask,
                "last": self._last,
                "timestamp": self._time,
            }

    def age(self) -> float:
        """Сколько секунд назад пришли последние данные (не было - math.inf)."""
        with self._lock:
            if self._time == 0.0:
                return math.inf
            return time.time() - self._time

    def arrived_since(self, moment: float) -> bool:
        """Пришли ли данные после момента moment (time.time())."""
        with self._lock:
            return self._time > moment
