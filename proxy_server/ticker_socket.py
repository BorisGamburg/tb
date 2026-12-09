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
  _pybit_lock - вызовы pybit subscribe/unsubscribe строго по одному
                (в pybit словарь подписок не защищён: одновременные
                подписка и отписка могут его сломать).
"""
import threading
import time
from typing import Callable

from pybit.unified_trading import WebSocket


# Куда сокет отдаёт данные: on_data(symbol, bid, ask, last)
OnData = Callable[[str, float, float, float], None]


def _create_bybit_websocket():
    return WebSocket(channel_type="linear", testnet=False)


class TickerSocket:
    CLOSE_TIMEOUT = 5.0         # сколько ждём закрытия старого сокета, с
    UNSUBSCRIBE_TIMEOUT = 5.0   # сколько ждём подтверждения отписки, с

    def __init__(
        self,
        logger,
        on_data: OnData,
        create_websocket: Callable[[], object] = _create_bybit_websocket,
    ):
        self.logger = logger
        self._on_data = on_data
        self._create_websocket = create_websocket

        self._lock = threading.Lock()
        self._pybit_lock = threading.Lock()

        self._websocket = None
        self._number = 0
        self._last_data = time.time()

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

            websocket.ticker_stream(
                symbol=symbol,
                callback=lambda message, n=number: self._on_message(message, n),
            )
        return True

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
            websocket.unsubscribe(topic)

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
        """exit() у pybit может зависнуть на мёртвом сокете: ждём его в
        отдельном потоке не дольше CLOSE_TIMEOUT, потом бросаем."""
        closer = threading.Thread(
            target=self._safe_exit,
            args=(websocket,),
            daemon=True,
            name="TickerWSClose",
        )
        closer.start()
        closer.join(self.CLOSE_TIMEOUT)
        if closer.is_alive():
            self.logger.warning(
                f"[TICKER WS] старый сокет не закрылся за "
                f"{self.CLOSE_TIMEOUT:g} с - бросаем его"
            )

    def _safe_exit(self, websocket) -> None:
        try:
            websocket.exit()
        except Exception as e:
            self.logger.warning(f"[TICKER WS] ошибка при закрытии: {e!r}")

    # ------------------------------------------------------------ остановка

    def close(self) -> None:
        """Закрыть сокет при остановке proxy (сторожа останавливают раньше)."""
        with self._lock:
            websocket = self._websocket
            self._websocket = None
        if websocket is not None:
            self._close_websocket(websocket)
