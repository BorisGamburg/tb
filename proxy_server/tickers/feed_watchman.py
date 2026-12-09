"""Сторож живого потока тикеров (LiveTickerFeed).

ЧЕРНОВИК новой модели тикеров (proxy_server/tickers/ticker_model_v2.md).
Пока нигде не используется. Старый watchman.py работает со старым
коровником и пока остаётся как есть.

Сторож - «врач для соединения»: по тикерам не ходит, смотрит только на
feed (одно соединение на всех). Свой поток, обход раз в WATCH_INTERVAL.
На каждом обходе, по порядку:
  0. Ждём данных после замены и они пришли - Telegram «снова работает».
  1. Feed нет (прошлая замена не удалась)            - создать заново.
  2. Feed не подключён                               - заменить сразу.
  3. Подписок нет                                    - молчание нормально.
  4. Нет активности дольше SILENCE_LIMIT             - заменить.
     (активность - данные или новая подписка)

Замена не удалась - повторять бесконечно, но с растущей паузой
RETRY_PAUSES (дальше - последняя). Telegram: первая неудача - сразу,
дальше напоминание не чаще FAIL_REMINDER_INTERVAL.

Сообщения идут через alert(key, text): у него своя защита от повторов
по ключу.
"""
import threading
import time
from typing import Callable


class FeedWatchman:
    WATCH_INTERVAL = 5.0              # как часто обход, с
    SILENCE_LIMIT = 30.0              # сколько тишины значит «сдох», с
    RETRY_PAUSES = (5.0, 10.0, 30.0, 60.0)   # паузы после неудач подряд, с
    FAIL_REMINDER_INTERVAL = 30 * 60.0       # напоминание о неудачах, с

    def __init__(self, live_feed, logger, alert: Callable[[str, str], bool]):
        self.live_feed = live_feed
        self.logger = logger
        self.alert = alert

        # После удачной замены ждём первых данных, чтобы сказать «работает»
        self._waiting_data_since: float | None = None

        # Неудачные замены подряд
        self._failures = 0
        self._next_attempt = 0.0      # раньше этого времени не пробовать
        self._last_fail_alert = 0.0   # когда последний раз писали о неудаче

        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="FeedWatchman"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._thread.join()

    # ------------------------------------------------------------ обход

    def _loop(self) -> None:
        while not self._stop_event.wait(self.WATCH_INTERVAL):
            try:
                self._round()
            except Exception as e:
                # Ошибка обхода не должна убить сторожа
                self.logger.exception(f"[FEED WATCHMAN] ошибка обхода: {e!r}")

    def _round(self) -> None:
        live_feed = self.live_feed

        # 0. Новый feed дал данные после замены
        if (
            self._waiting_data_since is not None
            and live_feed.last_data_time() > self._waiting_data_since
        ):
            self._waiting_data_since = None
            self.logger.info("[FEED WATCHMAN] данные снова идут")
            self.alert("ticker_ws_ok", "✅ proxy: поток тикеров снова работает")

        # 1. Feed нет - прошлая замена не удалась
        if not live_feed.has_feed():
            self._replace("feed нет (прошлая замена не удалась)")
            return

        # 2. Не подключён - менять сразу, своё переподключение pybit не ждём
        if not live_feed.is_connected():
            self._replace("не подключён")
            return

        # 3. Подписок нет - и данных быть не должно, это не смерть
        if live_feed.subscription_count() == 0:
            return

        # 4. Подписки есть, а тишина
        silence = time.time() - live_feed.last_activity_time()
        if silence > self.SILENCE_LIMIT:
            self._replace(f"нет данных {silence:.0f} с")
            return

        # Дошли до сюда - feed есть, подключён, данные идут: всё в порядке

    # ------------------------------------------------------------ замена

    def _replace(self, reason: str) -> None:
        """Заменить feed. После неудач - не раньше, чем выйдет пауза."""
        now = time.time()
        if now < self._next_attempt:
            return      # пауза после неудачи ещё не вышла

        subscriptions = self.live_feed.subscription_count()
        self.logger.warning(
            f"[FEED WATCHMAN] feed плох ({reason}), подписок "
            f"{subscriptions} - замена"
        )

        if self.live_feed.replace():
            self._replaced(reason, subscriptions)
        else:
            self._replace_failed(reason)

    def _replaced(self, reason: str, subscriptions: int) -> None:
        self._failures = 0
        self._next_attempt = 0.0
        self._waiting_data_since = time.time()
        self.alert(
            "ticker_ws_dead",
            f"⚠️ proxy: поток тикеров не отвечал ({reason})\n"
            f"Подписок было: {subscriptions}\n"
            f"Соединение пересоздано (№{self.live_feed.number}), "
            f"тикеры переподпишутся при следующих запросах",
        )

    def _replace_failed(self, reason: str) -> None:
        self._failures += 1
        pause = self.RETRY_PAUSES[
            min(self._failures, len(self.RETRY_PAUSES)) - 1
        ]
        now = time.time()
        self._next_attempt = now + pause
        self.logger.error(
            f"[FEED WATCHMAN] замена не удалась ({reason}), неудач подряд "
            f"{self._failures}, следующая попытка через {pause:g} с"
        )

        first = self._failures == 1
        reminder = now - self._last_fail_alert >= self.FAIL_REMINDER_INTERVAL
        if first or reminder:
            self._last_fail_alert = now
            self.alert(
                "ticker_ws_fail",
                f"❌ proxy: не удалось пересоздать поток тикеров ({reason})\n"
                f"Неудач подряд: {self._failures}. Повторяю, следующая "
                f"попытка через {pause:g} с",
            )
