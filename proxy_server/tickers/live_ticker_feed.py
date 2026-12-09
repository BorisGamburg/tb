"""LiveTickerFeed: живой поток тикеров. Держит текущий BybitFeed (одно
соединение с Bybit) и меняет его, когда тот умер. Снаружи - один
бессмертный поток тикеров, хотя внутри соединения меняются.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model_v2.md).
Пока нигде не используется. Вырос из коровника (cowshed.py), но без вёдер:
куда раскладывать данные по символам, решает пул. LiveTickerFeed отдаёт всё
пришедшее в одну функцию on_data(symbol, bid, ask, last).

BybitFeed (bybit_feed.py) - обёртка над pybit WebSocket. LiveTickerFeed
pybit не видит. Сам ничего не решает: когда менять feed, решает сторож.

Для WebSocketManager (а через него - для тикеров):
  subscribe(symbol)   - True: подписка отправлена (или уже была у этого
                        feed). False: сейчас нельзя - feed нет, не
                        подключён, его как раз меняют или pybit завис
                        (штатно, тикер повторит).
  unsubscribe(symbol) - True: отписан (или у этого feed подписки и не
                        было). False: подтверждения не дождались.
  has_subscription(symbol) - есть ли подписка у текущего feed (тикер
                        проверяет это перед тем, как отдать цену).
Для сторожа:
  has_feed(), is_connected(), subscription_count(),
  last_data_time()     - когда пришли последние данные;
  last_activity_time() - последние данные или последняя отправленная
                         подписка (по нему сторож судит, молчит ли feed:
                         новая подписка даёт feed время прислать данные),
  replace() - True: новый feed заведён. False: не создался (штатно,
              сторож повторит; feed пока нет).
  number    - номер текущего feed (растёт при каждой замене).
Остановка proxy: close().

Две блокировки:
  _lock      - поля (feed, номер, время данных); держится мгновенно;
  _feed_lock - всё, что трогает feed, строго по одному: подписка,
               отписка, снятие feed при замене (в pybit словарь подписок
               не защищён). Держится не дольше BybitFeed.CALL_TIMEOUT:
               feed сам ограничивает свои вызовы по времени.
"""
import threading
import time
from functools import partial
from typing import Callable

from prog.proxy_server.tickers.bybit_feed import BybitFeed
from prog.utils.timed_call import TimedCaller


# Куда LiveTickerFeed отдаёт данные: on_data(symbol, bid, ask, last)
OnData = Callable[[str, float, float, float], None]


class LiveTickerFeed:
    UNSUBSCRIBE_TIMEOUT = 5.0   # сколько ждём подтверждения отписки, с

    def __init__(
        self,
        logger,
        on_data: OnData,
        alert: Callable[[str, str], bool],
        create_feed: Callable[..., BybitFeed] = BybitFeed,
    ):
        """create_feed(timed, logger, alert) - завести feed (для тестов
        подменяется)."""
        self.logger = logger
        self._on_data = on_data
        self.alert = alert
        self._create_feed = create_feed

        # Общий для всех feed: счёт зависших потоков - по всем вместе
        self._timed = TimedCaller()

        self._lock = threading.Lock()
        self._feed_lock = threading.Lock()

        self._feed: BybitFeed | None = None
        self._number = 0
        self._last_data = time.time()       # последние данные
        self._last_activity = time.time()   # последние данные или подписка

        # Первый feed: не создался при старте proxy - настоящая ошибка
        self._feed = self._new_feed()
        self.logger.info("[TICKER WS] feed №0 заведён")

    # ------------------------------------------------------------ подписка

    @property
    def number(self) -> int:
        with self._lock:
            return self._number

    def subscribe(self, symbol: str) -> bool:
        """Отправить подписку. True - отправлена или уже есть у этого feed.
        False - сейчас нельзя (штатно)."""
        with self._lock:
            feed = self._feed
            number = self._number

        if feed is None:
            return False

        with self._feed_lock:
            with self._lock:
                if self._number != number:
                    return False        # feed заменили, пока мы шли сюда

            if feed.has_subscription(symbol):
                # Подписка осталась от прошлого тикера (сирота): данные по
                # ней уже идут в on_data, а значит, и в новый тикер
                self.logger.info(
                    f"[TICKER WS] {symbol}: уже подписан у feed №{number}"
                )
                return True

            # Сообщения этой подписки - в _on_message с номером этого feed
            on_message_of_this_feed = partial(self._on_message, number=number)
            sent = feed.send_subscription(symbol, on_message_of_this_feed)

        if sent:
            # Новая подписка: дать feed время прислать данные, прежде чем
            # сторож сочтёт его молчащим
            with self._lock:
                self._last_activity = time.time()
        return sent

    def unsubscribe(self, symbol: str) -> bool:
        """Отписать. True - отписан (или подписки здесь и не было).
        False - подтверждения не дождались."""
        with self._lock:
            feed = self._feed

        if feed is None:
            return True                 # feed нет - и подписки нет

        with self._feed_lock:
            if not feed.has_subscription(symbol):
                return True             # у этого feed подписки нет
            if not feed.send_unsubscription(symbol):
                return False

        # Ждём подтверждения уже без блокировки: Bybit ответит, и подписка
        # у feed пропадёт
        deadline = time.time() + self.UNSUBSCRIBE_TIMEOUT
        while time.time() < deadline:
            if not feed.has_subscription(symbol):
                return True
            time.sleep(0.1)
        return False

    def has_subscription(self, symbol: str) -> bool:
        """Есть ли у текущего feed подписка на symbol. Feed нет - нет.
        Быстро, без _feed_lock: тикер спрашивает это на каждый запрос цены."""
        with self._lock:
            feed = self._feed
        return feed is not None and feed.has_subscription(symbol)

    # ------------------------------------------------------------ сторожу

    def has_feed(self) -> bool:
        """Feed есть (нет - прошлая замена не удалась)."""
        with self._lock:
            return self._feed is not None

    def is_connected(self) -> bool:
        """Feed есть и подключён."""
        with self._lock:
            feed = self._feed
        return feed is not None and feed.is_connected()

    def subscription_count(self) -> int:
        """Сколько подписок у текущего feed (нет feed - 0)."""
        with self._lock:
            feed = self._feed
        return feed.subscription_count() if feed is not None else 0

    def last_data_time(self) -> float:
        """Когда текущий feed последний раз дал данные (по любому
        символу)."""
        with self._lock:
            return self._last_data

    def last_activity_time(self) -> float:
        """Последние данные или последняя отправленная подписка. После
        замены - время заведения нового feed."""
        with self._lock:
            return self._last_activity

    def replace(self) -> bool:
        """Заменить feed: новый номер, закрыть старый, завести новый.
        False - новый не завёлся, feed пока нет (has_feed() False),
        сторож повторит."""
        # Под _feed_lock: не посреди чьей-то подписки или отписки
        with self._feed_lock:
            with self._lock:
                old = self._feed
                self._feed = None
                self._number += 1
                number = self._number

        if old is not None:
            old.close()

        try:
            new = self._new_feed()
        except Exception as e:
            self.logger.error(f"[TICKER WS] feed №{number} не заведён: {e!r}")
            return False

        with self._lock:
            self._feed = new
            self._last_activity = time.time()

        self.logger.info(f"[TICKER WS] feed №{number} заведён")
        return True

    # ------------------------------------------------------------ данные

    def _on_message(self, message, number: int) -> None:
        """Callback pybit (его поток). Данные старого feed - выбросить."""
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
            now = time.time()
            self._last_data = now
            self._last_activity = now

        # Дальше - без блокировки
        self._on_data(symbol, bid, ask, last)

    # ------------------------------------------------------------ внутреннее

    def _new_feed(self) -> BybitFeed:
        return self._create_feed(self._timed, self.logger, self.alert)

    # ------------------------------------------------------------ остановка

    def close(self) -> None:
        """Закрыть feed при остановке proxy (сторожа останавливают раньше)."""
        with self._lock:
            feed = self._feed
            self._feed = None
        if feed is not None:
            feed.close()
