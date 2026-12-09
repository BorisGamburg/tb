"""Тикер: подписка и данные одного символа.

ЧЕРНОВИК новой модели тикеров (proxy_server/ticker_model.md).
Пока нигде не используется.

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
  idle_time(), close().
Для пула (данные из WebSocketManager):
  put_data().

От WebSocketManager тикеру нужно только:
  subscribe(symbol)   - отправить подписку; не получилось - исключение;
  unsubscribe(symbol) - отписать (ждёт подтверждения не дольше 5 с).
Данные по подписке WebSocketManager кладёт через пул: pool.put_data().
"""
import threading
import time
from enum import Enum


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
    SUBSCRIBE_ATTEMPTS = 3      # попыток подписки
    FIRST_DATA_TIMEOUT = 5.0    # сколько ждём первые данные после подписки, с
    RETRY_PAUSE = 1.0           # пауза, если подписка отказала сразу, с
    STALE_DATA_LIMIT = 30.0     # данных нет дольше - тикер мёртв, с
    WAIT_TIMEOUT = 25.0         # сколько ждём, пока тикер подписывает
                                # или закрывает другой запрос, с

    def __init__(self, symbol: str, websocket_manager, logger):
        """Мгновенно: вызывается под блокировкой пула. Ни подписки, ни
        потоков."""
        self.symbol = symbol
        self.websocket_manager = websocket_manager
        self.logger = logger

        # Охраняет всё ниже
        self._lock = threading.Lock()

        self._state = TickerState.NEW
        self._bid: float | None = None
        self._ask: float | None = None
        self._last: float | None = None
        self._data_time = 0.0            # когда пришли последние данные
        self._last_access = time.time()  # когда последний раз спрашивали цену

    # ------------------------------------------------------------ данные

    def put_data(self, bid: float, ask: float, last: float) -> None:
        """Записать данные (поток pybit, через пул)."""
        with self._lock:
            self._bid = bid
            self._ask = ask
            self._last = last
            self._data_time = time.time()

    # ------------------------------------------------------------ цена

    def get_price(self) -> tuple[str, dict | None]:
        """Цена. «Новый» - подписаться (в потоке этого запроса), «занят»
        подпиской или закрытием - ждать, «готов» и мёртв - закрыть.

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
                with self._lock:
                    return PRICE, self._price()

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

        # READY
        silence = time.time() - self._data_time
        if silence > self.STALE_DATA_LIMIT:
            self.logger.warning(
                f"[TICKER] {self.symbol}: данных нет {silence:.0f} с - "
                f"тикер мёртв, закрываю"
            )
            self._state = TickerState.CLOSING
            return "close"

        return "price"

    def _price(self) -> dict:
        """Под self._lock."""
        return {
            "symbol": self.symbol,
            "bid": self._bid,
            "ask": self._ask,
            "last": self._last,
            "timestamp": self._data_time,
        }

    # ------------------------------------------------------------ подписка

    def _subscribe(self) -> None:
        """Подписка (только тот, кто перевёл NEW -> SUBSCRIBING).
        Удалось - READY. Не удалось - CLOSED и TickerError."""
        try:
            for attempt in range(1, self.SUBSCRIBE_ATTEMPTS + 1):
                started = time.time()
                try:
                    self.websocket_manager.subscribe(self.symbol)
                except Exception as e:
                    self.logger.warning(
                        f"[TICKER] {self.symbol}: попытка "
                        f"{attempt}/{self.SUBSCRIBE_ATTEMPTS}: {e!r}"
                    )
                    time.sleep(self.RETRY_PAUSE)
                    continue

                if self._wait_first_data(started):
                    with self._lock:
                        self._state = TickerState.READY
                    self.logger.info(f"[TICKER] {self.symbol}: подписан")
                    return

                self.logger.warning(
                    f"[TICKER] {self.symbol}: попытка "
                    f"{attempt}/{self.SUBSCRIBE_ATTEMPTS}: нет данных за "
                    f"{self.FIRST_DATA_TIMEOUT:g} с"
                )
                # Перед следующей попыткой - убрать неудачную подписку
                self.websocket_manager.unsubscribe(self.symbol)

        except BaseException:
            # Что бы ни случилось - тикер не остаётся в SUBSCRIBING навсегда
            self._close_after_failed_subscribe()
            raise

        self._close_after_failed_subscribe()
        raise TickerError(
            f"{self.symbol}: подписка не удалась за "
            f"{self.SUBSCRIBE_ATTEMPTS} попытки"
        )

    def _wait_first_data(self, started: float) -> bool:
        deadline = started + self.FIRST_DATA_TIMEOUT
        while time.time() < deadline:
            with self._lock:
                if self._data_time > started:
                    return True
            time.sleep(0.01)
        return False

    def _close_after_failed_subscribe(self) -> None:
        try:
            self.websocket_manager.unsubscribe(self.symbol)
        except Exception as e:
            self.logger.warning(f"[TICKER] {self.symbol}: отписка: {e!r}")
        with self._lock:
            self._state = TickerState.CLOSED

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
        """Отписка (только тот, кто перевёл в CLOSING). В любом случае
        заканчивается CLOSED: не подтвердили - считаем отписанным."""
        try:
            self.websocket_manager.unsubscribe(self.symbol)
        except Exception as e:
            self.logger.warning(f"[TICKER] {self.symbol}: отписка: {e!r}")
        finally:
            with self._lock:
                self._state = TickerState.CLOSED
        self.logger.info(f"[TICKER] {self.symbol}: закрыт")

    # ------------------------------------------------------------ сборщику

    def idle_time(self) -> float:
        """Сколько секунд у тикера не спрашивали цену."""
        with self._lock:
            return time.time() - self._last_access
