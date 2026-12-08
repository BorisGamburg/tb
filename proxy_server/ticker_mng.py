"""Тикеры для ботов: коровник, сторож и доярки вместе.

TickerManager только связывает участников и сам ничего не решает:
  - коровник (Cowshed, cowshed.py) - корова (WebSocket тикеров Bybit),
             вёдра, подписка/отписка символов;
  - сторож   (Watchman, watchman.py) - следит за коровой и заменяет
             сдохшую;
  - доярки   (Milkmaid, milkmaid.py) - по одной на символ, отвечают за свою
             подписку и своё молоко.

Что делает сам TickerManager:
  - при старте заводит корову и сторожа;
  - get(symbol) - находит доярку символа (или нанимает новую) и просит у неё
    цену;
  - сборщик мусора: раз в GC_INTERVAL отписывает доярок, которых никто не
    спрашивал дольше IDLE_TIMEOUT (доярка остаётся в списке и подпишется
    снова при следующем запросе);
  - stop(): сборщик мусора, сторож, корова.
"""
import threading
import time
from typing import Callable

from prog.proxy_server.milkmaid import Milkmaid
from prog.proxy_server.cowshed import Cowshed
from prog.proxy_server.watchman import Watchman


class TickerManager:
    GC_INTERVAL = 60.0           # как часто сборщик мусора обходит доярок, с
    IDLE_TIMEOUT = 10 * 60.0     # кого не спрашивали дольше - отписать, с

    def __init__(self, logger, alert: Callable[[str, str], bool]):
        self.logger = logger

        # Корова и сторож
        self.connection = Cowshed(logger)
        self.watchman = Watchman(self.connection, logger, alert)

        # Доярки: символ -> Milkmaid
        self._milkmaids: dict[str, Milkmaid] = {}
        self._milkmaids_lock = threading.Lock()   # защищает только словарь

        # Сборщик мусора
        self._stop_event = threading.Event()
        self._gc_thread = threading.Thread(
            target=self._gc_loop,
            daemon=True,
            name="TickerGC",
        )
        self._gc_thread.start()

    # ------------------------------------------------------------ для ботов

    def get(self, symbol: str) -> dict:
        """Цена символа: {symbol, bid, ask, last, timestamp}.
        MilkmaidError - цену отдать нельзя (подписка не удалась)."""
        return self._get_milkmaid(symbol).get()

    def _get_milkmaid(self, symbol: str) -> Milkmaid:
        with self._milkmaids_lock:
            milkmaid = self._milkmaids.get(symbol)
            if milkmaid is None:
                milkmaid = Milkmaid(symbol, self.connection, self.logger)
                self._milkmaids[symbol] = milkmaid
            return milkmaid

    # ------------------------------------------------------------ мусор

    def _gc_loop(self) -> None:
        while not self._stop_event.wait(self.GC_INTERVAL):
            try:
                self._collect_garbage()
            except Exception as e:
                self.logger.exception(f"[TICKER GC] ошибка: {e!r}")

    def _collect_garbage(self) -> None:
        with self._milkmaids_lock:
            milkmaids = list(self._milkmaids.values())

        now = time.time()
        for milkmaid in milkmaids:
            if now - milkmaid.last_access < self.IDLE_TIMEOUT:
                continue
            # Доярка сама решает, можно ли её сейчас отписать
            # (занятую или неподписанную не трогает)
            milkmaid.unsubscribe()

    # ------------------------------------------------------------ остановка

    def stop(self) -> None:
        self._stop_event.set()
        self._gc_thread.join()
        self.watchman.stop()      # сначала сторож: чтобы не менял корову
        self.connection.close()   # потом корова
