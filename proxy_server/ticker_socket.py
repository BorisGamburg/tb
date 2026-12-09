"""Сокет тикеров: pybit WebSocket и всё, что с ним делается.

ЧЕРНОВИК новой модели тикеров (proxy_server/ticker_model_v2.md).
Пока нигде не используется. Вырос из коровника (cowshed.py), но без вёдер:
куда раскладывать данные по символам, решает пул. Сокет отдаёт всё
пришедшее в одну функцию on_data(symbol, bid, ask, last).

Сокет сам ничего не решает: когда его менять, решает сторож.

Для WebSocketManager (а через него - для тикеров):
  subscribe(symbol)   - True: подписка отправлена (или уже была на этом
                        сокете). False: сейчас нельзя - сокета нет, не
                        подключён или его как раз меняют (штатно, тикер
                        повторит).
  unsubscribe(symbol) - True: отписан (или на этом сокете подписки и не
                        было). False: подтверждения не дождались за
                        UNSUBSCRIBE_TIMEOUT.
Для сторожа:
  has_socket(), is_connected(), last_data_time(),
  replace() - True: новый сокет заведён. False: не создался (штатно,
              сторож повторит; сокета пока нет).
  number    - номер текущего сокета (растёт при каждой замене).
Остановка proxy: close().

Исключения pybit, кроме перечисленных штатных случаев, не ловятся: это
настоящие ошибки.

Две блокировки:
  _lock       - поля (сокет, номер, время данных); держится мгновенно;
  _pybit_lock - всё, что трогает pybit-сокет, строго по одному: подписка,
                отписка, снятие сокета при замене (в pybit словарь подписок
                не защищён: одновременные подписка и отписка могут его
                сломать).

Вызов pybit может зависнуть (ticker_stream ждёт подключения без
ограничения по времени). Поэтому каждый вызов идёт в отдельном коротком
потоке, ждём его не дольше PYBIT_CALL_TIMEOUT. Не уложился - поток
бросаем (убить поток в Python нельзя), _pybit_lock освобождается,
в Telegram - сообщение со счётчиком брошенных потоков. Брошенный поток
безвреден: данные старого сокета выбрасываются по номеру.
"""
import threading
import time
from functools import partial
from typing import Callable

from pybit.unified_trading import WebSocket

from prog.proxy_server.timed_call import TimedCaller


# Куда сокет отдаёт данные: on_data(symbol, bid, ask, last)
OnData = Callable[[str, float, float, float], None]


def _create_bybit_websocket():
    return WebSocket(channel_type="linear", testnet=False)


class TickerSocket:
    CLOSE_TIMEOUT = 5.0         # сколько ждём закрытия старого сокета, с
    UNSUBSCRIBE_TIMEOUT = 5.0   # сколько ждём подтверждения отписки, с
    PYBIT_CALL_TIMEOUT = 5.0    # сколько ждём вызов pybit, с

    def __init__(
        self,
        logger,
        on_data: OnData,
        alert: Callable[[str, str], bool],
        create_websocket: Callable[[], object] = _create_bybit_websocket,
    ):
        self.logger = logger
        self._on_data = on_data
        self.alert = alert
        self._create_websocket = create_websocket

        self._lock = threading.Lock()
        self._pybit_lock = threading.Lock()

        self._websocket = None
        self._number = 0
        self._last_data = time.time()
        # Вызовы pybit с ограничением времени; помнит брошенные потоки
        self._timed = TimedCaller()

        # Первый сокет: не создался при старте proxy - настоящая ошибка
        self._websocket = self._create_websocket()
        self.logger.info("[TICKER WS] сокет №0 создан")

    # ------------------------------------------------------------ подписка

    @property
    def number(self) -> int:
        with self._lock:
            return self._number

    def subscribe(self, symbol: str) -> bool:
        """Отправить подписку. True - отправлена или уже есть на этом сокете.
        False - сейчас нельзя (штатно)."""
        with self._lock:
            websocket = self._websocket
            number = self._number

        if websocket is None:
            return False

        # pybit.ticker_stream ждёт подключения БЕЗ ограничения по времени.
        # На мёртвом сокете он завис бы навсегда - проверяем заранее.
        if not self._is_connected(websocket):
            return False

        topic = self._topic(symbol)
        with self._pybit_lock:
            with self._lock:
                if self._number != number:
                    return False        # сокет заменили, пока мы шли сюда

            if topic in websocket.get_subscription_topics():
                # Подписка осталась от прошлого тикера (сирота): данные по
                # ней уже идут в on_data, а значит, и в новый тикер
                self.logger.info(
                    f"[TICKER WS] {symbol}: уже подписан на сокете №{number}"
                )
                return True

            return self._pybit_subscribe(websocket, symbol, number)

    def unsubscribe(self, symbol: str) -> bool:
        """Отписать. True - отписан (или подписки здесь и не было).
        False - подтверждения не дождались."""
        with self._lock:
            websocket = self._websocket

        if websocket is None:
            return True                 # сокета нет - и подписки нет

        topic = self._topic(symbol)
        with self._pybit_lock:
            if topic not in websocket.get_subscription_topics():
                return True             # на этом сокете подписки нет
            if not self._pybit_unsubscribe(websocket, topic):
                return False

        # Ждём подтверждения уже без блокировки: Bybit ответит, и pybit
        # уберёт топик из своих подписок
        deadline = time.time() + self.UNSUBSCRIBE_TIMEOUT
        while time.time() < deadline:
            if topic not in websocket.get_subscription_topics():
                return True
            time.sleep(0.1)
        return False

    # ------------------------------------------------------------ сторожу

    def has_socket(self) -> bool:
        """Сокет есть (нет - прошлая замена не удалась)."""
        with self._lock:
            return self._websocket is not None

    def is_connected(self) -> bool:
        """pybit считает сокет подключённым."""
        with self._lock:
            websocket = self._websocket
        return websocket is not None and self._is_connected(websocket)

    def last_data_time(self) -> float:
        """Когда текущий сокет последний раз дал данные (по любому символу).
        После замены - время создания нового сокета."""
        with self._lock:
            return self._last_data

    def replace(self) -> bool:
        """Заменить сокет: новый номер, закрыть старый (не дольше
        CLOSE_TIMEOUT), завести новый. False - новый не создался, сокета
        пока нет (has_socket() False), сторож повторит."""
        # Под _pybit_lock: не посреди чьей-то подписки или отписки
        with self._pybit_lock:
            with self._lock:
                old = self._websocket
                self._websocket = None
                self._number += 1
                number = self._number

        if old is not None:
            self._close_websocket(old)

        try:
            new = self._create_websocket()
        except Exception as e:
            self.logger.error(f"[TICKER WS] сокет №{number} не создан: {e!r}")
            return False

        with self._lock:
            self._websocket = new
            self._last_data = time.time()

        self.logger.info(f"[TICKER WS] сокет №{number} создан")
        return True

    # ------------------------------------------------------------ данные

    def _on_message(self, message, number: int) -> None:
        """Callback pybit (его поток). Данные старого сокета - выбросить."""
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

    # ------------------------------------------------------------ pybit

    def _pybit_subscribe(self, websocket, symbol: str, number: int) -> bool:
        """pybit ticker_stream не дольше PYBIT_CALL_TIMEOUT. True - подписка
        отправлена. False - pybit завис (поток брошен). Исключение pybit -
        настоящая ошибка, идёт дальше. number - номер сокета: по нему потом
        выбрасываются сообщения старого сокета."""
        # Сообщения этой подписки - в _on_message с номером этого сокета
        on_message_of_this_socket = partial(self._on_message, number=number)
        send_subscription = partial(
            websocket.ticker_stream,
            symbol=symbol,
            callback=on_message_of_this_socket,
        )
        if self._timed.run(
            send_subscription, self.PYBIT_CALL_TIMEOUT, "TickerWSSubscribe"
        ):
            return True
        self._report_hung(f"подписка {symbol}")
        return False

    def _pybit_unsubscribe(self, websocket, topic: str) -> bool:
        """pybit unsubscribe не дольше PYBIT_CALL_TIMEOUT. True - отписка
        отправлена. False - pybit завис (поток брошен)."""
        send_unsubscription = partial(websocket.unsubscribe, topic)
        if self._timed.run(
            send_unsubscription, self.PYBIT_CALL_TIMEOUT, "TickerWSUnsubscribe"
        ):
            return True
        self._report_hung(f"отписка {topic}")
        return False

    def _report_hung(self, what: str) -> None:
        """Вызов pybit завис: лог и Telegram."""
        hung = self._timed.hung_now()
        self.logger.error(
            f"[TICKER WS] {what}: pybit не ответил за "
            f"{self.PYBIT_CALL_TIMEOUT:g} с - поток брошен "
            f"(сейчас висит: {hung})"
        )
        self.alert(
            "ticker_ws_hung",
            f"⚠️ proxy: вызов pybit завис ({what}), поток брошен.\n"
            f"Сейчас висит потоков: {hung}.\n"
            f"Работа продолжается; при удобном случае перезапусти proxy, "
            f"чтобы их убрать.",
        )

    @staticmethod
    def _topic(symbol: str) -> str:
        return f"tickers.{symbol}"

    @staticmethod
    def _is_connected(websocket) -> bool:
        try:
            return bool(websocket.is_connected())
        except Exception:
            return False

    def _close_websocket(self, websocket) -> None:
        """exit() у pybit может зависнуть на мёртвом сокете: ждём его не
        дольше CLOSE_TIMEOUT, потом бросаем. Ошибка закрытия - только в
        лог: сокет всё равно выбрасываем."""
        try:
            closed = self._timed.run(
                websocket.exit, self.CLOSE_TIMEOUT, "TickerWSClose"
            )
        except Exception as e:
            self.logger.warning(f"[TICKER WS] ошибка при закрытии: {e!r}")
            return

        if not closed:
            self.logger.warning(
                f"[TICKER WS] старый сокет не закрылся за "
                f"{self.CLOSE_TIMEOUT:g} с - бросаем его"
            )

    # ------------------------------------------------------------ остановка

    def close(self) -> None:
        """Закрыть сокет при остановке proxy (сторожа останавливают раньше)."""
        with self._lock:
            websocket = self._websocket
            self._websocket = None
        if websocket is not None:
            self._close_websocket(websocket)
