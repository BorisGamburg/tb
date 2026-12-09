"""Тикер-менеджер новой модели: цены для ботов.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model_v2.md).
Пока нигде не используется: proxy работает со старым ticker_mng.py.
Точка входа та же - get(symbol), чтобы подключить заменой одного импорта.

Собирает всё вместе и отвечает ботам:
  - TickerPool       (ticker_pool.py)       - хранит тикеры;
  - FeedManager      (feed_manager.py)      - живой поток тикеров, сторож,
                                              сироты;
  - GarbageCollector (garbage_collector.py) - убирает ненужное.

get(symbol): взять тикер у пула, спросить цену. «Закрыт» - убрать его и
взять новый (до GET_ROUNDS кругов). TickerError - ошибка боту.
"""
from typing import Callable

from prog.proxy_server.tickers.feed_manager import FeedManager
from prog.proxy_server.tickers.garbage_collector import GarbageCollector
from prog.proxy_server.tickers.ticker import PRICE, Ticker, TickerError
from prog.proxy_server.tickers.ticker_pool import TickerPool


class TickerManager:
    GET_ROUNDS = 3       # сколько раз подряд можно получить «закрыт»

    def __init__(
        self,
        logger,
        alert: Callable[[str, str], bool],
        create_feed_manager: Callable[..., FeedManager] = FeedManager,
    ):
        """create_feed_manager(pool, logger, alert) - для тестов
        подменяется. Первый feed не завёлся - исключение (proxy не
        стартует)."""
        self.logger = logger

        # Пул раньше FeedManager: тикеры он начнёт создавать только по
        # запросам ботов, когда FeedManager уже есть
        self.pool = TickerPool(create_ticker=self._create_ticker)
        self.feed_manager = create_feed_manager(self.pool, logger, alert)
        self.garbage_collector = GarbageCollector(
            self.pool, self.feed_manager, logger
        )

    def _create_ticker(self, symbol: str) -> Ticker:
        """Для пула (вызывается под его блокировкой - мгновенно)."""
        return Ticker(symbol, self.feed_manager, self.logger)

    # ------------------------------------------------------------ ботам

    def get(self, symbol: str) -> dict:
        """Цена символа: {symbol, bid, ask, last, timestamp}.
        TickerError - цену дать не удалось."""
        for _ in range(self.GET_ROUNDS):
            ticker = self.pool.get_ticker(symbol)

            try:
                code, price = ticker.get_price()
            except TickerError:
                # Подписка не удалась - тикер закрыт: убрать, чтобы
                # следующий запрос начал с чистого
                if ticker.is_closed():
                    self.pool.remove(symbol, ticker)
                raise

            if code == PRICE:
                return price

            # CLOSED: убрать закрытый, на следующем круге пул даст новый
            self.pool.remove(symbol, ticker)

        raise TickerError(
            f"{symbol}: {self.GET_ROUNDS} раза подряд тикер оказался закрыт"
        )

    # ------------------------------------------------------------ остановка

    def stop(self) -> None:
        """Сборщик мусора, потом FeedManager (сторож и feed)."""
        self.garbage_collector.stop()
        self.feed_manager.stop()
