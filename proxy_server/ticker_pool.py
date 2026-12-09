"""Пул тикеров: символ -> тикер.

ЧЕРНОВИК новой модели тикеров (proxy_server/ticker_model_v2.md).
Пока нигде не используется.

Пул только хранит тикеры. Блокировка пула спрятана внутри: снаружи её
никто не видит и не берёт.

Правило: под блокировкой пула - только операции со словарём (найти,
положить, убрать, скопировать). Ничего медленного: ни подписки, ни
отписки, ни ожидания. Блокировка держится доли миллисекунды.

Кто пользуется:
  - тикер-менеджер:   get_or_create_ticker(), remove();
  - сборщик мусора:   tickers(), remove();
  - WebSocketManager: put_data().
"""
import threading
from typing import Callable


class TickerPool:
    def __init__(self, create_ticker: Callable[[str], object]):
        """create_ticker(symbol) - создать тикер. Должен быть мгновенным:
        он вызывается под блокировкой пула. Тикер создаётся «занятым» и без
        подписки; подписывает его тот, кто его создал (ticker.subscribe())."""
        self._create_ticker = create_ticker

        # Защищает только словарь: какие тикеры есть в пуле
        self._lock = threading.Lock()
        self._tickers: dict[str, object] = {}

    def get_or_create_ticker(self, symbol: str) -> tuple[object, bool]:
        """Тикер символа и признак «создал я».

        Тикер есть - (тикер, False).
        Тикера нет - создать, положить в пул, вернуть (тикер, True).
        Проверка и создание идут одним куском: два одновременных запроса не
        создадут два тикера. Кто получил True, тот и подписывает тикер."""
        with self._lock:
            ticker = self._tickers.get(symbol)
            if ticker is not None:
                return ticker, False

            ticker = self._create_ticker(symbol)
            self._tickers[symbol] = ticker
            return ticker, True

    def remove(self, symbol: str, ticker: object) -> bool:
        """Убрать тикер, только если в пуле лежит именно этот тикер.
        True - убран. False - в пуле его нет или там уже другой (новый)
        тикер того же символа: его не трогаем."""
        with self._lock:
            if self._tickers.get(symbol) is not ticker:
                return False
            del self._tickers[symbol]
            return True

    def put_data(self, symbol: str, bid: float, ask: float, last: float) -> bool:
        """Положить данные в тикер символа (вызывает WebSocketManager из
        потока pybit). False - тикера нет: подписка-сирота."""
        with self._lock:
            ticker = self._tickers.get(symbol)

        if ticker is None:
            return False

        # Запись - уже без блокировки пула: у тикера своя
        ticker.put_data(bid, ask, last)
        return True

    def tickers(self) -> list[object]:
        """Копия списка тикеров (для сборщика мусора). Перебирать сам
        словарь нельзя: другой поток может в это время его менять."""
        with self._lock:
            return list(self._tickers.values())
