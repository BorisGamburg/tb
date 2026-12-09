"""Пул тикеров: символ -> тикер.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model_v2.md).
Пока нигде не используется.

Пул только хранит тикеры. Блокировка пула спрятана внутри: снаружи её
никто не видит и не берёт.

Правило: под блокировкой пула - только операции со словарём (найти,
положить, убрать, скопировать). Ничего медленного: ни подписки, ни
отписки, ни ожидания. Блокировка держится доли миллисекунды.

Кто пользуется:
  - тикер-менеджер:   get_ticker(), remove();
  - сборщик мусора:   tickers(), has_ticker(), remove();
  - WebSocketManager: put_data().
"""
import threading
from typing import Callable


class TickerPool:
    def __init__(self, create_ticker: Callable[[str], object]):
        """create_ticker(symbol) - создать тикер. Должен быть мгновенным:
        он вызывается под блокировкой пула. Тикер создаётся «новым», без
        подписки и без потоков; подписку он оформляет сам, когда у него
        первый раз спросят цену."""
        self._create_ticker = create_ticker

        # Защищает только словарь: какие тикеры есть в пуле
        self._lock = threading.Lock()
        self._tickers: dict[str, object] = {}

    def get_ticker(self, symbol: str) -> object:
        """Тикер символа. Нет в пуле - создать «новый» и положить.

        Проверка и создание идут одним куском: два одновременных запроса
        одного символа получат один и тот же тикер. Создан тикер или найден,
        снаружи не важно: подписка - забота самого тикера."""
        with self._lock:
            ticker = self._tickers.get(symbol)
            if ticker is None:
                ticker = self._create_ticker(symbol)
                self._tickers[symbol] = ticker
            return ticker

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

    def has_ticker(self, symbol: str) -> bool:
        """Есть ли в пуле тикер символа (для сборщика мусора: сирота это
        или уже нет)."""
        with self._lock:
            return symbol in self._tickers

    def tickers(self) -> list[object]:
        """Копия списка тикеров (для сборщика мусора). Перебирать сам
        словарь нельзя: другой поток может в это время его менять."""
        with self._lock:
            return list(self._tickers.values())
