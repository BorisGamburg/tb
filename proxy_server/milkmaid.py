"""Доярка: подписка и данные одного символа.

Milkmaid отвечает только за свою подписку и своё молоко (bid, ask, last).
Коровник (Cowshed) наливает молоко коровы в ведро доярки - метод bucket().
Корову доярка не трогает: только просит коровник подписать или отписать
символ.

get() - бот просит цену. Перед тем как отдать молоко, доярка при
необходимости чинит себя:
  - не подписана                         -> подписаться;
  - корову заменили (номер другой)       -> подписаться у новой коровы;
  - корова та же, молока нет дольше
    STALE_MILK_LIMIT                     -> переподписаться.

Подписка - до SUBSCRIBE_ATTEMPTS попыток. Каждая попытка:
  1. connection.unsubscribe(symbol) - сначала всё чисто (если отписывать
     нечего, ничего не происходит);
  2. connection.subscribe(symbol, self.bucket);
  3. ждать первое молоко не дольше FIRST_MILK_TIMEOUT.
Все попытки неудачны - MilkmaidError (бот получит ошибку).

Состояния (меняются только под своей блокировкой):
  UNSUBSCRIBED  - не подписана;
  SUBSCRIBING   - кто-то из запросов подписывает её прямо сейчас;
  SUBSCRIBED    - подписана, молоко идёт;
  UNSUBSCRIBING - сборщик мусора её отписывает.
Подписывает или отписывает всегда кто-то один, остальные запросы того же
символа ждут (не дольше BUSY_WAIT_TIMEOUT).
"""
import threading
import time
from enum import Enum

from prog.proxy_server.cowshed import CowshedError


class MilkmaidState(Enum):
    UNSUBSCRIBED = "unsubscribed"
    SUBSCRIBING = "subscribing"
    SUBSCRIBED = "subscribed"
    UNSUBSCRIBING = "unsubscribing"


class MilkmaidError(Exception):
    """Цену отдать нельзя: подписка не удалась или не дождались другого
    запроса, который подписывает этот символ."""


class Milkmaid:
    SUBSCRIBE_ATTEMPTS = 3       # попыток подписки
    FIRST_MILK_TIMEOUT = 5.0     # сколько ждём первое молоко после подписки, с
    RETRY_PAUSE = 1.0            # пауза, если корова отказала сразу, с
    STALE_MILK_LIMIT = 30.0      # молока нет дольше - подписка сломалась, с
    BUSY_WAIT_TIMEOUT = 20.0     # сколько ждём, пока символ подписывает другой, с

    def __init__(self, symbol: str, connection, logger):
        self.symbol = symbol
        self.connection = connection
        self.logger = logger

        # Защищает всё ниже
        self._lock = threading.Lock()

        self.state = MilkmaidState.UNSUBSCRIBED
        self.bid: float | None = None
        self.ask: float | None = None
        self.last: float | None = None
        self.last_milk = 0.0           # когда пришло последнее молоко
        self.has_milk = False          # пришло ли молоко после подписки
        self.cow_number: int | None = None   # у какой коровы подписана
        self.last_access = 0.0         # когда последний раз спрашивали цену

    # ------------------------------------------------------------ ведро

    def bucket(self, bid: float, ask: float, last: float) -> None:
        """Ведро: сюда корова наливает молоко (из потока pybit)."""
        with self._lock:
            self.bid = bid
            self.ask = ask
            self.last = last
            self.last_milk = time.time()
            self.has_milk = True

    # ------------------------------------------------------------ цена

    def get(self) -> dict:
        """Отдать цену (при необходимости сначала подписаться)."""
        deadline = time.time() + self.BUSY_WAIT_TIMEOUT

        while True:
            with self._lock:
                self.last_access = time.time()
                action = self._decide()
                if action == "subscribe":
                    self.state = MilkmaidState.SUBSCRIBING

            if action == "milk":
                return self._milk()

            if action == "subscribe":
                self._subscribe()
                return self._milk()

            # "wait": символ подписывает или отписывает другой запрос
            if time.time() >= deadline:
                raise MilkmaidError(
                    f"{self.symbol}: не дождались подписки другим запросом "
                    f"за {self.BUSY_WAIT_TIMEOUT:g} с"
                )
            time.sleep(0.01)

    def _decide(self) -> str:
        """Что делать сейчас (под self._lock): milk / subscribe / wait."""
        if self.state == MilkmaidState.UNSUBSCRIBED:
            return "subscribe"

        if self.state in (
            MilkmaidState.SUBSCRIBING,
            MilkmaidState.UNSUBSCRIBING,
        ):
            return "wait"

        # SUBSCRIBED
        current_cow = self.connection.cow_number
        if self.cow_number != current_cow:
            self.logger.info(
                f"[MILKMAID] {self.symbol}: корова заменена "
                f"(№{self.cow_number} -> №{current_cow}), подписка у новой"
            )
            return "subscribe"

        silence = time.time() - self.last_milk
        if silence > self.STALE_MILK_LIMIT:
            self.logger.warning(
                f"[MILKMAID] {self.symbol}: молока нет {silence:.0f} с, "
                f"переподписка"
            )
            return "subscribe"

        return "milk"

    def _milk(self) -> dict:
        with self._lock:
            if self.bid is None:
                raise MilkmaidError(f"{self.symbol}: молока ещё не было")
            return {
                "symbol": self.symbol,
                "bid": self.bid,
                "ask": self.ask,
                "last": self.last,
                "timestamp": self.last_milk,
            }

    # ------------------------------------------------------------ подписка

    def _subscribe(self) -> None:
        """Подписка (вызывает только тот, кто поставил SUBSCRIBING)."""
        try:
            for attempt in range(1, self.SUBSCRIBE_ATTEMPTS + 1):
                with self._lock:
                    self.has_milk = False

                try:
                    # Сначала всё чисто, потом подписка
                    self.connection.unsubscribe(self.symbol)
                    cow_number = self.connection.subscribe(
                        self.symbol, self.bucket
                    )
                except CowshedError as e:
                    self.logger.warning(
                        f"[MILKMAID] {self.symbol}: попытка "
                        f"{attempt}/{self.SUBSCRIBE_ATTEMPTS}: {e}"
                    )
                    time.sleep(self.RETRY_PAUSE)
                    continue

                if self._wait_first_milk():
                    with self._lock:
                        self.state = MilkmaidState.SUBSCRIBED
                        self.cow_number = cow_number
                    return

                self.logger.warning(
                    f"[MILKMAID] {self.symbol}: попытка "
                    f"{attempt}/{self.SUBSCRIBE_ATTEMPTS}: нет молока за "
                    f"{self.FIRST_MILK_TIMEOUT:g} с"
                )

            # Все попытки неудачны: убрать ведро, чтобы корова не ждала
            # молока по этому символу
            self.connection.unsubscribe(self.symbol)
            raise MilkmaidError(
                f"{self.symbol}: подписка не удалась за "
                f"{self.SUBSCRIBE_ATTEMPTS} попытки"
            )

        except BaseException:
            # Что бы ни случилось - не оставлять SUBSCRIBING навсегда
            with self._lock:
                if self.state == MilkmaidState.SUBSCRIBING:
                    self.state = MilkmaidState.UNSUBSCRIBED
            raise

    def _wait_first_milk(self) -> bool:
        deadline = time.time() + self.FIRST_MILK_TIMEOUT
        while time.time() < deadline:
            with self._lock:
                if self.has_milk:
                    return True
            time.sleep(0.01)
        return False

    # ------------------------------------------------------------ отписка

    def unsubscribe(self) -> bool:
        """Отписка (сборщик мусора). False - доярка сейчас занята или не
        подписана, отписывать нечего."""
        with self._lock:
            if self.state != MilkmaidState.SUBSCRIBED:
                return False
            self.state = MilkmaidState.UNSUBSCRIBING

        try:
            self.connection.unsubscribe(self.symbol)
        finally:
            with self._lock:
                self.state = MilkmaidState.UNSUBSCRIBED
                self.bid = self.ask = self.last = None
                self.has_milk = False
                self.cow_number = None

        self.logger.info(f"[MILKMAID] {self.symbol}: отписана")
        return True
