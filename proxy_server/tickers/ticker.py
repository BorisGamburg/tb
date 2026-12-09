"""Тикер: подписка и данные одного символа.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model.md).
Пока нигде не используется.

Тикер - машина состояний. Как хранить данные, знает TickerData
(ticker_data.py), как подписаться и отписаться - TickerSubscription
(ticker_subscription.py). Тикер решает только, кто и когда это делает.

Подписку тикер оформляет сам: снаружи его никто не пинает. Тот, кто первым
спросит цену у «нового» тикера, его и подпишет (в своём потоке), остальные
ждут. Блокировка тикера спрятана внутри.

Состояния (только вперёд, назад - никогда):
  NEW         - создан пулом: ни подписки, ни данных;
  SUBSCRIBING - кто-то подписывает прямо сейчас, остальные ждут;
  READY       - подписан, данные идут, цена отдаётся;
  CLOSING     - кто-то отписывает прямо сейчас, остальные ждут;
  CLOSED      - конец: отписан или подписаться не смог.

Для тикер-менеджера:
  get_price() - (PRICE, цена) или (CLOSED, None). CLOSED - штатная
                ситуация: тикер закрыт, убрать его из пула и взять у пула
                новый. TickerError (исключение) - настоящая ошибка: цену
                дать не удалось (подписка не получилась или не дождались).
Для сборщика мусора:
  idle_time(), close(), is_closed().
Для пула (данные из WebSocketManager):
  put_data().
"""
import threading
import time
from enum import Enum

from prog.proxy_server.tickers.ticker_data import TickerData
from prog.proxy_server.tickers.ticker_subscription import TickerSubscription


class TickerState(Enum):
    NEW = "new"
    SUBSCRIBING = "subscribing"
    READY = "ready"
    CLOSING = "closing"
    CLOSED = "closed"


# Коды ответа get_price()
PRICE = "price"     # цена есть
CLOSED = "closed"   # тикер закрыт: убрать из пула, взять у пула новый


class TickerError(Exception):
    """Цену дать не удалось: подписка не получилась или не дождались
    другого запроса, который подписывает или закрывает тикер."""


class Ticker:
    STALE_DATA_LIMIT = 30.0     # данных нет дольше - тикер мёртв, с
    WAIT_TIMEOUT = 25.0         # сколько ждём, пока тикер подписывает
                                # или закрывает другой запрос, с

    def __init__(self, symbol: str, websocket_manager, logger):
        """Мгновенно: вызывается под блокировкой пула. Ни подписки, ни
        потоков."""
        self.symbol = symbol
        self.logger = logger

        # Данные - со своей блокировкой
        self._data = TickerData(symbol)
        # Подписка и отписка
        self._subscription = TickerSubscription(
            symbol, self._data, websocket_manager, logger
        )

        # Охраняет только состояние и время обращения
        self._lock = threading.Lock()
        self._state = TickerState.NEW
        self._last_access = time.time()  # когда последний раз спрашивали цену

    # ------------------------------------------------------------ данные

    def put_data(self, bid: float, ask: float, last: float) -> None:
        """Записать данные (поток pybit, через пул)."""
        self._data.put(bid, ask, last)

    # ------------------------------------------------------------ цена

    def get_price(self) -> tuple[str, dict | None]:
        """Цена. «Новый» - подписаться (в потоке этого запроса), «занят»
        подпиской или закрытием - ждать, «готов» и мёртв (подписки нет или
        данных нет дольше STALE_DATA_LIMIT) - закрыть. Сначала проверка,
        потом цена: старую цену бот не получит.

        (PRICE, цена)  - цена есть.
        (CLOSED, None) - тикер закрыт (или только что закрыт как мёртвый):
                         убрать его из пула, взять у пула новый.
        TickerError    - цену дать не удалось."""
        deadline = time.time() + self.WAIT_TIMEOUT

        while True:
            with self._lock:
                self._last_access = time.time()
                action = self._decide()

            if action == "price":
                return PRICE, self._data.snapshot()

            if action == "closed":
                return CLOSED, None

            if action == "subscribe":
                self._subscribe()      # не вышло - TickerError
                continue               # подписан: на следующем круге - цена

            if action == "close":
                self._unsubscribe()
                return CLOSED, None

            # "wait": подписывает или закрывает другой запрос
            if time.time() >= deadline:
                raise TickerError(
                    f"{self.symbol}: не дождались другого запроса "
                    f"за {self.WAIT_TIMEOUT:g} с"
                )
            time.sleep(0.01)

    def _decide(self) -> str:
        """Что делать сейчас (под self._lock). Если решили подписывать или
        закрывать - состояние меняется здесь же: так делает ровно один."""
        state = self._state

        if state == TickerState.NEW:
            self._state = TickerState.SUBSCRIBING
            return "subscribe"

        if state in (TickerState.SUBSCRIBING, TickerState.CLOSING):
            return "wait"

        if state == TickerState.CLOSED:
            return "closed"

        # READY. Перед тем как отдать цену - проверить, что тикер жив.
        # 1) Подписка на месте? Нет - её сняли (заменили feed, чужая
        #    отписка): данных больше не будет, цена в тикере - старая.
        if not self._subscription.is_active():
            self.logger.warning(
                f"[TICKER] {self.symbol}: подписки больше нет - "
                f"тикер мёртв, закрываю"
            )
            self._state = TickerState.CLOSING
            return "close"

        # 2) Данные идут? Страховка на случай, когда подписка вроде есть,
        #    а данных нет (Bybit сам тихо снял подписку)
        silence = self._data.age()
        if silence > self.STALE_DATA_LIMIT:
            self.logger.warning(
                f"[TICKER] {self.symbol}: данных нет {silence:.0f} с - "
                f"тикер мёртв, закрываю"
            )
            self._state = TickerState.CLOSING
            return "close"

        return "price"

    # ------------------------------------------------------------ подписка

    def _subscribe(self) -> None:
        """Только тот, кто перевёл NEW -> SUBSCRIBING.
        Удалось - READY. Не удалось - CLOSED и TickerError.
        Исключение из подписки (настоящая ошибка) - CLOSED и оно же дальше."""
        ok = False
        try:
            ok = self._subscription.subscribe()
        finally:
            # Что бы ни случилось - тикер не остаётся в SUBSCRIBING навсегда
            with self._lock:
                self._state = TickerState.READY if ok else TickerState.CLOSED

        if not ok:
            raise TickerError(
                f"{self.symbol}: подписка не удалась за "
                f"{TickerSubscription.ATTEMPTS} попытки"
            )

    # ------------------------------------------------------------ закрытие

    def close(self) -> bool:
        """Закрыть (сборщик мусора). True - закрыл я. False - тикер уже
        закрывает или подписывает кто-то другой, либо он уже закрыт."""
        with self._lock:
            if self._state == TickerState.NEW:
                # Подписки не было - отписывать нечего
                self._state = TickerState.CLOSED
                return True
            if self._state != TickerState.READY:
                return False
            self._state = TickerState.CLOSING

        self._unsubscribe()
        return True

    def _unsubscribe(self) -> None:
        """Только тот, кто перевёл в CLOSING. Всегда заканчивается CLOSED."""
        try:
            self._subscription.unsubscribe()
        finally:
            with self._lock:
                self._state = TickerState.CLOSED
        self.logger.info(f"[TICKER] {self.symbol}: закрыт")

    # ------------------------------------------------------------ сборщику

    def is_closed(self) -> bool:
        """Тикер закрыт (конец жизни)."""
        with self._lock:
            return self._state == TickerState.CLOSED

    def idle_time(self) -> float:
        """Сколько секунд у тикера не спрашивали цену."""
        with self._lock:
            return time.time() - self._last_access
