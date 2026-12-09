"""Сборщик мусора тикеров.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model_v2.md).
Пока нигде не используется.

Свой поток, обход раз в COLLECT_INTERVAL. Убирает то, что никому не нужно:
  1. Тикеры, у которых не спрашивали цену дольше IDLE_TIMEOUT: закрыть
     (ticker.close()) и убрать из пула. close() вернул False - тикер
     подписывает или закрывает кто-то другой, не трогать.
     Страховка: уже закрытый тикер в пуле - убрать.
  2. Сирот (подписки без тикера, список ведёт FeedManager):
     тикер на символ в пуле есть - вычеркнуть (уже не сирота);
     иначе отписать: удалось - вычеркнуть, нет - до следующего обхода.
"""
import threading


class GarbageCollector:
    COLLECT_INTERVAL = 60.0      # как часто обход, с
    IDLE_TIMEOUT = 10 * 60.0     # тикер не спрашивали дольше - убрать, с

    def __init__(self, pool, feed_manager, logger):
        self.pool = pool
        self.feed_manager = feed_manager
        self.logger = logger

        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="TickerGarbageCollector"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._thread.join()

    # ------------------------------------------------------------ обход

    def _loop(self) -> None:
        while not self._stop_event.wait(self.COLLECT_INTERVAL):
            try:
                self._collect()
            except Exception as e:
                # Ошибка обхода не должна убить сборщика
                self.logger.exception(f"[TICKER GC] ошибка обхода: {e!r}")

    def _collect(self) -> None:
        self._collect_idle_tickers()
        self._collect_orphans()

    def _collect_idle_tickers(self) -> None:
        for ticker in self.pool.tickers():
            if ticker.is_closed():
                # Страховка: закрытый тикер не должен застрять в пуле
                self.pool.remove(ticker.symbol, ticker)
                continue

            if ticker.idle_time() < self.IDLE_TIMEOUT:
                continue

            if ticker.close():
                self.pool.remove(ticker.symbol, ticker)
                self.logger.info(
                    f"[TICKER GC] {ticker.symbol}: не спрашивали "
                    f"{self.IDLE_TIMEOUT / 60:g} мин - закрыт"
                )

    def _collect_orphans(self) -> None:
        orphans = self.feed_manager.orphans
        for symbol in orphans.symbols():
            if self.pool.has_ticker(symbol):
                orphans.discard(symbol)     # тикер появился - уже не сирота
                continue

            self.logger.warning(
                f"[TICKER GC] {symbol}: подписка без тикера (сирота) - отписываю"
            )
            if self.feed_manager.unsubscribe(symbol):
                orphans.discard(symbol)
