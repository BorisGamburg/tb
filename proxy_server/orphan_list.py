"""Список сирот: подписки, по которым данные идут, а тикера нет.

ЧЕРНОВИК новой модели тикеров (proxy_server/ticker_model_v2.md).
Пока нигде не используется.

Просто записная книжка, решений не принимает:
  - поток данных: пул вернул False на put_data - seen(symbol);
  - сторож: смотрит orphans(), решает, кого отписать (attempt), кого
    забыть (forget), когда менять feed; после замены feed - clear().

Своя блокировка внутри, держится мгновенно: поток данных ждать не должен.
"""
import threading
import time
from dataclasses import dataclass, replace


@dataclass
class Orphan:
    symbol: str
    last_seen: float            # когда последний раз пришли данные без тикера
    attempts: int = 0           # сколько раз уже отписывали
    last_attempt: float = 0.0   # когда была последняя отписка (0 - не было)


class OrphanList:
    def __init__(self):
        self._lock = threading.Lock()
        self._orphans: dict[str, Orphan] = {}

    def seen(self, symbol: str) -> None:
        """Пришли данные по symbol, а тикера нет. Нет в списке - добавить,
        есть - обновить время."""
        now = time.time()
        with self._lock:
            orphan = self._orphans.get(symbol)
            if orphan is None:
                self._orphans[symbol] = Orphan(symbol, last_seen=now)
            else:
                orphan.last_seen = now

    def orphans(self) -> list[Orphan]:
        """Копия списка для сторожа (менять её можно, на список не влияет)."""
        with self._lock:
            return [replace(orphan) for orphan in self._orphans.values()]

    def attempt(self, symbol: str) -> None:
        """Сирота только что отписана: попытка +1, запомнить время."""
        with self._lock:
            orphan = self._orphans.get(symbol)
            if orphan is not None:
                orphan.attempts += 1
                orphan.last_attempt = time.time()

    def forget(self, symbol: str) -> None:
        """Вычеркнуть: данные по ней прекратились или снова есть тикер."""
        with self._lock:
            self._orphans.pop(symbol, None)

    def clear(self) -> None:
        """Вычеркнуть всех: feed заменили, подписок старого больше нет."""
        with self._lock:
            self._orphans.clear()
