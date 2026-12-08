"""Соединение с потоком тикеров Bybit.

Корова (self._cow) - экземпляр WebSocket pybit. TickerConnection умеет с ней
работать, но сам ничего не решает: когда корову менять, решает сторож
(watchman.py).

Про тикеры («доярок») TickerConnection ничего не знает: у него есть только
таблица «символ -> ведро» (функция on_data доярки), куда он наливает
пришедшие данные (молоко).

Для доярок:
  - cow_number - номер текущей коровы (меняется при каждой замене);
  - subscribe(symbol, on_data) / unsubscribe(symbol).

Для сторожа:
  - has_cow(), is_cow_connected(), buckets_count(), last_milk_time();
  - replace_cow() - закрыть старую корову (не дольше CLOSE_TIMEOUT) и завести
    новую. Доярки замечают замену по cow_number и переподписываются сами.
"""
import threading
import time
from typing import Callable

from pybit.unified_trading import WebSocket


# Ведро доярки: on_data(bid, ask, last)
Bucket = Callable[[float, float, float], None]


class TickerConnectionError(Exception):
    """Подписка не удалась: коровы сейчас нет, её заменили во время подписки
    или старая подписка не отписалась. Доярка просто пробует ещё раз."""


def _create_bybit_websocket():
    return WebSocket(channel_type="linear", testnet=False)


class TickerConnection:
    CLOSE_TIMEOUT = 5.0        # сколько ждём закрытия старой коровы, с
    UNSUBSCRIBE_TIMEOUT = 5.0  # сколько ждём подтверждения отписки, с

    def __init__(
        self,
        logger,
        create_cow: Callable[[], object] = _create_bybit_websocket,
    ):
        self.logger = logger
        self._create_cow = create_cow

        # Защищает: _cow, _cow_number, _buckets, _last_milk
        self._lock = threading.Lock()

        self._cow = None
        self._cow_number = 0
        self._buckets: dict[str, Bucket] = {}
        self._last_milk = time.time()

        # Первая корова: при старте proxy ошибка подключения - сразу ошибка
        self._cow = self._create_cow()
        self.logger.info("[TICKER WS] корова №0 создана")

    # ------------------------------------------------------------ для доярок

    @property
    def cow_number(self) -> int:
        """Номер текущей коровы. Меняется при каждой замене."""
        with self._lock:
            return self._cow_number

    def subscribe(self, symbol: str, on_data: Bucket) -> int:
        """Подписать символ: данные пойдут в on_data. Возвращает номер
        коровы, у которой подписан.

        Только подписка: если ведро этого символа у коровы уже стоит -
        отказ, существующая подписка не трогается. Переподписка - это
        unsubscribe(symbol), потом subscribe(symbol, on_data); её делает
        доярка.

        TickerConnectionError - не получилось, доярка пробует ещё раз."""
        with self._lock:
            websocket = self._cow
            number = self._cow_number
            if symbol in self._buckets:
                raise TickerConnectionError(
                    f"{symbol}: уже подписан у коровы №{number}"
                )

        if websocket is None:
            raise TickerConnectionError(
                f"{symbol}: коровы сейчас нет (идёт замена)"
            )

        # pybit.ticker_stream ждёт подключения БЕЗ ограничения по времени
        # (while not is_connected: sleep). На мёртвой корове он бы завис
        # навсегда - поэтому проверяем подключение заранее.
        if not self._is_connected(websocket):
            raise TickerConnectionError(f"{symbol}: корова не подключена")

        with self._lock:
            if self._cow_number != number:
                raise TickerConnectionError(
                    f"{symbol}: корову заменили во время подписки"
                )
            self._buckets[symbol] = on_data

        # Отправка вне блокировки: если pybit всё же задержится, сторож и
        # молоко других символов не встанут. Если корову заменят в этот
        # момент, подписка уйдёт в старую: молока по ней не будет (номер
        # другой), и доярка просто попробует ещё раз.
        try:
            websocket.ticker_stream(
                symbol=symbol,
                callback=lambda message, n=number: self._on_message(
                    message, n
                ),
            )
        except Exception as e:
            with self._lock:
                if self._cow_number == number:
                    self._buckets.pop(symbol, None)
            raise TickerConnectionError(
                f"{symbol}: подписка не отправлена: {e!r}"
            ) from e

        return number

    def unsubscribe(self, symbol: str) -> bool:
        """Отписать символ. True - отписан (или у этой коровы его и не было)."""
        with self._lock:
            websocket = self._cow
            present = symbol in self._buckets
            self._buckets.pop(symbol, None)

        if not present or websocket is None:
            return True

        return self._unsubscribe_websocket(websocket, symbol)

    # ------------------------------------------------------------ для сторожа

    def has_cow(self) -> bool:
        """Корова есть (нет - прошлая замена не удалась)."""
        with self._lock:
            return self._cow is not None

    def is_cow_connected(self) -> bool:
        """pybit считает корову подключённой."""
        with self._lock:
            websocket = self._cow
        return websocket is not None and self._is_connected(websocket)

    def buckets_count(self) -> int:
        """Сколько вёдер подставлено (сколько символов ждут молока)."""
        with self._lock:
            return len(self._buckets)

    def last_milk_time(self) -> float:
        """Когда текущая корова последний раз дала молоко (по любому
        символу). При замене коровы - время создания новой."""
        with self._lock:
            return self._last_milk

    def replace_cow(self) -> int:
        """Заменить корову: убрать старую, закрыть её (не дольше
        CLOSE_TIMEOUT), завести новую. Возвращает номер новой коровы.
        Новую завести не удалось - исключение, коровы нет (has_cow False)."""
        # 1. Убрать старую: доярки по номеру поймут, что подписки пропали
        with self._lock:
            old_websocket = self._cow
            self._cow = None
            self._buckets = {}
            self._cow_number += 1
            cow_number = self._cow_number

        # 2. Закрыть старую
        if old_websocket is not None:
            self._close_websocket(old_websocket)

        # 3. Завести новую
        new = self._create_cow()

        with self._lock:
            self._cow = new
            self._last_milk = time.time()

        self.logger.info(f"[TICKER WS] корова №{cow_number} создана")
        return cow_number

    # ------------------------------------------------------------ молоко

    def _on_message(self, message, number: int) -> None:
        """Callback pybit (его поток): отметить «корова жива» и налить
        данные в ведро символа. Сообщения старой коровы выбрасываются."""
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
            if number != self._cow_number:
                return
            self._last_milk = time.time()
            bucket = self._buckets.get(symbol)

        # Ведро - вне блокировки: у доярки своя блокировка
        if bucket is not None:
            bucket(bid, ask, last)

    # ------------------------------------------------------------ pybit

    @staticmethod
    def _is_connected(websocket) -> bool:
        try:
            return bool(websocket.is_connected())
        except Exception:
            return False

    def _close_websocket(self, websocket) -> None:
        """exit() у pybit может зависнуть на мёртвой корове: ждём его в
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
                f"[TICKER WS] старая корова не закрылась за "
                f"{self.CLOSE_TIMEOUT:g} с - бросаем её"
            )

    def _safe_exit(self, websocket) -> None:
        try:
            websocket.exit()
        except Exception as e:
            self.logger.warning(f"[TICKER WS] ошибка при закрытии: {e!r}")

    def _unsubscribe_websocket(self, websocket, symbol: str) -> bool:
        """Отписка в pybit и ожидание подтверждения (топик пропал из
        подписок коровы)."""
        topic = f"tickers.{symbol}"
        try:
            websocket.unsubscribe(topic)
        except Exception as e:
            self.logger.warning(f"[TICKER WS] {symbol}: отписка: {e!r}")
            return False

        deadline = time.time() + self.UNSUBSCRIBE_TIMEOUT
        while time.time() < deadline:
            try:
                if topic not in websocket.get_subscription_topics():
                    return True
            except Exception:
                return False
            time.sleep(0.1)
        return False

    # ------------------------------------------------------------ остановка

    def close(self) -> None:
        """Закрыть корову при остановке proxy (сторожа останавливают раньше)."""
        with self._lock:
            websocket = self._cow
            self._cow = None
            self._buckets = {}
        if websocket is not None:
            self._close_websocket(websocket)