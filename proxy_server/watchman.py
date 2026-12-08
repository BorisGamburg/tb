"""Сторож коровы.

Watchman решает, КОГДА корову (WebSocket тикеров в коровнике Cowshed) пора
менять. КАК менять, знает Cowshed.replace_cow().

Свой поток: обход раз в WATCH_INTERVAL секунд. На каждом обходе:
  - корова снова дала молоко после замены -> Telegram «снова работает»;
  - коровы нет (прошлая замена не удалась) -> заменить ещё раз;
  - вёдер нет -> молока и не должно быть, ничего не делать;
  - корова не подключена или молчит дольше SILENCE_LIMIT -> заменить.

Сообщения в Telegram идут через alert(key, text): у него своя защита от
повторов по ключу.
"""
import threading
import time
from typing import Callable


class Watchman:
    WATCH_INTERVAL = 5.0       # как часто сторож обходит корову, с
    SILENCE_LIMIT = 30.0       # сколько тишины значит «сдохла», с

    def __init__(
        self,
        connection,
        logger,
        alert: Callable[[str, str], bool],
    ):
        self.connection = connection
        self.logger = logger
        self.alert = alert

        # После замены ждём первое молоко, чтобы сказать «снова работает»
        self._waiting_milk_since: float | None = None

        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._watchman_loop,
            daemon=True,
            name="TickerWatchman",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._thread.join()

    # ------------------------------------------------------------ обход

    def _watchman_loop(self) -> None:
        while not self._stop_event.wait(self.WATCH_INTERVAL):
            try:
                self._watchman_round()
            except Exception as e:
                # Ошибка обхода не должна убить сторожа
                self.logger.exception(f"[WATCHMAN] ошибка обхода: {e!r}")

    def _watchman_round(self) -> None:
        connection = self.connection

        # Корова снова даёт молоко после замены
        if (
            self._waiting_milk_since is not None
            and connection.last_milk_time() > self._waiting_milk_since
        ):
            self._waiting_milk_since = None
            self.logger.info("[WATCHMAN] корова снова даёт молоко")
            self.alert(
                "ticker_ws_ok", "✅ proxy: WebSocket тикеров снова работает"
            )

        # Прошлая замена не удалась - коровы нет, пробуем снова
        if not connection.has_cow():
            self._replace_cow("коровы нет (прошлая замена не удалась)")
            return

        # Вёдер нет - и молока быть не должно, это не смерть
        if connection.buckets_count() == 0:
            return

        silence = time.time() - connection.last_milk_time()
        if not connection.is_cow_connected():
            self._replace_cow("pybit: не подключена")
            return
        if silence > self.SILENCE_LIMIT:
            self._replace_cow(f"нет молока {silence:.0f} с")
            return

        # Дошли до сюда - корова подключена и даёт молоко: всё в порядке,
        # ничего делать не нужно

    def _replace_cow(self, reason: str) -> None:
        buckets = self.connection.buckets_count()
        self.logger.warning(
            f"[WATCHMAN] корова сдохла ({reason}), вёдер {buckets} - замена"
        )

        try:
            cow_number = self.connection.replace_cow()
        except Exception as e:
            self.logger.error(f"[WATCHMAN] новая корова не заведена: {e!r}")
            self.alert(
                "ticker_ws_fail",
                f"❌ proxy: не удалось пересоздать WebSocket тикеров "
                f"({reason}): {e!r}\nПовтор через {self.WATCH_INTERVAL:g} с",
            )
            return

        self._waiting_milk_since = time.time()
        self.alert(
            "ticker_ws_dead",
            f"⚠️ proxy: WebSocket тикеров не отвечал ({reason})\n"
            f"Подписанных символов: {buckets}\n"
            f"Соединение пересоздано (№{cow_number}), "
            f"подписки восстанавливаются",
        )
