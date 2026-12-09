"""Список сирот: подписки, по которым данные идут, а тикера нет.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model_v2.md).
Пока нигде не используется.

Просто набор символов, решений не принимает:
  - поток данных: пул вернул False на put_data - add(symbol);
  - сборщик мусора, раз в минуту: symbols(); по каждой - тикер в пуле
    есть или отписка удалась - discard(symbol), иначе оставить до
    следующего раза.

Своя блокировка внутри, держится мгновенно: поток данных ждать не должен.
"""
import threading


class OrphanList:
    def __init__(self):
        self._lock = threading.Lock()
        self._symbols: set[str] = set()

    def add(self, symbol: str) -> None:
        """Пришли данные по symbol, а тикера нет. Уже в списке - ничего."""
        with self._lock:
            self._symbols.add(symbol)

    def symbols(self) -> list[str]:
        """Копия списка (для сборщика мусора)."""
        with self._lock:
            return list(self._symbols)

    def discard(self, symbol: str) -> None:
        """Вычеркнуть. Нет в списке - ничего."""
        with self._lock:
            self._symbols.discard(symbol)
