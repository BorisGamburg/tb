"""BybitFeed: поток данных с Bybit в реальном времени - обёртка над одним
pybit WebSocket.

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model_v2.md).

Здесь собрано всё, что касается именно pybit, и все его странности:
  - ticker_stream ждёт подключения без ограничения по времени - на
    отключённом feed подписку даже не отправляем;
  - любой вызов pybit может зависнуть - каждый идёт через TimedCaller,
    не дольше CALL_TIMEOUT; зависший поток брошен, в Telegram сообщение;
  - exit() может зависнуть на мёртвом сокете - тоже не дольше
    CLOSE_TIMEOUT.

Номеров, замены, блокировок здесь нет: это забота LiveTickerFeed
(live_ticker_feed.py). Он pybit не видит, только BybitFeed. Отказаться от pybit - значит
переписать только этот модуль.

Исключения pybit, кроме перечисленных штатных случаев, не ловятся: это
настоящие ошибки.
"""
from functools import partial
from typing import Callable

from pybit.unified_trading import WebSocket

from prog.utils.timed_call import TimedCaller


def _create_bybit_websocket():
    return WebSocket(channel_type="linear", testnet=False)


class BybitFeed:
    CALL_TIMEOUT = 5.0      # сколько ждём вызов pybit (подписка/отписка), с
    CLOSE_TIMEOUT = 5.0     # сколько ждём закрытия, с

    def __init__(
        self,
        timed: TimedCaller,
        logger,
        alert: Callable[[str, str], bool],
        create_websocket: Callable[[], object] = _create_bybit_websocket,
    ):
        """Создаёт pybit WebSocket (подключается). Не получилось -
        исключение pybit. timed - общий для всех feed одного LiveTickerFeed: счёт
        зависших потоков идёт по всем вместе."""
        self._timed = timed
        self.logger = logger
        self.alert = alert
        self._websocket = create_websocket()

    # ------------------------------------------------------------ подписка

    def send_subscription(self, symbol: str, callback) -> bool:
        """Отправить подписку на тикер symbol, данные пойдут в
        callback(message). True - отправлена. False - нельзя: feed не
        подключён или pybit завис (поток брошен)."""
        # pybit перед отправкой ждёт подключения без ограничения по
        # времени - на отключённом feed даже не пробуем
        if not self.is_connected():
            return False

        send_subscription = partial(
            self._websocket.ticker_stream, symbol=symbol, callback=callback
        )
        if self._timed.run(send_subscription, self.CALL_TIMEOUT, "FeedSubscribe"):
            return True

        self._report_hung(f"подписка {symbol}")
        return False

    def send_unsubscription(self, symbol: str) -> bool:
        """Отправить отписку. True - отправлена (подтверждение придёт
        позже: смотреть has_subscription). False - pybit завис."""
        send_unsubscription = partial(
            self._websocket.unsubscribe, self._topic(symbol)
        )
        if self._timed.run(
            send_unsubscription, self.CALL_TIMEOUT, "FeedUnsubscribe"
        ):
            return True

        self._report_hung(f"отписка {symbol}")
        return False

    def has_subscription(self, symbol: str) -> bool:
        """Есть ли у feed подписка на тикер symbol. После отписки
        пропадает, когда Bybit её подтвердит."""
        return self._topic(symbol) in self._websocket.get_subscription_topics()

    def subscription_count(self) -> int:
        """Сколько подписок у feed (по учёту pybit)."""
        return len(self._websocket.get_subscription_topics())

    # ------------------------------------------------------------ состояние

    def is_connected(self) -> bool:
        """pybit считает feed подключённым."""
        try:
            return bool(self._websocket.is_connected())
        except Exception:
            return False

    # ------------------------------------------------------------ закрытие

    def close(self) -> None:
        """Закрыть не дольше CLOSE_TIMEOUT. Завис или ошибка - только в лог:
        feed всё равно выбрасываем."""
        try:
            closed = self._timed.run(
                self._websocket.exit, self.CLOSE_TIMEOUT, "FeedClose"
            )
        except Exception as e:
            self.logger.warning(f"[BYBIT FEED] ошибка при закрытии: {e!r}")
            return

        if not closed:
            self.logger.warning(
                f"[BYBIT FEED] не закрылся за {self.CLOSE_TIMEOUT:g} с - бросаем его "
                f"(сейчас висит потоков: {self._timed.hung_now()})"
            )

    # ------------------------------------------------------------ внутреннее

    @staticmethod
    def _topic(symbol: str) -> str:
        return f"tickers.{symbol}"

    def _report_hung(self, what: str) -> None:
        """Вызов pybit завис: лог и Telegram."""
        hung = self._timed.hung_now()
        self.logger.error(
            f"[BYBIT FEED] {what}: pybit не ответил за {self.CALL_TIMEOUT:g} с - "
            f"поток брошен (сейчас висит: {hung})"
        )
        self.alert(
            "ticker_ws_hung",
            f"⚠️ proxy: вызов pybit завис ({what}), поток брошен.\n"
            f"Сейчас висит потоков: {hung}.\n"
            f"Работа продолжается; при удобном случае перезапусти proxy, "
            f"чтобы их убрать.",
        )
