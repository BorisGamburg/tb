"""FeedManager: живой поток тикеров, его сторож и сироты - вместе.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model_v2.md).
Пока нигде не используется.

Почти без логики, только связывает:
  - LiveTickerFeed (живой поток тикеров) отдаёт данные в _on_data;
  - _on_data кладёт их в пул; тикера нет - символ в список сирот;
  - FeedWatchman следит за LiveTickerFeed и меняет feed, когда тот плох.

Для тикеров (через TickerSubscription):
  subscribe(symbol), unsubscribe(symbol), has_subscription(symbol) -
  просто передаёт в LiveTickerFeed.
Для сборщика мусора:
  orphans - список сирот (читает и вычёркивает сам), unsubscribe(symbol).
Остановка: stop() - сторож, потом feed.
"""
from typing import Callable

from prog.proxy_server.tickers.feed_watchman import FeedWatchman
from prog.proxy_server.tickers.live_ticker_feed import LiveTickerFeed
from prog.proxy_server.tickers.orphan_list import OrphanList


class FeedManager:
    def __init__(
        self,
        pool,
        logger,
        alert: Callable[[str, str], bool],
        create_live_feed: Callable[..., LiveTickerFeed] = LiveTickerFeed,
    ):
        """create_live_feed(logger, on_data, alert) - для тестов
        подменяется. Первый feed не завёлся - исключение (proxy не
        стартует)."""
        self.pool = pool
        self.logger = logger

        self.orphans = OrphanList()
        self.live_feed = create_live_feed(logger, self._on_data, alert)
        self.watchman = FeedWatchman(self.live_feed, logger, alert)

    # ------------------------------------------------------------ данные

    def _on_data(self, symbol: str, bid: float, ask: float, last: float) -> None:
        """Данные из LiveTickerFeed (поток pybit). Тикера нет - сирота.
        В лог здесь не пишем: сирота шлёт данные по нескольку раз в
        секунду; напишет сборщик мусора, когда будет её отписывать."""
        if not self.pool.put_data(symbol, bid, ask, last):
            self.orphans.add(symbol)

    # ------------------------------------------------------------ тикерам

    def subscribe(self, symbol: str) -> bool:
        return self.live_feed.subscribe(symbol)

    def unsubscribe(self, symbol: str) -> bool:
        return self.live_feed.unsubscribe(symbol)

    def has_subscription(self, symbol: str) -> bool:
        return self.live_feed.has_subscription(symbol)

    # ------------------------------------------------------------ остановка

    def stop(self) -> None:
        """Сначала сторож (чтобы не менял feed), потом feed."""
        self.watchman.stop()
        self.live_feed.close()
