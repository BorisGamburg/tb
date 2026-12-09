"""Сокет тикеров: держит корову и меняет её.

ЧЕРНОВИК новой модели тикеров (proxy_server/ticker_model_v2.md).
Пока нигде не используется. Вырос из коровника (cowshed.py), но без вёдер:
куда раскладывать данные по символам, решает пул. Сокет отдаёт всё
пришедшее в одну функцию on_data(symbol, bid, ask, last).

Корова (cow.py) - обёртка над pybit WebSocket. Сокет pybit не видит.
Сокет сам ничего не решает: когда менять корову, решает сторож.

Для WebSocketManager (а через него - для тикеров):
  subscribe(symbol)   - True: подписка отправлена (или уже была у этой
                        коровы). False: сейчас нельзя - коровы нет, не
                        подключена, её как раз меняют или pybit завис
                        (штатно, тикер повторит).
  unsubscribe(symbol) - True: отписан (или у этой коровы подписки и не
                        было). False: подтверждения не дождались.
Для сторожа:
  has_cow(), is_connected(), last_data_time(),
  replace() - True: новая корова заведена. False: не создалась (штатно,
              сторож повторит; коровы пока нет).
  number    - номер текущей коровы (растёт при каждой замене).
Остановка proxy: close().

Две блокировки:
  _lock      - поля (корова, номер, время данных); держится мгновенно;
  _cow_lock  - всё, что трогает корову, строго по одному: подписка,
               отписка, снятие коровы при замене (в pybit словарь подписок
               не защищён). Держится не дольше Cow.CALL_TIMEOUT: корова
               сама ограничивает свои вызовы по времени.
"""
import threading
import time
from functools import partial
from typing import Callable

from prog.proxy_server.cow import Cow
from prog.proxy_server.timed_call import TimedCaller


# Куда сокет отдаёт данные: on_data(symbol, bid, ask, last)
OnData = Callable[[str, float, float, float], None]


class TickerSocket:
    UNSUBSCRIBE_TIMEOUT = 5.0   # сколько ждём подтверждения отписки, с

    def __init__(
        self,
        logger,
        on_data: OnData,
        alert: Callable[[str, str], bool],
        create_cow: Callable[..., Cow] = Cow,
    ):
        """create_cow(timed, logger, alert) - завести корову (для тестов
        подменяется)."""
        self.logger = logger
        self._on_data = on_data
        self.alert = alert
        self._create_cow = create_cow

        # Общий для всех коров: счёт зависших потоков - по всем вместе
        self._timed = TimedCaller()

        self._lock = threading.Lock()
        self._cow_lock = threading.Lock()

        self._cow: Cow | None = None
        self._number = 0
        self._last_data = time.time()

        # Первая корова: не создалась при старте proxy - настоящая ошибка
        self._cow = self._new_cow()
        self.logger.info("[TICKER WS] корова №0 заведена")

    # ------------------------------------------------------------ подписка

    @property
    def number(self) -> int:
        with self._lock:
            return self._number

    def subscribe(self, symbol: str) -> bool:
        """Отправить подписку. True - отправлена или уже есть у этой коровы.
        False - сейчас нельзя (штатно)."""
        with self._lock:
            cow = self._cow
            number = self._number

        if cow is None:
            return False

        with self._cow_lock:
            with self._lock:
                if self._number != number:
                    return False        # корову заменили, пока мы шли сюда

            if cow.has_subscription(symbol):
                # Подписка осталась от прошлого тикера (сирота): данные по
                # ней уже идут в on_data, а значит, и в новый тикер
                self.logger.info(
                    f"[TICKER WS] {symbol}: уже подписан у коровы №{number}"
                )
                return True

            # Сообщения этой подписки - в _on_message с номером этой коровы
            on_message_of_this_cow = partial(self._on_message, number=number)
            return cow.send_subscription(symbol, on_message_of_this_cow)

    def unsubscribe(self, symbol: str) -> bool:
        """Отписать. True - отписан (или подписки здесь и не было).
        False - подтверждения не дождались."""
        with self._lock:
            cow = self._cow

        if cow is None:
            return True                 # коровы нет - и подписки нет

        with self._cow_lock:
            if not cow.has_subscription(symbol):
                return True             # у этой коровы подписки нет
            if not cow.send_unsubscription(symbol):
                return False

        # Ждём подтверждения уже без блокировки: Bybit ответит, и подписка
        # у коровы пропадёт
        deadline = time.time() + self.UNSUBSCRIBE_TIMEOUT
        while time.time() < deadline:
            if not cow.has_subscription(symbol):
                return True
            time.sleep(0.1)
        return False

    # ------------------------------------------------------------ сторожу

    def has_cow(self) -> bool:
        """Корова есть (нет - прошлая замена не удалась)."""
        with self._lock:
            return self._cow is not None

    def is_connected(self) -> bool:
        """Корова есть и подключена."""
        with self._lock:
            cow = self._cow
        return cow is not None and cow.is_connected()

    def last_data_time(self) -> float:
        """Когда текущая корова последний раз дала данные (по любому
        символу). После замены - время заведения новой коровы."""
        with self._lock:
            return self._last_data

    def replace(self) -> bool:
        """Заменить корову: новый номер, закрыть старую, завести новую.
        False - новая не завелась, коровы пока нет (has_cow() False),
        сторож повторит."""
        # Под _cow_lock: не посреди чьей-то подписки или отписки
        with self._cow_lock:
            with self._lock:
                old = self._cow
                self._cow = None
                self._number += 1
                number = self._number

        if old is not None:
            old.close()

        try:
            new = self._new_cow()
        except Exception as e:
            self.logger.error(f"[TICKER WS] корова №{number} не заведена: {e!r}")
            return False

        with self._lock:
            self._cow = new
            self._last_data = time.time()

        self.logger.info(f"[TICKER WS] корова №{number} заведена")
        return True

    # ------------------------------------------------------------ данные

    def _on_message(self, message, number: int) -> None:
        """Callback pybit (его поток). Данные старой коровы - выбросить."""
        try:
            data = message["data"]
            symbol = data["symbol"]
            bid = float(data["bid1Price"])
            ask = float(data["ask1Price"])
            last = float(data["lastPrice"])
        except (KeyError, TypeError, ValueError) as e:
            self.logger.warning(f"[TICKER WS] непонятное сообщение: {e!r}")
            return

        with self._lock:
            if number != self._number:
                return
            self._last_data = time.time()

        # Дальше - без блокировки сокета
        self._on_data(symbol, bid, ask, last)

    # ------------------------------------------------------------ внутреннее

    def _new_cow(self) -> Cow:
        return self._create_cow(self._timed, self.logger, self.alert)

    # ------------------------------------------------------------ остановка

    def close(self) -> None:
        """Закрыть корову при остановке proxy (сторожа останавливают раньше)."""
        with self._lock:
            cow = self._cow
            self._cow = None
        if cow is not None:
            cow.close()
